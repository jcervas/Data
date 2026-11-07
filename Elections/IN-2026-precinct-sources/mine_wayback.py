#!/usr/bin/env python3
"""Ask the Internet Archive what URLs a county site has ever served.

Every other pass here asks the county what it is publishing now. This one asks
what it has published before, which answers a different and more durable
question: when this county posts precinct results, what does the path look
like? A county with
`.../2024-General-Election-Official-Precinct-Results.pdf` in its history will
almost certainly post the 2026 file beside it, and that is worth recording as
`verified-pattern` even while the file itself is missing.

It also separates two states a live crawl cannot tell apart: a county that has
never published precinct results, and a county that publishes them every cycle
and simply has not got to this one yet. The first is a dead end; the second is
a URL to re-check after the November 16 canvass.

The CDX API takes a URL prefix and returns one row per captured URL:

    http://web.archive.org/cdx/search/cdx?url=<host>/*&output=json
        &collapse=urlkey&filter=urlkey:.*(precinct|result).*

Archive coverage of small county sites is thin and uneven, so a county with no
hits here has not been shown to lack a pattern -- only to lack one the archive
saw. The output says which.

    ./mine_wayback.py [--only Morgan,Shelby] [--workers 6]
"""
import argparse, concurrent.futures as cf, csv, json, os, re, ssl, sys
import urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
INVENTORY = os.path.join(HERE, "in_2026_precinct_sources.csv")
SITES = os.path.join(HERE, "county_sites_resolved.csv")
OUT = os.path.join(HERE, "wayback_patterns.csv")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"

CDX = "http://web.archive.org/cdx/search/cdx"
# A results file, not a precinct MAP or a polling-place list.
WANT = re.compile(r"precinct|canvass|results?[-_]", re.I)
BOUNDARY = re.compile(r"boundar|map|polling|location|sample|ballot", re.I)
DOC = re.compile(r"\.(pdf|xlsx?|csv|htm|html|txt)$", re.I)
YEAR = re.compile(r"(?<!\d)(20[0-2]\d)(?!\d)")


def cdx(host, timeout=60):
    q = urllib.parse.urlencode({
        "url": f"{host}/*", "output": "json", "collapse": "urlkey",
        "fl": "original,timestamp", "limit": "4000",
        "filter": "urlkey:.*(precinct|result|canvass).*"})
    req = urllib.request.Request(f"{CDX}?{q}", headers={"User-Agent": UA})
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        body = r.read().decode("utf-8", "replace")
    if not body.strip():
        return []
    rows = json.loads(body)
    return rows[1:] if rows and rows[0] and rows[0][0] == "original" else rows


def mine(args):
    county, site = args
    parts = urllib.parse.urlsplit(site)
    host = parts.hostname or site
    # A county that lives on in.gov shares the host with every other agency in
    # the state, so query its own path prefix or the answer is all of in.gov.
    if host.endswith("in.gov") and parts.path.strip("/"):
        host = host + "/" + parts.path.strip("/")
    try:
        rows = cdx(host)
    except Exception as e:
        return county, host, None, e.__class__.__name__
    hits = []
    for row in rows:
        url = row[0]
        ts = row[1] if len(row) > 1 else ""
        if not DOC.search(url.split("?")[0]):
            continue
        if not WANT.search(url):
            continue
        if BOUNDARY.search(url) and not re.search(r"result|canvass", url, re.I):
            continue
        hits.append((url, ts))
    # Newest first, so the most recent naming convention is the one shown.
    hits.sort(key=lambda h: h[1], reverse=True)
    return county, host, hits, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    inv = list(csv.DictReader(open(INVENTORY, newline="")))
    sites = {r["county"]: r["site"]
             for r in csv.DictReader(open(SITES, newline=""))}
    todo = [(r["county"], sites[r["county"]]) for r in inv
            if not (r["precinct_data_url"] or r["results_url"])
            and r["county"] in sites]
    if a.only:
        want = {c.strip().lower() for c in a.only.split(",")}
        todo = [t for t in todo if t[0].lower() in want]
    print(f"mining the archive for {len(todo)} counties", flush=True)

    rows = []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for county, host, hits, err in ex.map(mine, todo):
            if err:
                print(f"-- {county:13s} {host:34s} {err}", flush=True)
                rows.append({"county": county, "host": host, "url": "",
                             "last_capture": "", "years_seen": "",
                             "note": f"CDX {err}"})
                continue
            years = sorted({y for u, _ in hits for y in YEAR.findall(u)})
            mark = "OK " if hits else "-- "
            print(f"{mark}{county:13s} {host:34s} {len(hits):>3} files"
                  f"  years={','.join(years) if years else '-'}", flush=True)
            if not hits:
                rows.append({"county": county, "host": host, "url": "",
                             "last_capture": "", "years_seen": "",
                             "note": "no precinct/results file in the archive"})
            for u, ts in hits[:8]:
                rows.append({"county": county, "host": host, "url": u,
                             "last_capture": ts, "years_seen": ",".join(years),
                             "note": ""})

    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["county", "host", "url",
                                           "last_capture", "years_seen",
                                           "note"])
        w.writeheader()
        w.writerows(rows)
    got = len({r["county"] for r in rows if r["url"]})
    print(f"\n{got}/{len(todo)} counties have a results file in the archive "
          f"-> {a.out}")


if __name__ == "__main__":
    main()
