#!/usr/bin/env python3
"""Precinct results from the Live Voter Turnout ENR platform (Bucks).

Bucks runs `livevoterturnout.com`, and its election-night page is a single 4 MB
server-rendered document. The useful part is not the HTML: the page's own
download buttons call

    DownloadReport('contestbyprecinct', 'pdf')

which `LiveResultsScripts_v4.2.js` resolves to `../contestby{Precinct}_{id}`,
so the county's own export sits at a plain URL one directory up. Three things
come out of the same place:

    contestbyprecinct_{id}.pdf   precinct results -- what this parses
    summary_{id}.csv             county totals, with the vote-method split
    {client}_{id}.txt            GeoJSON of the precinct boundaries

and the index page carries a fourth, a `var precinctData` blob with each
precinct's registered voters, check-ins and turnout. So one county system gives
results, turnout and geography, and this fetcher takes all of it.

**Bucks publishes no vote-method split below the county.** The precinct PDF has
one "Total Votes" column and nothing else; the Absentee / Election Day /
Provisional columns exist only in `summary_{id}.csv`, county-wide. Rather than
invent a split, these rows carry the vote type "Total", which `build.py` keeps
out of the `_eday/_mail/_prov` columns and flags in the wide file's `split`
column. The county split is still worth having, so it is saved alongside as
`county_splits/Bucks.csv`.

The precinct PDF prints no totals row to check against, so the check here is
the summary CSV: every contest and candidate in it has to equal the sum of that
candidate's precinct rows. That covers every number in the file.

Usage:
    python3 fetch_lvt.py             # fetch, snapshot if changed, rebuild
    python3 fetch_lvt.py --rebuild   # re-parse the saved snapshot, no network
    python3 fetch_lvt.py --no-geo    # skip the 4.8 MB boundary download
"""
import csv
import glob
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import build
import electionware_pdf

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
GEO = os.path.join(HERE, "geo")
SPLITS = os.path.join(HERE, "county_splits")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")

SOURCES = {
    "Bucks": "https://www.livevoterturnout.com/ENR/buckspaenr/24/en/"
             "cyu3o_Index_24.html",
    # Lehigh runs the same platform. Its results page is linked from
    # www.lehighcounty.org, not the parked lehighcountypa.gov the crawler had.
    "Lehigh": "https://www.livevoterturnout.com/ENR/lehighpaenr/13/en/"
              "Index_13.html",
    # Northampton is the third. Its results page is linked only from
    # norcopa.gov -- the northamptoncounty.org the crawler had times out --
    # and unlike the other two it publishes no summary export, so there is
    # no county-wide figure here to check the precincts against.
    "Northampton": "https://www.livevoterturnout.com/ENR/northamptonpaenr/12/"
                   "en/Index_12.html",
    # Chester is the fourth, and the one that was filed as "county-wide only":
    # chesco.org/DocumentCenter holds a county summary, and the live precinct
    # report is on this platform, linked from /156/Voter-Services.
    "Chester": "https://www.livevoterturnout.com/ENR/chesterpaenr/4/en/"
               "Index_4.html",
}

STAMP = re.compile(r"^\s*(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}\s*(?:AM|PM)?)",
                   re.I | re.M)
FURNITURE = re.compile(r"^\s*(?:\d{1,2}/\d{1,2}/\d{4}.*Page \d+ of \d+"
                       r"|.*\(\d{2}/\d{2}/\d{4}\)\s*$"
                       r"|Summary Report Contest by \w+\s*$"
                       r"|(?:UN)?OFFICIAL RESULTS\s*$)", re.I)
HDR = re.compile(r"^\s+Candidate Name\s+Party\s+Total Votes", re.I)
# The Party column's own wording differs by county: Bucks abbreviates ("Dem"),
# Lehigh spells it out ("Democrat"). A party word not recognized here is read
# as part of the candidate's name, which left all of Lehigh's choices spelled
# "DEM Shapiro / Davis Democrat" and unable to join the summary export.
PARTYISH = re.compile(r"^(Dem(ocrat(ic)?)?|Rep(ublican)?|Lib(ertarian)?"
                      r"|Grn|Green|Ind(ependent)?|Nonpart(isan)?"
                      r"|Con(stitution)?|Oth(er)?|Fwd|Forward|Non)"
                      # Chester writes the column out in full --
                      # "Democratic Party", "Republican Party" -- where
                      # Bucks abbreviates and Lehigh spells the word
                      # alone. Unmatched, the party is read as the tail
                      # of the candidate name, which left all 230 of
                      # Chester's precincts carrying choices called
                      # "DEM Josh Shapiro and Austin Davis Democratic
                      # Party" and 22 of its contests unable to join the
                      # summary export that checks them.
                      r"(?:\s+Party)?$", re.I)


