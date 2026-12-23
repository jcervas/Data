#!/usr/bin/env python3
"""Build AR_2026_house_precinct.csv from the Arkansas SoS Tally ENR export.

    python3 -I AR_build.py [--raw PATH] [--out PATH] [--retrieved ISO8601]

Defaults resolve against _raw/AR/ as AR_fetch.py leaves it: the newest
snapshot, AR_published_district_totals.json, AR_census_counties_2020.txt.
Run AR_fetch.py first.

Measurements only. Every number is copied from the source; nothing is
allocated, estimated or interpolated.

NOTHING IS WRITTEN UNLESS EVERY CHECK BELOW PASSES. The checks are the point
of this script, not decoration -- on failure it prints what broke and exits
non-zero with the old CSV untouched. The published district totals are read
from _raw/AR/AR_published_district_totals.json (written by AR_fetch.py from
the state's own contest-level figures) rather than hard-coded here, so the
reconciliation target cannot be quietly edited to make a build pass.

Checks, in order:

  A. null/absent semantics  -- resolved empirically, not assumed. See below.
  B. per-choice mode sum    -- every choice's TotalVotes == sum of its
                               VoteType entries.
  C. county x choice rollup -- all 193 county-level subtotals in the feed equal
                               the sum of that county's precinct rows.
  D. district reconciliation-- precinct rows summed by CD == the published
                               totals, all 4 CDs, exactly.
  E. key uniqueness         -- county_fips + precinct_id is THE key.
  F. county names           -- match the Census 2020 county file exactly.

==============================================================================
CHECK A -- WHAT A MISSING TotalVotes MEANS. Do not skip this.
==============================================================================
On this platform a choice's `TotalVotes` is OMITTED when it is zero (the
literal `null` never appears in the AR file; the key is simply absent).
Reading that as ZERO versus as REDACTED gives different precinct numbers, and
-- this is the trap -- BOTH readings can still reconcile at district level
while being wrong per precinct. Missouri hit the same fork on this same
vendor; Enhanced Voting, by contrast, uses null to mean REDACTED.

So it is settled by measurement, every run, in check_null_semantics():
compare each precinct's non-absent choices against that precinct's OWN
published total. On the 2026-11-07 pull:

  * `"TotalVotes": null` appears nowhere; the key is omitted instead
  * 538 choice entries have it absent; in ALL 538 the three VoteType entries
    sum to exactly 0, so the omission hides no votes
  * for all 2,686 precincts that publish a total, the choices that DO carry
    TotalVotes sum to that total exactly -- 0 mismatches, so there is no room
    for a withheld number
  * the remaining 83 precincts omit their own total too, and every choice in
    them is absent: a wholly zero precinct, published that way by the state

VERDICT: absent == ZERO for Arkansas. If a future pull shows a non-zero
residual, the semantics have changed to REDACTED and this script will refuse
to build rather than silently emit zeros for withheld numbers.
"""

import argparse
import collections
import csv
import json
import os
import re
import sys

HOUSE_CONTESTS = {
    "1fb26d77-3a4c-4c93-ae14-2bb1b5d5031a": 1,
    "8c69fac1-a18e-4c3a-b296-2d2e7c79f1b6": 2,
    "5ad007d9-457d-431f-8374-3c7c91712eae": 3,
    "10b097d0-dfb0-4446-bd86-075ffb53bf30": 4,
}

# PartyID -> normalized party. GUIDs are production's own and were
# cross-checked against the vendor's party dictionary.
PARTY_BY_ID = {
    "f9d5fae6-a1fb-4278-a4d1-5784e643689e": "DEM",   # Democratic
    "4c1a540e-cfe4-4ba0-8435-1dd7c3eeb1e6": "REP",   # Republican
    "365b24a1-09bb-42c0-8003-233296ece789": "LIB",   # Libertarian
    "c51b7bb8-dfe1-4c24-b9aa-e79a014c9fae": "IND",   # Independent
    "306bf75d-022e-4aec-943e-dcb70fecc314": "GRN",   # Green
    "de9b0726-ed5b-49ad-8f66-4bb77c5d98d5": "WRITEIN",
}

