#!/usr/bin/env python3
"""Build WA_2026_house_precinct.csv from the Washington SoS statewide
"Summary and Precinct Results" Excel export for the November 3, 2026 general.

    python3 -I WA_build.py [--raw-dir DIR] [--out FILE] [--retrieved ISO]

Inputs, all from _raw/WA/ as WA_fetch.py left them:

    WA_2026G_Summary_and_Precinct_Results.xlsx   precinct rows
    WA_2026_house_county_totals_published.csv    reconciliation target
    WA_2026_house_district_totals_published.csv  reconciliation target
    national_county2020.txt                      Census county FIPS
    WA_fetch_provenance.json                     source_url + retrieved

Run WA_fetch.py first.  Do NOT hand this script a blob URL you have written
down: the XLSX blobName GUID rotates on every publish and a superseded blob
URL keeps answering HTTP 200 with the OLD bytes (measured on WA: the 12:34Z
snapshot was still served intact after the 22:43Z republish, same content
type, no redirect).  source_url and retrieved come from the provenance file
WA_fetch.py writes, so the CSV records what was actually downloaded.

=========================  WHAT THIS SCRIPT REFUSES TO DO  ==================

It will not write the CSV if the data does not reconcile.  Every county x
district pair is classified by MEASUREMENT against the state's own published
county totals, never by a hard-coded county list:

    reconciled   precinct sum == published control, choice by choice
    partial      0 < precinct sum < control  (county still loading)
    unpopulated  precinct sum == 0 while control > 0
    overage      precinct sum > control      -> FATAL, that is double counting

A county is EXCLUDED from the CSV only when it is measured to be unusable:
every one of its districts is `unpopulated`, or its precinct keys are not
unique within a district.  As of 2026-11-07 that is King County alone -- it
publishes 3,685 precinct units with every value zero (Ballots Cast, each
candidate, write-in, over votes, under votes) while its county controls carry
776,627 House votes across CD 1/7/8/9, and the export strips its
split-precinct suffixes (the API keeps them: 'KIR 45-0019 (0019.309)' vs the
export's 'KIR 45-0019') leaving thousands of rows non-unique -- the script
counts them and prints the figure rather than asserting one.  Writing those
zeros would be fabricating measurements.

Because the test is a measurement, KING IS PICKED UP AUTOMATICALLY the moment
it loads precinct detail at canvass.  Nothing here needs editing for that.
The same applies to the partially loaded counties (Douglas, Asotin, Columbia
on 2026-11-07): they are KEPT verbatim and their shortfalls are reported.

=========================  DO NOT SWITCH TO THE JSON API  ===================

The ballot-item API returns the same geography but REDACTS precincts under
roughly 10 ballots cast as `voteCount: null` for every option, while this XLSX
publishes them as real integers.  null is NOT 0: coercing it loses real votes
and makes most counties miss their control by 1-30 (Snohomish CD 1: 5 such
precincts, 23 votes).  The XLSX reconciles exactly; the API cannot.
"""

import argparse
import collections
import csv
import json
import os
import re
import sys

import openpyxl

STATE = "WA"
STATE_FIPS = "53"
N_COUNTIES = 39                      # verified against Census, not inferred

OFFICE_RE = re.compile(
    r"^Congressional District (\d+) - U\.S\. Representative$", re.I)

PARTY_MAP = {
    "(prefers democratic party)": "DEM",
    "(prefers republican party)": "REP",
}

# Not a choice: a denominator.  It is one of the six Ballot Name rows per
# precinct x contest, and summing it into votes double counts the precinct.
BALLOTS_CAST = "Ballots Cast"

COLS = [
    "state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
    "district", "office", "candidate", "party", "party_raw", "votes",
    "source_url", "retrieved",
]


class BuildError(RuntimeError):
    pass


def log(msg):
    sys.stderr.write(msg + "\n")


def county_fips(path):
    out = {}
    with open(path, encoding="latin-1") as fh:
        for line in fh:
            f = line.rstrip("\n").split("|")
            if len(f) >= 5 and f[0] == STATE:
                name = f[4]
                if not name.endswith(" County"):
                    raise BuildError(f"unexpected WA county name {name!r}")
                out[name[: -len(" County")]] = f[1] + f[2]
    if len(out) != N_COUNTIES:
        raise BuildError(f"expected {N_COUNTIES} WA counties in {path}, "
                         f"found {len(out)}")
    return out


def strip_party(raw):
    """The export's Party column has a LEADING SPACE on 100 of the
    congressional rows (' (Prefers Democratic Party)').  Strip it or the party
    map misses and the build dies on an 'unmapped party'."""
    if raw is None:
        return None, False
    s = str(raw)
    t = s.strip()
    return (t or None), (t != s)


