#!/usr/bin/env python3
"""Probe a Tally ENR (KNOWiNK) client: two GETs on the prod API, serial.

    python3 -I _pipeline/probes/AR.py [cid] [api_base]
        default cid = arkansas, api_base = https://enr-results-api.totalresults.com
        MO uses cid mo; ND's state-hosted Tally build uses
        cid north-dakota with api_base https://api.resultsnd.sos.nd.gov

1. Election/GetElectionList?cid=<cid>  -> the 2026-11-03 election's UUID (read,
   never guessed; SIM / LT- test elections excluded, isDefault preferred).
2. Election/GetElectionInfo?cid=<cid>&electionID=<uuid> -> isOfficial and
   lastUpdated, which are the version / timestamp / fingerprint.

Never touches enr-dev-results-api (SCHEMA: dev regenerates vote-type GUIDs and
serves simulated counts). An IIS 503 is reported as found=false with the
status in `detail` (the prod API was 503 for the whole Nov 7 run), not as
blocked; a 403 / challenge is blocked.

Prints one JSON line (see _pipeline/REGISTRY.md).
"""
import json
import sys
import time
import urllib.error
import urllib.request

API = "https://enr-results-api.totalresults.com"
DATE = "2026-11-03"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def get(url):
    try:
        r = urllib.request.urlopen(urllib.request.Request(
            url, headers={"User-Agent": UA, "Accept": "application/json"}), timeout=90)
        body = r.read()
        return r.status, body
    except urllib.error.HTTPError as e:
        return e.code, b""


def main():
    global API
    cid = sys.argv[1] if len(sys.argv) > 1 else "arkansas"
    if len(sys.argv) > 2:
        API = sys.argv[2].rstrip("/")
    out = {"found": False, "official": False, "version": None, "timestamp": None,
           "fingerprint": None, "url": None, "blocked": False, "detail": ""}
    url = f"{API}/Election/GetElectionList?cid={cid}"
    code, body = get(url)
    if code in (403, 429):
        out.update(blocked=True, detail=f"election list HTTP {code}")
        return print(json.dumps(out))
    if code != 200 or body[:1] not in (b"[", b"{"):
        out["detail"] = f"election list HTTP {code}, first byte {body[:1]!r}"
        return print(json.dumps(out))
    hits = [e for e in json.loads(body)
            if str(e.get("electionDate", "")).startswith(DATE)
            and "SIM " not in str(e.get("electionName", ""))
            and "LT-" not in str(e.get("electionName", ""))]
    if not hits:
        out["detail"] = f"no {DATE} election listed for cid={cid}"
        return print(json.dumps(out))
    hits.sort(key=lambda e: (not e.get("isDefault"), e.get("electionName", "")))
    eid = str(hits[0]["electionID"])
    time.sleep(1.5)
    url = f"{API}/Election/GetElectionInfo?cid={cid}&electionID={eid}"
    code, body = get(url)
    out["url"] = url
    if code in (403, 429):
        out.update(blocked=True, detail=f"election info HTTP {code}")
        return print(json.dumps(out))
    if code != 200 or body[:1] != b"{":
        out["detail"] = f"election info HTTP {code}, first byte {body[:1]!r}"
        return print(json.dumps(out))
    info = json.loads(body)
    lu = info.get("lastUpdated")
    ts = None
    if lu:
        ts = lu.split(".")[0].rstrip("Z") + "Z"
    out.update(found=True, official=bool(info.get("isOfficial")),
               version=f"{eid} lastUpdated {lu}", timestamp=ts,
               fingerprint=f"{eid}|{lu}|{info.get('isOfficial')}",
               detail=f"{hits[0].get('electionName')!r} isOfficial={info.get('isOfficial')}")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
