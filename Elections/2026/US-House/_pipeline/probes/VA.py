#!/usr/bin/env python3
"""Registry probe for Virginia (Enhanced Voting, enr.elections.virginia.gov).

ONE small request: /results/public/api/elections/virginia/2026-November-General
(about 11 KB). Its results fields (ballotsCast, count groups) are junk
(SCHEMA.md), but its election metadata is the same record /data carries:
isOfficialResults, asOf, publishVersionId, electionDate. It is used instead of
the 27 MB export because that server ignores Range requests and sends the
whole file (survey 2026-11-26), so a HEAD/ranged probe of the export is a full
download. The fingerprint is publishVersionId, which changes on every publish.
Prints one JSON object on the last line (see _pipeline/REGISTRY.md).
"""
import json
import sys
import urllib.error
import urllib.request

HOST = "https://enr.elections.virginia.gov"
EID = "2026-November-General"
DATE = "2026-11-03"
UA = "Mozilla/5.0 (compatible; election-data-collection/1.0)"


def main():
    url = f"{HOST}/results/public/api/elections/virginia/{EID}"
    res = {"found": False, "official": False, "version": None,
           "timestamp": None, "fingerprint": None, "url": url,
           "blocked": False, "detail": ""}
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            st, hd, body = r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        st, hd, body = e.code, dict(e.headers or {}), e.read() or b""
    h = {k.lower(): v for k, v in hd.items()}
    if st in (403, 429) or "cf-mitigated" in h:
        res.update(blocked=True, detail=f"HTTP {st} challenge/403")
    elif st != 200 or body[:1] != b"{":
        res["detail"] = f"HTTP {st}, first byte {body[:1]!r}"
    else:
        e = json.loads(body)
        if e.get("electionDate") != DATE:
            res["detail"] = f"electionDate {e.get('electionDate')!r} != {DATE}"
        else:
            ver = e.get("publishVersionId")
            asof = e.get("asOf")
            res.update(
                found=bool(e.get("includePrecinctResults")),
                official=bool(e.get("isOfficialResults")),
                version=ver, fingerprint=ver,
                timestamp=(asof[:19] + "Z") if asof else None,
                detail=(f"isOfficialResults={e.get('isOfficialResults')} "
                        f"includePrecinctResults={e.get('includePrecinctResults')} "
                        f"lastUpdated={e.get('lastUpdated')}"))
    print(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
