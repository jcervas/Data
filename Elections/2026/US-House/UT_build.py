#!/usr/bin/env python3
"""Build UT_2026_house_precinct.csv from the county spreadsheets UT_fetch.py saved.

    python3 -I UT_build.py --latest            # newest _raw/UT/<UTC>/ pull
    python3 -I UT_build.py --raw DIR --out UT_2026_house_precinct.csv

PARTIAL BY CONSTRUCTION. As of 2026-11-26 the state export carries no
precinct results, and only two of Utah's 29 counties post their official
precinct report as a spreadsheet: Davis (CD 2) and Salt Lake (CD 1, CD 4).
The other 27 post PDFs only, which are not parsed (SCHEMA.md format rule).
This script builds exactly the counties whose report it has a parser for and
refuses anything it cannot reconcile. When the export's precinctResults fill
in (the 2024 pattern), a third, export-based route should replace this.

Two parsers, one per county layout:

  Davis "SOVC Template" sheet: one grid. Row 5 names the contest above its
  first column, row 7 labels each candidate column "PARTY NAME", data rows
  carry the precinct in column B, and a 'TOTAL' row closes the grid.

  Salt Lake "Statement of Votes Cast": a paginated report exported one page
  per sheet. A US House page starts 'U.S. HOUSE DISTRICT N (Vote for 1)
  **** - Insufficient Turnout to Protect Voter Privacy'; its header row labels
  candidate columns 'NAME\\n(PARTY)', 'Total Votes', qualified and unresolved
  write-ins; 'County - Total' closes it. Precincts with too few voters print
  '****' in EVERY vote cell while 'Times Cast' stays published.

Reconciliation, all fatal:
  * every county x district x candidate precinct sum equals the report's own
    closing total row, except where '****' precincts exist;
  * where they exist, each candidate's shortfall is >= 0, appears only when
    the contest has '****' precincts, and the summed 'Total Votes' shortfall
    is no larger than those precincts' published Times Cast (they hold the
    missing votes and nothing else can) -- the redaction residual is
    measured, never filled;
  * every non-redacted precinct's candidate sum equals its own Total Votes;
  * the report's closing totals equal the state export's county figures for
    every named candidate (the export's Salt Lake CD 1 record also lists a
    generic 'Write-in' 78 that duplicates the qualified write-in Darvish 78
    and is absent from the statewide total; it is reported, not used);
  * county_fips joins on name: localResults[].id is the 3-digit FIPS in Utah,
    checked against the Census file.
"""
import argparse
import csv
import json
import os
import re
import sys

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
STATE, STATE_FIPS = "UT", "49"
REDACTED = "****"
PARTY = {"DEM": "DEM", "REP": "REP", "LIB": "LIB", "UNA": "NPA", "IAP": "OTH",
         "CON": "CON", "FWD": "OTH", "GRN": "GRN"}
COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party", "party_raw",
        "votes", "source_url", "retrieved"]


class Fail(Exception):
    pass


def need(c, msg):
    if not c:
        raise Fail(msg)


def norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().strip('"').upper()


