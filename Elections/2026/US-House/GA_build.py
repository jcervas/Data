#!/usr/bin/env python3
"""Build GA_2026_house_precinct.csv (+ bymode sidecar) from the GA SoS export.

Source: the Enhanced Voting "media export", one JSON, fetched by GA_fetch.py.
  https://results.sos.ga.gov/cdn/results/Georgia/export-<publicElectionId>.json

Structure, per county:
  localResults[]                          one entry per county (159)
    .ballotItems[]                        contests; US House ids are USH1..USH14R
      .ballotOptions[]                    candidates
        .voteCount                        county total for that candidate
        .groupResults[]                   county total by vote mode
        .precinctResults[]                PER PRECINCT -- what we want
          .id .name .voteCount .reportingStatus .isVirtual
          .groupResults[]                 per-precinct mode split

Usage:
  python3 -I GA_build.py <export.json> <census_st13_ga_cou.txt> \
      <out_main.csv> <out_bymode.csv> \
      [--residuals _raw/GA/known_residuals.json] \
      [--retrieved 2026-11-07T21:50:53Z] [--source-url URL]

  <export.json> may be the directory _raw/GA/, meaning the newest stamped
  export-*_<YYYYMMDDTHHMMSSZ>.json there; --retrieved then defaults to that
  stamp.

This script FAILS rather than writing a file that does not reconcile. It
asserts, before writing anything:

  * all 159 county names join to the Census county file (see FIPS below);
  * candidate-name canonicalization is injective within every contest;
  * every precinct's mode split sums to that precinct's own total, or is
    wholly absent (never partial);
  * the bymode sidecar sums to the main file for every precinct x candidate;
  * precinct rows summed by district x candidate equal the SoS's OWN published
    district totals, except for shortfalls declared in --residuals -- and a
    declared shortfall that GREW is a failure too.

Six things a naive re-run gets wrong, all encoded below:

1. FIPS. localResults[].id is an ALPHABETICAL INDEX 001-159, not FIPS.
   13 + (2*index - 1) is wrong for 139 of 159 counties: it drifts by 2 from
   Candler (021) on, and Georgia's FIPS order breaks alphabetical order at Mc-
   (Macon 13193, Madison 13195, Marion 13197 come BEFORE McDuffie 13189 and
   McIntosh 13191). county_fips is joined on county NAME, asserted complete.
   check_fips_index_trap() re-measures the damage so the comment can never
   drift away from the data.

2. Never read /api/elections/{j}/{e} (no /data). It reports contestGroups: [],
   ballotsCast: 0 and every mode "not reported" even for the certified 2024
   general. This script reads only the export.

3. Candidate names are inconsistent BETWEEN COUNTIES: "Sanford Bishop (I) (Dem)"
   and "Sanford Bishop (I)(Dem)" are one person, likewise the (I)/(I) spacing
   variants for Jack, Scott, McCormick, McBath and Williams. candidate()
   canonicalizes to "Last, First Middle"; the reconciliation is what proves the
   collapse correct, and assert_canonicalization_is_injective() proves it does
   not over-collapse two distinct candidates into one.

4. 8 county records leave politicalParty as an empty string. They are resolved
   from the export's OWN statewide results.ballotItems record, which carries a
   party for all 28 House choices -- and the lookup asserts that no county
   anywhere disagrees with that statewide value, so it is a lookup, not a patch.

5. ~8.8% of precinct x candidate pairs carry a total with ALL FOUR groupResults
   null -- the county published the precinct total and no mode split. Those get
   exactly ONE sidecar row labeled "NOT REPORTED BY MODE" carrying the full
   total. The residual is labeled, never split.

6. 38 precincts sit in two congressional districts. district is part of the row
   key, so the parts stay as separate rows and must be SUMMED, not paired, by
   anything that later rolls them onto precinct geography.

Under/overvotes are not published at precinct level (showOverUnderVotes is
false and underVoteCount/overVoteCount are null on every contest), so no
UNDER/OVER rows exist. Ballots Cast per county x contest is in the Total Votes
Excel in _raw/GA/ if a denominator is wanted later.
"""
import argparse
import collections
import csv
import json
import os
import re
import sys

