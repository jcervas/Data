#!/usr/bin/env python3
"""Build DE_2026_house_precinct.csv from the Delaware ENR election-district JSON.

Source: https://elections.delaware.gov/results/enr/Election_ByElectionDistrict_ID_GE2026.json
(fetch it with DE_fetch.py, which derives the path from the election id).

Delaware has ONE at-large congressional district, so district = 1 on every row.
The contest is titled "Representative In Congress".

This script RECONCILES BEFORE IT WRITES. Every control total, the county
partition, the mode arithmetic and the federal-only ballot derivation are
assertions; a failure exits non-zero and leaves the existing CSVs untouched
rather than writing numbers that do not add up.

Run:  python3 -I DE_build.py
      python3 -I DE_build.py --retrieved 2026-11-07T21:52:57Z   # reproduce exactly

`--retrieved` is the only reason a re-run would not be byte-identical: pass the
timestamp already in the CSV to reproduce it, omit it to stamp "now".

------------------------------------------------------------------------------
### DO NOT "SIMPLIFY" THIS INTO THE CSV PRINTED ON THE RESULTS PAGE ###
The GE2026 page links https://data.delaware.gov/resource/yg7x-kgjc.csv, and
there are siblings at /reports/GE{YEAR}.csv and Socrata 4hbv-7brf. All of them
are STATEWIDE BY OFFICE with NO GEOGRAPHY COLUMN -- 130 rows for all of 2024.
They are the obvious download and they are the wrong one. Election-district
granularity exists ONLY in the ENR JSON this script parses.
------------------------------------------------------------------------------

Four things a naive re-run gets wrong, each handled explicitly below:

1. VOTE COUNTS ARE COMMA-FORMATTED STRINGS in the JSON ("1,100", not 1100).
   `votes()` strips them after checking the shape; int() alone raises.

2. COUNTY MUST NOT COME FROM THE REPRESENTATIVE DISTRICT. The reporting unit is
   RD-ED ("Election District 41-16" = RD 41, ED 16), but RD 11 and RD 28 STRADDLE
   a county line (11-01..04 New Castle / 11-05..14 Kent; 28-01 New Castle /
   28-02..14 Kent) and Delaware's RD numbering is not geographic -- RDs 04, 14
   and 20 are Sussex among otherwise-New Castle neighbors. An RD-level map
   misplaces 17 election districts. County is instead read out of the SAME FILE
   from the state's own COUNTYWIDE county-office contests (Recorder of Deeds,
   Sheriff, Register of Wills, Levy Court At-Large), excluding the
   district-numbered council and levy-court races. `county_by_contest()`.

3. THREE ELECTION DISTRICTS ARE FEDERAL-ONLY ABSENTEE UNITS, NOT PLACES
   (02-27, 31-16, 41-16 in 2026). They appear in no state or county contest --
   only U.S. Senator and Representative In Congress -- and carry ~100% absentee
   votes. They are the UOCAVA / federal-only ballots, one unit per county, the
   same species as NC's "EARLY VOTING" rows. Because no county contest names
   them, their county is DERIVED BY EXACT RESIDUAL against the state's published
   per-county totals, in `assign_by_residual()` -- not looked up from a table.
   In 2026 that is six equations (3 counties x 2 candidates), all exact. If the
   residuals stop being exact, or match more than one unit, the script FAILS.
   They are kept as their own precinct rows and NEVER allocated across precincts.

4. NO POOLED COUNTY-LEVEL VOTE EXISTS, so county_level_share is a true 0.0.
   Unlike NC, Delaware reports absentee and early votes WITHIN each election
   district as separate columns of the same row. Because the split costs nothing
   it is also written to the optional bymode sidecar.

NOT IN THIS FILE, DELIBERATELY: undervotes, overvotes and write-ins. Delaware
publishes none of them at any geography in the ENR feed, and posts write-ins
only at certification as a SEPARATE STATEWIDE PDF (the 2024 analog is
/elections/resultsarchive/elect24/elect24_general/GE2024_Official_WriteInVotes_Statewide.pdf).
Per SCHEMA.md rule 1 of the format-preference section, that PDF is NOT scraped
and write-ins are NOT hand-transcribed into vote rows; they stay out of the CSV
and the omission is recorded in _status/DE.json. A statewide-only PDF could not
be attributed to an election district anyway.
"""
import argparse
import collections
import csv
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

