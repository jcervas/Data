#!/usr/bin/env python3
"""Registry probe for Utah (Enhanced Voting, electionresults.utah.gov).

Two serial requests, re-deriving everything (SCHEMA.md: never read back a URL
recorded earlier):

  1. /results/public/api/jurisdictions/Utah
       -> the election(s) dated 2026-11-03. More than one id on that date is
          reported in `detail` (an amended canvass can land as a NEW id on the
          same date); the first is probed, and UT_fetch.py refuses to run
          until one is picked.
  2. /results/public/api/elections/Utah/<publicElectionId>/data
       -> election.isOfficialResults, publishVersionId, asOf,
          includePrecinctResults, jurisdiction.mediaExportPath

The fingerprint is publishVersionId + includePrecinctResults + the number of
county precinct reports posted as spreadsheets (2 of 29 on 2026-11-26).
Prints one JSON object on the last line (see _pipeline/REGISTRY.md).
"""
import json
import sys
import time
import urllib.error
import urllib.request

HOST = "https://electionresults.utah.gov"
JUR = "Utah"
DATE = "2026-11-03"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read() or b""


def blocked(status, headers, body):
    h = {k.lower(): v for k, v in headers.items()}
    return (status in (403, 429) or "cf-mitigated" in h
            or b"challenge-platform" in body[:4096])


def out(**kw):
    base = {"found": False, "official": False, "version": None,
            "timestamp": None, "fingerprint": None, "url": None,
            "blocked": False, "detail": ""}
    base.update(kw)
    print(json.dumps(base))
    return 0


def main():
    api = f"{HOST}/results/public/api"
    u1 = f"{api}/jurisdictions/{JUR}"
    st, hd, body = get(u1)
    if blocked(st, hd, body):
        return out(blocked=True, url=u1, detail=f"HTTP {st} challenge/403")
    if st != 200 or body[:1] != b"{":
        return out(url=u1, detail=f"HTTP {st}, first byte {body[:1]!r}")
    els = [e for e in (json.loads(body).get("elections") or [])
           if e.get("electionDate") == DATE]
    if not els:
        return out(url=u1, detail=f"no election dated {DATE}")
    ids = [e["publicElectionId"] for e in els]
    eid = ids[0]
    time.sleep(1.1)
    u2 = f"{api}/elections/{JUR}/{eid}/data"
    st, hd, body = get(u2)
    if blocked(st, hd, body):
        return out(blocked=True, url=u2, detail=f"HTTP {st} challenge/403")
    if st != 200 or body[:1] != b"{":
        return out(url=u2, detail=f"HTTP {st}, first byte {body[:1]!r}")
    d = json.loads(body)
    el = d.get("election") or {}
    mep = (d.get("jurisdiction") or {}).get("mediaExportPath")
    ver = el.get("publishVersionId")
    asof = (el.get("asOf") or "")[:19] + "Z" if el.get("asOf") else None
    reps = [r.get("blobName") or "" for c in (el.get("publicReportCategories") or [])
            if (c.get("categoryName") or "").strip() == "Official Precinct Results"
            for r in (c.get("reports") or [])]
    xl = sorted(b for b in reps if b.lower().endswith((".xlsx", ".xls", ".csv")))
    # found = the statewide feed now carries precinct results (the 2024
    # pattern: the export at mediaExportPath is republished with them), OR
    # more counties than the two of 2026-11-26 (Davis, Salt Lake) now post a
    # spreadsheet precinct report.
    return out(
        found=bool(el.get("includePrecinctResults")) or len(xl) > 2,
        official=bool(el.get("isOfficialResults")),
        version=ver, timestamp=asof,
        fingerprint=f"{ver}|{el.get('includePrecinctResults')}|{len(xl)}",
        url=f"{HOST}/cdn/results/{mep}" if mep else u2,
        detail=(f"election ids on {DATE}: {ids}; isOfficialResults="
                f"{el.get('isOfficialResults')} includePrecinctResults="
                f"{el.get('includePrecinctResults')} mediaExportPath={mep}; "
                f"spreadsheet precinct reports {len(xl)} of {len(reps)}"))


if __name__ == "__main__":
    sys.exit(main())
