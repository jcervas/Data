#!/usr/bin/env python3
"""Find more counties posting a precinct report this folder can already read.

Three parsers live here -- the ES&S Electionware "Summary Results Report", the
Dominion "Statement of Votes Cast", and the Live Voter Turnout contest-by-
precinct export -- and the only way to know whether a county's PDF is one of
them, rather than the county-wide summary that sits next to it under a
near-identical name, is to parse it and see whether precinct sections come
out. So that is what this does: for every county not already fetched, it walks
the results page for PDF links, downloads the plausible ones, and tries each
parser on each.

A hit prints the line to paste into `pdf_sources.json`. It is worth re-running
after certification, when counties replace the unofficial file with the
official one and some post a precinct report for the first time.

    python3 probe_pdf.py [--only Butler,Dauphin] [--all] [--workers 6]

`--all` probes every county with a known site, not just the ones whose probe
row already looks like a results page.
"""
import argparse
import concurrent.futures as cf
import csv
import html
import json
import os
import re
import tempfile
import urllib.parse
import urllib.request

import electionware_pdf
import fetch_lvt
import hart_pdf
import sovc_pdf

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
# A link worth a download: it says precinct/district detail, or it says 2026
# general results. Anything else is not worth the bytes.
WANT = re.compile(r"precinct|by[-_ ]?district|statement of vote|detail"
                  r"|unofficial|official|general", re.I)
GOOD = re.compile(r"precinct|detail|by[-_ ]?district|statement of vote", re.I)
PDFISH = re.compile(r"\.pdf(\?|$)|DocumentCenter/View|getmedia/", re.I)
SKIP = re.compile(r"^(mailto:|tel:|javascript:|#)", re.I)


def get(url, limit=30_000_000):
    req = urllib.request.Request(encode(url), headers={
        "User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.geturl(), (r.headers.get("Content-Type") or "").lower(), \
            r.read(limit)


def encode(url):
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(p._replace(
        path=urllib.parse.quote(p.path, safe="/%:@&=+$,;~!*'()"),
        query=urllib.parse.quote(p.query, safe="/%:@&=+$,;?~!*'()")))


def candidates(page_url, body):
    """PDF-ish links on a results page, the precinct-looking ones first."""
    out = []
    for m in re.finditer(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', body,
                         re.S | re.I):
        href = html.unescape(m.group(1).strip())
        if SKIP.search(href):
            continue
        text = re.sub(r"\s+", " ", html.unescape(
            re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        url = urllib.parse.urljoin(page_url, href)
        if PDFISH.search(url) and WANT.search(url + " " + text):
            out.append((0 if GOOD.search(url + " " + text) else 1, url, text))
    out.sort(key=lambda t: t[0])
    seen, uniq = set(), []
    for _, url, text in out:
        if url not in seen:
            seen.add(url)
            uniq.append((url, text))
    return uniq[:8]


# What each parser's own report looks like, so a PDF is only handed to the
# parser written for it.
# The third item says whether the parser can check itself from the file alone.
# Electionware and Dominion print their own totals rows; Live Voter Turnout
# does not -- its check needs the county's separate summary export -- so a
# hit there is reported with no verdict rather than a vacuous zero.
# Hart is tried before Dominion: both title a report "Statement of Votes
# Cast", and hart_pdf.is_hart tells them apart by Hart's "Reg."/"Voters"
# column header. hart_pdf reads its cross-tab from the PDF's word boxes, so it
# is handed the file rather than the text (WANTS_PDF).
PARSERS = [
    ("electionware", re.compile(r"Summary Results Report").search,
     electionware_pdf, True),
    ("hart", hart_pdf.is_hart, hart_pdf, True),
    ("sovc", re.compile(r"Statement of Votes Cast").search, sovc_pdf, True),
    ("lvt", re.compile(r"Summary Report Contest by \w+").search, fetch_lvt,
     False),
]


def try_pdf(county, url, label):
    """Try every parser on one PDF. -> (kind, precincts, gov, bad, stamp, …)."""
    try:
        _, ctype, blob = get(url)
    except Exception:
        return None
    if not blob.startswith(b"%PDF"):
        return None
    fd, path = tempfile.mkstemp(suffix=".pdf")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        text = electionware_pdf.to_text(path)
        return _try_parsers(county, label, text, path)
    except Exception:
        return None
    finally:
        os.unlink(path)


def _try_parsers(county, label, text, path):
    # Counties leave old reports up: Schuylkill's precinct PDF is the 2025
    # primary, Northumberland's the May 2026 primary. Every one of these
    # reports states its own election date, so ask it.
    if not re.search(r"(November|11)[\s/]+0?3[,/]?\s*2026", text):
        return None
    for kind, matches, mod, self_check in PARSERS:
        if not matches(text):
            continue
        src = path if getattr(mod, "WANTS_PDF", False) else text
        try:
            rows, _, stamp, warns = mod.parse(src, county)
        except Exception:
            continue
        if not rows:
            continue
        bad = -1
        if self_check:
            try:
                bad = len(mod.check(rows, src)[1])
            except Exception:
                bad = -1
        gov = sum(r["votes"] for r in rows
                  if re.search(r"governor", r["contest"], re.I))
        return (kind, len({r["precinct"] for r in rows}), gov, bad,
                stamp, label, len(warns))
    return None


def probe(row):
    county = row["county"]
    start = (row.get("data_url") or row.get("probed_url")
             or row.get("results_url") or row.get("elections_url")
             or row.get("site") or "").strip()
    if not start:
        return county, None, "no url"
    tries = []
    if PDFISH.search(start):
        tries.append((start, "the linked file"))
    try:
        final, ctype, blob = get(start)
        if "html" in ctype:
            tries += candidates(final, blob.decode("utf-8", "replace"))
    except Exception as exc:
        if not tries:
            return county, None, f"{type(exc).__name__} on fetch"
    for url, label in tries:
        got = try_pdf(county, url, label)
        if got:
            return county, (url,) + got, ""
    return county, None, f"{len(tries)} pdf(s), none is the precinct report"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    with open(os.path.join(HERE, "pa_2026_precinct_sources.csv"),
              newline="") as f:
        inv = {r["county"]: r for r in csv.DictReader(f)}
    with open(os.path.join(HERE, "pdf_sources.json")) as f:
        have = set(json.load(f)["sources"])

    rows = [r for c, r in sorted(inv.items())
            if c not in have and r["vendor"] not in
            ("clarity", "pa_enr_aspx", "electionware_pdf")
            and (args.all or r["results_url"] or r["elections_url"])]
    if args.only:
        want = {c.strip().lower() for c in args.only.split(",")}
        rows = [r for r in rows if r["county"].lower() in want]

    hits = {}
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for county, got, why in pool.map(probe, rows):
            if got:
                url, kind, precincts, gov, bad, stamp, label, warns = got
                hits[county] = url
                print(f"{county:<16}HIT  {kind:<13}{precincts:>4} precincts "
                      f"{gov:>8,} governor  "
                      f"{'n/a' if bad < 0 else bad} off {warns} warn  {stamp}"
                      f"  [{label}]", flush=True)
            else:
                print(f"{county:<16}--   {why}", flush=True)

    print(f"\n{len(rows)} probed, {len(hits)} with a precinct report one of "
          f"the parsers reads")
    for county in sorted(hits):
        print(f'    "{county}": "{hits[county]}",')


if __name__ == "__main__":
    main()
