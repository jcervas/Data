#!/usr/bin/env python3
"""Build MN_2026_house_precinct.csv from the MN SoS text files in _raw/MN/.

Usage: python3 -I MN_build.py <raw_dir> <out.csv>

Nothing is written unless every assertion below passes.  Get the inputs with
MN_fetch.py (read its header: the SoS results site is behind a Radware bot
wall, the files host is not).

-----------------------------------------------------------------------------
ushousepct.txt -- SEMICOLON-DELIMITED ASCII, EXACTLY 16 FIELDS, NO HEADER ROW
-----------------------------------------------------------------------------
Per the SoS layout document (2026 edition at
  https://electionresults.sos.mn.gov/Results/MediaFileLayout/Index?erselectionId=201
which is behind the bot wall; the identical 2024 State General edition, revised
10/2/2024, is kept at _raw/MN/LAYOUT_2024_state_general.txt):

   0  State                                   'MN'
   1  County ID                   <-- MN SoS county code 1-87, NOT Census FIPS
   2  "Precinct name (if applicable)"   *** THE LAYOUT IS WRONG HERE ***
   3  Office ID
   4  Office Name
   5  District
   6  Candidate Order Code                    (9901 = write-in)
   7  Candidate Name (First/Last/Suffix all in one field)
   8  Suffix (not used)
   9  Incumbent Code (not used)
  10  Party Abbreviation
  11  Number of precincts reporting
  12  Total number of precincts voting for the office
  13  Votes for Candidate
  14  Percentage of votes for candidate
  15  Total number of votes for Office in area

*** LAYOUT TRAP: field 2 is labelled "Precinct name".  IT IS NOT A NAME.  It is
the 4-digit precinct ID.  A future reader will otherwise trust the layout and
emit '0005' as a precinct name.  The PRINTED name lives in PrctTbl.txt field 2,
keyed on (County ID, Precinct ID).  This script asserts that join is total. ***

-----------------------------------------------------------------------------
COUNTY CODE -> CENSUS FIPS IS DERIVED, NEVER HARD-CODED
-----------------------------------------------------------------------------
MN results carry the SoS county code (1-87, alphabetical).  Census county FIPS
is a different numbering system.  The crosswalk is built TWO INDEPENDENT WAYS
and the script fails unless they agree on all 87:

  (A) name join      Cntytbl.txt (county id -> county name, shipped with the
                     results themselves) joined on a normalized name to the
                     Census 2020 county table.
  (B) geographic join, NAME-FREE.  mcdtbl.txt gives (county id, 5-digit MCD /
                     county-subdivision code).  The Census 2020 county-
                     subdivision table says which county FIPS each MCD code
                     sits in.  Each SoS county id is resolved by where its
                     municipalities actually are.  No county name is consulted.

FIPS = 2*code - 1 happens to hold for all 87.  That is CORROBORATION ONLY,
printed and never used as the mechanism.  (It is exactly the kind of shortcut
that matches 100% of the data and is still an assumption.)
-----------------------------------------------------------------------------

Other decisions encoded here:
  * precinct_id = "<SoS county id>-<SoS precinct id>", e.g. "27-0005", because
    the 4-digit precinct code is unique only within a county.  Both components
    are preserved losslessly.
  * `precinct` is PrctTbl.txt's printed name verbatim, uppercase as MN prints
    it.  `county` is Cntytbl.txt's spelling verbatim ("Mcleod", "Lac Qui
    Parle", "Lake Of The Woods", "St. Louis").
  * Candidate names stay VERBATIM as the source's single combined "First Last"
    field.  MN publishes no separate surname field anywhere in this release --
    cand.txt and CandTbl.txt use the same combined field -- so no "Last, First"
    is constructed.
  * No undervotes/overvotes: MN does not publish them per contest.
  * No county-level pooled rows: MN assigns absentee/early ballots to the
    voter's home precinct, so 100% of the vote sits in a named precinct.
  * No by-mode sidecar: ushousepct.txt carries no voting-mode splits.

Reconciliation, asserted before anything is written, against the state's OWN
control files in _raw/MN/ (not hard-coded numbers, so a re-run after the Nov 24
State Canvassing Board works unchanged):
  * ushouse.txt    -- published totals per congressional district, candidate by
                      candidate and in total, all 8 CDs.
  * USHouseCty.txt -- published totals per county x district x candidate.
"""
import collections
import csv
import os
import re
import sys

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

