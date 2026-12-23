#!/usr/bin/env python3
"""Build NM_2026_house_precinct.csv from a _raw/NM snapshot.

    python3 -I NM_build.py <raw_dir> <out_csv>

<raw_dir> is _raw/NM or any snapshot directory NM_fetch.py produced.  Nothing
here reaches the network and nothing is hard-coded that a file can supply:

  PREC_<raceID>.json   the precinct feed, one element per precinct x candidate
  CTY_<raceID>.json    the same call at county scope -- county control totals
  resultsCSV_FED_statewide_district_totals.csv
                       the SoS's PUBLISHED district totals, the reconciliation
                       target, and the race-id -> district index
  census_national_county2020_NM.txt
                       the county FIPS authority

The script computes every suppressed value, verifies it two independent ways,
reconciles to the published county AND district totals, and exits non-zero
without writing anything if any of that fails.

------------------------------------------------------------------------------
THE ASTERISK MASKING, AND WHY THIS IS COMPUTATION AND NOT A LOOKUP TABLE
------------------------------------------------------------------------------
New Mexico publishes "*" instead of a small per-candidate precinct count.  The
threshold DIFFERS BY SURFACE:

    the XLSX export (resultsSW.aspx PrecinctExport postback) masks votes <= 5
    the JSON feed    (NMResultsAjax.svc GetMapData)          masks votes <  5

so five cells the spreadsheet hides are plainly printed in the feed.  That is
why this build reads the JSON.  22 of 4,408 cells still came back masked.

The masking is PERMANENT, not an election-night artifact: the certified 2024
general archive (GetMapDataArchive, electionID=2882) still carries 6 masked
cells in CD 2.  So this recovery will be needed again after the November 24,
2026 canvass, and it lives here as code that either reproduces the values
exactly or fails -- never as a baked list of answers.

Two facts make exact recovery possible:

  1. `calcCandidatePercentage` is NEVER masked.
  2. Every New Mexico US House contest has exactly two candidates, which
     assert_two_candidates() re-checks rather than assumes.

PASS 1 -- one candidate masked in a precinct.  Let v be the companion's
printed votes, p its reported percentage and q the masked candidate's reported
percentage.  The masked count m is a small non-negative integer and the
precinct total is T = v + m, so for each candidate m the EXACT rationals
Fraction(v, T) and Fraction(m, T) are known.  The feed computed p and q as IEEE
doubles of those same quotients, so the right m is the one where both
`float(Fraction(v, T)) == p` and `float(Fraction(m, T)) == q` hold bit for bit.
No tolerance, no float division of our own, and no estimation: Fraction is
exact and the only float operation is the single conversion that reproduces the
server's own rounding.  MASK_SEARCH is deliberately wider than the observed
threshold, and a match must be UNIQUE in that range or the precinct fails.
All 16 single-masked cells in the 2026 unofficial feed resolve uniquely.

PASS 2 -- both candidates masked, so the precinct carries no anchor.  Three
precincts did this (Chaves PRECINCT 047, Rio Arriba PREC 005, Sandoval
PCT 051 -- 6 cells).  Take the county residual from CTY_<raceID>.json:
county_total minus the sum of everything already resolved in that county.  It
is accepted only when the residual determines each cell uniquely -- one cell
left, or a residual of zero, which forces every remaining cell to zero because
votes cannot be negative.  Each result is then CROSS-CHECKED against that
cell's own unmasked percentage, which must round-trip from the implied precinct
total.  Sandoval PCT 051 is genuinely 0-0: no US House votes were cast there,
which is why validate.py warns about one all-zero precinct.

THE PROOF, in both passes, is reconciliation: every county x candidate subtotal
and all six district x candidate totals must match the published figures to the
vote, or the script refuses to write.

------------------------------------------------------------------------------
OTHER NEW MEXICO SPECIFICS WORTH NOT RE-LEARNING
------------------------------------------------------------------------------
* COUNTY FIPS: THE ODD-ONLY ASSUMPTION IS WRONG FOR NEW MEXICO.  35006 Cibola
  and 35028 Los Alamos are EVEN; a rule generating 35001..35061 step 2 gets 33
  codes, two of them wrong and two real counties missing.  The set is asserted
  against the Census file, never generated.
* The state prints "Dona Ana" WITHOUT the tilde.  Kept verbatim per the schema
  (county name as the state prints it); the Census spelling "Doña Ana" is used
  only to match the FIPS row.
* `precinct` and `precinct_id` are DIFFERENT THINGS and neither may ever be
  derived from the other.  Colfax prints "008" and carries StatePrecinctID
  "0020"; Colfax prints bare numbers while other counties print "PCT 001",
  "PRECINCT 001" or "PREC 005", and Hidalgo appends place names including the
  typo "LORDSBURGE/CENTRAL".  All of it is preserved exactly as printed.
  precinct_id is a JOIN KEY, so it is whitespace-stripped; the printed name is
  a provenance string, so it is not touched.
* No mode splits exist: the county export's Absentee / Early / ElectionDay
  worksheets are all "*" with a TOTALS of 0, and resultsCSV.aspx's three mode
  columns are empty.  There is no bymode sidecar for NM.
* No undervotes, overvotes or write-in line is published at any scope.
* Absentee and early votes ARE allocated to the voter's own precinct.  There
  are no pooled countywide reporting units anywhere in the file, so NM's
  county_level_share is 0.0.
"""