# Choice "Name" verbatim -> "Last, First Middle". Hand-written, one line per
# candidate, so no name is mis-split by a parser. A name appearing in the feed
# that is not listed here is a hard failure, not a fallback: a new candidate
# string means the ballot changed and wants a human.
CANDIDATE = {
    'DEM Terri Yarbrough Green':    'Green, Terri Yarbrough',
    'REP Rick Crawford':            'Crawford, Rick',
    'LIB Steve G. Parsons':         'Parsons, Steve G.',
    'DEM Chris Jones':              'Jones, Chris',
    'REP French Hill':              'Hill, French',
    'DEM Robb Ryerse':              'Ryerse, Robb',
    'REP Steve Womack':             'Womack, Steve',
    'LIB Bobby Wilson':             'Wilson, Bobby',
    'DEM James "Rus" Russell, III': 'Russell, James "Rus" III',
    'REP Bruce Westerman':          'Westerman, Bruce',
}

EXPECTED_PRECINCTS = 2768
EXPECTED_COUNTIES = 75
# Only 2,571 distinct precinct NAMES exist across the 2,768 precincts: names
# repeat between counties ("CENTRAL", "01", "Precinct 13"). Name alone is NOT
# a key. Asserted in check_keys() so nobody later "simplifies" the join.
EXPECTED_DISTINCT_NAMES = 2571
# Pulaski 276 is genuinely split between CD1 and CD2 and so legitimately
# yields two sets of rows under different districts. That, and only that, is
# why the four contests report 712+404+833+820 = 2769 precinct slots against
# 2768 distinct precincts.
SPLIT_PRECINCTS = {("05119", "276"): {1, 2}}

COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]


class Failed(Exception):
    """A check failed. Nothing gets written."""


def tv(obj):
    """TotalVotes as published: absent or null -> 0. See CHECK A."""
    v = obj.get("TotalVotes")
    return 0 if v is None else int(v)


def mode_sum(choice):
    return sum(int(v.get("Votes") or 0) for v in (choice.get("Votes") or []))


# --------------------------------------------------------------- the checks

def check_null_semantics(contests, report):
    """CHECK A. Decide absent == ZERO vs absent == REDACTED by measurement."""
    absent = nonzero_residual = 0
    literal_null = 0
    mismatches = []
    zero_precincts = 0
    checked = 0
    for guid, cd in contests:
        c = CONTESTS[guid]
        for cfips, L in (c.get("Locations") or {}).items():
            for pid, P in (L.get("Locations") or {}).items():
                ptot = P.get("TotalVotes")
                n_absent = 0
                non_absent = 0
                for ch in (P.get("Choices") or []):
                    if "TotalVotes" not in ch:
                        absent += 1
                        n_absent += 1
                        if mode_sum(ch):
                            nonzero_residual += 1
                    elif ch["TotalVotes"] is None:
                        absent += 1
                        literal_null += 1
                        n_absent += 1
                        if mode_sum(ch):
                            nonzero_residual += 1
                    else:
                        non_absent += int(ch["TotalVotes"])
                if ptot is None:
                    # whole precinct absent: every choice in it must be absent
                    zero_precincts += 1
                    if non_absent:
                        mismatches.append((cfips, pid, "precinct total absent but "
                                           f"choices sum to {non_absent}"))
                    continue
                checked += 1
                # DECISIVE: if an absent entry were a withheld number, the
                # non-absent choices would fall short of the precinct's own
                # published total by that amount.
                if non_absent != int(ptot):
                    mismatches.append((cfips, pid, f"non-absent choices {non_absent} "
                                       f"!= precinct TotalVotes {int(ptot)} "
                                       f"({n_absent} absent)"))
    report.append(f"A. null semantics: {absent} absent choice entries "
                  f"({literal_null} literal null, {absent - literal_null} key omitted); "
                  f"{checked} precincts cross-checked against their own total; "
                  f"{zero_precincts} wholly-zero precincts")
    if nonzero_residual:
        raise Failed(
            f"CHECK A: {nonzero_residual} absent-TotalVotes choices carry a NON-ZERO "
            "VoteType sum. Absent no longer means zero. Treating these as 0 would "
            "LOSE REAL VOTES. Resolve the semantics before building.")
    if mismatches:
        raise Failed(
            "CHECK A: absent-TotalVotes does NOT mean zero -- "
            f"{len(mismatches)} precincts leave a residual against their own "
            "published total, i.e. the feed is REDACTING, not omitting zeros. "
            "Emitting 0 for a withheld number would be fabrication. "
            f"First few: {mismatches[:5]}")
    report.append("   VERDICT: absent/null == ZERO (no residual anywhere). "
                  "Safe to read as 0.")
    return {"absent_entries": absent, "literal_nulls": literal_null,
            "precincts_cross_checked": checked,
            "wholly_zero_precincts": zero_precincts,
            "verdict": "absent_means_zero"}


