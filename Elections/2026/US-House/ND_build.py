#!/usr/bin/env python3
"""Build ND_2026_house_precinct.csv from the ND SoS election-night bulk export.

    python3 -I ND_build.py <FullDataFile.json> <GetElectionInfo.json> <out.csv>
        [--retrieved 2026-11-07T21:54:00Z] [--source-url https://...]
        [--contest-id 22055]

Inputs come from ND_fetch.py, which re-reads the discovery chain and writes an
immutable snapshot under _raw/ND/.  Run that first; it prints the exact
rebuild command, including the --retrieved stamp for its own snapshot.
Defaults reproduce the 2026-11-07 election-night CSV byte for byte.

EVERY CONTROL TOTAL IS READ FROM THE RAW FILE, never hard-coded here: the
statewide contest total, the per-candidate totals, the declared precinct
count, the per-county totals, the choice table and the party names all come
out of the snapshot.  So the post-canvass re-run supplies its own new targets
and this script needs no edit to check them.

This script HARD-FAILS rather than adjusting.  Any disagreement between the
precinct rows and the state's own county or statewide totals, any unmapped
party, any unexpected vote type, any precinct name that is not ND's 6-digit
code, any county FIPS outside 38001-38105 odd -- all exit non-zero and write
nothing.  Measurements only: nothing is modeled, estimated or allocated.

Source (see ND_fetch.py for why the obvious host is a decoy):
  https://resultsnd.sos.nd.gov/results/north-dakota/<eid>/FullDataFile.json
  election 348 = 2026 General; the JSON the SoS "Election Night Reporting"
  SPA at resultsnd.sos.nd.gov loads.  results.sos.nd.gov is a DIFFERENT host
  and is still parked on the 2024 general.

Structure of the feed, per contest:
  ContestData[] -> Locations{county FIPS} -> Locations{precinct locationID}
  Each node carries Choices[] with TotalVotes and Votes[] by VoteTypeID.
  Election 348 declares exactly one vote type ("1" = "All"), so there are no
  mode splits to capture and no bymode sidecar is written.

PRECINCT NAMING.  North Dakota prints precinct names as a 6-digit code
(2-digit county sequence + 4-digit precinct code), e.g. "013901" for the
single Adams County precinct.  The results feed publishes NO descriptive
precinct name anywhere -- not in FullDataFile, not in GetElectionInfo.  So
`precinct` carries that printed code verbatim and `precinct_id` carries the
feed's own locationID (the 4-digit tail).

The 6-digit code is unique statewide (358 distinct codes, 53 distinct county
prefixes) and is the join key to the first 6 characters of PPartID in
  https://resultsnd.sos.nd.gov/gis/states/north-dakota/
      counties-precincts/<countyFIPS>-precincts.json
which is ND's candidate precinct-boundary source.  That join is NOT 1:1 (635
features for 358 precincts; parts must be dissolved) and is exact in only
45 of 53 counties.  The layer's name attributes are RAGGED, not null: it is a
union of per-county submissions, and descriptive precinct names exist in just
two counties (Richland Precinct_1, McKenzie NICKNAME).  Measured county by
county and recorded under "geography" in _status/ND.json -- read that before
attempting any statewide precinct join.

DO NOT RECLASSIFY THE EIGHT VOTE-BY-MAIL COUNTIES.  Adams, Dickey, Foster,
Golden Valley, Oliver, Ransom, Sheridan and Wells (9,173 votes, 3.91% of the
statewide vote) each report ONE COUNTYWIDE PRECINCT, because they vote by
mail.  That precinct carries a REAL ND precinct code, it is ND's own
reporting granularity, and it is NOT a pooled absentee / early / countywide
row -- so SCHEMA.md rule 3 does not apply to it, its precinct_id is a real
code rather than NA, and county_level_share stays a true 0.0.  Across all 53
counties the precinct sums equal the county totals exactly, which is the
proof that ND's counties distributed their absentee and mail ballots into
home precincts rather than pooling them.  Nothing here is allocated.
"""
import argparse
import csv
import json
import os
import re
import sys

CONTEST_NAME = "Representative in Congress"   # the at-large seat
DISTRICT = "1"                                # ND is a single at-large district

# defaults reproduce the 2026-11-07 election-night retrieval byte for byte;
# ND_fetch.py prints the right values for any later snapshot
DEFAULT_SOURCE_URL = ("https://resultsnd.sos.nd.gov/results/north-dakota/348/"
                      "FullDataFile.json")
DEFAULT_RETRIEVED = "2026-11-07T21:54:00Z"

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

# feed PartyID -> normalized party. "NON" is used only by the pooled write-in
# choice (ChoiceID 9901) in this contest.
PARTY = {"REP": "REP", "DEM": "DEM", "IND": "IND", "NON": "WRITEIN",
         "LIB": "LIB", "GRE": "GRN", "CON": "CON", "ADP": "OTH",
         "OTH": "OTH"}

