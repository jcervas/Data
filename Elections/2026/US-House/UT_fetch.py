#!/usr/bin/env python3
"""Fetch Utah's 2026 general US House precinct sources into _raw/UT/<UTC>/.

    python3 -I UT_fetch.py                  # a fresh _raw/UT/<YYYY-MM-DDTHHMMSSZ>/
    python3 -I UT_fetch.py --out DIR

Utah's Lieutenant Governor runs Enhanced Voting at electionresults.utah.gov.
Every route below is re-derived on each run (SCHEMA.md: blobName GUIDs rotate
and a superseded URL keeps serving old bytes with HTTP 200). Serial, >= 1.1 s
between requests, status code and first bytes logged per request; an empty
body is a failure. Nothing earlier is overwritten: each run gets its own
directory.

WHAT WAS TESTED ON 2026-11-26, AND WHAT EACH RETURNED
-----------------------------------------------------
1. Bulk export /cdn/results/<mediaExportPath> (Utah/export-General11032026.json,
   518 KB, createdAt 2026-11-20T23:37:07Z): precinctResults EMPTY in all 29
   counties. The 2024 export at the same path was republished with precinct
   detail after its canvass, so this script keeps re-reading it and counts the
   populated cells (manifest `export_precinct_cells`).
2. /api/elections/Utah/<eid>/data: includePrecinctResults false,
   isOfficialResults false, precincts [].
3. Locality ballot-item walk (RI route): the statewide CD1 item breaks down to
   salt-lake-county-ut / parentBallotItemId, and that locality call returns
   breakdownResults [] -- no precinct layer.
4. Each county's own jurisdiction on this host: /api/jurisdictions/<county>-ut
   is an all-null stub (id null, elections []) for the counties tried (Salt
   Lake, Rich), and /api/elections/<county>/<eid>/data has precincts [] and
   points back at the state export. No county runs its own deployment here.
5. publicReportCategories "Official Precinct Results": one report per county,
   27 PDF and 2 spreadsheets -- Davis ("SOVC G2026_<guid>.xlsx") and Salt
   Lake ("StatementOfVotesCastRPTGen_<guid>.xlsx"). The spreadsheets are what
   UT_build.py reads. PDFs are NOT downloaded or parsed (SCHEMA.md format
   rule); their counties are listed in the manifest as pdf_only.
6. "Public Cast Vote Record" reports (28 XLSX + Salt Lake CSV): Piute's was
   inspected and carries no precinct field (CVR Id plus one column per
   contest), so CVRs do not give precinct results and are not fetched.

Run UT_build.py --latest afterwards.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "https://electionresults.utah.gov"
API = HOST + "/results/public/api"
JUR = "Utah"
DATE = "2026-11-03"
CENSUS = ("https://www2.census.gov/geo/docs/reference/codes2020/"
          "national_county2020.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PRECINCT_CATEGORY = "Official Precinct Results"
STRUCTURED = (".xlsx", ".xls", ".csv")


class Fail(Exception):
    pass


def get(url, timeout=300):
    time.sleep(1.1)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body, st, hd = r.read(), r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        body, st, hd = e.read() or b"", e.code, dict(e.headers or {})
    print(f"  HTTP {st} {len(body):>10,} B first {body[:2]!r}  {url[-90:]}",
          flush=True)
    h = {k.lower(): v for k, v in hd.items()}
    if st in (403, 429) or "cf-mitigated" in h:
        raise Fail(f"BLOCKED: {url} -> HTTP {st}; recorded, not worked around")
    if st != 200 or not body.strip():
        raise Fail(f"{url} -> HTTP {st}, {len(body)} bytes")
    return body


def text(x):
    if isinstance(x, list):
        return next((e.get("text") for e in x if e.get("languageId") == "en"),
                    x[0].get("text") if x else None)
    return x


def save(outdir, name, body):
    p = os.path.join(outdir, name)
    with open(p, "wb") as fh:
        fh.write(body)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    out = a.out or os.path.join(HERE, "_raw", "UT",
                                now.strftime("%Y-%m-%dT%H%M%SZ"))
    os.makedirs(out, exist_ok=True)
    man = {"state": "UT", "started": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "host": HOST}
    print(f"UT_fetch.py -> {out}")

    print("1. jurisdiction, election by date")
    jb = get(f"{API}/jurisdictions/{JUR}")
    save(out, "api_jurisdictions_Utah.json", jb)
    els = [e for e in (json.loads(jb).get("elections") or [])
           if e.get("electionDate") == DATE]
    if len(els) != 1:
        raise Fail(f"{len(els)} elections dated {DATE}: "
                   f"{[e.get('publicElectionId') for e in els]}; pick one")
    eid = els[0]["publicElectionId"]
    man["public_election_id"] = eid
    print(f"   publicElectionId {eid}")

    print("2. /data")
    db = get(f"{API}/elections/{JUR}/{eid}/data")
    save(out, "api_elections_Utah_data.json", db)
    d = json.loads(db)
    el = d.get("election") or {}
    for k in ("isOfficialResults", "asOf", "publishVersionId",
              "includePrecinctResults"):
        man[k] = el.get(k)
    print(f"   isOfficialResults={el.get('isOfficialResults')} "
          f"asOf={el.get('asOf')} includePrecinctResults="
          f"{el.get('includePrecinctResults')}")
    jid = (d.get("jurisdiction") or {}).get("id")
    mep = (d.get("jurisdiction") or {}).get("mediaExportPath") \
        or f"{JUR}/export-{eid}.json"

    print("3. bulk export (reconciliation target; precinct cells counted)")
    xb = get(f"{HOST}/cdn/results/" + urllib.parse.quote(mep))
    save(out, os.path.basename(mep), xb)
    x = json.loads(xb)
    cells = sum(len(bo.get("precinctResults") or [])
                for loc in x["localResults"] for bi in loc["ballotItems"]
                for bo in bi["ballotOptions"])
    man.update(export_path=mep, export_created_at=x.get("createdAt"),
               export_precinct_cells=cells,
               export_sha256=hashlib.sha256(xb).hexdigest())
    print(f"   createdAt {x.get('createdAt')}; precinctResults cells: {cells}"
          + ("  <-- POPULATED: the export now carries precinct detail; "
             "build from it" if cells else " (still empty)"))

    print(f"4. '{PRECINCT_CATEGORY}' reports (blobName re-read from /data)")
    reps = []
    for c in el.get("publicReportCategories") or []:
        if (c.get("categoryName") or "").strip() == PRECINCT_CATEGORY:
            reps = c.get("reports") or []
    if not reps:
        raise Fail(f"no '{PRECINCT_CATEGORY}' category in /data")
    structured, pdf_only = {}, {}
    os.makedirs(os.path.join(out, "reports"), exist_ok=True)
    for r in reps:
        cty = (r.get("county") or "").strip()
        blob = r.get("blobName") or ""
        url = f"{HOST}/cdn/results/{jid}/" + urllib.parse.quote(blob)
        if blob.lower().endswith(STRUCTURED):
            body = get(url)
            if blob.lower().endswith((".xlsx",)) and body[:2] != b"PK":
                raise Fail(f"{cty}: {blob} is not an xlsx (first {body[:2]!r})")
            save(os.path.join(out, "reports"), blob, body)
            structured[cty] = {"report_name": r.get("reportName"),
                               "blob_name": blob, "url": url,
                               "sha256": hashlib.sha256(body).hexdigest(),
                               "bytes": len(body)}
        else:
            pdf_only[cty] = {"report_name": r.get("reportName"),
                             "blob_name": blob, "url": url}
    man.update(structured_counties=structured, pdf_only_counties=pdf_only)
    print(f"   structured: {sorted(structured)}")
    print(f"   pdf only ({len(pdf_only)}): {sorted(pdf_only)}")

    print("5. Census county file (FIPS join check)")
    cb = get(CENSUS)
    save(out, "national_county2020.txt", cb)

    man["retrieved"] = dt.datetime.now(dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    with open(os.path.join(out, "UT_fetch_manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(man, fh, indent=1)
    print(f"done; next: python3 -I UT_build.py --latest")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print(f"FETCH FAILED: {e}", file=sys.stderr)
        sys.exit(2)
