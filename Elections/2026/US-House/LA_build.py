#!/usr/bin/env python3
"""Build LA_2026_house_precinct.csv from a _raw/LA/<yyyyMMdd>/ pull.

Run:
    python3 -I LA_build.py _raw/LA/20261103 LA_2026_house_precinct.csv
    python3 -I LA_build.py _raw/LA/20261212 LA_2026_house_runoff_precinct.csv

Get the input with LA_fetch.py, which documents the endpoint. This script
reads everything it needs -- race ids, districts, the election date, the
retrieval timestamp, the published control totals -- out of the input
directory. Nothing about a particular election is hard-coded here.

WHAT THE SOURCE LOOKS LIKE, AND WHY THIS CODE IS SHAPED THIS WAY
---------------------------------------------------------------
* ByPrecinct_<raceId>.csv is WIDE: fixed columns Office, Parish, Ward,
  Precinct, then ONE COLUMN PER CANDIDATE, headed with the candidate's ballot
  name and party, e.g. `Steve Scalise (REP)`. The candidate set differs per
  race (4 candidates in CD1, 10 in CD6 on 2026-11-03), so every column
  decision is driven by the header, never by position. The file is melted to
  one row per precinct x candidate.

* `precinct` is the portal's own printed Ward/Precinct form -- the app's
  `sortPrecincts` splits a precinct label on "/" -- so Ward "03" + Precinct
  "K007A" is written "03/K007A". Both parts verbatim: zero padding, embedded
  spaces and hyphens are provenance ("00/001", "10/21D -2", "12/017 A").
  `precinct_id` is NA: the source publishes no code beyond that pair.

* 36% of Louisiana's House vote is reported ONLY at parish level, as rows
  whose Ward is `Early Voting` or `Provisional Votes` and whose Precinct is
  empty. Per SCHEMA.md rule 3 these are kept with `precinct` set to the
  source's own label and are NEVER allocated across precincts. The pooled
  share is computed and printed on every run; it is not silently absorbed.
  An unrecognized pooled label aborts the build rather than being guessed at.

* Parish names are the SoS's own spellings, which are not the Census's:
  `Lasalle` (Census `LaSalle`), `St. John The Baptist` (Census
  `St. John the Baptist`), `De Soto`. The name -> FIPS mapping is read from
  the Census file in _raw/LA/, not from literals in this file, joined
  case-insensitively, and asserted to cover 64 of 64 parishes.

* Candidate names keep Louisiana's ballot nicknames and suffixes verbatim --
  `"Clay" Higgins`, `Caleb "With a C" Walker`, `Troy A. Carter, Sr.`,
  `Larry Davis III` -- with only the trailing party parenthetical stripped,
  since party has its own column. Rewriting these to `Last, First` would be
  an inference about which token is the surname; SCHEMA.md allows the source
  string verbatim and that is what this is.

RECONCILIATION -- ASSERTED, NOT REPORTED
----------------------------------------
Nothing is written until the precinct rows reconcile. Louisiana publishes two
independent controls and both are checked, candidate by candidate and in
total, for every district:

  1. Votes_Multiparish.json -- the race-level totals the portal displays,
     with PrecinctsReporting and a per-candidate Outcome.
  2. ByParish_<raceId>.csv  -- the parish-level CSV export, a different file
     built by a different code path from the same canvass.

A mismatch raises SystemExit and no output file is touched. Numbers are never
adjusted to fit.

The per-candidate `Outcome` field is parsed and the races marked `Runoff` are
printed on every run, so a December runoff is triggered by the data rather
than remembered: Louisiana's majority-vote system puts all candidates of all
parties on the November ballot and sends any race without a 50%+1 winner to a
runoff, which is a separate election with its own date and its own race ids.
"""
import argparse
import collections
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

STATE, STATE_FIPS = "LA", "22"
OFFICE = "US House"
COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

ENDPOINT = ("https://voterportal.sos.la.gov/ElectionResults/ElectionResults"
            "/Data?blob=")

# Ward values that mean "this is a parish-level pool, not a precinct".
# Precinct is empty on these rows. Anything else with an empty Precinct is a
# label we have not seen and must not guess about.
POOLED_WARDS = {"Early Voting", "Provisional Votes"}

# Louisiana's own party codes, off the CSV header strings. NOPTY is the
# SoS code for a candidate with no party registration.
PARTY_NORM = {
    "REP": "REP", "DEM": "DEM", "LBT": "LIB", "NOPTY": "NPA",
    "GRN": "GRN", "IND": "IND", "OTH": "OTH", "NOPAR": "NPA",
}

