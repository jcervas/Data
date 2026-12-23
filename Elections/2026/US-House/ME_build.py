#!/usr/bin/env python3
"""Build ME_2026_house_precinct.csv from the Maine SoS tabulation workbooks.

Usage (from US-House/):

    python3 -I ME_build.py [--raw _raw/ME/<stamp>] [--out ME_2026_house_precinct.csv]

--raw defaults to the snapshot named in _raw/ME/latest.txt (ME_fetch.py).

GEOGRAPHY: the MUNICIPALITY.  Maine tabulates by municipality (and
unorganized township / plantation), not by precinct, so `precinct` is the
MUNICIPALITY string exactly as the workbook prints it ('Greenville/Twps',
'Woodstock/Milton Twp' kept verbatim).  CT and VT are the precedent for a
town reporting unit.  The CD2 workbook additionally splits a few cities into
ward units and a 'CENTRAL ABSENTEE' unit, and lists two unorganized
townships twice under the same label (two host towns report them); those
parts are SUMMED into the municipality, so CD1 and CD2 are on one footing.
precinct_id = NA (the workbooks carry no codes).

SOURCES (both read from the snapshot):
  CD1  'Rep to Congress District 1 - FINAL.xlsx'  (Sheet1)
  CD2  'Rep to Congress District 2.xlsx'          (sheet 'Final'), linked as
       "CG2 First Choice Votes".  CD2 was decided by ranked-choice tabulation;
       these are FIRST-CHOICE (round 1) tallies by municipality.  No later RCV
       round is a municipality measurement, so none is used.  The RCTab summary
       CSV's own "Round 1" differs (it advances past skipped first rankings and
       pools undeclared write-ins) and is NOT the reconciliation target.

LAYOUT: header row 'DIST, CTY, Municipality, [unit,] <candidates>, BLANK, TBC',
then a residence row and a party row (party taken from that row, verbatim).
Each county block ends in a '<CTY> Total' row; then 'STATE UOCAVA' (a real
reporting unit with no county), then 'DISTRICT 1 Total' / 'Total' and a '%'
row.  County subtotal rows and the district total are EXCLUDED from the data
and used as checks.

ASSERTED BEFORE WRITING (any failure exits non-zero, CSV untouched):
  * every data row: candidates + BLANK == TBC
  * every '<CTY> Total' row == the sum of that county's rows, every column
  * the district total row == the sum of all data rows incl. STATE UOCAVA
  * CD2 'Final' == the 'County' and 'Town' sheets of the same workbook, row
    multiset by row multiset (same units, same numbers)
  * each municipality sits in exactly one district; 16 CTY codes map 1:1 to
    the 16 Census county names by their first three letters
  * the CSV's per-district totals == the workbook total rows

COUNTY: from the workbook's own CTY abbreviation, mapped to the Census 2020
county file BY NAME (abbreviation == first three letters of exactly one
county name), never by position.  STATE UOCAVA has no county in the source;
it is emitted as county 'Statewide', county_fips '23000' (RI's 'Federal'
44000 precedent), precinct 'STATE UOCAVA', never allocated.

BLANK -> party UNDER, candidate 'BLANK' (Maine's single blank column; it does
not separate undervotes from overvotes, so no OVER row is invented).  The CD2
declared write-in candidate keeps the source's string and party_raw and gets
party WRITEIN.  TBC is a check column, not a row.
"""
import argparse, collections, csv, json, os, sys
import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id", "district",
        "office", "candidate", "party", "party_raw", "votes", "source_url", "retrieved"]
PARTY = {"Democratic": "DEM", "Republican": "REP"}
FILES = {1: ("cd1", None), 2: ("cd2_first_choice", "Final")}


