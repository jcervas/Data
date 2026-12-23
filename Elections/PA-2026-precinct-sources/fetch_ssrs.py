#!/usr/bin/env python3
"""Precinct results from a county-run Microsoft Reporting Services report (Fulton).

Fulton runs its own election-night pipeline: a "Cumulative Results Report"
rendered by Microsoft Reporting Services 2019, one PDF per municipality plus a
county-wide one, linked from a page the county refreshes through the night:

    https://www.co.fulton.pa.us/elections-enr-2026b.php
        /files/elections/live-results/2026/General Election/<Municipality>.pdf
        /files/elections/live-results/2026/General Election/Cumulative Results.pdf

Fulton has 13 precincts and each municipality is exactly one of them, so each
file is a precinct report. Layout (pdftotext -layout):

    AYR TOWNSHIP                     722 of 1,432 registered voters = 50.42%
    GOVERNOR AND LIEUTENANT GOVERNOR - (Vote for the candidates of ONE Party)
    Choice                Party   Mail        Election Day Voting   Provisional   Total
    JOSH SHAPIRO AUSTIN DAVIS  DEM  36 43.37%   102 16.32%   0 0.00%   138 19.49%
    ...
    MATHEW S SWALEY (W)             0 0.00%     1 ...
    Cast Votes:   83 100.00%   625 100.00%   0 0.00%   708 100.00%
    Undervotes:    0              4              0         4
    Overvotes:     1              9              0        10

**This is the county's election-night print, and the county-wide file is newer.**
Each municipal PDF is stamped 11/3/2026 between 8:44 and 10:00 PM and was last
modified on the server on 11/4, while `Cumulative Results.pdf` is run 11/10 at
1:14 PM. The two disagree, and in the direction election-night-versus-canvass
always disagrees: summing the 13 municipal files gives Election Day exactly the
state's (Shapiro 757, Garrity 3,649, Krawchuk 63) but Mail 245 / 290 / 9 against
the state's 252 / 292 / 9 and Provisional 0 against 6 / 9 / 0 -- short 13
Shapiro and 11 Garrity. The county-wide Cumulative file equals the state's
Fulton total to the vote, so the gap is the canvass and not the parse. The
municipal URLs are stable, so a re-post lands at the same place and the next run
picks it up; the inventory marks Fulton `behind the canvass`, as it does Centre,
Mifflin and McKean.

The page lists a file per municipality and only as results arrive; the file list
is read off the page on every run rather than kept in `ssrs_sources.json`.

Every contest is held against its own "Cast Votes" row, method by method.

    python3 fetch_ssrs.py
    python3 fetch_ssrs.py --rebuild    # re-parse saved snapshots, no network
    python3 fetch_ssrs.py --force
"""
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
SOURCES = os.path.join(HERE, "ssrs_sources.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/140.0.0.0 Safari/537.36"

METHODS = ["Mail", "Election Day", "Provisional"]
RUN_TIME = re.compile(r"Run Time\s+(\d{1,2}:\d{2}\s*[AP]M)", re.I)
RUN_DATE = re.compile(r"Run Date\s+(\d{1,2}/\d{1,2}/\d{4})", re.I)
REG = re.compile(r"^(.+?)\s{2,}([\d,]+) of ([\d,]+) registered voters\s*=\s*"
                 r"([\d.]+)%", re.I)
CONTEST = re.compile(r"^(.+?)\s+-\s+\(Vote for[^)]*\)\s*$", re.I)
PAIR = r"([\d,]+)\s+[\d.]+%"
FOUR = re.compile(rf"{PAIR}\s+{PAIR}\s+{PAIR}\s+{PAIR}\s*$")
CAST = re.compile(r"^\s*Cast Votes:")
SKIP = re.compile(r"^\s*(Undervotes:|Overvotes:|Choice\s+Party|Page \d+)", re.I)


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def sources():
    with open(SOURCES) as f:
        return json.load(f)["sources"]


def to_text(pdf_bytes):
    exe = shutil.which("pdftotext")
    if not exe:
        sys.exit("need pdftotext (brew install poppler)")
    out = subprocess.run([exe, "-layout", "-enc", "UTF-8", "-", "-"],
                         input=pdf_bytes, capture_output=True, timeout=120)
    return out.stdout.decode("utf-8", "replace")


def ints(m):
    return [int(x.replace(",", "")) for x in m.groups()]


def parse_file(text, county):
    """-> (rows, turnout row, stamp, [warnings], contests checked, [bad])."""
    rows, warns, bad, checked = [], [], [], 0
    d, t = RUN_DATE.search(text), RUN_TIME.search(text)
    stamp = " ".join(x for x in (d.group(1) if d else "",
                                 t.group(1) if t else "") if x)
    precinct, turn = None, None
    contest, got = None, []

    for line in text.split("\n"):
        if not line.strip():
            continue
        m = REG.match(line)
        if m and precinct is None:
            precinct = m.group(1).strip()
            turn = {"county": county, "precinct": precinct,
                    "registered": int(m.group(3).replace(",", "")),
                    "ballots_cast": int(m.group(2).replace(",", "")),
                    "turnout_pct": m.group(4), "snapshot": stamp}
            continue
        m = CONTEST.match(line)
        if m:
            contest, got = m.group(1).strip(), []
            continue
        if contest is None or SKIP.match(line):
            continue
        fm = FOUR.search(line)
        if not fm:
            continue
        v = ints(fm)
        if CAST.match(line):
            have = [sum(c[2][i] for c in got) for i in range(4)]
            checked += 1
            if have != v:
                bad.append((f"{precinct} / {contest}", v, have))
            continue
        head = line[:fm.start()].rstrip()
        parts = re.split(r"\s{2,}", head.strip())
        label = parts[0].strip()
        party = parts[1].strip() if len(parts) > 1 else ""
        got.append((label, party, v))
        for name, votes in zip(METHODS + ["Total"], v):
            if name == "Total":
                continue
            rows.append({"county": county, "precinct": precinct,
                         "contest": contest, "contest_key": "",
                         "choice": label, "party": party, "vote_type": name,
                         "votes": votes, "snapshot": stamp})
    if precinct is None or not rows:
        warns.append("no precinct or contests read")
    return rows, turn, stamp, warns, checked, bad


def saved(county):
    d = os.path.join(SNAP, f"{county}_ssrs")
    return sorted(glob.glob(os.path.join(d, "*.pdf.gz")), key=os.path.getmtime)


def one(county, entry, rebuild=False, force=False):
    out_dir = os.path.join(SNAP, f"{county}_ssrs")
    files = {}                           # file name -> bytes
    if rebuild:
        for p in saved(county):          # oldest first, newest wins
            with gzip.open(p, "rb") as f:
                files[os.path.basename(p).split("__")[0]] = f.read()
        if not files:
            print(f"{county:<14} no saved files")
            return None
        note = "saved"
    else:
        page = get(entry["page"]).decode("utf-8", "replace")
        hrefs = sorted(set(re.findall(
            r'href="([^"]*' + entry["path_contains"] + r'[^"]*\.pdf)"', page)))
        if not hrefs:
            print(f"{county:<14} page lists no result files yet")
            return None
        for h in hrefs:
            url = urllib.parse.urljoin(entry["page"],
                                       urllib.parse.quote(h, safe="/:"))
            b = get(url)
            if not b.startswith(b"%PDF"):
                print(f"{county:<14} {h} is not a PDF")
                return None
            files[os.path.basename(h)] = b
        os.makedirs(out_dir, exist_ok=True)
        have = {os.path.basename(p) for p in saved(county)}
        new = 0
        for n, b in files.items():
            name = f"{n}__{hashlib.sha256(b).hexdigest()[:12]}.pdf.gz"
            if name not in have or force:
                with gzip.open(os.path.join(out_dir, name), "wb") as f:
                    f.write(b)
                new += 1
        note = "NEW" if new else "unchanged"

    rows, turn, warns, bad, checked, stamps = [], [], [], [], 0, []
    for n, b in sorted(files.items()):
        if n.lower().startswith("cumulative"):
            continue                       # county-wide: not a precinct
        r, t, stamp, w, c, bd = parse_file(to_text(b), county)
        warns += [f"{n}: {x}" for x in w]
        bad += bd
        checked += c
        rows += r
        if t:
            turn.append(t)
        if stamp:
            stamps.append(stamp)
    seen = set()
    for r in rows:                       # one municipality, one file
        k = (r["precinct"], r["contest"], r["choice"], r["vote_type"])
        if k in seen:
            warns.append(f"{r['precinct']}: listed in two files")
            break
        seen.add(k)
    def when(x):
        return time.strptime(x, "%m/%d/%Y %I:%M %p")
    stamp = ""
    if stamps:
        lo, hi = min(stamps, key=when), max(stamps, key=when)
        stamp = lo if lo == hi else f"{lo} .. {hi}"
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    precincts = len({r["precinct"] for r in rows})
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{county:<14} {note:<9} ssrs {precincts:>5} precincts "
          f"{gov:>8,} governor  {checked:>4} totals ok  {stamp}{flag}")
    for w in warns[:3]:
        print("    warn", w)
    for k, a, b in bad[:3]:
        print(f"    mismatch {k}: stated {a}, parsed {b}")
    return note, rows, turn, stamp, warns, bad, checked, len(files)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)
    src = sources()
    if args:
        want = {a.lower() for a in args}
        src = {k: v for k, v in src.items() if k.lower() in want}
        if not src:
            sys.exit(f"not in {os.path.basename(SOURCES)}: {', '.join(args)}")
    done = 0
    for county, entry in sorted(src.items()):
        got = one(county, entry, rebuild, force)
        if not got:
            continue
        note, rows, turn, stamp, warns, bad, checked, nfiles = got
        if not rows:
            continue
        build.write_csv(os.path.join(build.LONG, f"ssrs_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"ssrs_{county}.csv"),
                            build.TURN_COLS, turn)
        state_path = os.path.join(SNAP, "state.json")
        try:                     # shared with the other fetchers: re-read first
            with open(state_path) as f:
                state = json.load(f)
        except Exception:
            state = {}
        state[county] = {
            "source": entry["page"], "parser": "ssrs", "snapshot": stamp,
            "files": nfiles, "precincts": len({r["precinct"] for r in rows}),
            "rows": len(rows), "contests_checked": checked,
            "mismatches": len(bad), "warnings": len(warns),
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        with open(state_path, "w") as f:
            json.dump(state, f, indent=1, sort_keys=True)
        done += 1
    if done:
        build.main()


if __name__ == "__main__":
    main()