CAND_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<party>[A-Z]+)\)$")


# ---------------------------------------------------------------- inputs ----

def load_manifest(indir):
    path = os.path.join(indir, "fetch_manifest.json")
    if not os.path.exists(path):
        raise SystemExit(
            "no fetch_manifest.json in %s -- run LA_fetch.py for this "
            "election date first. The manifest carries the race ids, the "
            "blob folder and the retrieval timestamp." % indir)
    with open(path, encoding="utf-8") as fh:
        m = json.load(fh)
    for k in ("blob_folder", "retrieved", "races", "election_date"):
        if not m.get(k):
            raise SystemExit("fetch_manifest.json is missing %r" % k)
    return m


def parish_fips(path):
    """SoS parish name (casefolded) -> 5-digit FIPS, from the Census file."""
    if not os.path.exists(path):
        raise SystemExit(
            "no parish FIPS file at %s -- LA_fetch.py writes it. The mapping "
            "is deliberately data, not literals in this script." % path)
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) > 4 and p[0] == "LA":
                name = p[4].removesuffix(" Parish")
                out[name.casefold()] = p[1] + p[2]
    if len(out) != 64:
        raise SystemExit("expected 64 Louisiana parishes in %s, got %d"
                         % (path, len(out)))
    return out


def parse_candidates(header):
    """Wide header -> [(name, party, party_raw)], driven by the header only."""
    fixed = [c.strip() for c in header[:4]]
    if fixed != ["Office", "Parish", "Ward", "Precinct"]:
        raise SystemExit(
            "unexpected fixed columns %r; the export's shape changed, so "
            "melting it positionally would be wrong" % (fixed,))
    cands = []
    for col in header[4:]:
        col = col.strip()
        if not col:
            continue
        m = CAND_RE.match(col)
        if not m:
            raise SystemExit(
                "candidate column %r does not end in a (PARTY) parenthetical; "
                "refusing to guess the party" % col)
        praw = m.group("party")
        if praw not in PARTY_NORM:
            raise SystemExit(
                "unknown Louisiana party code %r in column %r -- add it to "
                "PARTY_NORM deliberately rather than defaulting it" % (praw, col))
        cands.append((m.group("name").strip(), PARTY_NORM[praw], praw))
    if not cands:
        raise SystemExit("no candidate columns found in %r" % (header,))
    return cands


def to_int(v):
    v = (v or "").strip().replace(",", "")
    return int(v) if v else 0


# ------------------------------------------------------------------ build ----

def build(indir, manifest, fips):
    rows, pooled_votes, total_votes = [], 0, 0
    named_precincts, pooled_labels, parishes = set(), set(), set()
    retrieved = manifest["retrieved"]

    for race in sorted(manifest["races"], key=lambda r: r["district"]):
        rid, dist = str(race["race_id"]), int(race["district"])
        path = os.path.join(indir, "ByPrecinct_%s.csv" % rid)
        if not os.path.exists(path):
            raise SystemExit("missing %s" % path)
        src = ENDPOINT + race["by_precinct_blob"]
        with open(path, newline="", encoding="utf-8-sig") as fh:
            grid = list(csv.reader(fh))
        cands = parse_candidates(grid[0])

        for r in grid[1:]:
            if not any(c.strip() for c in r):
                continue
            parish, ward, pct = r[1].strip(), r[2].strip(), r[3].strip()
            key = parish.casefold()
            if key not in fips:
                raise SystemExit(
                    "parish %r in %s has no Census FIPS. The SoS spelling and "
                    "the Census spelling differ for several parishes; this one "
                    "is new." % (parish, os.path.basename(path)))
            parishes.add(parish)

            if pct == "":
                # parish-level pool: keep the source's own label, never allocate
                if ward not in POOLED_WARDS:
                    raise SystemExit(
                        "row with an empty Precinct and unrecognized Ward %r "
                        "in %s -- this is either a new pooled category or a "
                        "malformed row. Decide what it is; do not let it "
                        "default into a precinct." % (ward, os.path.basename(path)))
                label = ward
                pooled_labels.add(ward)
            else:
                label = "%s/%s" % (ward, pct)   # the portal's printed form
                named_precincts.add((parish, label, dist))

            vals = r[4:4 + len(cands)]
            if len(vals) != len(cands):
                raise SystemExit(
                    "row has %d vote cells for %d candidates in %s: %r"
                    % (len(vals), len(cands), os.path.basename(path), r))
            for (name, party, praw), v in zip(cands, vals):
                n = to_int(v)
                total_votes += n
                if pct == "":
                    pooled_votes += n
                rows.append({
                    "state": STATE, "state_fips": STATE_FIPS,
                    "county": parish, "county_fips": fips[key],
                    "precinct": label, "precinct_id": "NA",
                    "district": str(dist), "office": OFFICE,
                    "candidate": name, "party": party, "party_raw": praw,
                    "votes": str(n), "source_url": src,
                    "retrieved": retrieved,
                })

    if len(parishes) != 64:
        raise SystemExit("expected all 64 parishes, saw %d: %s"
                         % (len(parishes), sorted(parishes)))
    stats = {
        "total_votes": total_votes,
        "pooled_votes": pooled_votes,
        "pooled_share": (pooled_votes / total_votes) if total_votes else 0.0,
        "pooled_labels": sorted(pooled_labels),
        "n_named_precincts": len(named_precincts),
        "n_parishes": len(parishes),
    }
    return rows, stats


