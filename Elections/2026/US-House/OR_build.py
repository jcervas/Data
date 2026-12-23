#!/usr/bin/env python3
"""Build OR_2026_house_precinct.csv from the Oregon SoS election-results feed.

    python3 -I OR_build.py [api_dir] [out_csv] [--totals <county_totals_csv>]

Defaults: api_dir=_raw/OR/api, out_csv=OR_2026_house_precinct.csv,
totals=<api_dir>/../OR_county_totals_published.csv

Input JSON is produced by OR_fetch.py, which also writes the published control
totals this script reconciles against. Run that first; this script never
fetches.

Source of the numbers (see OR_fetch.py's docstring for the full provenance,
the dead ends, and the archive ZIP that is the phase-two source):
    https://orresultswebservices.azureedge.us/ResultsAjax.svc/GetMapData
        ?type=FED&category=PREC&raceID=<raceID>&osn=0&county=0&party=0
discovered in https://orresultswebservices.azureedge.us/Scripts/BuildPrecincts.js

THE ONE RULE THAT MATTERS HERE
------------------------------
The feed returns ALL 1,318 Oregon precincts for EVERY district whether or not
the county has transmitted precinct detail: 35 of 36 counties come back with a
complete, correctly-named, correctly-id'd precinct list whose
calcCandidateVotes is 0 for every candidate. Those zeros are "NOT REPORTED",
not a measurement of zero, and emitting them would make ~80% of this file
fictional. So the reporting set is COMPUTED below by summing votes per county -
measured, never hard-coded - and only reporting counties are emitted. New
counties are picked up automatically as they transmit.

Do NOT gate on any reporting counter: statewide PrecinctsReporting is '0/1318'
and every Multnomah row carries IsReported=false, while Multnomah carries
356,929 real votes. Verified against the CERTIFIED 2024 archive
(GetMapDataArchive&electionID=107) that only 5 of 36 counties ever populate, so
this does not self-heal; `OR_fetch.py --check-2024` re-runs that check.

This script REFUSES TO WRITE unless every reporting county's precinct rows sum
exactly to that county's published subtotal, per candidate, per district. The
statewide shortfall is NOT a failure - it is reported as a coverage figure.
"""

import argparse
import csv
import json
import os
import sys
from collections import defaultdict

STATE, STATE_FIPS = "OR", "41"
# Overwritten in main() from OR_fetch_manifest.json["retrieved"] (the time of
# the pull api/ came from); this constant is only the Nov 7 original pull.
RETRIEVED = "2026-11-07T22:05:00Z"

# Verified against
# https://www2.census.gov/geo/docs/reference/codes2020/national_county2020.txt
# (36 Oregon rows, 41001-41071 odd) with exact name equality against the SoS's
# own 36-county list. The SoS internal CountyID is NEITHER alphabetical NOR
# FIPS (01=Josephine, 26=Multnomah), so the join is on CountyName ONLY -
# arithmetic on the SoS id is wrong for 34 of 36 counties. Crosswalk:
# _raw/OR/OR_sos_county_id_map.csv.
COUNTY_FIPS = {
    "Baker": "41001", "Benton": "41003", "Clackamas": "41005", "Clatsop": "41007",
    "Columbia": "41009", "Coos": "41011", "Crook": "41013", "Curry": "41015",
    "Deschutes": "41017", "Douglas": "41019", "Gilliam": "41021", "Grant": "41023",
    "Harney": "41025", "Hood River": "41027", "Jackson": "41029", "Jefferson": "41031",
    "Josephine": "41033", "Klamath": "41035", "Lake": "41037", "Lane": "41039",
    "Lincoln": "41041", "Linn": "41043", "Malheur": "41045", "Marion": "41047",
    "Morrow": "41049", "Multnomah": "41051", "Polk": "41053", "Sherman": "41055",
    "Tillamook": "41057", "Umatilla": "41059", "Union": "41061", "Wallowa": "41063",
    "Wasco": "41065", "Washington": "41067", "Wheeler": "41069", "Yamhill": "41071",
}

# Explicit and hand-verified. Oregon prints "First Middle Last"; there are no
# multi-word surnames in this field, but a generic last-token rule is NOT
# applied blindly. An unknown CandidateID is a hard stop, not a guess.
CANDIDATE = {
    "300024797": "Bonamici, Suzanne",
    "300060170": "Kahl, Barbara J",
    "300060172": "Beck, Chris",
    "300060173": "Bentz, Cliff",
    "300060177": "Ayles, Loran",
    "300060178": "Dexter, Maxine E",
    "300060179": "DeSpain, Monique",
    "300060180": "Hoyle, Val",
    "300060181": "Filip, Justin",
    "300046872": "Bynum, Janelle S",
    "300060182": "Adair, Patti",
    "300060183": "Townsend, Andrea",
    "100084021": "Salinas, Andrea",
    "300060184": "Russ, David",
    "9901": "Write-in",
}