STATE = "GA"
STATE_FIPS = "13"
DEFAULT_SOURCE = ("https://results.sos.ga.gov/cdn/results/Georgia/"
                  "export-11032026GeneralAndSpecialElection.json")

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

# The SoS's own contest ids for US House. The trailing R on District 14 is the
# SoS's, not ours. District 4 and District 9 each appear in one county under a
# bilingual name, so the district is parsed from the ID and cross-checked
# against the printed name.
HOUSE_ID = re.compile(r"^USH(\d+)R?$")

PARTY = {"Rep": "REP", "Dem": "DEM", "Lib": "LIB", "Grn": "GRN",
         "Ind": "IND", "Con": "CON", "Ref": "OTH", "": "OTH"}
MODE = {"Election Day": "ELECTION DAY", "Advance Voting": "EARLY",
        "Absentee by Mail": "ABSENTEE", "Provisional": "PROVISIONAL"}
UNSPLIT = "NOT REPORTED BY MODE"
# The certified 2026-11-20 republish spells 4 county records "REP" where every
# other record (and the statewide one) says "Rep". Case is the only difference,
# so party strings are compared and mapped case-insensitively; party_raw keeps
# whatever the county printed.
PARTY_CI = {k.lower(): v for k, v in PARTY.items()}

# party / incumbency markers the SoS prints inside the ballot name
NAME_SUFFIX = re.compile(r"\s*\((?:I|Rep|Dem|Lib|Grn|Ind|Con|Ref|NP|WI)\)\s*$",
                         re.I)
NAME_SUFFIXES = {"jr.", "jr", "sr.", "sr", "ii", "iii", "iv", "v"}


def house_district(ballot_item):
    """District number for a US House contest, else None. Cross-checked."""
    m = HOUSE_ID.match(ballot_item["id"])
    if not m:
        return None
    d = int(m.group(1))
    printed = re.search(r"District (\d+)", ballot_item.get("name") or "")
    if not printed or int(printed.group(1)) != d:
        raise SystemExit(
            f"contest id {ballot_item['id']} says district {d} but its name "
            f"says {ballot_item.get('name')!r}; the SoS renumbered something "
            f"-- do not guess, re-read the contest list.")
    return d


def candidate(ballot_name):
    """'Henry "Hank" Johnson Jr. (I) (Dem)' -> 'Johnson Jr., Henry "Hank"'.

    Strips the trailing (I) / (Party) parentheticals the SoS prints inside the
    ballot name, collapses the between-county whitespace inconsistency, then
    inverts to Last, First. A trailing generational suffix stays with the
    surname.
    """
    s = (ballot_name or "").strip()
    while True:
        stripped = NAME_SUFFIX.sub("", s).strip()
        if stripped == s:
            break
        s = stripped
    s = re.sub(r"\s+", " ", s)
    toks = s.split(" ")
    if len(toks) < 2:
        return s
    last, rest = [toks[-1]], toks[:-1]
    while rest and last[0].lower().strip(".,") in NAME_SUFFIXES:
        last.insert(0, rest.pop())
    return " ".join(last) + ", " + " ".join(rest)


def load_fips(path):
    """county NAME -> 5-digit FIPS, from the Census county code file."""
    fips = {}
    with open(path, encoding="utf-8") as fh:
        for row in csv.reader(fh):
            if len(row) >= 5 and row[0] == STATE:
                fips[row[3]] = row[1] + row[2]
    if len(fips) != 159:
        raise SystemExit(f"{path}: {len(fips)} GA counties, expected 159")
    return fips