# ----------------------------------------------------------- reconciling ----

def control_published(indir, manifest):
    """Control 1: race-level totals + Outcome, from Votes_Multiparish.json."""
    with open(os.path.join(indir, "RacesCandidates_Multiparish.json"),
              encoding="utf-8") as fh:
        meta = json.load(fh)["Races"]["Race"]
    with open(os.path.join(indir, "Votes_Multiparish.json"),
              encoding="utf-8") as fh:
        vm = json.load(fh)["Races"]
    meta = {str(r["ID"]): r for r in (meta if isinstance(meta, list) else [meta])}
    vm = {str(r["ID"]): r for r in (vm["Race"] if isinstance(vm["Race"], list)
                                    else [vm["Race"]])}

    totals, outcomes, reporting = {}, {}, {}
    for race in manifest["races"]:
        rid, dist = str(race["race_id"]), int(race["district"])
        if rid not in vm or rid not in meta:
            raise SystemExit("race %s absent from the Multiparish control "
                             "files" % rid)
        desc = {str(c["ID"]): strip_party(c["Desc"])
                for c in as_list(meta[rid]["Choice"])}
        for c in as_list(vm[rid]["Choice"]):
            name = desc[str(c["ID"])]
            totals[(dist, name)] = int(c["VoteTotal"])
            outcomes[(dist, name)] = c.get("Outcome")
        reporting[dist] = (vm[rid].get("PrecinctsReporting"),
                           vm[rid].get("PrecinctsExpected"),
                           vm[rid].get("NumAbsenteeReporting"),
                           vm[rid].get("NumAbsenteeExpected"),
                           meta[rid].get("CanHaveRunoff"))
    return totals, outcomes, reporting


def control_parish(indir, manifest):
    """Control 2: the independent ByParish_<raceId>.csv export."""
    totals = collections.defaultdict(int)
    for race in manifest["races"]:
        rid, dist = str(race["race_id"]), int(race["district"])
        path = os.path.join(indir, "ByParish_%s.csv" % rid)
        if not os.path.exists(path):
            raise SystemExit("missing control file %s" % path)
        with open(path, newline="", encoding="utf-8-sig") as fh:
            grid = list(csv.reader(fh))
        fixed = [c.strip() for c in grid[0][:2]]
        if fixed != ["Office", "Parish"]:
            raise SystemExit("unexpected ByParish columns %r" % (fixed,))
        names = [strip_party(c) for c in grid[0][2:] if c.strip()]
        for r in grid[1:]:
            if not any(c.strip() for c in r):
                continue
            for name, v in zip(names, r[2:2 + len(names)]):
                totals[(dist, name)] += to_int(v)
    return dict(totals)


def as_list(x):
    return x if isinstance(x, list) else [x]


def strip_party(desc):
    """`Steve Scalise (REP)` -> `Steve Scalise`; nicknames/suffixes verbatim."""
    m = CAND_RE.match((desc or "").strip())
    return m.group("name").strip() if m else (desc or "").strip()


