#!/usr/bin/env python3
"""Build MT_2026_house_precinct.csv from the Montana SoS election-night web service.

Source: https://esersws.mt.gov/ResultsAjax.svc/GetMapData
        ?type=FED&category=PREC&raceID=<raceID>&osn=0&county=0&party=0
raceID 450000000004067 = US REPRESENTATIVE 1ST CONGRESSIONAL
raceID 450000000004068 = US REPRESENTATIVE 2ND CONGRESSIONAL

The service is the data layer behind electionresults.mt.gov (ServiceRoot in the
page's inline JS; the precinct call is built in /Scripts/BuildPrecincts.js).
county=0 returns every precinct in the race statewide in one response.

Measurements only. This script hard-fails on any reconciliation mismatch rather
than adjusting a number.

Usage: python3 -I MT_build.py <raw_dir> <out_csv>
"""
import collections
import csv
import json
import os
import sys

STATE = "MT"
STATE_FIPS = "30"
RETRIEVED = "2026-11-07T22:11:00Z"
API = ("https://esersws.mt.gov/ResultsAjax.svc/GetMapData"
       "?type=FED&category=PREC&raceID={rid}&osn=0&county=0&party=0")

RACES = {"450000000004067": 1, "450000000004068": 2}

# Published district totals, read off the SoS contest pages
# https://electionresults.mt.gov/SearchResults.aspx?ID=593  (1st CD)
# https://electionresults.mt.gov/SearchResults.aspx?ID=594  (2nd CD)
# and the statewide xlsx export (ResultsExport.aspx -> "Statewide Export").
PUBLISHED = {
    1: {"AARON FLINT": 122694, "SAM FORSTAG": 132003, "NICK SHEEDY": 7522},
    2: {"TROY DOWNING": 127346, "BRIAN J MILLER": 70431,
        "PATRICK MCCRACKEN": 4003, "MICHAEL D EISENHAUER": 17079},
}
PUBLISHED_PRECINCTS = {1: 346, 2: 383}

# The feed prints candidates as uppercase "FIRST [MIDDLE] LAST". Only seven
# candidates exist across both districts, so the Last, First Middle rendering is
# an explicit hand-checked map, not a parse. An unexpected name is a hard error.
CANDIDATES = {
    "AARON FLINT": "Flint, Aaron",
    "SAM FORSTAG": "Forstag, Sam",
    "NICK SHEEDY": "Sheedy, Nick",
    "TROY DOWNING": "Downing, Troy",
    "BRIAN J MILLER": "Miller, Brian J",
    "PATRICK MCCRACKEN": "McCracken, Patrick",
    "MICHAEL D EISENHAUER": "Eisenhauer, Michael D",
}

PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "IND": "IND"}


def county_fips(census_path):
    """{normalized county name: 5-digit FIPS} from the Census 2020 code file."""
    out = {}
    with open(census_path, encoding="utf-8") as fh:
        next(fh)
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) < 5 or p[0] != "MT":
                continue
            name = p[4]
            if name.endswith(" County"):
                name = name[: -len(" County")]
            out[name.upper()] = p[1] + p[2]
    if len(out) != 56:
        sys.exit(f"FATAL: expected 56 MT counties in {census_path}, got {len(out)}")
    codes = sorted(int(v[2:]) for v in out.values())
    if codes != list(range(1, 112, 2)):
        sys.exit("FATAL: MT county FIPS set is not 30001-30111 odd")
    return out


def norm_county(name):
    """The state prints 'Lewis & Clark'; Census prints 'Lewis and Clark'."""
    return name.upper().replace("&", "AND").replace("  ", " ").strip()


def main():
    raw, out_csv = sys.argv[1], sys.argv[2]
    fips = county_fips(os.path.join(raw, "MT_census_national_county2020.txt"))

    rows = []
    for rid, cd in sorted(RACES.items()):
        path = os.path.join(raw, f"GetMapData_PREC_{rid}.json")
        recs = json.load(open(path, encoding="utf-8"))["d"]
        src = API.format(rid=rid)

        seen_cand = collections.Counter()
        precincts = set()
        for r in recs:
            if int(r["RaceID"]) != int(rid):
                sys.exit(f"FATAL: RaceID {r['RaceID']} in {path} (want {rid})")
            cname = r["CountyName"]
            key = norm_county(cname)
            if key not in fips:
                sys.exit(f"FATAL: county {cname!r} not in the Census MT list")
            cand = r["calcCandidate"]
            if cand not in CANDIDATES:
                sys.exit(f"FATAL: unmapped candidate {cand!r} in CD{cd}")
            pc = r["PartyCode"]
            if pc not in PARTY:
                sys.exit(f"FATAL: unmapped party code {pc!r} for {cand!r}")
            votes = int(r["calcCandidateVotes"])
            if votes < 0:
                sys.exit(f"FATAL: negative votes {votes} for {cand!r}")
            prec = str(r["PrecinctName"]).strip()
            if not prec:
                sys.exit(f"FATAL: empty PrecinctName in {cname} CD{cd}")
            precincts.add((cname, prec))
            seen_cand[cand] += votes
            rows.append({
                "state": STATE,
                "state_fips": STATE_FIPS,
                "county": cname,
                "county_fips": fips[key],
                "precinct": prec,
                "precinct_id": str(r["StatePrecinctID"]),
                "district": str(cd),
                "office": "US House",
                "candidate": CANDIDATES[cand],
                "party": PARTY[pc],
                "party_raw": r["PartyName"],
                "votes": str(votes),
                "source_url": src,
                "retrieved": RETRIEVED,
            })

        # reconcile against the SoS published district totals
        if dict(seen_cand) != PUBLISHED[cd]:
            sys.exit(f"FATAL: CD{cd} candidate totals {dict(seen_cand)} != "
                     f"published {PUBLISHED[cd]}")
        if len(precincts) != PUBLISHED_PRECINCTS[cd]:
            sys.exit(f"FATAL: CD{cd} has {len(precincts)} precincts, "
                     f"published {PUBLISHED_PRECINCTS[cd]}")
        if set(CANDIDATES) & set(seen_cand) != set(PUBLISHED[cd]):
            sys.exit(f"FATAL: CD{cd} candidate set mismatch")

    # no duplicate precinct x district x candidate rows
    dup = collections.Counter(
        (r["county_fips"], r["precinct"], r["district"], r["candidate"]) for r in rows)
    bad = [k for k, v in dup.items() if v > 1]
    if bad:
        sys.exit(f"FATAL: {len(bad)} duplicate rows, e.g. {bad[:3]}")

    statewide = sum(int(r["votes"]) for r in rows)
    want = sum(sum(v.values()) for v in PUBLISHED.values())
    if statewide != want:
        sys.exit(f"FATAL: statewide {statewide} != {want}")

    cols = ["state", "state_fips", "county", "county_fips", "precinct",
            "precinct_id", "district", "office", "candidate", "party",
            "party_raw", "votes", "source_url", "retrieved"]
    rows.sort(key=lambda r: (r["county_fips"], r["district"],
                             int(r["precinct_id"]), r["candidate"]))
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    nprec = len(set((r["county_fips"], r["precinct"]) for r in rows))
    print(f"wrote {out_csv}")
    print(f"  rows        {len(rows)}")
    print(f"  precincts   {nprec}")
    print(f"  counties    {len(set(r['county_fips'] for r in rows))}")
    print(f"  districts   {sorted(set(r['district'] for r in rows))}")
    print(f"  total votes {statewide}")


if __name__ == "__main__":
    main()
