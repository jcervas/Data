#!/usr/bin/env python3
"""Build OK_2026_house_precinct.csv (+ bymode sidecar) from the Oklahoma State
Election Board's own statewide precinct-level CSV export.

    python3 -I OK_build.py <raw_dir> <out_dir> [elecdate]

Inputs are whatever OK_fetch.py last wrote to <raw_dir> (default elecdate
20261103):

    <raw_dir>/extract/<ed>_PrecinctResults.csv   the deliverable
    <raw_dir>/extract/<ed>_CountyResults.csv     control: county-code check
    <raw_dir>/<ed>_StateResults.csv              control: reconciliation
    <raw_dir>/census_national_county2020.txt     authority for county FIPS

See OK_fetch.py for how those are obtained (the endpoint, the public client
credential, and the leading status flag that has to be stripped off the token).

NOTHING IS WRITTEN UNLESS EVERY CHECK PASSES.  In order:
  1. all 77 county codes verified against the county-level extract,
  2. per-row mode totals verified (absmail + early + elecday == total),
  3. precinct rows reconciled to the published race-level extract for all
     5 districts and all 14 candidates,
  4. bymode sidecar reconciled key-for-key to the main rows.
A failure at any step raises and leaves the existing CSVs untouched.
"""

import collections
import csv
import os
import sys

RETRIEVED = None   # set in main() from the newest snapshot manifest whose
                   # extract is byte-identical to the canonical one (was the
                   # literal "2026-11-07T21:54:25Z" until 2026-11-26)


def retrieved_from_snapshots(raw, ed):
    """Earliest snapshot whose precinct CSV member equals the canonical extract:
    the time these exact numbers were first retrieved."""
    import hashlib, json, re, zipfile
    canon = os.path.join(raw, "extract", f"{ed}_PrecinctResults.csv")
    want = hashlib.sha256(open(canon, "rb").read()).hexdigest()
    snaps = os.path.join(raw, "snapshots")
    for d in sorted(os.listdir(snaps)):
        if not d.startswith(ed + "_"):
            continue
        z = os.path.join(snaps, d, f"{ed}_PrecinctResults_csv.zip")
        m = os.path.join(snaps, d, "manifest.json")
        if not (os.path.exists(z) and os.path.exists(m)):
            continue
        with zipfile.ZipFile(z) as zf:
            got = hashlib.sha256(zf.read(f"{ed}_PrecinctResults.csv")).hexdigest()
        if got == want:
            st = json.load(open(m))["retrieved_utc"]
            g = re.match(r"^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$", st)
            return "%s-%s-%sT%s:%s:%sZ" % g.groups()
    sys.exit("no snapshot under _raw/OK/snapshots/ matches the canonical extract; "
             "re-run OK_fetch.py")

# ---------------------------------------------------------------------------
# COUNTY CODE -> FIPS.  Derived in code, never baked in as a table.
#
# Oklahoma's 2-digit election-board county code is the county's alphabetical
# rank, and that is also the county's rank in the Census FIPS sequence
# (40001..40153, odd, 77 counties).  So code n <-> the nth OK row of the Census
# county file.
#
# THE TRAP: the collation treats "Mc" as "Mac", so the Mc- counties sort BEFORE
# Major and Marshall:
#       44/40087 McClain   45/40089 McCurtain   46/40091 McIntosh
#       47/40093 Major     48/40095 Marshall
# A plain string sort puts Major and Marshall first and silently shifts five
# counties onto each other's precincts.  Taking the order from the Census file
# as published gets this right, because Census uses the same collation -- which
# is exactly why the order is read from that file instead of being sorted here,
# and why verify_counties() below proves the result against the SEB's own
# county-level numbers rather than trusting the rule.
#
# NAME SPELLING: the SEB prints "LEFLORE" where Census prints "Le Flore".  Per
# SCHEMA the state's spelling is kept ("Leflore"), so county NAMES differ from
# Census for that one county -- downstream joins must go on county_fips, never
# on the name.  Mc- names are given conventional capitalization rather than
# naive title case ("McClain", not "Mcclain").
# ---------------------------------------------------------------------------
PRINTED = {
    "LEFLORE": "Leflore", "MCCLAIN": "McClain", "MCCURTAIN": "McCurtain",
    "MCINTOSH": "McIntosh", "ROGER MILLS": "Roger Mills",
}


