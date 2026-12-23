#!/usr/bin/env python3
"""Re-pull Nebraska's precinct-level US House export into _raw/NE/.

The export is an ASP.NET __doPostBack on the per-race results view, not a GET
URL and not linked from the Results Media page. This replays it.

Run:  python3 -I NE_fetch.py [stamp]        # default stamp: UTC YYYYMMDDTHHMMZ

Writes NE_CG_CD0{1,2,3}_precinct_<stamp>.xlsx, NE_CG_district_totals_<stamp>.csv
and NE_meta_<stamp>.json (retrieved time, the page's own Unofficial/Official
label and "last updated" stamp, per-request log), then points _raw/NE/LATEST at
<stamp>; NE_build.py reads LATEST by default. Refuses to overwrite an existing
stamp, so the Nov 7 files (stamp 20261107) are never touched. Serial, >= 1.1 s
between requests; each response is checked for content (PK magic for xlsx,
a CSV header plus rows for the totals), not just status.
After the Board of State Canvassers certifies (fourth Monday after the
election, Neb. Rev. Stat. 32-1037 -- 2026-11-30 for this election) the same
postback should return official numbers.
"""
import datetime
import html
import json
import time
import os
import re
import sys
import urllib.parse
import urllib.request
import http.cookiejar

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "NE")
PAGE = "https://electionresults.nebraska.gov/resultsSW.aspx?type=CG&map=DIST"
TOTALS = ("https://electionresults.nebraska.gov/resultsCSV.aspx"
          "?text=All&type=CG&map=DIST")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = [
    ("User-Agent", UA),
    ("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"),
    ("Accept-Language", "en-US,en;q=0.9"),
    ("Referer", PAGE),
]


def opener():
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = list(HEADERS)
    return op


def form_fields(page_html):
    """Every hidden/text field of form1, echoed back as ASP.NET requires."""
    form = page_html[page_html.find("<form"):page_html.rfind("</form>")]
    data = {}
    for m in re.finditer(r"<input\b[^>]*>", form):
        s = m.group(0)
        t = re.search(r'type="([^"]*)"', s)
        t = t.group(1) if t else "text"
        if t in ("button", "submit", "image", "reset", "checkbox", "radio"):
            continue
        n = re.search(r'name="([^"]*)"', s)
        if not n:
            continue
        v = re.search(r'value="([^"]*)"', s)
        data[html.unescape(n.group(1))] = html.unescape(v.group(1)) if v else ""
    return data


LOG = []


def logged(op, req, what):
    time.sleep(1.1)
    r = op.open(req, timeout=180)
    body = r.read()
    LOG.append({"what": what, "status": r.status, "bytes": len(body),
                "first_bytes": body[:2].decode("latin-1"),
                "content_type": r.headers.get("Content-Type", "")})
    print(f"  [{r.status}] {len(body):>8} first={body[:2]!r} {what}")
    return r, body


def main():
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = sys.argv[1] if len(sys.argv) > 1 else now.strftime("%Y%m%dT%H%MZ")
    os.makedirs(RAW, exist_ok=True)
    if os.path.exists(os.path.join(RAW, f"NE_CG_district_totals_{stamp}.csv")):
        raise SystemExit(f"stamp {stamp} already exists in {RAW}; refusing to overwrite")
    op = opener()

    _r, body = logged(op, TOTALS, "resultsCSV district totals")
    lines = body.decode("utf-8-sig", "replace").splitlines()
    if not lines or not lines[0].startswith("RaceID") or len(lines) < 4:
        raise SystemExit(f"district totals CSV is empty or not the expected shape: {lines[:2]}")
    out = os.path.join(RAW, f"NE_CG_district_totals_{stamp}.csv")
    with open(out, "wb") as fh:
        fh.write(body)
    print("wrote", out, f"({len(lines) - 1} rows)")

    _r, body = logged(op, PAGE, "resultsSW CG page")
    page = body.decode("utf-8", "replace")
    with open(os.path.join(RAW, f"NE_resultsSW_CG_{stamp}.html"), "wb") as fh:
        fh.write(body)
    txt = re.sub(r"<[^>]+>", "|", re.sub(r"<script.*?</script>", " ", page, flags=re.S))
    txt = re.sub(r"\s*\|[\s|]*", "|", txt)
    lab = re.search(r"\|((?:Un)?[Oo]fficial Results)\|", txt)
    upd = re.search(r"[Ll]ast [Uu]pdated:?\|?\s*([^|]+)\|", txt)   # NE prints none (11/26)
    meta = {"retrieved": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "stamp": stamp,
            "page_label": lab.group(1) if lab else None,
            "results_last_updated": upd.group(1).strip() if upd else None,
            "hidElectionDate": (re.search(r'id="hidElectionDate" value="([^"]*)"', page) or [None, None])[1]}
    print(f"  page: {meta['page_label']!r}, last updated {meta['results_last_updated']!r}, "
          f"election {meta['hidElectionDate']!r}")
    base = form_fields(page)
    # sanity: the three "Precinct Level" buttons must still be there
    buttons = re.findall(r'name="([^"]*)"[^>]*class="export-button"'
                         r'[^>]*value="Precinct Level"', page)
    print("precinct-level buttons found:", buttons)

    for i, d in enumerate((1, 2, 3)):
        target = f"ctl00$MainContent$rptRace$ctl0{i}$ctl00"
        data = dict(base)
        data["__EVENTTARGET"] = target
        data["__EVENTARGUMENT"] = ""
        req = urllib.request.Request(
            PAGE, data=urllib.parse.urlencode(data).encode(),
            headers=dict(HEADERS + [
                ("Content-Type", "application/x-www-form-urlencoded"),
                ("Origin", "https://electionresults.nebraska.gov")]))
        r, body = logged(op, req, f"CD{d} Precinct Level postback")
        ctype = r.headers.get("Content-Type", "")
        disp = r.headers.get("Content-Disposition", "")
        if "spreadsheetml" not in ctype or body[:2] != b"PK":
            raise SystemExit(f"CD{d}: expected xlsx, got {ctype!r} / {disp!r}. "
                             f"The postback target or the hidden-field set "
                             f"probably changed; re-read the page's "
                             f"export-button markup.")
        out = os.path.join(RAW, f"NE_CG_CD0{d}_precinct_{stamp}.xlsx")
        with open(out, "wb") as fh:
            fh.write(body)
        print(f"wrote {out}  ({len(body)} bytes, {disp})")
    meta["log"] = LOG
    with open(os.path.join(RAW, f"NE_meta_{stamp}.json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    with open(os.path.join(RAW, "LATEST"), "w") as fh:
        fh.write(stamp + "\n")
    print(f"LATEST -> {stamp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
