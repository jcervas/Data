#!/usr/bin/env python3
"""Fetch RI 2026 general US House precinct results from the Enhanced Voting ENR API.

Usage: python3 -I RI_fetch.py <outdir | --new-dir>

Use a NEW outdir per pull (e.g. _raw/RI/2026-11-26) so earlier snapshots are
kept; files in outdir are overwritten. Serial, >= 1.1 s between requests;
each request logs its HTTP status and first byte, and an empty body fails.
manifest.json records the retrieval time, the election's isOfficialResults /
asOf / publishVersionId, and any publicReportCategories blobs (none were
listed on 2026-11-07).
"""
import datetime
import json
import os
import ssl
import sys
import time
import urllib.request

HOST = "https://electionresults.ri.gov"
API = HOST + "/results/public/api"
ELEC = "2026StatewideGeneralElection"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

OUT = sys.argv[1]
if OUT == "--new-dir":      # a fresh _raw/RI/<UTC>/; RI_build.py latest reads it
    OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_raw", "RI",
                       datetime.datetime.now(datetime.timezone.utc).strftime(
                           "%Y-%m-%dT%H%M%SZ"))
    os.makedirs(OUT, exist_ok=False)
os.makedirs(OUT, exist_ok=True)
CTX = ssl.create_default_context()


def get(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    for attempt in range(4):
        try:
            time.sleep(1.1)
            with urllib.request.urlopen(req, timeout=90, context=CTX) as r:
                body = r.read()
                status = r.status
            print(f"  HTTP {status} {len(body):,} bytes first {body[:1]!r} "
                  f"{os.path.basename(dest)}")
            if not body.strip():
                raise ValueError("empty body")
            with open(dest, "wb") as fh:
                fh.write(body)
            return json.loads(body)
        except Exception as exc:  # noqa: BLE001
            print(f"  retry {attempt} {url}: {exc}", file=sys.stderr)
            time.sleep(2 + 3 * attempt)
    raise SystemExit(f"FAILED {url}")


RETRIEVED = datetime.datetime.now(datetime.timezone.utc).strftime(
    "%Y-%m-%dT%H:%M:%SZ")

# statewide payload (carries the 453 ballot items + published district summaries)
sw = get(f"{API}/elections/rhodeisland/{ELEC}/data",
         os.path.join(OUT, "statewide_data.json"))

jur = get(f"{API}/jurisdictions/rhodeisland",
          os.path.join(OUT, "jurisdictions_rhodeisland.json"))

house = {}
for b in sw["ballotItems"]:
    t = b["name"][0]["text"]
    if t.startswith("Representative in Congress District"):
        house[int(t.rsplit(" ", 1)[1])] = b["id"]
print("statewide US House ballot items:", house)

manifest = []
for cd in sorted(house):
    top = get(f"{API}/elections/rhodeisland/{ELEC}/data/ballot-item/{house[cd]}",
              os.path.join(OUT, f"statewide_cd{cd}.json"))
    biw = top["ballotItemWithBreakdown"]
    for r in biw["breakdownResults"]:
        loc = r["locality"]
        short = loc["shortName"]
        pbid = r["parentBallotItemId"]
        dest = os.path.join(OUT, f"loc_cd{cd}_{short}.json")
        url = f"{API}/elections/{short}/{ELEC}/data/ballot-item/{pbid}"
        get(url, dest)
        manifest.append({"district": cd, "locality_short": short,
                         "locality_name": loc["name"][0]["text"],
                         "locality_vote_total": r["voteTotal"],
                         "local_ballot_item_id": pbid,
                         "statewide_ballot_item_id": house[cd],
                         "url": url, "file": os.path.basename(dest)})
        print(f"  cd{cd} {short}")

el = sw.get("election") or {}
reports = [r.get("blobName") for c in (el.get("publicReportCategories") or [])
           for r in (c.get("reports") or [])]
print("isOfficialResults", el.get("isOfficialResults"), "asOf", el.get("asOf"),
      "publishVersionId", el.get("publishVersionId"), "reports", reports)
with open(os.path.join(OUT, "manifest.json"), "w") as fh:
    json.dump({"retrieved": RETRIEVED,
               "isOfficialResults": el.get("isOfficialResults"),
               "asOf": el.get("asOf"),
               "publishVersionId": el.get("publishVersionId"),
               "publicReportCategories_blobs": reports,
               "payloads": manifest}, fh, indent=1)
print("fetched", len(manifest), "locality x district payloads")