N_COUNTIES = 87
N_PRECINCTS = 4105
N_DISTRICTS = 8

# PartyTbl.txt abbreviation -> normalized party.
PARTY = {"R": "REP", "DFL": "DEM", "IND": "IND", "LIB": "LIB", "GP": "GRN",
         "FI": "OTH", "UNI": "OTH", "NP": "OTH", "WI": "WRITEIN"}

# Field indices in ushousepct.txt / ushouse.txt / USHouseCty.txt (same layout).
F_STATE, F_CNTY, F_PRCT, F_OFFID, F_OFFNAME, F_DIST = 0, 1, 2, 3, 4, 5
F_CANDCODE, F_CAND, F_PARTY, F_VOTES, F_AREATOT = 6, 7, 10, 13, 15
N_FIELDS = 16


def die(msg):
    raise SystemExit("MN_build.py: " + msg)


def read_semicolon(path, expect_fields=None):
    """MN ships semicolon-delimited ASCII with NO header row."""
    out = []
    with open(path, encoding="latin-1") as fh:
        for ln, line in enumerate(fh, 1):
            line = line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split(";")
            if expect_fields is not None and len(parts) != expect_fields:
                die(f"{os.path.basename(path)}:{ln}: {len(parts)} fields, "
                    f"expected {expect_fields} -- layout changed?")
            out.append(parts)
    return out


def norm_name(s):
    s = s.lower()
    s = re.sub(r"\s+county$", "", s)
    s = s.replace(".", "").replace("'", "")
    return re.sub(r"[^a-z]", "", s)


# --------------------------------------------------------------------------
# county code -> Census FIPS, two independent derivations
# --------------------------------------------------------------------------
def crosswalk(raw):
    sos = {}
    for p in read_semicolon(os.path.join(raw, "Cntytbl.txt"), 3):
        sos[p[0]] = p[1]                       # county id -> printed name
    if len(sos) != N_COUNTIES:
        die(f"Cntytbl.txt has {len(sos)} counties, expected {N_COUNTIES}")

    # Census 2020 county table, MN only
    census = {}
    with open(os.path.join(raw, "national_county2020.txt"),
              encoding="latin-1") as fh:
        for row in csv.DictReader(fh, delimiter="|"):
            if row["STATE"] == "MN":
                census[norm_name(row["COUNTYNAME"])] = \
                    row["STATEFP"] + row["COUNTYFP"]
    if len(census) != N_COUNTIES:
        die(f"Census lists {len(census)} MN counties, expected {N_COUNTIES}")

    # (A) name join
    a = {}
    for cid, nm in sos.items():
        k = norm_name(nm)
        if k not in census:
            die(f"county id {cid} ({nm!r}) has no Census county of that name")
        a[cid] = census[k]

    # (B) geographic join -- no county name is consulted
    cousub = collections.defaultdict(set)      # MCD code -> {county fips}
    with open(os.path.join(raw, "national_cousub2020.txt"),
              encoding="latin-1") as fh:
        for row in csv.DictReader(fh, delimiter="|"):
            if row["STATE"] == "MN":
                cousub[row["COUSUBFP"]].add(row["STATEFP"] + row["COUNTYFP"])
    tally = collections.defaultdict(collections.Counter)
    for p in read_semicolon(os.path.join(raw, "mcdtbl.txt"), 4):
        cid, mcd = p[0], p[2]
        for fips in cousub.get(mcd, ()):
            tally[cid][fips] += 1
    b = {}
    for cid in sos:
        if not tally[cid]:
            die(f"county id {cid}: no MCD evidence for a geographic crosswalk")
        b[cid] = tally[cid].most_common(1)[0][0]

    # the two must agree everywhere
    bad = sorted(cid for cid in sos if a[cid] != b[cid])
    if bad:
        die("crosswalk legs disagree for county ids " +
            ", ".join(f"{c}({sos[c]}: name->{a[c]} geo->{b[c]})" for c in bad))
    if len(set(a.values())) != N_COUNTIES:
        die("crosswalk is not one-to-one")
    if set(a.values()) != set(census.values()):
        die("crosswalk does not cover all 87 Census MN county FIPS")

    # corroboration only -- NOT the mechanism
    shortcut = all(a[cid] == "27%03d" % (2 * int(cid) - 1) for cid in a)
    print(f"crosswalk: 87/87, two independent derivations agree; "
          f"FIPS == 2*code-1 corroborates: {shortcut}")
    return {cid: (sos[cid], a[cid]) for cid in sos}


