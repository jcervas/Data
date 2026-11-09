#!/usr/bin/env python3
"""Build SC_2026_house_precinct.csv (+ _bymode) from a SC_fetch.py snapshot.

Source: SC Election Commission ENR (Clarity/Scytl), 2026 Statewide General
Election.  The statewide site (EID 127300 today) is COUNTY LEVEL ONLY -- its
detail.xml has zero <Precinct> elements.  Precinct detail lives on the 46
per-county drill-down sites (EIDs 127301-127346 today), which SC_fetch.py
discovers by re-reading the chain and saves into a snapshot.  See SC_fetch.py
for why no Clarity discovery endpoint will tell you any of that.

This script HARD-ASSERTS its own reconciliation and REFUSES TO WRITE if any
check fails.  Nothing is written until every assertion below has passed, so a
failed run leaves the previous CSVs untouched rather than shipping a file that
does not reconcile.  All targets are READ FROM THE SNAPSHOT, never hard-coded:

  A. per-choice sum over the precinct x votetype matrix == Choice/@totalVotes
     (per county, per contest, per choice)
  B. all 7 CDs: precinct rows summed by district == published district total
  C. 25/25 district x candidate cells
  D. 192/192 district x county x candidate cells
  E. the published-totals CSV that SC_fetch.py derived agrees with the
     statewide detail.xml it was derived from (so it is not dead weight)
  F. structural: 2,312 distinct real (county, precinct) units == the sum of
     per-county precinctsParticipating in the statewide file
  G. structural: 2,327 (county, precinct, district) triples == the sum of
     per-contest precinctsParticipating.  The 15-unit gap is 15 precincts
     genuinely SPLIT ACROSS TWO CDs, enumerated in the output.
  H. the bymode sidecar sums to the main file at every precinct x candidate

B/C/D come from the statewide county-level file, which is an INDEPENDENT
artifact from the 46 county files the rows are built from -- that is what makes
them a real check rather than a restatement.

SOURCE TYPOS ARE PRESERVED VERBATIM.  They are provenance, not bugs to fix:
  * VoteType name "Provionsal" (sic) in 7 counties -- mapped to PROVISIONAL in
    the sidecar's `mode`, because `mode` is a normalized field.
  * Precinct name "Failsafe Provisioal" (sic) in one county -- kept EXACTLY as
    printed in `precinct`, which SCHEMA.md defines as the provenance string
    ("Do not normalize, clean, or pad").
Normalizing either would silently diverge from the source and break any join
back to it.

precinct_id IS "NA" THROUGHOUT: the Clarity feed carries only Precinct/@name,
no code.  The SEC's post-certification "Statewide Precinct Report" may finally
supply a precinct code (and the undervote/overvote columns this feed lacks --
SC's Clarity feed publishes no UNDER/OVER choices for US House, so there are no
such rows; statewide ballotsCast 2,054,240 vs 2,032,136 US House votes leaves a
22,104 residual the feed does not break out).  Check for it after the State
Board of Canvassers certifies on Nov 10, 2026 (SC Code 7-17-220).

Run:  python3 -I SC_build.py [--snapshot DIR] [--raw DIR] [--out DIR]
                             [--retrieved ISO8601]

With no --snapshot, reads _raw/SC/LATEST.  --retrieved defaults to the
snapshot manifest's own retrieval timestamp, so re-running this on a given
snapshot reproduces both CSVs byte for byte.
"""
import csv
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

# Clarity party attribute -> the normalized set SCHEMA.md allows.
#   WRK = Workers Party (Dayna Alane Smith, CD2) -> OTH, party_raw keeps "WRK".
#   NON is what Clarity hangs on the "Write-In" choice -> WRITEIN, raw "NON".
PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "WRK": "OTH",
         "NON": "WRITEIN"}

MODE = {"Election Day": "ELECTION DAY",
        "Early Voting": "EARLY",
        "Absentee By Mail": "ABSENTEE",
        "Failsafe": "FAILSAFE",
        "Provisional": "PROVISIONAL",
        "Provionsal": "PROVISIONAL",   # SOURCE TYPO (sic), 7 counties -- see above
        "Failsafe Provisional": "FAILSAFE PROVISIONAL"}

# County-pooled reporting units. SC allocates early and absentee-by-mail back to
# the voter's HOME precinct, so these hold only ~0.17% of the vote. Kept as
# their own `precinct` rows per SCHEMA.md rule 3 -- never allocated across
# precincts, never dropped. "Provisioal" (sic) is the source typo noted above.
POOL = re.compile(r"^(Failsafe|Provisional|Failsafe Provisio?n?al)$", re.I)