def county_map(census_path, codes):
    names = {}
    for ln in open(census_path, encoding="utf-8"):
        p = ln.rstrip("\n").split("|")
        if p[0] == "ME":
            names[p[4].replace(" County", "")] = p[1] + p[2]
    if len(names) != 16:
        raise SystemExit(f"Census file has {len(names)} Maine counties")
    out = {}
    for c in codes:
        hit = [n for n in names if n[:3].upper() == c]
        if len(hit) != 1:
            raise SystemExit(f"CTY {c!r} does not match exactly one county name: {hit}")
        out[c] = (hit[0], names[hit[0]])
    return out


def read_sheet(ws, district):
    grid = list(ws.iter_rows(values_only=True))
    h = next(i for i, r in enumerate(grid) if r and r[0] == "DIST")
    hdr, party = grid[h], grid[h + 2]
    bi = hdr.index("BLANK"); ti = hdr.index("TBC")
    if ti != bi + 1:
        raise SystemExit("BLANK/TBC not adjacent")
    first = 3 if hdr[3] is not None else 4          # CD2 has an unnamed unit column
    has_unit = first == 4
    cands = [(hdr[i], party[i]) for i in range(first, bi)]
    data, ctot, dtot = [], {}, None
    for r in grid[h + 3:]:
        if all(v is None for v in r):
            continue
        dist, cty, muni = r[0], r[1], r[2]
        vals = list(r[first:ti + 1])
        if isinstance(dist, int):
            if dist != district:
                raise SystemExit(f"row in district {dist} inside the CD{district} sheet: {r}")
            if not all(isinstance(v, int) for v in vals):
                raise SystemExit(f"non-integer cell in {r}")
            if sum(vals[:-1]) != vals[-1]:
                raise SystemExit(f"candidates + BLANK != TBC in {r}")
            data.append((cty, muni, r[3] if has_unit else None, vals))
        elif dist is None and cty is None and isinstance(muni, str) and muni.endswith(" Total") \
                and len(muni.split()) == 2 and muni.split()[0] != "DISTRICT":
            ctot[muni.split()[0]] = vals
        elif dist is None and cty is None and muni in ("Total", f"DISTRICT {district} Total"):
            dtot = vals
        elif dist is None and muni == "%":
            continue
        else:
            raise SystemExit(f"unclassified row in CD{district}: {r}")
    if dtot is None:
        raise SystemExit(f"CD{district}: no district total row")
    return cands, data, ctot, dtot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw")
    ap.add_argument("--out", default=os.path.join(HERE, "ME_2026_house_precinct.csv"))
    a = ap.parse_args()
    root = os.path.join(HERE, "_raw", "ME")
    RAW = a.raw or os.path.join(root, open(os.path.join(root, "latest.txt")).read().strip())
    man = json.load(open(os.path.join(RAW, "manifest.json"), encoding="utf-8"))
    retrieved = man["retrieved"]
    print(f"snapshot {RAW}  retrieved {retrieved}")

    parsed = {}
    for d, (key, sheet) in FILES.items():
        f = man["files"][key]
        wb = openpyxl.load_workbook(os.path.join(RAW, f["file"]), data_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        cands, data, ctot, dtot = read_sheet(ws, d)
        n = len(cands) + 2
        # checks against the sheet's own subtotal rows
        by_c = collections.defaultdict(lambda: [0] * n)
        for cty, muni, unit, vals in data:
            if cty is None:
                continue
            for i, v in enumerate(vals): by_c[cty][i] += v
        if set(by_c) != set(ctot):
            raise SystemExit(f"CD{d}: counties with rows {sorted(by_c)} != subtotal rows {sorted(ctot)}")
        for c in ctot:
            if by_c[c] != ctot[c]:
                raise SystemExit(f"CD{d} {c}: rows sum {by_c[c]} != '{c} Total' {ctot[c]}")
        allsum = [sum(v[3][i] for v in data) for i in range(n)]
        if allsum != dtot:
            raise SystemExit(f"CD{d}: rows sum {allsum} != district total {dtot}")
        print(f"CD{d}: {len(data)} units; {len(ctot)} county subtotals match; district total {dtot[-1]} "
              f"(TBC) matches; candidates {[c for c, _ in cands]}")
        if d == 2:   # the same workbook's other two sheets must hold the same units
            fin = collections.Counter((c, m, u, tuple(v)) for c, m, u, v in data if c is not None)
            for other in ("County", "Town"):
                g = list(wb[other].iter_rows(values_only=True))
                oc = collections.Counter((r[2], r[3], r[4], tuple(r[5:5 + n])) for r in g
                                         if isinstance(r[1], int) and r[2])
                if oc != fin:
                    raise SystemExit(f"CD2 'Final' and '{other}' sheets disagree")
            print("CD2: 'Final' == 'County' == 'Town' sheets, unit by unit")
        parsed[d] = (cands, data, dtot, f["url"])

    codes = {c for d in parsed for c, *_ in parsed[d][1] if c is not None}
    cmap = county_map(os.path.join(HERE, "_raw", "ME", "ME_county_fips_census2020.txt"), codes)
    if len(codes) != 16:
        raise SystemExit(f"{len(codes)} CTY codes, expected 16")

    out, seen_muni = [], {}
    for d, (cands, data, dtot, url) in parsed.items():
        agg = collections.OrderedDict()
        for cty, muni, unit, vals in data:
            k = (cty, muni)
            if cty is not None and k in seen_muni and seen_muni[k] != d:
                raise SystemExit(f"{k} appears in CD{seen_muni[k]} and CD{d}")
            seen_muni[k] = d
            cur = agg.setdefault(k, [0] * len(vals))
            for i, v in enumerate(vals): cur[i] += v
        for (cty, muni), vals in agg.items():
            county, fips = cmap[cty] if cty else ("Statewide", "23000")
            for i, (cn, pr) in enumerate(cands):
                if "Write-In" in cn:
                    party = "WRITEIN"
                elif pr in PARTY:
                    party = PARTY[pr]
                else:
                    raise SystemExit(f"unmapped party {pr!r} for {cn!r}")
                out.append({"state": "ME", "state_fips": "23", "county": county, "county_fips": fips,
                            "precinct": muni, "precinct_id": "NA", "district": d, "office": "US House",
                            "candidate": cn, "party": party, "party_raw": pr or "NA",
                            "votes": vals[i], "source_url": url, "retrieved": retrieved})
            out.append({"state": "ME", "state_fips": "23", "county": county, "county_fips": fips,
                        "precinct": muni, "precinct_id": "NA", "district": d, "office": "US House",
                        "candidate": "BLANK", "party": "UNDER", "party_raw": "NA",
                        "votes": vals[len(cands)], "source_url": url, "retrieved": retrieved})

    keys = collections.Counter((r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"]) for r in out)
    dup = [k for k, v in keys.items() if v > 1]
    if dup:
        raise SystemExit(f"duplicate keys {dup[:5]}")
    ok = True
    for d, (cands, data, dtot, url) in parsed.items():
        mine = sum(r["votes"] for r in out if r["district"] == d)
        print(f"CD{d}: csv {mine}  workbook TBC {dtot[-1]}  diff {mine - dtot[-1]}")
        ok &= mine == dtot[-1]
        for i, (cn, _) in enumerate(cands + [("BLANK", None)]):
            m = sum(r["votes"] for r in out if r["district"] == d and r["candidate"] == cn)
            if m != dtot[i]:
                ok = False; print(f"   {cn}: {m} != {dtot[i]}")
    if not ok:
        raise SystemExit("*** RECONCILIATION FAILED -- CSV NOT WRITTEN ***")
    out.sort(key=lambda r: (r["district"], r["county_fips"], r["precinct"], r["candidate"]))
    tmp = a.out + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader(); w.writerows(out)
    os.replace(tmp, a.out)
    print(f"BOTH CDs RECONCILE EXACTLY. rows={len(out)} municipalities="
          f"{len({(r['county_fips'], r['precinct']) for r in out})} total={sum(r['votes'] for r in out)}")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