# --------------------------------------------------------------------------
def main():
    if len(sys.argv) != 3:
        die("usage: python3 -I MN_build.py <raw_dir> <out.csv>")
    raw, out_path = sys.argv[1], sys.argv[2]

    stamp, base_url = None, None
    with open(os.path.join(raw, "retrieved.txt"), encoding="utf-8") as fh:
        for line in fh:
            k, _, v = line.strip().partition("=")
            if k == "RETRIEVED":
                stamp = v
            elif k == "BASE_URL":
                base_url = v
    if not stamp or not base_url:
        die("retrieved.txt must carry RETRIEVED= and BASE_URL= (run MN_fetch.py)")
    source_url = base_url + "ushousepct.txt"

    county = crosswalk(raw)

    # printed precinct names + the independent congressional-district column
    prct = {}
    for p in read_semicolon(os.path.join(raw, "PrctTbl.txt"), 10):
        prct[(p[0], p[1])] = (p[2], p[3])      # -> (printed name, CD)
    if len(prct) != N_PRECINCTS:
        die(f"PrctTbl.txt has {len(prct)} precincts, expected {N_PRECINCTS}")

    rows, seen = [], set()
    for p in read_semicolon(os.path.join(raw, "ushousepct.txt"), N_FIELDS):
        if p[F_STATE] != "MN":
            die(f"state field is {p[F_STATE]!r}, expected 'MN'")
        cid, pid = p[F_CNTY], p[F_PRCT]        # field 2 is an ID, not a name
        if cid not in county:
            die(f"county id {cid!r} is not in Cntytbl.txt")
        key = (cid, pid)
        if key not in prct:
            die(f"precinct {cid}-{pid} is not in PrctTbl.txt -- the (county id,"
                f" precinct id) join must be total")
        pname, pcd = prct[key]
        dist = str(int(p[F_DIST]))
        # PrctTbl's own CD column must agree with the results file on every row
        if str(int(pcd)) != dist:
            die(f"precinct {cid}-{pid} ({pname}): PrctTbl says CD {int(pcd)}, "
                f"results file says CD {dist}")
        if p[F_PARTY] not in PARTY:
            die(f"unmapped party abbreviation {p[F_PARTY]!r} "
                f"(check PartyTbl.txt)")
        cname, cfips = county[cid]
        seen.add(key)
        rows.append({
            "state": "MN", "state_fips": "27",
            "county": cname, "county_fips": cfips,
            "precinct": pname,                 # printed name, from PrctTbl.txt
            "precinct_id": f"{cid}-{pid}",     # 4-digit code is county-unique only
            "district": dist, "office": "US House",
            "candidate": p[F_CAND],            # verbatim; no surname field exists
            "party": PARTY[p[F_PARTY]], "party_raw": p[F_PARTY],
            "votes": str(int(p[F_VOTES])),
            "source_url": source_url, "retrieved": stamp,
        })

    if len(seen) != N_PRECINCTS:
        die(f"{len(seen)} precincts carried US House rows, expected "
            f"{N_PRECINCTS} -- every MN precinct votes for a US House seat")
    print(f"join: {len(seen)}/{N_PRECINCTS} precincts matched PrctTbl.txt; "
          f"PrctTbl CD agrees with the results file on all {len(rows)} rows")

    # ---- control 1: published district totals, ushouse.txt -----------------
    pub_d, pub_dtot = collections.defaultdict(dict), {}
    for p in read_semicolon(os.path.join(raw, "ushouse.txt"), N_FIELDS):
        d = str(int(p[F_DIST]))
        pub_d[d][p[F_CAND]] = int(p[F_VOTES])
        pub_dtot[d] = int(p[F_AREATOT])
    if len(pub_d) != N_DISTRICTS:
        die(f"ushouse.txt covers {len(pub_d)} districts, expected {N_DISTRICTS}")

    got_d = collections.defaultdict(collections.Counter)
    for r in rows:
        got_d[r["district"]][r["candidate"]] += int(r["votes"])

    bad = []
    print("\nCD  candidate                 published     summed   diff")
    for d in sorted(pub_d, key=int):
        for cand, v in pub_d[d].items():
            g = got_d[d][cand]
            if g != v:
                bad.append(f"CD{d} {cand}: published {v}, summed {g}")
            print(f"{d:>2}  {cand:<24}{v:>10}{g:>11}{g - v:>7}")
        extra = set(got_d[d]) - set(pub_d[d])
        if extra:
            bad.append(f"CD{d}: candidates not in ushouse.txt: {sorted(extra)}")
        gs = sum(got_d[d].values())
        if gs != pub_dtot[d]:
            bad.append(f"CD{d} TOTAL: published {pub_dtot[d]}, summed {gs}")
        print(f"{d:>2}  {'TOTAL':<24}{pub_dtot[d]:>10}{gs:>11}"
              f"{gs - pub_dtot[d]:>7}")

    # ---- control 2: published county x district totals, USHouseCty.txt -----
    pub_c = {}
    for p in read_semicolon(os.path.join(raw, "USHouseCty.txt"), N_FIELDS):
        pub_c[(p[F_CNTY], str(int(p[F_DIST])), p[F_CAND])] = int(p[F_VOTES])
    fips_to_cid = {v[1]: k for k, v in county.items()}
    got_c = collections.Counter()
    for r in rows:
        got_c[(fips_to_cid[r["county_fips"]], r["district"],
               r["candidate"])] += int(r["votes"])
    cells = set(pub_c) | set(got_c)
    cmis = sorted(k for k in cells if pub_c.get(k, 0) != got_c.get(k, 0))
    print(f"\ncounty x district x candidate cells checked: {len(cells)}; "
          f"mismatches: {len(cmis)}")
    for k in cmis[:10]:
        bad.append(f"county cell {k}: published {pub_c.get(k, 0)}, "
                   f"summed {got_c.get(k, 0)}")

    if bad:
        for b in bad[:20]:
            print("  ! " + b, file=sys.stderr)
        die(f"RECONCILIATION FAILED ({len(bad)} discrepancies) -- "
            f"refusing to write {out_path}")

    # ---- only now is it safe to write --------------------------------------
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    total = sum(int(r["votes"]) for r in rows)
    byprec = collections.Counter()
    for r in rows:
        byprec[r["precinct_id"]] += int(r["votes"])
    zeros = [k for k, v in byprec.items() if v == 0]
    print(f"\nwrote {out_path}")
    print(f"rows={len(rows)} precincts={len(seen)} counties={N_COUNTIES} "
          f"districts={N_DISTRICTS} total_votes={total:,}")
    print(f"reconciles against ushouse.txt (all {N_DISTRICTS} CDs, every "
          f"candidate and total) and USHouseCty.txt ({len(cells)} cells)")
    print(f"{len(zeros)} precincts total 0 votes -- MN's empty slivers where a "
          f"city or township crosses a county line; check pctstats.txt "
          f"(hasreported=1, totalvoted=0) before suspecting a parse failure")
    return 0


if __name__ == "__main__":
    sys.exit(main())
