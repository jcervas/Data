#!/usr/bin/env python3
"""Build SD_2026_house_precinct.csv from a SD_fetch.py snapshot.

    python3 -I SD_build.py <counties_dir> <statewide_xlsx> \
                           <statewide_races_html> <census_county_file> <out.csv>
    python3 -I SD_build.py --latest     # the snapshot in _raw/SD/LATEST_SNAPSHOT.txt
                                        # -> SD_2026_house_precinct.csv (pipeline form)

`retrieved` is the snapshot's own fetch_manifest.json `fetched_utc` when the
counties dir sits inside a snapshot (the Nov 7 constant otherwise).

South Dakota has ONE at-large US House seat, so district = 1 on every row.

NOTHING IS WRITTEN UNTIL ALL THREE RECONCILIATIONS PASS. The published figures
are READ OUT OF THE RAW FILES, never hard-coded:

  level 1  precinct rows  ->  each county export's own TOTALS row, all 66
  level 2  county sums    ->  the Statewide Export xlsx, all 132
                              county x candidate cells
  level 3  grand total    ->  the contest total printed on the SoS
                              statewide-races page

Party labels are likewise parsed from the statewide-races page, and county FIPS
come from the Census 2020 national county file. The only thing this script
asserts from its own knowledge is the DISPLAY form of the two candidate names
(`Last, First Middle` per SCHEMA.md); the candidate SET is cross-checked
between the exports and the SoS page, so a ballot change fails loudly instead
of being silently mislabeled.
"""
import csv
import glob
import json
import os
import re
import sys
from html import unescape

import openpyxl

CONTEST = "United States Representative"
SHEET_KEY = "United States Representat"        # xlsx sheet names truncate at 31
SOURCE_URL = "https://electionresults.sd.gov/ResultsExport.aspx"
RETRIEVED = "2026-11-07T21:57:00Z"

# SCHEMA.md asks for `Last, First Middle` where the source allows it. The
# source prints `Marty  Jackley ` (doubled inner space, trailing space), so the
# inversion is ours; the party beside it is NOT -- that is read from the SoS
# page below. Any candidate on the ballot that is missing here aborts the run.
DISPLAY = {
    "Marty Jackley": "Jackley, Marty",
    'Nicole "Nikki" Gronli': 'Gronli, Nicole "Nikki"',
}

PARTY_NORM = {
    "Republican": "REP", "Democratic": "DEM", "Democrat": "DEM",
    "Libertarian": "LIB", "Independent": "IND", "Green": "GRN",
    "Constitution": "CON", "No Party Affiliation": "NPA",
    "Nonpartisan": "NPA", "Write-in": "WRITEIN",
}

# South Dakota's 66 counties. An "odd 46003-46137" rule ALONE GETS THIS WRONG:
# the range also contains 46113 (Shannon, renamed and renumbered), 46131
# (Washabaugh, dissolved into Jackson) and 46133 (Washington, dissolved), none
# of which exist; and Oglala Lakota is the EVEN 46102. So: odd 46003..46137,
# minus {46113, 46131, 46133}, plus {46102} = 66. Asserted against the Census
# file rather than used in place of it.
EXPECTED_FIPS = (
    {f"46{n:03d}" for n in range(3, 138, 2)} - {"46113", "46131", "46133"}
) | {"46102"}
assert len(EXPECTED_FIPS) == 66


def squash(s):
    """Collapse the export's doubled inner spaces and trailing space."""
    return re.sub(r"\s+", " ", str(s)).strip()


def die(msg):
    sys.exit(f"\nRECONCILIATION FAILED -- nothing written.\n{msg}\n")


# --------------------------------------------------------------------------- #
# authoritative county FIPS
# --------------------------------------------------------------------------- #
def load_fips(path):
    fips = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) < 5 or p[0] != "SD":
                continue
            fips[re.sub(r"\s+County$", "", p[4]).strip()] = p[1] + p[2]
    if len(fips) != 66:
        die(f"Census file gave {len(fips)} SD counties, expected 66: {path}")
    if set(fips.values()) != EXPECTED_FIPS:
        die("Census SD county FIPS set does not match the expected 66.\n"
            f"  only in Census:   {sorted(set(fips.values()) - EXPECTED_FIPS)}\n"
            f"  only in expected: {sorted(EXPECTED_FIPS - set(fips.values()))}")
    return fips


