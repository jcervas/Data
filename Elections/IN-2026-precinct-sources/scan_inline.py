#!/usr/bin/env python3
"""Look for results printed INTO a page rather than linked from it.

Bartholomew cost three passes and a wrong entry in the tracker because of
this. Its 2026 general results are on `clerk.html`, behind a tab, as an EMS
HTML export pasted into the page body. There is no PDF, no document link, no
"Election Results" anchor -- nothing for a link-following crawler to follow,
and nothing on the homepage to see. Every crawler here reported the county as
having no results page, correctly and uselessly.

So this pass ignores links entirely and reads the TEXT. It fetches each
county's plausible clerk and election pages and looks for the things a results
table says and a navigation page never does: the EMS report headers, the
`IN<CCC>G26` election code, the statistics block every Indiana report prints,
and the vote-center reporting roll-call that tells you a county reports by
vote center rather than by precinct.

What it finds is graded, because the distinction that matters is not
"results/no results" but which KIND:

    precinct   a precinct report -- the deliverable
    summary    a countywide Election Summary -- real results, wrong shape
    votecenter reports by vote center; a precinct breakdown may not exist
    none       nothing results-shaped in the text

    ./scan_inline.py [--only Shelby,Clinton] [--workers 8]
"""
import argparse, concurrent.futures as cf, csv, html, os, re, ssl, sys
import urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
INVENTORY = os.path.join(HERE, "in_2026_precinct_sources.csv")
SITES = os.path.join(HERE, "county_sites_resolved.csv")
OUT = os.path.join(HERE, "inline_scan.csv")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# Pages a county is likely to print results into.
PATHS = ["", "clerk", "clerk.html", "elections", "election", "election-results",
         "elections.html", "voter-registration", "departments/clerk",
         "county-clerk", "clerk-of-courts", "election-board",
         "voting-and-elections/election-results", "209/Election-Results"]

PRECINCT_RPT = re.compile(r"Precinct\s+Summary\s+Report|Precinct\s+Results\s+Report"
                          r"|Results?\s+by\s+Precinct|Precinct[- ]Level\s+Results", re.I)
SUMMARY_RPT = re.compile(r"Election\s+Summary\s+Report|Summary\s+Results\s+Report"
                         r"|ElectionSummary", re.I)
VOTECENTER = re.compile(r"vote\s*cent(er|re)s?\s*(reporting|status)"
                        r"|cent(er|re)s?\s+reporting", re.I)
CODE_G26 = re.compile(r"\bIN[A-Z]{3}G26\b")
# The statistics block every Indiana EMS report prints, in any of its spellings.
STATS = re.compile(r"(REGISTERED\s+VOTERS|Ballots\s+Cast|VOTER\s+TURNOUT|PUBLIC\s+COUNT)",
                   re.I)
UNOFFICIAL = re.compile(r"unofficial\s+results|\*\*\s*UNOFFICIAL", re.I)
NOV_2026 = re.compile(r"(nov(ember)?\.?\s*3,?\s*2026|11[-/.]0?3[-/.]2026|2026\s+General)", re.I)


def text_of(body):
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<br\s*/?>|</(p|div|tr|h\d|td|li)>", "\n", body, flags=re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"[ \t]+", " ", html.unescape(body))


def get(url, timeout=18):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        return r.read(2_000_000).decode("utf-8", "replace")


def grade(txt):
    """Which kind of results, if any, is printed on this page."""
    has_stats = bool(STATS.search(txt))
    if PRECINCT_RPT.search(txt) and has_stats:
        return "precinct"
    if VOTECENTER.search(txt):
        return "votecenter"
    if (SUMMARY_RPT.search(txt) or CODE_G26.search(txt)) and has_stats:
        return "summary"
    if UNOFFICIAL.search(txt) and has_stats:
        return "summary"
    return "none"


def scan(args):
    county, site = args
    base = site.rstrip("/")
    best = ("none", "", "")
    rank = {"precinct": 3, "votecenter": 2, "summary": 1, "none": 0}
    for p in PATHS:
        url = f"{base}/{p}" if p else base + "/"
        try:
            txt = text_of(get(url))
        except Exception:
            continue
        g = grade(txt)
        if g == "none":
            continue
        # Keep a little of the evidence so the grade can be checked by hand.
        m = (PRECINCT_RPT.search(txt) or VOTECENTER.search(txt)
             or SUMMARY_RPT.search(txt) or CODE_G26.search(txt)
             or UNOFFICIAL.search(txt))
        snip = ""
        if m:
            s = max(0, m.start() - 60)
            snip = re.sub(r"\s+", " ", txt[s:m.end() + 140]).strip()
        fresh = "2026" if NOV_2026.search(txt) else "?"
        if rank[g] > rank[best[0]]:
            best = (g, url, f"[{fresh}] {snip}")
        if g == "precinct":
            break
    return county, site, best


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
    print(f"reading the text of {len(todo)} counties' pages", flush=True)

    rows = []
    for county, site, (g, url, snip) in \
            cf.ThreadPoolExecutor(max_workers=a.workers).map(scan, todo):
        mark = {"precinct": "OK ", "votecenter": "VC ", "summary": "~  ",
                "none": "-- "}[g]
        print(f"{mark}{county:13s} {g:11s} {url[:70]}", flush=True)
        if snip:
            print(f"      {snip[:150]}", flush=True)
        rows.append({"county": county, "site": site, "kind": g,
                     "page": url, "evidence": snip[:300]})
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["county", "site", "kind", "page",
                                           "evidence"])
        w.writeheader()
        w.writerows(rows)
    hit = sum(1 for r in rows if r["kind"] != "none")
    print(f"\n{hit}/{len(todo)} counties print something results-shaped "
          f"-> {a.out}")


if __name__ == "__main__":
    main()
