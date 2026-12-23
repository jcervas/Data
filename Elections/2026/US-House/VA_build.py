#!/usr/bin/env python3
"""Build VA_2026_house_precinct.csv (+ bymode sidecar) from _raw/VA/.

Run:  python3 -I VA_build.py [--raw DIR] [--out DIR] [--retrieved ISO]
      python3 -I VA_build.py --check   # reconcile only, write nothing

Fetch first with VA_fetch.py. This script never touches the network.

Fails loudly rather than writing a file that does not reconcile: see
RECONCILIATION below.

THREE THINGS A NAIVE RE-RUN GETS WRONG
--------------------------------------
1. The statewide CSV export is **cp1252, not UTF-8**. It decodes clean until
   byte 3,248,080 ("Maria Jose Padmore" in Fairfax City), where utf-8 raises
   UnicodeDecodeError. It also splits write-ins into their own `WriteInVote`
   column with `TOTAL_VOTES` left blank, so summing TOTAL_VOTES silently drops
   every write-in. Both are handled in read_precinct_ids(), which is the only
   place this file is touched.

2. **Precinct detail exists only at locality scope.** The statewide /data call
   returns `precincts: []`. Everything here reads the 145 per-locality
   `loc_<shortName>_<parentBallotItemId>.json` files; the 11
   `state_bi_<id>.json` files are used only for the published control totals.

3. **The pooled central-absentee rows are the one derived quantity in this
   file** -- see pooled_rows(), which is deliberately a single isolated
   function so it can be deleted outright when certified precinct files land.

WHERE THE NUMBERS COME FROM
---------------------------
Per locality x contest, the ENR publishes five count groups (Election Day,
Early Voting, Mailed Absentee, Provisional, Post-Election) at two scopes:
`summaryResults.ballotOptions[].groupResults[]` for the whole locality, and
`breakdownResults[].ballotOptions[].groupResults[]` per precinct. Localities
differ in whether they push early and mailed-absentee ballots back to the
voter's precinct. Where they do not, those votes appear only in the locality
roll-up: no Central Absentee Precinct row exists anywhere in the feed (no
precinct in any of the 133 localities has isVirtual=true, and no precinct name
contains "absentee"). 8.82% of the state House vote sits there.

So each locality x contest x candidate x count group yields either precinct
rows, or one pooled row labeled with the source's own count-group name
(EARLY VOTING / MAILED ABSENTEE / POST-ELECTION / PROVISIONAL, precinct_id=NA),
never both for the same votes. Nothing is allocated across precincts.

RECONCILIATION
--------------
District sums are compared against the published `voteTotal` read out of the
raw state_bi_*.json files -- not a literal in this script. A district may
differ from published only by the amount declared for it in
_raw/VA/VA_known_residuals.json, and only in the declared direction. Those
residuals are a source-side discrepancy in 8 localities where the ENR's own
precinct detail carries post-election and late-absentee votes its own locality
roll-up does not; they were not adjusted away. The build fails if a residual
appears in a district that had none, grows, or flips sign -- which is how a
post-certification re-run surfaces whether the +138 closed.
"""
import argparse
import collections
import csv
import glob
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
API_BASE = "https://enr.elections.virginia.gov/results/public/api"
ELECTION = "2026-November-General"
RETRIEVED = "2026-11-07T21:50:00Z"

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

PARTY = {"Democratic": "DEM", "Republican": "REP", "Libertarian": "LIB",
         "Green": "GRN", "Independent": "IND"}

# The statewide "Election Results" CSV export. Latin-1 family, NOT utf-8.
EXPORT_ENCODING = "cp1252"

EN = lambda l: next((x["text"] for x in l if x.get("languageId") == "en"),
                    l[0]["text"]) if l else None


def county_label(enr_name):
    """ENR's 'ACCOMACK COUNTY' -> 'Accomack'; 'RICHMOND CITY' -> 'Richmond City'.

    Only a trailing ' COUNTY' comes off, so Charles City County and James City
    County stay 'Charles City' / 'James City', and the 38 independent cities
    keep their 'City' -- which is what separates Richmond City (51760) from
    Richmond County (51159), Fairfax City (51600) from Fairfax County (51059),
    and Franklin City (51620) from Franklin County (51067).
    """
    s = re.sub(r"\s+COUNTY$", "", enr_name.strip()).title()
    s = re.sub(r"\bAnd\b", "and", s)
    return re.sub(r"\bOf\b", "of", s)