# --------------------------------------------------------------------------- #
# party + published contest total, parsed from the SoS statewide-races page
# --------------------------------------------------------------------------- #
def load_published(path):
    """Parse the US Representative block out of resultsSW.aspx?type=SWR.

    Page shape, per contest:
        <div class="display-results-box-a"><h1>Contest title</h1>
        ... per candidate:
            <div class="display-results-box-d"><h1>Name</h1>
                                               <h2 class="Party">Party</h2>
            <div class="display-results-box-f"><h1>123,456</h1>
        ... <div class="display-results-box-total"><h2>305,585</h2>
        ... <input ... onclick="BuildCounty('SWR', '<contestid>', ...)
    The trailing contest id is the same id that prefixes the xlsx sheet name,
    which is how the HTML parse is tied to the workbook parse.
    """
    raw = open(path, encoding="utf-8", errors="replace").read()
    blocks = re.split(r'(?is)<div\s+class="display-results-box-a"\s*>', raw)
    hits = []
    for blk in blocks[1:]:
        title = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", blk)
        if not title or squash(unescape(re.sub(r"(?s)<[^>]+>", "", title.group(1)))) != CONTEST:
            continue
        cands = []
        for m in re.finditer(
                r'(?is)<div\s+class="col display-results-box-d"\s*>\s*<h1[^>]*>'
                r"(.*?)</h1>\s*<h2[^>]*>(.*?)</h2>.*?"
                r'<div\s+class="col display-results-box-f"\s*>\s*<h1[^>]*>'
                r"(.*?)</h1>", blk):
            nm = squash(unescape(re.sub(r"(?s)<[^>]+>", "", m.group(1))))
            pt = squash(unescape(re.sub(r"(?s)<[^>]+>", "", m.group(2))))
            vt = int(re.sub(r"[^\d]", "", unescape(m.group(3))) or 0)
            cands.append((nm, pt, vt))
        tot = re.search(r'(?is)display-results-box-total"\s*>\s*<h2[^>]*>(.*?)</h2>', blk)
        cid = re.search(r"BuildCounty\('SWR',\s*'(\d+)'", blk)
        hits.append({
            "candidates": cands,
            "contest_total": int(re.sub(r"[^\d]", "", unescape(tot.group(1)))) if tot else None,
            "contest_id": cid.group(1) if cid else None,
        })
    if len(hits) != 1:
        die(f"found {len(hits)} '{CONTEST}' blocks on the statewide-races page, "
            f"expected exactly 1: {path}")
    pub = hits[0]
    if not pub["candidates"] or pub["contest_total"] is None:
        die(f"could not parse candidates/total from {path}")
    return pub


