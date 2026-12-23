#!/usr/bin/env python3
"""Build IN_2026_house_precinct.csv from Indiana's statewide precinct export.

Usage:
  python3 -I IN_build.py <AllOfficeResults.csv> <district_totals_1005.json> \
                        <national_county2020.txt> <out.csv>

All four paths are arguments; IN_fetch.py prints the exact command for the
snapshot it just pulled. Nothing about today's numbers is hard-coded -- the nine
published district totals are READ from the control JSON, so a certified re-run
supplies new targets and the assertion below still means something.

THIS SCRIPT REFUSES TO WRITE unless every check passes. It builds the rows in
memory, reconciles them against the state's published district summary, and only
then opens the output file. A run that cannot reconcile exits non-zero and
leaves any existing CSV untouched.

Source: https://enr.indianavoters.in.gov/site/download/AllOfficeResults.csv
  13 columns, ~195,057 rows, every row DataEntryLevelName=Precinct, 92 counties,
  5,123 precincts, 3,992 offices down to township board. DataEntryJurisdictionName
  is the PRECINCT; JurisdictionName is the district number for the House rows.

Control: https://enr.indianavoters.in.gov/site/data/OffCatC_1005_A.json
  StatewideSummary.Race[] -- a separate publication path from the precinct
  download, which is what makes it a real check rather than a restatement.

The four things that validated this parse, all asserted below:

1. FILTER ON OfficeCategory == "US Representative", NOT on the Office string.
   Office spells the district as an ordinal -- "United States Representative,
   First District" ... "Ninth District" -- so a substring match on a digit finds
   nothing and a match on "Representative" also catches all 100 State
   Representative districts.
2. DISTRICT comes from JurisdictionName (a bare 1-9) and is CROSS-CHECKED
   against the spelled-out ordinal in Office. 0 disagreements is required. This
   cross-check is the evidence the district assignment is right.
3. COUNTY FIPS by normalized-name join against the Census national_county2020.txt
   gazetteer, asserting 92/92 matched and 92 distinct FIPS. Required because the
   ENR flattens casing -- it prints "Laporte", "Dekalb", "Lagrange" where the
   Census prints "LaPorte County", "DeKalb County", "LaGrange County". NEVER an
   alphabetical index: Indiana's 18001-18183 odds happen to coincide with
   alphabetical order, and relying on that coincidence is how a FIPS column
   silently goes wrong in a state where it does not.
4. THE CONTROL FEED MUST BE THIS ELECTION. Office category 1051 is also titled
   "United States Representative, <Ordinal> District" for all nine districts but
   is a stale 2020 PRIMARY file (WriteTime 2020-07-23T18:04:22, ~990k votes
   across 78 candidates). A WriteTime check catches it automatically, and the
   candidate set has to match the precinct file as well.

Conventions this file deliberately keeps:
  - NameonBallot VERBATIM as the provenance string, including the ENR's
    mechanical title-casing. The precinct export prints "J.d. Ford" and
    "Patrick Mcauley" where the summary feed prints "J.D. Ford" and
    "Patrick McAuley". Votes are identical; only casing differs. So the
    candidate reconcile is case-insensitive while the written name is not.
  - Declared write-ins carry a REAL party in the source (Independent, or
    "Other" for one) rather than a generic write-in bucket, so they are coded to
    that party and keep the source's "(W/I)" marker in the name. NO row is coded
    WRITEIN.
  - No UNDER/OVER rows exist: this export publishes no undervote or overvote
    counts, so a precinct's ballots-cast cannot be reconciled from it.
  - No mode splits: a single TotalVotes per precinct x candidate with
    early/absentee/election-day already folded in. Hence no _bymode sidecar.
  - 65 of 5,123 precincts total 0 House votes -- mostly explicit non-voting
    placeholders ("Nv", "(Nv)", "Non-Voting", Lake and Porter's "Lake Michigan
    Nv"), the rest zero-turnout precincts the state still reports. Kept as
    published: not dropped, not merged.
"""
import csv
import json
import os
import re
import sys
import collections

STATE = "IN"
STATE_FIPS = "18"
OFFICE_CATEGORY = "US Representative"        # the filter -- see note 1
SOURCE_URL = "https://enr.indianavoters.in.gov/site/download/AllOfficeResults.csv"
EXPECTED_ELECTION = "2026 General Election"
EXPECTED_COUNTIES = 92
EXPECTED_DISTRICTS = list(range(1, 10))
ELECTION_DAY = "2026-11-03"

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

# The source's PoliticalParty -> the schema's normalized set. Every value the
# House rows use must be present; an unmapped one aborts rather than silently
# becoming OTH.
PARTY = {
    "Republican": "REP",
    "Democratic": "DEM",
    "Libertarian": "LIB",
    "Independent": "IND",
    "Other": "OTH",
}

