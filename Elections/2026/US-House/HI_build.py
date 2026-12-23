#!/usr/bin/env python3
"""Build HI_2026_house_precinct.csv (+ _bymode) from _raw/HI/.

Run:  python3 -I HI_build.py _raw/HI HI_2026_house_precinct.csv
      python3 -I HI_build.py <indir> <out.csv> [<out_bymode.csv>]

Fetch the inputs first with HI_fetch.py. Every published figure this script
reconciles against is READ OUT OF _raw/HI/ -- summary.txt for the statewide
control totals, the four county summary PDFs for the county control totals.
Nothing is hard-coded except the geography constants and the assertion
targets that encode what was verified by hand (247 precincts, 4 reporting
counties, the HD->county cuts).

It refuses to write anything if any check fails.

===========================================================================
THE FIVE THINGS THAT WILL TRIP UP THE NEXT PERSON
===========================================================================

1. EACH PRECINCT APPEARS TWICE AS A SPLIT, AND THE SPLITS MUST BE SUMMED.
   In media.txt, Split_Name '' carries that precinct's MAIL votes only, and
   Split_Name 'VSC' (voter service center, precinct_splitId 280+) carries its
   IN-PERSON votes only -- counted back to the voter's HOME precinct. Same
   geography, two rows. One row per precinct x candidate with both summed is
   what SCHEMA.md rule 1 requires. Asserted structurally below: no '' row
   ever carries in-person votes and no 'VSC' row ever carries mail votes.

2. "Counted Precincts 112 of 223" IN summary.txt IS NOT HALF A STATE.
   That column counts SPLITS, not precincts, and the Reporting flag is 0 on
   EVERY VSC split by design (a voter service center is not a precinct that
   "reports"). CD1 = 112 mail splits + 111 VSC splits = 223; CD2 = 137 + 136
   = 273. Every precinct's mail split is flagged reported. DO NOT "fix" this
   by filtering on Reporting, and do not read it as a partial count.

3. BLANK/OVER VOTES EXIST ONLY IN AN 806-PAGE MULTI-COLUMN PDF, AND THE
   LEFT COLUMN MUST BE SLICED. media.txt has no blank/over column at all
   (Candidate_Type is 'C' on all 25,766 rows). precinct.pdf has them, two to
   three columns per page. A full-width `pdftotext -layout` read picks up a
   NEIGHBORING contest's "Blank Votes:" line and silently reports CD1 blanks
   as 15,521 instead of 9,333. LEFT_COL below is the fix. The parsed result
   is asserted against summary.txt's own four control figures per CD.

4. KALAWAO COUNTY (15005) GETS NO ROW, AND THAT IS CORRECT. Hawaii's
   election reporting has exactly four reporting counties and the Office of
   Elections publishes exactly four county summary reports. Kalawao (the
   Kalaupapa settlement, population ~80) has no county election apparatus;
   its voters sit in a Molokai precinct inside MAUI County's structure and
   are not separable from this source. Asserted: the county set is exactly
   the four reporting counties, so nobody can quietly invent a fifth.

5. 'OS I' / 'OS II' ARE NOT PLACES. Two non-geographic reporting units, one
   per CD, apparently out-of-state/overseas. 0 registered voters, 0 ballots,
   0 votes for every candidate and 0 blank/over votes in BOTH their splits.
   They are omitted because county_fips is required and they have no county
   -- but they are ASSERTED all-zero first, not dropped blind. If a future
   pull puts real votes in them, this script stops.

Also expected and real, not a parse failure: 12 of the 247 precincts total 0
votes (11 carry 0 registered voters; 41-04 carries 26 registered and 0
ballots cast). validate.py warns about them.
"""
import collections
import csv
import json
import os
import re
import subprocess
import sys

STATE, STATE_FIPS = "HI", "15"
RETRIEVED = None   # set in main() from the newest pull in HI_fetch_manifest.json
                   # (was the literal "2026-11-07T22:04:00Z" until 2026-11-26)
