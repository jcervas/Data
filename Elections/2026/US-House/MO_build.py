#!/usr/bin/env python3
"""Build MO_2026_house_precinct.csv from the Tally ENR St. Louis County export.

COVERAGE WARNING -- this file is PARTIAL BY CONSTRUCTION. It contains exactly
one of Missouri's 115 county-equivalents: St. Louis County (FIPS 29189), which
is the only Missouri jurisdiction publishing machine-readable precinct results
for the 2026 general. It covers part of MO-1 and part of MO-2 and nothing else.
Missouri has no statewide precinct source; see _status/MO.json.

The script RECONCILES against the Secretary of State's own published
county-by-candidate figures in
    _raw/MO/MO_2026_house_county_by_candidate_unofficial.csv
and raises rather than writing a non-reconciling file.

Run MO_fetch.py first.
"""
import csv
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "MO")
OUT = os.path.join(HERE, "MO_2026_house_precinct.csv")
TOTALS = os.path.join(RAW, "MO_2026_house_county_by_candidate_unofficial.csv")

GUID = "a3c1db39-6def-4ac8-b9bd-b33592113c8a"
SRC = ("https://results.tally-enr.com/results/stl/%s/FullDataFile.json" % GUID)
IN = os.path.join(RAW, "MO_stl_tally_FullDataFile_%s.json" % GUID[:8])

COUNTY_NAME = "St. Louis"      # as the Secretary of State prints it
COUNTY_FIPS = "29189"          # NOT 29510, which is St. Louis City
STATE_FIPS = "29"

# The Tally export carries only a PartyID GUID per choice, never a party string.
# These three GUIDs are stable across both US House contests in the file. The
# party labels and the Title Case candidate spellings below are the Secretary of
# State's own, taken from the ENR "Pick a Race" view and cross-checked
# candidate-by-candidate against this file. Explicit mapping, not a heuristic:
# there are six candidates, and a name-splitting rule would mis-handle the
# suffix in "Paul Berry III" and the three-token "Brandon Coulter Daugherty".
PARTY_BY_GUID = {
    "1de8bb5e-be0a-4778-a4cf-7f7f8a4eeeac": ("REP", "Republican"),
    "de6d8039-d674-4981-9cbb-580b1140e17f": ("DEM", "Democratic"),
    "ad4883f3-b3c4-435a-96b6-597d10016e57": ("LIB", "Libertarian"),
}

# Tally's upper-case choice name -> (SoS county-table name, SCHEMA "Last, First")
CANDIDATES = {
    "PAUL BERRY III":            ("Paul Berry III",            "Berry, Paul III"),
    "WESLEY BELL":               ("Wesley Bell",               "Bell, Wesley"),
    "TOM SCHMITZ":               ("Tom Schmitz",               "Schmitz, Tom"),
    "ANN WAGNER":                ("Ann Wagner",                "Wagner, Ann"),
    "FRED WELLMAN":              ("Fred Wellman",              "Wellman, Fred"),
    "BRANDON COULTER DAUGHERTY": ("Brandon Coulter Daugherty", "Daugherty, Brandon Coulter"),
}

DISTRICT_BY_CONTEST = {
    "U.S. REPRESENTATIVE -  DISTRICT 1": 1,
    "U.S. REPRESENTATIVE -  DISTRICT 2": 2,
}