# --------------------------------------------------------------------------- #
# the county exports
# --------------------------------------------------------------------------- #
def read_county(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = [n for n in wb.sheetnames if SHEET_KEY in n]
        if len(sheets) != 1:
            die(f"{path}: sheets matching {SHEET_KEY!r} = {sheets}, expected 1")
        grid = [r for r in wb[sheets[0]].iter_rows(values_only=True)]
        sheet_name = sheets[0]
    finally:
        wb.close()

    # The county name is read from the sheet's OWN header block, not from the
    # filename -- that makes the file -> county mapping self-verifying.
    cname = None
    for r in grid[:8]:
        if r and r[0] and str(r[0]).strip().endswith(" County"):
            cname = re.sub(r"\s+County$", "", str(r[0]).strip())
            break
    if cname is None:
        die(f"{path}: no '<Name> County' line in the sheet header block")

    hi = [i for i, r in enumerate(grid) if r and r[0] and CONTEST in str(r[0])]
    if len(hi) != 1:
        die(f"{path}: {len(hi)} header rows naming {CONTEST!r}, expected 1")
    hdr = grid[hi[0]]
    if squash(hdr[1]) != "Precinct":
        die(f"{path}: column 2 header is {squash(hdr[1])!r}, expected 'Precinct' "
            f"-- this looks like a county-level sheet, not precinct detail")
    cands = [squash(c) for c in hdr[2:] if c is not None]

    units, totals = [], None
    for r in grid[hi[0] + 1:]:
        if r[1] is None:
            continue
        label = str(r[1]).rstrip()          # printed name; only trailing ws dropped
        vals = {c: int(r[2 + j] or 0) for j, c in enumerate(cands)}
        if label.strip().upper() == "TOTALS":
            totals = vals
        else:
            units.append((label, vals))
    if totals is None:
        die(f"{path}: no TOTALS row -- level-1 reconciliation impossible")
    # contest id prefixing the sheet name, e.g. '14869United States Representat'
    cid = re.match(r"^(\d+)", sheet_name)
    return cname, cands, units, totals, (cid.group(1) if cid else None)


def read_statewide(path):
    """The county-level control export. Returns {(county, candidate): votes}."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = [n for n in wb.sheetnames if SHEET_KEY in n]
        if len(sheets) != 1:
            die(f"{path}: sheets matching {SHEET_KEY!r} = {sheets}, expected 1")
        grid = [r for r in wb[sheets[0]].iter_rows(values_only=True)]
        sheet_name = sheets[0]
    finally:
        wb.close()
    hi = [i for i, r in enumerate(grid) if r and r[0] and CONTEST in str(r[0])][0]
    hdr = grid[hi]
    if squash(hdr[1]) != "County":
        die(f"{path}: column 2 header is {squash(hdr[1])!r}, expected 'County' "
            f"-- this is not the statewide export")
    cands = [squash(c) for c in hdr[2:] if c is not None]
    cells, totals = {}, None
    for r in grid[hi + 1:]:
        if r[1] is None:
            continue
        # the statewide sheet labels Brookings 'Brookings (Vote Center)'; the
        # suffix is stripped for the cross-check only and never written out
        cn = re.sub(r"\s*\(Vote Center\)\s*$", "", str(r[1])).strip()
        vals = {c: int(r[2 + j] or 0) for j, c in enumerate(cands)}
        if cn.upper() == "TOTALS":
            totals = vals
        else:
            for c, v in vals.items():
                cells[(cn, c)] = v
    cid = re.match(r"^(\d+)", sheet_name)
    return cells, totals, (cid.group(1) if cid else None)


# --------------------------------------------------------------------------- #
def main():
    global RETRIEVED
    if sys.argv[1:] == ["--latest"]:
        here = os.path.dirname(os.path.abspath(__file__))
        raw = os.path.join(here, "_raw", "SD")
        snap = os.path.join(raw, "snapshots", open(os.path.join(raw, "LATEST_SNAPSHOT.txt")).read().strip())
        sys.argv[1:] = [os.path.join(snap, "counties"), os.path.join(snap, "Statewide_Results.xlsx"),
                        os.path.join(snap, "statewide_races_page.html"),
                        os.path.join(snap, "census_national_county2020.txt"),
                        os.path.join(here, "SD_2026_house_precinct.csv")]
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    cdir, sw_xlsx, races_html, census, out_csv = sys.argv[1:6]
    man = os.path.join(os.path.dirname(os.path.abspath(cdir)), "fetch_manifest.json")
    if os.path.exists(man):
        st = json.load(open(man))["fetched_utc"]          # e.g. 20261126T215850Z
        RETRIEVED = f"{st[0:4]}-{st[4:6]}-{st[6:8]}T{st[9:11]}:{st[11:13]}:{st[13:15]}Z"
    print(f"retrieved {RETRIEVED}")

    fips = load_fips(census)
    pub = load_published(races_html)

    # candidate set and party, from the SoS page
    party_of = {}
    for nm, pt, _ in pub["candidates"]:
        if pt not in PARTY_NORM:
            die(f"unknown party string {pt!r} for {nm!r} on the statewide-races "
                f"page -- add it to PARTY_NORM deliberately")
        party_of[nm] = (PARTY_NORM[pt], pt)
    missing = set(party_of) - set(DISPLAY)
    if missing:
        die(f"candidate(s) on the ballot with no display name mapping: "
            f"{sorted(missing)} -- the ballot changed; set DISPLAY deliberately "
            f"rather than guessing a name inversion")

    paths = sorted(glob.glob(os.path.join(cdir, "*.xlsx")))
    if len(paths) != 66:
        die(f"{len(paths)} county xlsx in {cdir}, expected 66")

    rows = []
    county_totals, seen, contest_ids = {}, set(), set()
    for p in paths:
        cname, cands, units, totals, cid = read_county(p)
        contest_ids.add(cid)
        if cname not in fips:
            die(f"{p}: in-sheet county {cname!r} is not a Census SD county")
        if cname in seen:
            die(f"{p}: county {cname!r} appears twice across the exports")
        seen.add(cname)
        if set(cands) != set(party_of):
            die(f"{p}: candidate columns {cands} do not match the SoS page's "
                f"candidate set {sorted(party_of)}")
        county_totals[cname] = {squash(c): v for c, v in totals.items()}
        for label, vals in units:
            for c in cands:
                pnorm, praw = party_of[c]
                rows.append({
                    "state": "SD", "state_fips": "46",
                    "county": cname, "county_fips": fips[cname],
                    "precinct": label, "precinct_id": "NA",
                    "district": "1", "office": "US House",
                    "candidate": DISPLAY[c], "party": pnorm, "party_raw": praw,
                    "votes": str(vals[c]),
                    "source_url": SOURCE_URL, "retrieved": RETRIEVED,
                })
    if len(seen) != 66:
        die(f"{len(seen)} distinct counties, missing "
            f"{sorted(set(fips) - seen)}")
    if {r["county_fips"] for r in rows} != EXPECTED_FIPS:
        die("emitted county_fips set != the expected 66 SD FIPS")

    # ---- SUMMING RULE, not a special case ------------------------------- #
    # Two reporting units in one county may be printed under an IDENTICAL
    # name. SCHEMA.md: the parts of a split reporting unit are SUMMED, never
    # dropped -- a bijective matcher pairs one part, drops the rest, and
    # reports a clean join. This fold is unconditional and applies to any such
    # collision, which is why it is written as a rule over all rows and not as
    # an exception for the one county that currently trips it (Oglala Lakota
    # prints 'Sacred Heart Church Hall' twice, one of the two zero in every
    # contest on the sheet: 0+74 and 0+722).
    folded, order, collisions = {}, [], {}
    for r in rows:
        key = (r["county_fips"], r["precinct"], r["candidate"])
        if key in folded:
            folded[key]["votes"] = str(int(folded[key]["votes"]) + int(r["votes"]))
            collisions[(r["county"], r["precinct"])] = \
                collisions.get((r["county"], r["precinct"]), 1) + 1
        else:
            folded[key] = r
            order.append(key)
    rows = [folded[k] for k in order]

    # ---- level 1: precinct rows -> each county's own TOTALS row ---------- #
    l1 = []
    per_county = {}
    for r in rows:
        per_county.setdefault(r["county"], {}).setdefault(r["candidate"], 0)
        per_county[r["county"]][r["candidate"]] += int(r["votes"])
    for cname, printed in county_totals.items():
        want = {DISPLAY[c]: v for c, v in printed.items()}
        if per_county.get(cname) != want:
            l1.append((cname, per_county.get(cname), want))
    if l1:
        die("LEVEL 1: precinct rows do not sum to the county export's own "
            "TOTALS row in %d county/counties:\n%s"
            % (len(l1), "\n".join(f"  {c}: rows={a} TOTALS={b}" for c, a, b in l1)))

    # ---- level 2: county sums -> the Statewide Export, all 132 cells ----- #
    sw_cells, sw_totals, sw_cid = read_statewide(sw_xlsx)
    sw = {(cn, DISPLAY[c]): v for (cn, c), v in sw_cells.items()}
    mine = {(cname, cand): v
            for cname, d in per_county.items() for cand, v in d.items()}
    if set(sw) != set(mine):
        die("LEVEL 2: county x candidate cell sets differ from the Statewide "
            f"Export.\n  only in statewide: {sorted(set(sw) - set(mine))[:10]}\n"
            f"  only in mine:      {sorted(set(mine) - set(sw))[:10]}")
    l2 = [(k, sw[k], mine[k]) for k in sorted(sw) if sw[k] != mine[k]]
    if l2:
        die("LEVEL 2: %d of %d county x candidate cells disagree with the "
            "Statewide Export:\n%s"
            % (len(l2), len(sw),
               "\n".join(f"  {k}: statewide={a} mine={b}" for k, a, b in l2)))

    # ---- level 3: grand total -> the published contest total ------------- #
    by_cand = {}
    for r in rows:
        by_cand[r["candidate"]] = by_cand.get(r["candidate"], 0) + int(r["votes"])
    pub_by_cand = {DISPLAY[nm]: v for nm, _, v in pub["candidates"]}
    if by_cand != pub_by_cand:
        die("LEVEL 3: per-candidate totals disagree with the SoS statewide-races "
            f"page.\n  mine={by_cand}\n  published={pub_by_cand}")
    grand = sum(by_cand.values())
    if grand != pub["contest_total"]:
        die(f"LEVEL 3: grand total {grand:,} != published contest total "
            f"{pub['contest_total']:,}")
    if sw_totals is not None:
        swt = {DISPLAY[c]: v for c, v in sw_totals.items()}
        if swt != by_cand:
            die(f"LEVEL 3: Statewide Export TOTALS row {swt} != {by_cand}")

    # ---- all three passed: NOW write -------------------------------------- #
    COLS = ["state", "state_fips", "county", "county_fips", "precinct",
            "precinct_id", "district", "office", "candidate", "party",
            "party_raw", "votes", "source_url", "retrieved"]
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    # ---- pooled-absentee share, computed and printed every run ----------- #
    # SCHEMA rule 3: countywide pooled units keep the source's own label, are
    # their own precinct, and are NEVER allocated across precincts.
    pooled_pat = re.compile(
        r"absentee|early|provisional|mail|transfer|federal|countywide|one.?stop", re.I)
    pooled, pooled_zero = {}, []
    for r in rows:
        if pooled_pat.search(r["precinct"]):
            k = (r["county"], r["precinct"])
            pooled[k] = pooled.get(k, 0) + int(r["votes"])
    for k, v in pooled.items():
        if v == 0:
            pooled_zero.append(k)

    nprec = len({(r["county_fips"], r["precinct"]) for r in rows})
    report = {
        "out": os.path.abspath(out_csv),
        "rows": len(rows), "counties": len(seen), "precinct_units": nprec,
        "districts": ["1 (at-large)"],
        "contest_id_in_county_sheets": sorted(x for x in contest_ids if x),
        "contest_id_statewide_sheet": sw_cid,
        "contest_id_on_sos_page": pub["contest_id"],
        "by_candidate": by_cand,
        "grand_total": grand,
        "published_contest_total": pub["contest_total"],
        "reconciliation": {
            "level_1_precincts_to_county_TOTALS": f"exact, {len(county_totals)}/66 counties",
            "level_2_counties_to_statewide_export": f"exact, {len(sw)}/{len(sw)} cells",
            "level_3_grand_total_to_sos_page": "exact",
        },
        "duplicate_label_units_summed": {
            f"{c}|{p}": n for (c, p), n in collisions.items()},
        "pooled_countywide_units": {
            "n_units": len(pooled),
            "n_counties": len({c for c, _ in pooled}),
            "votes": sum(pooled.values()),
            "share_of_state_total": round(sum(pooled.values()) / grand, 4),
            "zero_vote_units_verified_in_source": [f"{c}|{p}" for c, p in pooled_zero],
            "by_unit": {f"{c}|{p}": v
                        for (c, p), v in sorted(pooled.items(), key=lambda x: -x[1])},
        },
    }
    print(json.dumps(report, indent=2))
    print("\nall three reconciliation levels exact; CSV written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
