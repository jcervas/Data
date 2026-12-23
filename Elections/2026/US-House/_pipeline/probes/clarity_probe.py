#!/usr/bin/env python3
"""Two-request probe of a Clarity statewide (or county) election site.

    python3 -I clarity_probe.py <host> <path> [--want-text REGEX]
    e.g.  clarity_probe.py https://results.enr.clarityelections.com CO/127407

Request 1: <host>/<path>/current_ver.txt          -> version
Request 2: <host>/<path>/<ver>/json/en/electionsettings.json
           -> the site's own banner (pagesettings.web.header) and
              websiteupdatedat (converted to UTC)

Prints ONE JSON line (REGISTRY.md command-probe shape). `official` follows
the banner only: true when it says Official / Certified / Final and not
Unofficial. A 403 is reported as blocked (exit 0) and never retried around;
a persistent 405 is a throttle, reported as found=false with detail, not as
absence. Exit non-zero only for a bug.
"""
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clarity_common as cc  # noqa: E402

TZ = {"EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6,
      "PST": -8, "PDT": -7}


def to_utc(s):
    m = re.match(r"(\d+/\d+/\d{4} \d+:\d\d:\d\d [AP]M) ([A-Z]{3})$", s or "")
    if not m or m.group(2) not in TZ:
        return None
    t = dt.datetime.strptime(m.group(1), "%m/%d/%Y %I:%M:%S %p")
    t -= dt.timedelta(hours=TZ[m.group(2)])
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def probe(host, path):
    out = {"found": False, "official": False, "version": None,
           "timestamp": None, "fingerprint": None, "url": None,
           "blocked": False, "detail": ""}
    cc.LOG.clear()
    try:
        ver, err = cc.current_ver(f"{host}/{path}/current_ver.txt")
        if err:
            out["detail"] = f"current_ver.txt: {err}"
            return out
        url = f"{host}/{path}/{ver}/json/en/electionsettings.json"
        ok, st, ct, fb, body = cc.get_json(url)
        if not ok:
            out["detail"] = f"electionsettings {st} fb={fb!r}"
            return out
    except cc.ClarityBlocked as e:
        out.update(blocked=True, detail=str(e)[:300])
        return out
    except cc.ClarityThrottled as e:
        out["detail"] = f"THROTTLED (not absent): {e}"[:300]
        return out
    es = json.loads(body)
    official, banner = cc.header_status(es)
    ed = es.get("settings", {}).get("electiondetails", {})
    out.update(found=True, official=bool(official), version=ver,
               timestamp=to_utc(es.get("websiteupdatedat")),
               fingerprint=f"{ver}|{banner}", url=url,
               detail=f"{ed.get('internalname')!r} {ed.get('electiondate')} "
                      f"banner={banner!r} updated "
                      f"{es.get('websiteupdatedat')}")
    return out


def main():
    if len(sys.argv) < 3:
        sys.exit("usage: clarity_probe.py <host> <path>")
    print(json.dumps(probe(sys.argv[1].rstrip("/"), sys.argv[2].strip("/"))))


if __name__ == "__main__":
    main()