def canon_precinct(name):
    """One spelling of a precinct name across the three files.

    The PDF and the page disagree on one character: the export prints
    "Bensalem Twp Upper # 1" and the page's own JSON "Bensalem Twp Upper #1",
    which on its own left 37 of Bucks's 304 precincts unable to join their
    turnout or their boundary. Collapsing whitespace and closing up after a #
    settles it.
    """
    return re.sub(r"\s+", " ", (name or "")).replace("# ", "#").strip()


def get(url, timeout=240):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def discover(index_url):
    """Index page -> (base url, election id, turnout rows, geojson url).

    The election id and the boundary file are both named in the page, so
    neither has to be guessed or kept in a table that goes stale.
    """
    page = get(index_url).decode("utf-8", "replace")
    base = index_url.rsplit("/en/", 1)[0]
    m = re.search(r"electid=(\d+)", page) or re.search(r"_(\d+)\.html", index_url)
    eid = m.group(1)

    turnout = {}
    m = re.search(r"var precinctData = '(\{.*?\})';", page, re.S)
    if m:
        turnout = json.loads(m.group(1))

    geo = None
    m = re.search(r"getJSON\('(\.\./[^']+\.txt)'\)", page)
    if m:
        geo = urllib.parse.urljoin(base + "/en/", m.group(1))
    return base, eid, turnout, geo


def parse(text, county):
    """-> (long rows, turnout rows, snapshot, [warnings]).

    The precinct name and the contest name are both flush left; what tells
    them apart is that a contest has the "Candidate Name / Party / Total
    Votes" header under it.
    """
    rows, warns = [], []
    m = STAMP.search(text)
    stamp = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""

    lines = [l for l in text.replace("\f", "\n").split("\n")
             if l.strip() and not FURNITURE.match(l)]
    precinct = contest = None
    for i, line in enumerate(lines):
        if HDR.match(line):
            continue
        if not line.startswith(" "):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if HDR.match(nxt):
                contest = line.strip()
            else:
                precinct, contest = canon_precinct(line), None
                if county.lower() == line.strip().lower():
                    precinct = None       # the county name, in the page header
            continue
        if precinct is None or contest is None:
            continue

        cells = [t for _, _, t in electionware_pdf.runs(line)]
        if len(cells) < 2 or not re.fullmatch(r"[\d,]+", cells[-1]):
            warns.append(f"{precinct} / {contest}: cannot read {line.strip()[:50]}")
            continue
        votes = int(cells[-1].replace(",", ""))
        party = ""
        if len(cells) > 2 and PARTYISH.match(cells[-2]):
            party = cells[-2]
            cells = cells[:-2]
        else:
            cells = cells[:-1]
        rows.append({"county": county, "precinct": precinct,
                     "contest": contest, "contest_key": "",
                     "choice": " ".join(cells).strip(), "party": party,
                     # Bucks reports no split below the county; "Total" keeps
                     # these out of build.py's eday/mail/prov columns.
                     "vote_type": "Total", "votes": votes, "snapshot": stamp})
    return rows, [], stamp, warns


def check(rows, summary_csv):
    """Hold every contest and candidate against the county's summary export."""
    want = {}
    rdr = csv.reader(io.StringIO(summary_csv.lstrip("﻿")))
    cols = None
    for row in rdr:
        if not row:
            continue
        if row[0].strip() == "Contest Name":
            cols = {name.strip(): i for i, name in enumerate(row)}
            continue
        if cols is None or len(row) <= cols.get("Total Votes", 99):
            continue
        key = (row[cols["Contest Name"]].strip(),
               row[cols["Candidate Name"]].strip())
        try:
            want[key] = int(row[cols["Total Votes"]].replace(",", "") or 0)
        except ValueError:
            continue

    got = {}
    for r in rows:
        k = (r["contest"], r["choice"])
        got[k] = got.get(k, 0) + r["votes"]
    bad = [(k, want[k], got.get(k, 0)) for k in sorted(want)
           if want[k] != got.get(k, 0)]
    return len(want), bad


def write_geo(county, blob, precincts):
    """Save the boundaries, keyed on whichever property holds the name."""
    gj = json.loads(blob)
    feats = gj.get("features", [])
    best, hits = None, 0
    for key in (feats[0]["properties"] if feats else {}):
        n = sum(1 for f in feats
                if canon_precinct(str(f["properties"].get(key))) in precincts)
        if n > hits:
            best, hits = key, n
    out = []
    for f in feats:
        name = canon_precinct(str(f["properties"].get(best, ""))) if best else ""
        out.append({"type": "Feature", "properties": {"precinct": name},
                    "geometry": f["geometry"]})
    os.makedirs(GEO, exist_ok=True)
    path = os.path.join(GEO, f"{county}_precincts.geojson")
    with open(path, "w") as f:
        json.dump({"type": "FeatureCollection", "features": out}, f)
    return len(out), best, hits


