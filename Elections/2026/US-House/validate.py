#!/usr/bin/env python3
"""Validate 2026 US House precinct CSVs against SCHEMA.md.

Usage:  python3 validate.py           # every state file present
        python3 validate.py NC TX     # just these
"""
import csv
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

COLS = [
    "state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
    "district", "office", "candidate", "party", "party_raw", "votes",
    "source_url", "retrieved",
]
PARTIES = {
    "DEM", "REP", "LIB", "GRN", "IND", "CON", "WFP", "NPA", "OTH",
    "WRITEIN", "UNDER", "OVER",
}
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def check(path):
    st = os.path.basename(path).split("_")[0]
    errs, warns = [], []
    with open(path, newline="", encoding="utf-8") as fh:
        rdr = csv.DictReader(fh)
        if rdr.fieldnames != COLS:
            missing = set(COLS) - set(rdr.fieldnames or [])
            extra = set(rdr.fieldnames or []) - set(COLS)
            errs.append(f"header mismatch; missing={sorted(missing)} extra={sorted(extra)}")
            return st, 0, errs, warns, {}
        rows = list(rdr)

    if not rows:
        errs.append("file has a header but no data rows")
        return st, 0, errs, warns, {}

    counties, districts, precincts, total = set(), set(), set(), 0
    pc_pairs = set()
    county_only = 0

    for i, r in enumerate(rows, start=2):
        if r["state"] != st:
            errs.append(f"line {i}: state={r['state']!r} but filename says {st}")
        if not re.fullmatch(r"\d{2}", r["state_fips"] or ""):
            errs.append(f"line {i}: state_fips={r['state_fips']!r} not 2 digits")
        if not re.fullmatch(r"\d{5}", r["county_fips"] or ""):
            errs.append(f"line {i}: county_fips={r['county_fips']!r} not 5 digits")
        elif not r["county_fips"].startswith(r["state_fips"]):
            errs.append(f"line {i}: county_fips {r['county_fips']} outside state_fips {r['state_fips']}")
        if not (r["precinct"] or "").strip():
            errs.append(f"line {i}: empty precinct")
        if not re.fullmatch(r"\d+", r["district"] or ""):
            errs.append(f"line {i}: district={r['district']!r} not an integer")
        if r["office"] != "US House":
            errs.append(f"line {i}: office={r['office']!r} expected 'US House'")
        if r["party"] not in PARTIES:
            errs.append(f"line {i}: party={r['party']!r} not in the normalized set")
        if not re.fullmatch(r"\d+", r["votes"] or ""):
            errs.append(f"line {i}: votes={r['votes']!r} not a non-negative integer")
        else:
            total += int(r["votes"])
        if not (r["source_url"] or "").startswith("http"):
            errs.append(f"line {i}: source_url is not a URL")
        # precinct_id is a JOIN KEY, not a provenance string: stray whitespace
        # there fails joins silently. `precinct` and `candidate` are kept
        # verbatim by design, so they are only warned about below.
        pid = r["precinct_id"] or ""
        if pid != pid.strip():
            errs.append(f"line {i}: precinct_id={pid!r} has leading/trailing "
                        f"whitespace (join key must be clean)")
        if not ISO.fullmatch(r["retrieved"] or ""):
            errs.append(f"line {i}: retrieved={r['retrieved']!r} not ISO-8601 UTC")

        key = (r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"])
        if key in pc_pairs:
            errs.append(f"line {i}: duplicate precinct x candidate row {key}")
        pc_pairs.add(key)

        counties.add(r["county_fips"])
        districts.add(r["district"])
        precincts.add((r["county_fips"], r["precinct"]))
        if (r["precinct_id"] or "NA") == "NA" and re.search(
            r"absentee|early|provisional|mail|transfer|federal|countywide|one.?stop",
            r["precinct"], re.I):
            county_only += int(r["votes"]) if r["votes"].isdigit() else 0

        if len(errs) > 40:
            errs.append("... further errors suppressed")
            break

    # a precinct with every candidate at zero is usually a parse failure
    by_prec = {}
    for r in rows:
        if r["votes"].isdigit():
            k = (r["county_fips"], r["precinct"])
            by_prec[k] = by_prec.get(k, 0) + int(r["votes"])
    zeros = [k for k, v in by_prec.items() if v == 0]
    if zeros:
        warns.append(f"{len(zeros)} precincts total 0 votes, e.g. {zeros[:3]}")

    # verbatim-by-design fields: report whitespace, do not fail on it
    for fld in ("precinct", "candidate", "county"):
        n = sum(1 for r in rows if (r[fld] or "") != (r[fld] or "").strip())
        if n:
            ex = next(r[fld] for r in rows
                      if (r[fld] or "") != (r[fld] or "").strip())
            warns.append(f"{n} rows have whitespace in {fld} (kept verbatim "
                         f"as provenance), e.g. {ex!r} — trim before joining")

    stats = {
        "rows": len(rows), "counties": len(counties), "districts": len(districts),
        "precincts": len(precincts), "total_votes": total,
        "county_level_share": round(county_only / total, 4) if total else None,
    }
    return st, len(rows), errs, warns, stats


def main():
    want = [a.upper() for a in sys.argv[1:]]
    paths = sorted(glob.glob(os.path.join(HERE, "*_2026_house_precinct.csv")))
    paths = [p for p in paths if not p.endswith("_bymode.csv")]
    if want:
        paths = [p for p in paths if os.path.basename(p).split("_")[0] in want]
    if not paths:
        print("no state CSVs found")
        return 0

    bad = 0
    print(f"{'ST':<4}{'rows':>8}{'prec':>7}{'cty':>5}{'cd':>4}{'votes':>12}  status")
    print("-" * 70)
    for p in paths:
        st, n, errs, warns, s = check(p)
        if errs:
            bad += 1
            print(f"{st:<4}{s.get('rows',0):>8}{s.get('precincts',0):>7}"
                  f"{s.get('counties',0):>5}{s.get('districts',0):>4}"
                  f"{s.get('total_votes',0):>12,}  FAIL")
            for e in errs:
                print(f"      ! {e}")
        else:
            print(f"{st:<4}{s['rows']:>8}{s['precincts']:>7}{s['counties']:>5}"
                  f"{s['districts']:>4}{s['total_votes']:>12,}  ok")
        for w in warns:
            print(f"      ~ {w}")

    # status files
    print()
    sd = os.path.join(HERE, "_status")
    have = {os.path.basename(p)[:-5] for p in glob.glob(os.path.join(sd, "*.json"))}
    csvs = {os.path.basename(p).split("_")[0] for p in paths}
    if csvs - have:
        print(f"CSV with no _status record: {sorted(csvs - have)}")
    for f in sorted(glob.glob(os.path.join(sd, "*.json"))):
        try:
            json.load(open(f))
        except Exception as e:
            print(f"unparseable status {os.path.basename(f)}: {e}")
            bad += 1

    print(f"\n{len(paths)} file(s), {bad} failing")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