def identify(opt):
    """(candidate, normalized party, party_raw) for a ballotOption."""
    name = EN(opt["name"])
    party = opt.get("party")
    if party and party.get("name"):
        raw = EN(party["name"])
        return name, PARTY.get(raw, "OTH"), raw
    # write-in pools carry party: {..., "name": null} or no party at all
    return name, "WRITEIN", "NA"


def read_fips(raw):
    """locality shortName -> 3-digit COUNTYFP, verified against Census 2020."""
    jur = json.load(open(os.path.join(raw, "api", "jurisdictions_virginia.json"),
                         encoding="utf-8"))
    fips, names = {}, {}
    for c in jur["childLocalities"]:
        fips[c["shortName"]] = c["mapFeatureId"]
        names[c["shortName"]] = EN(c["name"])

    census = {}
    path = os.path.join(raw, "census_national_county2020.txt")
    for line in open(path, encoding="utf-8"):
        p = line.rstrip("\n").split("|")
        if p[0] == "VA":
            census[p[2]] = p[4]
    if len(census) != 133:
        sys.exit(f"Census file lists {len(census)} VA county-equivalents, "
                 f"expected 133")
    if set(fips.values()) != set(census):
        sys.exit("ENR mapFeatureId values do not match Census 2020 COUNTYFP: "
                 f"enr-only={sorted(set(fips.values()) - set(census))} "
                 f"census-only={sorted(set(census) - set(fips.values()))}")
    # class check: an independent city must be a city on both sides, so a
    # county can never be collapsed into the city of the same name
    for sn, code in fips.items():
        if census[code].endswith(" city") != names[sn].endswith(" CITY"):
            sys.exit(f"county/city class mismatch for {code}: "
                     f"Census {census[code]!r} vs ENR {names[sn]!r}")
    n_city = sum(1 for v in census.values() if v.endswith(" city"))
    print(f"   133 localities verified: {133 - n_city} counties + "
          f"{n_city} independent cities")
    return fips, names


def read_precinct_ids(raw, strip_ids=True):
    """(COUNTYFP, PrecinctName) -> the state's own PrecinctId.

    From the statewide "Election Results" CSV export. Two traps, both here:
      * cp1252, not utf-8 (utf-8 raises at "Maria Jose Padmore");
      * write-ins live in WriteInVote with TOTAL_VOTES blank -- irrelevant for
        ids, noted so nobody later sums TOTAL_VOTES from this file.

    PrecinctName is stripped for the join key: some rows carry a trailing space
    ('603 - BEDFORD MOOSE LODGE '). The API appends a district-code
    parenthetical the CSV does not ('101 - CHINCOTEAGUE (0000,0490)'), stripped
    on the API side instead.

    PrecinctId IS stripped by default, because precinct_id is a join key, not
    a provenance string: whitespace in it fails a join silently. The export
    prints Fairfax County 136 - WOODSON #2 as '0136 ' with a trailing space;
    every other id in the state is clean. Virginia was the only state in the
    collection with a dirty join key. Pass --no-strip-precinct-ids to recover
    the raw byte (4 cells in the main file, 12 in the sidecar, no vote
    counts);
    that output fails validate.py, which treats whitespace in precinct_id as a
    hard error. precinct / candidate / county keep their whitespace verbatim by
    design -- those are provenance strings.
    """
    path = os.path.join(raw, "Election_Results.csv")
    if not os.path.exists(path):
        sys.exit(f"missing {path} -- run VA_fetch.py first")
    with open(path, "rb") as fh:
        text = fh.read().decode(EXPORT_ENCODING)
    out, ragged = {}, {}
    for r in csv.DictReader(io.StringIO(text)):
        if "House of Representatives" not in r["OfficeTitle"]:
            continue
        key = (r["LocalityCode"], r["PrecinctName"].strip())
        pid = r["PrecinctId"]
        if pid != pid.strip():
            ragged[key] = pid
        pid = pid.strip() if strip_ids else pid
        if out.setdefault(key, pid) != pid:
            sys.exit(f"two PrecinctId values for {key}")
    if ragged:
        where = ("NORMALIZED (precinct_id is a join key)" if strip_ids
                 else "KEPT VERBATIM -- this output will fail validate.py")
        print(f"   note: {len(ragged)} PrecinctId value(s) in the state's "
              f"export carry surrounding whitespace, {where}:")
        for key, pid in sorted(ragged.items()):
            print(f"      {key[0]} {key[1]!r} -> {pid!r}")
    return out


