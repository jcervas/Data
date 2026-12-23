#!/usr/bin/env python3
"""Fetch the Wyoming SoS 2026 general election result artifacts into _raw/WY/.

Standard library only.  Re-runnable: every run writes a new timestamped
snapshot under _raw/WY/snapshots/<stamp>/ and never overwrites an earlier one,
so the certified pull can be diffed against the unofficial pull it replaces.

WHY THIS SCRIPT MATTERS RIGHT NOW
---------------------------------
Wyoming publishes no API, no JSON feed, no Clarity/Scytl subsite and no
Enhanced Voting deployment.  The only election-night source is 23 per-county
PDFs, and four of them (Converse, Laramie, Lincoln, Park) are rendered with
Type3 fonts carrying no /ToUnicode map, so `pdftotext` returns mojibake and
they have to be decoded glyph by glyph (see WY_t3_decode.py).  That is a
fragile way to hold numbers.

The machine-readable replacement already has a name on the results page:
`2026_Wyoming_General_Results.zip`, described there as "the Microsoft Excel
spreadsheets of the official election results".  It 404s until the State
Canvassing Board certifies, due **Tue Nov 10, 2026** (W.S. 22-16-118; the SoS
2026 Election Calendar notes this is ahead of the statutory deadline because of
a federal holiday).  So the single most useful thing this script does today is
probe the three certified artifacts on every run and say whether they have
landed:

    2026_Wyoming_General_Results.zip              <- Excel, the one we want
    2026_Wyoming_General_Election_Results.pdf     <- all results, one PDF
    2026_General_State_Canvassing_Board_Minutes.pdf

The expected zip layout is known from the 2024 cycle, which is already posted
at the same path shape and was used to write and test the Excel reader in
WY_build.py:

    2024_Wyoming_General_Results.zip
      "2024 County General PbP - OFFICIAL.xlsx"       one sheet per county,
                                                      contest band + header row
      "2024 County General PbP TBC - OFFICIAL.xlsx"   ballots cast
      "2024 General Results Summaries - OFFICIAL.xlsx"

DISCOVERY / THE "PbP" PATTERN TRANSFER RULE
-------------------------------------------
The per-county filenames are NOT guessable from the results page alone, but
they do transfer between elections within a cycle.  The primary-election
pattern surfaces readily in search results:

    /Elections/Docs/2026/Results/Primary/2026_{County}_County_Primary_PbP.pdf

and swapping `Primary` -> `General` gives the general-election file:

    /Elections/Docs/2026/Results/General/2026_{County}_County_General_PbP.pdf

That rule is what opened Wyoming up.  The same transfer works across cycles and
across artifact kinds -- `.../2024/Results/General/2024_Wyoming_General_Results.zip`
resolves today, which is how the Excel layout was learned before the 2026 file
existed.  This script nonetheless DISCOVERS the live artifact set by reading
the hrefs on the results index instead of hard-coding the 23 county names, so a
renamed, added or dropped county file shows up as a change in the manifest
rather than as a silent miss.

Usage
-----
    python3 -I WY_fetch.py                 # probe + fetch everything
    python3 -I WY_fetch.py --probe-only    # just the certified-artifact probe
    python3 -I WY_fetch.py --adopt         # also publish into the stable
                                           # _raw/WY/ paths WY_build.py reads
                                           # (still never overwrites a file)

Exit status is 0 when the index was readable and every discovered artifact
either downloaded and verified or returned a clean 404.
"""

import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "WY")
INDEX = "https://sos.wyo.gov/Elections/Docs/2026/2026GeneralResults.aspx"
HOST = "https://sos.wyo.gov"
RESULTS_DIR = "/Elections/Docs/2026/Results/General/"
CALENDAR = "https://sos.wyo.gov/Elections/Docs/2026/2026_Election_Calendar.pdf"

# the three artifacts that only exist once the State Canvassing Board certifies
CERTIFIED = [
    "2026_Wyoming_General_Results.zip",
    "2026_Wyoming_General_Election_Results.pdf",
    "2026_General_State_Canvassing_Board_Minutes.pdf",
]
CERT_DATE = "2026-11-10"          # W.S. 22-16-118
STATEWIDE_CONTROL = "2026_General_Statewide_Candidates_Summary.pdf"

# content sniffing: extension -> required leading bytes
MAGIC = {
    ".pdf": [b"%PDF-"],
    ".zip": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    ".xls": [b"\xd0\xcf\x11\xe0", b"PK\x03\x04"],
}
MIN_BYTES = 2048                  # the host's 404 body is ~1245 bytes of HTML
TIMEOUT = 90
PAUSE = 1.0                       # serial, >= 1 s between requests