# Oregon allows FUSION NOMINATION: one candidate, several nominating parties,
# one ballot line, ONE vote total. There is no per-party split to recover, so
# never emit one row per nominating party - that would multiply Oregon's vote.
# party_raw keeps the string verbatim; party normalizes on the FIRST (primary)
# nominating party.
PARTY = {
    "Democrat": "DEM", "Democrat, Working Families": "DEM",
    "Democrat, Independent": "DEM",
    "Republican": "REP", "Republican, Libertarian": "REP",
    "Pacific Green": "GRN", "Pacific Green, Progressive": "GRN",
    "Progressive, Pacific Green": "GRN",
    "Libertarian": "LIB", "Independent": "IND", "Working Families": "WFP",
    "": "WRITEIN",
}

HEADER = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
          "district", "office", "candidate", "party", "party_raw", "votes",
          "source_url", "retrieved"]

API = ("https://orresultswebservices.azureedge.us/ResultsAjax.svc/GetMapData"
       "?type=FED&category=PREC&raceID={rid}&osn=0&county=0&party=0")


def load_prec(api_dir):
    """{district -> [records]} from the PREC feed snapshots."""
    out = {}
    for cd in range(1, 7):
        p = os.path.join(api_dir, f"cd{cd}_PREC.json")
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            out[cd] = json.load(f)["d"]
    if not out:
        raise SystemExit(f"no cd*_PREC.json under {api_dir} - run OR_fetch.py first")
    return out


def load_published(path):
    """Published county x district x candidate control totals.

    Read from a FILE written by OR_fetch.py, never hard-coded, so the
    reconciliation re-targets itself automatically on the next pull.
    """
    if not os.path.exists(path):
        raise SystemExit(f"published totals not found: {path}\n"
                         "  run OR_fetch.py first - this script will not "
                         "write an unreconciled file.")
    pub = defaultdict(int)
    county_tot = defaultdict(int)
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise SystemExit(f"published totals file is empty: {path}")
    for r in rows:
        key = (r["county"], int(r["district"]), str(r["candidate_id"]))
        pub[key] += int(r["votes"])
        county_tot[r["county"]] += int(r["votes"])
    return pub, county_tot, sum(int(r["votes"]) for r in rows)


def reporting_set(prec_by_cd):
    """Counties that actually transmitted precinct detail - MEASURED."""
    votes = defaultdict(int)
    for recs in prec_by_cd.values():
        for r in recs:
            votes[r["CountyName"]] += int(r["calcCandidateVotes"])
    return {c for c, v in votes.items() if v > 0}, dict(votes)


def build_rows(prec_by_cd, reporting):
    rows = []
    for cd in sorted(prec_by_cd):
        rid = None
        for r in prec_by_cd[cd]:
            if r.get("RaceID"):
                rid = str(r["RaceID"])
                break
        url = API.format(rid=rid) if rid else "NA"
        for r in prec_by_cd[cd]:
            cn = r["CountyName"]
            if cn not in reporting:
                continue                     # all-zero roster: not reported
            if r["IsCountywide"]:
                raise SystemExit(
                    f"unexpected countywide row inside the PREC feed: {r}\n"
                    "  pooled county-level rows would need their own precinct "
                    "label per SCHEMA rule 3 - do not let this through silently.")
            if cn not in COUNTY_FIPS:
                raise SystemExit(f"unknown county name {cn!r} - add it to "
                                 "COUNTY_FIPS after verifying its Census FIPS")
            cid = str(r["CandidateID"])
            if cid not in CANDIDATE:
                raise SystemExit(
                    f"unknown CandidateID {cid} ({r['calcCandidate']!r}, CD{cd}).\n"
                    "  Add it to CANDIDATE as 'Last, First Middle' after checking "
                    "the printed name - do NOT guess the surname.")
            praw = r["PartyName"] or ""
            if praw not in PARTY:
                raise SystemExit(
                    f"unknown PartyName {praw!r} for {r['calcCandidate']!r}.\n"
                    "  Add it to PARTY, normalizing on the FIRST nominating "
                    "party (Oregon uses fusion nomination).")
            rows.append({
                "state": STATE, "state_fips": STATE_FIPS,
                "county": cn, "county_fips": COUNTY_FIPS[cn],
                "precinct": r["PrecinctName"],
                "precinct_id": r["StatePrecinctID"],
                "district": cd, "office": "US House",
                "candidate": CANDIDATE[cid],
                "party": PARTY[praw],
                "party_raw": praw if praw else "NA",
                "votes": int(r["calcCandidateVotes"]),
                "source_url": url, "retrieved": RETRIEVED,
                "_cand_id": cid,
            })
    return rows


