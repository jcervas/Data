#!/usr/bin/env python3
"""Parse _raw/NJ/ into NJ_2026_house_precinct.csv. Asserts, then writes.

Run:  python3 -I NJ_build.py [--raw DIR] [--out CSV] [--report]

Input  : _raw/NJ/clarity_json/<slug>.ALL.json, <slug>.summary.json
         _raw/NJ/cands.txt                 (Division's certified candidate list)
         _raw/NJ/NJ_fetch_manifest.json    (eids, versions, retrieval stamp)
Output : NJ_2026_house_precinct.csv

NOTHING IS WRITTEN UNLESS EVERY CHECK PASSES. The only control available is
each county's own json/en/summary.json county totals: New Jersey has NO
statewide district totals until the county clerks transmit to the Secretary of
State (Nov 23) and the Board of State Canvassers certifies (Dec 3), so a
statewide cross-check is impossible today and this file does not claim one.
Once NJ_fetch.py reports the Division's templated 2026 files live, add a
statewide assertion here -- but note they are MUNICIPALITY-level, so they
reconcile district totals, not precincts.

STRUCTURE OF json/ALL.json. A dict with one "Contests" list whose elements are
PRECINCTS, not contests:
    A = precinct name               (verbatim; this is the provenance string)
    C = list of contest keys        (join to K in summary.json)
    V = list of vote vectors, one per key in C, each aligned POSITIONALLY to
        that contest's CH (choices) and P (parties) arrays in summary.json
    T = per-contest ballot totals   (unused here)
The element with A == "-1" is the COUNTY-TOTAL AGGREGATE and is excluded;
including it double counts the whole county.

WHY CANDIDATE AND PARTY COME FROM THE DIVISION'S CERTIFIED LIST. The 15
counties spell the same person 15 ways -- 'Jeff VAN DREW', 'JEFF VAN DREW',
'REP Jeff Van Drew' -- so SCHEMA's "be consistent within a state" is only
achievable against one authority. The Division's official candidate list is
that authority, and it is a measurement, not a normalization choice. party_raw
keeps each county's verbatim code because the counties disagree with each other
and with the Division: Somerset labels both Andres Jinete and Winston Jordan
'IND', while the Division certifies Jinete as Green Party and Jordan under the
slogan 'GET MONEY OUT'.

FIVE ASSERTIONS THAT EACH CAUGHT A REAL BUG. Keep all five.

 1. BIG-WRITEIN GUARD. Burlington prints 'Herbert Conaway, Jr.' where the
    Division certifies 'HERB CONAWAY'. Exact-name matching filed the CD3
    Democratic incumbent's 103,682 votes as write-ins and made McGuire appear
    to beat Conaway, while every total still reconciled, because the votes
    were present -- just under the wrong label. Any WRITEIN line over 1,000
    votes is treated as a matcher failure, not data.
 2. PARTY-CODE GUARD. Any unmatched choice whose party_raw is DEM or REP is a
    matcher failure. This catches the same class of bug independently of vote
    size.
 3. NO SURNAME-ONLY MATCHING. Surname-only matched the joke write-in 'Not A.
    Norcross' to the certified DONALD NORCROSS in Burlington CD1 and would
    have double counted him -- the SCHEMA trap that a join fitting the data
    perfectly is still an inference. Matching is exact-name, then
    (surname, first-initial), and stops there. Surname+initial already covers
    the real variance; the looser rule bought nothing and cost correctness.
 4. ONE-CHOICE-PER-CANDIDATE. No certified candidate may be matched by two
    choices in one contest. This is what caught assertion 3's regression.
 5. NO FUSION. No candidate may carry more than one party line. NJ has no
    fusion voting (unlike NY), so this must hold; if NJ ever adopts it, emit
    one row per precinct x candidate x party line and never sum them.

WRITE-IN AGGREGATE vs BREAKDOWN (SCHEMA rule 1). Cumberland publishes a
'Write-In' aggregate of 6 AND an itemized breakdown of 5 named write-ins
summing to exactly 6. Emitting both double counts. The aggregate is dropped and
the breakdown kept, and only when they reconcile exactly; if they ever
disagree the script keeps both and fails, because that means one of them is
not what it looks like. Burlington publishes only itemized write-ins (24 names
in CD1, 55 in CD3, including 'Personal Choice', which is NJ's own label for a
generic write-in) with no aggregate, which is why Burlington alone is more than
half the rows.

DISTRICT ASSIGNMENT IS A MEASUREMENT. The CD number is read out of the county's
own contest title where the county prints it (30 of 32 contests). Cape May and
Cumberland print no CD number, so their CD comes from the Division candidate
list's own district headers, which state that each lies wholly within CD2.
Every contest is additionally required to match at least one certified
candidate for the CD assigned, so a mis-parsed title fails rather than
mislabeling rows.

NOT IN THIS FILE, deliberately: ALL.json exposes candidate choices only.
detailxml.zip carries explicit Overvotes/Undervotes vote types and mode splits
(Early Voting / Election Day / Mail-In / Provisional / Overseas / Emergency)
for the counties that generate a detail report. They are omitted so all
counties are measured identically and every contest reconciles; capture them in
a later pass and write the _bymode sidecar then.

MERCER is excluded: every precinct value in both ALL.json and detailxml.zip is
the literal string 'protected', including per-choice totals. Nothing in
electionsettings.json flags it. County totals must NOT be substituted.
"""
import collections
import csv
import json
import os
import re
import sys