def check_fips_index_trap(export, fips):
    """Re-measure, from the data, how wrong the index-arithmetic shortcut is.

    Kept as an executable assertion so nobody re-derives county_fips from
    localResults[].id on a later pull. Prints the count; fails only if the
    shortcut ever becomes correct, which would mean the id changed meaning.
    """
    wrong = []
    for c in export["localResults"]:
        if not re.fullmatch(r"\d{3}", c["id"]):
            continue
        guess = "%s%03d" % (STATE_FIPS, 2 * int(c["id"]) - 1)
        if guess != fips[c["name"]]:
            wrong.append((c["id"], c["name"], fips[c["name"]], guess))
    if not wrong:
        raise SystemExit(
            "localResults[].id now reproduces FIPS by arithmetic for all 159 "
            "counties. That was false on the 2026-11-07 pull (wrong for 139). "
            "The field changed meaning -- re-verify before trusting either "
            "route.")
    print(f"  FIPS index trap: arithmetic on localResults[].id would be wrong "
          f"for {len(wrong)} of 159 counties "
          f"(e.g. {wrong[0][1]} true {wrong[0][2]} vs {wrong[0][3]}); "
          f"joined on county name instead")


def statewide_party_table(export):
    """(contest id, option id) -> the SoS's statewide party string."""
    table = {}
    for bi in export["results"]["ballotItems"]:
        if house_district(bi) is None:
            continue
        for bo in bi["ballotOptions"]:
            table[(bi["id"], bo["id"])] = bo["politicalParty"] or ""
    missing = [k for k, v in table.items() if not v]
    if missing:
        raise SystemExit(
            f"the statewide record itself has no party for {missing}; it can "
            f"no longer resolve the counties that leave politicalParty empty.")
    return table


def assert_canonicalization_is_injective(export):
    """Prove candidate() neither splits one candidate nor merges two.

    Within a contest: every ballot option id must always yield the SAME
    canonical name wherever it appears, and two DIFFERENT option ids must never
    yield the same canonical name. This is the check that makes the
    between-county spelling collapse safe.
    """
    by_id = collections.defaultdict(set)      # (contest, option id) -> {canon}
    raws = collections.defaultdict(set)       # (contest, option id) -> {raw}
    for scope in [export["results"]] + export["localResults"]:
        for bi in scope["ballotItems"]:
            if house_district(bi) is None:
                continue
            for bo in bi["ballotOptions"]:
                by_id[(bi["id"], bo["id"])].add(candidate(bo["name"]))
                raws[(bi["id"], bo["id"])].add(bo["name"])
    split = {k: v for k, v in by_id.items() if len(v) > 1}
    if split:
        raise SystemExit(
            "candidate() gives one ballot option more than one canonical "
            f"name, so it is splitting a candidate: {split}")
    merged = collections.defaultdict(set)
    for (contest, oid), canon in by_id.items():
        merged[(contest, next(iter(canon)))].add(oid)
    collide = {k: v for k, v in merged.items() if len(v) > 1}
    if collide:
        raise SystemExit(
            "candidate() maps two distinct ballot options in one contest to "
            f"the same canonical name, so it is merging candidates: {collide}")
    variants = {k: sorted(v) for k, v in raws.items() if len(v) > 1}
    print(f"  candidate canonicalization: {len(by_id)} contest x option keys, "
          f"injective; {len(variants)} carry >1 raw spelling across counties")
    for k, v in sorted(variants.items()):
        print(f"    {k[0]}: {v} -> {next(iter(by_id[k]))}")