CD = re.compile(r"^U\.S\. House of Representatives, District (\d+)$")
N_DISTRICTS = 7
N_COUNTIES = 46


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def candidate_name(text, party_raw):
    """'REP Sheri Biggs' -> 'Biggs, Sheri'. 'Write-In' stays verbatim.

    Last token is the surname for all 19 choices in this election, including
    the compound-looking ones: 'Jenny Costa Honeycutt' -> 'Honeycutt, Jenny
    Costa' and 'James E Jim Clyburn' -> 'Clyburn, James E Jim' are both right.
    """
    t = norm(text)
    if t == "Write-In":
        return t
    toks = t.split()
    if toks and toks[0] == party_raw:        # strip the party prefix
        toks = toks[1:]
    if len(toks) < 2:
        return " ".join(toks) or t
    return f"{toks[-1]}, {' '.join(toks[:-1])}"


def parse_detail(dirpath):
    """Parse detail.xml out of a snapshot directory.

    SC_fetch.py snapshots Clarity's report ZIP exactly as served (the XML
    inside inflates ~25x), so read through zipfile; a bare detail.xml from an
    older snapshot still works.
    """
    z = os.path.join(dirpath, "detailxml.zip")
    if os.path.exists(z):
        with zipfile.ZipFile(z) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
            if len(names) != 1:
                fail(f"{z}: expected one .xml inside, got {names}")
            return ET.fromstring(zf.read(names[0]))
    x = os.path.join(dirpath, "detail.xml")
    if os.path.exists(x):
        return ET.parse(x).getroot()
    return None


def arg(flag, default=None):
    return (os.path.abspath(sys.argv[sys.argv.index(flag) + 1])
            if flag in sys.argv else default)


def fail(msg):
    sys.exit(f"\nREFUSING TO WRITE -- {msg}\n"
             f"The existing CSVs are untouched. Fix the source or the parse; "
             f"never adjust numbers to fit.")