STATE, STATE_FIPS = "NJ", "34"
CLARITY = "https://results.enr.clarityelections.com"

FIPS = {
    "Atlantic": "34001", "Bergen": "34003", "Burlington": "34005",
    "Camden": "34007", "Cape May": "34009", "Cumberland": "34011",
    "Essex": "34013", "Gloucester": "34015", "Hudson": "34017",
    "Hunterdon": "34019", "Mercer": "34021", "Middlesex": "34023",
    "Monmouth": "34025", "Morris": "34027", "Ocean": "34029",
    "Passaic": "34031", "Salem": "34033", "Somerset": "34035",
    "Sussex": "34037", "Union": "34039", "Warren": "34041",
}
ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
       "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
       "eleventh": 11, "twelfth": 12}
PMAP = {"Democratic": "DEM", "Republican": "REP", "Green Party": "GRN",
        "Green": "GRN", "Libertarian": "LIB", "Constitution": "CON"}

# The Division's own 'Candidate Totals for Party' table for 2026 US House.
# If the roster parse stops matching this, the PDF's layout changed.
EXPECT_ROSTER = {"n": 35, "DEM": 12, "REP": 11, "GRN": 2, "IND": 10}

# Contests are titled 15 different ways across the counties. Somerset's are
# 'U.S. Representative 7th' / '12th' -- no 'House' and no 'Congress' token at
# all -- which is why a matcher keyed on those two words finds nothing there.
HOUSE = re.compile(r"house of rep|house of reps|representative|congress|\bcd ?\d",
                   re.I)
NOTHOUSE = re.compile(r"senat|assembly|freeholder|surrogate|sheriff|clerk", re.I)
WRITEIN_LABEL = re.compile(
    r"write[-\s]?in([-\s]?vote[s]?|[-\s]?total[s]?)?\Z", re.I)

FAILURES = []


def fail(msg):
    FAILURES.append(msg)


def norm(s):
    s = (s or "").upper().replace("’", "'").replace("‘", "'")
    s = re.sub(r"\b(JR|SR|II|III|IV)\b\.?", "", s)
    return re.sub(r"[^A-Z]", "", s)


def namekey(s):
    """(surname, first-initial). Survives 'HERB CONAWAY' vs
    'Herbert Conaway, Jr.'. Deliberately NOT surname-only -- see docstring."""
    s = (s or "").upper().replace("’", "'").replace("‘", "'")
    s = re.sub(r"\b(JR|SR|II|III|IV)\b\.?", " ", s)
    toks = [t for t in re.split(r"[^A-Z']+", s) if t and len(t) > 1]
    return (toks[-1], toks[0][0]) if toks else None


