#!/usr/bin/env python3
"""Build MT_2026_house_precinct.csv from the Montana SoS election-night web service.

Source: https://esersws.mt.gov/ResultsAjax.svc/GetMapData
        ?type=FED&category=PREC&raceID=<raceID>&osn=0&county=0&party=0
The raceIDs (450000000004067 = 1st CD, 450000000004068 = 2nd CD in 2026) are
re-read by MT_fetch.py from the portal every run and recorded in the snapshot's
_meta.json; this script takes them from there.

The service is the data layer behind electionresults.mt.gov (ServiceRoot in the
page's inline JS; the precinct call is built in /Scripts/BuildPrecincts.js).
county=0 returns every precinct in the race statewide in one response.

Reconciliation (all hard failures, nothing is ever adjusted):
  1. precinct rows summed by candidate == the totals printed on the portal's
     own contest page (SearchResults.aspx?ID=NNN, saved in the same snapshot),
     candidate for candidate, and the page's "total votes" line;
  2. precinct rows summed by county x candidate == the service's category=CTY
     call, every cell;
  3. distinct precincts per district == the contest page's "Precincts ... /N".

Measurements only.

Usage: python3 -I MT_build.py [raw_snapshot_dir] [out_csv]
  defaults: _raw/MT/<the snapshot named in _raw/MT/LATEST>, MT_2026_house_precinct.csv
"""
import collections
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = "MT"
STATE_FIPS = "30"
API = ("https://esersws.mt.gov/ResultsAjax.svc/GetMapData"
       "?type=FED&category=PREC&raceID={rid}&osn=0&county=0&party=0")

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
ORD = {1: "1ST", 2: "2ND"}


def published_totals(raw, cd):
    """Read the contest page for CD `cd`: ({candidate: votes}, total, n_precincts)."""
    for fn in sorted(os.listdir(raw)):
        if not fn.startswith("SearchResults_"):
            continue
        t = open(os.path.join(raw, fn), encoding="utf-8", errors="replace").read()
        s = re.sub(r"<script.*?</script>", " ", t, flags=re.S)
        s = re.sub(r"<[^>]+>", "|", s)
        s = re.sub(r"\s*\|[\s|]*", "|", s)
        title = f"|UNITED STATES REPRESENTATIVE {ORD[cd]} CONGRESSIONAL|"
        if title not in s:
            continue
        seg = s[s.index(title):]
        m = re.search(r"\|Precincts Fully: (\d+)/(\d+)\|Partially: (\d+)/(\d+)\|(.*?)\|total votes\|([\d,]+)\|", seg)
        if not m:
            sys.exit(f"FATAL: cannot parse totals block in {fn}")
        toks = m.group(5).split("|")
        if len(toks) % 3:
            sys.exit(f"FATAL: candidate block in {fn} is not name|party|votes triples: {toks}")
        tot = {toks[i]: int(toks[i + 2].replace(",", "")) for i in range(0, len(toks), 3)}
        total = int(m.group(6).replace(",", ""))
        if sum(tot.values()) != total:
            sys.exit(f"FATAL: {fn} candidates sum {sum(tot.values())} != its total {total}")
        n = int(m.group(2))
        print(f"  CD{cd} contest page {fn}: fully {m.group(1)}/{n}, partially {m.group(3)}/{n}, total {total}")
        return tot, total, n
    sys.exit(f"FATAL: no contest page for CD {cd} in {raw}")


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
    if len(sys.argv) > 1:
        raw = sys.argv[1]
    else:
        latest = open(os.path.join(HERE, "_raw", "MT", "LATEST")).read().strip()
        raw = os.path.join(HERE, "_raw", "MT", latest)
    out_csv = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "MT_2026_house_precinct.csv")
    meta = json.load(open(os.path.join(raw, "_meta.json")))
    RETRIEVED = meta["retrieved"]
    RACES = {v: int(k) for k, v in meta["race_ids"].items()}
    print(f"raw {raw} (portal last updated {meta.get('portal_last_updated')})")
    fips = county_fips(os.path.join(raw, "MT_census_national_county2020.txt"))

    rows = []
    grand = 0
    for rid, cd in sorted(RACES.items()):
        PUB, PUB_TOTAL, PUB_NPREC = published_totals(raw, cd)
        grand += PUB_TOTAL
        by_cty = collections.Counter()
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
            by_cty[(norm_county(cname), cand)] += votes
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

        # 1. reconcile against the portal's own published district totals
        if dict(seen_cand) != PUB:
            sys.exit(f"FATAL: CD{cd} candidate totals {dict(seen_cand)} != "
                     f"published {PUB}")
        if len(precincts) != PUB_NPREC:
            sys.exit(f"FATAL: CD{cd} has {len(precincts)} precincts, "
                     f"published {PUB_NPREC}")
        # 2. every county x candidate cell against the service's category=CTY call
        cty = collections.Counter()
        for r in json.load(open(os.path.join(raw, f"GetMapData_CTY_{rid}.json"), encoding="utf-8"))["d"]:
            cty[(norm_county(r["CountyName"]), r["calcCandidate"])] += int(r["calcCandidateVotes"])
        if cty != by_cty:
            diff = {k: (by_cty.get(k), cty.get(k)) for k in set(cty) | set(by_cty) if cty.get(k) != by_cty.get(k)}
            sys.exit(f"FATAL: CD{cd} precinct sums != category=CTY in {len(diff)} cells, e.g. {list(diff.items())[:5]}")
        print(f"  CD{cd}: {len(precincts)} precincts, {sum(seen_cand.values())} votes == contest page; "
              f"{len(cty)} county x candidate cells == category=CTY")

    # no duplicate precinct x district x candidate rows
    dup = collections.Counter(
        (r["county_fips"], r["precinct"], r["district"], r["candidate"]) for r in rows)
    bad = [k for k, v in dup.items() if v > 1]
    if bad:
        sys.exit(f"FATAL: {len(bad)} duplicate rows, e.g. {bad[:3]}")

    statewide = sum(int(r["votes"]) for r in rows)
    want = grand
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