U_MEDIA = "https://elections.hawaii.gov/wp-content/results/2026%20General/media.txt"
U_PREC = "https://elections.hawaii.gov/wp-content/results/2026%20General/precinct.pdf"

# The left column of precinct.pdf under `pdftotext -layout`. See note 3.
# Everything right of this belongs to another contest. Widths 56-66 all
# reproduce summary.txt's control totals; 60 sits in the middle of that band.
LEFT_COL = 60

CONTEST = {"U.S. Representative, Dist I": 1, "U.S. Representative, Dist II": 2}
ROMAN = {"I": 1, "II": 2}
PARTY = {"D": "DEM", "R": "REP", "G": "GRN", "N": "NPA", "L": "LIB"}

# The four REPORTING counties. Kalawao (15005) is deliberately absent; see
# note 4. Census 2020 county codes: 15001 Hawaii, 15003 Honolulu,
# 15005 Kalawao, 15007 Kauai, 15009 Maui.
COUNTIES = {"15001": "Hawaii", "15003": "Honolulu",
            "15007": "Kauai", "15009": "Maui"}
# Which county summary PDF reports which county.
COUNTY_PDF = {"coh.pdf": "15001", "com.pdf": "15009",
              "cok.pdf": "15007", "cch.pdf": "15003"}

# Precinct code is <state house district>-<precinct>. House districts do not
# cross county lines. These cuts are NOT a guess: summing precinct rows under
# this mapping reproduces all 12 published county x CD x candidate totals in
# the four county summary PDFs exactly, and no other grouping does -- which is
# what check_counties() below re-proves on every run.
HD_RANGES = [(1, 8, "15001"), (9, 14, "15009"), (15, 17, "15007"),
             (18, 51, "15003")]
N_PRECINCTS = 247           # 111 in CD1, 136 in CD2
NONGEOGRAPHIC = ("OS I", "OS II")

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

PROBLEMS = []


def fail(msg):
    PROBLEMS.append(msg)


def county_of(precinct):
    pref = precinct.split("-")[0]
    if not pref.isdigit():
        raise ValueError(f"{precinct!r} has no house-district prefix")
    n = int(pref)
    for lo, hi, fips in HD_RANGES:
        if lo <= n <= hi:
            return COUNTIES[fips], fips
    raise ValueError(f"house district {n} ({precinct}) is outside HD 01-51")


def read_tsv(path):
    """Hawaii's feeds: tab-delimited, quoted, header lines start '#'/'Column1'.

    Candidate names contain embedded newlines (the Governor/Lt Governor pair),
    so this must go through csv, not splitlines.
    """
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    return [r for r in rows
            if r and not r[0].startswith(("#", "Column1"))
            and any(c.strip() for c in r)]


def pdftotext(path):
    try:
        out = subprocess.run(["pdftotext", "-layout", path, "-"],
                             capture_output=True, check=True)
    except FileNotFoundError:
        sys.exit("pdftotext not found (poppler). Needed for the blank/over "
                 "votes and the county control totals.")
    except subprocess.CalledProcessError as e:
        sys.exit(f"pdftotext failed on {path}: {e.stderr[:300]!r}")
    return out.stdout.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- published
def published_from_summary(path):
    """Control totals, read out of summary.txt -- never hard-coded.

    Returns {district: {"cands": {name: (party_letter, votes)},
                        "blank_mail":, "blank_ip":, "over_mail":, "over_ip":}}
    """
    pub = {}
    for r in read_tsv(path):
        if len(r) < 21 or r[1] not in CONTEST:
            continue
        d = CONTEST[r[1]]
        e = pub.setdefault(d, {"cands": {}, "blank_mail": int(r[5]),
                               "blank_ip": int(r[6]), "over_mail": int(r[7]),
                               "over_ip": int(r[8]),
                               "total_precinct_splits": int(r[12]),
                               "counted_precinct_splits": int(r[13])})
        m = re.match(r"^\((\w)\)\s*(.+)$", r[15].strip(), re.S)
        if not m:
            fail(f"summary.txt: candidate {r[15]!r} has no (party) prefix")
            continue
        e["cands"][m.group(2).strip()] = (m.group(1), int(r[20]))
    if sorted(pub) != [1, 2]:
        fail(f"summary.txt: expected US House CDs [1, 2], found {sorted(pub)}")
    for d, e in pub.items():
        for name, (_, v) in e["cands"].items():
            pass
        if not e["cands"]:
            fail(f"summary.txt: CD{d} has no candidates")
    return pub