def read_precinct_rows(xlsx):
    """Yield the congressional rows from BOTH 'Precinct Results' sheets.

    The precinct data exceeds Excel's 1,048,576-row limit, so it is split
    across 'Precinct Results' and 'Precinct Results (2)'.  Reading only the
    first silently loses about half the state.
    """
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    sheets = [s for s in wb.sheetnames if s.startswith("Precinct Results")]
    if len(sheets) < 2:
        raise BuildError(
            f"only {sheets} present; the precinct data is split across two "
            "'Precinct Results' sheets and reading one loses half the state")
    log(f"precinct sheets: {sheets}")
    stripped = 0
    for sheet in sheets:
        ws = wb[sheet]
        hdr = None
        for row in ws.iter_rows(values_only=True):
            if hdr is None:
                hdr = [c for c in row[:9]]
                if hdr[:8] != ["Precinct", "County", "Office Name",
                               "Contest ID", "Ballot Name", "Choice ID",
                               "Party", "Total"]:
                    raise BuildError(f"unexpected header on {sheet!r}: {hdr}")
                continue
            if row[0] is None:
                continue
            m = OFFICE_RE.match(str(row[2]).strip())
            if not m:
                continue
            praw, was_stripped = strip_party(row[6])
            stripped += was_stripped
            yield {
                "precinct": str(row[0]),
                "county": str(row[1]),
                "district": int(m.group(1)),
                "contest_id": str(row[3]),
                "ballot_name": str(row[4]).strip(),
                "choice_id": "" if row[5] is None else str(row[5]).strip(),
                "party_raw": praw,
                # None = a BLANK cell. Since the 2026-11-25 certified-canvass
                # publish the workbook blanks every choice of a precinct with
                # under ~10 ballots (Ballots Cast stays). Never coerce to 0.
                "votes": None if row[7] is None else int(row[7]),
            }
    log(f"party strings needing whitespace strip: {stripped}")


