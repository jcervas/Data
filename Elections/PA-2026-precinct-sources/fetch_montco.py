#!/usr/bin/env python3
"""Precinct results from Montgomery County's GIS open-data drop.

The cleanest source in this folder and the largest single county added to it.
Montgomery publishes one file:

    https://gis.montcopa.org/opendata/GE2026/results.json

and it is already in the shape everything here wants -- one record per
precinct per candidate, with the three-way split:

    precinct | contest | candidate | party | registered_voters
             | ballots_cast | total_votes | election_day | mail_in | provisional

428 precincts, 24 contests, 3,634 records, no parsing. It also carries a
`contests` block of county-wide totals, so the file checks itself: every
contest's candidate totals are summed from the precincts and held against it,
and the governor figures then reconcile to the state's published Montgomery
totals to the vote, splits included.

**Why this county looked impossible and was not.** `pa_2026_precinct_sources.csv`
had Montgomery filed as a county that posts a county-wide summary PDF under a
name that reads like a precinct report -- one of the five standing traps. That
was true of the results page. It says nothing about the GIS department, which
publishes the same election on a different hostname entirely, under
`/opendata/`, with no link from the elections pages the crawler followed. The
lesson is the same one Berks taught: the county's *results* page is not the
only place a county puts results, and a county's GIS site is worth a look on
its own.

Two things to know about the data:

**Provisional is zero throughout.** The county's own export has
`provisional: 0` in every record, and the state's Montgomery figures agree, so
this is the county's reporting at this stage of the canvass rather than a
column dropped here. The wide file will show Montgomery's provisional as zero
for that reason.

**`results_exported_utc` is the snapshot, not the fetch time.** The file
records when the county exported it, which is what belongs in `snapshot`; a
re-fetch that returns the same export is not new data and is not written.

**Three precincts are split across two districts and share one name.** Horsham
4-1, Lower Merion 11-3 and Upper Dublin 2-1 each appear twice per contest,
once per portion, because the precinct is divided between two congressional
districts -- Horsham 4-1's two halves vote in the 1st and the 4th, and each
half carries its own registration (615 and 500). The county still calls the
county 428 precincts, so the portions are halves of one precinct rather than
separate ones, and the votes are summed under the single name. Turnout has to
be summed the same way: taking one portion's registration, which is the
obvious thing to do when a figure merely repeats, drops 2,788 registered
voters and 1,766 ballots and leaves county-wide ballots cast only 714 above
the governor vote -- too tight to be credible, where summing the portions
gives a 2,480-ballot undervote gap that is.

    python3 fetch_montco.py
    python3 fetch_montco.py --rebuild    # re-read the saved snapshot, no network
    python3 fetch_montco.py --force      # re-write even if unchanged
"""
import glob
import gzip
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
COUNTY = "Montgomery"
URL = "https://gis.montcopa.org/opendata/GE2026/results.json"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
# The county's own labels for the three vote methods, mapped to the labels
# build.canon_votetype already understands.
SPLIT = [("election_day", "Election Day"), ("mail_in", "Mail"),
         ("provisional", "Provisional")]