def published_counties(indir):
    """The 12 county x CD x candidate control totals, from the state's own
    four county summary reports. These are what prove the HD->county cuts.

    The pages are 2-3 columns, but every LEFT-column line we want starts at
    column 0 -- a contest heading, or '(D) NAME  votes  pct'. Right-column
    text is always preceded by whitespace on the line, so anchoring at ^
    isolates the left column without a width guess.
    """
    out = {}
    for fname, fips in sorted(COUNTY_PDF.items()):
        path = os.path.join(indir, fname)
        if not os.path.exists(path):
            fail(f"missing county summary {fname} (run HI_fetch.py)")
            continue
        text = pdftotext(path)
        cur = None
        for line in text.split("\n"):
            # No `$` anchor: on these 2-3 column pages the next column's
            # heading sits on the SAME text line ("U.S. Representative,
            # Dist II        At-Large Trustee"). Anchoring at end of line
            # finds nothing at all.
            head = re.match(r"^(U\.S\. Representative, Dist I{1,2})(?:\s|$)",
                            line.rstrip())
            if head:
                cur = CONTEST[head.group(1)]
                continue
            if cur is None:
                continue
            m = re.match(r"^\((\w)\)\s+([^0-9]+?)\s{2,}([\d,]+)\s+\d+\.\d%",
                         line.rstrip())
            if m:
                out[(fips, cur, m.group(2).strip())] = int(
                    m.group(3).replace(",", ""))
                continue
            if line[:1].strip() and not line.startswith("("):
                cur = None           # next left-column heading: block is over
    return out


# -------------------------------------------------------------- blank / over
def blank_over_from_pdf(path):
    """Per-precinct-split blank (under) and over votes from precinct.pdf.

    THE ONLY SOURCE for these; see note 3. Each page header is
    '<Mail|In-Person> <precinct>'; a precinct's US House contest is contest
    sequence 1 or 2, so it is always on the first page of that split, in the
    left column. Continuation pages repeat the header and are skipped.
    """
    text = pdftotext(path)
    out, cur = {}, None
    for page in text.split("\f"):
        lines = page.split("\n")
        for ln in lines[:8]:
            m = re.match(r"^(Mail|In-Person) (\S.*?)\s*$", ln)
            if m:
                cur = (m.group(2).strip(), m.group(1))
                break
        if cur is None:
            continue
        left = [ln[:LEFT_COL] for ln in lines]       # <-- note 3. Do not widen.
        idx = droman = None
        for i, ln in enumerate(left):
            m = re.match(r"^U\.S\. Representative, Dist (I{1,2})\s*$", ln.rstrip())
            if m:
                idx, droman = i, m.group(1)
                break
        if idx is None or cur in out:
            continue
        blank = over = None
        for ln in left[idx + 1:]:
            if blank is None:
                m = re.search(r"Blank Votes:\s+([\d,]+)", ln)
                if m:
                    blank = int(m.group(1).replace(",", ""))
            if over is None:
                m = re.search(r"Over Votes:\s+([\d,]+)", ln)
                if m:
                    over = int(m.group(1).replace(",", ""))
            if blank is not None and over is not None:
                break
        if blank is None or over is None:
            fail(f"precinct.pdf: no blank/over for {cur} "
                 f"(column slice LEFT_COL={LEFT_COL} may be wrong)")
            continue
        out[cur] = (ROMAN[droman], blank, over)
    return out