def published_totals(raw):
    """district -> published voteTotal, read from the raw statewide files."""
    pub = {}
    for f in sorted(glob.glob(os.path.join(raw, "api", "state_bi_*.json"))):
        bw = json.load(open(f, encoding="utf-8"))["ballotItemWithBreakdown"]
        cd = int(re.search(r"\((\d+)", EN(bw["name"])).group(1))
        pub[cd] = bw["voteTotal"]
    if len(pub) != 11:
        sys.exit(f"expected 11 published district totals, found {len(pub)}")
    return pub


# --------------------------------------------------------------------------
#  THE ONE DERIVED QUANTITY IN THIS FILE
# --------------------------------------------------------------------------
def pooled_rows(loc_modes, prec_modes):
    """Votes the ENR reports only at locality scope: central-absentee pools.

    DELETE THIS FUNCTION, and its one call site, once certified precinct files
    with explicit '## Central Absentee Precinct' rows are available from
    historical.elections.virginia.gov. Nothing else in this script derives a
    number; everything else is read straight off the feed.

    Yields ((candidate, party, party_raw, count-group), votes).

    For a fully pooled count group -- the common case, where every precinct
    reports 0 for that group -- `votes` is the locality's published group total
    read directly, no arithmetic.

    For a group a locality only PARTLY distributes -- Arlington County mailed
    absentee, Newport News City mailed absentee and early voting, plus small
    amounts in 5 others, 20,318 votes / 0.57% of the state House vote in all --
    `votes` is the difference between two published figures from the same
    locality snapshot: the published locality group total minus the published
    sum of that group over precincts. That is arithmetic on two measurements,
    not an estimate, and it is the only subtraction performed anywhere here.

    A negative difference is never emitted (see assertion in build()): in 8
    localities the ENR's precinct detail runs AHEAD of its own locality
    roll-up, and those are the declared residuals in VA_known_residuals.json.
    """
    for key in sorted(set(loc_modes) | set(prec_modes)):
        gap = loc_modes[key] - prec_modes[key]
        if gap > 0:
            yield key, gap, bool(prec_modes[key])   # third = partly-distributed