ORDINAL = {"First": 1, "Second": 2, "Third": 3, "Fourth": 4, "Fifth": 5,
           "Sixth": 6, "Seventh": 7, "Eighth": 8, "Ninth": 9}
OFFICE_RE = re.compile(r"^United States Representative,\s*(\w+)\s+District$")


def die(msg):
    raise SystemExit("IN_build: FAILED -- " + msg)


def norm_county(name):
    """Normalized join key: drop ' County', then case, punctuation and spaces.

    Collapses the ENR's "Laporte" / "Dekalb" / "Lagrange" / "St. Joseph" onto
    the Census "LaPorte County" / "DeKalb County" / "LaGrange County" /
    "St. Joseph County".
    """
    n = re.sub(r"\s+County$", "", (name or "").strip(), flags=re.I)
    return re.sub(r"[^a-z]", "", n.lower())


def load_fips(path):
    fips = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="|"):
            if r["STATE"] != STATE:
                continue
            fips[norm_county(r["COUNTYNAME"])] = r["STATEFP"] + r["COUNTYFP"]
    if len(fips) != EXPECTED_COUNTIES:
        die(f"census file holds {len(fips)} {STATE} counties, expected "
            f"{EXPECTED_COUNTIES}: {path}")
    if len(set(fips.values())) != EXPECTED_COUNTIES:
        die("census county FIPS are not distinct")
    bad = [v for v in fips.values() if not re.fullmatch(STATE_FIPS + r"\d{3}", v)]
    if bad:
        die(f"census FIPS outside {STATE_FIPS}: {bad[:5]}")
    return fips


def load_control(path):
    """The nine published district totals, read from the ENR summary feed.

    Returns (write_time, {district: total}, {(district, lowercased name): votes}).
    """
    with open(path, encoding="utf-8-sig") as fh:
        root = json.load(fh)
    root = root.get("Root", root)

    wt = root.get("WriteTime") or ""
    if not wt:
        die(f"control feed has no WriteTime, so its vintage cannot be "
            f"confirmed: {path}")
    # Rejects office category 1051, the 2020 primary file served under the same
    # nine office titles (WriteTime 2020-07-23T18:04:22).
    if wt[:10] < ELECTION_DAY:
        die(f"control feed WriteTime {wt} predates election day {ELECTION_DAY}. "
            f"This looks like office category 1051, which carries the 2020 "
            f"PRIMARY under the same 'United States Representative, <Ordinal> "
            f"District' titles. Refusing to reconcile against it. Re-run "
            f"IN_fetch.py and use the OffCatC_1005_A.json it stores.")
    if "1051" in os.path.basename(path):
        die(f"control path names office category 1051, which is the stale 2020 "
            f"primary feed: {path}. Use category 1005.")

    races = root.get("StatewideSummary", {}).get("Race")
    if isinstance(races, dict):
        races = [races]
    if not races:
        die(f"control feed has no StatewideSummary.Race: {path}")

    d_tot, c_tot = collections.Counter(), collections.Counter()
    seen = []
    for race in races:
        m = OFFICE_RE.match((race.get("OFFICE_TITLE") or "").strip())
        if not m or m.group(1) not in ORDINAL:
            die(f"control feed race title not a US House district: "
                f"{race.get('OFFICE_TITLE')!r}")
        d = ORDINAL[m.group(1)]
        seen.append(d)
        cands = race["Candidates"]["Candidate"]
        if isinstance(cands, dict):
            cands = [cands]
        for c in cands:
            v = int(c.get("TOTAL") or 0)
            d_tot[d] += v
            c_tot[(d, c["NAME_ON_BALLOT"].strip().lower())] += v

    if sorted(seen) != EXPECTED_DISTRICTS:
        die(f"control feed covers districts {sorted(seen)}, expected "
            f"{EXPECTED_DISTRICTS}")
    return wt, d_tot, c_tot