def check_mode_sums(contests, report):
    """CHECK B. Every choice's TotalVotes equals the sum of its VoteTypes."""
    bad = []
    n = 0
    for guid, cd in contests:
        c = CONTESTS[guid]
        for cfips, L in (c.get("Locations") or {}).items():
            for pid, P in (L.get("Locations") or {}).items():
                for ch in (P.get("Choices") or []):
                    n += 1
                    if tv(ch) != mode_sum(ch):
                        bad.append((cfips, pid, ch.get("Name"), tv(ch), mode_sum(ch)))
    report.append(f"B. per-choice mode sums: {n} choices, {len(bad)} mismatches")
    if bad:
        raise Failed(f"CHECK B: {len(bad)} choices where TotalVotes != sum of its "
                     f"VoteType entries. First few: {bad[:5]}")
    return n


def check_county_rollup(contests, report):
    """CHECK C. County x choice subtotals == sum of that county's precincts."""
    bad = []
    n = 0
    for guid, cd in contests:
        c = CONTESTS[guid]
        for cfips, L in (c.get("Locations") or {}).items():
            per_choice = {}
            for pid, P in (L.get("Locations") or {}).items():
                for ch in (P.get("Choices") or []):
                    per_choice[ch["ChoiceID"]] = per_choice.get(ch["ChoiceID"], 0) + tv(ch)
            for ch in (L.get("Choices") or []):
                n += 1
                got = per_choice.get(ch["ChoiceID"], 0)
                if got != tv(ch):
                    bad.append((cd, cfips, ch.get("Name"), got, tv(ch)))
            if sum(per_choice.values()) != tv(L):
                bad.append((cd, cfips, "<county total>",
                            sum(per_choice.values()), tv(L)))
    report.append(f"C. county x choice rollups: {n} subtotals, {len(bad)} mismatches")
    if bad:
        raise Failed(f"CHECK C: {len(bad)} county-level subtotals do not equal the "
                     f"sum of their precincts. First few: {bad[:5]}")
    return n


def check_districts(rows, published, report):
    """CHECK D. Precinct rows summed by CD == the published district totals.

    `published` is read from _raw/AR/AR_published_district_totals.json, not
    hard-coded, and is never adjusted to make this pass.
    """
    got = {}
    for r in rows:
        got[r["district"]] = got.get(r["district"], 0) + r["votes"]
    lines, bad = [], []
    for cd in sorted(set(got) | {int(k) for k in published}):
        p = int(published.get(str(cd), published.get(cd, -1)))
        g = got.get(cd, 0)
        lines.append(f"   CD{cd}: precinct sum {g:>7,}  published {p:>7,}  "
                     f"{'OK' if g == p else 'MISMATCH'}")
        if g != p:
            bad.append((cd, g, p))
    report.append(f"D. district reconciliation ({len(published)} published totals)")
    report.extend(lines)
    report.append(f"   TOTAL: {sum(got.values()):,} vs "
                  f"{sum(int(v) for v in published.values()):,}")
    if bad:
        raise Failed("CHECK D: precinct rows do not sum to the published district "
                     f"totals: {bad}. Never adjust numbers to fit -- find the cause.")
    return got