# ------------------------------------------------------- certified candidates
def load_certified(path):
    """{cd: [{name, party}]}, {county: {cds}} from the Division's list."""
    cd, roster, counties = None, {}, {}
    for ln in open(path, encoding="utf-8", errors="replace"):
        s = " ".join(ln.split())
        # The trailing 'Candidate Totals for Party' table is all-caps slogan
        # rows that otherwise parse as candidate names.
        if s.startswith("Candidate Totals for Party"):
            break
        m = re.match(r"(\w+) Congressional District:(.*)", s)
        if m and m.group(1).lower() in ORD:
            cd = ORD[m.group(1).lower()]
            roster.setdefault(cd, [])
            for cnm in re.findall(
                    r"([A-Z][A-Z ]+?)(?: \(part\))?(?= -|\s+Counties)",
                    m.group(2)):
                counties.setdefault(cnm.strip().title(), set()).add(cd)
            continue
        if not cd:
            continue
        parts = [p.strip() for p in re.split(r"\s{2,}", ln.rstrip()) if p.strip()]
        if (len(parts) >= 2
                and re.fullmatch(r"[A-Z][A-Z.,'\- ]{3,40}\*?", parts[0])
                and re.match(r"^(P\.?O\.?|\d)", parts[1])):
            party = "IND"
            for k, v in PMAP.items():
                if re.search(rf"\b{re.escape(k)}\b", ln):
                    party = v
                    break
            roster[cd].append({"name": parts[0].rstrip(" *").strip(),
                               "party": party})
    return roster, counties


def classify(choice, cd, roster):
    """(candidate, party, matched). Certified -> the Division's name/party."""
    c = choice.strip()
    if WRITEIN_LABEL.match(c):
        return c, "WRITEIN", False
    bare = re.sub(r"^[A-Z][A-Z0-9\-]{1,3}\s+", "", c)
    cands = roster.get(cd, [])
    for cand in cands:
        if norm(cand["name"]) in (norm(bare), norm(c)):
            return cand["name"], cand["party"], True
    keys = {}
    for cand in cands:
        keys.setdefault(namekey(cand["name"]), []).append(cand)
    for probe in (bare, c):
        k = namekey(probe)
        if k and len(keys.get(k, [])) == 1:
            cand = keys[k][0]
            return cand["name"], cand["party"], True
    # ASSERTION 3: no surname-only tier. It matched 'Not A. Norcross' to
    # certified DONALD NORCROSS and would have double counted him.
    return c, "WRITEIN", False


