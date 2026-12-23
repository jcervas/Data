#!/usr/bin/env python3
"""Ask each county's CMS for its own file list instead of crawling it.

A breadth-first crawl reaches a document only if some page links to it, and on
these sites most do not: the results PDF is uploaded and then linked from one
news post that has already scrolled off, or from a document center that paginates
behind JavaScript. Two passes of crawling missed Kosciusko's precinct file for
exactly that reason, and it turned up the moment the eGov document center was
asked to list everything it holds (`center.egov?view=all`).

So this pass skips the page graph and queries the platform:

  WordPress   /wp-json/wp/v2/media?search=...  -- the uploads table itself,
              which lists files whether or not a page links to them
  WordPress   /?s=...                          -- site search, for themes with
                                                  the REST API switched off
  eGov        /egov/apps/document/center.egov?view=all
  CivicPlus   /DocumentCenter/Home/Search?searchText=...
  in.gov      /counties/<slug>/files/ plus the shared Solr search

Each hit is scored the way `sweep_unresolved.py` scores a link, and the whole
point is the distinction those scores encode: a PRECINCT report is the
deliverable, an ELECTION summary is the countywide total that looks identical
in a listing, and a precinct BOUNDARY map is neither.

    ./probe_platforms.py [--only Clark,Monroe] [--workers 10]
"""
import argparse, concurrent.futures as cf, csv, html, json, os, re, ssl
import sys, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
INVENTORY = os.path.join(HERE, "in_2026_precinct_sources.csv")
SITES = os.path.join(HERE, "county_sites_resolved.csv")
OUT = os.path.join(HERE, "platform_probe.csv")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

TERMS = ["precinct", "2026 general", "general election results", "canvass"]

YEAR_2026 = re.compile(r"(?<!\d)2026(?!\d)|G26", re.I)
GENERAL = re.compile(r"general|\bG26\b|nov(ember)?\.?\s*3", re.I)
RESULTS = re.compile(r"result|canvass|returns|tabulat|summary", re.I)
PRECINCT = re.compile(r"precinct|by\s*pct|\bpct\b", re.I)
BOUNDARY = re.compile(r"boundar|district[ _-]?map|redistrict|polling|location"
                      r"|vote\s*cent|sample\s*ballot", re.I)
PRIOR = re.compile(r"(?<!\d)20(0\d|1\d|2[0-5])(?!\d)|primary", re.I)
DOC = re.compile(r"\.(pdf|xlsx?|csv|txt|htm|html)(\?|$)", re.I)


def score(url, label):
    s = f"{url} {label}"
    pts = 0
    if RESULTS.search(s):   pts += 3
    if YEAR_2026.search(s): pts += 3
    if GENERAL.search(s):   pts += 2
    if PRECINCT.search(s):  pts += 3
    if DOC.search(url):     pts += 1
    # A boundary or polling-place page names precincts and reports no vote.
    if BOUNDARY.search(s) and not RESULTS.search(s): pts -= 7
    if PRIOR.search(s) and not YEAR_2026.search(s):  pts -= 2
    return pts


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


def links_in(text, base):
    out = []
    for m in re.finditer(r'href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                         text, re.S | re.I):
        u = html.unescape(m.group(1)).strip()
        lab = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
        if u.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        out.append((urllib.parse.urljoin(base, u), html.unescape(lab)))
    return out


def probe(args):
    county, site = args
    hits, tried = [], []
    base = site.rstrip("/")

    def add(u, lab, src):
        hits.append((score(u, lab), u, lab, src))

    # --- WordPress REST: the uploads table, link or no link.
    for term in TERMS:
        u = (f"{base}/wp-json/wp/v2/media?per_page=60&search="
             + urllib.parse.quote(term))
        try:
            body = get(u)
            tried.append(("wp-json", term, "ok"))
            for item in json.loads(body):
                link = item.get("source_url") or ""
                title = ((item.get("title") or {}).get("rendered")
                         or item.get("slug") or "")
                if link:
                    add(link, title, "wp-json")
        except json.JSONDecodeError:
            tried.append(("wp-json", term, "not json"))
        except Exception as e:
            tried.append(("wp-json", term, e.__class__.__name__))

    # --- eGov document center, asked for everything.
    for u in (f"{base}/egov/apps/document/center.egov?view=all",
              f"{base}/egov/apps/document/center.egov?view=search"
              f"&keyword=precinct"):
        try:
            body = get(u)
            tried.append(("egov", u.split("?")[-1][:18], "ok"))
            for lu, lab in links_in(body, u):
                if "center.egov" in lu or DOC.search(lu):
                    add(lu, lab, "egov")
        except Exception as e:
            tried.append(("egov", "", e.__class__.__name__))

    # --- CivicPlus document center search.
    for term in ("precinct", "2026"):
        u = (f"{base}/DocumentCenter/Home/Search?searchText="
             + urllib.parse.quote(term))
        try:
            body = get(u)
            tried.append(("civicplus", term, "ok"))
            for lu, lab in links_in(body, u):
                if "/DocumentCenter/View/" in lu:
                    add(lu, lab, "civicplus")
        except Exception as e:
            tried.append(("civicplus", term, e.__class__.__name__))

    # --- WordPress / generic site search.
    for term in ("precinct+results", "2026+general+election"):
        u = f"{base}/?s={term}"
        try:
            body = get(u)
            tried.append(("site-search", term, "ok"))
            for lu, lab in links_in(body, u):
                if DOC.search(lu) or RESULTS.search(lab):
                    add(lu, lab, "site-search")
        except Exception as e:
            tried.append(("site-search", term, e.__class__.__name__))

    # Keep only plausible candidates, best first, deduplicated by URL.
    best, seen = [], set()
    for sc, u, lab, src in sorted(hits, key=lambda h: -h[0]):
        if sc < 6 or u in seen:
            continue
        seen.add(u)
        best.append((sc, u, lab, src))
    return county, site, best[:6], tried


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--workers", type=int, default=8)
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
    print(f"probing {len(todo)} counties", flush=True)

    rows = []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for county, site, best, tried in ex.map(probe, todo):
            ok = sum(1 for _, _, s in tried if s == "ok")
            mark = "OK " if best and best[0][0] >= 9 else ("~  " if best
                                                           else "-- ")
            top = f"{best[0][0]} {best[0][1][:88]}" if best else "nothing"
            print(f"{mark}{county:13s} endpoints={ok:<2} {top}", flush=True)
            if not best:
                rows.append({"county": county, "site": site, "rank": 0,
                             "score": "", "url": "", "label": "", "source": "",
                             "endpoints_ok": ok})
            for i, (sc, u, lab, src) in enumerate(best, 1):
                rows.append({"county": county, "site": site, "rank": i,
                             "score": sc, "url": u, "label": lab[:160],
                             "source": src, "endpoints_ok": ok})

    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["county", "site", "rank", "score",
                                           "url", "label", "source",
                                           "endpoints_ok"])
        w.writeheader()
        w.writerows(rows)
    got = len({r["county"] for r in rows if r["url"]})
    print(f"\n{got}/{len(todo)} counties produced a candidate -> {a.out}")


if __name__ == "__main__":
    main()
