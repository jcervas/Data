#!/usr/bin/env python3
"""Fetch Montana 2026 General per-county xlsx exports from electionresults.mt.gov.

Usage: python3 -I MT_fetch.py <outdir> [ctl_index ...]
"""
import html, http.cookiejar, os, re, sys, time, urllib.parse, urllib.request

BASE = "https://electionresults.mt.gov/ResultsExport.aspx"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HDRS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9", "Referer": BASE}

cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def get_page():
    r = urllib.request.Request(BASE, headers=HDRS)
    return op.open(r, timeout=60).read().decode("utf-8", "replace")


def hidden(t):
    f = {}
    for m in re.finditer(r'<input[^>]*type="hidden"[^>]*>', t, re.I):
        tag = m.group(0)
        n = re.search(r'name="([^"]+)"', tag)
        v = re.search(r'value="([^"]*)"', tag)
        if n:
            f[n.group(1)] = html.unescape(v.group(1)) if v else ""
    return f


def county_targets(t):
    """Return [(ctl, printed_name)] in page order."""
    out = []
    for m in re.finditer(
            r'__doPostBack\(&#39;(ctl00\$MainContent\$rptCountyExport\$ctl\d+\$LinkButton1)&#39;,&#39;&#39;\)">([^<]+)</a>',
            t):
        out.append((html.unescape(m.group(1)), html.unescape(m.group(2)).strip()))
    return out


def post(target, page):
    f = hidden(page)
    f["__EVENTTARGET"] = target
    f["__EVENTARGUMENT"] = ""
    data = urllib.parse.urlencode(f).encode()
    h = dict(HDRS)
    h["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(BASE, data=data, headers=h)
    resp = op.open(r, timeout=300)
    ct = resp.headers.get("Content-Type", "")
    cd = resp.headers.get("content-disposition", "")
    return resp.read(), ct, cd


def main():
    outdir = sys.argv[1]
    os.makedirs(outdir, exist_ok=True)
    page = get_page()
    tg = county_targets(page)
    print(f"{len(tg)} county targets on page", flush=True)
    want = sys.argv[2:]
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
                page = get_page()
                body, ct, cd = post(target, page)
                if "spreadsheetml" not in ct:
                    print(f"  ! {name}: Content-Type {ct!r} len {len(body)}", flush=True)
                    time.sleep(3 + 4 * attempt)
                    continue
                fn = re.search(r'filename="([^"]+)"', cd)
                fn = fn.group(1) if fn else f"{name}.xlsx"
                path = os.path.join(outdir, fn.replace(" ", "_"))
                with open(path, "wb") as fh:
                    fh.write(body)
                print(f"  ok {name:<16} -> {os.path.basename(path)} {len(body)} bytes", flush=True)
                manifest.append((target, name, fn, len(body)))
                ok = True
                break
            except Exception as e:
                print(f"  ! {name}: {type(e).__name__} {e}", flush=True)
                time.sleep(3 + 4 * attempt)
        if not ok:
            print(f"FAILED {name} ({target})", flush=True)
            manifest.append((target, name, None, 0))
        time.sleep(1.0)
    with open(os.path.join(outdir, "_manifest.tsv"), "w") as fh:
        fh.write("target\tpage_name\tfilename\tbytes\n")
        for row in manifest:
            fh.write("\t".join("" if x is None else str(x) for x in row) + "\n")
    bad = [m for m in manifest if not m[2]]
    print(f"\n{len(manifest)} jobs, {len(bad)} failed: {[m[1] for m in bad]}")


if __name__ == "__main__":
    main()
