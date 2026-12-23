#!/usr/bin/env python3
"""Re-pull Indiana's statewide precinct export and its district control feed.

Run:  python3 -I IN_fetch.py [--stamp YYYYMMDDTHHMMSSZ] [--raw DIR]

Writes a TIMESTAMPED SNAPSHOT SET into _raw/IN/ and never overwrites an earlier
one, because the path is stable but the file is not:

    AllOfficeResults_<stamp>.csv        the precinct export (~35 MB)
    district_totals_1005_<stamp>.json   OffCatC_1005_A.json, the published
                                        district summary used as the reconcile
                                        control by IN_build.py
    settings_<stamp>.json               carries Certified and VersionCode
    national_county2020.txt             Census county FIPS gazetteer (static;
                                        fetched once, then reused)

and appends one row per file to _raw/IN/IN_manifest.csv (stamp, url, bytes, the
server's Content-MD5 and Last-Modified, the locally computed md5, and the feed's
own WriteTime where it has one), plus a pointer at _raw/IN/IN_latest.json.

Between the Nov 6 and Nov 7 2026 snapshots CD 1 grew 201,396 -> 223,232 and
CD 2 183,220 -> 192,747 while CD 6-9 did not move, so snapshots must sit side by
side to be diffable. The Nov 16 clerk filings and the Nov 24 certification
(IC 3-12-5) both need a fresh snapshot and a diff against what we already have.

ACCESS: enr.indianavoters.in.gov 403s urllib's DEFAULT user agent. An explicit
browser UA is required and is set below -- this is the whole reason the first
pass used curl.

NOTHING IS HARD-CODED THAT CHANGES BETWEEN PULLS except the office category id
1005. That id is stable within an election and is verified, not assumed:
category 1051 is ALSO titled "US Representative" but is a stale 2020 PRIMARY
file (WriteTime 2020-07-23T18:04:22), so this script records every feed's
WriteTime and refuses a control file whose WriteTime predates the election.
IN_build.py re-checks the same thing.
"""
import argparse
import base64
import csv
import datetime
import hashlib
import json
import os
import sys
import urllib.error
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

ENR = "https://enr.indianavoters.in.gov/site"
PRECINCT_URL = f"{ENR}/download/AllOfficeResults.csv"
# OffCatC_<OFFICECATEGORYID>_A.json; the name pattern comes from the app's own
# Scripts/EnrAngular/Directives/enrOfficeSelection.js:
#   officeSummaryJsonFileName = "OffCatC_" + officeItem.OFFICECATEGORYID
# and the "_A" suffix is settings.json's VersionType, not the VersionCode.
OFFICE_CATEGORY_ID = "1005"
DISTRICT_TOTALS_URL = f"{ENR}/data/OffCatC_{OFFICE_CATEGORY_ID}_A.json"
SETTINGS_URL = f"{ENR}/data/settings.json"
CENSUS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
              "national_county2020.txt")

# Earliest WriteTime a 2026 general feed may carry. Rejects the 2020 primary
# file that category 1051 serves under the same office title.
ELECTION_DAY = "2026-11-03"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

MANIFEST_COLS = ["stamp", "name", "url", "bytes", "content_md5_header",
                 "last_modified_header", "local_md5_base64", "write_time",
                 "fetched_utc"]


def get(url):
    time.sleep(1.0)                     # serial, >= 1 s between requests
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            body = r.read()
            print(f"  {r.status} {r.headers.get('Content-Type')} {len(body):,} B "
                  f"first={body[:1]!r}  {url}")
            if not body:
                raise SystemExit(f"{url}: 200 with an empty body")
            return body, dict(r.headers)
    except urllib.error.HTTPError as e:
        raise SystemExit(
            f"{url}\n  HTTP {e.code} {e.reason}. If this is 403 on "
            f"enr.indianavoters.in.gov, the User-Agent header was lost -- the "
            f"host rejects urllib's default UA.") from None


def md5_b64(body):
    return base64.b64encode(hashlib.md5(body).digest()).decode()


