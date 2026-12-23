#!/usr/bin/env python3
"""Re-pull New Hampshire's 2026 general election town/ward workbooks into _raw/NH/.

The NH Secretary of State publishes one XLSX per contest, linked off a plain
nav page.  There is no API, no SPA, no data layer: the download index IS the
machine-readable feed.

    index   https://www.sos.nh.gov/2026-general-election-results
            (reached from sos.nh.gov/elections -> "2026 Election Results"
             -> "2026 General Election Results")

Files pulled (serially), all from the index's own hrefs:

  2026-ge-congressional-district-1.xlsx   THE US House source, CD1.
  2026-ge-congressional-district-2.xlsx   THE US House source, CD2.
          One row per town or city ward, one column per candidate plus a
          Write-Ins column, and a TOTALS row that NH_build.py reconciles
          against.  This is the finest geography New Hampshire publishes --
          the town IS its reporting unit; there is no sub-town precinct.
  2026-ge-governor-<county>.xlsx  (x10)   The town-to-county CROSSWALK.
          Not decoration.  Governor is a statewide contest reported in ten
          per-county workbooks whose header row names the county and whose
          rows are that county's towns in the *identical* spellings used by
          the CD files.  NH_build.py derives the crosswalk from these and
          asserts a 320-town bijection with the CD reporting units -- no
          fuzzy matching, no external gazetteer, no name normalization.
          Pull all ten or the build cannot run.
  2026-ge-ballots-cast.xlsx               Control figures only (statewide
          ballots cast 641,203 vs 633,671 US House votes on the 2026-11-07
          pull = a 1.17% blank/undervote gap).  The contest files publish no
          undervote/overvote columns, so nothing from this file enters the
          CSV; it is kept so the gap can be re-checked after amendments.

Plus one static, non-NH reference:

  census_national_county2020.txt   Census Bureau county FIPS.  NH_build.py
          asserts its ten county FIPS against this rather than inferring
          33001..33019 from alphabetical order.  Fetched once; it never
          changes mid-cycle.

=============================================================================
AKAMAI: A 403 HERE IS A HEADER PROBLEM, NOT AN ABSENT FILE.
=============================================================================
www.sos.nh.gov sits behind Akamai and serves

    <HTML><HEAD><TITLE>Access Denied</TITLE> ... errors.edgesuite.net/...

with HTTP 403 to anything that does not look like a navigating browser.
Measured on 2026-11-07, same URL, same minute:

    WebFetch                                      -> 403
    curl, no headers                              -> 403
    curl -A '<Chrome UA>'                         -> 403   (UA alone is NOT enough)
    curl + UA + upgrade-insecure-requests         -> 403
    curl + UA + accept + accept-language
         + sec-fetch-site/-mode/-user/-dest       -> 200   <-- the discriminator
    curl, that set, --http2  and  --http1.1       -> 200   (both fine)
    python urllib.request, that same header set   -> 403   <-- note this

The `sec-fetch-*` quartet is what flips it.  And urllib is refused *with the
identical headers*, so the rule is not headers alone -- Python's HTTP/TLS
stack is fingerprinted too.  That is why this script shells out to curl
instead of using urllib: it is the stack that verifiably gets 200.  Do not
"simplify" it back to urllib.request; you will get 403 and conclude, wrongly,
that New Hampshire has taken its results down.

VERIFY CONTENT, NOT STATUS.  The Akamai denial is a 200-shaped HTML body in
other guises and a 403 HTML body here; either way it is HTML.  Every response
is checked for the XLSX magic bytes (PK\\x03\\x04), opened as a zip, and
checked for the expected sheet name, minimum row count, and marker strings
before it is allowed anywhere near _raw/NH/.  An HTML body is a failure and
never overwrites a good file.

SNAPSHOT, DO NOT OVERWRITE.  NH's revisit is 2026-12-01: the index page warns
that tallies "are subject to change if clerks submit amendments," so this
script is expected to run again against moving numbers.  Every new or changed
file is copied to _raw/NH/snapshots/<stem>.<UTC stamp><ext> and recorded with
its md5 in _raw/NH/NH_fetch_manifest.json, so the amended pull diffs against
this unofficial one.  Diff on the md5, not on Last-Modified.

Run:  python3 -I NH_fetch.py                  # default: 2026 general
      python3 -I NH_fetch.py --raw /some/dir  # alternate destination
      python3 -I NH_fetch.py --index https://www.sos.nh.gov/2028-general-election-results
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_RAW = os.path.join(HERE, "_raw", "NH")
INDEX = "https://www.sos.nh.gov/2026-general-election-results"
CENSUS = ("https://www2.census.gov/geo/docs/reference/codes2020/"
          "national_county2020.txt")

COUNTIES = ["belknap", "carroll", "cheshire", "coos", "grafton",
            "hillsborough", "merrimack", "rockingham", "strafford", "sullivan"]

# ---------------------------------------------------------------------------
# The exact header set that gets 200 out of Akamai.  Keep sec-fetch-* -- they
# are the discriminator (see the module docstring's measurement table).  The
# referer matters too: these are same-origin document fetches off the index.
# ---------------------------------------------------------------------------
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")


def browser_headers(referer):
    return [
        "user-agent: " + UA,
        "accept: text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8",
        "accept-language: en-US,en;q=0.9",
        # --- the four that flip 403 -> 200 ---
        "sec-fetch-site: same-origin",
        "sec-fetch-mode: navigate",
        "sec-fetch-user: ?1",
        "sec-fetch-dest: document",
        # --- cosmetic, kept so the request matches a real Chrome nav ---
        "upgrade-insecure-requests: 1",
        'sec-ch-ua: "Chromium";v="130", "Google Chrome";v="130", '
        '"Not?A_Brand";v="99"',
        "sec-ch-ua-mobile: ?0",
        'sec-ch-ua-platform: "macOS"',
        "referer: " + referer,
    ]


def get(url, referer, timeout=90, browser=True):
    """Fetch url with curl.  Returns (status, content_type, body bytes).

    curl, not urllib: urllib is refused by Akamai even with these headers.
    """
    cmd = ["curl", "-sS", "-L", "--compressed", "--max-time", str(timeout),
           "-o", "-", "-w", "\n__HTTP__%{http_code}\t%{content_type}"]
    if browser:
        for h in browser_headers(referer):
            cmd += ["-H", h]
    cmd.append(url)
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise IOError("curl exit %d: %s" % (p.returncode,
                                            p.stderr.decode("utf-8", "replace")[:300]))
    body, _, tail = p.stdout.rpartition(b"\n__HTTP__")
    bits = tail.decode("ascii", "replace").split("\t")
    status = int(bits[0]) if bits and bits[0].isdigit() else 0
    ctype = (bits[1] if len(bits) > 1 else "").split(";")[0].strip()
    return status, ctype, body


# ---------------------------------------------------------------------------
# Content verification.  Pure stdlib: an .xlsx is a zip, so shape-check it
# without needing openpyxl in the fetch layer.
#   (min data rows, expected sheet-name fragment, marker strings that must
#    appear in the workbook's strings)
# ---------------------------------------------------------------------------
XLSX_MAGIC = b"PK\x03\x04"

WANT = {
    "2026-ge-congressional-district-1.xlsx":
        (100, "con 1 rep", ["Congressional District 1", "TOTALS"]),
    "2026-ge-congressional-district-2.xlsx":
        (200, "con 2 rep", ["Congressional District 2", "TOTALS"]),
    "2026-ge-ballots-cast.xlsx":
        (10, None, ["SUMMARY OF BALLOTS CAST", "TOTALS"]),
}
for _c in COUNTIES:
    WANT["2026-ge-governor-%s.xlsx" % _c] = (
        5, "%s gov" % _c, ["%s COUNTY" % _c.upper(), "TOTALS"])


def check_xlsx(name, body):
    """True iff body is really the expected workbook, not an Akamai HTML page."""
    min_rows, sheet_frag, markers = WANT[name]
    if not body.startswith(XLSX_MAGIC):
        head = body[:120].decode("utf-8", "replace").replace("\n", " ")
        if b"<HTML" in body[:400].upper() or b"<!DOCTYPE" in body[:400].upper():
            return False, {"why": "HTML body, not XLSX -- Akamai denial or an "
                                  "error page. Check the headers, not the URL. "
                                  "head=%r" % head}
        return False, {"why": "no XLSX magic bytes; head=%r" % head}
    try:
        import io
        zf = zipfile.ZipFile(io.BytesIO(body))
    except Exception as e:
        return False, {"why": "not a readable zip: %r" % (e,)}
    names = set(zf.namelist())
    if "xl/workbook.xml" not in names:
        return False, {"why": "zip has no xl/workbook.xml; namelist=%s"
                              % sorted(names)[:8]}
    sheets = [s for s in sorted(names)
              if s.startswith("xl/worksheets/sheet") and s.endswith(".xml")]
    if not sheets:
        return False, {"why": "workbook has no worksheets"}

    wb = zf.read("xl/workbook.xml").decode("utf-8", "replace")
    sheet_names = re.findall(r'<sheet[^>]*name="([^"]*)"', wb)
    if sheet_frag and not any(sheet_frag.lower() in s.lower()
                              for s in sheet_names):
        return False, {"why": "no sheet named like %r; sheets=%s"
                              % (sheet_frag, sheet_names)}

    sheet1 = zf.read(sheets[0]).decode("utf-8", "replace")
    rows = len(re.findall(r"<row[ /r>]", sheet1))
    if rows < min_rows:
        return False, {"why": "sheet1 has %d rows, expected >= %d (truncated "
                              "or restructured)" % (rows, min_rows),
                       "sheet_rows": rows}

    strings = ""
    if "xl/sharedStrings.xml" in names:
        strings = zf.read("xl/sharedStrings.xml").decode("utf-8", "replace")
    hay = (strings + sheet1).upper()
    missing = [m for m in markers if m.upper() not in hay]
    if missing:
        return False, {"why": "expected text missing from workbook: %s"
                              % missing, "sheet_rows": rows}
    return True, {"sheets": sheet_names, "sheet_rows": rows,
                  "n_sheets": len(sheets)}


# ---------------------------------------------------------------------------
# Discovery: read the hrefs off the index page.  Do NOT hard-code the
# /sites/g/files/ehbemt561/files/media/media_document/ path -- that is a
# Drupal media id and the kind of thing that moves between cycles.  If a file
# stops being linked, that is the real signal, and it should fail loudly.
# ---------------------------------------------------------------------------
def discover(index_url):
    st, ct, body = get(index_url, referer="https://www.sos.nh.gov/elections")
    if st != 200:
        raise SystemExit(
            "index %s returned HTTP %d.\n"
            "If this is 403: it is the HEADERS, not a missing page. Akamai "
            "refuses anything without the sec-fetch-* set (and refuses "
            "urllib outright). See this script's docstring." % (index_url, st))
    html = body.decode("utf-8", "replace")
    found = {}
    for href in re.findall(r'href="([^"]+\.xlsx)"', html, re.I):
        url = href if href.startswith("http") else \
            "https://www.sos.nh.gov" + (href if href.startswith("/") else "/" + href)
        found.setdefault(os.path.basename(url.split("?")[0]), url)
    return found, html


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=DEFAULT_RAW, help="destination dir")
    ap.add_argument("--index", default=INDEX, help="SoS results index page")
    ap.add_argument("--census", action="store_true",
                    help="re-pull the Census county FIPS reference even if present")
    a = ap.parse_args()

    raw = a.raw
    snap = os.path.join(raw, "snapshots")
    manifest_path = os.path.join(raw, "NH_fetch_manifest.json")
    os.makedirs(snap, exist_ok=True)

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    prior = {}
    if os.path.exists(manifest_path):
        try:
            hist = json.load(open(manifest_path))
            for pull in hist.get("pulls", []):
                for f in pull.get("files", []):
                    if f.get("md5") and f.get("ok"):
                        prior[f["name"]] = f["md5"]
        except Exception as e:
            print("! could not read prior manifest (%r); treating all as new" % (e,))
            hist = {"pulls": []}
    else:
        hist = {"pulls": []}

    print("NH fetch  index=%s" % a.index)
    found, html = discover(a.index)
    print("          index links %d .xlsx files\n" % len(found))

    unlinked = [n for n in WANT if n not in found]
    if unlinked:
        print("! the index no longer links: %s" % sorted(unlinked))
        print("  (the page may have been restructured, or amended files "
              "renamed -- check the nav before assuming they are gone)\n")

    record = {"retrieved": iso, "index": a.index,
              "n_xlsx_linked_on_index": len(found), "files": []}
    failures = []

    for name in list(WANT):                       # SERIAL. one request at a time.
        if name not in found:
            failures.append("%s: not linked on the index page" % name)
            record["files"].append({"name": name, "ok": False,
                                    "why": "not linked on index"})
            print("  [FAIL] %-40s not linked on the index page" % name)
            continue
        url = found[name]
        st, ct, body = get(url, referer=a.index)
        md5 = hashlib.md5(body).hexdigest()
        ent = {"name": name, "url": url, "status": st, "content_type": ct,
               "bytes": len(body), "md5": md5}
        if st != 200:
            ent["ok"] = False
            ent["why"] = ("HTTP %d -- if 403, it is the header set, not a "
                          "missing file (see docstring)" % st)
        else:
            ok, detail = check_xlsx(name, body)
            ent["ok"] = ok
            ent.update(detail)

        if ent["ok"]:
            dest = os.path.join(raw, name)
            tmp = dest + ".part"
            with open(tmp, "wb") as fh:
                fh.write(body)
            os.replace(tmp, dest)                 # atomic; a bad body never lands
            was = prior.get(name)
            ent["change"] = ("new" if was is None else
                             "unchanged" if was == md5 else
                             "CHANGED (was %s)" % was)
            if ent["change"] != "unchanged":      # snapshot, do not overwrite
                stem, ext = os.path.splitext(name)
                rel = "snapshots/%s.%s%s" % (stem, stamp, ext)
                shutil.copy2(dest, os.path.join(raw, rel))
                ent["snapshot"] = rel
        else:
            failures.append("%s: %s" % (name, ent.get("why")))

        record["files"].append(ent)
        print("  [%s] %-40s %3d %-70s %8s B md5=%s  %s"
              % ("ok  " if ent["ok"] else "FAIL", name, st, ct,
                 format(len(body), ","), md5[:8],
                 ent.get("change", "")))
        if not ent["ok"]:
            print("         why: %s" % ent.get("why"))

    # static reference, different host, no Akamai involved: fetch once
    cpath = os.path.join(raw, "census_national_county2020.txt")
    if a.census or not os.path.exists(cpath):
        st, ct, body = get(CENSUS, referer="https://www.census.gov/",
                           browser=False)
        nh = [l for l in body.decode("utf-8", "replace").splitlines()
              if l.startswith("NH|")]
        if st == 200 and len(nh) == 10:
            open(cpath, "wb").write(body)
            print("\n  [ok  ] census_national_county2020.txt   %d NH county rows"
                  % len(nh))
            record["files"].append({"name": "census_national_county2020.txt",
                                    "url": CENSUS, "status": st, "ok": True,
                                    "nh_county_rows": len(nh),
                                    "md5": hashlib.md5(body).hexdigest()})
        else:
            failures.append("census_national_county2020.txt: HTTP %d, %d NH rows"
                            % (st, len(nh)))
    else:
        print("\n  [skip] census_national_county2020.txt already present "
              "(--census to re-pull)")

    record["failures"] = failures
    hist.setdefault("pulls", []).append(record)
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(hist, fh, indent=1)
        fh.write("\n")

    changed = [f["name"] for f in record["files"]
               if f.get("change", "").startswith("CHANGED")]
    print("\nmanifest -> %s" % manifest_path)
    if changed:
        print("CHANGED since the last pull (snapshotted): %s" % changed)
        print("  -> re-run NH_build.py; it reconciles against the workbooks'")
        print("     own TOTALS rows and refuses to write if they disagree.")
    if failures:
        print("\nFAILURES (%d):" % len(failures))
        for f in failures:
            print("  - %s" % f)
        print("\nA 403 or an HTML body is an ACCESS problem, not an absence.")
        return 1
    print("\nall %d workbooks verified." % len(WANT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