def assert_reconciles(rows, pub, county_tot, published_statewide, reporting):
    """Refuse to write unless every reporting county reconciles EXACTLY.

    Reconciliation is on candidate_id, not on the candidate name, so a change
    in name formatting can never silently break or silently pass it.

    The statewide shortfall is reported as COVERAGE, not as a failure: 35 of 36
    counties simply have not transmitted precinct detail yet.
    """
    ours = defaultdict(int)
    for r in rows:
        ours[(r["county"], r["district"], r["_cand_id"])] += r["votes"]

    pub_reporting = {k: v for k, v in pub.items() if k[0] in reporting}
    failures = []
    for key in sorted(set(ours) | set(pub_reporting)):
        got, want = ours.get(key, 0), pub_reporting.get(key, 0)
        if got != want:
            failures.append((key, got, want))

    sys.stderr.write("\n[reconcile] precinct rows vs published county subtotals "
                     "(by candidate_id)\n")
    for county in sorted(reporting):
        pairs = sorted(k for k in pub_reporting if k[0] == county)
        sub_ours = sum(ours.get(k, 0) for k in pairs)
        sub_pub = sum(pub_reporting[k] for k in pairs)
        flag = "OK" if sub_ours == sub_pub else "MISMATCH"
        sys.stderr.write(f"  {county}: {len(pairs)} candidate-district pairs, "
                         f"csv {sub_ours:,} vs published {sub_pub:,}  {flag}\n")
        for k in pairs:
            sys.stderr.write(f"      CD{k[1]} cand {k[2]:>9} "
                             f"csv={ours.get(k, 0):>7,} "
                             f"published={pub_reporting[k]:>7,} "
                             f"{'OK' if ours.get(k, 0) == pub_reporting[k] else 'MISMATCH'}\n")

    if failures:
        sys.stderr.write(f"\n  {len(failures)} MISMATCH(ES):\n")
        for key, got, want in failures:
            sys.stderr.write(f"    {key}: csv={got} published={want} "
                             f"(diff {got - want:+d})\n")
        raise SystemExit(
            "RECONCILIATION FAILED - refusing to write the CSV.\n"
            "  A file that does not reconcile is not done (SCHEMA rule 5).\n"
            "  Re-run OR_fetch.py: the published totals and the precinct feed "
            "must come from the SAME pull, and Oregon's totals rise daily.")

    total = sum(r["votes"] for r in rows)
    cov = total / published_statewide if published_statewide else 0.0
    sys.stderr.write(
        f"\n  all {len(pub_reporting)} candidate-district pairs in "
        f"{len(reporting)} reporting county/counties reconcile EXACTLY\n"
        f"  COVERAGE (not a failure): {total:,} of {published_statewide:,} "
        f"published statewide US House votes = {cov * 100:.2f}% at precinct "
        f"level; county_level_share {1 - cov:.4f}\n")
    return cov


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("api_dir", nargs="?", default=os.path.join("_raw", "OR", "api"))
    ap.add_argument("out_csv", nargs="?", default="OR_2026_house_precinct.csv")
    ap.add_argument("--totals", default=None,
                    help="published county totals CSV "
                         "(default: <api_dir>/../OR_county_totals_published.csv)")
    args = ap.parse_args(argv)

    api_dir = os.path.abspath(args.api_dir)
    totals = args.totals or os.path.join(os.path.dirname(api_dir),
                                         "OR_county_totals_published.csv")

    global RETRIEVED
    man = os.path.join(os.path.dirname(api_dir), "OR_fetch_manifest.json")
    if os.path.exists(man):
        RETRIEVED = json.load(open(man, encoding="utf-8"))["retrieved"]
    sys.stderr.write(f"[retrieved] {RETRIEVED} (from {man})\n")

    prec_by_cd = load_prec(api_dir)
    pub, county_tot, published_statewide = load_published(totals)

    reporting, votes = reporting_set(prec_by_cd)
    sys.stderr.write(f"[reporting set] measured by summing votes per county: "
                     f"{len(reporting)} of {len(votes)}\n")
    for c in sorted(reporting):
        sys.stderr.write(f"  {c}: {votes[c]:,} votes\n")
    silent = sorted(set(votes) - reporting)
    sys.stderr.write(f"[not reported] {len(silent)} counties returned an "
                     f"all-zero precinct roster; NOT emitted\n")
    if not reporting:
        raise SystemExit("no county has transmitted precinct detail - nothing to write")

    rows = build_rows(prec_by_cd, reporting)

    # One row per precinct x district x candidate. Split precincts (7 of 1,318
    # straddle two CDs) are legitimately present once per district and must
    # never be deduped.
    seen = set()
    for r in rows:
        k = (r["county_fips"], r["precinct_id"], r["district"], r["candidate"])
        if k in seen:
            raise SystemExit(f"duplicate precinct x district x candidate: {k}")
        seen.add(k)

    # precinct_id is a join key: whitespace in it is a hard error.
    for r in rows:
        pid = r["precinct_id"]
        if pid != pid.strip() or not pid:
            raise SystemExit(f"precinct_id {pid!r} has leading/trailing whitespace "
                             "or is empty - it is the join key")

    assert_reconciles(rows, pub, county_tot, published_statewide, reporting)

    rows.sort(key=lambda r: (r["county_fips"], r["district"], r["precinct"],
                             r["candidate"]))
    with open(args.out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore",
                           lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    sys.stderr.write(
        f"\nwrote {args.out_csv}: {len(rows)} rows, "
        f"{len({(r['county_fips'], r['precinct_id']) for r in rows})} precincts, "
        f"{len({r['county_fips'] for r in rows})} county/counties, "
        f"{len({r['district'] for r in rows})} districts, "
        f"{sum(r['votes'] for r in rows):,} votes\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