def main():
    raw = arg("--raw", os.path.join(HERE, "_raw", "SC"))
    out = arg("--out", HERE)
    snap = arg("--snapshot")
    if not snap:
        latest = os.path.join(raw, "LATEST")
        if not os.path.exists(latest):
            sys.exit(f"no {latest}; run: python3 -I SC_fetch.py")
        snap = os.path.join(raw, "snapshots",
                            open(latest, encoding="utf-8").read().strip())
    if not os.path.isdir(snap):
        sys.exit(f"snapshot not found: {snap}")
    print(f"snapshot {snap}")

    man = json.load(open(os.path.join(snap, "SC_fetch_manifest.json"),
                         encoding="utf-8"))
    retrieved = sys.argv[sys.argv.index("--retrieved") + 1] \
        if "--retrieved" in sys.argv else man["retrieved"]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        fail(f"retrieved={retrieved!r} is not ISO-8601 UTC")
    print(f"retrieved {retrieved}  (statewide eid {man['statewide_eid']} "
          f"ver {man['statewide_version']})")

    # ---- county FIPS, from the Census reference in the snapshot ------------
    fips = {}
    with open(os.path.join(snap, "national_county2020.txt"),
              encoding="utf-8", errors="replace") as fh:
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) > 5 and p[0] == "SC":
                fips[re.sub(r" County$", "", p[4])] = p[1] + p[2]
    if len(fips) != N_COUNTIES:
        fail(f"Census reference lists {len(fips)} SC counties, expected {N_COUNTIES}")

    # ---- build rows from the 46 per-county files --------------------------
    rows, modes = [], []
    by_cd = defaultdict(int)
    by_cd_cty = defaultdict(int)
    real_units, pseudo_units, real_triples = set(), set(), set()
    pooled = total = 0
    seen_modes = set()
    contest_pp = 0           # sum of per-contest precinctsReporting
    problems = []

    for county in sorted(fips):
        root = parse_detail(os.path.join(snap, "counties", county))
        if root is None:
            problems.append(f"{county}: no detailxml.zip/detail.xml in snapshot")
            continue
        if norm(root.findtext("Region")) != county:
            problems.append(f"{county}: Region={root.findtext('Region')!r}")
        if norm(root.findtext("ElectionDate")) != "11/3/2026":
            problems.append(f"{county}: ElectionDate={root.findtext('ElectionDate')!r}")
        rec = man["counties"].get(county) or {}
        url = rec.get("detailxml_url")
        if not url:
            problems.append(f"{county}: no detailxml_url in manifest")
            continue
        cf = fips[county]

        for contest in root.iter("Contest"):
            m = CD.match(norm(contest.get("text")))
            if not m:
                continue
            cd = int(m.group(1))
            contest_pp += int(contest.get("precinctsReporting"))
            for ch in contest.findall("Choice"):
                praw = ch.get("party") or "NA"
                party = PARTY.get(praw)
                if party is None:
                    problems.append(f"{county} CD{cd}: unmapped party {praw!r}")
                    continue
                cand = candidate_name(ch.get("text"), praw)
                agg, order = defaultdict(int), []
                for vt in ch.findall("VoteType"):
                    mode = MODE.get(vt.get("name"))
                    if mode is None:
                        problems.append(f"{county} CD{cd}: unmapped VoteType "
                                        f"{vt.get('name')!r}")
                        continue
                    seen_modes.add(vt.get("name"))
                    for p in vt.findall("Precinct"):
                        pn, n = p.get("name"), int(p.get("votes"))
                        if pn not in agg:
                            order.append(pn)
                        agg[pn] += n
                        if n:
                            modes.append([
                                "SC", "45", county, cf, pn, "NA", cd,
                                "US House", cand, party, praw, n, url,
                                retrieved, mode])
                # CHECK A
                if sum(agg.values()) != int(ch.get("totalVotes")):
                    problems.append(
                        f"{county} CD{cd} {cand}: precinct x votetype matrix "
                        f"sums to {sum(agg.values())} but Choice/@totalVotes "
                        f"is {ch.get('totalVotes')}")
                for pn in order:
                    n = agg[pn]
                    rows.append(["SC", "45", county, cf, pn, "NA", cd,
                                 "US House", cand, party, praw, n, url,
                                 retrieved])
                    total += n
                    by_cd[(cd, cand)] += n
                    by_cd_cty[(cd, county, cand)] += n
                    if POOL.match(pn):
                        pooled += n
                        pseudo_units.add((cf, pn))
                    else:
                        real_units.add((cf, pn))
                        real_triples.add((cf, pn, cd))

    if problems:
        for p in problems[:20]:
            print(f"  ! {p}")
        fail(f"{len(problems)} parse/structure problem(s) above")

    # ---- published targets, from the statewide (independent) artifact ------
    sw = parse_detail(os.path.join(snap, "clarity_state"))
    if sw is None:
        fail("snapshot has no statewide clarity_state/detailxml.zip -- that is "
             "the independent reconciliation target")
    if sw.findall(".//Precinct"):
        print("  note: the statewide file now carries <Precinct> elements; "
              "worth reworking the build to use it directly.")
    pub_cd = {}
    pub_cd_cty = defaultdict(int)
    county_pp = 0
    contest_pp_pub = 0
    for c in sw.find("ElectionVoterTurnout/Counties").findall("County"):
        county_pp += int(c.get("precinctsParticipating"))
    for contest in sw.iter("Contest"):
        m = CD.match(norm(contest.get("text")))
        if not m:
            continue
        cd = int(m.group(1))
        contest_pp_pub += int(contest.get("precinctsParticipating"))
        for ch in contest.findall("Choice"):
            cand = candidate_name(ch.get("text"), ch.get("party") or "NA")
            pub_cd[(cd, cand)] = int(ch.get("totalVotes"))
            for vt in ch.findall("VoteType"):
                for cty in vt.findall("County"):
                    pub_cd_cty[(cd, cty.get("name"), cand)] += int(cty.get("votes"))

    # CHECK E: the derived totals CSV agrees with the file it came from
    tcsv = os.path.join(snap, "SC_published_district_totals.csv")
    csv_cd = defaultdict(int)
    with open(tcsv, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            csv_cd[(int(r["district"]),
                    candidate_name(r["choice_text"], r["party"]))] += \
                int(r["total_votes"])
    if dict(csv_cd) != pub_cd:
        fail(f"{os.path.basename(tcsv)} disagrees with the statewide "
             f"detail.xml it was derived from")

    # ---- the assertions ---------------------------------------------------
    print("\n=== reconciliation: precinct rows vs published district totals ===")
    print(f"{'CD':<4}{'precinct sum':>14}{'published':>12}{'diff':>8}")
    cd_bad = []
    for cd in range(1, N_DISTRICTS + 1):
        a = sum(v for (d, _), v in by_cd.items() if d == cd)
        b = sum(v for (d, _), v in pub_cd.items() if d == cd)
        if a != b:
            cd_bad.append(cd)
        print(f"{cd:<4}{a:>14,}{b:>12,}{a - b:>8}")
    ga, gb = sum(by_cd.values()), sum(pub_cd.values())
    print(f"{'ALL':<4}{ga:>14,}{gb:>12,}{ga - gb:>8}")

    cand_bad = [(k, v, pub_cd.get(k)) for k, v in by_cd.items()
                if pub_cd.get(k) != v]
    cty_bad = [(k, v, pub_cd_cty.get(k)) for k, v in by_cd_cty.items()
               if pub_cd_cty.get(k) != v]
    print(f"\nB  all {N_DISTRICTS} CDs                       : "
          f"{'PASS' if not cd_bad else f'FAIL {cd_bad}'}")
    print(f"C  district x candidate      ({len(by_cd):>3} cells): "
          f"{len(cand_bad)} mismatched")
    print(f"D  district x county x cand  ({len(by_cd_cty):>3} cells): "
          f"{len(cty_bad)} mismatched")
    for k, a, b in (cand_bad + cty_bad)[:10]:
        print(f"     {k}  precinct sum {a}  published {b}")

    # CHECK F/G: structural precinct counts, both read from the statewide file
    split = defaultdict(set)
    for cf, pn, cd in real_triples:
        split[(cf, pn)].add(cd)
    multi = {k: sorted(v) for k, v in split.items() if len(v) > 1}
    print(f"\nF  real (county, precinct) units    : {len(real_units)} vs "
          f"sum(per-county precinctsParticipating) {county_pp}  "
          f"{'PASS' if len(real_units) == county_pp else 'FAIL'}")
    print(f"G  (county, precinct, CD) triples   : {len(real_triples)} vs "
          f"sum(per-contest precinctsParticipating) {contest_pp_pub}  "
          f"{'PASS' if len(real_triples) == contest_pp_pub else 'FAIL'}")
    print(f"   the {len(real_triples) - len(real_units)}-unit gap = "
          f"{len(multi)} precincts genuinely split across two CDs:")
    for (cf, pn), ds in sorted(multi.items()):
        print(f"     {cf} {pn!r} -> CD{ds}")
    if contest_pp != contest_pp_pub:
        print(f"   note: county files' precinctsReporting sums to {contest_pp}, "
              f"statewide precinctsParticipating to {contest_pp_pub}")

    # CHECK H
    mn, bm = defaultdict(int), defaultdict(int)
    for r in rows:
        mn[(r[3], r[4], r[6], r[8])] += r[11]
    for r in modes:
        bm[(r[3], r[4], r[6], r[8])] += r[11]
    h_bad = [k for k in set(mn) | set(bm) if mn.get(k, 0) != bm.get(k, 0)]
    print(f"\nH  bymode vs main, per precinct x candidate ({len(mn)} cells): "
          f"{len(h_bad)} mismatched")

    bad = []
    if cd_bad:
        bad.append(f"B: CDs {cd_bad} do not reconcile")
    if cand_bad:
        bad.append(f"C: {len(cand_bad)} district x candidate cells mismatched")
    if cty_bad:
        bad.append(f"D: {len(cty_bad)} district x county x candidate cells mismatched")
    if len(by_cd) != 25:
        bad.append(f"C: expected 25 district x candidate cells, got {len(by_cd)}")
    if len(by_cd_cty) != 192:
        bad.append(f"D: expected 192 district x county x candidate cells, "
                   f"got {len(by_cd_cty)}")
    if len(real_units) != county_pp:
        bad.append(f"F: {len(real_units)} real precincts != {county_pp} "
                   f"per-county precinctsParticipating")
    if len(real_triples) != contest_pp_pub:
        bad.append(f"G: {len(real_triples)} (precinct, CD) triples != "
                   f"{contest_pp_pub} per-contest precinctsParticipating")
    if len(real_triples) - len(real_units) != len(multi):
        bad.append(f"G: the {len(real_triples) - len(real_units)}-unit gap is "
                   f"not explained by {len(multi)} split precincts")
    if h_bad:
        bad.append(f"H: {len(h_bad)} bymode cells do not sum to the main file")
    if len({d for d, _ in by_cd}) != N_DISTRICTS:
        bad.append(f"only {len({d for d, _ in by_cd})} districts present")
    if len({r[3] for r in rows}) != N_COUNTIES:
        bad.append(f"only {len({r[3] for r in rows})} counties present")
    if bad:
        for b in bad:
            print(f"  ! {b}")
        fail(f"{len(bad)} reconciliation check(s) failed")

    # ---- only now, write --------------------------------------------------
    for name, data, cols in (("SC_2026_house_precinct.csv", rows, COLS),
                             ("SC_2026_house_precinct_bymode.csv", modes,
                              COLS + ["mode"])):
        p = os.path.join(out, name)
        with open(p, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(cols)
            w.writerows(data)
        print(f"\nwrote {p}  ({len(data):,} rows)")

    print(f"\nreal precinct units       : {len(real_units)}")
    print(f"county-pooled pseudo units: {len(pseudo_units)} "
          f"{sorted({p for _, p in pseudo_units})}")
    print(f"pooled votes              : {pooled:,} of {total:,} = "
          f"{pooled / total:.5%}")
    print(f"vote types seen           : {sorted(seen_modes)}")
    print("\nALL CHECKS A-H PASSED; all 7 CDs reconcile exactly, diff 0.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
