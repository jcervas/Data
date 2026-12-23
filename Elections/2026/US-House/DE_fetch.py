#!/usr/bin/env python3
"""Re-pull Delaware's election-district results into _raw/DE/.

Delaware's results page (https://elections.delaware.gov/results/enr/GE2026.html)
is a static shell. Its deferred script /results/enr/js/results.js holds a switch
statement that builds every data path from the page's OWN FILENAME:

    const fileName = window.location.pathname.split('/').pop();
    const electionId = fileName.substring(0, fileName.lastIndexOf('.')).toUpperCase();
    ...
    jsonPath = `/results/enr/Election_ByElectionDistrict_ID_${electionId}.json?t=${tstamp}`

So the endpoints are DERIVED, not fixed. This script takes the election id as an
argument and re-reads results.js to discover the endpoint names, rather than
hard-coding the five 2026 URLs -- if the state adds or renames a view, the next
run picks it up instead of silently missing it.

The id is year-portable: GE2026, GE2024, PR2026 (primary), and the historical
special elections. Nothing else in the path changes.

Run:  python3 -I DE_fetch.py [ELECTION_ID]        # default GE2026

Official results were not yet posted as of 2026-11-07 (/reports/GE2026.html was
404). The 2024 analog went official seven days after that election, so this is
expected to be re-run against the SAME ED JSON path around 2026-11-10; the
official page is built from these same endpoints.

### DO NOT "SIMPLIFY" THIS INTO THE CSV LINK ON THE RESULTS PAGE ###
The GE2026 page prints a CSV link to
    https://data.delaware.gov/resource/yg7x-kgjc.csv?election_name=2026%20General%20Election
and there are sibling exports at /reports/GE{YEAR}.csv and Socrata 4hbv-7brf
("Official Election Results by Office"). All three are STATEWIDE BY OFFICE with
NO GEOGRAPHY COLUMN AT ALL -- 130 rows for the whole of 2024, columns
office/candidatename/partyname/machine+absentee+early/totalvotessum. They are
the obvious download and they are the wrong one. Election-district granularity
exists ONLY in the ENR JSON endpoints this script fetches.
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "DE")
HOST = "https://elections.delaware.gov"
PAUSE = 1.0
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# The Census county file, kept alongside the results so county_fips is a
# citation and not a memory. DE_build.py reads FIPS out of this, never literals.
CENSUS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
              "national_county2020.txt")
CENSUS_LOCAL = "national_county2020_DE.txt"

# Endpoint names results.js is expected to yield. Used only as a floor: if the
# scrape finds fewer than these, something changed and we stop.
REQUIRED = {
    "Election_ByElectionDistrict_ID_",   # the only precinct-level one
    "Election_StatewideResults_ID_",     # control totals (statewide)
    "Election_ByCountyWithWilmington_ID_",  # control totals (per county)
}


def get(url, want=None):
    """Fetch url; verify Content-Type, not just the status code.

    CivicPlus-style hosts return 200 + text/html for paths holding nothing, and
    elections.delaware.gov returns a 404 HTML body for a missing election id.
    """
    time.sleep(PAUSE)                   # serial, >= 1 s between requests
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read()
        ctype = r.headers.get("Content-Type", "")
        print(f"  {r.status} {ctype} {len(body)} B first={body[:1]!r}  {url}")
    if not body:
        raise SystemExit(f"{url}: 200 with an empty body")
    if want and want not in ctype:
        raise SystemExit(
            f"{url}\n  expected Content-Type containing {want!r}, got {ctype!r} "
            f"({len(body)} bytes). A 404 here is served as HTML with status 200 "
            f"in some paths -- check the election id.")
    return body, ctype


def discover(election_id):
    """Read results.js and return the Election_*_ID_ endpoint stems it builds."""
    shell = f"{HOST}/results/enr/{election_id}.html"
    html, _ = get(shell, want="text/html")
    html = html.decode("utf-8", "replace")
    m = re.search(r'src="([^"]*results\.js)"', html)
    if not m:
        raise SystemExit(f"{shell} no longer references a results.js; re-read "
                         f"the page source for the new data layer.")
    js_url = m.group(1)
    if not js_url.startswith("http"):
        js_url = f"{HOST}/results/enr/{js_url.lstrip('/')}" \
            if not js_url.startswith("/") else HOST + js_url
    js, _ = get(js_url)
    js = js.decode("utf-8", "replace")

    # `/results/enr/Election_ByElectionDistrict_ID_${electionId}.json?t=${tstamp}`
    stems = sorted(set(re.findall(
        r"/results/enr/(Election_\w+?_ID_)\$\{electionId\}\.json", js)))
    if not stems:
        raise SystemExit(
            f"{js_url}: found no Election_*_ID_${{electionId}}.json template "
            f"literals. The switch statement was rewritten -- re-read it before "
            f"hard-coding anything.")
    missing = REQUIRED - set(stems)
    if missing:
        raise SystemExit(f"{js_url}: results.js no longer builds {sorted(missing)}; "
                         f"it offers {stems}. Stopping rather than guessing.")
    print(f"discovered {len(stems)} endpoint stems in {js_url}")
    return stems


def main():
    election_id = (sys.argv[1] if len(sys.argv) > 1 else "GE2026").upper()
    os.makedirs(RAW, exist_ok=True)
    # every run also keeps a dated copy; the flat files are what DE_build.py reads
    # (added 2026-11-26: earlier runs overwrote the flat files with no snapshot)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(RAW, "snapshots", election_id, stamp)
    os.makedirs(snap, exist_ok=True)
    stems = discover(election_id)

    wrote = 0
    for stem in stems:
        name = f"{stem}{election_id}.json"
        url = f"{HOST}/results/enr/{name}"
        body, ctype = get(url, want="json")
        obj = json.loads(body)          # fail here, not in the build
        if not isinstance(obj, list) or not obj:
            raise SystemExit(f"{url}: expected a non-empty JSON array, "
                             f"got {type(obj).__name__}.")
        out = os.path.join(RAW, name)
        for dst in (os.path.join(snap, name), out):
            with open(dst, "wb") as fh:
                fh.write(body)
        print(f"wrote {out}  ({len(body)} bytes, {len(obj)} objects)")
        wrote += 1

    body, _ = get(CENSUS_URL, want="text")
    lines = [l for l in body.decode("utf-8", "replace").splitlines()
             if l.startswith("DE|")]
    if len(lines) != 3:
        raise SystemExit(f"{CENSUS_URL}: expected 3 Delaware counties, "
                         f"got {len(lines)}: {lines}")
    out = os.path.join(RAW, CENSUS_LOCAL)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"wrote {out}  ({len(lines)} counties)")

    print(f"\n{wrote} result files + Census reference in {RAW}")
    print(f"next: python3 -I DE_build.py --election-id {election_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
