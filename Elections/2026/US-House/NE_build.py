#!/usr/bin/env python3
"""Build NE_2026_house_precinct.csv from the Nebraska SoS precinct-level export.

Source: https://electionresults.nebraska.gov/resultsSW.aspx?type=CG&map=DIST
The "Precinct Level" button next to each congressional race is an ASP.NET
__doPostBack (__EVENTTARGET = ctl00$MainContent$rptRace$ctl0{N}$ctl00) that
returns "CG Results Precinct.xlsx": one worksheet per county, one column per
candidate, one row per precinct, plus a pooled "Countywide" row and a TOTALS
row. The three saved workbooks in _raw/NE/ are those responses.

Each district's workbook lists *every* precinct of *every* county that touches
the district, zero-filling the precincts that lie in the other district. Only
Polk (CD1/CD3) and Sarpy (CD1/CD2) are split, no precinct carries votes in two
districts, so the zero-filled complements are dropped by the rule in
`drop_out_of_district`. No other row is dropped and no number is altered.

Run:  python3 -I NE_build.py [stamp]
      stamp defaults to _raw/NE/LATEST (written by NE_fetch.py), else 20261107.
      Reads NE_CG_CD0{1,2,3}_precinct_<stamp>.xlsx, NE_CG_district_totals_<stamp>.csv
      and (if present) NE_meta_<stamp>.json for the retrieved time.

Reconciliation is asserted BEFORE anything is written (changed 2026-11-26; the
Nov 7 version wrote the CSV first and then reported a mismatch): every county
sheet's precinct rows must equal that sheet's own TOTALS row, and the district
x candidate sums must equal resultsCSV.aspx's published district totals.
"""
import json
import csv
import os
import re
import sys

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "NE")
OUT = os.path.join(HERE, "NE_2026_house_precinct.csv")
CENSUS = os.path.join(RAW, "national_county2020_NE.txt")

SOURCE_URL = "https://electionresults.nebraska.gov/resultsSW.aspx?type=CG&map=DIST"
RETRIEVED = "2026-11-07T21:59:00Z"   # the Nov 7 pull; newer pulls read NE_meta_<stamp>.json
STAMP = "20261107"
STATE, STATE_FIPS = "NE", "31"

# party_raw -> normalized, read off the state's own PartyCode column in
# _raw/NE/NE_CG_district_totals_20261107.csv
PARTY_NORM = {
    "REP": "REP", "DEM": "DEM", "LIB": "LIB",
    "AFP": "OTH",   # America First
    "LMN": "OTH",   # Legal Marijuana NOW
    "NWP": "OTH",   # Nebraska Workers
    "PET": "OTH",   # by petition
}


def county_fips():
    """3-digit -> 5-digit FIPS, keyed on the Census county name minus ' County'."""
    out = {}
    with open(CENSUS, encoding="utf-8") as fh:
        for line in fh:
            p = line.strip().split("|")
            if len(p) > 4 and p[0] == "NE":
                out[p[4].removesuffix(" County")] = p[1] + p[2]
    return out


def candidate_and_party():
    """(raw xlsx candidate string) -> (Last, First Middle; party_raw) per district."""
    path = os.path.join(RAW, f"NE_CG_district_totals_{STAMP}.csv")
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            d = int(r["AreaNum"].split()[-1])
            raw = r["CandidateName"]
            name = re.sub(r"\s+", " ", raw).strip()
            parts = name.split(" ")
            formatted = f"{parts[-1]}, {' '.join(parts[:-1])}" if len(parts) > 1 else name
            out[(d, raw)] = (formatted, r["PartyCode"])
    return out