import argparse
import csv
import glob
import json
import os
import re
import sys
from fractions import Fraction

INT = re.compile(r"-?\d+")
MASK_SEARCH = range(0, 10)   # wider than the observed "< 5"; match must be unique
STATE_FIPS = "35"
EXPECT_COUNTIES = 33

# The source prints upper-case "FIRST MIDDLE LAST" with no delimiter, so the
# schema's "Last, First Middle" has to be applied by hand.  Six candidates
# statewide, every surname certain.  Note LEGER FERNANDEZ is a COMPOUND
# SURNAME -- "Leger Fernandez, Teresa", not "Fernandez, Teresa Leger".  An
# unknown name is a hard stop: guessing where the surname starts would make
# the file internally inconsistent, which the schema forbids.
NAME = {
    "MELANIE ANN STANSBURY": "Stansbury, Melanie Ann",
    "NDIDIAMAKA EKWUA CHARLENE OKPAREKE": "Okpareke, Ndidiamaka Ekwua Charlene",
    "GABRIEL VASQUEZ": "Vasquez, Gabriel",
    "GREGORY G CUNNINGHAM": "Cunningham, Gregory G",
    "TERESA LEGER FERNANDEZ": "Leger Fernandez, Teresa",
    "MARTIN ZAMORA": "Zamora, Martin",
}
PARTY = {"DEM": "DEM", "REP": "REP", "LIB": "LIB", "GRN": "GRN", "IND": "IND",
         "CON": "CON", "NPA": "NPA", "OTH": "OTH"}

SRC = ("https://nmresultswebservice.azurewebsites.us/NMResultsAjax.svc/"
       "{method}?type=FED&category=PREC&raceID={rid}&osn={osn}"
       "&county=0&party=0{eid}")


def num(v):
    s = str(v).strip()
    return int(s) if INT.fullmatch(s) else None


# --------------------------------------------------------------------------
# inputs
# --------------------------------------------------------------------------

def load_county_fips(raw):
    """County name -> 5-digit FIPS, from the Census file.  Never generated."""
    path = os.path.join(raw, "census_national_county2020_NM.txt")
    if not os.path.exists(path):
        sys.exit(f"missing {path} -- run NM_fetch.py first")
    fips, evens = {}, []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            f = line.rstrip("\n").split("|")
            if len(f) < 5 or f[0] != "NM":
                continue
            code = f[1] + f[2]
            name = re.sub(r"\s+County$", "", f[4]).strip()
            fips[name] = code
            # the state prints Dona Ana without the tilde; accept both spellings
            ascii_name = name.replace("ñ", "n").replace("Ñ", "N")
            if ascii_name != name:
                fips[ascii_name] = code
            if int(f[2]) % 2 == 0:
                evens.append(code)
    real = {v for v in fips.values()}
    if len(real) != EXPECT_COUNTIES:
        sys.exit(f"Census file gives {len(real)} NM counties, expected "
                 f"{EXPECT_COUNTIES}")
    print(f"county FIPS: {len(real)} counties from {os.path.basename(path)}; "
          f"even-numbered (odd-only rule would be wrong): {sorted(evens)}")
    return fips


