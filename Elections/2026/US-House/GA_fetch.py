#!/usr/bin/env python3
"""Re-pull Georgia's precinct-level US House results into _raw/GA/.

Georgia's SoS runs Enhanced Voting at results.sos.ga.gov. The statewide
precinct file is the "media export": a single JSON on the CDN whose path is
NOT guessable from the page and NOT linked from the site navigation. The nav's
"reports" page offers only a Total Votes Excel that stops at COUNTY level.

This script re-reads the path on every run rather than hard-coding it:

  1. /results/public/api/jurisdictions/georgia
       -> elections[], pick the one whose electionDate == --date.
          This is why no election id is hard-coded: the SoS assigns ids by
          hand ("11032026GeneralAndSpecialElection") and a recount or an
          amended canvass can arrive as a NEW id on the same date.
  2. /results/public/api/elections/georgia/<publicElectionId>/data
       -> jurisdiction.mediaExportPath, e.g.
          "Georgia/export-11032026GeneralAndSpecialElection.json"
  3. /cdn/results/<mediaExportPath>              <- the 48 MB precinct export

Nothing here reads /results/public/api/elections/{j}/{e} (no /data suffix).
That endpoint reports contestGroups: [], ballotsCast: 0 and every vote mode
"not reported" even for the CERTIFIED 2024 general -- those fields are never
populated, so it looks like "no results" and is worthless. See SCHEMA.md.

Also pulls, into the same directory:
  - the Total Votes Excel (county-level) as an INDEPENDENT cross-check of the
    precinct sums; GA_build.py does not read it, but xcheck_counties() below
    reproduces the 362-cell comparison on request.
  - the Census county code file for GA, because localResults[].id is an
    alphabetical index and not FIPS (see GA_build.py).

Run:  python3 -I GA_fetch.py                     # into ./_raw/GA
      python3 -I GA_fetch.py --outdir DIR --date 2026-11-03
      python3 -I GA_fetch.py --xcheck            # also run the county cross-check

Re-pull after county certification (5:00 PM Mon Nov 9 2026, O.C.G.A.
21-2-493(k)) and after the SoS canvass (5:00 PM the 17th day, Nov 20 2026,
O.C.G.A. 21-2-499), then diff. The export URL is the same on every pull, so
every pull is stamped by default and nothing is overwritten. The certified
republish (isOfficialResults true, asOf 2026-11-20T15:50:56Z) was pulled
2026-11-26.
"""
import argparse
import datetime
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "https://results.sos.ga.gov"
API = HOST + "/results/public/api"
JURISDICTION = "georgia"          # lowercase works; "ga" returns an all-null stub
ELECTION_DATE = "2026-11-03"
CENSUS_FIPS = ("https://www2.census.gov/geo/docs/reference/codes/files/"
               "st13_ga_cou.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()


def get(url, dest, as_json=False):
    """Fetch url -> dest. Retries; checks we got a body, not an error page."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    last = None
    time.sleep(1.1)      # serial, >= 1 s between requests to the same host
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=300, context=CTX) as r:
                body = r.read()
                ctype = r.headers.get("Content-Type", "")
            if as_json and "json" not in ctype.lower():
                # the CDN serves the export as application/octet-stream, so
                # only trust a parse, never the header
                try:
                    json.loads(body)
                except Exception:
                    raise ValueError(
                        f"expected JSON, got {ctype!r} and {len(body)} bytes "
                        f"that do not parse; first 200: {body[:200]!r}")
            with open(dest, "wb") as fh:
                fh.write(body)
            if not body.strip():
                raise ValueError("empty body (a well-formed empty response is a failure)")
            print(f"  wrote {os.path.basename(dest)}  HTTP {r.status} "
                  f"({len(body):,} bytes, {ctype or 'no content-type'}, "
                  f"first byte {body[:1]!r})")
            return json.loads(body) if as_json else body
        except Exception as exc:          # noqa: BLE001
            last = exc
            print(f"  retry {attempt} {url}: {exc}", file=sys.stderr)
            time.sleep(2 + 3 * attempt)
    raise SystemExit(f"FAILED {url}: {last}")


def text(block):
    """Enhanced Voting stores every label as [{languageId, text}]."""
    if isinstance(block, list):
        for e in block:
            if e.get("languageId") == "en":
                return e.get("text") or ""
        return (block[0].get("text") or "") if block else ""
    return block or ""


def resolve(outdir, date, stamp):
    """Re-read the election id and the media export path. Never hard-coded."""
    suf = f"_{stamp}" if stamp else ""

    print(f"1. /api/jurisdictions/{JURISDICTION}")
    jur = get(f"{API}/jurisdictions/{JURISDICTION}",
              os.path.join(outdir, f"api_jurisdictions_georgia{suf}.json"),
              as_json=True)
    if not jur.get("id"):
        raise SystemExit(
            f"jurisdiction {JURISDICTION!r} came back as an all-null stub. "
            f"That is the wrong slug, not an empty state -- check where "
            f"{HOST}/ redirects and use that path segment.")
    elections = [e for e in (jur.get("elections") or [])
                 if e.get("electionDate") == date]
    if not elections:
        have = sorted({e.get("electionDate") for e in (jur.get("elections") or [])},
                      reverse=True)[:8]
        raise SystemExit(f"no election dated {date}; most recent dates: {have}")
    if len(elections) > 1:
        names = [(e["publicElectionId"], text(e.get("name"))) for e in elections]
        raise SystemExit(
            f"{len(elections)} elections dated {date}; pick one with "
            f"--election-id. Candidates: {names}")
    eid = elections[0]["publicElectionId"]
    print(f"   publicElectionId = {eid}  ({text(elections[0].get('name'))})")
    return jur, eid


def media_export_path(outdir, eid, stamp):
    suf = f"_{stamp}" if stamp else ""
    print(f"2. /api/elections/{JURISDICTION}/{eid}/data")
    data = get(f"{API}/elections/{JURISDICTION}/{eid}/data",
               os.path.join(outdir, f"api_data_{eid}{suf}.json"), as_json=True)

    el = data.get("election") or {}
    print(f"   isOfficialResults={el.get('isOfficialResults')} "
          f"asOf={el.get('asOf')} publishDate={el.get('publishDate')}")
    print(f"   publishVersionId={el.get('publishVersionId')}")
    print(f"   includePrecinctResults={el.get('includePrecinctResults')} "
          f"hidePrecincts={el.get('hidePrecincts')} "
          f"showOverUnderVotes={el.get('showOverUnderVotes')}")
    if el.get("includePrecinctResults") is False:
        print("   WARNING: includePrecinctResults is false -- the export may "
              "carry no precinctResults yet (this is how UT looked before its "
              "canvass). Check the export before trusting a thin file.",
              file=sys.stderr)

    path = ((data.get("jurisdiction") or {}).get("mediaExportPath") or "").strip()
    if path:
        print(f"   mediaExportPath = {path}")
        return path, data
    # A null mediaExportPath does NOT mean there is no bulk export (ID). The
    # export often sits at the conventional path anyway. Probe before giving up.
    guess = f"{(data.get('jurisdiction') or {}).get('shortName') or 'Georgia'}/export-{eid}.json"
    print(f"   mediaExportPath is null; probing conventional path {guess}",
          file=sys.stderr)
    return guess, data


def xcheck_counties(export_path, xlsx_path):
    """Independent check: county x district x candidate, export vs the Excel.

    Two different artifacts generated by the SoS from the same count. On the
    2026-11-07 election-night pull this agreed on 360 of 362 cells, the only
    two exceptions being the declared Fulton residuals.
    """
    try:
        import openpyxl
    except ImportError:
        print("  (openpyxl not installed; skipping county cross-check)")
        return
    import collections
    import GA_build as gb

    j = json.load(open(export_path, encoding="utf-8"))
    ours = collections.Counter()
    for c in j["localResults"]:
        for bi in c["ballotItems"]:
            d = gb.house_district(bi)
            if d is None:
                continue
            for bo in bi["ballotOptions"]:
                for p in (bo.get("precinctResults") or []):
                    ours[(c["name"], d, gb.candidate(bo["name"]))] += p["voteCount"]

    wb = openpyxl.load_workbook(xlsx_path, read_only=True)
    theirs = collections.Counter()
    first = True
    for row in wb["County Results"].iter_rows(values_only=True):
        if first:
            first = False
            continue
        county, _office, cid, ballot, choice, _party, total = row[:7]
        if not cid or not str(cid).startswith("USH"):
            continue
        if ballot in ("Total Votes", "Ballots Cast") or choice in (None, ""):
            continue
        d = int("".join(ch for ch in str(cid)[3:] if ch.isdigit()))
        theirs[(county, d, gb.candidate(ballot))] += int(total or 0)

    keys = set(ours) | set(theirs)
    diff = [(k, ours[k], theirs[k]) for k in keys if ours[k] != theirs[k]]
    print(f"  county x district x candidate cells: {len(keys)}, "
          f"disagreeing: {len(diff)}")
    for k, a, b in sorted(diff):
        print(f"    {k}: export precinct-sum {a:,} vs Excel {b:,} "
              f"(diff {b - a:+})")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--outdir", default=os.path.join(HERE, "_raw", "GA"))
    ap.add_argument("--date", default=ELECTION_DATE,
                    help="election date to resolve (default %(default)s)")
    ap.add_argument("--election-id", default=None,
                    help="skip resolution and use this publicElectionId")
    ap.add_argument("--stamp", nargs="?", const="auto", default="auto",
                    help="suffix filenames with a UTC stamp to keep successive "
                         "pulls side by side (the default since 2026-11-26, so "
                         "no snapshot is overwritten; GA_build.py _raw/GA/ "
                         "picks the newest)")
    ap.add_argument("--no-stamp", action="store_true",
                    help="write the unstamped canonical names (overwrites)")
    ap.add_argument("--xcheck", action="store_true",
                    help="also run the county-level cross-check against the Excel")
    a = ap.parse_args()

    stamp = None if a.no_stamp else a.stamp
    if stamp == "auto":
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suf = f"_{stamp}" if stamp else ""
    os.makedirs(a.outdir, exist_ok=True)
    print(f"retrieving into {a.outdir}")
    print(f"UTC now: "
          f"{datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")

    if a.election_id:
        eid = a.election_id
        print(f"1. skipped; --election-id {eid}")
    else:
        _jur, eid = resolve(a.outdir, a.date, stamp)

    path, data = media_export_path(a.outdir, eid, stamp)

    print("3. /cdn/results/<mediaExportPath>")
    export_url = f"{HOST}/cdn/results/" + urllib.parse.quote(path)
    export_dest = os.path.join(a.outdir, os.path.basename(path).replace(
        ".json", f"{suf}.json") if suf else os.path.basename(path))
    exp = get(export_url, export_dest, as_json=True)
    nloc = len(exp.get("localResults") or [])
    nprec = sum(1 for c in (exp.get("localResults") or [])
                for bi in c["ballotItems"] for bo in bi["ballotOptions"]
                for _ in (bo.get("precinctResults") or []))
    print(f"   localResults: {nloc} counties, {nprec:,} precinct x option rows")
    if nloc != 159:
        print(f"   WARNING: expected 159 Georgia counties, got {nloc}",
              file=sys.stderr)
    if not nprec:
        raise SystemExit(
            "the export carries NO precinctResults. Either the canvass "
            "republish has not landed or precinct detail was withdrawn; do not "
            "build a county-level file and call it precinct-level.")

    print("4. Total Votes Excel (county-level; independent cross-check only)")
    rep = None
    for cat in (data.get("election") or {}).get("publicReportCategories") or []:
        for r in cat.get("reports") or []:
            if str(r.get("blobName", "")).lower().endswith((".xlsx", ".xls")):
                rep = r
                break
    xlsx_dest = None
    if rep:
        jid = (data.get("jurisdiction") or {}).get("id")
        url = f"{HOST}/cdn/results/{jid}/" + urllib.parse.quote(rep["blobName"])
        xlsx_dest = os.path.join(
            a.outdir, f"Total_Votes_Results_{eid}{suf}"
            + os.path.splitext(rep["blobName"])[1])
        print(f"   {rep.get('reportName')} -> {rep['blobName']}")
        get(url, xlsx_dest)
    else:
        print("   no spreadsheet report published; skipping", file=sys.stderr)

    print("5. Census county codes for GA (county_fips is joined on NAME)")
    fips_dest = os.path.join(a.outdir, "census_st13_ga_cou.txt")
    body = get(CENSUS_FIPS, fips_dest)
    n = sum(1 for ln in body.decode("utf-8", "replace").splitlines()
            if ln.startswith("GA,"))
    if n != 159:
        raise SystemExit(f"Census file has {n} GA counties, expected 159")
    print(f"   {n} counties")

    if a.xcheck and xlsx_dest:
        print("6. county-level cross-check (export vs Excel)")
        sys.path.insert(0, HERE)
        xcheck_counties(export_dest, xlsx_dest)

    print()
    print("done. now rebuild:")
    print(f'  python3 -I GA_build.py "{export_dest}" \\')
    print(f'      "{fips_dest}" \\')
    print('      GA_2026_house_precinct.csv GA_2026_house_precinct_bymode.csv')
    return 0


if __name__ == "__main__":
    sys.exit(main())
