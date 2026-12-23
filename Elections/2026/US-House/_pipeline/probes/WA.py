#!/usr/bin/env python3
"""Registry probe for Washington (Enhanced Voting, results.votewa.gov).

Two serial requests, re-deriving everything (SCHEMA.md: never read back a URL
recorded earlier):

  1. /results/public/api/jurisdictions/Washington
       -> the election(s) dated 2026-11-03. More than one id on that date is
          reported in `detail` (an amended canvass can land as a NEW id on the
          same date); the first is probed, and WA_fetch.py resolves by date and reports them
          loudly.
  2. /results/public/api/elections/washington/<publicElectionId>/data
       -> election.isOfficialResults, publishVersionId, asOf,
          includePrecinctResults, publicReportCategories

The fingerprint is publishVersionId: a republish changes it (and rotates the
"Summary and Precinct Results Excel" blobName GUID, which is reported as url
for the record only -- WA_fetch.py re-derives it).
Prints one JSON object on the last line (see _pipeline/REGISTRY.md).
"""
import json
import sys
import time
import urllib.error
import urllib.request

HOST = "https://results.votewa.gov"
JUR = "Washington"          # /jurisdictions/<J>
SHORT = "washington"       # /elections/<shortName>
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
    u2 = f"{api}/elections/{SHORT}/{eid}/data"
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
    blobs = [r.get("blobName") for c in (el.get("publicReportCategories") or [])
             for r in (c.get("reports") or [])
             if "precinct" in (r.get("reportName") or "").lower()]
    jid = (d.get("jurisdiction") or {}).get("id")
    return out(
        found=bool(el.get("includePrecinctResults")) and bool(blobs),
        official=bool(el.get("isOfficialResults")),
        version=ver, timestamp=asof, fingerprint=ver,
        url=(f"{HOST}/cdn/results/{jid}/{blobs[0]}" if blobs else u2),
        detail=(f"election ids on {DATE}: {ids}; isOfficialResults="
                f"{el.get('isOfficialResults')} includePrecinctResults="
                f"{el.get('includePrecinctResults')} precinct workbook "
                f"blob={blobs}"))


if __name__ == "__main__":
    sys.exit(main())