def context():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def download():
    req = urllib.request.Request(URL, headers={
        "User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=180, context=context()) as r:
        return r.read()


def saved():
    paths = sorted(glob.glob(os.path.join(SNAP, f"{COUNTY}_*_opendata.json.gz")),
                   key=os.path.getmtime)
    return paths[-1] if paths else None


def to_rows(doc, county=COUNTY):
    """The open-data records -> long rows + turnout rows.

    One record carries the total and the three parts, so each record becomes
    up to three rows -- one per vote method with a non-zero count. A method
    that is zero everywhere (provisional, here) writes nothing rather than
    3,634 zeros, and the wide file shows it as zero either way.
    """
    stamp = doc.get("meta", {}).get("results_exported_utc", "")
    rows, warns = [], []
    # precinct -> {(registered, ballots_cast)}. A split precinct contributes
    # one pair per portion and they are added together; a figure that merely
    # repeats across a portion's records collapses into the same pair.
    portions = {}
    seen = {}
    for rec in doc.get("precinct_results", []):
        precinct = (rec.get("precinct") or "").strip()
        contest = (rec.get("contest") or "").strip()
        choice = (rec.get("candidate") or "").strip()
        if not precinct or not contest or not choice:
            continue
        parts = {k: int(rec.get(k) or 0) for k, _ in SPLIT}
        total = int(rec.get("total_votes") or 0)
        if sum(parts.values()) != total:
            warns.append(f"{precinct} / {contest} / {choice}: total {total} "
                         f"!= {' + '.join(str(parts[k]) for k, _ in SPLIT)}")
        for key, label in SPLIT:
            if parts[key]:
                rows.append({
                    "county": county, "precinct": precinct,
                    "contest": contest, "contest_key": "",
                    "choice": choice, "party": (rec.get("party") or "").strip(),
                    "vote_type": label, "votes": parts[key],
                    "snapshot": stamp})
        reg = int(rec.get("registered_voters") or 0)
        cast = int(rec.get("ballots_cast") or 0)
        if reg or cast:
            portions.setdefault(precinct, set()).add((reg, cast))
        seen[(precinct, contest, choice)] = \
            seen.get((precinct, contest, choice), 0) + 1

    # How many portions a precinct has can be counted two ways: the number of
    # distinct registration pairs, and how many times one contest's candidate
    # repeats under the name. They should agree. Where they do not, two
    # portions have coincidentally identical registration (so the pairs
    # undercount them) and the registration total below is too low -- rare
    # enough not to guess at, common enough to say out loud.
    turn = []
    for precinct, pairs in sorted(portions.items()):
        dupes = max((n for (p, _, _), n in seen.items() if p == precinct),
                    default=1)
        if dupes != len(pairs):
            warns.append(f"{precinct}: {len(pairs)} registration pair(s) but a "
                         f"contest repeats {dupes}x -- portions may share a "
                         f"registration figure, so turnout is understated")
        reg = sum(a for a, _ in pairs)
        cast = sum(b for _, b in pairs)
        turn.append({
            "county": county, "precinct": precinct, "registered": reg,
            "ballots_cast": cast,
            "turnout_pct": f"{cast / reg * 100:.2f}" if reg else "",
            "snapshot": stamp})
    return rows, turn, stamp, warns


def check(rows, doc):
    """Hold the precinct rows against the file's own county-wide totals.

    -> (contests checked, [(what, published, summed)]).
    """
    got = {}
    for r in rows:
        got[(r["contest"], r["choice"])] = \
            got.get((r["contest"], r["choice"]), 0) + r["votes"]
    checked, bad = 0, []
    for c in doc.get("contests", []):
        contest = (c.get("contest") or "").strip()
        for cand in c.get("candidates", []):
            name = (cand.get("candidate") or "").strip()
            want = int(cand.get("total_votes") or 0)
            mine = got.get((contest, name), 0)
            checked += 1
            if mine != want:
                bad.append((f"{contest} / {name}", want, mine))
    return checked, bad


def main():
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)

    if rebuild:
        path = saved()
        if not path:
            sys.exit("no saved snapshot to rebuild from")
        with gzip.open(path, "rb") as f:
            raw = f.read()
        note = "saved"
    else:
        try:
            raw = download()
        except Exception as exc:
            sys.exit(f"{COUNTY}: {type(exc).__name__} on download -- {exc}")
        digest = hashlib.sha256(raw).hexdigest()[:12]
        path = os.path.join(SNAP, f"{COUNTY}_{digest}_opendata.json.gz")
        fresh = not os.path.exists(path)
        if fresh or force:
            with gzip.open(path, "wb") as f:
                f.write(raw)
        note = "NEW" if fresh else "unchanged"

    doc = json.loads(raw)
    rows, turn, stamp, warns = to_rows(doc)
    checked, bad = check(rows, doc)

    meta = doc.get("meta", {})
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    precincts = len({r["precinct"] for r in rows})
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{COUNTY:<14} {note:<9} json {precincts:>5} precincts "
          f"{gov:>8,} governor  {checked:>4} totals ok  {stamp}{flag}")
    print(f"   {meta.get('precincts_reporting')} of "
          f"{meta.get('precincts_total')} precincts reporting, "
          f"status {meta.get('status')!r}, {len(rows):,} rows, "
          f"{len(turn)} with turnout")
    for w in warns[:5]:
        print("    warn", w)
    for k, a, b in bad[:5]:
        print(f"    mismatch {k}: file says {a:,}, precincts sum to {b:,}")

    if not rows:
        sys.exit("no rows parsed")
    build.write_csv(os.path.join(build.LONG, f"montco_{COUNTY}.csv"),
                    build.LONG_COLS, rows)
    if turn:
        build.write_csv(os.path.join(build.TURN, f"montco_{COUNTY}.csv"),
                        build.TURN_COLS, turn)

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}
    state[COUNTY] = {
        "source": URL, "parser": "montco_opendata", "snapshot": stamp,
        "precincts": precincts, "rows": len(rows),
        "contests_checked": checked, "mismatches": len(bad),
        "warnings": len(warns),
        "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    build.main()


if __name__ == "__main__":
    main()