def saved(county):
    paths = sorted(glob.glob(os.path.join(SNAP, f"{county}_*_lvt.pdf.gz")),
                   key=os.path.getmtime)
    return paths[-1] if paths else None


def one(county, index_url, rebuild=False, want_geo=True):
    if rebuild:
        path = saved(county)
        if not path:
            print(f"{county:<14} no saved snapshot")
            return None
        with gzip.open(path, "rb") as f:
            blob = f.read()
        side = os.path.join(SNAP, f"{county}_summary.csv")
        summary = open(side, encoding="utf-8", errors="replace").read() \
            if os.path.exists(side) else ""
        turnout, geo_url, note, stamp_src = {}, None, "saved", index_url
    else:
        base, eid, turnout, geo_url = discover(index_url)
        blob = get(f"{base}/contestbyprecinct_{eid}.pdf")
        if not blob.startswith(b"%PDF"):
            print(f"{county:<14} contestbyprecinct_{eid}.pdf is not a PDF")
            return None
        # Bucks and Lehigh publish summary_{eid}.csv, the county-wide export
        # check() holds the precinct rows against; Northampton serves the
        # precinct PDF and 404s that file. An empty summary means "nothing to
        # verify against", which check() is already called conditionally on.
        try:
            summary = get(f"{base}/summary_{eid}.csv").decode("utf-8", "replace")
        except urllib.error.HTTPError:
            summary = ""
        digest = hashlib.sha256(blob).hexdigest()[:12]
        path = os.path.join(SNAP, f"{county}_{digest}_lvt.pdf.gz")
        note = "NEW" if not os.path.exists(path) else "unchanged"
        if note == "NEW":
            with gzip.open(path, "wb") as f:
                f.write(blob)
        with open(os.path.join(SNAP, f"{county}_summary.csv"), "w") as f:
            f.write(summary)
        stamp_src = f"{base}/contestbyprecinct_{eid}.pdf"

    fd, raw = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        text = electionware_pdf.to_text(raw)
    finally:
        os.unlink(raw)

    rows, _, stamp, warns = parse(text, county)
    checked, bad = check(rows, summary) if summary else (0, [])
    precincts = {r["precinct"] for r in rows}
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{county:<14} {note:<9} lvt  {len(precincts):>5} precincts "
          f"{gov:>8,} governor  {checked:>4} county totals ok  {stamp}{flag}")
    for w in warns[:3]:
        print("    warn", w)
    for k, a, b in bad[:3]:
        print(f"    mismatch {k}: summary {a}, precincts {b}")

    turn = [{"county": county, "precinct": canon_precinct(name),
             "registered": v.get("VoterCount", ""),
             "ballots_cast": v.get("RegularCheckIns", ""),
             "turnout_pct": v.get("RegularTurnout", ""), "snapshot": stamp}
            for name, v in sorted(turnout.items())]

    if want_geo and not rebuild and geo_url:
        try:
            n, key, hits = write_geo(county, get(geo_url), precincts)
            print(f"{'':<14} geo       {n:>5} polygons keyed on '{key}', "
                  f"{hits} matched to a precinct")
        except Exception as exc:
            print(f"{'':<14} geo       {type(exc).__name__}: {exc}")

    return rows, turn, stamp, summary, checked, bad, warns, stamp_src


def main():
    rebuild = "--rebuild" in sys.argv
    want_geo = "--no-geo" not in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = {k: v for k, v in SOURCES.items()
           if not args or k.lower() in {a.lower() for a in args}}
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)
    os.makedirs(SPLITS, exist_ok=True)

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}

    done = 0
    for county, url in sorted(src.items()):
        got = one(county, url, rebuild, want_geo)
        if not got:
            continue
        rows, turn, stamp, summary, checked, bad, warns, stamp_src = got
        if not rows:
            continue
        build.write_csv(os.path.join(build.LONG, f"lvt_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"lvt_{county}.csv"),
                            build.TURN_COLS, turn)
        if summary:
            with open(os.path.join(SPLITS, f"{county}.csv"), "w") as f:
                f.write(summary)
        state[county] = {
            "source": stamp_src, "snapshot": stamp,
            "precincts": len({r["precinct"] for r in rows}),
            "rows": len(rows), "county_totals_checked": checked,
            "mismatches": len(bad), "warnings": len(warns),
            "vote_method_split": "county only",
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        done += 1

    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    if done:
        build.main()


if __name__ == "__main__":
    main()