def load_published(raw):
    """District -> {source candidate name: votes} and raceID -> district,
    both from the SoS's published statewide export."""
    path = os.path.join(raw, "resultsCSV_FED_statewide_district_totals.csv")
    if not os.path.exists(path):
        sys.exit(f"missing {path} -- run NM_fetch.py first")
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    pub, rid2cd = {}, {}
    for r in rows:
        if not re.search(r"United States Representative", r.get("RaceName", ""), re.I):
            continue
        m = re.search(r"(\d+)", r.get("AreaNum", "") or "")
        if not m:
            sys.exit(f"US House row with no district in AreaNum: {r}")
        cd = int(m.group(1))
        v = num(r["CandidateVotes"])
        if v is None:
            sys.exit(f"published total is not an integer: {r}")
        pub.setdefault(cd, {})[r["CandidateName"].strip()] = v
        rid2cd[r["RaceID"].strip()] = cd
    if not pub:
        sys.exit(f"no US House rows in {path}")
    print(f"published control totals: {os.path.basename(path)}, "
          f"{len(pub)} districts")
    return pub, rid2cd


def load_feeds(raw, rid2cd):
    """district -> (raceID, osn, prec rows, cty rows)"""
    out = {}
    for path in sorted(glob.glob(os.path.join(raw, "PREC_*.json"))):
        rid = os.path.basename(path)[5:-5]
        cd = rid2cd.get(rid)
        if cd is None:
            print(f"  skipping {os.path.basename(path)}: raceID {rid} is not a "
                  f"US House race in the published export")
            continue
        prec = json.load(open(path, encoding="utf-8"))
        cpath = os.path.join(raw, f"CTY_{rid}.json")
        if not os.path.exists(cpath):
            sys.exit(f"missing county control {cpath}")
        cty = json.load(open(cpath, encoding="utf-8"))
        if not prec or not cty:
            sys.exit(f"empty feed for raceID {rid} -- that is a failure, not "
                     f"an absence of data")
        osn = str(prec[0].get("OfficeSeqNo") or "190").strip()
        out[cd] = (rid, osn, prec, cty)
    missing = set(rid2cd.values()) - set(out)
    if missing:
        sys.exit(f"no PREC_*.json for district(s) {sorted(missing)}")
    return out


# --------------------------------------------------------------------------
# suppression recovery
# --------------------------------------------------------------------------

def assert_two_candidates(cd, prec, problems):
    cands = {e["calcCandidate"] for e in prec}
    if len(cands) != 2:
        problems.append(
            f"CD{cd}: {len(cands)} candidates {sorted(cands)} -- the "
            f"two-candidate identity the masking recovery depends on no longer "
            f"holds; recovery must be re-derived before this file is trusted")
        return False
    return True


def recover_from_pct(v_other, p_other, p_masked):
    """Exact recovery of one masked count inside a two-candidate precinct.

    Returns (m, total) or None.  Fraction arithmetic is exact; the single
    float() call reproduces the server's own IEEE rounding so the comparison
    is bit-for-bit rather than tolerant.  A non-unique match returns None.
    """
    hits = []
    for m in MASK_SEARCH:
        total = v_other + m
        if total <= 0:
            continue
        if (float(Fraction(v_other, total)) == p_other
                and float(Fraction(m, total)) == p_masked):
            hits.append((m, total))
    return hits[0] if len(hits) == 1 else None


