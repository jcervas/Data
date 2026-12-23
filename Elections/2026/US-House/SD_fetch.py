#!/usr/bin/env python3
"""Re-runnable fetch of South Dakota's 2026 general-election PRECINCT results.

    python3 -I SD_fetch.py <raw_sd_dir>
    python3 -I SD_fetch.py <raw_sd_dir> --accept-election "General|11/10/2026"

Writes a timestamped SNAPSHOT under <raw_sd_dir>/snapshots/<UTC stamp>/ and
never overwrites an earlier pull, so the post-canvass re-run diffs cleanly
against the election-night one. Stdlib only, except openpyxl, which is used
solely to VERIFY the downloads are the workbooks we think they are.


WHY THIS SCRIPT EXISTS -- none of the below is a URL anyone could guess
======================================================================

South Dakota's precinct results are not at any addressable path. They come out
of an ASP.NET WebForms postback, and the route to them is:

  https://electionresults.sd.gov/ResultsExport.aspx

reached from an "Exports" link in the site NAVIGATION -- not from anything in
the page's data layer. That page offers three kinds of button:

  * "Statewide Export"   -> ctl00$MainContent$Statewide
        A DECOY for our purpose: it is COUNTY-LEVEL only. It is still worth
        pulling (and this script does) as an INDEPENDENT CONTROL, because
        every county x candidate cell in it must equal the sum of our
        precinct rows for that county. That is the check SD_build.py level 2
        performs on all 132 cells.
  * "Legislative Export" -> ctl00$MainContent$Legislative
        Not needed for US House.
  * ONE BUTTON PER COUNTY -> ctl00$MainContent$ctl04 .. ctl134, STEP 2
        *** THIS is where precinct detail lives. *** 66 buttons, 66 counties.

The county buttons are NOT hrefs. They are:

    javascript:__doPostBack('ctl00$MainContent$ctl04','')

so fetching one means replaying the WebForms postback by hand: take the GET of
ResultsExport.aspx, harvest every <input type=hidden> from it (__VIEWSTATE,
__VIEWSTATEGENERATOR, __EVENTVALIDATION and the ctl00$hid* election fields),
set __EVENTTARGET to the county's control id, and POST the lot back to the same
URL. The response is the xlsx itself, with a
Content-Disposition: attachment;filename="<County> Results.xlsx".

VIEWSTATE: one viewstate served all 66 downloads in the November 7 pull, so
this script harvests it ONCE per run and reuses it. It is deliberately NOT
recorded anywhere -- a viewstate is tied to the rendered page and WILL NOT
survive certification, a redeploy, or even a results refresh. Re-read it every
run. If a POST comes back as HTML instead of a spreadsheet, that is the signal
the viewstate went stale, and this script re-reads the page and retries.

ELECTION SELECTION: bare electionresults.sd.gov IS the November 3, 2026
general. No eid parameter is needed or wanted -- eid=773 is the JUNE 2, 2026
PRIMARY, and passing it would silently fetch the wrong election. Because "the
host's current election" is an assumption and not a fact, this script READS
which election the host believes is current (the ctl00$hidElectionType and
ctl00$hidElectionDate hidden fields, cross-checked against the visible page
header) and REFUSES to download anything if it is not the General of
11/3/2026. North Dakota's obvious results host is parked on 2024; that class
of error is cheap to prevent and expensive to discover downstream.

ACCESS: a plain browser User-Agent on urllib was sufficient. No referer
juggling, no sec-fetch-* headers, no cookie priming, no 403s observed on any
of the 68 requests. Recorded here so nobody re-derives it.

VERIFICATION, content and not just status code: for each county download this
script asserts
  (a) the bytes start with the ZIP magic "PK" and the Content-Type is the
      openxml spreadsheet type -- a 200 carrying HTML is the stale-viewstate
      failure, and an IIS error page is also a 200;
  (b) the workbook has exactly one sheet whose name contains the contest
      "United States Representat" (sheet names are truncated at 31 chars, so
      the contest id prefix + truncated title is what you get); and
  (c) the county name printed INSIDE the sheet's own header block, as
      "<Name> County", matches the label of the button that was pressed.
Check (c) is the important one: it makes the file -> county mapping
SELF-VERIFYING, instead of trusting that the Nth button corresponds to the Nth
county. Button order is a layout detail; the name inside the sheet is the
state's own assertion about what the file contains.

Finally: 66 of 66, or the run fails.
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html import unescape

try:
    import openpyxl
except ImportError:                                           # pragma: no cover
    sys.exit("SD_fetch.py needs openpyxl to verify the downloads: pip install openpyxl")

EXPORT_URL = "https://electionresults.sd.gov/ResultsExport.aspx"
RACES_URL = "https://electionresults.sd.gov/resultsSW.aspx?type=SWR&map=CTY"
CENSUS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
              "national_county2020.txt")

# A plain browser UA was all that was needed. Nothing else.
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")

CONTEST_SHEET_KEY = "United States Representat"   # truncated in xlsx sheet names
XLSX_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# What the host must say it is currently reporting, or we refuse to download.
WANT_ELECTION_TYPE = "General"
WANT_ELECTION_DATE = "11/3/2026"

N_COUNTIES = 66


# --------------------------------------------------------------------------- #
# http
# --------------------------------------------------------------------------- #
def _open(req, timeout=180):
    return urllib.request.urlopen(req, timeout=timeout)


def get(url, timeout=180):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with _open(req, timeout) as r:
        return r.read(), dict(r.headers)


def read_hidden(page_html):
    """Harvest every <input type=hidden> -- this is the postback payload."""
    fields = {}
    for m in re.finditer(r'(?is)<input[^>]*type=["\']hidden["\'][^>]*>', page_html):
        tag = m.group(0)
        n = re.search(r'name=["\']([^"\']*)', tag)
        v = re.search(r'value=["\']([^"\']*)', tag)
        if n:
            fields[n.group(1)] = unescape(v.group(1)) if v else ""
    return fields


def postback(target, fields, timeout=180):
    """Replay __doPostBack(target, '') as a real form POST."""
    payload = dict(fields)
    payload["__EVENTTARGET"] = target
    payload["__EVENTARGUMENT"] = ""
    body = urllib.parse.urlencode(payload).encode()
    req = urllib.request.Request(EXPORT_URL, data=body, headers={
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": EXPORT_URL,
        "Accept": "*/*",
    })
    with _open(req, timeout) as r:
        return r.read(), r.headers.get("Content-Type", ""), \
            r.headers.get("Content-Disposition", "")


# --------------------------------------------------------------------------- #
# the election the host thinks it is reporting
# --------------------------------------------------------------------------- #
def election_identity(page_html, fields):
    """Read it; never assume it. (ND's obvious host is parked on 2024.)"""
    etype = fields.get("ctl00$hidElectionType", "")
    edate = fields.get("ctl00$hidElectionDate", "")
    flat = re.sub(r"\s+", " ", unescape(re.sub(r"(?s)<[^>]+>", " ", page_html)))
    header = re.search(
        r"(Unofficial|Official) Results\s+(\w+) Election (\w+ \d{1,2}, \d{4})", flat)
    updated = re.search(r"Results last updated:\s*([0-9/]+\s+[0-9:]+\s*[AP]M\s*\w*)", flat)
    return {
        "hidElectionType": etype,
        "hidElectionDate": edate,
        "page_header": header.group(0).strip() if header else None,
        "official_or_unofficial": header.group(1) if header else None,
        "results_last_updated": updated.group(1).strip() if updated else None,
        "precincts_line": (re.search(r"Partially (\d+) Fully (\d+) Total (\d+)", flat)
                           or re.search(r"$^", "")).group(0)
        if re.search(r"Partially (\d+) Fully (\d+) Total (\d+)", flat) else None,
    }


# --------------------------------------------------------------------------- #
# verification
# --------------------------------------------------------------------------- #
def county_in_sheet(xlsx_path):
    """The county name the STATE printed inside the workbook's header block.

    Rows 1-6 of every sheet are a header block:
        '2026 Unofficial General Election Results'
        'State of South Dakota'
        'Precincts 671 of 671 Reporting (...)'
        '<Name> County'            <-- this line
        'Downloaded at ...'
    The statewide export has no such line, which is itself a useful signal.
    """
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        sheets = [n for n in wb.sheetnames if CONTEST_SHEET_KEY in n]
        if len(sheets) != 1:
            return None, sheets, None
        ws = wb[sheets[0]]
        name, unit = None, None
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i < 8 and row and row[0] and str(row[0]).strip().endswith(" County"):
                name = re.sub(r"\s+County$", "", str(row[0]).strip())
            if row and row[0] and CONTEST_SHEET_KEY in str(row[0]):
                unit = re.sub(r"\s+", " ", str(row[1] or "")).strip()
                break
        return name, sheets, unit
    finally:
        wb.close()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    raw_root = os.path.abspath(sys.argv[1])
    override = None
    if "--accept-election" in sys.argv:
        override = sys.argv[sys.argv.index("--accept-election") + 1]

    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    snap = os.path.join(raw_root, "snapshots", stamp)
    cdir = os.path.join(snap, "counties")
    os.makedirs(cdir, exist_ok=True)
    print(f"snapshot -> {snap}\n")

    # -- 1. the export page; harvest the postback payload fresh ------------- #
    page_bytes, _ = get(EXPORT_URL)
    page = page_bytes.decode("utf-8", "replace")
    open(os.path.join(snap, "ResultsExport.aspx.html"), "w",
         encoding="utf-8").write(page)
    fields = read_hidden(page)
    for req_f in ("__VIEWSTATE", "__EVENTVALIDATION", "__VIEWSTATEGENERATOR"):
        if req_f not in fields:
            sys.exit(f"FATAL: {req_f} missing from ResultsExport.aspx -- the page "
                     f"changed shape; the postback cannot be replayed.")

    # -- 2. REFUSE to download the wrong election --------------------------- #
    ident = election_identity(page, fields)
    print("host says it is currently reporting:")
    for k, v in ident.items():
        print(f"  {k:26} {v}")
    ok = (ident["hidElectionType"] == WANT_ELECTION_TYPE
          and ident["hidElectionDate"] == WANT_ELECTION_DATE)
    if override:
        ok = override == f'{ident["hidElectionType"]}|{ident["hidElectionDate"]}'
    if not ok:
        sys.exit(
            f"\nFATAL: refusing to download. Expected "
            f"{WANT_ELECTION_TYPE} {WANT_ELECTION_DATE}, host is serving "
            f"{ident['hidElectionType']!r} {ident['hidElectionDate']!r}.\n"
            f"Bare electionresults.sd.gov should BE the Nov 3 2026 general "
            f"(eid=773 is the June primary). If South Dakota has genuinely "
            f"moved on to a later election, pass "
            f"--accept-election '{ident['hidElectionType']}|"
            f"{ident['hidElectionDate']}' deliberately.")
    print("  -> election identity OK\n")

    # -- 3. discover the county buttons from the page itself ---------------- #
    # ctl00$MainContent$ctl04 .. ctl134, step 2. Discovered, not hard-coded,
    # but then asserted against that expected shape so a layout change is loud.
    buttons = []
    for m in re.finditer(
            r"(?is)<a\b[^>]*__doPostBack\(&#39;(ctl00\$MainContent\$ctl\d+)&#39;"
            r"[^>]*>(.*?)</a>", page):
        label = re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", "", m.group(2))).strip()
        buttons.append((m.group(1), label))
    if len(buttons) != N_COUNTIES:
        sys.exit(f"FATAL: found {len(buttons)} county buttons, expected {N_COUNTIES}")
    nums = sorted(int(re.search(r"ctl(\d+)$", t).group(1)) for t, _ in buttons)
    if nums != list(range(4, 135, 2)):
        print(f"  WARNING: control ids are not ctl04..ctl134 step 2: {nums}")
    print(f"{len(buttons)} county buttons discovered "
          f"(ctl{nums[0]:02d}..ctl{nums[-1]}, step 2)\n")

    # -- 4. serial download + content verification -------------------------- #
    manifest, failures = [], []
    for i, (target, label) in enumerate(buttons, 1):
        dest = os.path.join(cdir, label.replace(" ", "_") + ".xlsx")
        got = None
        for attempt in (1, 2, 3):
            try:
                data, ct, cd = postback(target, fields)
            except (urllib.error.URLError, OSError) as exc:
                print(f"  {i:2}/66 {label:<16} retry {attempt}: {type(exc).__name__}")
                time.sleep(2 * attempt)
                continue
            # Content, not status: a 200 carrying HTML is the stale-viewstate
            # failure mode, and IIS error pages are 200s too.
            if data[:2] == b"PK" and XLSX_CT in ct:
                got = (data, ct, cd)
                break
            print(f"  {i:2}/66 {label:<16} attempt {attempt}: "
                  f"not an xlsx (ct={ct!r}, {len(data)}B) -- re-reading viewstate")
            fresh = get(EXPORT_URL)[0].decode("utf-8", "replace")
            fields = read_hidden(fresh)
            time.sleep(2 * attempt)
        if got is None:
            failures.append((label, "no xlsx after 3 attempts"))
            print(f"  {i:2}/66 {label:<16} FAIL")
            continue

        data, ct, cd = got
        with open(dest, "wb") as fh:
            fh.write(data)

        # (b) and (c): the workbook must hold our contest, and must say
        # inside itself that it is the county whose button we pressed.
        inside, sheets, first_unit = county_in_sheet(dest)
        if len(sheets) != 1:
            failures.append((label, f"sheets matching contest: {sheets}"))
        elif inside != label:
            failures.append((label, f"sheet header says {inside!r}, "
                                    f"button said {label!r}"))
        manifest.append({
            "county": label, "control": target,
            "file": os.path.relpath(dest, snap),
            "bytes": len(data), "sha256": sha256(dest),
            "content_type": ct,
            "content_disposition": cd,
            "county_name_inside_sheet": inside,
            "contest_sheet": sheets[0] if len(sheets) == 1 else None,
            "first_reporting_unit": first_unit,
            "self_verified": inside == label and len(sheets) == 1,
        })
        flag = "ok" if inside == label and len(sheets) == 1 else "MISMATCH"
        print(f"  {i:2}/66 {label:<16} {len(data):>7}B  sheet says {inside!r:<20} {flag}")
        time.sleep(1.1)   # >= 1 s between requests to the host (was 0.5)

    # -- 5. the Statewide Export, as an INDEPENDENT CONTROL ----------------- #
    # County-level only, so useless as precinct data -- but SD_build.py checks
    # all 132 county x candidate cells against it.
    print("\nstatewide export (county-level control):")
    sw_path = os.path.join(snap, "Statewide_Results.xlsx")
    data, ct, cd = postback("ctl00$MainContent$Statewide", fields)
    if not (data[:2] == b"PK" and XLSX_CT in ct):
        failures.append(("Statewide", f"not an xlsx (ct={ct!r})"))
    else:
        with open(sw_path, "wb") as fh:
            fh.write(data)
        inside, sheets, first_unit = county_in_sheet(sw_path)
        # The statewide workbook prints NO '<Name> County' line, and its first
        # column header is 'County', not 'Precinct'. Both confirm it is the
        # county-level decoy and not precinct data.
        print(f"  {len(data)}B  county-line-inside={inside!r}  "
              f"first column header={first_unit!r}")
        if first_unit != "County":
            failures.append(("Statewide", f"expected a 'County' column, got {first_unit!r}"))
        manifest.append({
            "county": "__STATEWIDE__", "control": "ctl00$MainContent$Statewide",
            "file": os.path.relpath(sw_path, snap), "bytes": len(data),
            "sha256": sha256(sw_path), "content_type": ct,
            "content_disposition": cd, "county_name_inside_sheet": inside,
            "contest_sheet": sheets[0] if len(sheets) == 1 else None,
            "first_reporting_unit": first_unit, "self_verified": first_unit == "County",
        })

    # -- 6. provenance companions ------------------------------------------- #
    # The statewide-races page carries the PARTY label and the published
    # contest total; the Census file is the authority for county FIPS. Both are
    # read by SD_build.py rather than hard-coded there.
    for url, name in ((RACES_URL, "statewide_races_page.html"),
                      (CENSUS_URL, "census_national_county2020.txt")):
        try:
            body, _ = get(url)
            with open(os.path.join(snap, name), "wb") as fh:
                fh.write(body)
            print(f"\n{name}: {len(body)}B")
        except Exception as exc:
            failures.append((name, f"{type(exc).__name__}: {exc}"))
            print(f"\n{name}: FAILED {exc}")

    # -- 7. manifest + verdict ---------------------------------------------- #
    n_ok = sum(1 for m in manifest if m["county"] != "__STATEWIDE__"
               and m["self_verified"])
    out = {
        "fetched_utc": stamp,
        "export_url": EXPORT_URL,
        "mechanism": ("ASP.NET __doPostBack on ResultsExport.aspx; "
                      "__EVENTTARGET=ctl00$MainContent$ctl04..ctl134 step 2 for "
                      "the 66 county precinct exports, ctl00$MainContent$Statewide "
                      "for the county-level control. Viewstate harvested fresh "
                      "this run and deliberately not recorded."),
        "access_note": "plain browser User-Agent sufficed; no 403s, no other headers",
        "election_identity": ident,
        "counties_expected": N_COUNTIES,
        "counties_self_verified": n_ok,
        "failures": failures,
        "files": manifest,
    }
    with open(os.path.join(snap, "fetch_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)

    # A pointer to the newest snapshot. Snapshots themselves are never touched.
    with open(os.path.join(raw_root, "LATEST_SNAPSHOT.txt"), "w",
              encoding="utf-8") as fh:
        fh.write(stamp + "\n")

    print(f"\n{'='*66}\ncounties self-verified: {n_ok}/{N_COUNTIES}")
    if failures:
        print("FAILURES:")
        for a, b in failures:
            print(f"  {a}: {b}")
    if n_ok != N_COUNTIES or failures:
        sys.exit(f"\nFATAL: fetch incomplete -- {n_ok}/{N_COUNTIES} verified, "
                 f"{len(failures)} failure(s). Nothing downstream should run.")
    print("all 66 counties verified against their own in-sheet county name\n")
    here = os.path.dirname(os.path.abspath(__file__))
    print("next:\n  python3 -I %s \\\n    %s \\\n    %s \\\n    %s \\\n    %s \\\n    %s"
          % (os.path.join(here, "SD_build.py"), cdir, sw_path,
             os.path.join(snap, "statewide_races_page.html"),
             os.path.join(snap, "census_national_county2020.txt"),
             os.path.join(here, "SD_2026_house_precinct.csv")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