def now_stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def get(url):
    """Fetch one URL.  Returns (status, content_type, body) with body=None on 404."""
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/131.0.0.0 Safari/537.36",
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        try:
            e.read()
        except Exception:
            pass
        return e.code, e.headers.get("Content-Type", "") if e.headers else "", None
    except Exception as e:                                   # noqa: BLE001
        return None, f"{type(e).__name__}: {e}", None


def verify(name, body, ctype):
    """Content check, not a status check.  CivicPlus-style hosts answer 200
    with an HTML error body, and this host's 404 page is itself 200-shaped
    when reached by some clients, so sniff the bytes."""
    if body is None:
        return False, "no body"
    if len(body) < MIN_BYTES:
        return False, f"only {len(body)} bytes (404 body is ~1245)"
    ext = os.path.splitext(name)[1].lower()
    want = MAGIC.get(ext)
    if want and not any(body.startswith(m) for m in want):
        return False, f"leading bytes {body[:8]!r} are not {ext}"
    if b"<html" in body[:1024].lower() and ext in MAGIC:
        return False, "HTML body served for a binary artifact"
    if ext == ".zip" or ext == ".xlsx":
        try:
            zipfile.ZipFile(io.BytesIO(body)).testzip()
        except Exception as e:                               # noqa: BLE001
            return False, f"unreadable archive: {e}"
    return True, f"{len(body):,} bytes, {ctype}"


def discover():
    """Read the results index and return the artifact filenames it links to."""
    status, ctype, body = get(INDEX)
    if body is None:
        raise SystemExit(f"results index unreadable: HTTP {status} {ctype}\n  {INDEX}")
    html = body.decode("utf-8", "replace")
    found = re.findall(re.escape(RESULTS_DIR) + r'([A-Za-z0-9_.\-]+)', html)
    names = sorted(set(found))
    if not names:
        raise SystemExit(f"results index served {len(body)} bytes but linked no "
                         f"{RESULTS_DIR} artifacts -- the page layout changed")
    return names, html


