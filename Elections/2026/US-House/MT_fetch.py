#!/usr/bin/env python3
"""Fetch Montana 2026 General US House results from electionresults.mt.gov.

Default (JSON route, what MT_build.py reads):

    python3 -I MT_fetch.py [--out _raw/MT/<UTCSTAMP>]

writes a new dated snapshot directory (earlier snapshots are never touched):

    ResultsSW_FED.html              the portal's federal page (race ids, "last updated")
    SearchResults_<ID>.html         each contest page linked from it (published totals)
    GetMapData_PREC_<raceID>.json   every precinct in the race, statewide (county=0)
    GetMapData_CTY_<raceID>.json    county subtotals (second control)
    GetVoterTurnoutData_CTY.json    county ballots cast (undervote residual record)
    MT_census_national_county2020.txt  copied from the original Nov 7 snapshot
    _fetch_log.tsv                  url, HTTP status, bytes, first byte, row count

Nothing is hard-coded except the host and the service path. The 15-digit raceIDs
are re-read every run from ResultsSW.aspx?type=FED&map=CTY: the first
`raceid="..."` attribute after each "UNITED STATES REPRESENTATIVE <N>" title.
The contest pages are the SearchResults.aspx?ID=NNN links on that page, each
identified by its own printed title, never by position.

The service (https://esersws.mt.gov/ResultsAjax.svc) is the WCF data layer the
portal itself calls (`var ServiceRoot` in the page JS; call shape in
/Scripts/BuildPrecincts.js). Plain urllib with a browser User-Agent and the
portal as Referer is enough; no other headers are sent.

Serial, >= 1.2 s between requests. A non-200, a non-JSON first byte or an
empty `d` list is a hard failure (nothing is written as "zero").

Legacy xlsx route (independent cross-check only, see MT_xcheck.py):

    python3 -I MT_fetch.py --xlsx <outdir> [ctl_index ...]

replays the ResultsExport.aspx __doPostBack per county. 11 of 56 counties
reproducibly 302 to /ErrorPages/Error.aspx there (SCHEMA.md), which is why the
JSON service is the build source.
"""
import datetime as dt
import html
import http.cookiejar
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORTAL = "https://electionresults.mt.gov/"
SW = PORTAL + "ResultsSW.aspx?type=FED&map=CTY"
SVC = "https://esersws.mt.gov/ResultsAjax.svc/"
EXPORT = PORTAL + "ResultsExport.aspx"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HDRS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9", "Referer": PORTAL}
PAUSE = 1.2

cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
LOG = []
_last = [0.0]


def get(url, kind):
    wait = PAUSE - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers=HDRS)
    try:
        resp = op.open(req, timeout=120)
        code, body = resp.status, resp.read()
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read()
    _last[0] = time.time()
    first = body[:1].decode("latin-1") if body else ""
    nrows = ""
    if kind == "json":
        if code != 200 or first not in "{[":
            LOG.append((url, code, len(body), repr(first), ""))
            sys.exit(f"FATAL: {url} -> {code}, first byte {first!r}, {len(body)} bytes")
        d = json.loads(body)["d"]
        nrows = len(d)
        if not d:
            LOG.append((url, code, len(body), repr(first), 0))
            sys.exit(f"FATAL: {url} returned an empty d[] (a failure, not zero)")
    elif code != 200 or b"<html" not in body[:2000].lower():
        LOG.append((url, code, len(body), repr(first), ""))
        sys.exit(f"FATAL: {url} -> {code}, {len(body)} bytes, not an HTML page")
    LOG.append((url, code, len(body), repr(first), nrows))
    print(f"  {code} {len(body):>9} first={first!r} rows={nrows} {url}", flush=True)
    return body


def race_ids(page):
    """{district: 15-digit raceID} from the FED page; hard-fail if not exactly 2."""
    out = {}
    for m in re.finditer(r"UNITED STATES REPRESENTATIVE (\d)(?:ST|ND|RD|TH) CONGRESSIONAL", page):
        r = re.search(r'raceid="(\d{15})"', page[m.end():])
        if not r:
            sys.exit(f"FATAL: no raceid after {m.group(0)!r}")
        out.setdefault(int(m.group(1)), r.group(1))
    if sorted(out) != [1, 2]:
        sys.exit(f"FATAL: expected CD 1 and CD 2 race ids, got {out}")
    return out