def build(raw, retrieved, strip_ids=True):
    fips, names = read_fips(raw)
    pids = read_precinct_ids(raw, strip_ids)

    main, bymode, meta = {}, {}, {}
    stats = collections.Counter()
    pooled_labels = collections.Counter()
    negative_gaps = []
    precinct_units, localities, districts = set(), set(), set()

    loc_files = sorted(glob.glob(os.path.join(raw, "api", "loc_*.json")))
    if len(loc_files) != 145:
        sys.exit(f"expected 145 locality-contest files in {raw}/api, found "
                 f"{len(loc_files)} -- re-run VA_fetch.py")

    for path in loc_files:
        short = os.path.basename(path)[4:].rsplit("_", 1)[0]
        if short not in fips:
            sys.exit(f"{path}: locality {short!r} unknown")
        doc = json.load(open(path, encoding="utf-8"))
        item = doc["ballotItemWithBreakdown"]
        cd = int(re.search(r"\((\d+)", EN(item["name"])).group(1))
        fips3 = fips[short]
        fips5 = "51" + fips3
        county = county_label(names[short])
        url = (f"{API_BASE}/elections/{short}/{ELECTION}/data/ballot-item/"
               f"{item['id']}")
        localities.add(fips5)
        districts.add(cd)

        def emit(precinct, precinct_id, cand, party, raw_party, votes, mode):
            key = (fips5, precinct, cd, cand, party)
            meta[key] = dict(
                state="VA", state_fips="51", county=county, county_fips=fips5,
                precinct=precinct, precinct_id=precinct_id, district=cd,
                office="US House", candidate=cand, party=party,
                party_raw=raw_party, source_url=url, retrieved=retrieved)
            main[key] = main.get(key, 0) + votes
            if mode is not None and votes:
                bymode[key + (mode,)] = bymode.get(key + (mode,), 0) + votes

        # ---- precinct level (locality scope only) ------------------------
        prec_modes = collections.Counter()
        for pr in item["breakdownResults"]:
            # the API appends a district-code list the state's CSV does not
            pname = re.sub(r"\s*\([^)]*\)\s*$", "", EN(pr["precinct"]["name"]))
            pid = pids.get((fips3, pname))
            if pid is None:
                sys.exit(f"{county} {pname!r}: no PrecinctId in the statewide "
                         f"CSV export -- the name join broke")
            precinct_units.add((fips5, pname))
            for opt in pr["ballotOptions"]:
                cand, party, raw_party = identify(opt)
                total = opt["voteCount"] or 0
                groups = opt.get("groupResults") or []
                if total != sum(g["voteCount"] or 0 for g in groups):
                    sys.exit(f"{county} {pname} {cand}: voteCount {total} != "
                             f"sum of groupResults")
                emit(pname, pid, cand, party, raw_party, 0, None)
                for g in groups:
                    mode = EN(g["groupName"]).upper()
                    v = g["voteCount"] or 0
                    prec_modes[(cand, party, raw_party, mode)] += v
                    if v:
                        emit(pname, pid, cand, party, raw_party, v, mode)
                stats["precinct_votes"] += total

        # ---- locality level, by count group ------------------------------
        loc_modes = collections.Counter()
        for opt in item["summaryResults"]["ballotOptions"]:
            cand, party, raw_party = identify(opt)
            for g in (opt.get("groupResults") or []):
                loc_modes[(cand, party, raw_party,
                           EN(g["groupName"]).upper())] += g["voteCount"] or 0

        # ---- the one derived quantity ------------------------------------
        for (cand, party, raw_party, mode), gap, partial in pooled_rows(
                loc_modes, prec_modes):
            assert gap > 0, "pooled_rows must never emit a non-positive count"
            emit(mode, "NA", cand, party, raw_party, gap, mode)
            pooled_labels[mode] += gap
            stats["pooled_votes"] += gap
            if partial:
                stats["pooled_from_partial"] += gap
        for key in sorted(set(loc_modes) | set(prec_modes)):
            gap = loc_modes[key] - prec_modes[key]
            if gap < 0:
                negative_gaps.append((county, fips5, cd, key[0], key[3], gap))

    if len(localities) != 133:
        sys.exit(f"{len(localities)} localities in output, expected 133")
    if len(districts) != 11:
        sys.exit(f"{len(districts)} districts in output, expected 11")
    # a pooled label must never be the name of a real precinct, or the two
    # would merge into one row
    pooled_names = {k[1] for k in main if meta[k]["precinct_id"] == "NA"}
    real_names = {k[1] for k in main if meta[k]["precinct_id"] != "NA"}
    collision = pooled_names & real_names
    if collision:
        sys.exit(f"pooled label collides with a real precinct name: {collision}")
    return main, bymode, meta, stats, pooled_labels, negative_gaps, \
        precinct_units


