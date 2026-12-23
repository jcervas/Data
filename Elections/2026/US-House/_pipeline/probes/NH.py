#!/usr/bin/env python3
"""NH probe: have the two Representative-in-Congress workbooks changed?

Two requests, serial, through NH_fetch.get() (curl with the header set that
NH_fetch.py already uses; Python's urllib is refused by sos.nh.gov's Akamai
front, SCHEMA.md "Access").  No new headers are ever added here: a 403 or an
HTML body is reported as blocked and left alone.

New Hampshire never labels its town/ward workbooks official -- the index says
tallies "are subject to change if clerks submit amendments" -- so `official`
is always false and the fingerprint (md5 of both workbooks) is what detects an
amendment.  Prints one JSON line (REGISTRY.md).
"""
import hashlib, json, os, sys, time

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, BASE)
import NH_fetch  # noqa: E402

URL = "https://www.sos.nh.gov/sites/g/files/ehbemt561/files/media/media_document/2026-ge-congressional-district-%d.xlsx"
md5s, blocked, detail = [], False, []
for d in (1, 2):
    if d == 2:
        time.sleep(1.5)
    st, ct, body = NH_fetch.get(URL % d, referer=NH_fetch.INDEX)
    ok, info = NH_fetch.check_xlsx("2026-ge-congressional-district-%d.xlsx" % d, body)
    detail.append("CD%d %d %dB %s" % (d, st, len(body), "ok" if ok else "BAD"))
    if st == 403 or not ok:
        blocked = blocked or st == 403 or b"<HTML" in body[:400].upper()
        print(json.dumps({"found": False, "official": False, "blocked": blocked,
                          "url": URL % d, "detail": "; ".join(detail)}))
        sys.exit(0)
    md5s.append(hashlib.md5(body).hexdigest())
fp = "+".join(m[:12] for m in md5s)
print(json.dumps({"found": True, "official": False, "version": fp, "timestamp": None,
                  "fingerprint": fp, "url": URL % 1, "blocked": False, "detail": "; ".join(detail)}))