def build_district(cd, rid, osn, prec, cty, fips, recovered, problems):
    """Resolve every cell for one district.  Returns {(county, pname, cand): votes}."""
    ctytot = {}
    for e in cty:
        ctytot[(e["CountyName"], e["calcCandidate"])] = num(e["calcCandidateVotes"])

    by_prec = {}
    for e in prec:
        if e.get("AreaNum") and not re.search(rf"\b{cd}\b", str(e["AreaNum"])):
            problems.append(f"CD{cd}: row carries AreaNum {e['AreaNum']!r}")
        by_prec.setdefault((e["CountyName"], e["PrecinctName"]), []).append(e)

    resolved, orphan = {}, []
    # ---- pass 1: precinct percentage anchor -------------------------------
    for (county, pname), es in sorted(by_prec.items()):
        if county not in fips:
            problems.append(f"CD{cd}: county {county!r} not in the Census FIPS set")
            continue
        if len(es) != 2:
            problems.append(f"CD{cd} {county} {pname}: {len(es)} candidate rows")
            continue
        vals = [num(e["calcCandidateVotes"]) for e in es]
        nmask = vals.count(None)
        if nmask == 2:
            orphan.extend((county, pname, e) for e in es)
            continue
        if nmask == 1:
            i = vals.index(None)
            j = 1 - i
            got = recover_from_pct(vals[j],
                                   es[j]["calcCandidatePercentage"],
                                   es[i]["calcCandidatePercentage"])
            if got is None:
                problems.append(
                    f"CD{cd} {county} {pname} {es[i]['calcCandidate']}: no "
                    f"unique integer in {MASK_SEARCH} reproduces the reported "
                    f"percentages (companion={vals[j]}, "
                    f"p={es[j]['calcCandidatePercentage']!r}, "
                    f"q={es[i]['calcCandidatePercentage']!r})")
                continue
            vals[i], total = got
            recovered.append((cd, county, pname, es[i]["calcCandidate"],
                              vals[i], total, es[i]["calcCandidatePercentage"],
                              "precinct pct"))
        for e, v in zip(es, vals):
            resolved[(county, pname, e["calcCandidate"])] = v

    # ---- pass 2: county residual for both-masked precincts ----------------
    left = {}
    for county, pname, e in orphan:
        left.setdefault((county, e["calcCandidate"]), []).append((pname, e))
    for (county, cand), items in sorted(left.items()):
        want = ctytot.get((county, cand))
        if want is None:
            problems.append(f"CD{cd} {county} {cand}: county control total is "
                            f"itself masked, residual undefined")
            continue
        got = sum(v for (c, _p, cn), v in resolved.items()
                  if c == county and cn == cand)
        resid = want - got
        if resid < 0:
            problems.append(f"CD{cd} {county} {cand}: county residual {resid} < 0")
            continue
        if len(items) == 1:
            assign = {items[0][0]: resid}
        elif resid == 0:
            assign = {p: 0 for p, _ in items}   # votes cannot be negative
        else:
            problems.append(
                f"CD{cd} {county} {cand}: {len(items)} masked cells share a "
                f"residual of {resid} and are not individually determined "
                f"{[p for p, _ in items]}")
            continue
        for pname, _e in items:
            resolved[(county, pname, cand)] = assign[pname]

    # cross-check every both-masked precinct ONLY ONCE BOTH CELLS ARE ASSIGNED:
    # each candidate's unmasked percentage must round-trip exactly from the
    # precinct total the two residuals imply.  Doing this inside the loop above
    # would read a mate that has not been resolved yet.
    for (county, pname) in sorted({(c, p) for c, p, _e in orphan}):
        es = by_prec[(county, pname)]
        vals = [resolved.get((county, pname, e["calcCandidate"])) for e in es]
        if any(v is None for v in vals):
            continue                      # already reported as unresolved
        total = sum(vals)
        for e, m in zip(es, vals):
            pct = e["calcCandidatePercentage"]
            implied = float(Fraction(m, total)) if total else 0.0
            if implied != pct:
                problems.append(
                    f"CD{cd} {county} {pname} {e['calcCandidate']}: county "
                    f"residual {m} of {total} implies pct {implied!r} but the "
                    f"feed reports {pct!r}")
                continue
            recovered.append((cd, county, pname, e["calcCandidate"], m, total,
                              pct, "county residual"))

    # ---- per-county reconciliation ----------------------------------------
    for (county, cand), want in sorted(ctytot.items()):
        if want is None:
            continue
        got = sum(v for (c, _p, cn), v in resolved.items()
                  if c == county and cn == cand)
        if got != want:
            problems.append(f"CD{cd} {county} {cand}: precinct sum {got} != "
                            f"published county total {want}")

    for (county, pname), es in by_prec.items():
        for e in es:
            if resolved.get((county, pname, e["calcCandidate"])) is None:
                problems.append(f"CD{cd} {county} {pname} "
                                f"{e['calcCandidate']}: unresolved")
    return resolved, by_prec


# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("raw_dir")
    ap.add_argument("out_csv")
    ap.add_argument("--retrieved", default=None,
                    help="ISO-8601 UTC stamp written to every row (default: "
                         "fetch_meta.json 'retrieved' in raw_dir, else the "
                         "original 2026-11-07T22:05:00Z pull)")
    a = ap.parse_args()
    raw = os.path.abspath(a.raw_dir)

    meta_path = os.path.join(raw, "fetch_meta.json")
    eid = None
    if os.path.exists(meta_path):
        meta = json.load(open(meta_path, encoding="utf-8"))
        eid = meta.get("election_id")
        print(f"snapshot metadata: retrieved {meta.get('retrieved')}, "
              f"election_id {eid}, official={meta.get('official')}")
        if a.retrieved is None:
            a.retrieved = meta.get("retrieved")
    if a.retrieved is None:
        a.retrieved = "2026-11-07T22:05:00Z"

    fips = load_county_fips(raw)
    pub, rid2cd = load_published(raw)
    feeds = load_feeds(raw, rid2cd)

    rows, recovered, problems = [], [], []
    for cd, (rid, osn, prec, cty) in sorted(feeds.items()):
        if not assert_two_candidates(cd, prec, problems):
            continue
        resolved, by_prec = build_district(cd, rid, osn, prec, cty, fips,
                                          recovered, problems)
        src = SRC.format(method="GetMapDataArchive" if eid else "GetMapData",
                         rid=rid, osn=osn,
                         eid=f"&electionID={eid}" if eid else "")
        for (county, pname), es in sorted(by_prec.items()):
            for e in es:
                v = resolved.get((county, pname, e["calcCandidate"]))
                if v is None or county not in fips:
                    continue
                src_name = e["calcCandidate"]
                if src_name not in NAME:
                    problems.append(
                        f"CD{cd}: candidate {src_name!r} has no 'Last, First "
                        f"Middle' mapping; add it to NAME rather than letting "
                        f"the file mix naming conventions")
                    continue
                raw_party = e["PartyCode"]
                if raw_party not in PARTY:
                    problems.append(f"CD{cd}: unmapped PartyCode {raw_party!r}")
                    continue
                rows.append({
                    "state": "NM",
                    "state_fips": STATE_FIPS,
                    "county": county,                       # verbatim: "Dona Ana"
                    "county_fips": fips[county],
                    "precinct": pname,                      # verbatim, untouched
                    # JOIN KEY, stripped.  NEVER derive it from `precinct` or
                    # vice versa: Colfax prints 008 and carries id 0020.
                    "precinct_id": (e["StatePrecinctID"] or "").strip() or "NA",
                    "district": str(cd),
                    "office": "US House",
                    "candidate": NAME[src_name],
                    "party": PARTY[raw_party],
                    "party_raw": raw_party,
                    "votes": str(v),
                    "source_url": src,
                    "retrieved": a.retrieved,
                })

    print(f"\nrecovered {len(recovered)} masked cells by computation")
    for r in sorted(recovered):
        print("   CD%d %-12s %-22s %-36s = %-3d (precinct total %-4d "
              "pct %.17g) [%s]" % r)

    print("\ndistrict reconciliation against the published export")
    ok = True
    for cd in sorted(pub):
        for src_name, want in sorted(pub[cd].items()):
            cname = NAME.get(src_name, src_name)
            got = sum(int(r["votes"]) for r in rows
                      if r["district"] == str(cd) and r["candidate"] == cname)
            ok &= got == want
            print(f"  CD{cd} {cname:<38} precinct_sum={got:<8} "
                  f"published={want:<8} {'OK ' if got == want else 'MISMATCH'}")

    counties = {r["county_fips"] for r in rows}
    if len(counties) != EXPECT_COUNTIES:
        problems.append(f"{len(counties)} counties in the output, expected "
                        f"{EXPECT_COUNTIES}")

    if problems:
        print("\nPROBLEMS:")
        for p in problems:
            print("  ! " + p)
    if problems or not ok:
        sys.exit("refusing to write: data does not reconcile")

    cols = ["state", "state_fips", "county", "county_fips", "precinct",
            "precinct_id", "district", "office", "candidate", "party",
            "party_raw", "votes", "source_url", "retrieved"]
    with open(a.out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    precs = {(r["county_fips"], r["precinct"], r["district"]) for r in rows}
    print(f"\nwrote {a.out_csv}: {len(rows)} rows, {len(precs)} precincts, "
          f"{len(counties)} counties, "
          f"{sum(int(r['votes']) for r in rows)} votes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
