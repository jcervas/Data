#!/usr/bin/env python3
"""Build NC_2026_house_precinct.csv from the NCSBE election-night precinct TSV.

Usage: python3 -I NC_build.py <results_pct.txt> <national_county2020.txt>
                              <enr_results_0.txt> <outdir>

All four are arguments; nothing about a pull is hard-coded. Get the inputs
with NC_fetch.py, which snapshots them into _raw/NC/pull_<stamp>/ and prints
this command filled in.

THIS SCRIPT REFUSES TO WRITE A FILE THAT DOES NOT RECONCILE. The published
district totals are read from <enr_results_0.txt> -- a file in _raw/NC/, not a
constant in here -- so a certified re-run supplies new targets simply by
pointing at a newer snapshot. Three invariants are asserted before any output
is opened:

  1. RECONCILIATION. Precinct rows summed by district must equal NCSBE's own
     published district total for all 14 CDs, exactly. Write-ins included:
     NCSBE publishes 'Write-In (Miscellaneous)' as a contest choice and counts
     it in the district total, so excluding them leaves CD 2 short by 530.
  2. THE JOIN KEY IS county_fips x precinct x district. Never precinct alone.
     26 Real Precinct = Y units legitimately appear under two different CDs
     (12 counties span more than one CD), so a bijective precinct-keyed join
     drops rows while reporting a clean match. Asserted both ways: the full
     key is unique, and the precinct-only key is NOT.
  3. 'Real Precinct' IS THE AUTHORITATIVE POOLING FLAG. The county-level share
     is computed from that column and printed every run. Do not re-derive it
     from precinct names: a name regex reports 6.72% against a true 27.80%,
     because counties abbreviate early-voting sites as EVWD, EV BOE, MA EV,
     ABSEN, PROVI, TRANS, SPARE -- 96 such labels in the 2026 file.

NUL (0x00) is the source's empty-field marker and the file is CRLF; read_pct()
handles both. See NC_fetch.py's docstring for the full list of quirks.
"""
import collections
import csv
import datetime
import json
import os
import re
import sys

def pct_url(date_mdY):
    """The source_url for a row, derived from the file's own Election Date.

    Not hard-coded to 2026: a certified re-run of a different election date
    produces the right provenance string with no edit here.
    """
    m, d, y = date_mdY.split("/")
    return (f"https://s3.amazonaws.com/dl.ncsbe.gov/ENRS/{y}_{m}_{d}/"
            f"results_pct_{y}{m}{d}.zip")

HDR = ["County", "Election Date", "Precinct", "Contest Group ID",
       "Contest Type", "Contest Name", "Choice", "Choice Party", "Vote For",
       "Election Day", "Early Voting", "Absentee by Mail", "Provisional",
       "Total Votes", "Real Precinct"]

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

PARTY = {"DEM": "DEM", "REP": "REP", "LIB": "LIB", "GRE": "GRN",
         "CST": "CON", "UNA": "IND", "": "WRITEIN"}

