#!/usr/bin/env python3
"""AL 2026 US House: fetch the SoS precinct-level results ZIP into _raw/AL/<stamp>/.

Usage (from US-House/):  python3 -I AL_fetch.py [--raw _raw/AL]

Source: the Elections Division "Data Downloads" page

    https://www.sos.alabama.gov/alabama-votes/voter/election-data

The ZIP's href is taken from that page every run, from the table row whose
description is "2026 General Election Results - Precinct Level" (on
2026-11-26: /sites/default/files/election-data/2026-11/
2026GeneralElectionPrecinctResults.zip, 1,032,122 bytes, Last-Modified
2026-11-16 22:53:11 GMT; 67 county .xls inside).  The ZIP is stored exactly as
served (never unpacked into _raw); AL_build.py reads it in place.

Requests are serial, >= 1.2 s apart, logged with status, bytes and first
bytes; the ZIP must start with PK, open, and hold 67 .xls members, or the run
fails.  A 403 / challenge stops the run (no workarounds).

It also saves the State Canvassing Board's certification PDF (link "State
Certification of General Election Results" on the 2026 election-information
page; certified 2026-11-23; a 220-page scan with no text layer) for
provenance.  Nothing is parsed from it.
"""
import argparse, datetime as dt, hashlib, html, io, json, os, re, sys, time, zipfile
import urllib.request, urllib.error, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = "https://www.sos.alabama.gov/alabama-votes/voter/election-data"
ROW_TEXT = "2026 General Election Results - Precinct Level"
INFO = "https://www.sos.alabama.gov/alabama-votes/voter/election-information/2026"
CERT_TEXT = "State Certification of General Election Results"
CERT_HREF = "2026StateCertificationofGeneralElectionResults"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
LOG, _last = [], [0.0]


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get(url):
    w = 1.2 - (time.time() - _last[0])
    if w > 0: time.sleep(w)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            body, code, hdr = r.read(), r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        body, code, hdr = e.read(), e.code, dict(e.headers)
    _last[0] = time.time()
    line = f"{now()} {code} {len(body):>9}B {hdr.get('Content-Type','')[:30]:<30} {body[:8]!r} {url}"
    print(line, flush=True); LOG.append(line)
    if code in (403, 429) or b"captcha" in body[:5000].lower() or b"cf-chl" in body[:5000]:
        raise SystemExit(f"BLOCKED ({code}) at {url}; recorded, not worked around")
    if code != 200 or not body:
        raise SystemExit(f"HTTP {code} / empty body at {url}")
    return body, hdr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "AL"))
    a = ap.parse_args()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(a.raw, stamp); os.makedirs(snap)
    started = now()
    page, _ = get(PAGE)
    open(os.path.join(snap, "election-data.html"), "wb").write(page)
    s = page.decode("utf-8", "replace")
    hits = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", s, flags=re.S):
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", row))).strip()
        if ROW_TEXT in text:
            hits += re.findall(r'href="([^"]+\.zip)"', row)
    if len(hits) != 1:
        raise SystemExit(f"expected one ZIP in the row {ROW_TEXT!r}, found {hits}")
    url = urllib.parse.urljoin(PAGE, html.unescape(hits[0]))
    body, hdr = get(url)
    if body[:2] != b"PK":
        raise SystemExit("not a ZIP")
    z = zipfile.ZipFile(io.BytesIO(body))
    if z.testzip() is not None:
        raise SystemExit("corrupt ZIP member")
    xls = [n for n in z.namelist() if n.lower().endswith(".xls")]
    if len(xls) != 67:
        raise SystemExit(f"{len(xls)} .xls members, expected 67 counties")
    name = urllib.parse.unquote(url.rsplit("/", 1)[1])
    open(os.path.join(snap, name), "wb").write(body)
    # the State Canvassing Board certification (scanned PDF, no text layer).  Kept as
    # served for provenance only: AL_build.py never reads numbers from it; its
    # CERTIFIED table was read off pages 21-33 by eye and is only a check.
    cert = None
    ipage, _ = get(INFO)
    open(os.path.join(snap, "election-information-2026.html"), "wb").write(ipage)
    ch = [m.group(1) for m in re.finditer(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', ipage.decode("utf-8", "replace"), flags=re.S)
          if CERT_TEXT in re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))) and CERT_HREF in m.group(1)]
    if len(ch) == 1:
        curl = urllib.parse.urljoin(INFO, html.unescape(ch[0]))
        cb, chdr = get(curl)
        if cb[:4] != b"%PDF":
            raise SystemExit("certification link did not return a PDF")
        cname = urllib.parse.unquote(curl.rsplit("/", 1)[1])
        open(os.path.join(snap, cname), "wb").write(cb)
        cert = {"url": curl, "file": cname, "bytes": len(cb), "last_modified": chdr.get("Last-Modified"),
                "sha256": hashlib.sha256(cb).hexdigest()}
    else:
        print(f"WARNING: certification PDF link not found uniquely ({ch}); continuing without it")
    json.dump({"state": "AL", "retrieved": started, "finished": now(), "page": PAGE, "certification": cert,
               "zip": {"url": url, "file": name, "bytes": len(body), "etag": hdr.get("ETag"),
                       "last_modified": hdr.get("Last-Modified"),
                       "sha256": hashlib.sha256(body).hexdigest(),
                       "members": [(i.filename, i.file_size, "%04d-%02d-%02dT%02d:%02d:%02d" % i.date_time)
                                   for i in z.infolist()]}},
              open(os.path.join(snap, "manifest.json"), "w"), indent=2)
    open(os.path.join(snap, "fetch_log.txt"), "w").write("\n".join(LOG) + "\n")
    open(os.path.join(a.raw, "latest.txt"), "w").write(stamp + "\n")
    print(f"snapshot {snap} ({len(xls)} county workbooks)\nnext: python3 -I AL_build.py && python3 -I validate.py AL")


if __name__ == "__main__":
    main()
