#!/usr/bin/env python3
"""TX probe: ZERO network requests. Reads the newest manifest the separate
~/tx-2026-enr poller (LaunchAgent com.jcervas.tx2026enr) has written, read
only, and fingerprints the set of verified Clarity detailxml.zip URLs (each
carries its version) plus the poller file hashes. A new county or a version
bump changes the fingerprint and triggers TX_fetch.py --from-poller.

Texas never publishes a statewide precinct file, so `official` is always
false; the poller (not this pipeline) is what polls the counties.
"""
import csv
import glob
import hashlib
import json
import os

POLLER = os.path.expanduser("~/tx-2026-enr/manifests")


def main():
    out = {"found": False, "official": False, "version": None,
           "timestamp": None, "fingerprint": None, "url": None,
           "blocked": False, "detail": ""}
    paths = sorted(glob.glob(os.path.join(POLLER, "manifest-*.csv")))
    if not paths:
        out["detail"] = f"no poller manifests under {POLLER}"
        print(json.dumps(out))
        return
    best = {}
    for p in paths:                       # later manifests win per county
        with open(p, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("county_status") == "ok" and \
                        "detailxml.zip" in r.get("url", ""):
                    best[r["county"]] = (r["url"], r.get("sha256", ""))
    h = hashlib.sha256(json.dumps(sorted(best.items())).encode()).hexdigest()
    newest = os.path.basename(paths[-1])
    out.update(found=bool(best), version=newest, fingerprint=h[:16],
               url=f"file://{paths[-1]}",
               detail=f"{len(best)} Clarity counties verified across "
                      f"{len(paths)} poller manifests; newest {newest}")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