def build_rows(src, fips, retrieved):
    rows = []
    bad_county = collections.Counter()
    bad_party = collections.Counter()
    mismatch = []
    elections = collections.Counter()
    levels = collections.Counter()
    seats = collections.Counter()
    n_seen = 0

    with open(src, newline="", encoding="utf-8-sig") as fh:
        rdr = csv.DictReader(fh)
        need = {"Election", "JurisdictionName", "ReportingCountyName",
                "DataEntryJurisdictionName", "DataEntryLevelName", "Office",
                "OfficeCategory", "NameonBallot", "PoliticalParty",
                "NumberofOfficeSeats", "TotalVotes"}
        missing = need - set(rdr.fieldnames or [])
        if missing:
            die(f"source is missing columns {sorted(missing)}; the export's "
                f"schema changed. Found: {rdr.fieldnames}")

        for r in rdr:
            # ---- note 1: filter on the CATEGORY, not the Office string ----
            if (r["OfficeCategory"] or "").strip() != OFFICE_CATEGORY:
                continue
            n_seen += 1
            elections[r["Election"]] += 1
            levels[r["DataEntryLevelName"]] += 1
            seats[r["NumberofOfficeSeats"]] += 1

            # ---- note 2: district, cross-checked against the ordinal ----
            jur = (r["JurisdictionName"] or "").strip()
            if not jur.isdigit():
                mismatch.append((r["Office"], jur, "JurisdictionName not a number"))
                continue
            district = int(jur)
            m = OFFICE_RE.match((r["Office"] or "").strip())
            if not m:
                mismatch.append((r["Office"], jur, "Office not a US House title"))
                continue
            if ORDINAL.get(m.group(1)) != district:
                mismatch.append((r["Office"], jur, "ordinal disagrees"))
                continue

            # ---- note 3: county FIPS by normalized-name join ----
            county = (r["ReportingCountyName"] or "").strip()
            key = norm_county(county)
            if key not in fips:
                bad_county[county] += 1
                continue

            praw = (r["PoliticalParty"] or "").strip()
            party = PARTY.get(praw)
            if party is None:
                bad_party[praw] += 1
                continue

            votes = (r["TotalVotes"] or "0").strip() or "0"
            if not votes.isdigit():
                die(f"non-integer TotalVotes {votes!r} at {county} / "
                    f"{r['DataEntryJurisdictionName']!r}")

            rows.append({
                "state": STATE, "state_fips": STATE_FIPS,
                "county": county, "county_fips": fips[key],
                "precinct": r["DataEntryJurisdictionName"],
                "precinct_id": "NA",
                "district": str(district), "office": "US House",
                # verbatim provenance string -- see the module docstring
                "candidate": (r["NameonBallot"] or "").strip(),
                "party": party, "party_raw": praw,
                "votes": votes,
                "source_url": SOURCE_URL, "retrieved": retrieved,
            })

    if not rows:
        die(f"no rows with OfficeCategory == {OFFICE_CATEGORY!r}. The export's "
            f"category labels changed; re-inspect before trusting any filter.")
    if mismatch:
        die(f"{len(mismatch)} row(s) where the district number and the "
            f"spelled-out ordinal disagree, e.g. {mismatch[:3]}. The parse is "
            f"not trustworthy; 0 disagreements is required.")
    if bad_county:
        die(f"county names not in the census gazetteer: {dict(bad_county)}")
    if bad_party:
        die(f"unmapped PoliticalParty values {dict(bad_party)}. Add them to "
            f"PARTY deliberately -- do not let them fall through to OTH.")
    if set(elections) != {EXPECTED_ELECTION}:
        die(f"expected only {EXPECTED_ELECTION!r}, found {dict(elections)}")
    if set(levels) != {"Precinct"}:
        die(f"not every row is precinct level: {dict(levels)}. Mixing a "
            f"precinct row with an aggregate row double counts.")
    if set(seats) != {"1"}:
        die(f"NumberofOfficeSeats is not uniformly 1: {dict(seats)}")
    if len(rows) != n_seen:
        die(f"dropped {n_seen - len(rows)} of {n_seen} House rows; "
            f"every one must be accounted for")
    return rows


