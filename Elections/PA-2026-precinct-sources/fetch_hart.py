#!/usr/bin/env python3
"""Precinct results from Hart's "Precinct Summary Report", one PDF per precinct.

Union County posts its November 3, 2026 returns as 26 one-page PDFs, one per
precinct, embedded in a Google Site as Google Drive iframes:

    https://sites.google.com/unionco.org/unioncoelections/election-information/
        election-results-by-precinct
        -> drive.google.com/file/d/<id>/preview        (26 of them)
        -> drive.google.com/uc?id=<id>&export=download (the PDF itself)

The report is Hart's JasperReports "REPORT_PRECINCT_SUMMARY", which neither
`electionware_pdf.py` nor `sovc_pdf.py` reads:

    Precinct Summary Report
    GENERAL ELECTION                       Date: 11/10/2026
    UNION COUNTY, PENNSYLVANIA
    NOVEMBER 3, 2026                       Time: 2:18:24 PM EST
    Election Day
    EAST BUFFALO 3
                                           Page 1/ 1
    Registered Voters 1,505 - Total Ballots 836 : 55.55%

    GOVERNOR
    Vote For 1
    Total Votes                      833
     JOSH SHAPIRO (DEM)              535     64.23%
     STACY GARRITY (REP)             295     35.41%
     KEN KRAWCHUK (LIB)                3      0.36%
     Write-in                          0         0%

Three things worth knowing.

**The "Election Day" subtitle is a report parameter, not a filter.** Every file
is subtitled "Election Day" and there are no vote-method columns, so on its face
this is election-day-only and the county could not be added. It is not: the 26
files sum to Shapiro 6,949 / Garrity 7,166 / Krawchuk 167, which is the state's
*total* for Union (election day alone is 4,787 / 6,466 / 145). The precinct
totals already include mail and provisional ballots; the report simply does not
break them out. So the split is "none" -- the same honest treatment Bucks and
Greene get -- and every row is written with an empty vote type, which becomes
"all" downstream. `python3 state_counties.py --check` is what proves it, and it
should be re-run whenever the county re-posts.

**Nothing on the site separates the files from a later re-post except the
stamp.** Each PDF carries its own "Date:/Time:" stamp and the Drive id is
stable across a re-upload only if the county replaces the file in place, so
snapshots are keyed by Drive id *and* content digest, and `--rebuild` keeps the
newest snapshot per id. The page is re-read on every run for its list of ids,
so a precinct added or re-linked is picked up without editing the sources file.

**Each file checks itself.** "Total Votes" is printed per contest, and every
contest's choices (write-in included) are held against it. Registration and
ballots cast come off the "Registered Voters ... Total Ballots ..." line and
become turnout.

    python3 fetch_hart.py
    python3 fetch_hart.py Union
    python3 fetch_hart.py --rebuild    # re-parse saved snapshots, no network
    python3 fetch_hart.py --force      # re-snapshot even if unchanged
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
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
SOURCES = os.path.join(HERE, "hart_sources.json")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")

DRIVE_ID = re.compile(r"drive\.google\.com/file/d/([\w-]{20,})/")
DOWNLOAD = "https://drive.google.com/uc?id={id}&export=download"

TITLE = re.compile(r"^\s*Precinct Summary Report\s*$", re.I)
STAMP = re.compile(r"Date:\s*(\d{1,2}/\d{1,2}/\d{4})")
CLOCK = re.compile(r"Time:\s*(\d{1,2}:\d{2}(?::\d{2})?\s*[AP]M)", re.I)
TURNOUT = re.compile(r"Registered Voters\s+([\d,]+)\s*-\s*Total Ballots\s+"
                     r"([\d,]+)\s*:\s*([\d.]+)%", re.I)
VOTE_FOR = re.compile(r"^\s*Vote For\s+(\d+)\b", re.I)
TOTAL_VOTES = re.compile(r"^\s*Total Votes\s+([\d,]+)\s*$", re.I)
# "JOSH SHAPIRO (DEM)   535   64.23%"  /  "Write-in   0   0%"
CHOICE = re.compile(r"^\s*(.+?)\s{2,}([\d,]+)\s+[\d.]+%\s*$")
PARTY = re.compile(r"^(.*?)\s*\(([A-Za-z]{2,5})\)\s*$")
NOISE = re.compile(r"^\s*(Page\s+\d+\s*/\s*\d+|Unofficial|Official)\s*$", re.I)


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "*/*"})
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


def parse_file(text, county):
    """One precinct's PDF -> (long rows, turnout row or None, stamp,
    subtitle, [warnings], contests checked, [mismatches])."""
    rows, warns, bad, checked = [], [], [], 0
    lines = [l for l in text.replace("\f", "\n").split("\n") if l.strip()]
    if not lines or not TITLE.match(lines[0]) or len(lines) < 6:
        return rows, None, "", "", ["not a Hart Precinct Summary Report"], 0, []
    d = STAMP.search(lines[1])
    t = CLOCK.search(lines[3])
    stamp = " ".join(x for x in (d.group(1) if d else "",
                                 t.group(1) if t else "") if x)
    subtitle = lines[4].strip()
    precinct = lines[5].strip()

    turn = None
    for line in lines:
        m = TURNOUT.search(line)
        if m:
            turn = {"county": county, "precinct": precinct,
                    "registered": m.group(1).replace(",", ""),
                    "ballots_cast": m.group(2).replace(",", ""),
                    "turnout_pct": m.group(3), "snapshot": stamp}
            break

    # A contest is its heading, then "Vote For n", then "Total Votes", then the
    # choices. The heading is the last line before "Vote For" that is not noise.
    contest, want, got, prev = None, None, 0, ""

    def close():
        nonlocal checked
        if contest and want is not None:
            checked += 1
            if got != want:
                bad.append((f"{precinct} / {contest}", want, got))

    for line in lines[6:]:
        if NOISE.match(line) or TURNOUT.search(line):
            continue
        if VOTE_FOR.match(line):
            close()
            contest, want, got = prev.strip(), None, 0
            continue
        m = TOTAL_VOTES.match(line)
        if m and contest:
            want = int(m.group(1).replace(",", ""))
            continue
        m = CHOICE.match(line)
        if m and contest and want is not None:
            label, votes = m.group(1).strip(), int(m.group(2).replace(",", ""))
            pm = PARTY.match(label)
            party, choice = (pm.group(2).upper(), pm.group(1)) if pm else ("", label)
            rows.append({"county": county, "precinct": precinct,
                         "contest": contest, "contest_key": "",
                         "choice": choice, "party": party,
                         # no vote-method columns exist; "" becomes "all"
                         "vote_type": "", "votes": votes, "snapshot": stamp})
            got += votes
            continue
        prev = line
    close()
    if not rows:
        warns.append(f"{precinct}: no contests read")
    return rows, turn, stamp, subtitle, warns, checked, bad


def saved(county):
    d = os.path.join(SNAP, f"{county}_hart")
    return sorted(glob.glob(os.path.join(d, "*.pdf.gz")), key=os.path.getmtime)


def one(county, entry, rebuild=False, force=False):
    page_url = entry["page"]
    out_dir = os.path.join(SNAP, f"{county}_hart")
    files = {}                                   # drive id -> pdf bytes
    note = "saved"
    if rebuild:
        for p in saved(county):                  # oldest first, newest wins
            with gzip.open(p, "rb") as f:
                files[os.path.basename(p).split("_")[0]] = f.read()
        if not files:
            print(f"{county:<14} no saved files")
            return None
    else:
        page = get(page_url).decode("utf-8", "replace")
        ids = list(dict.fromkeys(DRIVE_ID.findall(page)))
        if not ids:
            print(f"{county:<14} page lists no Drive files -- layout changed?")
            return None
        for i in ids:
            try:
                files[i] = get(DOWNLOAD.format(id=i))
            except Exception as exc:
                print(f"{county:<14} {type(exc).__name__} on {i}")
                return None
            if not files[i].startswith(b"%PDF"):
                print(f"{county:<14} {i} is not a PDF (sharing changed?)")
                return None
        os.makedirs(out_dir, exist_ok=True)
        have = {os.path.basename(p) for p in saved(county)}
        new = 0
        for i, b in files.items():
            name = f"{i}_{hashlib.sha256(b).hexdigest()[:12]}.pdf.gz"
            if name not in have or force:
                with gzip.open(os.path.join(out_dir, name), "wb") as f:
                    f.write(b)
                new += 1
        note = "NEW" if new else "unchanged"

    rows, turn, warns, bad, checked = [], [], [], [], 0
    stamps, subtitles, by_precinct = [], set(), {}
    for i, b in sorted(files.items()):
        r, t, stamp, sub, w, n, bd = parse_file(to_text(b), county)
        warns += w
        bad += bd
        checked += n
        if not r:
            continue
        p = r[0]["precinct"]
        if p in by_precinct:
            # Two files claim one precinct: believe the later stamp.
            warns.append(f"{p}: two files ({by_precinct[p][0]} and {i})")
            if stamp_key(stamp) < stamp_key(by_precinct[p][1]):
                continue
        by_precinct[p] = (i, stamp)
        rows = [x for x in rows if x["precinct"] != p] + r
        turn = [x for x in turn if x["precinct"] != p] + ([t] if t else [])
        stamps.append(stamp)
        subtitles.add(sub)
    stamp = max(stamps, key=stamp_key) if stamps else ""
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{county:<14} {note:<9} hart {len(by_precinct):>5} precincts "
          f"{gov:>8,} governor  {checked:>4} totals ok  {stamp}"
          f"  [{len(files)} files, subtitled {'/'.join(sorted(subtitles))}]{flag}")
    for w in warns[:4]:
        print("    warn", w)
    for k, a, b in bad[:4]:
        print(f"    mismatch {k}: report {a}, parsed {b}")
    return note, rows, turn, stamp, warns, bad, checked, len(files)


def stamp_key(stamp):
    """"11/10/2026 2:18:24 PM" -> something that sorts chronologically."""
    try:
        return time.strptime(stamp, "%m/%d/%Y %I:%M:%S %p")
    except ValueError:
        try:
            return time.strptime(stamp, "%m/%d/%Y %I:%M %p")
        except ValueError:
            return time.gmtime(0)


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

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}

    done = 0
    for county, entry in sorted(src.items()):
        got = one(county, entry, rebuild, force)
        if not got:
            continue
        note, rows, turn, stamp, warns, bad, checked, nfiles = got
        if not rows:
            continue
        build.write_csv(os.path.join(build.LONG, f"hart_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"hart_{county}.csv"),
                            build.TURN_COLS, turn)
        # state.json is shared with the other fetchers: re-read just before the
        # write so a county another fetcher recorded meanwhile is not lost.
        try:
            with open(state_path) as f:
                state = json.load(f)
        except Exception:
            pass
        state[county] = {
            "source": entry["page"], "parser": "hart", "snapshot": stamp,
            "files": nfiles, "precincts": len({r["precinct"] for r in rows}),
            "rows": len(rows), "contests_checked": checked,
            "mismatches": len(bad), "warnings": len(warns),
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        with open(state_path, "w") as f:
            json.dump(state, f, indent=1, sort_keys=True)
        done += 1
    if done:
        build.main()


if __name__ == "__main__":
    main()