def county_map(census_path):
    """{'01': ('Adair', '40001'), ...} in Census publication order."""
    out = {}
    rank = 0
    for line in open(census_path, encoding="utf-8"):
        f = line.rstrip("\n").split("|")
        if len(f) < 5 or f[0] != "OK":
            continue
        rank += 1
        nm = f[4][:-7] if f[4].endswith(" County") else f[4]
        out["%02d" % rank] = (PRINTED.get(nm.upper(), nm), f[1] + f[2])
    if len(out) != 77:
        raise AssertionError(f"expected 77 OK counties in the Census file, got {len(out)}")
    # Anchors that pin both ends and the whole Mc/Ma region.
    for code, fips in [("01", "40001"), ("44", "40087"), ("45", "40089"),
                       ("46", "40091"), ("47", "40093"), ("48", "40095"),
                       ("55", "40109"), ("72", "40143"), ("77", "40153")]:
        if out[code][1] != fips:
            raise AssertionError(f"county code {code} -> {out[code]}, expected FIPS {fips}")
    return out


# --- candidates: explicit map, no name-splitting heuristic ------------------
# The source prints "FIRST LAST" in capitals.  Parsing that into "Last, First"
# generically is where the middle initials ("FRANK D. LUCAS", "ROBERT P. HENRI")
# and any future compound surname would go wrong, so all 14 are spelled out.
CAND = {
    "MARK TEDFORD":    "Tedford, Mark",
    "JOHN CROISANT":   "Croisant, John",
    "JOSH BRECHEEN":   "Brecheen, Josh",
    "BRANDON WADE":    "Wade, Brandon",
    "RONNIE HOPKINS":  "Hopkins, Ronnie",
    "FRANK D. LUCAS":  "Lucas, Frank D.",
    "SUZIE BYRD":      "Byrd, Suzie",
    "TOM COLE":        "Cole, Tom",
    "MITCHELL JACOB":  "Jacob, Mitchell",
    "ROCCO BONACCI":   "Bonacci, Rocco",
    "STEPHANIE BICE":  "Bice, Stephanie",
    "JENA NELSON":     "Nelson, Jena",
    "ROBERT P. HENRI": "Henri, Robert P.",
    "AUSTIN NIEVES":   "Nieves, Austin",
}
PARTY = {"REP": "REP", "DEM": "DEM", "IND": "IND", "LIB": "LIB"}

COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]
MODES = [(11, "ABSENTEE"), (12, "EARLY"), (13, "ELECTION DAY")]
HOUSE = "FOR UNITED STATES REPRESENTATIVE DISTRICT "

PRECINCT_HEADER = [
    "elec_date", "precinct", "entity_description", "race_number",
    "race_description", "race_party", "tot_race_prec", "race_prec_reporting",
    "cand_number", "cand_name", "cand_party", "cand_absmail_votes",
    "cand_early_votes", "cand_elecday_votes", "cand_tot_votes",
    "race_county_owner",
]
# Both extracts put cand_tot_votes last-but-one; the precinct file has an extra
# leading `precinct` column, so its indexes run one higher than the county file's.
P_TOT, C_TOT = 14, 14
P_RACE, C_RACE = 3, 3
P_CAND, C_CAND = 8, 8


def rows_of(path, header=None):
    rdr = csv.reader(open(path, newline="", encoding="utf-8-sig"))
    hdr = next(rdr)
    if header is not None and hdr[:len(header)] != header:
        raise AssertionError(f"{os.path.basename(path)} header changed:\n"
                             f"  got  {hdr[:len(header)]}\n  want {header}")
    # Every line in these exports ends with a trailing comma, so most parse to
    # one field more than the header declares.  Harmless; indexes are fixed.
    return hdr, list(rdr)