STATE, STATE_FIPS = "DE", "10"
OFFICE = "US House"
CONTEST = "Representative In Congress"
DISTRICT = "1"                      # Delaware is at-large
AT_LARGE_NOTE = "Delaware has one at-large CD; district is 1 on every row."

COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]

# Normalized party per SCHEMA.md. Delaware's ballot-qualified parties plus the
# minor parties that have appeared on recent statewide ballots. An unknown
# string raises rather than being bucketed silently into OTH -- a new party is a
# decision for a human, not a default.
PARTY_NORM = {
    "Democratic Party": "DEM",
    "Republican Party": "REP",
    "Libertarian Party": "LIB",
    "Green Party": "GRN",
    "Independent Party of Delaware": "IND",
    "Conservative Party": "CON",
    "Working Families Party": "WFP",
    "Nonpartisan": "NPA",
    "American Delta Party": "OTH",
    "Blue Enigma Party": "OTH",
    "Natural Law Party": "OTH",
    "Reform Party": "OTH",
    "Write-In": "WRITEIN",
}

NAME_SUFFIX = {"JR", "JR.", "SR", "SR.", "II", "III", "IV", "V"}
VOTE_RE = re.compile(r"^-?\d{1,3}(,\d{3})*$|^-?\d+$")
ED_RE = re.compile(r"^Election District (\d{2})-(\d{2})$")


# --------------------------------------------------------------------------- #
# parsing primitives
# --------------------------------------------------------------------------- #
def votes(raw, where):
    """Delaware prints vote counts as comma-formatted STRINGS. Parse explicitly."""
    s = str(raw).strip()
    if not VOTE_RE.match(s):
        raise SystemExit(f"{where}: vote value {raw!r} is not a comma-formatted "
                         f"integer. The feed's number formatting changed.")
    return int(s.replace(",", ""))


def titlecase(s):
    """ALL-CAPS source string -> Title Case, keeping Mc/Mac/O' and punctuation."""
    def cap(m):
        w = m.group(0)
        if len(w) > 2 and w.startswith("MC"):
            return "Mc" + w[2:].capitalize()
        if len(w) > 3 and w.startswith("MAC"):
            return "Mac" + w[3:].capitalize()
        return w.capitalize()
    return re.sub(r"[A-Za-z][A-Za-z']*", cap, s)


def format_candidate(raw):
    """'SARAH MCBRIDE' -> 'McBride, Sarah' per SCHEMA's 'Last, First Middle'.

    Delaware prints FIRST [MIDDLE/"NICKNAME"] LAST in capitals, so the surname
    is the last whitespace token (the token before a Jr./III suffix, which is
    re-appended to the surname). Nicknames and their quotes are preserved:
    'JOSEPH "DR. JOE" ARMINIO' -> 'Arminio, Joseph "Dr. Joe"'.
    """
    toks = raw.split()
    if len(toks) < 2:
        return titlecase(raw)
    if toks[-1].upper().strip(",") in NAME_SUFFIX and len(toks) > 2:
        surname = f"{toks[-2]} {toks[-1]}"
        given = toks[:-2]
    else:
        surname = toks[-1]
        given = toks[:-1]
    return f"{titlecase(surname)}, {titlecase(' '.join(given))}".rstrip(", ")


def party_of(raw, cand):
    if raw not in PARTY_NORM:
        raise SystemExit(f"unknown party {raw!r} (candidate {cand!r}). Add it to "
                         f"PARTY_NORM with the right SCHEMA.md bucket.")
    return PARTY_NORM[raw]


def load(raw_dir, stem, election_id):
    path = os.path.join(raw_dir, f"{stem}{election_id}.json")
    if not os.path.exists(path):
        raise SystemExit(f"missing {path} -- run: python3 -I DE_fetch.py {election_id}")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh), path