def probe_certified():
    """The headline function: have the certified artifacts landed yet?"""
    print("certified artifacts (State Canvassing Board certifies "
          f"{CERT_DATE}, W.S. 22-16-118):")
    out = {}
    any_here = False
    for name in CERTIFIED:
        url = HOST + RESULTS_DIR + name
        status, ctype, body = get(url)
        ok, why = verify(name, body, ctype) if body is not None else (False, f"HTTP {status}")
        out[name] = {"url": url, "http_status": status, "content_type": ctype,
                     "present": bool(ok), "detail": why,
                     "sha256": hashlib.sha256(body).hexdigest() if ok else None,
                     "bytes": len(body) if body is not None else None}
        print(f"  {'PRESENT' if ok else 'absent ':<8} {name:<48} {why}")
        any_here = any_here or ok
        time.sleep(PAUSE)
    if out[CERTIFIED[0]]["present"]:
        print("  >>> the Excel zip has landed: re-run WY_build.py (it prefers Excel)")
    else:
        print(f"  >>> not certified yet; the Excel zip is the machine-readable "
              f"replacement for the PDF path, expected on/after {CERT_DATE}")
    return out, any_here


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--probe-only", action="store_true",
                    help="only probe the three certified artifacts")
    ap.add_argument("--adopt", action="store_true",
                    help="also publish fetched files into the stable _raw/WY/ "
                         "paths WY_build.py reads (never overwrites)")
    ap.add_argument("--skip-tbc", action="store_true",
                    help="skip the per-county Total-Ballots-Cast PDFs")
    args = ap.parse_args()

    os.makedirs(RAW, exist_ok=True)
    cert, cert_any = probe_certified()
    probe_path = os.path.join(RAW, "fetch_status.json")
    with open(probe_path, "w", encoding="utf-8") as fh:
        json.dump({"probed": now_stamp(), "certification_due": CERT_DATE,
                   "statute": "W.S. 22-16-118", "artifacts": cert}, fh, indent=1)
    print(f"  probe written to {probe_path}")
    if args.probe_only:
        return 0

    names, index_html = discover()
    print(f"\nresults index links {len(names)} artifacts under {RESULTS_DIR}")
    if args.skip_tbc:
        names = [n for n in names if "_TBC" not in n]
    # statewide control first, then county detail, then the certified set
    order = {STATEWIDE_CONTROL: 0}
    names.sort(key=lambda n: (order.get(n, 1), "_TBC" in n, n))

    stamp = now_stamp()
    snap = os.path.join(RAW, "snapshots", stamp)
    if os.path.exists(snap):
        raise SystemExit(f"snapshot {snap} already exists; refusing to overwrite")
    os.makedirs(snap)
    print(f"snapshot dir {snap}\n")

    manifest = {"fetched": stamp, "index_url": INDEX,
                "index_bytes": len(index_html), "artifacts": {}}
    missing, bad = [], []
    for name in names:
        url = HOST + RESULTS_DIR + name
        status, ctype, body = get(url)
        if body is None:
            print(f"  absent   {name:<52} HTTP {status}")
            missing.append(name)
            manifest["artifacts"][name] = {"url": url, "http_status": status,
                                           "present": False}
            time.sleep(PAUSE)
            continue
        ok, why = verify(name, body, ctype)
        if not ok:
            print(f"  BAD      {name:<52} {why}")
            bad.append((name, why))
        else:
            with open(os.path.join(snap, name), "wb") as fh:
                fh.write(body)
            print(f"  ok       {name:<52} {why}")
        manifest["artifacts"][name] = {
            "url": url, "http_status": status, "content_type": ctype,
            "present": bool(ok), "detail": why, "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest()}
        time.sleep(PAUSE)

    # the election calendar carries the canvass statute cites; cheap and stable
    status, ctype, body = get(CALENDAR)
    if body is not None:
        ok, why = verify("2026_Election_Calendar.pdf", body, ctype)
        if ok:
            with open(os.path.join(snap, "2026_Election_Calendar.pdf"), "wb") as fh:
                fh.write(body)
            print(f"  ok       {'2026_Election_Calendar.pdf':<52} {why}")
    with open(os.path.join(snap, "results_index.html"), "w", encoding="utf-8") as fh:
        fh.write(index_html)
    with open(os.path.join(snap, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)

    # if the Excel zip arrived, unpack it inside the snapshot
    zname = CERTIFIED[0]
    zpath = os.path.join(snap, zname)
    if os.path.exists(zpath):
        xdir = os.path.join(snap, "excel")
        os.makedirs(xdir, exist_ok=True)
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                base = os.path.basename(info.filename)
                if not base or info.is_dir():
                    continue
                if os.path.splitext(base)[1].lower() not in (".xlsx", ".xls", ".csv"):
                    print(f"  note: skipping unexpected zip member {info.filename!r}")
                    continue
                with z.open(info) as src, open(os.path.join(xdir, base), "wb") as dst:
                    dst.write(src.read())
        print(f"  unpacked {zname} -> {xdir}")
        print("           " + ", ".join(sorted(os.listdir(xdir))))

    # snapshot, don't overwrite: publishing into the stable paths is opt-in and
    # still refuses to clobber anything already there
    if args.adopt:
        print("\n--adopt: publishing into the stable _raw/WY/ paths")
        pairs = []
        for name in sorted(os.listdir(snap)):
            if name.endswith("_General_PbP.pdf"):
                pairs.append((os.path.join(snap, name),
                              os.path.join(RAW, "pbp", county_of(name) + ".pdf")))
            elif name in (STATEWIDE_CONTROL,
                          "2026_General_Statewide_Total_Ballots_Cast_Summary.pdf",
                          "2026_Election_Calendar.pdf"):
                pairs.append((os.path.join(snap, name), os.path.join(RAW, name)))
        xdir = os.path.join(snap, "excel")
        if os.path.isdir(xdir):
            for name in sorted(os.listdir(xdir)):
                pairs.append((os.path.join(xdir, name),
                              os.path.join(RAW, "excel", name)))
        kept = 0
        for src, dst in pairs:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                same = (open(dst, "rb").read() == open(src, "rb").read())
                print(f"  kept     {os.path.relpath(dst, RAW):<44} "
                      f"{'identical to snapshot' if same else 'DIFFERS from snapshot'}")
                kept += 1
                continue
            with open(src, "rb") as a, open(dst, "wb") as b:
                b.write(a.read())
            print(f"  wrote    {os.path.relpath(dst, RAW)}")
        if kept:
            print(f"  {kept} stable file(s) left untouched; the new bytes are in "
                  f"{os.path.relpath(snap, RAW)}")

    print(f"\n{len(names)} discovered, {len(names) - len(missing) - len(bad)} verified, "
          f"{len(missing)} absent, {len(bad)} failed verification")
    if missing:
        print("  absent:", ", ".join(missing))
    if bad:
        for n, why in bad:
            print(f"  failed: {n}: {why}")
    print("\nnext: python3 -I WY_build.py        (prefers Excel, falls back to PDF)")
    return 1 if bad else 0


def county_of(fname):
    m = re.fullmatch(r"2026_(.+)_County_General_PbP\.pdf", fname)
    return m.group(1) if m else os.path.splitext(fname)[0]


if __name__ == "__main__":
    sys.exit(main())
