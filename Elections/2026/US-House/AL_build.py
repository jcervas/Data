#!/usr/bin/env python3
"""Build AL_2026_house_precinct.csv from the SoS precinct-level results ZIP.

Usage (from US-House/):

    python3 -I AL_build.py [--raw _raw/AL/<stamp>] [--out AL_2026_house_precinct.csv]

--raw defaults to the snapshot in _raw/AL/latest.txt (AL_fetch.py).  The ZIP is
read in place (67 county .xls, BIFF, sheet 'Precinct Results').

LAYOUT (wide): row 0 = 'Contest Title', 'Party', 'Candidate', then one column
per reporting unit; each following row is contest x candidate.  Strings are
fixed-width padded (trailing spaces stripped from contest / party / candidate;
unit labels carry no padding and are kept verbatim as `precinct`).  An EMPTY
cell means the contest was not on that unit's ballot (split precincts carry
values under one CD only): it is skipped, never read as 0.  A unit that carries
the contest emits every candidate row, zeros included.

DISTRICT comes from the contest title in the file itself,
'UNITED STATES REPRESENTATIVE, <N>TH CONGRESSIONAL DISTRICT' -- never from a
precinct -> district lookup (Alabama's map changed for 2026; the file is the
authority on which units voted in which CD).

COUNTY-LEVEL UNITS: absentee and provisional ballots are reported per county,
not per precinct: ABSENTEE, PROVISIONAL (and the typo PROVSIONAL), PROVISIONAL
ABSENTEE, PROVISIONAL OFFICIAL, and Jefferson's BIRMINGHAM ABSENTEE / BESSEMER
ABSENTEE.  They are kept as their own rows with the source's label and
precinct_id NA (SCHEMA rule 3), never allocated; their share is printed.
precinct_id is NA throughout: the labels embed codes ('PREC 1010 - ...') but
the files publish no separate id column, and parsing one out would be inference.

ROWS: candidates (DEM/REP), 'Write-In' (party NON -> WRITEIN), 'Over Votes' ->
'Overvotes'/OVER, 'Under Votes' -> 'Undervotes'/UNDER.

COUNTY: from the member file name (2026_GENERAL_ELECTION-ST._CLAIR.xls ->
'ST. CLAIR'), matched to the Census 2020 county file by normalized name; the
CSV carries the Census spelling ('St. Clair', 'DeKalb').

RECONCILIATION (asserted before writing): Alabama posts no machine-readable
statewide canvass for this election.  The State Canvassing Board certified on
2026-11-23 in a 220-page SCANNED PDF with no text layer
(2026StateCertificationofGeneralElectionResults-Canvassing.pdf, US House on
document pages 17-30 = PDF pages 21-34, one 'Total' row per district).
CERTIFIED below was read off those Total rows by eye on 2026-11-26.  It is used
ONLY as a check; no number in the CSV comes from the PDF.  Every candidate and
write-in line of every CD must equal it exactly, or the build fails (if the ZIP
is ever republished with different numbers, re-read the certification and
update the table -- do not loosen the check).  Informational second check: the
county x CD sums are compared with the election-night ENR county export
(_raw/AL/enr_export/sosEnrExport_2026general.xlsx, unofficial, 11/04) and the
differences printed (they are the canvass: provisionals added, corrections).
"""
import argparse, collections, csv, json, os, re, sys, zipfile
import xlrd

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id", "district",
        "office", "candidate", "party", "party_raw", "votes", "source_url", "retrieved"]
CONTEST = re.compile(r"UNITED STATES REPRESENTATIVE, (\d+)(ST|ND|RD|TH) CONGRESSIONAL DISTRICT")
POOLED = {"ABSENTEE", "PROVISIONAL", "PROVSIONAL", "PROVISIONAL ABSENTEE", "PROVISIONAL OFFICIAL",
          "ABSENTEE PROVISIONAL", "BIRMINGHAM ABSENTEE", "BESSEMER ABSENTEE"}
SPECIAL = {"Write-In": ("Write-In", "WRITEIN"), "Over Votes": ("Overvotes", "OVER"),
           "Under Votes": ("Undervotes", "UNDER")}
