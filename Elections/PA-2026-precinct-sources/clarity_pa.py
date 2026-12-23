"""Shared Clarity plumbing for the Pennsylvania 2026 general.

Pennsylvania publishes nothing at precinct level from the state. The Department
of State's returns site (electionreturns.pa.gov) stops at the county, with a
split by vote method, and its Report Center offers exactly three report types --
County, Districts, Statewide. Precinct results in Pennsylvania are a county
product, and the 67 counties do not share a system.

Five of them run Clarity (Scytl/SOE) for 11/3/2026, and Clarity is the only
Pennsylvania source that hands over machine-readable precinct results *and*
precinct geography while the count is still moving:

    GET /PA/{County}/{EID}/current_ver.txt                -> "386600"
    GET /PA/{County}/{EID}/{ver}/reports/detailxml.zip    -> detail.xml
    GET /PA/{County}/{EID}/{ver}/json/en/electionsettings.json
    GET /PA/{County}/{EID}/{ver}/json/{kmlmap}            -> precinct outlines

`current_ver.txt` is the refresh key: it changes only when the county posts a
new snapshot, so a poller compares it against what it already has and downloads
nothing when the count has not moved.

**EIDs are hand-verified, not discovered.** `/PA/{County}/elections.json` is an
archive list that omits the live event for most of these counties -- it is empty
for Allegheny, Cambria and Erie even though all three are reporting 11/3/2026 --
so the ids in known_eids.json came from scanning the id band and confirming
each site's ElectionName. A county missing from that file is unproven, never
proven absent.
"""
import gzip
import json
import os
import urllib.request

BASE = "https://results.enr.clarityelections.com/PA"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
DATE = "11/3/2026"

HERE = os.path.dirname(os.path.abspath(__file__))
EID_FILE = os.path.join(HERE, "known_eids.json")

# The 13 Pennsylvania counties that answer on Clarity at all, from a probe of
# all 67 slugs on 2026-11-11. Only the five in known_eids.json have a November
# 2026 site; the other eight last used Clarity for an earlier election and are
# kept here so a later sweep knows where to look rather than re-probing 67.
CLARITY_SLUGS = [
    "Allegheny", "Beaver", "Cambria", "Crawford", "Delaware", "Erie", "Fayette",
    "Luzerne", "Pike", "Susquehanna", "Washington", "Westmoreland", "York",
]


def get(url, binary=False):
    """Clarity gzips some JSON regardless of Accept-Encoding, so decompress by
    magic number rather than trusting the header."""
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body if binary else body.decode("utf-8", "replace")


def eids(date=DATE):
    with open(EID_FILE) as f:
        return {k: str(v) for k, v in json.load(f).get(date, {}).items()}


def current_ver(slug, eid):
    return get(f"{BASE}/{slug}/{eid}/current_ver.txt").strip()


def settings(slug, eid, ver):
    return json.loads(
        get(f"{BASE}/{slug}/{eid}/{ver}/json/en/electionsettings.json")
    )["settings"]


def decode_polyline(s, precision=5):
    """Google's encoded-polyline format, which is what Clarity's `GCords` is.

    Written out rather than taken from a dependency because this folder's other
    fetchers are stdlib-only and run from cron.
    """
    factor = float(10 ** precision)
    coords, lat, lng, i = [], 0, 0, 0
    while i < len(s):
        for axis in range(2):
            shift, result = 0, 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            d = ~(result >> 1) if result & 1 else (result >> 1)
            if axis == 0:
                lat += d
            else:
                lng += d
        coords.append((lng / factor, lat / factor))
    return coords