def main():
    import argparse
    import datetime
    ap = argparse.ArgumentParser(
        description="Build IN_2026_house_precinct.csv from the IN ENR export.")
    ap.add_argument("source", nargs="?", help="AllOfficeResults*.csv from _raw/IN/")
    ap.add_argument("control", nargs="?", help="district_totals_1005*.json from _raw/IN/")
    ap.add_argument("census", nargs="?", help="national_county2020.txt")
    ap.add_argument("out", nargs="?", help="output CSV path")
    ap.add_argument(
        "--latest", action="store_true",
        help="take the three inputs from _raw/IN/IN_latest.json (the snapshot "
             "IN_fetch.py wrote last) and write IN_2026_house_precinct.csv next "
             "to this script; for the pipeline's fixed argv")
    ap.add_argument(
        "--retrieved", metavar="ISO",
        help="value for the retrieved column, ISO-8601 UTC. Default is the "
             "source snapshot's mtime, so re-running an archived snapshot "
             "reproduces that snapshot rather than stamping it with today. "
             "Pass the manifest's fetched_utc to reproduce a build byte for "
             "byte.")
    a = ap.parse_args()
    if a.latest:
        here = os.path.dirname(os.path.abspath(__file__))
        raw = os.path.join(here, "_raw", "IN")
        with open(os.path.join(raw, "IN_latest.json"), encoding="utf-8") as fh:
            lt = json.load(fh)
        src = os.path.join(raw, lt["precinct_csv"])
        control = os.path.join(raw, lt["district_totals_json"])
        census = os.path.join(raw, lt["census_county_file"])
        out = os.path.join(here, "IN_2026_house_precinct.csv")
    else:
        if not all([a.source, a.control, a.census, a.out]):
            ap.error("give all four paths, or --latest")
        src, control, census, out = a.source, a.control, a.census, a.out

    fips = load_fips(census)
    wt, pub_d, pub_c = load_control(control)

    retrieved = a.retrieved or datetime.datetime.fromtimestamp(
        os.path.getmtime(src), datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        die(f"--retrieved {retrieved!r} is not ISO-8601 UTC")

    rows = build_rows(src, fips, retrieved)

    counties = {r["county_fips"] for r in rows}
    precincts = {(r["county_fips"], r["precinct"]) for r in rows}
    districts = sorted({int(r["district"]) for r in rows})
    total = sum(int(r["votes"]) for r in rows)

    if len(counties) != EXPECTED_COUNTIES:
        die(f"{len(counties)} counties in the output, expected "
            f"{EXPECTED_COUNTIES}")
    if districts != EXPECTED_DISTRICTS:
        die(f"districts {districts}, expected {EXPECTED_DISTRICTS}")

    # schema rule 1: exactly one row per precinct x candidate
    dup = collections.Counter(
        (r["county_fips"], r["precinct"], r["district"], r["candidate"])
        for r in rows)
    dups = [k for k, v in dup.items() if v > 1]
    if dups:
        die(f"{len(dups)} duplicate precinct x candidate rows, e.g. {dups[:3]}. "
            f"A mode row alongside a total row double counts.")

    if any(r["party"] == "WRITEIN" for r in rows):
        die("a row was coded WRITEIN; Indiana's declared write-ins carry a real "
            "party in the source and must keep it")

    # ---------------- reconcile BEFORE writing anything ----------------
    mine_d = collections.Counter()
    mine_c = collections.Counter()
    for r in rows:
        d = int(r["district"])
        mine_d[d] += int(r["votes"])
        mine_c[(d, r["candidate"].lower())] += int(r["votes"])

    print(f"control feed: {os.path.basename(control)}  WriteTime {wt}")
    print(f"source      : {os.path.basename(src)}  retrieved {retrieved}")
    print(f"\nrows={len(rows)} counties={len(counties)} "
          f"precincts={len(precincts)} districts={len(districts)} "
          f"total_votes={total}")
    print("\n  CD  precinct_sum     published        diff")
    bad_d = []
    for d in EXPECTED_DISTRICTS:
        diff = mine_d[d] - pub_d[d]
        if diff:
            bad_d.append(d)
        print(f"  {d:>2} {mine_d[d]:>13,} {pub_d[d]:>12,} {diff:>11,}"
              + ("   <-- MISMATCH" if diff else ""))
    print(f"  {'all':>2} {sum(mine_d.values()):>13,} "
          f"{sum(pub_d.values()):>12,} "
          f"{sum(mine_d.values()) - sum(pub_d.values()):>11,}")

    # candidate x district, case-insensitive: the two feeds disagree on casing
    # ("J.d. Ford" vs "J.D. Ford") and agree on every vote.
    keys = set(mine_c) | set(pub_c)
    bad_c = [k for k in sorted(keys) if mine_c[k] != pub_c[k]]

    if bad_d or bad_c:
        for k in bad_c[:12]:
            print(f"  CD{k[0]} {k[1][:44]:<44} {mine_c[k]:>9,} "
                  f"{pub_c[k]:>9,} {mine_c[k] - pub_c[k]:>8,}")
        die(f"reconciliation failed: {len(bad_d)} district total(s) and "
            f"{len(bad_c)} candidate total(s) disagree with the state's "
            f"published summary. NOTHING WAS WRITTEN and {out} is untouched. "
            f"Do not adjust numbers to fit -- if the control feed and the "
            f"precinct export were pulled at different times they will "
            f"legitimately differ, so re-run IN_fetch.py and build from one "
            f"snapshot.")

    print(f"\nreconciled: all {len(EXPECTED_DISTRICTS)} district totals and all "
          f"{len(keys)} candidate x district totals match the published "
          f"summary exactly.")

    by_prec = collections.Counter()
    for r in rows:
        by_prec[(r["county_fips"], r["precinct"])] += int(r["votes"])
    zero = sum(1 for v in by_prec.values() if v == 0)
    print(f"{zero} of {len(precincts)} precincts total 0 votes (non-voting "
          f"placeholders and zero-turnout precincts), kept as published.")

    rows.sort(key=lambda r: (int(r["district"]), r["county"], r["precinct"],
                             r["candidate"]))
    tmp = out + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, out)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