def reconcile(main, raw, negative_gaps):
    """Compare district sums to published totals; exit non-zero if off."""
    pub = published_totals(raw)
    decl_path = os.path.join(raw, "VA_known_residuals.json")
    if not os.path.exists(decl_path):
        sys.exit(f"missing {decl_path} -- the declared source-side residuals "
                 f"are required; a bare numeric tolerance is not acceptable")
    decl = json.load(open(decl_path, encoding="utf-8"))
    allowed = {int(k): v["allowed_excess"]
               for k, v in decl["districts"].items()}

    got = collections.Counter()
    for k, v in main.items():
        got[k[2]] += v

    print("\nCD  file_total  published      diff  declared  status")
    problems = []
    for cd in sorted(pub):
        diff = got[cd] - pub[cd]
        cap = allowed.get(cd, 0)
        if diff == 0:
            status = "exact"
            if cap:
                status = f"CLOSED (was +{cap}) -- drop CD{cd} from " \
                         f"VA_known_residuals.json"
        elif 0 < diff <= cap:
            status = "within declared residual"
        elif diff > cap:
            status = "FAIL residual grew" if cap else "FAIL undeclared residual"
            problems.append((cd, diff, cap))
        else:
            status = "FAIL below published / wrong sign"
            problems.append((cd, diff, cap))
        print(f"{cd:>2}  {got[cd]:>10,}  {pub[cd]:>9,}  {diff:>+8}  "
              f"{cap:>8}  {status}")
    tot_diff = sum(got.values()) - sum(pub.values())
    print(f"TOT {sum(got.values()):>10,}  {sum(pub.values()):>9,}  "
          f"{tot_diff:>+8}  {decl['total_allowed_excess']:>8}")

    print(f"\nsource-side residuals found this run "
          f"(ENR precinct detail ahead of its own locality roll-up): "
          f"{len(negative_gaps)} candidate x count-group entries")
    agg = collections.Counter()
    for county, fips5, cd, _cand, mode, gap in negative_gaps:
        agg[(cd, county, fips5, mode)] += -gap
    for (cd, county, fips5, mode), v in sorted(agg.items()):
        print(f"   CD{cd:<3} {county:<20} {fips5}  {mode:<16} +{v}")
    for item in decl["localities"]:
        key_counties = {c for _, c, _, _ in agg}
        if county_label(item["county"]) not in key_counties:
            print(f"   NOTE: declared residual for {item['county']} "
                  f"(CD{item['district']}, +{item['excess_votes']}) no longer "
                  f"appears -- it may have closed")

    if problems:
        for cd, diff, cap in problems:
            print(f"\n!! CD{cd}: file is {diff:+} against published, declared "
                  f"residual is {cap}.", file=sys.stderr)
        sys.exit("RECONCILIATION FAILED -- nothing written. Either the source "
                 "changed (re-read it and update _raw/VA/VA_known_residuals."
                 "json with the locality-level explanation) or this script is "
                 "wrong. Do not widen the tolerance to make it pass.")
    return pub


def crosscheck_bulk_export(raw, main, meta):
    """Optional: verify precinct rows against the whole-state bulk export.

    /cdn/results/virginia/export-2026-November-General.json, which exists even
    though jurisdiction.mediaExportPath is null. Independent of the 145
    locality calls, so it catches a bad locality fetch.
    """
    path = os.path.join(raw, f"export-{ELECTION}.json")
    if not os.path.exists(path):
        print("\nbulk export not present, cross-check skipped")
        return
    exp = json.load(open(path, encoding="utf-8"))
    tally = collections.Counter()
    for loc in exp["localResults"]:
        fips5 = "51" + loc["id"]
        for bi in loc["ballotItems"]:
            if "House of Representatives" not in bi["name"]:
                continue
            cd = int(re.search(r"\((\d+)", bi["name"]).group(1))
            for opt in bi["ballotOptions"]:
                for pr in (opt.get("precinctResults") or []):
                    pname = re.sub(r"\s*\([^)]*\)\s*$", "", pr["name"])
                    tally[(fips5, pname, cd, opt["name"])] += pr["voteCount"] or 0
    mine = collections.Counter()
    for k, v in main.items():
        if meta[k]["precinct_id"] != "NA":
            mine[(k[0], k[1], k[2], k[3])] += v
    diff = [k for k in set(mine) | set(tally) if mine[k] != tally[k]]
    print(f"\nbulk-export cross-check: {len(mine):,} precinct x candidate "
          f"keys, {len(diff)} differing")
    for k in sorted(diff)[:10]:
        print(f"   {k}  locality-API={mine[k]}  bulk-export={tally[k]}")
    if len(diff) > 10:
        print(f"   ... {len(diff) - 10} more")
    if diff:
        print("   (the two feeds publish on independent schedules, so a small "
              "number of differences means one is a fresher snapshot; a large "
              "number means a fetch problem)")


