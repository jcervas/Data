#!/usr/bin/env python3
"""Re-pull Nebraska's precinct-level US House export into _raw/NE/.

The export is an ASP.NET __doPostBack on the per-race results view, not a GET
URL and not linked from the Results Media page. This replays it.

Run:  python3 -I NE_fetch.py [YYYYMMDD]

Writes NE_CG_CD0{1,2,3}_precinct_<stamp>.xlsx and
NE_CG_district_totals_<stamp>.csv, then re-point NE_build.py at them.
After the Board of State Canvassers certifies (fourth Monday after the
election, Neb. Rev. Stat. 32-1037 -- 2026-11-30 for this election) the same
postback should return official numbers.
"""
import datetime
import html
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


def main():
    stamp = sys.argv[1] if len(sys.argv) > 1 else \
        datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    os.makedirs(RAW, exist_ok=True)
    op = opener()

    out = os.path.join(RAW, f"NE_CG_district_totals_{stamp}.csv")
    with open(out, "wb") as fh:
        fh.write(op.open(TOTALS).read())
    print("wrote", out)

    page = op.open(PAGE).read().decode("utf-8", "replace")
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
        r = op.open(req)
        body = r.read()
        ctype = r.headers.get("Content-Type", "")
        disp = r.headers.get("Content-Disposition", "")
        if "spreadsheetml" not in ctype:
            raise SystemExit(f"CD{d}: expected xlsx, got {ctype!r} / {disp!r}. "
                             f"The postback target or the hidden-field set "
                             f"probably changed; re-read the page's "
                             f"export-button markup.")
        out = os.path.join(RAW, f"NE_CG_CD0{d}_precinct_{stamp}.xlsx")
        with open(out, "wb") as fh:
            fh.write(body)
        print(f"wrote {out}  ({len(body)} bytes, {disp})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