# ------------------------------------------------------------------ Davis
def parse_davis(path):
    """-> list of (district, precinct, cand, party_raw, votes|None, times_cast),
    {(district, cand): closing total}"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    need("SOVC Template" in wb.sheetnames, f"{path}: no 'SOVC Template' sheet")
    rows = list(wb["SOVC Template"].iter_rows(values_only=True))
    hdr = next((i for i, r in enumerate(rows) if len(r) > 1 and r[1] == "Precinct"),
               None)
    need(hdr is not None, "Davis: no 'Precinct' header row")
    contest_row, label_row = rows[hdr], rows[hdr + 2]
    stats_row = rows[hdr + 1]
    tc_col = next(j for j, c in enumerate(stats_row) if c == "Total Ballots Cast")
    starts = [(j, str(c).strip()) for j, c in enumerate(contest_row)
              if c and j > 1 and str(c).strip() != "Statistics"]
    house = []
    for k, (j, name) in enumerate(starts):
        m = re.fullmatch(r"U\.S\. HOUSE DISTRICT (\d+)", name.upper())
        if m:
            end = starts[k + 1][0] if k + 1 < len(starts) else len(contest_row)
            house.append((int(m.group(1)), j, end))
    need(house, "Davis: no U.S. HOUSE DISTRICT contest in the header")
    out, closing = [], {}
    for d, j0, j1 in house:
        cands = []
        for j in range(j0, j1):
            lab = label_row[j]
            if not lab:
                continue
            p, _, n = str(lab).strip().partition(" ")
            need(p in PARTY or p.upper() == "WRITE-IN", f"Davis label {lab!r}")
            cands.append((j, norm(n), p))
        for r in rows[hdr + 3:]:
            if not r or not r[1]:
                continue
            pname = str(r[1])
            if pname == "TOTAL":
                for j, n, p in cands:
                    closing[(d, n)] = r[j]
                continue
            for j, n, p in cands:
                v = r[j]
                need(isinstance(v, int) or v == REDACTED,
                     f"Davis {pname} {n}: cell {v!r}")
                out.append((d, pname, n, p, None if v == REDACTED else v,
                            r[tc_col], None))
    need(closing, "Davis: no TOTAL row")
    return out, closing


# -------------------------------------------------------------- Salt Lake
def parse_salt_lake(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out, closing, seen = [], {}, set()
    for sn in wb.sheetnames:
        rows = list(wb[sn].iter_rows(values_only=True))
        if len(rows) < 4 or not rows[1] or not rows[1][0]:
            continue
        m = re.match(r"^U\.S\. HOUSE DISTRICT (\d+) \(Vote for\s+1\)", str(rows[1][0]))
        if not m:
            continue
        d = int(m.group(1))
        h = rows[3]
        need(h[0] == "Precinct" and h[1] == "Times Cast", f"SL {sn} header {h[:3]}")
        cols, tv_col = [], None
        for j, c in enumerate(h):
            if j < 5 or not c:
                continue
            s = str(c)
            if s.strip() == "Total Votes":
                tv_col = j
                continue
            mm = re.match(r"^(.*?)\n\((\w+)\)\s*$", s)
            if mm:
                cols.append((j, norm(mm.group(1)), mm.group(2)))
            elif "Qualified Write In" in s:
                cols.append((j, norm(s.split("\n")[0]), "WRITE-IN"))
            elif s.startswith("Unresolved"):
                cols.append((j, "WRITE-IN", "WRITE-IN"))
            else:
                raise Fail(f"SL {sn}: unrecognized column {s!r}")
        need(tv_col is not None, f"SL {sn}: no Total Votes column")
        sub = None
        done = False
        for r in rows[6:]:
            if not r or not r[0]:
                continue
            pname = str(r[0])
            if pname in ("Cumulative", "Cumulative - Total"):
                # an empty 'Cumulative' counting group: label row of '' then
                # zeros. Anything non-zero here would be votes off-precinct.
                need(all(r[j] in ("", None, 0) for j, _, _ in cols),
                     f"SL CD{d}: non-zero {pname} row {r[:16]}")
                done = True
                continue
            if pname == "Salt Lake County - Total":
                sub = {n: r[j] for j, n, _ in cols}
                done = True
                continue
            if pname == "County - Total":
                need(sub == {n: r[j] for j, n, _ in cols},
                     f"SL CD{d}: 'Salt Lake County - Total' != 'County - Total'")
                for j, n, p in cols:
                    closing[(d, n)] = r[j]
                closing[(d, "__TOTAL__")] = r[tv_col]
                continue
            need(not done, f"SL CD{d}: row {pname!r} after the totals")
            need(r[4] == pname, f"SL {sn} {pname}: precinct columns disagree")
            need((d, pname) not in seen, f"SL CD{d} {pname}: listed twice")
            seen.add((d, pname))
            vals = [r[j] for j, _, _ in cols] + [r[tv_col]]
            red = [v == REDACTED for v in vals]
            need(all(red) or not any(red),
                 f"SL CD{d} {pname}: partly redacted row {vals}")
            if not any(red):
                need(all(isinstance(v, int) for v in vals),
                     f"SL CD{d} {pname}: non-integer {vals}")
                need(sum(vals[:-1]) == vals[-1],
                     f"SL CD{d} {pname}: candidates {sum(vals[:-1])} != "
                     f"Total Votes {vals[-1]}")
            for j, n, p in cols:
                v = r[j]
                out.append((d, pname, n, p, None if v == REDACTED else v,
                            r[1], v == REDACTED))
    need(out, "Salt Lake: no U.S. HOUSE pages found")
    return out, closing


PARSERS = {"Davis County": parse_davis, "Salt Lake County": parse_salt_lake}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=None)
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "UT_2026_house_precinct.csv"))
    a = ap.parse_args()
    raw = a.raw
    if a.latest or not raw:
        base = os.path.join(HERE, "_raw", "UT")
        ds = sorted(d for d in os.listdir(base) if os.path.exists(
            os.path.join(base, d, "UT_fetch_manifest.json")))
        need(ds, "no UT_fetch.py pull under _raw/UT")
        raw = os.path.join(base, ds[-1])
    man = json.load(open(os.path.join(raw, "UT_fetch_manifest.json"), encoding="utf-8"))
    print(f"raw {raw}\n  export precinct cells {man['export_precinct_cells']}, "
          f"isOfficialResults {man['isOfficialResults']}")
    if man["export_precinct_cells"]:
        print("  NOTE: the state export now carries precinct results -- build "
              "an export route; this spreadsheet route covers 2 counties")

    cen = {}
    with open(os.path.join(raw, "national_county2020.txt"), encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="|"):
            if r["STATE"] == STATE:
                cen[r["COUNTYNAME"]] = r["STATEFP"] + r["COUNTYFP"]
    need(len(cen) == 29, f"Census: {len(cen)} Utah counties")
    exp = json.load(open(os.path.join(raw, os.path.basename(man["export_path"])),
                         encoding="utf-8"))
    exp_cty = {}
    for loc in exp["localResults"]:
        fips = STATE_FIPS + str(loc["id"]).zfill(3)
        need(cen.get(loc["name"]) == fips,
             f"export id {loc['id']} for {loc['name']} is not its Census FIPS")
        for bi in loc["ballotItems"]:
            m = re.fullmatch(r"U\.S\. House District (\d+)", str(bi["name"]).strip())
            if m:
                for o in bi["ballotOptions"]:
                    exp_cty[(loc["name"], int(m.group(1)), norm(o["name"]))] = o["voteCount"]

    rows, report = [], []
    for cty, info in sorted(man["structured_counties"].items()):
        need(cty in PARSERS, f"{cty} posted a spreadsheet this script has no "
                             f"parser for ({info['blob_name']}); add one")
        path = os.path.join(raw, "reports", info["blob_name"])
        recs, closing = PARSERS[cty](path)
        fips = cen[cty]
        got, red_tc, red_n = {}, {}, {}
        for d, p, n, party, v, tc, is_red in recs:
            if v is None:
                red_n[d] = red_n.get(d, 0) + 1
                red_tc.setdefault(d, {})[p] = tc
                continue
            got[(d, n)] = got.get((d, n), 0) + v
        for d in sorted({k[0] for k in closing}):
            short_tot = 0
            for (dd, n), pub in closing.items():
                if dd != d or n == "__TOTAL__":
                    continue
                sh = pub - got.get((d, n), 0)
                need(sh >= 0, f"{cty} CD{d} {n}: precinct rows exceed the "
                              f"report total by {-sh}")
                need(sh == 0 or red_n.get(d),
                     f"{cty} CD{d} {n}: short {sh} with no redacted precinct")
                short_tot += sh
                if n == "WRITE-IN" and exp_cty.get((cty, d, n), pub) != pub:
                    # see docstring: the export's county record lists a
                    # generic 'Write-in' equal to the qualified write-in and
                    # absent from its own statewide total; reported, not used
                    print(f"  NOTE {cty} CD{d}: export county 'Write-in' "
                          f"{exp_cty[(cty, d, n)]} vs report unresolved "
                          f"write-in {pub}; the export statewide total omits it")
                elif (cty, d, n) in exp_cty:
                    need(exp_cty[(cty, d, n)] == pub,
                         f"{cty} CD{d} {n}: report total {pub} != state "
                         f"export {exp_cty[(cty, d, n)]}")
                elif n != "WRITE-IN" or pub:
                    raise Fail(f"{cty} CD{d} {n}: not in the state export")
            tc = sum(red_tc.get(d, {}).values())
            need(short_tot <= tc, f"{cty} CD{d}: shortfall {short_tot} exceeds "
                                  f"the redacted precincts' Times Cast {tc}")
            extra = [k for k in exp_cty if k[0] == cty and k[1] == d
                     and (d, k[2]) not in closing]
            need(not extra, f"{cty} CD{d}: export options missing from the "
                            f"report: {extra}")
            report.append((cty, d, short_tot, len(red_tc.get(d, {})), tc, extra))
        for d, p, n, party, v, tc, is_red in recs:
            if v is None:
                continue
            if party == "WRITE-IN":
                cand, pc, praw = ("Write-in" if n == "WRITE-IN" else n), "WRITEIN", "NA"
            else:
                cand, pc, praw = n, PARTY[party], party
            rows.append({"state": STATE, "state_fips": STATE_FIPS,
                         "county": cty[: -len(" County")], "county_fips": fips,
                         "precinct": p, "precinct_id": "NA", "district": d,
                         "office": "US House", "candidate": cand, "party": pc,
                         "party_raw": praw, "votes": v, "source_url": info["url"],
                         "retrieved": man["retrieved"]})

    print("\n  county            CD  shortfall  redacted precincts (Times Cast)")
    for cty, d, sh, nr, tc, extra in report:
        print(f"  {cty:<17}{d:>3}{sh:>11}  {nr} ({tc})"
              + (f"   export-only options ignored: {[(k[2], exp_cty[k]) for k in extra]}"
                 if extra else ""))
    keys = [(r["county_fips"], r["precinct"], r["district"], r["candidate"]) for r in rows]
    need(len(keys) == len(set(keys)), "duplicate precinct x candidate rows")
    rows.sort(key=lambda r: (r["county_fips"], r["district"], r["precinct"], r["candidate"]))
    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"\nwrote {a.out}: {len(rows):,} rows, {sum(r['votes'] for r in rows):,} "
          f"votes, counties {sorted(man['structured_counties'])}; "
          f"PDF-only (not built): {len(man['pdf_only_counties'])}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print(f"BUILD FAILED, nothing written: {e}", file=sys.stderr)
        sys.exit(2)
