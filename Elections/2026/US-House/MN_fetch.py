#!/usr/bin/env python3
"""Re-pull Minnesota's precinct-level US House results into _raw/MN/.

Run:  python3 -I MN_fetch.py [YYYYMMDD]          # default 20261103
      python3 -I MN_fetch.py 20261103 --no-allraces

=============================================================================
THE ONE FACT THAT MAKES MINNESOTA SCRIPTABLE -- DO NOT LOSE IT
=============================================================================
`electionresults.sos.mn.gov` and `www.sos.mn.gov` sit behind a RADWARE BOT
MANAGER.  Both 302 curl AND WebFetch (and any non-browser client) to a
`validate.perfdrive.com` CAPTCHA page -- you get HTTP 200 with ~15 KB of
"Radware Captcha Page" HTML instead of the thing you asked for.  Checking the
status code will not save you; check the Content-Type and the body.

THE FILES HOST IS NOT PROTECTED.  Every downloadable text file lives at

    https://electionresultsfiles.sos.mn.gov/<YYYYMMDD>/<name>

and serves plain `text/plain` to any client, no cookies, no UA games.  That is
why this state scripts cleanly.  If a future run appears to "lose" Minnesota,
check whether someone pointed it at the bot-walled host by mistake.

The human-facing index that lists these files is
    https://electionresults.sos.mn.gov/Select/MediaFiles/Index?ersElectionId=201
(ersElectionId=201 = the Nov 3 2026 State General) and the layout document is
    https://electionresults.sos.mn.gov/Results/MediaFileLayout/Index?erselectionId=201
Both are behind the bot wall, so neither can be re-read from a script.  We do
NOT need them: the only id in the data path is the ELECTION DATE, which is this
script's argument.  The ersElectionId is recorded here for a human with a
browser and is used nowhere in the path.  (A readable copy of the layout, from
the identically-structured 2024 State General, is kept at
_raw/MN/LAYOUT_2024_state_general.txt.)
=============================================================================

Re-running after the State Canvassing Board certifies (third Tuesday after the
state general, Minn. Stat. 204C.33 subd. 3 -- 2026-11-24) needs no change: the
SoS replaces the files under the same date path.  MN_build.py reads its control
totals out of ushouse.txt / USHouseCty.txt, so it follows along automatically.
"""
import datetime
import os
import sys
import time
import shutil
import json
import hashlib
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "MN")

# NOT bot-walled.  See the header.
FILES_HOST = "https://electionresultsfiles.sos.mn.gov"

# Everything MN_build.py reads, plus the supporting tables worth keeping.
RESULT_FILES = [
    "ushousepct.txt",       # US House by precinct -- THE source file
    "ushouse.txt",          # control: published totals by congressional district
    "USHouseCty.txt",       # control: published totals by county x district
]
SUPPORT_FILES = [
    "PrctTbl.txt",          # county id; precinct id; PRINTED PRECINCT NAME; CD; ...
    "Cntytbl.txt",          # county id; county name; n precincts  (crosswalk leg A)
    "mcdtbl.txt",           # county id; county name; MCD FIPS; municipality (leg B)
    "pctstats.txt",         # per-precinct registration / ballots-cast statistics
    "cand.txt",             # candidate table
    "CandTbl.txt",          # candidate table with contact information
    "PartyTbl.txt",         # party abbreviation; party name; party id
]
# 28 MB: every federal, state and county race by precinct.  Already covers the
# other contests this project moves to next, so MN needs no new fetch for them.
LARGE_FILES = ["allracesbyprecinct.txt"]

# The county-code -> FIPS crosswalk is DERIVED in MN_build.py, two independent
# ways, from these two Census reference tables.  Pulled here so the build runs
# offline against _raw/MN/ alone.
CENSUS = {
    "national_county2020.txt":
        "https://www2.census.gov/geo/docs/reference/codes2020/"
        "national_county2020.txt",
    "national_cousub2020.txt":
        "https://www2.census.gov/geo/docs/reference/codes2020/"
        "national_cousub2020.txt",
}


HEADERS_SEEN = {}


def get(url, dest):
    time.sleep(1.0)                     # serial, >= 1 s between requests
    req = urllib.request.Request(url, headers={"Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=180) as r:
        ctype = r.headers.get("Content-Type", "")
        body = r.read()
        HEADERS_SEEN[os.path.basename(dest)] = {
            "status": r.status, "content_type": ctype, "bytes": len(body),
            "last_modified": r.headers.get("Last-Modified"),
            "etag": r.headers.get("ETag"),
            "sha256": hashlib.sha256(body).hexdigest()}
        print(f"  {r.status} {ctype} {len(body):,} B first={body[:1]!r}  {url}")
    if not body:
        raise SystemExit(f"{url}: 200 with an empty body")
    # A Radware interception returns 200 + text/html.  Fail loudly on it rather
    # than writing a CAPTCHA page over a good data file.
    if "text/plain" not in ctype:
        raise SystemExit(
            f"{url}\n  expected text/plain, got {ctype!r} ({len(body)} bytes).\n"
            f"  If the body says 'Radware Captcha Page' you are talking to a "
            f"bot-walled host -- the data lives on {FILES_HOST}.")
    if b"Radware" in body[:4000] or b"perfdrive" in body[:4000]:
        raise SystemExit(f"{url}\n  body looks like a Radware CAPTCHA page.")
    with open(dest, "wb") as fh:
        fh.write(body)
    return len(body)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    date = args[0] if args else "20261103"
    if len(date) != 8 or not date.isdigit():
        raise SystemExit(f"election date must be YYYYMMDD, got {date!r}")

    base = f"{FILES_HOST}/{date}/"
    os.makedirs(RAW, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    wanted = RESULT_FILES + SUPPORT_FILES
    if "--no-allraces" not in flags:
        wanted = wanted + LARGE_FILES

    # Keep the previous pull (added 2026-11-26; earlier runs overwrote in
    # place): copy it to _raw/MN/snapshots/<its RETRIEVED stamp>/ first.
    rt = os.path.join(RAW, "retrieved.txt")
    if os.path.exists(rt):
        old = dict(l.split("=", 1) for l in open(rt).read().split() if "=" in l)
        snap = os.path.join(RAW, "snapshots",
                            old.get("RETRIEVED", "unknown").replace("-", "").replace(":", ""))
        if not os.path.exists(snap):
            os.makedirs(snap)
            for name in wanted + ["retrieved.txt", "fetch_manifest.json"]:
                src = os.path.join(RAW, name)
                if os.path.exists(src):
                    shutil.copy2(src, snap)
            print(f"previous pull kept at {snap}")

    for name in wanted:
        n = get(base + name, os.path.join(RAW, name))
        print(f"{name:<26} {n:>10,} bytes")

    for name, url in CENSUS.items():
        n = get(url, os.path.join(RAW, name))
        print(f"{name:<26} {n:>10,} bytes   (Census reference)")

    # MN_build.py stamps every row's `retrieved` and `source_url` from this.
    with open(os.path.join(RAW, "retrieved.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"RETRIEVED={stamp}\nBASE_URL={base}\n")
    with open(os.path.join(RAW, "fetch_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"retrieved": stamp, "base_url": base, "files": HEADERS_SEEN},
                  fh, indent=1)
    print(f"\nretrieved.txt  RETRIEVED={stamp}  BASE_URL={base}")
    print("next: python3 -I MN_build.py _raw/MN MN_2026_house_precinct.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