def census_counties(raw_dir):
    """{'Kent': '10001', ...} from the Census file DE_fetch.py saved.

    FIPS is a citation, never a literal in this script.
    """
    path = os.path.join(raw_dir, "national_county2020_DE.txt")
    if not os.path.exists(path):
        raise SystemExit(f"missing {path} -- run: python3 -I DE_fetch.py")
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            p = line.strip().split("|")
            if len(p) > 4 and p[0] == "DE":
                out[p[4].removesuffix(" County")] = p[1] + p[2]
    if len(out) != 3:
        raise SystemExit(f"{path}: expected 3 Delaware counties, got {sorted(out)}")
    return out


# --------------------------------------------------------------------------- #
# county mapping
# --------------------------------------------------------------------------- #
def county_by_contest(rows, counties):
    """ED -> county, from the state's own COUNTYWIDE county-office contests.

    A contest titled '<County> County <Office>' is countywide unless the office
    is district-numbered ('Council District 3', 'Levy Court District 4'), which
    covers only part of the county. Never derived from the Representative
    District: RD 11 and RD 28 straddle the county line (see module docstring).
    """
    ed2cty, kept = {}, collections.Counter()
    for r in rows:
        title = r["Contest Title"]
        for county in counties:
            prefix = f"{county} County "
            if not title.startswith(prefix):
                continue
            office = title[len(prefix):]
            if re.search(r"\bDistrict\s+\d+\b", office):
                continue                      # sub-county council / levy court
            ed = r["Election District"]
            prev = ed2cty.get(ed)
            if prev not in (None, county):
                raise SystemExit(
                    f"{ed} is claimed by both {prev} and {county}. The countywide "
                    f"contests no longer partition the election districts; do NOT "
                    f"fall back to a Representative-District map.")
            if prev is None:
                kept[county] += 1
            ed2cty[ed] = county
            break
    return ed2cty, kept