def check_keys(rows, report):
    """CHECK E. county_fips + precinct_id is THE key; name alone is not."""
    pk = {(r["county_fips"], r["precinct_id"]) for r in rows}
    names = {r["precinct"] for r in rows}
    blank = [r for r in rows if not (r["precinct_id"] or "").strip()]
    dirty = [r for r in rows if r["precinct_id"] != r["precinct_id"].strip()]
    full = {}
    for r in rows:
        k = (r["county_fips"], r["precinct_id"], r["district"], r["candidate"], r["party"])
        full[k] = full.get(k, 0) + 1
    dupes = {k: v for k, v in full.items() if v > 1}

    # a precinct may appear under 2 districts only if it is a known split
    by_pk = {}
    for r in rows:
        by_pk.setdefault((r["county_fips"], r["precinct_id"]), set()).add(r["district"])
    multi = {k: v for k, v in by_pk.items() if len(v) > 1}

    report.append(f"E. keys: {len(pk)} unique (county_fips, precinct_id); "
                  f"{len(names)} distinct precinct NAMES; "
                  f"{len(multi)} precincts in >1 district")
    if len(pk) != EXPECTED_PRECINCTS:
        raise Failed(f"CHECK E: {len(pk)} unique (county_fips, precinct_id) keys, "
                     f"expected {EXPECTED_PRECINCTS}")
    if blank:
        raise Failed(f"CHECK E: {len(blank)} rows have a blank precinct_id; it is "
                     "the join key and must be present")
    if dirty:
        raise Failed(f"CHECK E: {len(dirty)} rows have whitespace in precinct_id; "
                     "the join key must be clean (precinct/candidate stay verbatim)")
    if dupes:
        raise Failed("CHECK E: duplicate (county_fips, precinct_id, district, "
                     f"candidate, party) rows -- double counting: {list(dupes)[:5]}")
    if len(names) >= len(pk):
        raise Failed(f"CHECK E: {len(names)} distinct precinct names vs {len(pk)} "
                     "precincts -- the name-uniqueness assumption this file "
                     "deliberately does NOT rely on appears to have changed; "
                     "re-check before joining on name anywhere downstream")
    if len(names) != EXPECTED_DISTINCT_NAMES:
        report.append(f"   ~ distinct precinct names {len(names)} != recorded "
                      f"{EXPECTED_DISTINCT_NAMES} (names are not a key either way)")
    if multi != SPLIT_PRECINCTS:
        raise Failed("CHECK E: the set of precincts appearing under more than one "
                     f"district changed. Expected {SPLIT_PRECINCTS}, got {multi}. "
                     "A genuinely split precinct is fine; an unexpected one is "
                     "usually a contest/geography mix-up.")
    report.append(f"   split precincts as expected: "
                  f"{ {k: sorted(v) for k, v in multi.items()} }")
    return len(pk), len(names)


def check_county_names(rows, census_path, report):
    """CHECK F. Source county names match the Census 2020 county file."""
    census = {}
    with open(census_path) as fh:
        next(fh)
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) > 4 and p[0] == "AR":
                census[p[1] + p[2]] = p[4]
    bad = []
    seen = {}
    for r in rows:
        seen[r["county_fips"]] = r["county"]
    for fips, name in sorted(seen.items()):
        if fips not in census:
            bad.append((fips, name, "<not an AR county FIPS>"))
        elif name != census[fips].replace(" County", ""):
            bad.append((fips, name, census[fips]))
    report.append(f"F. county names: {len(seen)} counties checked against "
                  f"{os.path.basename(census_path)}, {len(bad)} mismatches")
    if len(seen) != EXPECTED_COUNTIES:
        raise Failed(f"CHECK F: {len(seen)} counties, expected {EXPECTED_COUNTIES}")
    if bad:
        raise Failed(f"CHECK F: county name/FIPS mismatches vs Census: {bad[:5]}")
    return len(seen)