def build(export, fips, source_url, retrieved):
    party_table = statewide_party_table(export)
    main, bymode = [], []
    unsplit_votes = 0
    party_filled = blank_pid = 0

    for county in export["localResults"]:
        name_full = county["name"]
        if name_full not in fips:
            raise SystemExit(
                f"county {name_full!r} is not in the Census county file; "
                f"county_fips cannot be derived from localResults[].id "
                f"(it is an alphabetical index). Add the alias deliberately.")
        cfips = fips[name_full]
        cname = re.sub(r" County$", "", name_full)

        for bi in county["ballotItems"]:
            district = house_district(bi)
            if district is None:
                continue
            for bo in bi["ballotOptions"]:
                cand = candidate(bo["name"])
                raw_party = bo["politicalParty"] or ""
                sw = party_table.get((bi["id"], bo["id"]), "")
                if not raw_party:
                    raw_party = sw
                    party_filled += 1
                elif sw and raw_party.lower() != sw.lower():
                    raise SystemExit(
                        f"{cname} reports party {raw_party!r} for "
                        f"{bo['name']!r} in {bi['id']} but the statewide "
                        f"record says {sw!r}; resolving blanks from the "
                        f"statewide record is no longer safe.")
                if raw_party.lower() not in PARTY_CI:
                    raise SystemExit(f"unmapped party {raw_party!r} "
                                     f"({cname}, {bi['id']}, {bo['name']!r})")
                party = PARTY_CI[raw_party.lower()]

                for p in (bo.get("precinctResults") or []):
                    if p.get("isVirtual"):
                        raise SystemExit(
                            f"{cname} precinct {p.get('name')!r} is flagged "
                            f"isVirtual. On the 2026-11-07 pull none were. A "
                            f"virtual unit is a county-level pool, not a "
                            f"place: emit it under the source's own label per "
                            f"SCHEMA.md rule 3, do not let it pass as a "
                            f"precinct.")
                    pid = (p.get("id") or "").strip() or "NA"
                    if pid == "NA":
                        blank_pid += 1
                    total = int(p["voteCount"])
                    base = [STATE, STATE_FIPS, cname, cfips, p["name"], pid,
                            str(district), "US House", cand, party,
                            raw_party or "NA"]
                    main.append(base + [str(total), source_url, retrieved])

                    groups = p.get("groupResults") or []
                    nulls = [g["voteCount"] is None for g in groups]
                    if groups and all(nulls):
                        # county published the total with no mode split at all
                        unsplit_votes += total
                        bymode.append(base + [str(total), source_url,
                                              retrieved, UNSPLIT])
                        continue
                    if any(nulls):
                        raise SystemExit(
                            f"{cname} / {p['name']} / {bi['id']} / {cand}: "
                            f"mode split is PARTIAL ({groups}). On the "
                            f"2026-11-07 pull it was always all-or-nothing. "
                            f"Decide explicitly what the missing modes mean "
                            f"before writing a sidecar.")
                    gsum = 0
                    for g in groups:
                        if g["groupName"] not in MODE:
                            raise SystemExit(f"unmapped vote mode "
                                             f"{g['groupName']!r}")
                        v = int(g["voteCount"])
                        gsum += v
                        bymode.append(base + [str(v), source_url, retrieved,
                                              MODE[g["groupName"]]])
                    if gsum != total:
                        raise SystemExit(
                            f"{cname} / {p['name']} / {bi['id']} / {cand}: "
                            f"mode split sums to {gsum} but the precinct total "
                            f"is {total}")

    def sort_key(r):
        return (r[3], int(r[6]), r[4], r[8])

    main.sort(key=sort_key)
    bymode.sort(key=lambda r: sort_key(r) + (r[14],))
    stats = {"party_filled": party_filled, "blank_pid": blank_pid,
             "unsplit_votes": unsplit_votes}
    return main, bymode, stats


def assert_sidecar_sums(main, bymode):
    def key(r):
        return (r[3], r[6], r[4], r[8])
    m = collections.Counter()
    b = collections.Counter()
    for r in main:
        m[key(r)] += int(r[11])
    for r in bymode:
        b[key(r)] += int(r[11])
    if set(m) != set(b):
        raise SystemExit(
            f"bymode sidecar covers a different set of precinct x candidate "
            f"pairs than the main file: {len(set(m) ^ set(b))} differ")
    bad = {k: (m[k], b[k]) for k in m if m[k] != b[k]}
    if bad:
        raise SystemExit(f"bymode does not sum to the main file for "
                         f"{len(bad)} pairs, e.g. {list(bad.items())[:3]}")
    print(f"  bymode sidecar: {len(bymode):,} rows over {len(b):,} pairs, "
          f"sums to the main file exactly")


