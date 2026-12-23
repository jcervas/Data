#!/usr/bin/env python3
"""Philadelphia division-level results.

Philadelphia is not on Clarity. `vote.phila.gov/results/` is a shell that
iframes `philadelphiaresults.azurewebsites.us`, and that app has a County
Exports page whose one button returns the whole county at division level --
every contest, every candidate, split into Election Day / Mail / Provisional:

    RaceName, PartyCode, CandidateName, PrecinctName, CurrentDateTime,
    VoteFor, CandidateVotes, CandidatePercentage, PrecinctsReporting,
    Election Day, Mail Votes, Provisional

The button is an ASP.NET postback, not a link, so getting the file means
reading the hidden form state and posting it back. Every field is written
Excel-style as ="value", which has to be unwrapped.

There is no version counter to poll the way Clarity has one, so this compares
the digest of the downloaded file against the last one and only keeps a new
snapshot when the bytes changed. `CurrentDateTime` in the file is the county's
own stamp for the run.

Usage:
    python3 fetch_philly.py            # fetch, snapshot if changed, rebuild
    python3 fetch_philly.py --rebuild  # re-parse the saved snapshot, no network
"""
import csv
import glob
import gzip
import hashlib
import html
import http.cookiejar
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
URL = "https://philadelphiaresults.azurewebsites.us/ResultsExport.aspx"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
COUNTY = "Philadelphia"
CELL = re.compile(r'^="?(.*?)"?$')


def unwrap(v):
    """='01-01' -> 01-01. The export writes every cell that way to stop Excel
    turning ward-division codes and percentages into numbers."""
    m = CELL.match((v or "").strip())
    return (m.group(1) if m else (v or "")).strip()


def download():
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    op.addheaders = [("User-Agent", UA)]
    page = op.open(URL, timeout=90).read().decode("utf-8", "replace")

    fields = {}
    for m in re.finditer(r'<input[^>]*type="hidden"[^>]*>', page, re.I):
        tag = m.group(0)
        n = re.search(r'name="([^"]+)"', tag)
        v = re.search(r'value="([^"]*)"', tag)
        if n:
            fields[n.group(1)] = html.unescape(v.group(1)) if v else ""
    button = re.search(r'name="([^"]*LinkButton\d+)"[^>]*value="Philadelphia"', page)
    if not button:
        sys.exit("export button not found -- the page changed")
    fields[button.group(1)] = COUNTY
    fields.setdefault("ctl00$txtQuickSearch", "")
    fields.setdefault("ctl00$ddlLanguages", "en-us")

    req = urllib.request.Request(
        URL, data=urllib.parse.urlencode(fields).encode(),
        headers={"User-Agent": UA, "Referer": URL,
                 "Content-Type": "application/x-www-form-urlencoded"})
    return op.open(req, timeout=240).read()


def saved():
    paths = sorted(glob.glob(os.path.join(SNAP, "Philadelphia_*_export.csv.gz")))
    return paths[-1] if paths else None


def parse(blob):
    text = blob.decode("utf-8-sig", "replace")
    rdr = csv.DictReader(io.StringIO(text))
    rows, stamp = [], ""
    for raw in rdr:
        r = {k: unwrap(v) for k, v in raw.items() if k}
        stamp = stamp or r.get("CurrentDateTime", "")
        contest = r.get("RaceName", "")
        choice = r.get("CandidateName", "")
        precinct = r.get("PrecinctName", "")
        if not contest or not precinct:
            continue
        # The export gives the three buckets as columns, and CandidateVotes as
        # their sum. Emitting the buckets keeps the schema the same as
        # Clarity's; the sum is checked below rather than stored twice.
        buckets = [("Election Day", r.get("Election Day")),
                   ("Mail", r.get("Mail Votes")),
                   ("Provisional", r.get("Provisional"))]
        for name, v in buckets:
            rows.append({
                "county": COUNTY, "precinct": precinct, "contest": contest,
                "contest_key": "", "choice": choice,
                "party": r.get("PartyCode", ""), "vote_type": name,
                "votes": int(v or 0), "snapshot": stamp,
            })
        total = sum(int(v or 0) for _, v in buckets)
        stated = int(r.get("CandidateVotes") or 0)
        if total != stated:
            print(f"  warn {precinct} {choice[:28]}: buckets {total} "
                  f"!= CandidateVotes {stated}")
    return rows, stamp


def main():
    rebuild = "--rebuild" in sys.argv
    os.makedirs(SNAP, exist_ok=True)

    if rebuild:
        path = saved()
        if not path:
            sys.exit("no saved Philadelphia snapshot")
        with gzip.open(path, "rb") as f:
            blob = f.read()
        note = "saved"
    else:
        blob = download()
        digest = hashlib.sha256(blob).hexdigest()[:12]
        path = os.path.join(SNAP, f"Philadelphia_{digest}_export.csv.gz")
        note = "unchanged" if os.path.exists(path) else "NEW"
        if note == "NEW":
            with gzip.open(path, "wb") as f:
                f.write(blob)

    rows, stamp = parse(blob)
    os.makedirs(build.LONG, exist_ok=True)
    build.write_csv(os.path.join(build.LONG, "philadelphia.csv"),
                    build.LONG_COLS, rows)

    divisions = len({r["precinct"] for r in rows})
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    print(f"{COUNTY:<14} {note:<9} {divisions:>5} divisions  "
          f"{gov:>8,} governor votes  {stamp}")

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}
    state[COUNTY] = {"source": URL, "snapshot": stamp, "divisions": divisions,
                     "rows": len(rows), "file": os.path.basename(path),
                     "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)

    build.main()


if __name__ == "__main__":
    main()