def verify_counties(prec_rows, county_path, cmap):
    """Prove the code -> county assignment instead of trusting the rank rule.

    The county-level extract prints county NAMES but no codes; the precinct
    extract prints CODES but no names.  For each of the 77 counties, require
    that the two agree on (a) the exact set of race_numbers held in that county
    and (b) every single candidate's county-wide total.  That pins each code to
    a name with no room for an off-by-five Mc/Ma shift to survive.
    """
    _, crows = rows_of(county_path)
    cl_races = collections.defaultdict(set)
    cl_tot = {}
    for x in crows:
        cl_races[x[1]].add(x[C_RACE])
        cl_tot[(x[1], x[C_RACE], x[C_CAND])] = int(x[C_TOT])

    pl_races = collections.defaultdict(set)
    pl_tot = collections.Counter()
    for x in prec_rows:
        code = x[1][:2]
        pl_races[code].add(x[P_RACE])
        pl_tot[(code, x[P_RACE], x[P_CAND])] += int(x[P_TOT])

    bad = []
    for code, (name, _fips) in sorted(cmap.items()):
        key = name.upper()
        if key not in cl_races:                 # e.g. "Leflore" -> "LEFLORE"
            key = name.upper().replace(" ", "")
        if key not in cl_races:
            bad.append((code, name, "county name absent from the county extract"))
            continue
        if cl_races[key] != pl_races[code]:
            bad.append((code, name, "race sets differ"))
            continue
        diff = [k for k in cl_tot if k[0] == key
                and cl_tot[k] != pl_tot[(code, k[1], k[2])]]
        if diff:
            bad.append((code, name, f"{len(diff)} candidate county totals differ"))
    if bad:
        raise AssertionError("county code -> county verification FAILED:\n  "
                             + "\n  ".join(map(str, bad)))
    print(f"counties: 77/77 codes verified against {os.path.basename(county_path)} "
          f"by exact race-set and every candidate's county total")