# State Canvassing Board certification, 2026-11-23 (see docstring): CD -> {candidate: votes}
CERTIFIED = {
    1: {"Clyde Jones": 95812, "Jerry Carl": 137578, "Write-In": 191},
    2: {"Shomari C. Figures": 124822, "Rhett Marques": 107209, "Write-In": 339},
    3: {"Lee McInnis": 80124, "Mike Rogers": 141964, "Write-In": 306},
    4: {"Amanda N. Pusczek": 53740, "Robert B. Aderholt": 160203, "Write-In": 271},
    5: {"Andrew Sneed": 125311, "Dale W. Strong": 142386, "Write-In": 294},
    6: {"Maurice Mercer": 111203, "Gary Palmer": 150107, "Write-In": 258},
    7: {"Terri Sewell": 173034, "Ammie Akin": 75872, "Write-In": 170},
}


def norm(s):
    return re.sub(r"[^A-Z]", "", s.upper())


def last_first(name):
    p = name.split()
    if p[-1].rstrip(".") in ("Jr", "Sr", "II", "III", "IV"):
        raise SystemExit(f"suffix in {name!r}; handle explicitly")
    return f"{p[-1]}, {' '.join(p[:-1])}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw")
    ap.add_argument("--out", default=os.path.join(HERE, "AL_2026_house_precinct.csv"))
    a = ap.parse_args()
    root = os.path.join(HERE, "_raw", "AL")
    RAW = a.raw or os.path.join(root, open(os.path.join(root, "latest.txt")).read().strip())
    man = json.load(open(os.path.join(RAW, "manifest.json"), encoding="utf-8"))
    retrieved, url = man["retrieved"], man["zip"]["url"]
    census = {}
    for ln in open(os.path.join(root, "census_national_county2020.txt"), encoding="utf-8"):
        p = ln.rstrip("\n").split("|")
        if p[0] == "AL":
            nm = p[4].replace(" County", "")
            census[norm(nm)] = (nm, p[1] + p[2])
    if len(census) != 67:
        raise SystemExit(f"{len(census)} AL counties in the Census file")
    print(f"snapshot {RAW}  retrieved {retrieved}  zip Last-Modified {man['zip']['last_modified']}")

    z = zipfile.ZipFile(os.path.join(RAW, man["zip"]["file"]))
    out, seen_cty = [], set()
    tot = collections.Counter(); pooled = collections.Counter(); bycd = collections.Counter()
    cty_cd = collections.Counter(); labels_pooled = collections.Counter(); n_empty = 0
    for member in sorted(z.namelist()):
        m = re.fullmatch(r"2026_GENERAL_ELECTION-(.+)\.xls", member)
        if not m:
            raise SystemExit(f"unexpected member {member}")
        src_cty = m.group(1).replace("_", " ")
        if norm(src_cty) not in census:
            raise SystemExit(f"county {src_cty!r} not in the Census file")
        county, fips = census[norm(src_cty)]
        seen_cty.add(fips)
        sh = xlrd.open_workbook(file_contents=z.read(member)).sheet_by_index(0)
        hdr = sh.row_values(0)
        if [h.strip() for h in hdr[:3]] != ["Contest Title", "Party", "Candidate"]:
            raise SystemExit(f"{member}: unexpected header {hdr[:3]}")
        units = hdr[3:]
        if len(set(units)) != len(units) or any(not u.strip() for u in units):
            raise SystemExit(f"{member}: duplicate or empty unit labels")
        got = 0
        for r in range(1, sh.nrows):
            row = sh.row_values(r)
            cm = CONTEST.fullmatch(str(row[0]).strip())
            if not cm:
                continue
            got += 1
            d = int(cm.group(1)); praw = str(row[1]).strip(); cand = str(row[2]).strip()
            if cand in SPECIAL:
                cname, party = SPECIAL[cand]
            elif praw in ("DEM", "REP"):
                cname, party = last_first(cand), praw
            else:
                raise SystemExit(f"{member}: unmapped row {praw!r} {cand!r}")
            for u, v in zip(units, row[3:]):
                if v == "":
                    n_empty += 1; continue
                if not isinstance(v, float) or v != int(v) or v < 0:
                    raise SystemExit(f"{member}: bad cell {u!r} {cand!r} {v!r}")
                v = int(v)
                out.append({"state": "AL", "state_fips": "01", "county": county, "county_fips": fips,
                            "precinct": u, "precinct_id": "NA", "district": d, "office": "US House",
                            "candidate": cname, "party": party, "party_raw": praw or "NA", "votes": v,
                            "source_url": url, "retrieved": retrieved})
                tot[(d, cand)] += v; bycd[d] += v; cty_cd[(src_cty.upper(), d)] += v if party not in ("OVER", "UNDER") else 0
                if u.strip().upper() in POOLED:
                    pooled[d] += v; labels_pooled[u.strip()] += v
                elif re.search(r"(?i)absentee|provisional|provsional", u):
                    raise SystemExit(f"{member}: unit {u!r} looks county-level but is not in POOLED")
        if not got:
            raise SystemExit(f"{member}: no US House contest rows")
    if len(seen_cty) != 67:
        raise SystemExit(f"{len(seen_cty)} counties read")

    # a unit that carries a contest must carry every row of it
    per = collections.Counter((r["county_fips"], r["precinct"], r["district"]) for r in out)
    nrows = {d: len(CERTIFIED[d]) + 2 for d in CERTIFIED}
    bad = [k for k, v in per.items() if v != nrows[k[2]]]
    if bad:
        raise SystemExit(f"units with a partial contest: {bad[:5]}")
    keys = collections.Counter((r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"]) for r in out)
    if any(v > 1 for v in keys.values()):
        raise SystemExit("duplicate precinct x candidate keys")

    ok = True
    print("CD  certified(cands+write-in)  csv   diff   | over  under  | county-level share")
    for d in sorted(CERTIFIED):
        cert = CERTIFIED[d]
        mine = {c: tot[(d, c)] for c in cert}
        extra = {c for (dd, c) in tot if dd == d} - set(cert) - {"Over Votes", "Under Votes"}
        good = mine == cert and not extra
        ok &= good
        cs, ms = sum(cert.values()), sum(mine.values())
        print(f"{d}   {cs:>10}  {ms:>10}  {ms - cs:>5}   | {tot[(d, 'Over Votes')]:>4} {tot[(d, 'Under Votes')]:>6} "
              f"| {pooled[d] / bycd[d]:.4f}" + ("" if good else f"  MISMATCH {mine} vs {cert} extra={extra}"))
    allv = sum(bycd.values()); allp = sum(pooled.values())
    print(f"county-level (absentee/provisional) votes {allp:,} of {allv:,} = {allp / allv:.4f}; by label {dict(labels_pooled)}")
    print(f"empty (not-on-ballot) cells skipped: {n_empty}")

    enr = os.path.join(root, "enr_export", "sosEnrExport_2026general.xlsx")
    if os.path.exists(enr):
        import openpyxl
        E = collections.Counter()
        for r in list(openpyxl.load_workbook(enr, read_only=True)["AllResults"].iter_rows(values_only=True))[1:]:
            cm = CONTEST.fullmatch(str(r[5]).strip())
            if cm: E[(str(r[3]).strip().upper(), int(cm.group(1)))] += int(r[8])
        diffs = {k: cty_cd[k] - E[k] for k in set(E) | set(cty_cd) if cty_cd[k] != E[k]}
        big = sorted(diffs.items(), key=lambda kv: -abs(kv[1]))[:5]
        print(f"vs election-night ENR county export (unofficial 11/04): {len(diffs)} of {len(set(E) | set(cty_cd))} "
              f"county x CD cells differ, net {sum(diffs.values()):+,}; largest {big}")
    if not ok:
        raise SystemExit("*** RECONCILIATION FAILED -- CSV NOT WRITTEN ***")
    out.sort(key=lambda r: (r["district"], r["county_fips"], r["precinct"], r["candidate"]))
    tmp = a.out + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader(); w.writerows(out)
    os.replace(tmp, a.out)
    print(f"ALL 7 CDs EQUAL THE CERTIFIED TOTALS. rows={len(out)} units={len({(r['county_fips'], r['precinct']) for r in out})} "
          f"total={allv:,}")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