def reconcile(export, main, residuals_path):
    """Compare district x candidate sums with the SoS's published totals.

    Declared, source-side shortfalls are tolerated at their declared size and
    no larger. A new gap, or a declared gap that grew, is a failure.
    """
    published = {}
    for bi in export["results"]["ballotItems"]:
        d = house_district(bi)
        if d is None:
            continue
        for bo in bi["ballotOptions"]:
            published[(d, candidate(bo["name"]))] = int(bo["voteCount"])

    got = collections.Counter()
    for r in main:
        got[(int(r[6]), r[8])] += int(r[11])

    allowed = {}
    if residuals_path and os.path.exists(residuals_path):
        decl = json.load(open(residuals_path, encoding="utf-8"))
        for e in decl.get("allowed_shortfalls", []):
            allowed[(int(e["district"]), e["candidate"])] = int(e["shortfall"])
        print(f"  declared source-side shortfalls: {len(allowed)} "
              f"(from {os.path.basename(residuals_path)})")

    if set(published) != set(got):
        raise SystemExit(
            f"district x candidate keys differ between the published totals "
            f"and the precinct rows: only published "
            f"{sorted(set(published) - set(got))}, only precincts "
            f"{sorted(set(got) - set(published))}")

    print()
    print("  CD   published   precinct-sum    diff  status")
    failures, resolved = [], []
    for d in sorted({k[0] for k in published}):
        cands = sorted(k[1] for k in published if k[0] == d)
        ps = sum(published[(d, c)] for c in cands)
        gs = sum(got[(d, c)] for c in cands)
        notes = []
        for c in cands:
            diff = published[(d, c)] - got[(d, c)]
            if diff == 0:
                continue
            tol = allowed.get((d, c))
            if tol is None:
                failures.append(f"CD{d} {c}: published {published[(d, c)]:,} "
                                f"vs precinct sum {got[(d, c)]:,} "
                                f"(diff {-diff:+,}) -- NOT DECLARED")
                notes.append(f"{c} {-diff:+} UNDECLARED")
            elif diff > tol:
                failures.append(f"CD{d} {c}: shortfall GREW to {diff} from the "
                                f"declared {tol}")
                notes.append(f"{c} -{diff} GREW (declared -{tol})")
            else:
                notes.append(f"{c} {-diff:+} declared")
        for (dd, c), tol in allowed.items():
            if dd == d and published[(d, c)] - got[(d, c)] < tol:
                resolved.append(f"CD{d} {c}: declared shortfall of {tol} is "
                                f"now {published[(d, c)] - got[(d, c)]}")
        status = "exact" if not notes else "; ".join(notes)
        print(f"  {d:<4}{ps:>11,}{gs:>14,}{gs - ps:>8}  {status}")
    print()
    for r in resolved:
        print(f"  RESOLVED: {r}")
    if failures:
        for f in failures:
            print(f"  FAIL: {f}", file=sys.stderr)
        raise SystemExit(
            f"reconciliation failed on {len(failures)} district x candidate "
            f"total(s). Nothing was written. Do NOT adjust numbers to fit: "
            f"localize the gap (compare each county's ballotOption.voteCount "
            f"with the sum of its own precinctResults), then either fix the "
            f"parse or declare the residual in the residuals file with the "
            f"evidence.")
    n_exact = sum(1 for d in {k[0] for k in published}
                  if all(published[(d, c)] == got[(d, c)]
                         for c in [k[1] for k in published if k[0] == d]))
    print(f"  reconciled: {n_exact} of {len({k[0] for k in published})} CDs "
          f"exact to the vote; {len(allowed) - len(resolved)} declared "
          f"source-side residual(s) outstanding")