def assign_by_residual(house, ed2cty, published_cty, counties):
    """County for the federal-only absentee units, derived not looked up.

    These election districts appear in no state or county contest, so no
    countywide race names their county. Each county's published total minus the
    total of its mapped election districts leaves a residual; exactly one
    unmapped unit must match that residual for EVERY candidate simultaneously.
    Six exact equations in 2026. Anything less exact, or ambiguous, fails here.
    """
    unmapped = sorted({r["Election District"] for r in house
                       if r["Election District"] not in ed2cty})
    cands = sorted({r["candidate"] for r in house})

    # vote vector of each unmapped unit, and of each county's shortfall
    vec = {ed: {c: 0 for c in cands} for ed in unmapped}
    mapped = {cty: {c: 0 for c in cands} for cty in counties}
    for r in house:
        ed, c, v = r["Election District"], r["candidate"], r["v"]
        if ed in ed2cty:
            mapped[ed2cty[ed]][c] += v
        else:
            vec[ed][c] += v
    residual = {cty: {c: published_cty[cty][c] - mapped[cty][c] for c in cands}
                for cty in counties}

    print("  federal-only units, derived by exact residual:")
    assigned, used = {}, set()
    for cty in sorted(counties):
        if not any(residual[cty].values()):
            continue                           # this county has no such unit
        hits = [ed for ed in unmapped
                if ed not in used and vec[ed] == residual[cty]]
        if len(hits) != 1:
            raise SystemExit(
                f"{cty}: residual {residual[cty]} matched {len(hits)} unmapped "
                f"election districts {hits}. The federal-only ballot derivation "
                f"is no longer exact -- do NOT hard-code an assignment; re-read "
                f"the feed. Unmapped units and their votes: "
                f"{ {e: vec[e] for e in unmapped if e not in used} }")
        ed = hits[0]
        assigned[ed] = cty
        used.add(ed)
        print(f"    {ed} -> {cty:11s} {residual[cty]}  (exact)")

    leftover = [ed for ed in unmapped if ed not in used]
    if leftover:
        raise SystemExit(
            f"{len(leftover)} election districts have neither a countywide "
            f"contest nor a matching county residual: {leftover}. Every vote "
            f"must have a county; stopping rather than dropping them.")
    if not assigned:
        print("    (none this election)")
    return assigned


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "DE"),
                    help="directory DE_fetch.py wrote into")
    ap.add_argument("--out", default=os.path.join(HERE, "DE_2026_house_precinct.csv"))
    ap.add_argument("--out-bymode",
                    default=os.path.join(HERE, "DE_2026_house_precinct_bymode.csv"))
    ap.add_argument("--election-id", default="GE2026")
    ap.add_argument("--retrieved", default=None,
                    help="ISO-8601 UTC stamp for the retrieved column "
                         "(default: now; pass the CSV's own value to reproduce it)")
    a = ap.parse_args()

    retrieved = a.retrieved or datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        raise SystemExit(f"--retrieved {retrieved!r} is not ISO-8601 UTC")

    ed_rows, ed_path = load(a.raw, "Election_ByElectionDistrict_ID_", a.election_id)
    sw_rows, sw_path = load(a.raw, "Election_StatewideResults_ID_", a.election_id)
    cty_rows, cty_path = load(a.raw, "Election_ByCountyWithWilmington_ID_",
                              a.election_id)
    counties = census_counties(a.raw)
    source_url = ("https://elections.delaware.gov/results/enr/"
                  f"Election_ByElectionDistrict_ID_{a.election_id}.json")

    # ---- the US House rows, with mode arithmetic asserted -------------------
    house = []
    for r in ed_rows:
        if r["Contest Title"] != CONTEST:
            continue
        ed = r["Election District"]
        if not ED_RE.match(ed):
            raise SystemExit(f"election district {ed!r} is not "
                             f"'Election District NN-NN'; the key format changed.")
        m = votes(r["Machine Votes"], ed)
        ab = votes(r["Absentee Votes"], ed)
        ev = votes(r["Early Voting Votes"], ed)
        tv = votes(r["Total Votes"], ed)
        if m + ab + ev != tv:
            raise SystemExit(f"{ed} {r['Candidate Name']}: machine {m} + absentee "
                             f"{ab} + early {ev} = {m+ab+ev}, but Total Votes is "
                             f"{tv}. Do not paper over this.")
        house.append({"Election District": ed,
                      "candidate": format_candidate(r["Candidate Name"]),
                      "party_raw": r["Party Name"],
                      "party": party_of(r["Party Name"], r["Candidate Name"]),
                      "m": m, "ab": ab, "ev": ev, "v": tv})
    if not house:
        raise SystemExit(f"{ed_path}: no {CONTEST!r} rows. Contest titles present: "
                         f"{sorted({r['Contest Title'] for r in ed_rows})[:12]}")

    dup = [k for k, n in collections.Counter(
        (r["Election District"], r["candidate"]) for r in house).items() if n > 1]
    if dup:
        raise SystemExit(f"duplicate election district x candidate rows: {dup}")

    # ---- control totals, read from _raw/ -- never hard-coded ----------------
    pub_state = {}
    for r in sw_rows:
        if r["Contest Title"] == CONTEST:
            pub_state[format_candidate(r["Candidate Name"])] = votes(
                r["Total Votes"], "statewide")
    pub_cty = {c: {} for c in counties}
    for r in cty_rows:
        if r["Contest Title"] != CONTEST:
            continue
        cand = format_candidate(r["Candidate Name"])
        for c in counties:
            if c not in r:
                raise SystemExit(f"{cty_path}: no {c!r} column; it has "
                                 f"{sorted(r)}.")
            pub_cty[c][cand] = votes(r[c], f"county {c}")
    if not pub_state or not all(pub_cty.values()):
        raise SystemExit(f"no {CONTEST!r} control totals in {sw_path} / {cty_path}")

    s_sum = sum(pub_state.values())
    c_sum = sum(v for d in pub_cty.values() for v in d.values())
    if s_sum != c_sum:
        raise SystemExit(f"the state's own files disagree: statewide {s_sum} vs "
                         f"counties {c_sum}. Re-fetch; a mid-update pull can "
                         f"straddle two refreshes.")

    # ---- county mapping -----------------------------------------------------
    ed2cty, partition = county_by_contest(ed_rows, counties)
    print(f"county partition from countywide contests: {dict(partition)}")
    EXPECT = {"New Castle": 312, "Kent": 97, "Sussex": 118}   # 2026 general
    if a.election_id == "GE2026" and dict(partition) != EXPECT:
        raise SystemExit(f"expected the GE2026 countywide contests to partition "
                         f"{EXPECT}, got {dict(partition)}.")
    ed2cty.update(assign_by_residual(house, ed2cty, pub_cty, counties))

    missing = sorted({r["Election District"] for r in house} - set(ed2cty))
    if missing:
        raise SystemExit(f"no county for {missing}")

    # ---- RECONCILE BEFORE WRITING ------------------------------------------
    built_c, built_cty = collections.Counter(), collections.Counter()
    for r in house:
        built_c[r["candidate"]] += r["v"]
        built_cty[(ed2cty[r["Election District"]], r["candidate"])] += r["v"]

    ok = True
    print("\nstatewide control (%s):" % os.path.basename(sw_path))
    for cand in sorted(pub_state):
        d = built_c[cand] - pub_state[cand]
        ok &= d == 0
        print(f"  {cand:28s} built {built_c[cand]:>8,}  published "
              f"{pub_state[cand]:>8,}  diff {d}")
    d = sum(built_c.values()) - s_sum
    ok &= d == 0
    print(f"  {'TOTAL':28s} built {sum(built_c.values()):>8,}  published "
          f"{s_sum:>8,}  diff {d}")

    print("per-county control (%s):" % os.path.basename(cty_path))
    for cty in sorted(counties):
        for cand in sorted(pub_cty[cty]):
            d = built_cty[(cty, cand)] - pub_cty[cty][cand]
            ok &= d == 0
            print(f"  {cty:11s} {cand:28s} built {built_cty[(cty,cand)]:>8,}  "
                  f"published {pub_cty[cty][cand]:>8,}  diff {d}")
    if not ok:
        raise SystemExit("\nRECONCILIATION FAILED -- nothing written. Never adjust "
                         "numbers to fit; find out why the feed moved.")
    print("\nRECONCILES EXACTLY on "
          f"{len(pub_state) + 1 + sum(len(v) for v in pub_cty.values())} controls")

    # ---- emit ---------------------------------------------------------------
    main_rows, mode_rows = [], []
    for r in house:
        ed = r["Election District"]
        cty = ed2cty[ed]
        base = {
            "state": STATE, "state_fips": STATE_FIPS,
            "county": cty, "county_fips": counties[cty],
            # precinct is the source string VERBATIM (SCHEMA's provenance rule);
            # 'Election District 41-16' is already unique statewide, so nothing
            # is composed, padded or cleaned. precinct_id is the bare RD-ED code.
            "precinct": ed, "precinct_id": ED_RE.match(ed).group(0).split()[-1],
            "district": DISTRICT, "office": OFFICE,
            "candidate": r["candidate"], "party": r["party"],
            "party_raw": r["party_raw"],
            "source_url": source_url, "retrieved": retrieved,
        }
        main_rows.append({**base, "votes": str(r["v"])})
        for fld, label in (("m", "ELECTION DAY"), ("ab", "ABSENTEE"), ("ev", "EARLY")):
            mode_rows.append({**base, "votes": str(r[fld]), "mode": label})

    key = lambda x: (x["county_fips"], x["precinct_id"], x["candidate"])
    main_rows.sort(key=key)
    mode_rows.sort(key=lambda x: key(x) + (x["mode"],))

    mode_total = sum(int(r["votes"]) for r in mode_rows)
    if mode_total != sum(built_c.values()):
        raise SystemExit(f"bymode sums to {mode_total}, main to "
                         f"{sum(built_c.values())}")

    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(main_rows)
    with open(a.out_bymode, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS + ["mode"], lineterminator="\n")
        w.writeheader()
        w.writerows(mode_rows)

    eds = {r["precinct"] for r in main_rows}
    print(f"\nwrote {len(main_rows)} rows / {len(eds)} election districts / "
          f"{len(counties)} counties / {sum(built_c.values()):,} votes\n"
          f"  {a.out}\n  {a.out_bymode} ({len(mode_rows)} rows)\n"
          f"{AT_LARGE_NOTE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