EXPECTED_FIPS = [f"38{n:03d}" for n in range(1, 106, 2)]   # 53 counties


def clean(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def candidate_name(raw):
    """'Julie  Fedorchak ' -> 'Fedorchak, Julie'.  Write-in stays verbatim."""
    n = clean(raw)
    if n.lower() in ("write-in", "writein", "write in"):
        return n
    parts = n.split(" ")
    if len(parts) < 2:
        return n
    return f"{parts[-1]}, {' '.join(parts[:-1])}"


def main():
    ap = argparse.ArgumentParser(
        description="Build ND_2026_house_precinct.csv from an ND_fetch.py "
                    "snapshot.  Hard-fails rather than adjusting.")
    ap.add_argument("raw_path", nargs="?", help="FullDataFile_<eid>.json")
    ap.add_argument("info_path", nargs="?", help="GetElectionInfo_<eid>.json")
    ap.add_argument("out_path", nargs="?", help="output CSV")
    ap.add_argument("--latest", action="store_true",
                    help="build from the newest snapshot in _raw/ND/MANIFEST.json "
                         "(paths, retrieved and source_url all taken from it) "
                         "into ND_2026_house_precinct.csv; for the pipeline")
    ap.add_argument("--retrieved", default=DEFAULT_RETRIEVED,
                    help="ISO-8601 UTC stamp for the `retrieved` column; "
                         "use the snapshot's meta.json value")
    ap.add_argument("--source-url", default=DEFAULT_SOURCE_URL,
                    help="exact URL the numbers came from")
    ap.add_argument("--contest-id", default=None,
                    help="pin the contest id; default resolves by name")
    args = ap.parse_args()
    if args.latest:
        here = os.path.dirname(os.path.abspath(__file__))
        rawdir = os.path.join(here, "_raw", "ND")
        last = json.load(open(os.path.join(rawdir, "MANIFEST.json")))[-1]
        snap = os.path.join(rawdir, last["snapshot"])
        eid = last["election_id"]
        args.raw_path = os.path.join(snap, f"FullDataFile_{eid}.json")
        args.info_path = os.path.join(snap, f"GetElectionInfo_{eid}.json")
        args.out_path = args.out_path or os.path.join(here, "ND_2026_house_precinct.csv")
        args.retrieved, args.source_url = last["retrieved"], last["source_url"]
        print(f"--latest: {last['snapshot']} {last['version_id']} official={last['is_official']}")
    if not (args.raw_path and args.info_path and args.out_path):
        ap.error("give raw_path info_path out_path, or --latest")
    raw_path, info_path, out_path = (args.raw_path, args.info_path,
                                     args.out_path)
    source_url, retrieved = args.source_url, args.retrieved
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        sys.exit(f"--retrieved {retrieved!r} is not ISO-8601 UTC")
    if not source_url.startswith("http"):
        sys.exit(f"--source-url {source_url!r} is not a URL")

    data = json.load(open(raw_path, encoding="utf-8"))
    info = json.load(open(info_path, encoding="utf-8"))

    # source's own party strings, for party_raw
    party_name = {k: v.get("partyName") or k
                  for k, v in (info["response"]["parties"] or {}).items()}

    # resolve the contest from the raw file -- by pinned id if given, else by
    # the printed contest name, so no id is baked into this script
    all_contests = data.get("ContestData") or []
    if not all_contests:
        sys.exit("ContestData is empty; this is not a usable snapshot")
    if args.contest_id:
        contests = [c for c in all_contests
                    if str(c["ContestID"]) == args.contest_id]
        if len(contests) != 1:
            sys.exit(f"expected 1 contest {args.contest_id}, "
                     f"found {len(contests)}")
        if clean(contests[0]["ContestName"]) != CONTEST_NAME:
            sys.exit(f"contest {args.contest_id} is "
                     f"{contests[0]['ContestName']!r}, not {CONTEST_NAME!r}")
    else:
        contests = [c for c in all_contests
                    if clean(c["ContestName"]) == CONTEST_NAME]
        if len(contests) != 1:
            sys.exit(f"expected exactly one {CONTEST_NAME!r} contest, found "
                     f"{len(contests)}: "
                     f"{[c['ContestID'] for c in contests]}")
    contest = contests[0]
    contest_id = str(contest["ContestID"])

    counties = contest["Locations"]
    if sorted(counties) != EXPECTED_FIPS:
        sys.exit("county FIPS set does not match the 53 expected ND counties: "
                 f"missing={sorted(set(EXPECTED_FIPS) - set(counties))} "
                 f"extra={sorted(set(counties) - set(EXPECTED_FIPS))}")

    # statewide choice table: ChoiceID -> (candidate, party, party_raw)
    choices = {}
    for ch in contest["Choices"]:
        pid = ch["PartyID"]
        if pid not in PARTY:
            sys.exit(f"unmapped PartyID {pid!r}")
        choices[ch["ChoiceID"]] = (candidate_name(ch["Name"]), PARTY[pid],
                                   party_name.get(pid, pid))
    if contest.get("WriteinChoices"):
        sys.exit("WriteinChoices is non-empty; itemized write-ins need handling")

    rows = []
    row_choice = []        # ChoiceID parallel to rows, for the control check
    total = 0
    n_prec = 0
    for fips in EXPECTED_FIPS:
        cnode = counties[fips]
        county = clean(cnode["LocationName"])
        precincts = cnode.get("Locations") or {}
        if not precincts:
            sys.exit(f"county {fips} ({county}) has no precinct children")
        cty_prec_total = 0
        for pid in sorted(precincts):
            p = precincts[pid]
            pname = clean(p["LocationName"])
            if not re.fullmatch(r"\d{6}", pname):
                sys.exit(f"unexpected precinct name {pname!r} in {fips}")
            n_prec += 1
            for ch in p["Choices"]:
                cid = ch["ChoiceID"]
                if cid not in choices:
                    sys.exit(f"choice {cid} in {fips}/{pid} not in contest")
                cand, party, praw = choices[cid]
                # one vote type ("All") in this election; sum defensively so a
                # later mode split would be caught by the reconcile below
                vt = ch.get("Votes") or []
                if {v["VoteTypeID"] for v in vt} - {"1"}:
                    sys.exit(f"unexpected VoteTypeID in {fips}/{pid}")
                votes = sum(int(v["Votes"]) for v in vt)
                if "TotalVotes" in ch and int(ch["TotalVotes"]) != votes:
                    sys.exit(f"TotalVotes != sum(Votes) at {fips}/{pid}/{cid}")
                cty_prec_total += votes
                total += votes
                rows.append({
                    "state": "ND", "state_fips": "38",
                    "county": county, "county_fips": fips,
                    "precinct": pname, "precinct_id": pid,
                    "district": DISTRICT, "office": "US House",
                    "candidate": cand, "party": party, "party_raw": praw,
                    "votes": str(votes),
                    "source_url": source_url, "retrieved": retrieved,
                })
                row_choice.append(cid)
        if cty_prec_total != int(cnode["TotalVotes"]):
            sys.exit(f"{fips} {county}: precincts sum {cty_prec_total} != "
                     f"county total {cnode['TotalVotes']}")

    # ---- control totals, all read from the raw snapshot ----
    if total != int(contest["TotalVotes"]):
        sys.exit(f"statewide {total} != contest TotalVotes "
                 f"{contest['TotalVotes']}")
    if n_prec != int(contest["TotalPrecincts"]):
        sys.exit(f"{n_prec} precincts != declared {contest['TotalPrecincts']}")
    if int(contest["TotalPrecincts"]) != int(contest["PrecinctsReporting"]):
        sys.exit(f"reporting is incomplete: "
                 f"{contest['PrecinctsReporting']} of "
                 f"{contest['TotalPrecincts']} precincts; this snapshot is "
                 f"not a full statewide measurement")

    # per-candidate: rows must equal the state's own published choice totals
    by_choice = {}
    for r, cid in zip(rows, row_choice):
        by_choice[cid] = by_choice.get(cid, 0) + int(r["votes"])
    published = {ch["ChoiceID"]: int(ch["TotalVotes"])
                 for ch in contest["Choices"]}
    bad = {c: (by_choice.get(c, 0), published[c]) for c in published
           if by_choice.get(c, 0) != published[c]}
    if bad:
        sys.exit("per-candidate totals do not reconcile (never adjust these, "
                 f"investigate): {bad}")

    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    print(f"contest={contest_id} ({CONTEST_NAME})  rows={len(rows)} "
          f"counties={len(EXPECTED_FIPS)} precincts={n_prec} "
          f"total_votes={total}")
    for cid, v in sorted(by_choice.items(), key=lambda x: -x[1]):
        cand, party, _ = choices[cid]
        print(f"  {cand:<24} {party:<8} {v:>7}  "
              f"published {published[cid]:>7}  OK")
    t = data["TurnoutData"]
    print(f"ballots cast (turnout feed) = {t['TotalBallotsCast']}; "
          f"contest total = {total}; "
          f"difference (unpublished under/overvotes, NOT in the CSV) = "
          f"{t['TotalBallotsCast'] - total}")
    print(f"wrote {out_path}")
    print(f"  source_url {source_url}")
    print(f"  retrieved  {retrieved}")


if __name__ == "__main__":
    main()