def contest_cd(title, county, county_cds):
    """CD from the county's own title; else the county's single CD."""
    t = title.lower()
    for pat in (r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\bcd ?(\d{1,2})\b"):
        m = re.search(pat, t)
        if m:
            return int(m.group(1)), "title"
    for w, n in ORD.items():
        if re.search(rf"\b{w}\b", t):
            return n, "title"
    cds = county_cds.get(county, set())
    if len(cds) == 1:
        return next(iter(cds)), "division-list: county wholly in one CD"
    return None, "unresolved"


# --------------------------------------------------------------------- main
def main():
    here = os.path.dirname(os.path.abspath(__file__))
    raw = os.path.join(here, "_raw", "NJ")
    out = os.path.join(here, f"{STATE}_2026_house_precinct.csv")
    if "--raw" in sys.argv:
        raw = os.path.abspath(sys.argv[sys.argv.index("--raw") + 1])
    if "--out" in sys.argv:
        out = os.path.abspath(sys.argv[sys.argv.index("--out") + 1])
    show = "--report" in sys.argv
    # _raw/NJ/LATEST -> snapshots/<stamp> (NJ_fetch.py since 2026-11-26); the
    # November 7 pull is the flat layout with no LATEST and still builds.
    if os.path.exists(os.path.join(raw, "LATEST")):
        raw = os.path.join(raw, open(os.path.join(raw, "LATEST")).read().strip())
        print(f"raw set: {raw}")

    man_path = os.path.join(raw, "NJ_fetch_manifest.json")
    if not os.path.exists(man_path):
        sys.exit(f"NJ_build: no manifest at {man_path} -- run NJ_fetch.py first")
    man = json.load(open(man_path))
    retrieved = man["retrieved"]

    roster, county_cds = load_certified(os.path.join(raw, "cands.txt"))
    counts = collections.Counter(c["party"] for v in roster.values() for c in v)
    n = sum(len(v) for v in roster.values())
    print(f"certified roster: {n} candidates, {dict(counts)}")
    if n != EXPECT_ROSTER["n"]:
        fail(f"certified roster has {n} candidates, expected "
             f"{EXPECT_ROSTER['n']} -- the Division PDF's layout changed")
    for p, k in EXPECT_ROSTER.items():
        if p != "n" and counts.get(p, 0) != k:
            fail(f"certified roster has {counts.get(p, 0)} {p}, expected {k}")

    rows, lines = [], []
    used, protected, skipped = [], [], []

    for county in sorted(man["counties"]):
        rec = man["counties"][county]
        if rec.get("host") != "clarity":
            skipped.append((county, rec.get("reason", "not on Clarity")))
            continue
        slug = rec.get("slug")
        if rec.get("protected"):
            protected.append(county)
            continue
        if rec.get("error"):
            skipped.append((county, rec["error"]))
            continue
        cdir = os.path.join(raw, "clarity_json")
        fa = os.path.join(cdir, f"{slug}.ALL.json")
        fs = os.path.join(cdir, f"{slug}.summary.json")
        if not (os.path.exists(fa) and os.path.exists(fs)):
            skipped.append((county, "ALL.json/summary.json not in _raw"))
            continue

        allj = json.load(open(fa))
        summ = json.load(open(fs))
        src = (f"{CLARITY}/NJ/{slug}/{rec['eid']}/{rec['version']}"
               f"/json/ALL.json")

        elems = (allj.get("Contests") if isinstance(allj, dict) else allj) or []
        # Exclude A == "-1": it is the county-total aggregate.
        pv = {}
        n_agg = 0
        for e in elems:
            if not isinstance(e, dict):
                continue
            if str(e.get("A")) == "-1":
                n_agg += 1
                continue
            for k, vl in zip(e.get("C") or [], e.get("V") or []):
                if isinstance(vl, list):
                    pv.setdefault(k, {})[e.get("A")] = vl
        if n_agg != 1:
            fail(f"{county}: expected exactly 1 A==-1 county aggregate, "
                 f"found {n_agg}")

        house = [x for x in summ
                 if HOUSE.search(f"{x.get('C','')} {x.get('CAT','')}")
                 and not NOTHOUSE.search(str(x.get("C", "")))]
        if not house:
            fail(f"{county}: no US House contest found in summary.json")
            continue

        for x in house:
            K, title = x["K"], str(x.get("C", ""))
            CH, P, CV = x["CH"], x["P"], x["V"]
            cd, how = contest_cd(title, county, county_cds)
            if cd is None:
                fail(f"{county}: could not resolve a CD for {title!r}")
                continue

            mapped, wi_agg = [], None
            for i, ch in enumerate(CH):
                praw = P[i] if i < len(P) else ""
                cand, party, matched = classify(ch, cd, roster)
                if party == "WRITEIN" and WRITEIN_LABEL.match(ch.strip()):
                    wi_agg = i
                mapped.append((ch, cand, party, praw, matched))

            if not any(m[4] for m in mapped):
                fail(f"{county} CD{cd}: no certified candidate matched in "
                     f"{title!r} -- the CD assignment is wrong")

            # ASSERTION 1: a real candidate the Division spells differently
            # becomes a write-in silently. No genuine write-in line draws
            # thousands of votes.
            for i, (ch, _c, party, praw, matched) in enumerate(mapped):
                if party == "WRITEIN" and not matched and CV[i] > 1000:
                    fail(f"{county} CD{cd}: choice {ch!r} has {CV[i]:,} votes "
                         f"but matched no certified candidate -- name-match "
                         f"failure (cf. 'Herbert Conaway, Jr.' vs "
                         f"'HERB CONAWAY')")
                # ASSERTION 2
                if not matched and praw in ("DEM", "REP"):
                    fail(f"{county} CD{cd}: choice {ch!r} is party_raw={praw!r} "
                         f"but matched no certified candidate")
            # ASSERTION 4
            for nm, k in collections.Counter(
                    m[1] for m in mapped if m[4]).items():
                if k > 1:
                    fail(f"{county} CD{cd}: certified {nm!r} matched by {k} "
                         f"choices -- would double count")

            # SCHEMA rule 1: aggregate + breakdown must not both be emitted.
            drop = set()
            if wi_agg is not None and wi_agg < len(CH) - 1:
                tail = sum(CV[wi_agg + 1:])
                if tail == CV[wi_agg]:
                    drop.add(wi_agg)
                    lines.append(f"{county} CD{cd}: dropped write-in aggregate "
                                 f"{CV[wi_agg]} == sum of "
                                 f"{len(CH)-wi_agg-1} itemized write-ins")
                else:
                    fail(f"{county} CD{cd}: write-in aggregate {CV[wi_agg]} != "
                         f"itemized {tail}; one of them is not what it looks "
                         f"like -- inspect before trusting either")

            per = pv.get(K)
            if per is None:
                fail(f"{county} CD{cd}: contest key {K!r} absent from ALL.json")
                continue

            tally = [0] * len(CH)
            for pname, vl in sorted(per.items()):
                if len(vl) != len(CH):
                    fail(f"{county} CD{cd}: precinct {pname!r} has {len(vl)} "
                         f"values for {len(CH)} choices")
                    continue
                for i, v in enumerate(vl):
                    if not isinstance(v, int):
                        fail(f"{county} CD{cd}: precinct {pname!r} value "
                             f"{v!r} is not an integer")
                        continue
                    tally[i] += v
                    if i in drop:
                        continue
                    ch, cand, party, praw, _m = mapped[i]
                    rows.append({
                        "state": STATE, "state_fips": STATE_FIPS,
                        "county": county, "county_fips": FIPS[county],
                        "precinct": pname, "precinct_id": "NA",
                        "district": cd, "office": "US House",
                        "candidate": cand, "party": party,
                        "party_raw": praw if praw else "NA",
                        "votes": v, "source_url": src,
                        "retrieved": retrieved})

            # THE reconciliation: precinct sums vs this county's own totals.
            bad = [(CH[i], tally[i], CV[i]) for i in range(len(CH))
                   if tally[i] != CV[i]]
            if bad:
                fail(f"{county} CD{cd}: {len(bad)} choice(s) do not reconcile "
                     f"against summary.json: " + "; ".join(
                         f"{c!r} precincts={g} summary={w}"
                         for c, g, w in bad[:4]))
            lines.append(f"{county:<11} CD{cd:<3} n_prec={len(per):<5} "
                         f"sum={sum(tally):<9} summary={sum(CV):<9} "
                         f"[{how}] {'OK' if not bad else 'MISMATCH'}")
        used.append(county)

    # ASSERTION 5: no fusion in NJ.
    bycand = collections.defaultdict(set)
    for r in rows:
        bycand[r["candidate"]].add(r["party"])
    for cand, ps in bycand.items():
        if len(ps) > 1:
            fail(f"{cand!r} carries {len(ps)} party lines {sorted(ps)} -- NJ "
                 f"has no fusion voting; if that changed, emit one row per "
                 f"precinct x candidate x party line and never sum them")

    if not rows:
        fail("no rows produced")

    if show:
        print("\n".join(lines))

    if FAILURES:
        print(f"\nNJ_build: FAILED -- {len(FAILURES)} problem(s), "
              f"NOTHING WRITTEN:", file=sys.stderr)
        for f in FAILURES:
            print(f"  ! {f}", file=sys.stderr)
        return 1

    cols = ["state", "state_fips", "county", "county_fips", "precinct",
            "precinct_id", "district", "office", "candidate", "party",
            "party_raw", "votes", "source_url", "retrieved"]
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    prec = {(r["county_fips"], r["precinct"]) for r in rows}
    cds = sorted({int(r["district"]) for r in rows})
    print(f"\nwrote {out}")
    print(f"  rows={len(rows):,}  precincts={len(prec):,}  "
          f"counties={len(used)}  CDs={len(cds)}  "
          f"votes={sum(int(r['votes']) for r in rows):,}")
    print(f"  all county x CD contests reconcile against their own "
          f"summary.json totals")
    print(f"  counties in ({len(used)}): {', '.join(used)}")
    if protected:
        print(f"  EXCLUDED, precinct values suppressed ('protected'): "
              f"{', '.join(protected)}")
    for c, why in skipped:
        print(f"  out: {c:<12} {why}")
    print("  NJ has no statewide district totals until ~Nov 23; this file is "
          "not claimed to reconcile to one")
    return 0


if __name__ == "__main__":
    sys.exit(main())
