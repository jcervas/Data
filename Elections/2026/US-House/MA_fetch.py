#!/usr/bin/env python3
"""MA 2026 US House: fetch certified ward/precinct CSVs from ElectionStats (PD43+).

Usage (from US-House/):  python3 -I MA_fetch.py [--raw _raw/MA]

Massachusetts publishes no election-night results; the Elections Division
loads CERTIFIED results into ElectionStats (electionstats.state.ma.us, nav
section "Certified Election Results").  One CSV per contest:

    /elections/download/<election_id>/precincts_include:1/

The nine US House contest ids are DISCOVERED every run from the site's own
search page, one request, filtered by date and office:

    /elections/search/year_from:2026/year_to:2026/office_id:5/stage:General

(office_id 5 = U.S. House).  Each result row carries the id, "U.S. House",
"<N>th Congressional" and "General Election"; the script requires exactly
one row per district 1-9 and never enumerates ids.  On 2026-11-26 the ids were
CD1 173553, CD2 173571, CD3 173537, CD4 173600, CD5 173582, CD6 173565,
CD7 173639, CD8 173528, CD9 173546 (recorded, not used).

Every request is serial, >= 1.2 s apart, logged with status / bytes / first
bytes; each CSV must start with 'City/Town' and contain a TOTALS row, or the
run fails.  A 403 or challenge stops the run (no workarounds).

Writes _raw/MA/<UTC stamp>/ (search.html, MA_CD<d>_<id>.csv, manifest.json,
fetch_log.txt) and points _raw/MA/latest.txt at it.
"""
import argparse, datetime as dt, hashlib, html, json, os, re, sys, time
import urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "https://electionstats.state.ma.us"
SEARCH = HOST + "/elections/search/year_from:2026/year_to:2026/office_id:5/stage:General"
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
        with urllib.request.urlopen(req, timeout=180) as r:
            body, code, hdr = r.read(), r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        body, code, hdr = e.read(), e.code, dict(e.headers)
    _last[0] = time.time()
    line = f"{now()} {code} {len(body):>9}B {hdr.get('Content-Type','')[:34]:<34} {body[:12]!r} {url}"
    print(line, flush=True); LOG.append(line)
    if code in (403, 429) or b"captcha" in body[:5000].lower():
        raise SystemExit(f"BLOCKED ({code}) at {url}; recorded, not worked around")
    if code != 200 or not body:
        raise SystemExit(f"HTTP {code} / empty body at {url}")
    return body, hdr


def ordinal_district(s):
    m = re.fullmatch(r"(\d+)(st|nd|rd|th) Congressional", s.strip())
    return int(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "MA"))
    a = ap.parse_args()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(a.raw, stamp); os.makedirs(snap)
    started = now()

    body, _ = get(SEARCH)
    open(os.path.join(snap, "search.html"), "wb").write(body)
    s = body.decode("utf-8", "replace")
    ids = {}
    for m in re.finditer(r'<tr id="election-id-(\d+)"[^>]*>(.*?)</td>\s*<td class="candidates_container_cell', s, flags=re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>|\s+", " ", c)).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", m.group(2) + "</td>", flags=re.S)]
        if len(cells) < 4 or cells[0] != "2026" or cells[1] != "U.S. House" or cells[3] != "General Election":
            raise SystemExit(f"unexpected search row {m.group(1)}: {cells}")
        d = ordinal_district(cells[2])
        if d is None or d in ids:
            raise SystemExit(f"bad / duplicate district in row {m.group(1)}: {cells}")
        ids[d] = m.group(1)
    if sorted(ids) != list(range(1, 10)):
        raise SystemExit(f"expected one 2026 general US House contest per CD 1-9, found {ids}")
    print("contest ids:", ids)

    files = {}
    for d in range(1, 10):
        url = f"{HOST}/elections/download/{ids[d]}/precincts_include:1/"
        b, hdr = get(url)
        txt = b.decode("utf-8-sig", "replace")
        if not txt.startswith("City/Town") or "\nTOTALS" not in txt:
            raise SystemExit(f"CD{d}: not the precinct CSV: {b[:80]!r}")
        name = f"MA_CD{d}_{ids[d]}.csv"
        open(os.path.join(snap, name), "wb").write(b)
        files[d] = {"election_id": ids[d], "url": url, "file": name, "bytes": len(b),
                    "rows": txt.count("\n"), "content_disposition": hdr.get("Content-Disposition"),
                    "sha256": hashlib.sha256(b).hexdigest()}
    json.dump({"state": "MA", "retrieved": started, "finished": now(), "search_url": SEARCH,
               "files": files}, open(os.path.join(snap, "manifest.json"), "w"), indent=2)
    open(os.path.join(snap, "fetch_log.txt"), "w").write("\n".join(LOG) + "\n")
    open(os.path.join(a.raw, "latest.txt"), "w").write(stamp + "\n")
    print(f"snapshot {snap}\nnext: python3 -I MA_build.py && python3 -I validate.py MA")


if __name__ == "__main__":
    main()