def write_csv(path, keys, votes, meta, mode_col=False):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLS + (["mode"] if mode_col else []))
        for k in keys:
            m = meta[k[:5]]
            row = [votes[k] if c == "votes" else m[c] for c in COLS]
            if mode_col:
                row.append(k[5])
            w.writerow(row)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "VA"),
                    help="input: the _raw/VA directory VA_fetch.py filled")
    ap.add_argument("--out", default=HERE,
                    help="output directory for the two CSVs")
    ap.add_argument("--retrieved", default=RETRIEVED,
                    help="ISO-8601 UTC stamp written to every row")
    ap.add_argument("--check", action="store_true",
                    help="reconcile only; write no files")
    ap.add_argument("--no-strip-precinct-ids", action="store_false",
                    dest="strip_precinct_ids",
                    help="keep the raw byte where the state's export leaves "
                         "whitespace on a precinct_id (4 cells in the main "
                         "file, 12 in the sidecar, no vote counts); that "
                         "output fails validate.py, which treats a whitespace "
                         "join key as a hard error")
    ap.add_argument("--latest", action="store_true",
                    help="read the newest dated pull under _raw/VA "
                         "(VA_fetch.py --new-dir); --retrieved then defaults "
                         "to that pull's fetch_manifest.json")
    a = ap.parse_args()
    if a.latest:
        base = os.path.join(HERE, "_raw", "VA")
        ds = sorted(d for d in os.listdir(base)
                    if re.match(r"^\d{4}-\d{2}-\d{2}", d) and os.path.exists(
                        os.path.join(base, d, "api", "state_data.json")))
        if not ds:
            sys.exit("--latest: no dated pull under _raw/VA")
        a.raw = os.path.join(base, ds[-1])
    man = os.path.join(a.raw, "fetch_manifest.json")
    if a.retrieved == RETRIEVED and os.path.exists(man):
        a.retrieved = json.load(open(man, encoding="utf-8"))["retrieved"]

    print(f"reading {a.raw}  (retrieved {a.retrieved})")
    (mainv, bymodev, meta, stats, pooled_labels, negative_gaps,
     precinct_units) = build(a.raw, a.retrieved, a.strip_precinct_ids)

    reconcile(mainv, a.raw, negative_gaps)
    crosscheck_bulk_export(a.raw, mainv, meta)

    # the sidecar must sum to the main file key for key
    folded = collections.Counter()
    for k, v in bymodev.items():
        folded[k[:5]] += v
    off = [k for k in set(mainv) | set(folded) if mainv[k] != folded[k]]
    if off:
        sys.exit(f"bymode sidecar does not fold back to the main file for "
                 f"{len(off)} keys, e.g. {off[:3]}")

    total = sum(mainv.values())
    print(f"\nrows {len(mainv):,}   bymode rows {len(bymodev):,}")
    print(f"precincts {len(precinct_units):,}   localities 133   districts 11")
    print(f"votes {total:,} = precinct-level {stats['precinct_votes']:,} "
          f"({stats['precinct_votes'] / total:.2%}) + locality-pooled "
          f"{stats['pooled_votes']:,} ({stats['pooled_votes'] / total:.2%})")
    print(f"   of the pooled total, {stats['pooled_from_partial']:,} "
          f"({stats['pooled_from_partial'] / total:.2%}) is the derived "
          f"difference for partly-distributed count groups")
    for label, v in pooled_labels.most_common():
        print(f"   pooled as {label:<16} {v:>9,}")

    if a.check:
        print("\n--check: reconciled, nothing written")
        return

    out_main = os.path.join(a.out, "VA_2026_house_precinct.csv")
    out_mode = os.path.join(a.out, "VA_2026_house_precinct_bymode.csv")
    write_csv(out_main,
              sorted(mainv, key=lambda k: (k[0], k[2], k[1], k[3])),
              mainv, meta)
    write_csv(out_mode,
              sorted(bymodev, key=lambda k: (k[0], k[2], k[1], k[3], k[5])),
              bymodev, meta, mode_col=True)
    print(f"\nwrote {out_main}\n      {out_mode}")


if __name__ == "__main__":
    main()