# ------------------------------------------------------------------- driver

def newest_snapshot(raw):
    snaps = os.path.join(raw, "snapshots")
    if not os.path.isdir(snaps):
        return None
    cands = sorted(d for d in os.listdir(snaps)
                   if os.path.exists(os.path.join(snaps, d, "FullDataFile.json")))
    return os.path.join(snaps, cands[-1], "FullDataFile.json") if cands else None


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    raw_default = os.path.join(here, "_raw", "AR")
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=raw_default)
    ap.add_argument("--raw", default=None, help="FullDataFile.json (default: newest snapshot)")
    ap.add_argument("--out", default=os.path.join(here, "AR_2026_house_precinct.csv"))
    ap.add_argument("--totals", default=None)
    ap.add_argument("--census", default=None)
    ap.add_argument("--retrieved", default=None, help="ISO-8601 UTC for the retrieved column")
    ap.add_argument("--dry-run", action="store_true", help="run every check, write nothing")
    args = ap.parse_args()

    raw_dir = os.path.abspath(args.raw_dir)
    raw = args.raw or newest_snapshot(raw_dir)
    totals_path = args.totals or os.path.join(raw_dir, "AR_published_district_totals.json")
    census = args.census or os.path.join(raw_dir, "AR_census_counties_2020.txt")
    if not raw or not os.path.exists(raw):
        sys.exit("no FullDataFile.json; run AR_fetch.py first")
    for p in (totals_path, census):
        if not os.path.exists(p):
            sys.exit(f"missing required reference file {p}; run AR_fetch.py first")

    tot_rec = json.load(open(totals_path))
    published = tot_rec["district_totals"]
    source_url = tot_rec["source_url"]
    retrieved = args.retrieved or tot_rec["retrieved"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        sys.exit(f"--retrieved {retrieved!r} is not ISO-8601 UTC")

    data = json.load(open(raw))
    global CONTESTS
    CONTESTS = {c["ContestID"]: c for c in data["ContestData"]
                if c["ContestID"] in HOUSE_CONTESTS}
    missing = set(HOUSE_CONTESTS) - set(CONTESTS)
    if missing:
        sys.exit(f"US House contests absent from {raw}: {missing}")
    contests = sorted(HOUSE_CONTESTS.items(), key=lambda kv: kv[1])

    print(f"raw      {raw}")
    print(f"totals   {totals_path}  (official={tot_rec.get('official')})")
    print(f"census   {census}")
    print(f"out      {args.out}")
    print()

    report = []
    try:
        null_info = check_null_semantics(contests, report)
        check_mode_sums(contests, report)
        check_county_rollup(contests, report)

        # ---- materialize rows
        rows = []
        mrows = []   # (index into rows, VoteTypeID, votes) for the bymode sidecar
        for guid, cd in contests:
            c = CONTESTS[guid]
            for cfips, L in (c.get("Locations") or {}).items():
                cname = (L.get("LocationName") or "").strip()
                for pid, P in (L.get("Locations") or {}).items():
                    pname = (P.get("LocationName") or "").strip()
                    if not pname:
                        raise Failed(f"empty precinct name at {cfips}/{pid}")
                    for ch in (P.get("Choices") or []):
                        name = ch["Name"]
                        if name not in CANDIDATE:
                            raise Failed(
                                f"unknown candidate string {name!r} in CD{cd}. The "
                                "ballot changed; add it to CANDIDATE by hand rather "
                                "than letting a parser split the name.")
                        party = PARTY_BY_ID.get(ch.get("PartyID"))
                        if party is None:
                            raise Failed(f"unknown PartyID {ch.get('PartyID')!r} "
                                         f"for {name!r}")
                        abbr = name.split(" ", 1)[0]
                        if abbr != party:
                            raise Failed(f"party disagreement for {name!r}: PartyID "
                                         f"says {party}, name prefix says {abbr}")
                        for vt in (ch.get("Votes") or []):
                            mrows.append((len(rows), vt.get("VoteTypeID"), int(vt.get("Votes") or 0)))
                        rows.append({
                            "state": "AR", "state_fips": "05",
                            "county": cname, "county_fips": cfips,
                            "precinct": pname, "precinct_id": str(pid),
                            "district": cd, "office": "US House",
                            "candidate": CANDIDATE[name], "party": party,
                            "party_raw": abbr, "votes": tv(ch),
                            "source_url": source_url, "retrieved": retrieved,
                        })

        got = check_districts(rows, published, report)
        check_keys(rows, report)
        check_county_names(rows, census, report)
    except Failed as e:
        print("\n".join(report))
        print("\n" + "=" * 72)
        print("BUILD REFUSED -- nothing written.\n")
        print(str(e))
        print("=" * 72)
        return 1

    print("\n".join(report))
    print(f"\nrows={len(rows)}  "
          f"precincts={len({(r['county_fips'], r['precinct_id']) for r in rows})}  "
          f"counties={len({r['county_fips'] for r in rows})}  "
          f"total_votes={sum(r['votes'] for r in rows):,}")
    print("ALL CHECKS PASSED")

    if args.dry_run:
        print("--dry-run: not writing")
        return 0

    # ---- optional bymode sidecar (SCHEMA: only when the source gives the
    # split for free, and its votes must sum to the main file exactly). The
    # VoteType NAMES come only from the PROD GetElectionInfo dictionary that
    # AR_fetch.py saves (names_source == "prod"); never from dev, never by size.
    side = None
    vt_path = os.path.join(os.path.dirname(totals_path), "AR_vote_types_prod.json")
    MODE = {"Election Day": "ELECTION DAY", "Early Voting": "EARLY",
            "Absentee": "ABSENTEE", "Provisional Vote": "PROVISIONAL",
            "Provisional": "PROVISIONAL"}
    if os.path.exists(vt_path):
        vt = json.load(open(vt_path))
        names = {v["vote_type_id"]: v.get("description") for v in vt.get("vote_types", [])}
        if vt.get("names_source") == "prod" and vt.get("sidecar_ready"):
            unknown = {g for _i, g, _v in mrows if g not in names or names[g] not in MODE}
            if unknown:
                print(f"bymode sidecar NOT written: unnamed/unmapped VoteTypeIDs {unknown}")
            else:
                side = []
                for i, g, v in mrows:
                    r = dict(rows[i]); r["votes"] = v; r["mode"] = MODE[names[g]]
                    side.append(r)
                tot = collections.Counter()
                for r in side:
                    tot[(r["county_fips"], r["precinct_id"], r["district"], r["candidate"])] += r["votes"]
                main_tot = {(r["county_fips"], r["precinct_id"], r["district"], r["candidate"]): r["votes"] for r in rows}
                bad = [k for k in main_tot if tot.get(k, 0) != main_tot[k]]
                if bad or sum(tot.values()) != sum(main_tot.values()):
                    print(f"BUILD REFUSED: bymode rows do not sum to the main file ({len(bad)} cells)")
                    return 1
                print(f"bymode sidecar: {len(side)} rows, modes "
                      f"{sorted(set(r['mode'] for r in side))}, sums equal the main file in all {len(main_tot)} cells")

    rows.sort(key=lambda r: (r["county_fips"], r["precinct"], r["district"], r["candidate"]))
    if side is not None:
        side.sort(key=lambda r: (r["county_fips"], r["precinct"], r["district"], r["candidate"], r["mode"]))
        sout = args.out.replace("_house_precinct.csv", "_house_precinct_bymode.csv")
        if sout == args.out:
            sout = args.out + ".bymode.csv"
        with open(sout + ".part", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS + ["mode"], lineterminator="\n")
            w.writeheader()
            w.writerows(side)
        os.replace(sout + ".part", sout)
        print(f"wrote {sout}")
    tmp = args.out + ".part"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, args.out)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
