#!/usr/bin/env python3
"""Registry probe for Kentucky's certified per-county precinct CSVs (elect.ky.gov).

ONE request: the SharePoint REST listing of the State Board's
'2026ElectionReports' document library (the path KY_fetch.py --layer 1 uses;
see its docstring).  Counts the General/<COUNTY>/<County>_2026g_summary.csv
files.  found = all 120 counties posted (plus STATEWIDE); until then found is
false and `detail` names the missing counties.  As of 2026-11-26: 117 of 120,
missing Breathitt, Jefferson, Rowan.

The files are the State Board's certified reports, so official = found.
The fingerprint is the sorted (file, Modified) list, so a re-posted county
changes it.  Never touches vrsws.sos.ky.gov (Akamai; not to be worked around).
Prints one JSON object on the last line (see _pipeline/REGISTRY.md).
"""
import hashlib
import json
import re
import urllib.error
import urllib.request

LIST = ("https://elect.ky.gov/results/2020-2029/_api/web/lists/"
        "getbytitle('2026ElectionReports')/items"
        "?$select=FileLeafRef,FileDirRef,Modified&$top=5000")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
N_COUNTIES = 120


def out(**kw):
    base = {"found": False, "official": False, "version": None,
            "timestamp": None, "fingerprint": None, "url": LIST,
            "blocked": False, "detail": ""}
    base.update(kw)
    print(json.dumps(base))
    return 0


def main():
    req = urllib.request.Request(LIST, headers={
        "User-Agent": UA, "Accept": "application/json;odata=nometadata",
        "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            st, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        st, body = e.code, e.read() or b""
    if st in (403, 429) or b"Acceptable Use Policy" in body[:4096]:
        return out(blocked=True, detail=f"HTTP {st} from elect.ky.gov listing")
    if st != 200 or not body.lstrip().startswith(b"{"):
        return out(detail=f"HTTP {st}, first byte {body[:1]!r}: not a JSON listing")
    items = json.loads(body).get("value", [])
    files = {}
    for it in items:
        d, f = it.get("FileDirRef") or "", it.get("FileLeafRef") or ""
        m = re.search(r"/2026ElectionReports/General/([^/]+)$", d)
        if m and f.lower().endswith("_2026g_summary.csv"):
            files[m.group(1).upper()] = (f, it.get("Modified"))
    counties = sorted(k for k in files if k != "STATEWIDE")
    # the county folders themselves are list items whose parent is General/
    folders = sorted({(it.get("FileLeafRef") or "").upper() for it in items
                      if (it.get("FileDirRef") or "").endswith(
                          "/2026ElectionReports/General")} - {"STATEWIDE", ""})
    missing = sorted(set(folders) - set(counties))
    fp = hashlib.sha256(json.dumps(sorted(files.items())).encode()).hexdigest()[:16]
    newest = max((v[1] for v in files.values() if v[1]), default=None)
    found = len(counties) == N_COUNTIES and "STATEWIDE" in files
    return out(found=found, official=found,
               version=f"{len(counties)}/{N_COUNTIES} county CSVs"
                       + (" + STATEWIDE" if "STATEWIDE" in files else ""),
               timestamp=newest, fingerprint=fp,
               detail=("all posted" if found else
                       f"{len(counties)} of {N_COUNTIES} posted; missing "
                       f"{', '.join(missing) or '(folders not listed)'}"))


if __name__ == "__main__":
    raise SystemExit(main())