def write_time_of(path):
    """The feed's own WriteTime, for the two ENR JSON files."""
    try:
        with open(path, encoding="utf-8-sig") as fh:
            d = json.load(fh)
        return (d.get("Root", d) or {}).get("WriteTime", "") or ""
    except Exception:
        return ""


def save(raw, stamp, name, url, rows):
    body, hdr = get(url)
    local = md5_b64(body)
    server = hdr.get("Content-MD5", "")
    if server and server != local:
        raise SystemExit(
            f"{name}: Content-MD5 mismatch -- server {server!r} vs local "
            f"{local!r}. The download was truncated or altered in transit; "
            f"nothing written.")
    path = os.path.join(raw, name)
    if os.path.exists(path):
        print(f"  {name}: already present, left as is")
    else:
        with open(path, "wb") as fh:
            fh.write(body)
        print(f"  {name}: {len(body):,} bytes"
              + (f", Content-MD5 verified" if server else ""))
    rows.append({
        "stamp": stamp, "name": name, "url": url, "bytes": str(len(body)),
        "content_md5_header": server,
        "last_modified_header": hdr.get("Last-Modified", ""),
        "local_md5_base64": local,
        "write_time": write_time_of(path),
        "fetched_utc": datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stamp", help="snapshot label; default is now, UTC")
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "IN"))
    a = ap.parse_args()

    stamp = a.stamp or datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw = a.raw
    os.makedirs(raw, exist_ok=True)
    print(f"snapshot {stamp} -> {raw}")

    rows = []
    prec = save(raw, stamp, f"AllOfficeResults_{stamp}.csv", PRECINCT_URL, rows)
    tot = save(raw, stamp, f"district_totals_{OFFICE_CATEGORY_ID}_{stamp}.json",
               DISTRICT_TOTALS_URL, rows)
    setf = save(raw, stamp, f"settings_{stamp}.json", SETTINGS_URL, rows)
    # static reference: fetch once, reuse across snapshots
    census = os.path.join(raw, "national_county2020.txt")
    if os.path.exists(census):
        print("  national_county2020.txt: already present, left as is")
    else:
        save(raw, stamp, "national_county2020.txt", CENSUS_URL, rows)

    # --- refuse a control feed that is not this election -------------------
    wt = write_time_of(tot)
    if not wt:
        raise SystemExit(f"{tot}: no WriteTime; cannot confirm its vintage")
    if wt[:10] < ELECTION_DAY:
        raise SystemExit(
            f"district control feed WriteTime {wt} predates election day "
            f"{ELECTION_DAY}. Office category {OFFICE_CATEGORY_ID} is serving a "
            f"stale file -- category 1051 carries the 2020 primary under the "
            f"same office title. Do NOT build against this.")
    print(f"  control feed WriteTime {wt} -- after election day, OK")

    with open(setf, encoding="utf-8-sig") as fh:
        s = json.load(fh).get("Root", {})
    certified = s.get("Certified", "?")
    print(f"  ENR Certified={certified!r} VersionCode={s.get('VersionCode')!r}"
          + ("  <-- still UNOFFICIAL" if certified != "T" else "  <-- CERTIFIED"))

    man = os.path.join(raw, "IN_manifest.csv")
    new = not os.path.exists(man)
    with open(man, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_COLS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerows(rows)
    print(f"  appended {len(rows)} row(s) to {man}")

    with open(os.path.join(raw, "IN_latest.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "stamp": stamp,
            "precinct_csv": os.path.basename(prec),
            "district_totals_json": os.path.basename(tot),
            "settings_json": os.path.basename(setf),
            "census_county_file": "national_county2020.txt",
            "office_category_id": OFFICE_CATEGORY_ID,
            "control_feed_write_time": wt,
            "certified": certified,
        }, fh, indent=2)
        fh.write("\n")

    print(f"\nnext: python3 -I {os.path.join(HERE, 'IN_build.py')} \\\n"
          f"        {prec} \\\n        {tot} \\\n        {census} \\\n"
          f"        {os.path.join(HERE, 'IN_2026_house_precinct.csv')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