def load_sos_targets():
    """SoS published St. Louis County figures: {(district, sos_name): votes}."""
    if not os.path.exists(TOTALS):
        sys.exit("missing reconciliation target %s" % TOTALS)
    out = {}
    with open(TOTALS, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["jurisdiction"] != COUNTY_NAME:
                continue
            out[(int(r["district"]), r["candidate"])] = int(r["votes"])
    if not out:
        sys.exit("no %s rows found in %s" % (COUNTY_NAME, TOTALS))
    return out


def main():
    if not os.path.exists(IN):
        sys.exit("missing %s -- run MO_fetch.py first" % IN)
    with open(IN, encoding="utf-8") as fh:
        d = json.load(fh)

    ed = d.get("ElectionData") or {}
    if ed.get("ElectionID") != GUID:
        sys.exit("ElectionID %s != expected %s" % (ed.get("ElectionID"), GUID))
    official = bool(ed.get("IsOfficial"))
    print("ElectionID %s  IsOfficial=%s" % (GUID, official))
    print("Message: %s" % ed.get("ElectionMessage"))

    retrieved = datetime.fromtimestamp(os.path.getmtime(IN), timezone.utc)
    retrieved = retrieved.strftime("%Y-%m-%dT%H:%M:%SZ")

    rows = []
    seen_contests = []
    for c in d.get("ContestData") or []:
        name = c.get("ContestName")
        if name not in DISTRICT_BY_CONTEST:
            continue
        cd = DISTRICT_BY_CONTEST[name]
        seen_contests.append(name)
        locs = c.get("Locations") or {}
        if set(locs) != {COUNTY_FIPS}:
            sys.exit("contest %r county keys %s, expected only %s"
                     % (name, sorted(locs), COUNTY_FIPS))
        precincts = (locs[COUNTY_FIPS].get("Locations") or {})
        if not precincts:
            sys.exit("contest %r has no precinct nodes" % name)
        for pid, pnode in precincts.items():
            pname = pnode.get("LocationName") or pid
            for ch in (pnode.get("Choices") or []):
                raw = (ch.get("Name") or "").strip()
                if raw not in CANDIDATES:
                    sys.exit("unmapped candidate %r in %r" % (raw, name))
                if ch.get("PartyID") not in PARTY_BY_GUID:
                    sys.exit("unmapped PartyID %r for %r" % (ch.get("PartyID"), raw))
                party, party_raw = PARTY_BY_GUID[ch["PartyID"]]
                _, pretty = CANDIDATES[raw]
                # Tally writes JSON null, not 0, for a candidate with no votes
                # in a precinct (180 of 2,922 US House choice rows here). That
                # null IS zero, not missing: in every precinct with a mix of
                # nulls and integers, the integers sum exactly to the
                # precinct's own TotalVotes, and treating null as 0 reproduces
                # the Secretary of State's county figures to the vote (the
                # assertion below). The 18 precincts whose every choice is null
                # are the non-reporting ones (974 total, 956 reporting); they
                # are emitted as 0-vote rows so the precinct roster stays
                # complete rather than silently losing precincts.
                votes = ch.get("TotalVotes")
                if votes is None:
                    votes = 0
                if not isinstance(votes, int) or votes < 0:
                    sys.exit("bad TotalVotes %r for %r in %s" % (votes, raw, pid))
                # Guard the one real double-count risk: never let a per-mode
                # figure stand in for the all-modes total.
                modes = ch.get("Votes") or []
                if modes and sum((m.get("Votes") or 0) for m in modes) != votes:
                    sys.exit("mode split != TotalVotes for %r in %s" % (raw, pid))
                rows.append({
                    "state": "MO",
                    "state_fips": STATE_FIPS,
                    "county": COUNTY_NAME,
                    "county_fips": COUNTY_FIPS,
                    "precinct": pname,
                    "precinct_id": pid,
                    "district": cd,
                    "office": "US House",
                    "candidate": pretty,
                    "party": party,
                    "party_raw": party_raw,
                    "votes": votes,
                    "source_url": SRC,
                    "retrieved": retrieved,
                })

    if sorted(seen_contests) != sorted(DISTRICT_BY_CONTEST):
        sys.exit("expected both US House contests, saw %s" % seen_contests)
    if not rows:
        sys.exit("no rows built")

    # ---- reconciliation: refuse to write a file that does not add up --------
    targets = load_sos_targets()
    got = {}
    for r in rows:
        sos_name = next(s for _, (s, p) in CANDIDATES.items() if p == r["candidate"])
        got[(r["district"], sos_name)] = got.get((r["district"], sos_name), 0) + r["votes"]

    bad = []
    for key in sorted(set(targets) | set(got)):
        want, have = targets.get(key), got.get(key)
        flag = "OK" if want == have else "MISMATCH"
        print("  CD%-2s %-28s source=%-8s SoS=%-8s %s"
              % (key[0], key[1], have, want, flag))
        if want != have:
            bad.append((key, have, want))
    if bad:
        for key, have, want in bad:
            print("MISMATCH %s: built %s, SoS published %s" % (key, have, want))
        sys.exit("RECONCILIATION FAILED -- refusing to write %s" % OUT)

    nprec = len({(r["district"], r["precinct_id"]) for r in rows})
    print("\nreconciles: %d rows, %d precinct x district units, %d votes"
          % (len(rows), nprec, sum(r["votes"] for r in rows)))

    cols = ["state", "state_fips", "county", "county_fips", "precinct",
            "precinct_id", "district", "office", "candidate", "party",
            "party_raw", "votes", "source_url", "retrieved"]
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("wrote %s" % OUT)
    print("NOTE: PARTIAL -- St. Louis County (29189) only, 1 of 115 "
          "Missouri county-equivalents, part of MO-1 and part of MO-2.")


if __name__ == "__main__":
    main()