# Hand-built, one entry per distinct Choice string in the US House contests.
NAME = {
    "Addison McDowell": "McDowell, Addison",
    "Alma S. Adams": "Adams, Alma S.",
    "Ashley Bell": "Bell, Ashley",
    "Bo Whitehead": "Whitehead, Bo",
    "Brad Knott": "Knott, Brad",
    "Chuck Hubbard": "Hubbard, Chuck",
    "Colby Watson": "Watson, Colby",
    "Cyril Jefferson": "Jefferson, Cyril",
    "Daniel Cavender": "Cavender, Daniel",
    "David Rouzer": "Rouzer, David",
    "Deborah K. Ross": "Ross, Deborah K.",
    "Don Davis": "Davis, Don",
    "Eugene F. Douglass": "Douglass, Eugene F.",
    "Greg Murphy": "Murphy, Greg",
    "Guy Meilleur": "Meilleur, Guy",
    "Jack Codiga": "Codiga, Jack",
    "Jamie Ager": "Ager, Jamie",
    "Jennifer Capps Balkcom": "Balkcom, Jennifer Capps",
    "Kimberly Hardy": "Hardy, Kimberly",
    "Lakesha Womack": "Womack, Lakesha",
    "Laurie Buckhout": "Buckhout, Laurie",
    "Maad Abu-Ghazalah": "Abu-Ghazalah, Maad",
    "Mahesh (Max) Ganorkar": "Ganorkar, Mahesh (Max)",
    "Mark Harris": "Harris, Mark",
    "Matthew Laszacs": "Laszacs, Matthew",
    "Pat Harrigan": "Harrigan, Pat",
    "Paul Barringer": "Barringer, Paul",
    "Raymond Smith": "Smith, Raymond",
    "Richard Hudson": "Hudson, Richard",
    "Richard N. Ojeda II": "Ojeda, Richard N. II",
    "Robert B. Luffman": "Luffman, Robert B.",
    "Steven Feldman": "Feldman, Steven",
    "Steven Swinton": "Swinton, Steven",
    "Tim Moore": "Moore, Tim",
    "Tom Bailey": "Bailey, Tom",
    "Travis Groo": "Groo, Travis",
    "Valerie P. Foushee": "Foushee, Valerie P.",
    "Virginia Foxx": "Foxx, Virginia",
    "Write-In (Miscellaneous)": "Write-In (Miscellaneous)",
    # added 2026-11-26: a named write-in that first appears in the post-county-
    # canvass results_pct (Last-Modified 2026-11-14), Wake / CD 2 only
    "Brian McGinnis (Write-In)": "McGinnis, Brian (Write-In)",
}

MODE = [("Election Day", "ELECTION DAY"), ("Early Voting", "EARLY"),
        ("Absentee by Mail", "ABSENTEE"), ("Provisional", "PROVISIONAL")]

CONTEST = re.compile(r"^US HOUSE OF REPRESENTATIVES DISTRICT (\d+)$")


def fips_table(path):
    """{UPPERCASE county name: (5-digit fips, Census-cased name)}"""
    out = {}
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            f = line.rstrip("\n").split("|")
            if len(f) < 5 or f[0] != "NC":
                continue
            name = f[4]
            assert name.endswith(" County"), name
            name = name[:-len(" County")]
            out[name.upper()] = (f[1] + f[2], name)
    return out


