#!/usr/bin/env python3
"""Classify what each county's results page actually is.

`discover_county_sites.py` finds a page; this says what kind of thing it is,
which is what decides whether a fetcher can be written for it. Pennsylvania
counties fall into a handful of systems, and the fingerprint is usually in the
URL or the first few kilobytes of the body:

    clarity          results.enr.clarityelections.com -- precinct XML + geo
    pa_enr_aspx      the ASP.NET app Philadelphia runs -- whole-county CSV
    enhanced_voting  enhancedvoting.com -- JSON behind a React page
    dominion_enr     electionreporting.com -- Dominion's hosted ENR
    arcgis           an Esri web app; the data is in a feature service
    pdf / xlsx / csv a file posted straight to the county site
    html             a table rendered in the page
    unknown          nothing recognizable, or the page did not answer

It also looks one level deeper when the page is HTML: a county that posts a
precinct PDF usually links it from the results page rather than being it.

    python3 probe_vendors.py [--only Bucks,Chester] [--workers 8]

Writes vendor_probe.csv.
"""
import argparse
import concurrent.futures as cf
import csv
import html
import os
import re
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
TIMEOUT = 15

HOST_VENDORS = [
    ("clarity", re.compile(r"clarityelections\.com", re.I)),
    ("enhanced_voting", re.compile(r"enhancedvoting\.com", re.I)),
    ("dominion_enr", re.compile(r"electionreporting\.com", re.I)),
    ("pa_enr_aspx", re.compile(r"azurewebsites\.(us|net)|ResultsExport\.aspx", re.I)),
    ("arcgis", re.compile(r"arcgis|webappviewer|experience\.arcgis", re.I)),
    ("platinum", re.compile(r"platinum|platelect", re.I)),
]
BODY_VENDORS = [
    ("clarity", re.compile(r"SOE Software|Scytl|clarityelections", re.I)),
    ("enhanced_voting", re.compile(r"enhancedvoting", re.I)),
    ("dominion_enr", re.compile(r"electionreporting|Dominion Voting", re.I)),
    ("pa_enr_aspx", re.compile(r"ResultsExport\.aspx|philadelphiaresults", re.I)),
    ("arcgis", re.compile(r"arcgis\.com|FeatureServer", re.I)),
]
EXT = re.compile(r"\.(pdf|xlsx?|csv|txt|json|zip)(\?|$)", re.I)
# A link worth following from a results page: the precinct file itself.
DATA_LINK = re.compile(
    r"precinct|by[-_ ]?district|statement of votes|canvass|unofficial|official"
    r"|results|returns", re.I)
PRECINCT = re.compile(r"precinct|division|ward", re.I)
SKIP = re.compile(r"^(mailto:|tel:|javascript:|#)|\.(jpg|jpeg|png|gif|css|js|svg)$", re.I)


def encode(url):
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(p._replace(
        path=urllib.parse.quote(p.path, safe="/%:@&=+$,;~!*'()"),
        query=urllib.parse.quote(p.query, safe="/%:@&=+$,;?~!*'()")))


def fetch(url, limit=400_000):
    req = urllib.request.Request(encode(url), headers={
        "User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity",
        "Connection": "close"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        ctype = (r.headers.get("Content-Type") or "").lower()
        blob = r.read(limit)
    return r.geturl(), ctype, blob


def vendor_of(url, ctype, body):
    for name, pat in HOST_VENDORS:
        if pat.search(url):
            return name
    ext = EXT.search(url)
    if "pdf" in ctype or (ext and ext.group(1).lower() == "pdf"):
        return "pdf"
    if "spreadsheet" in ctype or "excel" in ctype or (
            ext and ext.group(1).lower() in ("xls", "xlsx")):
        return "xlsx"
    if ext and ext.group(1).lower() == "csv":
        return "csv"
    for name, pat in BODY_VENDORS:
        if pat.search(body):
            return name
    return "html" if "html" in ctype else "unknown"


def links(base, body):
    out = []
    for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body, re.S | re.I):
        href = html.unescape(m.group(1).strip())
        if SKIP.search(href):
            continue
        text = re.sub(r"\s+", " ",
                      html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        out.append((urllib.parse.urljoin(base, href), text))
    return out


def probe(row):
    county = row["county"]
    out = {"county": county, "probed_url": "", "vendor": "", "content_type": "",
           "data_url": "", "data_label": "", "precinct_hint": "", "note": ""}
    url = (row.get("results_url") or row.get("elections_url")
           or row.get("site") or "").strip()
    if not url:
        out["vendor"] = "unknown"
        out["note"] = row.get("note", "") or "no url to probe"
        return out
    out["probed_url"] = url
    try:
        final, ctype, blob = fetch(url)
    except Exception as exc:
        out["vendor"] = "unknown"
        out["note"] = f"{type(exc).__name__} on fetch"
        return out

    text = blob.decode("utf-8", "replace") if "html" in ctype or "text" in ctype else ""
    out["content_type"] = ctype.split(";")[0]
    out["vendor"] = vendor_of(final, ctype, text)
    out["precinct_hint"] = "yes" if PRECINCT.search(final + text[:200_000]) else ""

    if out["vendor"] == "html" and text:
        cands = [(u, t) for u, t in links(final, text)
                 if EXT.search(u) and DATA_LINK.search(u + " " + t)]
        best = ([c for c in cands if PRECINCT.search(c[0] + " " + c[1])]
                or cands)
        if best:
            out["data_url"], out["data_label"] = best[0][0], best[0][1][:70]
            ext = EXT.search(best[0][0])
            out["note"] = f"links a {ext.group(1).lower()}" if ext else ""
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sites", default=os.path.join(HERE, "county_sites.csv"))
    ap.add_argument("--out", default=os.path.join(HERE, "vendor_probe.csv"))
    ap.add_argument("--only")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    with open(args.sites, newline="") as f:
        rows = list(csv.DictReader(f))
    if args.only:
        want = {c.strip().lower() for c in args.only.split(",")}
        rows = [r for r in rows if r["county"].lower() in want]

    out = []
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for r in pool.map(probe, rows):
            out.append(r)
            print(f"{r['county']:<16}{r['vendor']:<16}"
                  f"{r['data_url'] or r['probed_url'] or r['note']}", flush=True)

    out.sort(key=lambda r: r["county"])
    cols = ["county", "vendor", "precinct_hint", "content_type", "probed_url",
            "data_url", "data_label", "note"]
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in cols} for r in out)

    import collections
    tally = collections.Counter(r["vendor"] for r in out)
    print("\n" + ", ".join(f"{v} {k}" for k, v in tally.most_common()))
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
