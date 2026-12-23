#!/usr/bin/env python3
"""Probe Oregon: two GETs, one per host, serial.

1. results.oregonvotes.gov federal page -> the live feed's "Results last
   updated" stamp. That stamp is the version/fingerprint: OR_fetch.py +
   OR_build.py rebuild from the live feed, which only ever covers the counties
   that transmit precinct detail (5 of 36 in certified 2024).
2. The SoS records container ESNF/18/1 -> whether "2026 General Election
   Precinct Level Results by County" (the statewide precinct ZIP, the real
   certified source) has been filed. Its appearance is reported in `detail`
   and `archive_zip`, but `official` stays false: no parser for that ZIP exists
   yet (phase two, see _status/OR.json phase_two_plan), so a rebuild after it
   lands is still the live feed and must not be recorded as certified.

Prints one JSON line (see _pipeline/REGISTRY.md).
"""
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

FED = "https://results.oregonvotes.gov/resultsSW.aspx?type=FED&map=CTY"
CONTAINER = ("https://records.sos.state.or.us/ORSOSWebDrawer/Record?"
             "q=Container:ESNF/18/1&sortBy=recTitle+")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def get(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def blocked(code, body):
    return code in (403, 405, 429) or "captcha" in body.lower() or "cf-chl" in body


def main():
    out = {"found": False, "official": False, "version": None, "timestamp": None,
           "fingerprint": None, "url": FED, "blocked": False, "detail": "", "archive_zip": None}
    code, body = get(FED)
    if blocked(code, body):
        out.update(blocked=True, detail=f"results host HTTP {code}")
        print(json.dumps(out))
        return
    m = re.search(r"Results last updated:\s*([^<]+?)\s*<", body)
    if code != 200 or not m or 'value="11/3/2026"' not in body:
        out["detail"] = f"results host HTTP {code}; no stamp or not the 11/3/2026 election"
        print(json.dumps(out))
        return
    stamp = m.group(1).strip()
    out.update(found=True, version=f"last updated {stamp}", fingerprint=stamp)
    try:
        local = dt.datetime.strptime(stamp.replace(" PT", ""), "%m/%d/%Y | %I:%M %p")
        out["timestamp"] = local.replace(tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(
            dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        pass
    time.sleep(1.5)
    code2, body2 = get(CONTAINER)
    if blocked(code2, body2):
        out["detail"] = f"live feed {stamp}; records host HTTP {code2} (blocked, not worked around)"
    elif code2 != 200:
        out["detail"] = f"live feed {stamp}; records host HTTP {code2}"
    else:
        z = re.search(r"2026 General Election Precinct Level Results by County", body2)
        out["archive_zip"] = bool(z)
        out["detail"] = (f"live feed {stamp}; "
                         + ("2026 GENERAL PRECINCT ZIP IS FILED in ESNF/18/1 -- needs the phase-two "
                            "parser (human), the run steps still rebuild from the live feed"
                            if z else "2026 General precinct ZIP not yet in ESNF/18/1"))
    print(json.dumps(out))


if __name__ == "__main__":
    main()