# -------------------------------------------------------------------- checks
def check_counties(rows, pub_cty):
    got = collections.Counter()
    for r in rows:
        got[(r[3], int(r[6]), r[8])] += int(r[11])
    if not pub_cty:
        fail("no county control totals parsed from the county summary PDFs")
        return []
    report = []
    for key in sorted(pub_cty):
        exp, g = pub_cty[key], got.get(key, 0)
        report.append((key, g, exp, g == exp))
        if g != exp:
            fail(f"county mismatch {key[0]} CD{key[1]} {key[2]}: "
                 f"precincts {g} != published {exp} -- the HD->county cuts in "
                 f"HD_RANGES no longer reproduce the county summary PDFs")
    if len(pub_cty) != 12:
        fail(f"parsed {len(pub_cty)} county x CD x candidate totals, expected 12")
    seen = {r[3] for r in rows}
    if seen != set(COUNTIES):
        fail(f"county_fips set is {sorted(seen)}, expected {sorted(COUNTIES)} "
             f"(Kalawao 15005 must NOT appear -- see note 4)")
    return report


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__.strip().split("\n\n")[1])
    indir, out_csv = sys.argv[1], sys.argv[2]
    global RETRIEVED
    man = json.load(open(os.path.join(indir, "HI_fetch_manifest.json")))
    RETRIEVED = man["pulls"][-1]["retrieved"]
    if not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", RETRIEVED or ""):
        sys.exit(f"manifest's last pull has no usable 'retrieved': {RETRIEVED!r}")
    out_bymode = (sys.argv[3] if len(sys.argv) > 3
                  else re.sub(r"\.csv$", "_bymode.csv", out_csv))
    for n in ("media.txt", "summary.txt", "precinct.pdf"):
        if not os.path.exists(os.path.join(indir, n)):
            sys.exit(f"missing {n} in {indir} -- run: python3 -I HI_fetch.py")

    pub = published_from_summary(os.path.join(indir, "summary.txt"))
    pub_cty = published_counties(indir)
    bo = blank_over_from_pdf(os.path.join(indir, "precinct.pdf"))

    # ---- candidate votes, splits SUMMED (note 1) ----
    cand = collections.defaultdict(int)         # (prec, d, name, praw) -> votes
    cand_mode = collections.defaultdict(int)    # ... + mode
    precincts, zero_units = {}, collections.defaultdict(lambda: [0, 0, 0])
    bad_split = 0
    for r in read_tsv(os.path.join(indir, "media.txt")):
        if len(r) < 15 or r[7] not in CONTEST:
            continue
        prec, split, d = r[0], r[1], CONTEST[r[7]]
        mail, ip = int(r[13] or 0), int(r[14] or 0)
        # Structural guarantee behind note 1: the '' split is mail-only and
        # the 'VSC' split is in-person-only. If that ever stops holding, the
        # two splits are no longer safe to sum blind.
        if (split == "" and ip) or (split == "VSC" and mail):
            bad_split += 1
        if prec in NONGEOGRAPHIC:                               # note 5
            z = zero_units[prec]
            z[0] = max(z[0], int(r[3] or 0))
            z[1] = max(z[1], int(r[4] or 0))
            z[2] += mail + ip
            continue
        m = re.match(r"^\((\w)\)\s*(.+)$", r[10], re.S)
        if not m:
            fail(f"media.txt: candidate {r[10]!r} has no (party) prefix")
            continue
        praw, name = m.group(1), m.group(2).strip()
        if praw not in PARTY:
            fail(f"media.txt: unmapped party letter {praw!r} for {name!r}")
            continue
        key = (prec, d, name, praw)
        cand[key] += mail + ip
        if mail:
            cand_mode[key + ("MAIL",)] += mail
        if ip:
            cand_mode[key + ("IN PERSON",)] += ip
        if prec in precincts and precincts[prec] != d:
            fail(f"{prec} appears in both CD{precincts[prec]} and CD{d}")
        precincts[prec] = d

    if bad_split:
        fail(f"{bad_split} rows break the split convention (a '' row with "
             f"in-person votes or a 'VSC' row with mail votes) -- see note 1")
    if len(precincts) != N_PRECINCTS:
        fail(f"{len(precincts)} precincts with US House votes, expected "
             f"{N_PRECINCTS}")
    for name in NONGEOGRAPHIC:                                  # note 5
        if name not in zero_units:
            fail(f"non-geographic unit {name} absent from media.txt -- was it "
                 f"renamed? Do not let its votes vanish silently.")
        else:
            reg, bal, votes = zero_units[name]
            if reg or bal or votes:
                fail(f"{name} is no longer all-zero (reg={reg} ballots={bal} "
                     f"votes={votes}) -- it carries real votes now and must be "
                     f"emitted per SCHEMA.md rule 3, not omitted")
    for (prec, mode), (d, b, o) in bo.items():
        if prec in NONGEOGRAPHIC:
            if b or o:
                fail(f"{prec} {mode}: blank={b} over={o}, expected 0/0")
            continue
        if precincts.get(prec) != d:
            fail(f"precinct.pdf puts {prec} in CD{d}, media.txt says "
                 f"CD{precincts.get(prec)}")

    # ---- blank/over per precinct, splits summed; and per mode ----
    und = collections.Counter(); ovr = collections.Counter()
    und_m = collections.Counter(); ovr_m = collections.Counter()
    for (prec, mode), (d, b, o) in bo.items():
        if prec in NONGEOGRAPHIC:
            continue
        mm = "MAIL" if mode == "Mail" else "IN PERSON"
        und[(prec, d)] += b; ovr[(prec, d)] += o
        und_m[(prec, d, mm)] += b; ovr_m[(prec, d, mm)] += o
    for prec in precincts:
        if (prec, "Mail") not in bo:
            fail(f"no precinct.pdf blank/over page for {prec} (Mail)")

    # blank/over control check against summary.txt -- the guard on note 3
    bo_tot = collections.Counter()
    for (prec, mode), (d, b, o) in bo.items():
        if prec in NONGEOGRAPHIC:
            continue
        bo_tot[(d, "blank_mail" if mode == "Mail" else "blank_ip")] += b
        bo_tot[(d, "over_mail" if mode == "Mail" else "over_ip")] += o
    for d in (1, 2):
        for fld in ("blank_mail", "blank_ip", "over_mail", "over_ip"):
            g, exp = bo_tot[(d, fld)], pub[d][fld]
            if g != exp:
                fail(f"CD{d} {fld}: precinct.pdf parse {g} != summary.txt "
                     f"{exp} -- the left-column slice is wrong "
                     f"(LEFT_COL={LEFT_COL}; a full-width read gave CD1 "
                     f"blanks 15,521 instead of 9,333)")

    # ---- rows ----
    def base(prec, d):
        cty, fips = county_of(prec)
        return [STATE, STATE_FIPS, cty, fips, prec, prec, str(d), "US House"]

    main_rows, bymode_rows = [], []
    for prec in sorted(precincts):
        d = precincts[prec]
        for key in sorted(k for k in cand if k[0] == prec):
            _, _, name, praw = key
            main_rows.append(base(prec, d) + [name, PARTY[praw], praw,
                                              str(cand[key]), U_MEDIA, RETRIEVED])
            for mode in ("MAIL", "IN PERSON"):
                v = cand_mode.get(key + (mode,), 0)
                if v:
                    bymode_rows.append(base(prec, d) + [name, PARTY[praw], praw,
                                                        str(v), U_MEDIA,
                                                        RETRIEVED, mode])
        for lbl, pty, tot, per in (("Undervotes", "UNDER", und, und_m),
                                   ("Overvotes", "OVER", ovr, ovr_m)):
            main_rows.append(base(prec, d) + [lbl, pty, "NA",
                                              str(tot[(prec, d)]), U_PREC,
                                              RETRIEVED])
            for mode in ("MAIL", "IN PERSON"):
                v = per.get((prec, d, mode), 0)
                if v:
                    bymode_rows.append(base(prec, d) + [lbl, pty, "NA", str(v),
                                                        U_PREC, RETRIEVED, mode])

    # precinct_id is a join key: validate.py errors on stray whitespace.
    for r in main_rows:
        if r[5] != r[5].strip() or not r[5]:
            fail(f"precinct_id {r[5]!r} is not clean")

    # ---- statewide reconciliation, both CDs, candidates AND under/over ----
    got = collections.Counter()
    for r in main_rows:
        got[(int(r[6]), r[8])] += int(r[11])
    recon = []
    for d in (1, 2):
        for name, (praw, exp) in sorted(pub[d]["cands"].items()):
            g = got.get((d, name), 0)
            recon.append((d, name, g, exp, g == exp))
            if g != exp:
                fail(f"CD{d} {name}: precincts {g} != summary.txt {exp}")
        for lbl, exp in (("Undervotes", pub[d]["blank_mail"] + pub[d]["blank_ip"]),
                         ("Overvotes", pub[d]["over_mail"] + pub[d]["over_ip"])):
            g = got.get((d, lbl), 0)
            recon.append((d, lbl, g, exp, g == exp))
            if g != exp:
                fail(f"CD{d} {lbl}: precincts {g} != summary.txt {exp}")

    cty_report = check_counties(main_rows, pub_cty)

    bm = collections.Counter(); mn = collections.Counter()
    for r in bymode_rows:
        bm[(r[4], int(r[6]), r[8])] += int(r[11])
    for r in main_rows:
        mn[(r[4], int(r[6]), r[8])] += int(r[11])
    if bm != mn:
        fail("bymode sidecar does not sum to the main file")

    # ---- report, then write ONLY if clean ----
    print("--- statewide reconciliation (precinct rows vs summary.txt) ---")
    for d, name, g, exp, ok in recon:
        print(f"CD{d} {name:<22} precincts={g:>8,}  published={exp:>8,}  "
              f"{'OK' if ok else 'DIFF'}")
    print("\n--- county reconciliation (vs the four county summary PDFs) ---")
    for (fips, d, name), g, exp, ok in cty_report:
        print(f"{fips} CD{d} {name:<22} precincts={g:>8,}  "
              f"published={exp:>8,}  {'OK' if ok else 'DIFF'}")
    zeros = sorted(p for p in precincts
                   if not any(cand.get(k, 0) for k in cand if k[0] == p)
                   and not und[(p, precincts[p])] and not ovr[(p, precincts[p])])
    print(f"\nprecincts={len(precincts)} counties={len({r[3] for r in main_rows})} "
          f"districts={len({r[6] for r in main_rows})} rows={len(main_rows)} "
          f"bymode_rows={len(bymode_rows)} "
          f"total_votes={sum(int(r[11]) for r in main_rows):,}")
    print(f"omitted non-geographic units (asserted all-zero): "
          f"{', '.join(NONGEOGRAPHIC)}")
    print(f"zero-vote precincts (real, see docstring): {len(zeros)} "
          f"{zeros if zeros else ''}")
    print("note: summary.txt 'Counted Precincts' "
          f"{pub[1]['counted_precinct_splits']} of "
          f"{pub[1]['total_precinct_splits']} (CD1) and "
          f"{pub[2]['counted_precinct_splits']} of "
          f"{pub[2]['total_precinct_splits']} (CD2) counts SPLITS, not "
          "precincts -- every precinct's mail split reported. See note 2.")

    if PROBLEMS:
        print(f"\nREFUSING TO WRITE -- {len(PROBLEMS)} problem(s):",
              file=sys.stderr)
        for p in PROBLEMS:
            print(f"  ! {p}", file=sys.stderr)
        sys.exit(1)

    for path, cols, data in ((out_csv, COLS, main_rows),
                             (out_bymode, COLS + ["mode"], bymode_rows)):
        tmp = path + ".part"
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(cols)
            w.writerows(data)
        os.replace(tmp, path)
        print(f"wrote {path}")
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