def write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)
    print(f"  wrote {path}  ({len(rows):,} rows)")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export")
    ap.add_argument("census_fips")
    ap.add_argument("out_main")
    ap.add_argument("out_bymode")
    ap.add_argument("--residuals", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "_raw", "GA",
        "known_residuals.json"))
    ap.add_argument("--retrieved", default=None,
                    help="ISO-8601 UTC stamp for the retrieved column; "
                         "defaults to the export's own createdAt")
    ap.add_argument("--source-url", default=DEFAULT_SOURCE)
    a = ap.parse_args()

    if os.path.isdir(a.export):
        # A directory means "the newest stamped pull GA_fetch.py left there"
        # (GA_fetch.py stamps every pull so no snapshot is ever overwritten).
        # The retrieved column then defaults to that pull's own stamp.
        stamped = sorted(
            (m.group(1), f) for f in os.listdir(a.export)
            for m in [re.match(r"^export-.*_(\d{8}T\d{6}Z)\.json$", f)] if m)
        if not stamped:
            raise SystemExit(f"no stamped export-*_<UTC>.json in {a.export}")
        st, fname = stamped[-1]
        a.export = os.path.join(a.export, fname)
        if not a.retrieved:
            a.retrieved = (f"{st[0:4]}-{st[4:6]}-{st[6:8]}T{st[9:11]}:"
                           f"{st[11:13]}:{st[13:15]}Z")

    export = json.load(open(a.export, encoding="utf-8"))
    fips = load_fips(a.census_fips)

    retrieved = a.retrieved
    if not retrieved:
        created = (export.get("createdAt") or "")[:19]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", created):
            raise SystemExit("no --retrieved given and the export has no "
                             "usable createdAt")
        retrieved = created + "Z"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        raise SystemExit(f"--retrieved {retrieved!r} is not ISO-8601 UTC")

    el = export.get("electionName") or ""
    print(f"export: {os.path.basename(a.export)}")
    print(f"  election {el!r}, date {export.get('electionDate')}, "
          f"createdAt {export.get('createdAt')}")
    print(f"  retrieved column = {retrieved}")

    check_fips_index_trap(export, fips)
    assert_canonicalization_is_injective(export)

    main_rows, bymode_rows, stats = build(export, fips, a.source_url, retrieved)
    assert_sidecar_sums(main_rows, bymode_rows)

    total = sum(int(r[11]) for r in main_rows)
    precincts = {(r[3], r[4]) for r in main_rows}
    counties = {r[3] for r in main_rows}
    districts = {r[6] for r in main_rows}
    if len(counties) != 159:
        raise SystemExit(f"{len(counties)} counties with House rows, "
                         f"expected 159")
    if len(districts) != 14:
        raise SystemExit(f"{len(districts)} districts, expected 14")

    split = collections.defaultdict(set)
    for r in main_rows:
        split[(r[3], r[4])].add(r[6])
    n_split = sum(1 for v in split.values() if len(v) > 1)

    print(f"  rows={len(main_rows):,} precincts={len(precincts):,} "
          f"counties={len(counties)} districts={len(districts)} "
          f"total_votes={total:,}")
    print(f"  party resolved from the statewide record: {stats['party_filled']} "
          f"rows; blank precinct_id written as NA: {stats['blank_pid']} rows")
    print(f"  no mode split published: {stats['unsplit_votes']:,} votes "
          f"({stats['unsplit_votes'] / total:.2%}) carried as one "
          f"{UNSPLIT!r} row each")
    print(f"  precincts in >1 congressional district: {n_split} "
          f"(separate rows; sum, do not pair)")

    reconcile(export, main_rows, a.residuals)

    write(a.out_main, COLS, main_rows)
    write(a.out_bymode, COLS + ["mode"], bymode_rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