def read_pct(path):
    """Yield dicts. NUL is the source's empty-field marker."""
    with open(path, "rb") as fh:
        blob = fh.read()
    text = blob.replace(b"\x00", b"").decode("utf-8")
    lines = text.split("\r\n")
    hdr = lines[0].split("\t")
    assert hdr == HDR, hdr
    for ln in lines[1:]:
        if not ln:
            continue
        f = ln.split("\t")
        assert len(f) == len(HDR), (len(f), ln[:120])
        yield dict(zip(HDR, f))


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--latest":
        # For the pipeline's fixed argv (added 2026-11-26): the newest
        # _raw/NC/pull_<stamp>/ snapshot, output next to this script, and
        # `retrieved` = that pull's stamp.
        here = os.path.dirname(os.path.abspath(__file__))
        pulls = sorted(d for d in os.listdir(os.path.join(here, "_raw", "NC"))
                       if re.fullmatch(r"pull_\d{8}T\d{6}Z", d))
        if not pulls:
            sys.exit("no _raw/NC/pull_<stamp>/ snapshot; run NC_fetch.py")
        snap = os.path.join(here, "_raw", "NC", pulls[-1])
        pcts = sorted(f for f in os.listdir(snap) if re.fullmatch(r"results_pct_\d{8}\.txt", f))
        if len(pcts) != 1:
            sys.exit(f"{snap}: expected one results_pct_<date>.txt, found {pcts}")
        st = pulls[-1][5:]
        sys.argv = [sys.argv[0], os.path.join(snap, pcts[0]),
                    os.path.join(snap, "national_county2020.txt"),
                    os.path.join(snap, "enr_results_0.txt"), here,
                    f"{st[:4]}-{st[4:6]}-{st[6:8]}T{st[9:11]}:{st[11:13]}:{st[13:15]}Z"]
    if len(sys.argv) < 5:
        sys.exit(__doc__.split("\n\n")[1].strip())
    pct_path, fips_path, enr_path, outdir = sys.argv[1:5]
    # Optional 5th arg: the ISO-8601 UTC retrieval stamp for the `retrieved`
    # column. The committed CSV was built with 2026-11-07T21:41:00Z; pass that
    # to reproduce it byte-for-byte, or omit it on a canvass re-pull to stamp
    # the new pull.
    retrieved = sys.argv[5] if len(sys.argv) > 5 else \
        datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", retrieved):
        sys.exit(f"retrieved={retrieved!r} is not ISO-8601 UTC")
    fips = fips_table(fips_path)
    assert len(fips) == 100, len(fips)

    main_rows, mode_rows = [], []
    county_only_votes = 0
    total = 0
    county_only_counties = set()
    seen_counties, seen_precincts, seen_districts = set(), set(), set()

    for r in read_pct(pct_path):
        m = CONTEST.match(r["Contest Name"])
        if not m:
            continue
        cd = int(m.group(1))
        cup = r["County"].strip().upper()
        if cup not in fips:
            sys.exit(f"unknown county {cup!r}")
        cfips, cname = fips[cup]
        # INVARIANT 3. 'Real Precinct' is the authoritative pooling flag.
        # Not a precinct-name regex -- see the module docstring.
        real = r["Real Precinct"].strip() == "Y"
        prec = r["Precinct"].strip()
        if not prec:
            sys.exit(f"empty precinct in {r}")
        praw = r["Choice Party"].strip()
        if praw not in PARTY:
            sys.exit(f"unmapped party {praw!r}")
        choice = r["Choice"].strip()
        if choice not in NAME:
            sys.exit(f"unmapped candidate {choice!r}")
        votes = int(r["Total Votes"])
        parts = {k: int(r[k]) for k, _ in MODE}
        if sum(parts.values()) != votes:
            sys.exit(f"mode split != total: {r}")

        row = {
            "state": "NC", "state_fips": "37", "county": cname,
            "county_fips": cfips, "precinct": prec,
            "precinct_id": prec if real else "NA",
            "district": str(cd), "office": "US House",
            "candidate": NAME[choice], "party": PARTY[praw],
            "party_raw": praw if praw else "NA", "votes": str(votes),
            "source_url": pct_url(r["Election Date"].strip()),
            "retrieved": retrieved,
        }
        main_rows.append(row)
        for col, lbl in MODE:
            if parts[col]:
                mr = dict(row)
                mr["votes"] = str(parts[col])
                mr["mode"] = lbl
                mode_rows.append(mr)

        total += votes
        seen_counties.add(cfips)
        seen_precincts.add((cfips, prec))
        seen_districts.add(cd)
        if not real:
            county_only_votes += votes
            if votes:
                county_only_counties.add(cname)

    # collapse any duplicate precinct x candidate keys by summing (rule 1)
    agg = {}
    for r in main_rows:
        k = (r["county_fips"], r["precinct"], r["district"], r["candidate"],
             r["party"])
        if k in agg:
            agg[k]["votes"] = str(int(agg[k]["votes"]) + int(r["votes"]))
        else:
            agg[k] = r
    dupes = len(main_rows) - len(agg)
    out_rows = sorted(agg.values(), key=lambda r: (
        r["county_fips"], r["precinct"], int(r["district"]), r["candidate"]))
    mode_rows.sort(key=lambda r: (r["county_fips"], r["precinct"],
                                  int(r["district"]), r["candidate"],
                                  r["mode"]))

    print(f"rows={len(out_rows)} (dupes summed: {dupes}) "
          f"modeRows={len(mode_rows)}")
    print(f"counties={len(seen_counties)} precincts={len(seen_precincts)} "
          f"districts={len(seen_districts)} total={total}")

    # ================= INVARIANTS -- checked BEFORE any write =============
    # Nothing below this point opens an output file until all three pass.
    # A file that does not reconcile is worse than no file, because it looks
    # finished.
    problems = []

    # ---- INVARIANT 3: pooling share from 'Real Precinct', printed ------
    share = county_only_votes / total if total else 0
    print(f"\n[3] 'Real Precinct' = N pooling share: {share:.4f} "
          f"({county_only_votes:,} of {total:,} votes) in "
          f"{len(county_only_counties)} counties")
    pooled_units = {(r["county_fips"], r["precinct"]) for r in out_rows
                    if r["precinct_id"] == "NA"}
    real_units = {(r["county_fips"], r["precinct"]) for r in out_rows
                  if r["precinct_id"] != "NA"}
    print(f"    {len(real_units):,} real precincts, "
          f"{len(pooled_units):,} county-level units kept verbatim "
          f"(precinct_id=NA, never allocated)")
    # The trap, asserted rather than remembered: a precinct-NAME regex
    # materially undercounts this. If the two ever agree, the source has
    # changed its labelling and the note in _status/NC.json is stale.
    namerx = re.compile(r"absentee|early|provisional|mail|transfer|federal|"
                        r"countywide|one.?stop", re.I)
    by_name = sum(int(r["votes"]) for r in out_rows
                  if r["precinct_id"] == "NA" and namerx.search(r["precinct"]))
    print(f"    a precinct-NAME regex would report "
          f"{by_name/total:.4f} instead -- {share/max(by_name/total,1e-9):.1f}x "
          f"too low. Use the column, not the name.")
    if real_units & pooled_units:
        problems.append(
            f"{len(real_units & pooled_units)} units are flagged both "
            f"Real Precinct=Y and =N, e.g. "
            f"{sorted(real_units & pooled_units)[:3]}")

    # ---- INVARIANT 2: the join key -------------------------------------
    full = collections.Counter(
        (r["county_fips"], r["precinct"], r["district"], r["candidate"],
         r["party"]) for r in out_rows)
    if max(full.values()) != 1:
        problems.append(
            f"county_fips x precinct x district x candidate x party is NOT "
            f"unique: {[k for k, v in full.items() if v > 1][:3]}")
    # A split precinct carries a DIFFERENT candidate set in each of its
    # districts, so duplicate (precinct, candidate) keys never appear and
    # cannot be used to find them. Count distinct districts per real
    # precinct instead.
    cds_per_prec = collections.defaultdict(set)
    for r in out_rows:
        if r["precinct_id"] != "NA":
            cds_per_prec[(r["county_fips"], r["precinct"])].add(r["district"])
    split_prec = {k: v for k, v in cds_per_prec.items() if len(v) > 1}
    print(f"\n[2] join key county_fips x precinct x district is unique: "
          f"{max(full.values()) == 1}")
    print(f"    {len(split_prec)} real precincts appear under >1 district -- "
          f"keying on precinct ALONE would silently drop rows")
    for k, v in sorted(split_prec.items())[:3]:
        print(f"      {k[0]} {k[1]!r} -> CDs {sorted(v, key=int)}")
    if not split_prec:
        problems.append(
            "no precinct appears under more than one district. NC had 26 in "
            "2026; if a redistricting really removed all of them, delete this "
            "check deliberately rather than letting it pass unnoticed.")

    # ---- INVARIANT 1: reconciliation against the published totals -------
    # Targets come from <enr_results_0.txt> in _raw/NC/, NOT from a constant
    # here, so a certified re-run supplies new targets by pointing at a
    # newer snapshot.
    with open(enr_path, encoding="utf-8-sig") as fh:
        enr = json.load(fh)
    pub = {}
    for e in enr:
        em = re.match(r"^US HOUSE OF REPRESENTATIVES DISTRICT (\d+) "
                      r"\(VOTE FOR 1\)$", e["cnm"])
        if em:
            pub[int(em.group(1))] = pub.get(int(em.group(1)), 0) + int(e["vct"])
    if not pub:
        problems.append(
            f"no US House district totals found in {enr_path}; cannot "
            f"reconcile, so refusing to write.")
    mine = collections.Counter()
    for r in out_rows:
        mine[int(r["district"])] += int(r["votes"])
    # NCSBE publishes 'Write-In (Miscellaneous)' as a contest choice and
    # counts it in the district total, so this comparison is write-ins
    # INCLUSIVE. Excluding them leaves CD 2 short by exactly 530.
    wi = sum(int(r["votes"]) for r in out_rows if r["party"] == "WRITEIN")

    print(f"\n[1] reconciliation vs published district totals "
          f"({os.path.basename(enr_path)}), write-ins included "
          f"({wi:,} write-in votes)")
    print("    CD  precinct_sum  published  diff")
    bad = []
    for d in sorted(set(mine) | set(pub)):
        a, b = mine.get(d, 0), pub.get(d, 0)
        flag = "" if a == b else "   <-- MISMATCH"
        if a != b:
            bad.append((d, a, b))
        print(f"    {d:>2}  {a:>12,}  {b:>9,}  {a-b:>5}{flag}")
    print(f"    statewide  {sum(mine.values()):>12,}  "
          f"{sum(pub.values()):>9,}  {sum(mine.values())-sum(pub.values()):>5}")
    if bad:
        problems.append(
            "district sums do not match the published totals in "
            + os.path.basename(enr_path) + ": "
            + "; ".join(f"CD{d} mine={a:,} published={b:,} diff={a-b:+,}"
                        for d, a, b in bad))
    if len(pub) and len(pub) != len(mine):
        problems.append(
            f"{len(mine)} districts in the precinct file but {len(pub)} "
            f"published ({sorted(set(pub) ^ set(mine))} differ)")

    if problems:
        sys.stderr.write("\nREFUSING TO WRITE -- "
                         f"{len(problems)} invariant(s) failed:\n")
        for p in problems:
            sys.stderr.write(f"  ! {p}\n")
        sys.stderr.write(
            "\nNothing was written. Do NOT adjust numbers to fit: either the "
            "snapshot is mid-publish (re-run NC_fetch.py), or the source "
            "changed shape and the parse needs revisiting.\n")
        return 1

    # ================= all invariants passed; now write ===================
    os.makedirs(outdir, exist_ok=True)
    mp = os.path.join(outdir, "NC_2026_house_precinct.csv")
    with open(mp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(out_rows)
    print(f"\nwrote {mp}")

    bp = os.path.join(outdir, "NC_2026_house_precinct_bymode.csv")
    with open(bp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, COLS + ["mode"], lineterminator="\n")
        w.writeheader()
        w.writerows(mode_rows)
    # The sidecar must sum to the main file exactly, per precinct x candidate.
    agg_main = collections.Counter()
    agg_mode = collections.Counter()
    for r in out_rows:
        agg_main[(r["county_fips"], r["precinct"], r["district"],
                  r["candidate"], r["party"])] += int(r["votes"])
    for r in mode_rows:
        agg_mode[(r["county_fips"], r["precinct"], r["district"],
                  r["candidate"], r["party"])] += int(r["votes"])
    assert agg_main == agg_mode, \
        [k for k in set(agg_main) | set(agg_mode) if agg_main[k] != agg_mode[k]][:5]
    print(f"wrote {bp}  (sums to the main file exactly)")

    print(f"\nRECONCILED: all {len(pub)} CDs, {sum(mine.values()):,} votes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