def published(state_path):
    """{(district, candidate): votes} from the SEB's race-level extract.

    Read from the raw directory every run -- never hard-coded -- so that a
    certified re-pull reconciles against the certified published totals.
    """
    _, srows = rows_of(state_path)
    pub = {}
    for x in srows:
        if x[3].startswith(HOUSE):
            pub[(int(x[3].rsplit(" ", 1)[1]), CAND[x[8]])] = int(x[13])
    if not pub:
        raise AssertionError(f"no US House races found in {os.path.basename(state_path)}")
    return pub


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    raw, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    ed = sys.argv[3] if len(sys.argv) > 3 else "20261103"
    global RETRIEVED
    RETRIEVED = retrieved_from_snapshots(raw, ed)
    prec_path = os.path.join(raw, "extract", f"{ed}_PrecinctResults.csv")
    county_path = os.path.join(raw, "extract", f"{ed}_CountyResults.csv")
    state_path = os.path.join(raw, f"{ed}_StateResults.csv")
    census_path = os.path.join(raw, "census_national_county2020.txt")
    for p in (prec_path, county_path, state_path, census_path):
        if not os.path.exists(p):
            sys.exit(f"missing input {p}\nrun:  python3 -I OK_fetch.py {ed}")

    src_url = f"https://results.okelections.gov/OKERS/enrapi/GetExtract/PLCSV/{ed}"
    cmap = county_map(census_path)
    _, prec_rows = rows_of(prec_path, PRECINCT_HEADER)
    print(f"source: {os.path.basename(prec_path)}  {len(prec_rows):,} data rows")

    # CHECK 1 -- county codes, before any of them is used to stamp county_fips.
    verify_counties(prec_rows, county_path, cmap)

    # Build in memory. CHECK 2 (mode totals) and row-key uniqueness happen here.
    main_rows, bymode_rows, seen = [], [], set()
    for x in prec_rows:
        if not x[P_RACE + 1].startswith(HOUSE):
            continue
        cd = int(x[P_RACE + 1].rsplit(" ", 1)[1])
        if not 1 <= cd <= 5:
            raise AssertionError(f"district {cd} out of range: {x[:5]}")
        pct = x[1]
        if len(pct) != 6 or not pct.isdigit():
            raise AssertionError(f"precinct code {pct!r} is not 6 digits")
        cname, cfips = cmap[pct[:2]]
        tot = int(x[P_TOT])
        if tot != int(x[11]) + int(x[12]) + int(x[13]):
            raise AssertionError(f"mode totals do not sum for {pct} {x[9]}: {x}")
        key = (cfips, pct, cd, x[9])
        if key in seen:
            raise AssertionError(f"duplicate precinct x candidate row {key}")
        seen.add(key)
        row = ["OK", "40", cname, cfips, pct, pct, str(cd), "US House",
               CAND[x[9]], PARTY[x[10]], x[10], str(tot), src_url, RETRIEVED]
        main_rows.append(row)
        for i, mode in MODES:
            bymode_rows.append(row[:11] + [x[i]] + row[12:] + [mode])
    if not main_rows:
        raise AssertionError("no US House rows produced")

    # CHECK 3 -- reconcile to the published race-level totals. Hard gate.
    pub = published(state_path)
    got = collections.Counter()
    for r in main_rows:
        got[(int(r[6]), r[8])] += int(r[11])
    print(f"\n{'CD':<3}{'candidate':<20}{'precinct sum':>14}{'published':>12}{'diff':>7}")
    fails = []
    for k in sorted(set(pub) | set(got)):
        d = got[k] - pub.get(k, 0)
        if d:
            fails.append((k, got[k], pub.get(k, 0)))
        print(f"{k[0]:<3}{k[1]:<20}{got[k]:>14,}{pub.get(k, 0):>12,}{d:>7}")
    print()
    for cd in range(1, 6):
        g = sum(v for k, v in got.items() if k[0] == cd)
        p = sum(v for k, v in pub.items() if k[0] == cd)
        if g != p:
            fails.append((f"CD{cd} total", g, p))
        print(f"CD{cd} total  precinct sum {g:>9,}   published {p:>9,}   diff {g - p}")
    total = sum(got.values())
    print(f"\nstatewide US House  {total:,}  vs published {sum(pub.values()):,}")
    n_cd = len({k[0] for k in got})
    if n_cd != 5 or len(got) != 14:
        fails.append((f"coverage: {n_cd} districts / {len(got)} candidates", 0, 0))
    if fails:
        raise AssertionError(
            "RECONCILIATION FAILED -- refusing to write. Numbers are never "
            "adjusted to fit; investigate the source.\n  "
            + "\n  ".join(f"{k}: precinct sum {g:,} vs published {p:,}"
                          for k, g, p in fails))
    print(f"RECONCILES EXACTLY -- {len(got)} candidates, {n_cd} districts, diff 0 everywhere")

    # CHECK 4 -- the sidecar must sum to the main rows key-for-key.
    mkey = collections.Counter()
    bkey = collections.Counter()
    for r in main_rows:
        mkey[(r[3], r[4], r[6], r[8])] += int(r[11])
    for r in bymode_rows:
        bkey[(r[3], r[4], r[6], r[8])] += int(r[11])
    if mkey != bkey:
        raise AssertionError("bymode sidecar does not sum to the main rows")
    print(f"bymode: {len(bymode_rows):,} rows sum to the main rows key-for-key")

    # ---- only now write ----
    main_rows.sort(key=lambda r: (r[3], r[4], int(r[6]), r[8]))
    bymode_rows.sort(key=lambda r: (r[3], r[4], int(r[6]), r[8], r[14]))
    p1 = os.path.join(out, "OK_2026_house_precinct.csv")
    p2 = os.path.join(out, "OK_2026_house_precinct_bymode.csv")
    with open(p1, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLS)
        w.writerows(main_rows)
    with open(p2, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLS[:11] + ["votes"] + COLS[12:] + ["mode"])
        w.writerows(bymode_rows)

    # ---- COUNTYWIDE-POOLED SHARE -- recomputed and printed every run ---------
    # Oklahoma County (code 55) and Tulsa County (code 72) report their
    # mail-absentee and early votes ONLY as a countywide pseudo-precinct,
    # 559999 and 729999; their real precincts carry election-day votes only.
    # Those rows are kept as their own precinct per SCHEMA rule 3 and are never
    # allocated.  Their codes do not match validate.py's name-based
    # absentee|early|... heuristic, so the validator reports county_level_share
    # 0.0 -- the real figure has to come from here and go into _status/OK.json.
    # 559999 correctly appears under THREE districts, because Oklahoma County
    # spans CD3, CD4 and CD5; (county_fips, precinct, district, candidate)
    # stays unique.
    pools = collections.Counter()
    pool_cds = collections.defaultdict(set)
    for r in main_rows:
        if r[4].endswith("9999"):
            pools[(r[2], r[4])] += int(r[11])
            pool_cds[r[4]].add(r[6])
    pooled = sum(pools.values())
    print("\ncountywide-pooled rows (mail-absentee + early, NOT allocated):")
    for (cname, pct), v in sorted(pools.items()):
        print(f"  {pct}  {cname:<10} {v:>8,}  districts "
              f"{','.join(sorted(pool_cds[pct]))}")
    print(f"  pooled total {pooled:,} of {total:,} = {pooled / total:.4f} "
          f"({pooled / total * 100:.2f}%) of the statewide US House vote")

    real = {(r[3], r[4]) for r in main_rows if not r[4].endswith("9999")}
    print(f"\nrows {len(main_rows):,} | bymode {len(bymode_rows):,} | "
          f"precincts {len({(r[3], r[4]) for r in main_rows}):,} "
          f"({len(real):,} real + {len(pools):,} pooled) | "
          f"counties {len({r[3] for r in main_rows})} | districts {n_cd} | "
          f"votes {total:,}")
    print(f"wrote {p1}\nwrote {p2}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
