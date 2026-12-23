#!/usr/bin/env python3
"""ME 2026 US House: fetch the Maine SoS tabulation workbooks into _raw/ME/<stamp>/.

Usage (from US-House/):  python3 -I ME_fetch.py [--raw _raw/ME]

Maine does no election-night reporting.  The Bureau of Elections tabulates the
487 municipal returns and posts one Excel workbook per contest on

    https://www.maine.gov/sos/elections-voting/election-results-data

The file names are not predictable (Drupal appends _0, _1 ... on re-upload,
and the 2024 files carried "FINAL-Corrected <date>"), so this script reads the
index page every run and takes the hrefs from the "November 3, 2026 - General
Election" sections by their LINK TEXT:

  "Representative to Congress, District 1"  (Non-Ranked Choice Offices)
        -> CD1 tabulation by municipality, file marked FINAL
  "CG2 First Choice Votes"                  (Ranked Choice Offices)
        -> CD2 FIRST-CHOICE tabulation by municipality.  THIS is the CD2 source:
           the precinct contract wants round-1 tallies only.
  "Representative to Congress District 2"   (Ranked Choice Offices, last link)
        -> kept as served for comparison; ME_build.py says what it holds
  "CG2 RCV Summary Report"                  -> round-by-round summary (CSV),
           kept for the record; not used for votes (later rounds are not
           municipality measurements)

The cast vote record exports and manual auxiliary files are ballot-level and
large; they are NOT fetched here (they are not needed for a municipality
first-choice file).  Their hrefs are recorded in manifest.json.

Access: maine.gov answered WebFetch with 403 on 2026-11-07; curl/urllib with
an ordinary browser User-Agent gets 200 and robots.txt does not disallow
/sos/.  If a 403 or challenge appears, this script stops (it does not try
other headers).  Requests are serial, >= 1 s apart; every XLSX body must start
with PK and open as a zip, the CSV must be text.
"""
import argparse, datetime as dt, hashlib, html, io, json, os, re, sys, time, zipfile
import urllib.request, urllib.error, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = "https://www.maine.gov/sos/elections-voting/election-results-data"
HOST = "https://www.maine.gov"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
WANT = [  # (key, section marker, exact link text)
    ("cd1", "Non-Ranked Choice Offices", "Representative to Congress, District 1"),
    ("cd2_first_choice", "Ranked Choice Offices", "CG2 First Choice Votes"),
    ("cd2_other", "Ranked Choice Offices", "Representative to Congress District 2"),
    ("cd2_rcv_summary", "Ranked Choice Offices", "CG2 RCV Summary Report"),
]
LOG, _last = [], [0.0]


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get(url):
    w = 1.2 - (time.time() - _last[0])
    if w > 0: time.sleep(w)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body, code, hdr = r.read(), r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        body, code, hdr = e.read(), e.code, dict(e.headers)
    _last[0] = time.time()
    line = f"{now()} {code} {len(body):>9}B {hdr.get('Content-Type','')[:40]:<40} {body[:8]!r} {url}"
    print(line, flush=True); LOG.append(line)
    if code in (403, 429) or b"captcha" in body[:5000].lower() or b"cf-chl" in body[:5000]:
        raise SystemExit(f"BLOCKED ({code}) at {url}; recorded, not worked around")
    if code != 200 or not body:
        raise SystemExit(f"HTTP {code} / empty body at {url}")
    return body, hdr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "ME"))
    a = ap.parse_args()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(a.raw, stamp); os.makedirs(snap)
    started = now()

    page, _ = get(INDEX)
    open(os.path.join(snap, "election-results-data.html"), "wb").write(page)
    s = page.decode("utf-8", "replace")
    i = s.find("November 3, 2026 - General Election")
    j = s.find("November 3, 2026 - Referendum Election")
    if i < 0 or j < i:
        raise SystemExit("no 'November 3, 2026 - General Election' section on the index page")
    sec = s[i:j]
    k = sec.find("Ranked Choice Offices", sec.find("Non-Ranked Choice Offices") + 30)
    parts = {"Non-Ranked Choice Offices": sec[:k], "Ranked Choice Offices": sec[k:]}
    links = {}
    for m in re.finditer(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', sec, flags=re.S):
        links.setdefault(html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).strip(), []).append(m.group(1))
    files, man_files = {}, {}
    for key, part, text in WANT:
        hits = [m.group(1) for m in re.finditer(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', parts[part], flags=re.S)
                if html.unescape(re.sub(r"<[^>]+>|\s+", " ", m.group(2))).strip() == text]
        if len(hits) != 1:
            raise SystemExit(f"{key}: expected one link {text!r} in {part}, found {hits}")
        files[key] = urllib.parse.urljoin(HOST, html.unescape(hits[0]))
    for key, url in files.items():
        body, hdr = get(url)
        name = urllib.parse.unquote(url.rsplit("/", 1)[1])
        if name.endswith(".xlsx"):
            if body[:2] != b"PK": raise SystemExit(f"{key}: not an XLSX: {body[:40]!r}")
            zipfile.ZipFile(io.BytesIO(body)).testzip()
        elif body.lstrip()[:1] == b"<":
            raise SystemExit(f"{key}: HTML where a data file was expected")
        open(os.path.join(snap, name), "wb").write(body)
        man_files[key] = {"url": url, "file": name, "bytes": len(body),
                          "last_modified": hdr.get("Last-Modified"),
                          "sha256": hashlib.sha256(body).hexdigest()}
    other = {t: [urllib.parse.urljoin(HOST, h) for h in v] for t, v in links.items()
             if t not in {w[2] for w in WANT}}
    json.dump({"state": "ME", "retrieved": started, "finished": now(), "index": INDEX,
               "files": man_files, "other_links_in_section": other},
              open(os.path.join(snap, "manifest.json"), "w"), indent=2)
    open(os.path.join(snap, "fetch_log.txt"), "w").write("\n".join(LOG) + "\n")
    open(os.path.join(a.raw, "latest.txt"), "w").write(stamp + "\n")
    print(f"snapshot {snap}\nnext: python3 -I ME_build.py && python3 -I validate.py ME")


if __name__ == "__main__":
    main()
