#!/usr/bin/env python3
"""Build VT_2026_house_precinct.csv from the Vermont SoS election-night JSON.

Run with -I and pass the raw directory + output directory as arguments:

    python3 -I VT_build.py _raw/VT .

Run VT_fetch.py first; it writes a timestamped snapshot directory and verifies
the pull.  Vermont's data paths change on every refresh of the portal, so the
snapshot (not a recorded URL) is the reproducible input.

Inputs (whatever VT_fetch.py put in the snapshot, or the 2026-11-07 pull at
the root of _raw/VT):
  election_index.json             election manifest; carries `townDistricts`
  (or election_68d61e96.json)     (283 town x rep-district x sen-district
                                  reporting units, each with countyId/Name)
  vt2026_f.json                   federal contests by reporting unit
  vt2026_cty.json                 county contests by town (independent
                                  town -> county crosswalk, cross-checked)
  vt2026_turnout.json             ballots cast per town (cross-check)
  census_national_county2020.txt  Census county FIPS (authoritative)
  provenance.json                 optional; if present its source_url and
                                  retrieved are written into the CSV, so the
                                  file records the timestamped path that was
                                  actually live for that pull

Vermont has one at-large congressional district, so district = 1 everywhere.
Vermont's election geography is the TOWN (247 towns/cities, incl. 9
unorganized towns and gores that report under a host town's id).  The state
additionally publishes each town split by state rep district x state senate
district (283 units); those parts are SUMMED into the town for the main file
and kept verbatim in the _subtown sidecar.
"""
import collections
import csv
import json
import os
import sys

STATIC = "https://static.electionresults.vermont.gov/elections/"
ELECTION_GUID = "68d61e96-1d28-4210-8c1d-8e90512ae105"
FED_FILE = "68d61e96-1d28-4210-8c1d-8e90512ae105-f-20261107164314.json"
SOURCE_URL = STATIC + FED_FILE
RETRIEVED = "2026-11-07T21:49:00Z"

# Ballot candidates, keyed by the state's own candidate id.  Explicit map so no
# surname is ever guessed from a string.
CAND = {
    225757: ("Balint, Becca", "DEM"),
    225758: ("Malloy, Gerald", "REP"),
    213017: ('Seymour, Suzanne "Suz"', "IND"),
    213140: ("Walton, Ryan P.", "IND"),
    213272: ("Altair, Phoenix K.", "IND"),
    210400: ("Ortiz, Adam", "IND"),
}
PARTY_RAW_OK = {"DEMOCRATIC": "DEM", "REPUBLICAN": "REP", "INDEPENDENT": "IND"}

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]


def load(raw, *names):
    """First of `names` that exists in `raw`.  VT_fetch.py writes
    election_index.json; the 2026-11-07 pull used the GUID-stamped name."""
    for name in names:
        path = os.path.join(raw, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
    raise IOError("none of %r in %s" % (list(names), raw))


def county_fips_from_census(raw):
    """county name (upper, no ' County') -> (Title Case name, 5-digit FIPS)."""
    out = {}
    path = os.path.join(raw, "census_national_county2020.txt")
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) < 5 or p[0] != "VT":
                continue
            title = p[4][:-len(" County")] if p[4].endswith(" County") else p[4]
            out[title.upper()] = (title, p[1] + p[2])
    return out