def read_workbook(path, district):
    """[(county, precinct, [(cand_raw, votes)])] in sheet order."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = []
    for sheet in wb.sheetnames:
        grid = list(wb[sheet].iter_rows(values_only=True))
        header = grid[6]
        assert header[1] == "Precinct", (sheet, header)
        assert f"District {district:02d}" in (header[0] or ""), (sheet, header[0])
        cands = [c for c in header[2:] if c is not None]
        sums, totals = [0] * len(cands), None
        for row in grid[7:]:
            precinct = row[1]
            if precinct == "TOTALS":
                totals = [int(v or 0) for v in row[2:2 + len(cands)]]
                continue
            if precinct in (None, ""):
                continue
            votes = [int(v or 0) for v in row[2:2 + len(cands)]]
            sums = [a + b for a, b in zip(sums, votes)]
            rows.append((sheet, str(precinct), list(zip(cands, votes))))
        if totals is None:
            raise SystemExit(f"{os.path.basename(path)} sheet {sheet!r}: no TOTALS row")
        if totals != sums:
            raise SystemExit(f"{os.path.basename(path)} sheet {sheet!r}: precinct sums {sums} "
                             f"!= the sheet's own TOTALS row {totals}; refusing to write")
    wb.close()
    return rows


def drop_out_of_district(all_rows):
    """Drop a district's all-zero row when the same precinct has votes elsewhere.

    Those are the zero-filled complements the exporter emits for split counties.
    A precinct that is zero in every district it appears in (the 93 pooled
    "Countywide" placeholders, and Douglas 07-33) is kept -- that is a published
    measurement of zero, not an out-of-district artifact.
    """
    nonzero = {}
    for district, rows in all_rows.items():
        for county, precinct, pairs in rows:
            if sum(v for _, v in pairs):
                nonzero.setdefault((county, precinct), set()).add(district)
    kept, dropped = {}, 0
    for district, rows in all_rows.items():
        keep = []
        for county, precinct, pairs in rows:
            total = sum(v for _, v in pairs)
            elsewhere = nonzero.get((county, precinct), set()) - {district}
            if total == 0 and elsewhere:
                dropped += 1
                continue
            keep.append((county, precinct, pairs))
        kept[district] = keep
    return kept, dropped


def main():
    global STAMP, RETRIEVED
    if len(sys.argv) > 1:
        STAMP = sys.argv[1]
    elif os.path.exists(os.path.join(RAW, "LATEST")):
        STAMP = open(os.path.join(RAW, "LATEST")).read().strip()
    mp = os.path.join(RAW, f"NE_meta_{STAMP}.json")
    if os.path.exists(mp):
        m = json.load(open(mp))
        RETRIEVED = m["retrieved"]
        print(f"stamp {STAMP}: page {m.get('page_label')!r}, retrieved {RETRIEVED}", file=sys.stderr)
    fips = county_fips()
    meta = candidate_and_party()
    all_rows = {
        d: read_workbook(os.path.join(RAW, f"NE_CG_CD0{d}_precinct_{STAMP}.xlsx"), d)
        for d in (1, 2, 3)
    }
    kept, dropped = drop_out_of_district(all_rows)
    print(f"dropped {dropped} zero-filled out-of-district rows", file=sys.stderr)

    out = []
    for district in (1, 2, 3):
        for county, precinct, pairs in kept[district]:
            if county not in fips:
                raise SystemExit(f"no Census FIPS for county {county!r}")
            for cand_raw, votes in pairs:
                name, party_raw = meta[(district, cand_raw)]
                out.append({
                    "state": STATE,
                    "state_fips": STATE_FIPS,
                    "county": county,
                    "county_fips": fips[county],
                    "precinct": precinct,
                    "precinct_id": "NA",
                    "district": district,
                    "office": "US House",
                    "candidate": name,
                    "party": PARTY_NORM[party_raw],
                    "party_raw": party_raw,
                    "votes": votes,
                    "source_url": SOURCE_URL,
                    "retrieved": RETRIEVED,
                })

    # reconcile against the state's own published district totals
    published = {}
    with open(os.path.join(RAW, f"NE_CG_district_totals_{STAMP}.csv"),
              newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            d = int(r["AreaNum"].split()[-1])
            name, _ = meta[(d, r["CandidateName"])]
            published[(d, name)] = int(r["CandidateVotes"])
    built = {}
    for r in out:
        k = (r["district"], r["candidate"])
        built[k] = built.get(k, 0) + r["votes"]
    ok = True
    for k in sorted(published):
        diff = built.get(k, 0) - published[k]
        ok &= diff == 0
        print(f"  CD{k[0]} {k[1]:<24} built {built.get(k,0):>7}  "
              f"published {published[k]:>7}  diff {diff}")
    for d in (1, 2, 3):
        b = sum(v for k, v in built.items() if k[0] == d)
        p = sum(v for k, v in published.items() if k[0] == d)
        print(f"  CD{d} TOTAL built {b} published {p} diff {b - p}")
    print("RECONCILES" if ok else "MISMATCH")
    if not ok:
        print(f"refusing to write {OUT}; the previous CSV is untouched", file=sys.stderr)
        return 1
    cols = list(out[0].keys())
    with open(OUT + ".part", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    os.replace(OUT + ".part", OUT)
    print(f"wrote {len(out)} rows to {OUT}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