def read_published(county_totals, district_totals):
    """Published control totals, read from the files WA_fetch.py saved.

    Returns (by_choice, by_pair, by_district) where
      by_choice[(county, district, ballot_name, choice_id)] = votes
      by_pair[(county, district)]  = candidate votes only
      by_district[district]        = candidate votes only
    """
    by_choice, by_pair, by_district = {}, collections.Counter(), \
        collections.Counter()
    n = 0
    with open(county_totals, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            county, d = r["county"], int(r["district"])
            bn, ch = r["ballot_name"].strip(), r["choice_id"].strip()
            v = int(r["total"])
            key = (county, d, bn, ch)
            if key in by_choice:
                raise BuildError(f"duplicate published row {key}")
            by_choice[key] = v
            n += 1
            if bn not in (BALLOTS_CAST, "Over Votes", "Under Votes"):
                by_pair[(county, d)] += v
                by_district[d] += v
    if not n:
        raise BuildError(f"{county_totals} carries no rows")

    # cross-check the two saved targets against each other
    dist_file = collections.Counter()
    with open(district_totals, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["ballot_name"].strip() not in (BALLOTS_CAST, "Over Votes",
                                                "Under Votes"):
                dist_file[int(r["district"])] += int(r["total"])
    if dist_file != by_district:
        bad = {d: (by_district[d], dist_file[d])
               for d in set(by_district) | set(dist_file)
               if by_district[d] != dist_file[d]}
        raise BuildError(
            "the two published reconciliation targets disagree "
            f"(district: county-file vs district-file) {bad}")
    log(f"published targets: {n} county x choice rows, "
        f"{len(by_district)} districts, "
        f"{sum(by_district.values()):,} candidate votes")
    return by_choice, by_pair, by_district


def redaction_verdict(pair, rows, by_choice):
    """'redacted' if the pair's whole shortfall is PROVEN to be blank cells.

    Measured on the 2026-11-25 publish (isOfficialResults true): 86 precincts
    with 1-8 ballots cast print a blank for EVERY choice (candidates,
    write-in, over, under) while Ballots Cast is published. The proof, all
    exact, per county x district:
      * published Ballots Cast == sum of precinct Ballots Cast;
      * no published choice is exceeded, and no choice is short where the
        pair has no blank cells for it;
      * the shortfall summed over ALL choices (Over/Under included) equals
        the Ballots Cast of the wholly blank precincts, i.e. the blanks hold
        exactly those ballots and nothing else is missing.
    Anything else stays 'partial'. The bulk export-<id>.json prints the same
    cells as 0, which is why it is not used.
    """
    county, d = pair
    bc = sum(r["votes"] for r in rows if r["ballot_name"] == BALLOTS_CAST)
    if by_choice.get((county, d, BALLOTS_CAST, "")) != bc:
        return "partial"
    got, blanks = collections.Counter(), collections.Counter()
    prec = collections.defaultdict(lambda: [0, 0, 0])   # bc, present, blank
    for r in rows:
        k = (r["ballot_name"], r["choice_id"])
        if r["ballot_name"] == BALLOTS_CAST:
            prec[r["precinct"]][0] = r["votes"]
            continue
        if r["votes"] is None:
            blanks[k] += 1
            prec[r["precinct"]][2] += 1
        else:
            got[k] += r["votes"]
            prec[r["precinct"]][1] += r["votes"]
    short_all = 0
    for (c, dd, bn, ch), pub in by_choice.items():
        if (c, dd) != pair or bn == BALLOTS_CAST:
            continue
        sh = pub - got[(bn, ch)]
        if sh < 0 or (sh > 0 and not blanks[(bn, ch)]):
            return "partial"
        short_all += sh
    if any(v[2] and v[1] for v in prec.values()):
        return "partial"                 # a precinct only partly blank
    blank_bc = sum(v[0] for v in prec.values() if v[2])
    return "redacted" if short_all == blank_bc and blank_bc > 0 else "partial"


def classify(units, by_choice, by_pair):
    """Measure every county x district pair against its published control."""
    pair_rows = collections.defaultdict(list)
    for (county, district, _precinct), rows in units.items():
        pair_rows[(county, district)].extend(rows)

    verdict = {}
    for pair, rows in pair_rows.items():
        for r in rows:
            if r["ballot_name"] == BALLOTS_CAST and r["votes"] is None:
                raise BuildError(f"{pair} {r['precinct']!r}: Ballots Cast is "
                                 "blank; redaction is only provable when it "
                                 "is published")
        got = sum(r["votes"] for r in rows
                  if r["votes"] is not None
                  and r["ballot_name"] not in (BALLOTS_CAST, "Over Votes",
                                               "Under Votes"))
        pub = by_pair.get(pair)
        if pub is None:
            raise BuildError(
                f"precinct rows for {pair} but NO published county total; "
                "the precinct sheet and the summary sheet disagree about "
                "which counties are in which district")
        if got > pub:
            state = "overage"
        elif got == pub:
            state = "reconciled"
        elif got == 0:
            state = "unpopulated"
        else:
            state = "partial"
        if state == "partial":
            state = redaction_verdict(pair, rows, by_choice)
        verdict[pair] = {"state": state, "got": got, "pub": pub,
                         "short": pub - got}

    # pairs the state publishes that have no precinct rows at all
    for pair, pub in by_pair.items():
        if pair not in verdict:
            verdict[pair] = {"state": "unpopulated", "got": 0, "pub": pub,
                             "short": pub}

    # a `reconciled` total can still hide a choice-level bug
    for pair, v in verdict.items():
        if v["state"] != "reconciled":
            continue
        got = collections.Counter()
        for r in pair_rows.get(pair, []):
            got[(r["ballot_name"], r["choice_id"])] += r["votes"]
        for (bn, ch), n in got.items():
            pub = by_choice.get((pair[0], pair[1], bn, ch))
            if pub is None:
                raise BuildError(f"{pair}: precinct choice {(bn, ch)} has no "
                                 "published counterpart")
            if pub != n:
                raise BuildError(
                    f"{pair}: totals match but choice {(bn, ch)} does not: "
                    f"precinct {n} vs published {pub}. A total that reconciles "
                    "while a choice does not is a column-alignment bug.")
    return verdict, pair_rows


def find_excluded(units, verdict):
    """Counties measured to be unusable.  No hard-coded county list."""
    by_county = collections.defaultdict(list)
    for (county, district), v in verdict.items():
        by_county[county].append(v["state"])

    dup_keys = collections.defaultdict(int)
    seen = collections.defaultdict(set)
    for (county, district, precinct), rows in units.items():
        for r in rows:
            k = (district, precinct, r["ballot_name"], r["choice_id"])
            if k in seen[county]:
                dup_keys[county] += 1
            seen[county].add(k)

    excluded = {}
    for county, states in by_county.items():
        reasons = []
        if states and all(s == "unpopulated" for s in states):
            reasons.append(
                f"every district unpopulated: precinct rows sum to 0 while "
                f"published controls carry "
                f"{sum(verdict[(county, d)]['pub'] for (c, d) in verdict if c == county):,}"
                " votes")
        if dup_keys.get(county):
            reasons.append(f"{dup_keys[county]} non-unique precinct keys "
                           "(split-precinct suffixes stripped by the export)")
        if reasons:
            excluded[county] = reasons

    # a county with duplicate keys that is NOT otherwise excludable would
    # break the schema's precinct x candidate uniqueness rule
    for county, n in dup_keys.items():
        if county not in excluded:
            raise BuildError(f"{county} has {n} non-unique precinct keys but "
                             "carries real votes; cannot write it without "
                             "violating the schema. Investigate before "
                             "forcing it through.")
    return excluded


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", default=os.path.join(here, "_raw", "WA"))
    ap.add_argument("--out", default=os.path.join(
        here, "WA_2026_house_precinct.csv"))
    ap.add_argument("--retrieved", default=None,
                    help="override the provenance file's retrieved stamp")
    ap.add_argument("--source-url", default=None,
                    help="override the provenance file's resolved blob URL "
                         "(for reproducing an earlier build only -- never to "
                         "drive a download)")
    ap.add_argument("--latest", action="store_true",
                    help="read the newest dated pull under _raw/WA "
                         "(WA_fetch.py --new-dir)")
    args = ap.parse_args()
    if args.latest:
        base = os.path.join(here, "_raw", "WA")
        ds = sorted(d for d in os.listdir(base)
                    if re.match(r"^\d{4}-\d{2}-\d{2}", d) and os.path.exists(
                        os.path.join(base, d, "WA_fetch_provenance.json")))
        if not ds:
            raise BuildError("--latest: no dated pull under _raw/WA")
        args.raw_dir = os.path.join(base, ds[-1])

    raw = args.raw_dir
    xlsx = os.path.join(raw, "WA_2026G_Summary_and_Precinct_Results.xlsx")
    fips_file = os.path.join(raw, "national_county2020.txt")
    county_totals = os.path.join(
        raw, "WA_2026_house_county_totals_published.csv")
    district_totals = os.path.join(
        raw, "WA_2026_house_district_totals_published.csv")
    prov_path = os.path.join(raw, "WA_fetch_provenance.json")

    for p in (xlsx, fips_file, county_totals, district_totals):
        if not os.path.exists(p):
            raise BuildError(f"missing input {p}; run WA_fetch.py first")

    source_url, retrieved = args.source_url, args.retrieved
    if source_url is None or retrieved is None:
        if not os.path.exists(prov_path):
            raise BuildError(
                f"missing {prov_path}; run WA_fetch.py first (it records the "
                "blob URL that was actually downloaded -- do not hard-code "
                "one, superseded blob URLs still return 200 with stale bytes)")
        prov = json.load(open(prov_path, encoding="utf-8"))
        source_url = source_url or prov["precinct_source_url"]
        retrieved = retrieved or prov["retrieved"]
        if prov.get("precinct_sha256"):
            log(f"provenance: blob {prov.get('precinct_blob_name')} "
                f"sha256 {prov['precinct_sha256'][:16]}... "
                f"publishDate {prov.get('election_publish_date')}")
    log(f"source_url  {source_url}")
    log(f"retrieved   {retrieved}")

    fips = county_fips(fips_file)
    by_choice, by_pair, by_district = read_published(
        county_totals, district_totals)

    raw_rows = list(read_precinct_rows(xlsx))
    log(f"congressional precinct rows read: {len(raw_rows)}")
    if not raw_rows:
        raise BuildError("no congressional precinct rows; refusing to write")

    units = {}
    order = []
    for r in raw_rows:
        k = (r["county"], r["district"], r["precinct"])
        if k not in units:
            units[k] = []
            order.append(k)
        units[k].append(r)

    verdict, _pair_rows = classify(units, by_choice, by_pair)
    overage = {p: v for p, v in verdict.items() if v["state"] == "overage"}
    if overage:
        raise BuildError(
            "precinct rows EXCEED the published control for "
            f"{len(overage)} county x district pair(s) -- that is double "
            f"counting, not an incomplete count: {overage}")
    if not any(v["state"] == "reconciled" for v in verdict.values()):
        raise BuildError("not one county x district pair reconciles; this is "
                         "a parse failure, not a slow count")

    excluded = find_excluded(units, verdict)
    log("")
    log("county x district classification")
    log(f"  {'county':<20}{'CD':>3}{'published':>11}{'precinct':>11}"
        f"{'short':>9}  state")
    for pair in sorted(verdict, key=lambda p: (p[0], p[1])):
        v = verdict[pair]
        mark = "  EXCLUDED" if pair[0] in excluded else ""
        if v["state"] != "reconciled" or mark:
            log(f"  {pair[0]:<20}{pair[1]:>3}{v['pub']:>11,}{v['got']:>11,}"
                f"{v['short']:>9,}  {v['state']}{mark}")
    counts = collections.Counter(v["state"] for v in verdict.values())
    log(f"  pairs: {dict(counts)}")
    for county, reasons in sorted(excluded.items()):
        log(f"  EXCLUDING {county}: " + "; ".join(reasons))

    # build
    zero_units = 0
    redacted_units = []
    out = []
    for k in order:
        county, district, precinct = k
        if county in excluded:
            continue
        rows = units[k]
        if all(r["votes"] == 0 for r in rows):
            zero_units += 1
        if any(r["votes"] is None for r in rows):
            if verdict[(county, district)]["state"] != "redacted":
                raise BuildError(f"{k}: blank cells in a pair whose shortfall "
                                 "is not proven to be redaction; refusing")
            redacted_units.append(k)
        cname = county[: -len(" County")]
        if cname not in fips:
            raise BuildError(f"county {county!r} not in the Census FIPS file")
        cf = fips[cname]
        for r in rows:
            bn = r["ballot_name"]
            if bn == BALLOTS_CAST or r["votes"] is None:
                continue                 # a blank is not a measurement
            if bn == "Under Votes":
                cand, party, praw = "Undervotes", "UNDER", "NA"
            elif bn == "Over Votes":
                cand, party, praw = "Overvotes", "OVER", "NA"
            elif bn.lower() in ("write-in", "write in"):
                cand, party, praw = "Write-in", "WRITEIN", "NA"
            else:
                praw = r["party_raw"] or "NA"
                party = PARTY_MAP.get(praw.lower())
                if party is None:
                    raise BuildError(f"unmapped party {praw!r} for {bn!r}")
                cand = bn
            out.append({
                "state": STATE,
                "state_fips": STATE_FIPS,
                "county": cname,
                "county_fips": cf,
                "precinct": precinct,
                "precinct_id": "NA",
                "district": district,
                "office": "US House",
                "candidate": cand,
                "party": party,
                "party_raw": praw,
                "votes": r["votes"],
                "source_url": source_url,
                "retrieved": retrieved,
            })
    if not out:
        raise BuildError("every county was excluded; refusing to write")

    # final identity: what is in the file plus what is short must be exactly
    # what the state published.  Catches grouping and exclusion bugs.
    written = collections.Counter()
    for r in out:
        if r["party"] not in ("UNDER", "OVER"):
            written[int(r["district"])] += r["votes"]
    missing = collections.Counter()
    for pair, v in verdict.items():
        if pair[0] in excluded:
            missing[pair[1]] += v["pub"]
        else:
            missing[pair[1]] += v["short"]
    for d in sorted(by_district):
        if written[d] + missing[d] != by_district[d]:
            raise BuildError(
                f"CD {d}: written {written[d]:,} + accounted-missing "
                f"{missing[d]:,} != published {by_district[d]:,}; the gap is "
                "not fully explained, refusing to write")

    out.sort(key=lambda r: (r["county_fips"], r["district"], r["precinct"],
                            r["party"], r["candidate"]))
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)

    log("")
    log("district reconciliation (candidate votes only)")
    log(f"  {'CD':>3}{'published':>12}{'in file':>12}{'missing':>11}{'pct':>8}")
    tp = tw = 0
    for d in sorted(by_district):
        p, wv = by_district[d], written[d]
        tp += p
        tw += wv
        log(f"  {d:>3}{p:>12,}{wv:>12,}{p - wv:>11,}"
            f"{(wv / p * 100 if p else 0):>7.2f}%")
    log(f"  {'TOT':>3}{tp:>12,}{tw:>12,}{tp - tw:>11,}"
        f"{(tw / tp * 100 if tp else 0):>7.2f}%")
    n_recon = counts["reconciled"]
    log("")
    log(f"wrote {args.out}")
    log(f"  rows {len(out):,}  precincts "
        f"{len({(r['county_fips'], r['precinct']) for r in out}):,}  "
        f"counties {len({r['county_fips'] for r in out})}  "
        f"districts {len({r['district'] for r in out})}")
    log(f"  reporting units kept with 0 ballots cast: {zero_units}")
    log(f"  small precincts blanked by the state (no rows written, their "
        f"ballots proven to be the whole shortfall of their county x "
        f"district): {len(redacted_units)}")
    log(f"  county x district pairs reconciling exactly: {n_recon} of "
        f"{len(verdict)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BuildError as exc:
        log(f"BUILD REFUSED: {exc}")
        sys.exit(2)