def reconcile(rows, indir, manifest):
    built = collections.defaultdict(int)
    for r in rows:
        built[(int(r["district"]), r["candidate"])] += int(r["votes"])
    published, outcomes, reporting = control_published(indir, manifest)
    parish = control_parish(indir, manifest)

    ok = True
    runoffs = []
    districts = sorted({d for d, _ in published})
    for d in districts:
        keys = sorted((k for k in published if k[0] == d),
                      key=lambda k: -published[k])
        tb = sum(built[k] for k in keys)
        tp = sum(published[k] for k in keys)
        tq = sum(parish.get(k, 0) for k in keys)
        pr, pe, ar, ae, canrun = reporting[d]
        print("\n=== CD%d   precincts %s/%s   absentee parishes %s/%s   "
              "CanHaveRunoff=%s" % (d, pr, pe, ar, ae, canrun))
        agree = (tb == tp == tq)
        ok &= agree
        print("    district total: built %d | published %d | parish-export %d"
              "   %s" % (tb, tp, tq, "MATCH" if agree else "*** MISMATCH ***"))
        for k in keys:
            b, p, q = built[k], published[k], parish.get(k, 0)
            good = (b == p == q)
            ok &= good
            print("      %-36s built %7d  published %7d  parish %7d  %-8s "
                  "%5.2f%%%s" % (k[1], b, p, q, outcomes.get(k) or "-",
                                 100.0 * p / tp if tp else 0.0,
                                 "" if good else "   <<< MISMATCH"))
            if (outcomes.get(k) or "").lower() == "runoff":
                runoffs.append((d, k[1], p, 100.0 * p / tp if tp else 0.0))
        extra = {k for k in built if k[0] == d} - set(keys)
        if extra:
            ok = False
            print("      *** candidates in the precinct rows but not in the "
                  "control: %r" % sorted(n for _, n in extra))
        missing = {k for k in keys if k not in built}
        if missing:
            ok = False
            print("      *** candidates in the control but not in the "
                  "precinct rows: %r" % sorted(n for _, n in missing))
    return ok, runoffs, districts


# ------------------------------------------------------------------- main ----

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("indir", help="a _raw/LA/<yyyyMMdd> directory")
    ap.add_argument("outfile", help="CSV to write")
    ap.add_argument("--fips", default=None,
                    help="Census parish file (default "
                         "<indir>/../national_county2020_LA.txt)")
    args = ap.parse_args()

    indir = os.path.abspath(args.indir)
    manifest = load_manifest(indir)
    fpath = args.fips or os.path.join(os.path.dirname(indir),
                                      "national_county2020_LA.txt")
    fips = parish_fips(fpath)

    print("election %s  blob folder %s/  retrieved %s  official=%s"
          % (manifest["election_date"], manifest["blob_folder"],
             manifest["retrieved"], manifest.get("official")))
    print("races: " + ", ".join("CD%d=%s" % (r["district"], r["race_id"])
                                for r in sorted(manifest["races"],
                                                key=lambda r: r["district"])))

    rows, stats = build(indir, manifest, fips)
    ok, runoffs, districts = reconcile(rows, indir, manifest)

    print("\n%d parishes, %d named precincts, %d rows, %d votes"
          % (stats["n_parishes"], stats["n_named_precincts"], len(rows),
             stats["total_votes"]))
    print("parish-level-only (pooled) vote: %d of %d = %.4f  via %s"
          % (stats["pooled_votes"], stats["total_votes"],
             stats["pooled_share"], ", ".join(stats["pooled_labels"])))
    print("  (kept verbatim under those labels per SCHEMA.md rule 3; "
          "never allocated to precincts)")

    if not ok:
        raise SystemExit(
            "\nRECONCILIATION FAILED -- %s was NOT written. The precinct rows "
            "do not match Louisiana's published district totals. Do not "
            "adjust numbers to fit: find out why." % args.outfile)
    print("\nRECONCILES: all %d districts match both controls "
          "(Votes_Multiparish and the ByParish export), candidate by "
          "candidate." % len(districts))

    with open(args.outfile, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("wrote %d rows to %s" % (len(rows), args.outfile))

    if runoffs:
        print("\n*** RUNOFF PENDING in %d race(s) -- no candidate reached "
              "50%%+1. Re-run LA_fetch.py / LA_build.py for the runoff "
              "election date (its race ids will differ):"
              % len({d for d, _, _, _ in runoffs}))
        for d, name, v, pctv in sorted(runoffs):
            print("      CD%d  %-34s %7d  %5.2f%%" % (d, name, v, pctv))
    else:
        print("\nNo race is marked Runoff: every district has an outright "
              "winner.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