def fetch_json(outdir):
    os.makedirs(outdir, exist_ok=False)
    print(f"snapshot -> {outdir}")
    page_b = get(SW, "html")
    open(os.path.join(outdir, "ResultsSW_FED.html"), "wb").write(page_b)
    page = page_b.decode("utf-8", "replace")
    m = re.search(r"Results last updated:\s*([^<]+?)\s*<", page)
    print(f"  portal: Results last updated: {m.group(1) if m else '??'}")
    rids = race_ids(page)
    print(f"  race ids: {rids}")
    for sid in sorted(set(re.findall(r"SearchResults\.aspx\?ID=(\d+)", page)), key=int):
        b = get(PORTAL + f"SearchResults.aspx?ID={sid}", "html")
        open(os.path.join(outdir, f"SearchResults_{sid}.html"), "wb").write(b)
    for cd, rid in sorted(rids.items()):
        for cat in ("PREC", "CTY"):
            url = (SVC + f"GetMapData?type=FED&category={cat}&raceID={rid}"
                   "&osn=0&county=0&party=0")
            b = get(url, "json")
            open(os.path.join(outdir, f"GetMapData_{cat}_{rid}.json"), "wb").write(b)
    b = get(SVC + "GetVoterTurnoutData", "json")  # CountyTurnoutChart.js calls it bare
    open(os.path.join(outdir, "GetVoterTurnoutData_CTY.json"), "wb").write(b)
    census = os.path.join(HERE, "_raw", "MT", "MT_census_national_county2020.txt")
    shutil.copy2(census, os.path.join(outdir, os.path.basename(census)))
    with open(os.path.join(outdir, "_fetch_log.tsv"), "w") as fh:
        fh.write("url\tstatus\tbytes\tfirst_byte\trows\n")
        for row in LOG:
            fh.write("\t".join(str(x) for x in row) + "\n")
    json.dump({"race_ids": {str(k): v for k, v in rids.items()},
               "portal_last_updated": m.group(1) if m else None,
               "retrieved": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
              open(os.path.join(outdir, "_meta.json"), "w"), indent=1)
    print(f"done: {outdir}")


# ---------------- legacy xlsx postback walker (cross-check only) ----------------

def _xget_page():
    r = urllib.request.Request(EXPORT, headers=dict(HDRS, Referer=EXPORT))
    return op.open(r, timeout=60).read().decode("utf-8", "replace")


def _hidden(t):
    f = {}
    for m in re.finditer(r'<input[^>]*type="hidden"[^>]*>', t, re.I):
        tag = m.group(0)
        n = re.search(r'name="([^"]+)"', tag)
        v = re.search(r'value="([^"]*)"', tag)
        if n:
            f[n.group(1)] = html.unescape(v.group(1)) if v else ""
    return f


def _county_targets(t):
    out = []
    for m in re.finditer(
            r'__doPostBack\(&#39;(ctl00\$MainContent\$rptCountyExport\$ctl\d+\$LinkButton1)&#39;,&#39;&#39;\)">([^<]+)</a>',
            t):
        out.append((html.unescape(m.group(1)), html.unescape(m.group(2)).strip()))
    return out


def _xpost(target, page):
    f = _hidden(page)
    f["__EVENTTARGET"] = target
    f["__EVENTARGUMENT"] = ""
    h = dict(HDRS, Referer=EXPORT)
    h["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(EXPORT, data=urllib.parse.urlencode(f).encode(), headers=h)
    resp = op.open(r, timeout=300)
    return resp.read(), resp.headers.get("Content-Type", ""), resp.headers.get("content-disposition", "")


def fetch_xlsx(outdir, want):
    os.makedirs(outdir, exist_ok=True)
    page = _xget_page()
    tg = _county_targets(page)
    print(f"{len(tg)} county targets on page", flush=True)
    jobs = [("ctl00$MainContent$Statewide", "Statewide"),
            ("ctl00$MainContent$Legislative", "Legislative")] + tg
    if want:
        jobs = [j for j in jobs if any(f"ctl{int(w):02d}$" in j[0] for w in want if w.isdigit())
                or j[1] in want]
    manifest = []
    for target, name in jobs:
        ok = False
        for attempt in range(4):
            try:
                time.sleep(PAUSE)
                page = _xget_page()
                time.sleep(PAUSE)
                body, ct, cd = _xpost(target, page)
                if "spreadsheetml" not in ct:
                    print(f"  ! {name}: Content-Type {ct!r} len {len(body)}", flush=True)
                    time.sleep(3 + 4 * attempt)
                    continue
                fn = re.search(r'filename="([^"]+)"', cd)
                fn = fn.group(1) if fn else f"{name}.xlsx"
                path = os.path.join(outdir, fn.replace(" ", "_"))
                open(path, "wb").write(body)
                print(f"  ok {name:<16} -> {os.path.basename(path)} {len(body)} bytes first={body[:2]!r}", flush=True)
                manifest.append((target, name, fn, len(body)))
                ok = True
                break
            except Exception as e:
                print(f"  ! {name}: {type(e).__name__} {e}", flush=True)
                time.sleep(3 + 4 * attempt)
        if not ok:
            print(f"FAILED {name} ({target})", flush=True)
            manifest.append((target, name, None, 0))
    with open(os.path.join(outdir, "_manifest.tsv"), "w") as fh:
        fh.write("target\tpage_name\tfilename\tbytes\n")
        for row in manifest:
            fh.write("\t".join("" if x is None else str(x) for x in row) + "\n")
    bad = [m for m in manifest if not m[2]]
    print(f"\n{len(manifest)} jobs, {len(bad)} failed: {[m[1] for m in bad]}")


def main():
    a = sys.argv[1:]
    if a and a[0] == "--xlsx":
        fetch_xlsx(a[1], a[2:])
        return
    if a and a[0] == "--out":
        out = a[1]
    else:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%MZ")
        out = os.path.join(HERE, "_raw", "MT", stamp)
    fetch_json(out)
    # pointer for MT_build.py's default input
    open(os.path.join(HERE, "_raw", "MT", "LATEST"), "w").write(os.path.basename(out) + "\n")


if __name__ == "__main__":
    main()
