#!/usr/bin/env python3
"""Fetch Missouri 2026 general precinct results from Tally ENR (KNOWiNK).

Missouri has NO statewide precinct source. See _status/MO.json. What exists is
a single county client on the Tally ENR platform:

    stl = St. Louis County Board of Elections, county FIPS 29189,
          clientStateId "missouri", isCountyClient true, showPrecincts TRUE.

The statewide Missouri client ("mo", ownerFips 29, isCountyClient false) has
showPrecincts FALSE and is not publicly launched for 2026 -- the Tally JS bundle
renders "Not part of this pilot / Click to open the official Missouri results"
for it and links out to https://enr.sos.mo.gov/. This script probes that path
anyway and records the result, so a later run detects a launch.

TRAP: the bulk-export path segment is the CLIENT id, not the state name.
    {publicResultsBaseUrl}/results/{clientId}/{electionGuid}/FullDataFile.json
For Arkansas clientId == clientStateId == "arkansas", so the two are
indistinguishable there. For Missouri the client is "stl", and
/results/missouri/... returns S3 AccessDenied (403). An S3 403 is returned for
a nonexistent key as well as a private one, so a 403 here does NOT prove
absence -- it usually means the wrong path segment or the wrong GUID.

TRAP: the prod API enr-results-api.totalresults.com returns IIS 503 on every
path (confirmed 2026-11-07; even the real stl.tally-enr.com SPA renders
"Failed to load configuration. Failed to fetch"). So the election GUID cannot
be discovered from the API right now. It was recovered from an Internet Archive
CDX capture of the public files host:
    web.archive.org/cdx/search/cdx?url=results.tally-enr.com*&fl=timestamp,original
which has exactly one capture, dated 2026-10-21, naming the stl GUID below.
Re-run discover_guid() once the prod API is back; do not guess a GUID.

Usage:
    python3 MO_fetch.py                 # fetch the known GUID
    python3 MO_fetch.py --discover      # try the API first, then fall back
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "MO")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

PUBLIC_FILES = "https://results.tally-enr.com"
PROD_API = "https://enr-results-api.totalresults.com"

# St. Louis County, Nov 3 2026 general. Recovered from Internet Archive CDX.
STL_CLIENT = "stl"
STL_GUID = "a3c1db39-6def-4ac8-b9bd-b33592113c8a"

OUT = os.path.join(RAW, "MO_stl_tally_FullDataFile_%s.json" % STL_GUID[:8])


def get(url, timeout=180):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read()


def probe(url):
    try:
        code, ct, body = get(url, timeout=60)
        return code, ct, len(body)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), 0
    except Exception as e:  # noqa: BLE001
        return None, type(e).__name__, 0


def export_url(client, guid):
    return "%s/results/%s/%s/FullDataFile.json" % (PUBLIC_FILES, client, guid)


def discover_guid(client):
    """Ask the prod API for the current election GUID. Returns None if down."""
    url = "%s/Election/GetElectionList?cid=%s" % (PROD_API, client)
    try:
        code, ct, body = get(url, timeout=45)
        if code != 200 or "json" not in ct:
            print("  prod API not usable: HTTP %s %s" % (code, ct))
            return None
        rows = json.loads(body)
    except Exception as e:  # noqa: BLE001
        print("  prod API unreachable: %s" % type(e).__name__)
        return None
    gen = [r for r in rows if str(r.get("electionDate", "")).startswith("2026-11-03")]
    print("  prod API returned %d elections, %d dated 2026-11-03" % (len(rows), len(gen)))
    for r in gen:
        print("    %s  %s" % (r.get("electionID"), r.get("electionName")))
    return gen[0]["electionID"] if len(gen) == 1 else None


def main():
    os.makedirs(RAW, exist_ok=True)
    guid = STL_GUID

    if "--discover" in sys.argv:
        print("Trying prod API for the current stl election GUID...")
        found = discover_guid(STL_CLIENT)
        if found:
            guid = found
            print("  using discovered GUID %s" % guid)
        else:
            print("  falling back to the archived GUID %s" % STL_GUID)

    print("\nProbing the statewide Missouri client (expected to be absent):")
    for path in (export_url("mo", guid),
                 "%s/results/mo/" % PUBLIC_FILES,
                 "https://mo.tally-enr.com/mo/config.json"):
        code, ct, n = probe(path)
        print("  %-78s -> %s %s %s" % (path.replace(PUBLIC_FILES, ""), code, ct, n))

    url = export_url(STL_CLIENT, guid)
    print("\nFetching %s" % url)
    code, ct, body = get(url)
    print("  HTTP %s  %s  %d bytes" % (code, ct, len(body)))
    if code != 200 or "json" not in ct:
        sys.exit("FETCH FAILED: expected 200 application/json")

    d = json.loads(body)
    ed = d.get("ElectionData") or {}
    print("  ElectionID : %s" % ed.get("ElectionID"))
    print("  Message    : %s" % ed.get("ElectionMessage"))
    print("  IsOfficial : %s" % ed.get("IsOfficial"))
    print("  contests   : %d" % len(d.get("ContestData") or []))
    td = d.get("TurnoutData") or {}
    print("  precincts  : %s total, %s partially reporting"
          % (td.get("TotalPrecincts"), td.get("PrecinctsPartiallyReporting")))

    with open(OUT, "wb") as fh:
        fh.write(body)
    print("\nwrote %s" % OUT)
    print("sha256 %s" % hashlib.sha256(body).hexdigest())


if __name__ == "__main__":
    main()