def main():
    raw, outdir = sys.argv[1], sys.argv[2]

    # Vermont's data paths are timestamped and die on every portal refresh, so
    # prefer the provenance VT_fetch.py recorded for this snapshot.
    source_url, retrieved = SOURCE_URL, RETRIEVED
    prov_path = os.path.join(raw, "provenance.json")
    if os.path.exists(prov_path):
        with open(prov_path, encoding="utf-8") as fh:
            prov = json.load(fh)
        source_url, retrieved = prov["source_url"], prov["retrieved"]

    idx = load(raw, "election_index.json", "election_68d61e96.json")
    fed = load(raw, "vt2026_f.json")
    cty = load(raw, "vt2026_cty.json")
    turnout = load(raw, "vt2026_turnout.json")
    census = county_fips_from_census(raw)
    assert len(census) == 14, census

    # --- town -> county, from the state's own townDistricts table ----------
    town_county, town_name = {}, {}
    for t in idx["townDistricts"]:
        key = t["townId"]
        prev = town_county.setdefault(key, t["countyName"])
        assert prev == t["countyName"], (key, prev, t["countyName"])
        town_name[key] = t["townName"]
    assert len(town_county) == 247, len(town_county)

    # --- independent cross-check: the county-contest file ------------------
    check = {}
    for c in cty["d"][0]["co"]:
        for s in c["cs"]:
            if s["tn"] == "County Wide":
                continue
            prev = check.setdefault(s["tid"], s["ctyn"])
            assert prev == s["ctyn"], (s["tid"], prev, s["ctyn"])
    assert check == town_county, "the two state crosswalks disagree"

    # --- the US House contest ---------------------------------------------
    offices = [(o["oid"], o["on"]) for d in fed["d"] for o in d["o"]]
    assert offices == [(4, "REPRESENTATIVE TO CONGRESS")], offices
    contest = fed["d"][0]["o"][0]
    units = [e for e in contest["cs"] if e["tid"] != 0]
    statewide = [e for e in contest["cs"] if e["tid"] == 0][0]
    assert len(units) == 283, len(units)

    # TRAP: the reporting-unit key is the TRIPLE (town, repDistrict,
    # senateDistrict), not the pair.  Colchester's CHITTENDEN-20 appears twice
    # under two different senate districts; a (town, repDistrict) join drops
    # one of them -- 327 ballots in the 2026-11-07 pull.
    triples = [(e["tid"], e["repd"], e["send"]) for e in units]
    assert len(set(triples)) == len(units), "the unit triple is not unique"
    pairs = {(t, r) for t, r, _ in triples}
    if len(pairs) < len(triples):
        seen, dropped = set(), 0
        for e in units:
            if (e["tid"], e["repd"]) in seen:
                dropped += e["sc"]
            seen.add((e["tid"], e["repd"]))
        assert dropped > 0
        print("trap  a (town, repDistrict) join would drop %d ballots; "
              "keyed on the triple" % dropped)
    td_keys = {(t["townId"], t["repDistrict"], t["senateDistrict"])
               for t in idx["townDistricts"]}
    assert set(triples) == td_keys, "reporting units do not match townDistricts"

    # TRAP: the 9 unorganized towns and gores are listed by the state but
    # appear in NO reporting unit and cast NO votes -- absent by the source's
    # own accounting, not dropped here.  Essex Junction City (2022) is a 247th
    # town distinct from Essex Town, which is why the count is 247, not 246.
    uo = {t["townId"] for t in idx.get("unorganisedTowns", [])}
    assert len(uo) == 9, "%d unorganized towns/gores listed" % len(uo)
    assert not (uo & set(town_county)), \
        "an unorganized town/gore now reports; carry it into the CSV"
    for name in ("ESSEX JUNCTION CITY", "ESSEX TOWN"):
        assert name in set(town_name.values()), "%s missing" % name

    # ballots cast per town must equal the turnout file
    tvc = {t["tid"]: t["tvc"] for t in turnout["d"]}
    sc = collections.Counter()
    for e in units:
        sc[e["tid"]] += e["sc"]
    assert dict(sc) == tvc, "ballots cast disagree with the turnout file"

    def rows_for(unit):
        """(candidate, party, party_raw, votes) for one reporting unit."""
        for c in unit["rc"]:
            name, party = CAND[c["cid"]]
            assert PARTY_RAW_OK[c["pn"]] == party, c
            yield name, party, c["pn"], c["vc"]
        for c in unit["wc"]:
            # cid 0 is the state's pooled "OTHER WRITE-IN" bucket; the rest are
            # individually tallied write-in names.  Names are kept verbatim.
            yield c["cn"], "WRITEIN", "NA", c["vc"]
        yield "Overvotes", "OVER", "NA", unit["sv"]
        yield "Undervotes", "UNDER", "NA", unit["bv"]

    def emit(path, bucket_key, precinct_of, precinct_id_of):
        # TRAP: name collisions require SUMMING, not picking.  The same
        # candidate STRING can appear twice in one town under different
        # candidate ids -- Burlington has a write-in "GERALD MALLOY" beside
        # ballot candidate Malloy, Rutland City a write-in "BECCA BALINT" and
        # two separate "FICTIOUS" write-in records.  Aggregation is by
        # (unit, candidate string, party) and must be lossless.
        agg = collections.OrderedDict()
        raw_total = 0
        for e in units:
            bk = bucket_key(e)
            for name, party, praw, votes in rows_for(e):
                k = (bk, name, party, praw)
                agg[k] = agg.get(k, 0) + votes
                raw_total += votes
        assert sum(agg.values()) == raw_total, \
            "aggregation lost votes -- a collision was picked, not summed"
        out = []
        for (bk, name, party, praw), votes in agg.items():
            tid = bk[0] if isinstance(bk, tuple) else bk
            ctyn = town_county[tid]
            title, fips = census[ctyn]
            out.append({
                "state": "VT", "state_fips": "50",
                "county": title, "county_fips": fips,
                "precinct": precinct_of(bk), "precinct_id": precinct_id_of(bk),
                "district": "1", "office": "US House",
                "candidate": name, "party": party, "party_raw": praw,
                "votes": str(votes),
                "source_url": source_url, "retrieved": retrieved,
            })
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
            w.writeheader()
            w.writerows(out)
        return out

    main_rows = emit(
        os.path.join(outdir, "VT_2026_house_precinct.csv"),
        lambda e: e["tid"],
        lambda tid: town_name[tid],
        lambda tid: str(tid),
    )
    sub_rows = emit(
        os.path.join(outdir, "VT_2026_house_precinct_subtown.csv"),
        lambda e: (e["tid"], e["repd"], e["send"]),
        lambda bk: "%s | %s | %s" % (town_name[bk[0]], bk[1], bk[2]),
        lambda bk: "NA",
    )

    # --- reconciliation ----------------------------------------------------
    def tally(rows):
        t = collections.Counter()
        for r in rows:
            t[(r["candidate"], r["party"])] += int(r["votes"])
        return t

    pub = collections.Counter()
    for c in statewide["rc"]:
        pub[CAND[c["cid"]][0], CAND[c["cid"]][1]] += c["vc"]
    for c in statewide["wc"]:
        pub[c["cn"], "WRITEIN"] += c["vc"]
    pub["Overvotes", "OVER"] += statewide["sv"]
    pub["Undervotes", "UNDER"] += statewide["bv"]

    for label, rows in (("main", main_rows), ("subtown", sub_rows)):
        t = tally(rows)
        tot = sum(t.values())
        print("%-8s rows=%-6d precincts=%-5d votes=%d"
              % (label, len(rows), len({r["precinct"] for r in rows}), tot))
        assert tot == statewide["sc"], (tot, statewide["sc"])
        assert t == pub, [k for k in set(t) | set(pub) if t[k] != pub[k]]

    print("published 'Total Votes Cast' = %d  -> matches" % statewide["sc"])
    for k in ("Balint, Becca", "Malloy, Gerald"):
        print("  %-16s %7d" % (k, sum(v for (n, _), v in pub.items() if n == k)))


if __name__ == "__main__":
    main()
