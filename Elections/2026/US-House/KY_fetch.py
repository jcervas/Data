#!/usr/bin/env python3
"""Re-pull Kentucky's precinct-level US House sources into _raw/KY/.

Kentucky has THREE source layers.  Only one of them is scriptable, and this
script is explicit about which, because the difference decides what a
certification re-run can do unattended.

LAYER 1 - certified per-county precinct CSVs  (elect.ky.gov)   SCRIPTABLE
    The State Board of Elections posts a uniform, machine-readable CSV per
    county in a SharePoint document library.  This is the preferred source
    under SCHEMA.md's no-PDF rule and it supersedes layer 3 for vote counts
    once it appears.  Enumerated through the loader's own REST API (the path
    is NOT guessable; /Style Library/electionResults.js builds a CAML query
    against the list) and verified reachable from plain urllib.
        GET /results/2020-2029/_api/web/lists/getbytitle('2026ElectionReports')
            /items?$select=FileLeafRef,FileDirRef,FileSizeDisplay,Modified&$top=5000
            Accept: application/json;odata=nometadata
        then  /results/2020-2029/2026ElectionReports/General/<COUNTY>/<County>_2026g_summary.csv
    As of 2026-11-07 all 120 General/<COUNTY> folders exist and are EMPTY.
    The 2024 analogue landed 2024-11-25, the day the State Board certified.
    Expected on/after 2026-11-23 (KRS 118.425(5), third Monday after the
    election).  Until then this layer reports 0 of 120 and the script exits 2.

LAYER 2 - ENR structured precinct view (vrsws.sos.ky.gov)   NOT SCRIPTABLE
LAYER 3 - ENR per-county election-night PDFs                NOT SCRIPTABLE
    vrsws.sos.ky.gov sits behind Akamai Bot Manager.  Measured 2026-11-07,
    every scripted client gets HTTP 403 and a 2,469-byte "KY SBE Acceptable
    Use Policy" page, on every path, including:
        urllib with a full browser header set   -> 403
        curl with a full browser header set     -> 403
        WebFetch                                -> 403
    A cookie is not the missing piece; the TLS fingerprint is checked, so no
    header or cookie combination a Python client can send will pass.  The only
    client that worked was a real browser.  Defeating the bot protection is
    NOT attempted here and must not be added: it was explicitly declined for
    this collection.  Instead this script
        * probes both layers once, so the 403 is recorded rather than assumed,
        * VERIFIES the copies already in _raw/KY/ (file count, per-file size,
          and the county name read from inside each PDF), and
        * prints the manual browser procedure and the id->county mapping so a
          human can reproduce the set.
    Layer 3 is the ONLY source of undervotes/overvotes and of the per-mode
    split; the certified CSV in layer 1 has just Total and Election Day Votes.
    So layer 3 stays in _raw/KY/ permanently even after layer 1 lands.

Run:
    python3 -I KY_fetch.py                 # all layers
    python3 -I KY_fetch.py --layer 1       # certified CSVs only
    python3 -I KY_fetch.py --no-probe      # skip the two 403 probes

Exit status:
    0  layer 1 delivered all 120 certified CSVs (re-point KY_build.py at them)
    2  layer 1 not posted yet; layers 2-3 verified on disk - expected state
       before 2026-11-23, not a failure
    1  something is actually wrong (API unreachable, on-disk set damaged)
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "KY")
PDF_DIR = os.path.join(RAW, "precinct_pdf")
CSV_DIR = os.path.join(RAW, "certified_csv")
TXT_DIR = os.path.join(RAW, "precinct_txt")

SBE_PAGE = "https://elect.ky.gov/results/2020-2029/Pages/2026.aspx"
SP_WEB = "https://elect.ky.gov/results/2020-2029"


def sp_api(year):
    return (f"{SP_WEB}/_api/web/lists/getbytitle('{year}ElectionReports')"
            "/items?$select=FileLeafRef,FileDirRef,FileSizeDisplay,Modified"
            "&$top=5000")

ENR = "https://vrsws.sos.ky.gov/liveresults"
# Global contest ids, read off the County pages' own precinct buttons
# (contestId=... countyId=...).  Re-read them from a County page if the ENR
# app is ever restaged; they are per-election, not per-county.
CONTEST_ID = {1: 2, 2: 122, 3: 1694, 4: 216, 5: 157, 6: 59}

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# ENR county id = index into this list + 3.  This is the State Board's own
# 2026 results-page <select> order, NOT alphabetical-by-Census (see
# KY_build.py: the two diverge for nine counties around Mc*).
SBE_ORDER = """Adair Allen Anderson Ballard Barren Bath Bell Boone Bourbon Boyd
Boyle Bracken Breathitt Breckinridge Bullitt Butler Caldwell Calloway Campbell
Carlisle Carroll Carter Casey Christian Clark Clay Clinton Crittenden Cumberland
Daviess Edmonson Elliott Estill Fayette Fleming Floyd Franklin Fulton Gallatin
Garrard Grant Graves Grayson Green Greenup Hancock Hardin Harlan Harrison Hart
Henderson Henry Hickman Hopkins Jackson Jefferson Jessamine Johnson Kenton Knott
Knox LaRue Laurel Lawrence Lee Leslie Letcher Lewis Lincoln Livingston Logan Lyon
Madison Magoffin Marion Marshall Martin Mason McCracken McCreary McLean Meade
Menifee Mercer Metcalfe Monroe Montgomery Morgan Muhlenberg Nelson Nicholas Ohio
Oldham Owen Owsley Pendleton Perry Pike Powell Pulaski Robertson Rockcastle Rowan
Russell Scott Shelby Simpson Spencer Taylor Todd Trigg Trimble Union Warren
Washington Wayne Webster Whitley Wolfe Woodford""".split()

# the five counties whose election-night PDF carries no usable precinct results
NO_PDF = {
    "Casey": "Cumulative report, no precinct breakdown",
    "Elliott": "Election Summary, no precinct breakdown",
    "Graves": "precinct reporting-status page, no contest tables",
    "Jackson": "deck labelled 'TEST RESULTS', dated 10/12/2026",
    "Laurel": "image-only PDF, no text layer",
}
# Laurel's PDF has no text layer, so its county name cannot be read from it;
# it was confirmed from the ENR precinct view's own <h4> heading instead.
NO_TEXT_LAYER = {"Laurel"}


def norm(s):
    return re.sub(r"[^A-Z]", "", (s or "").upper())


def get(url, accept="*/*", referer=SBE_PAGE, data=None, timeout=90):
    """-> (status, body). Never raises for an HTTP status."""
    req = urllib.request.Request(url, data=data)
    req.add_header("User-Agent", UA)
    req.add_header("Accept", accept)
    req.add_header("Accept-Language", "en-US,en;q=0.9")
    req.add_header("Referer", referer)
    if data is not None:
        req.add_header("Content-Type",
                       "application/x-www-form-urlencoded; charset=UTF-8")
        req.add_header("X-Requested-With", "XMLHttpRequest")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:                                  # noqa: BLE001
        return None, repr(e).encode()


# --------------------------------------------------------------- layer 1
def layer1(download=True, year=2026, outdir=None):
    """Enumerate and fetch the certified per-county precinct CSVs.

    `year` exists so --selftest-2024 can exercise this exact code path against
    the already-populated 2024 library: the 2026 download branch is dead code
    until certification, and dead code that runs unattended is a liability.

    -> (n_downloaded, n_expected, posted_names)
    """
    sp_list = f"{year}ElectionReports"
    api = sp_api(year)
    outdir = outdir or CSV_DIR
    print(f"LAYER 1  certified per-county precinct CSVs (elect.ky.gov, "
          f"{sp_list})")
    print(f"  GET {api}")
    status, body = get(api, accept="application/json;odata=nometadata")
    if status != 200:
        print(f"  !! SharePoint list API returned {status}; cannot enumerate.")
        print("     This layer was reachable from plain urllib on 2026-11-07, "
              "so a non-200 here is a real change, not bot protection.")
        return -1, 120, []
    try:
        items = json.loads(body)["value"]
    except Exception as e:                                  # noqa: BLE001
        print(f"  !! list API body did not parse as JSON: {e}")
        return -1, 120, []

    files = [x for x in items if "." in (x.get("FileLeafRef") or "")]
    folders = sorted({x["FileDirRef"].split(f"{sp_list}/")[-1].split("/")[0]
                      for x in items if f"{sp_list}/" in x["FileDirRef"]})
    print(f"  list has {len(items)} items, {len(files)} files; "
          f"top-level folders: {folders}")

    # the 2026 general per-county CSVs, whatever the county spells them
    want = re.compile(rf"_{year}g_summary\.csv$", re.I)
    posted = {}
    for x in files:
        d = x["FileDirRef"]
        if "/General/" not in d:
            continue
        if not want.search(x["FileLeafRef"]):
            continue
        posted[d.rsplit("/", 1)[-1]] = (d + "/" + x["FileLeafRef"],
                                        x.get("FileSizeDisplay"))
    recaps = [x for x in files if "/GeneralRecaps" in x["FileDirRef"]]

    # General/ holds 120 county folders plus STATEWIDE; count them separately
    # so "121 of 120" can never be printed.
    statewide = "STATEWIDE" in {k.upper() for k in posted}
    n_counties = sum(1 for k in posted if k.upper() != "STATEWIDE")

    print(f"  General/<COUNTY>/*_{year}g_summary.csv posted: "
          f"{n_counties} of 120 counties"
          f"{', plus General/STATEWIDE' if statewide else ''}")
    print(f"  GeneralRecaps/ (per-county precinct recap PDFs) posted: "
          f"{len(recaps)} of 120")

    if not posted:
        print("  -> 0 of 120 posted. Expected on/after 2026-11-23: the State")
        print("     Board of Elections meets to tabulate votes and make out")
        print("     certificates not later than the third Monday after the")
        print("     election, KRS 118.425(5). The 2024 analogue appeared")
        print("     2024-11-25, the day of that meeting. County clerks owe")
        print("     precinct rosters and recapitulation sheets within 30 days,")
        print("     by 2026-12-03, KRS 117.275(7) and KRS 117.355(3).")
        return 0, 120, []

    if not download:
        return 0, 120, sorted(posted)

    os.makedirs(outdir, exist_ok=True)
    n = 0
    for folder in sorted(posted):
        path, size = posted[folder]
        url = "https://elect.ky.gov" + urllib.parse.quote(path)
        st, body = get(url)
        if st != 200 or not body.startswith(b'"Line"'):
            print(f"  !! {folder}: status {st}, "
                  f"{len(body)} bytes, head {body[:40]!r}")
            continue
        out = os.path.join(outdir, os.path.basename(path))
        with open(out, "wb") as fh:
            fh.write(body)
        n += 1
        shown = (os.path.relpath(out, HERE)
                 if os.path.abspath(out).startswith(HERE) else out)
        print(f"  {folder:<14} {len(body):>9,} bytes -> {shown}")
        time.sleep(1.0)              # serial, >= 1 s between requests
    n_got_counties = sum(
        1 for k in posted if k.upper() != "STATEWIDE"
        and os.path.exists(os.path.join(outdir,
                                        os.path.basename(posted[k][0]))))
    print(f"  downloaded {n} of {len(posted)} posted files "
          f"({n_got_counties} of 120 counties"
          f"{', plus STATEWIDE' if statewide else ''})")
    return n_got_counties, 120, sorted(posted)


# --------------------------------------------------------------- layer 2
def layer2_probe():
    """One probe of the ENR structured precinct view, to record the 403."""
    print("LAYER 2  ENR structured precinct view (vrsws.sos.ky.gov)")
    url = f"{ENR}/GetPrecinctsForContestAndCounty"
    body = urllib.parse.urlencode({"contest": CONTEST_ID[1],
                                   "county": 3}).encode()
    status, got = get(url, accept="*/*", referer=f"{ENR}/Statewide", data=body)
    aup = b"Acceptable Use Policy" in got
    print(f"  POST {url}  contest={CONTEST_ID[1]}&county=3")
    print(f"  -> HTTP {status}, {len(got)} bytes"
          f"{', KY SBE Acceptable Use Policy page' if aup else ''}")
    if status == 200 and not aup:
        print("  !! This layer now answers a scripted client. That is a")
        print("     CHANGE from 2026-11-07. Harvesting it is ~125 throttled")
        print("     POSTs: contest ids " + repr(CONTEST_ID) + ", county ids")
        print("     3..122, roughly 60 requests per window before a")
        print("     multi-minute 403, so sleep >=1.2s and back off on 403.")
        print("     Prefer layer 1 anyway once it is posted.")
        return True
    print("  -> as expected: not scriptable (Akamai Bot Manager, TLS")
    print("     fingerprint checked). Circumvention declined by policy.")
    tsv = os.path.join(RAW, "enr_precinct_5counties.tsv")
    if os.path.exists(tsv):
        rows = [l for l in open(tsv, encoding="utf-8")
                if l.strip() and not l.startswith("#")]
        counties = {l.split("\t")[0] for l in rows}
        ok = counties == set(NO_PDF)
        print(f"  on disk: {os.path.relpath(tsv, HERE)} "
              f"{len(rows)} rows, counties {sorted(counties)} "
              f"{'OK' if ok else '!! EXPECTED ' + str(sorted(NO_PDF))}")
        return ok
    print(f"  !! missing {os.path.relpath(tsv, HERE)} - see the manual "
          f"procedure below")
    return False


# --------------------------------------------------------------- layer 3
def layer3_verify(probe=True, extract=True):
    """Verify the election-night PDF set on disk. Never re-downloads.

    With extract=True it also writes `pdftotext -layout` output to
    _raw/KY/precinct_txt/{id}.txt, which is exactly what KY_build.py parses,
    so fetch -> build needs no manual step. The county-name check reads the
    same extraction rather than running pdftotext twice.
    """
    print("LAYER 3  ENR per-county election-night PDFs")
    if probe:
        status, got = get(f"{ENR}/PrecinctPdf/3", referer=f"{ENR}/Statewide")
        aup = b"Acceptable Use Policy" in got
        print(f"  GET {ENR}/PrecinctPdf/3 -> HTTP {status}, {len(got)} bytes"
              f"{', KY SBE Acceptable Use Policy page' if aup else ''}")
        if status == 200 and got[:4] == b"%PDF":
            print("  !! This layer now answers a scripted client - a CHANGE "
                  "from 2026-11-07.")
        else:
            print("  -> as expected: not scriptable. Circumvention declined.")

    if not os.path.isdir(PDF_DIR):
        print(f"  !! {os.path.relpath(PDF_DIR, HERE)} does not exist")
        return False
    if extract:
        os.makedirs(TXT_DIR, exist_ok=True)
        print(f"  extracting text to {os.path.relpath(TXT_DIR, HERE)}/ "
              f"(this is KY_build.py's input; takes a few minutes)")

    ok = True
    missing, small, misnamed = [], [], []
    verified = 0
    for i, county in enumerate(SBE_ORDER):
        cid = i + 3
        path = os.path.join(PDF_DIR, f"PrecinctPdf_{cid}.pdf")
        if not os.path.exists(path):
            missing.append((cid, county))
            continue
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            head = fh.read(5)
        if head[:4] != b"%PDF" or size < 20_000:
            small.append((cid, county, size))
            continue
        txt_out = os.path.join(TXT_DIR, f"{cid}.txt") if extract else None
        txt = extract_text(path, txt_out)
        if county in NO_TEXT_LAYER:
            continue
        got = county_in_text(txt)
        if got is None:
            misnamed.append((cid, county, "no county name found"))
        elif norm(got) != norm(county):
            misnamed.append((cid, county, got))
        else:
            verified += 1

    total = sum(os.path.getsize(os.path.join(PDF_DIR, f))
                for f in os.listdir(PDF_DIR) if f.endswith(".pdf"))
    have = len(SBE_ORDER) - len(missing) - len(small)
    print(f"  {have} of 120 PDFs present and non-trivial, "
          f"{total / 1e6:.0f} MB total")
    checkable = 120 - len(NO_TEXT_LAYER)
    print(f"  county name read from inside each PDF matches the id->county "
          f"order for {verified} of {checkable} checkable "
          f"({', '.join(sorted(NO_TEXT_LAYER))} excluded: no text layer, "
          f"confirmed from the ENR precinct view's heading instead)")
    if verified < checkable and not (missing or small or misnamed):
        print("  !! pdftotext unavailable, so names could not be checked and "
              "no text was extracted for KY_build.py")
        ok = False
    if extract:
        n_txt = len([f for f in os.listdir(TXT_DIR) if f.endswith(".txt")])
        print(f"  {n_txt} text files in {os.path.relpath(TXT_DIR, HERE)}/ "
              f"-> pass that directory to KY_build.py")
    for cid, c in missing:
        print(f"  !! missing id {cid} = {c}")
        ok = False
    for cid, c, s in small:
        print(f"  !! id {cid} = {c}: {s} bytes, not a usable PDF")
        ok = False
    for cid, c, g in misnamed:
        print(f"  !! id {cid}: expected {c}, PDF says {g!r}")
        ok = False
    if ok:
        print("  -> on-disk set verified; nothing to re-download")
    return ok


def extract_text(path, out_path=None):
    """`pdftotext -layout` the whole PDF; also save it when out_path is given.

    KY_build.py parses these .txt files, so extracting them here means the
    pipeline is fetch -> build with no manual step in between.
    -> text, or None if pdftotext is unavailable or fails
    """
    import shutil
    import subprocess
    if not shutil.which("pdftotext"):
        return None
    try:
        txt = subprocess.run(["pdftotext", "-layout", path, "-"],
                             capture_output=True,
                             timeout=600).stdout.decode("utf-8", "replace")
    except Exception:                                       # noqa: BLE001
        return None
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(txt)
    return txt


def county_in_text(txt):
    """County name printed inside a PrecinctPdf's extracted text."""
    if txt is None:
        return None
    pats = [
        r"OFFICIAL BALLOT FOR\s+(.+?)\s+COUNTY",
        r"^\s*KY\s+(.+?)\s+County\s+\d{6}",
        r"\b(\S[A-Za-z' .]*?)\s+County,\s*Kentucky\b",
        r"\s{3,}(\S[A-Za-z' .]*?)\s+County\s*$",
        r"^\s*(\S[A-Za-z' .]*?)\s+County\s+General",
        r"^\s*(\S[A-Za-z' .]*?)\s+2026 General Election",
    ]
    for p in pats:
        m = re.search(p, txt[:6000], re.I | re.M)
        if m:
            cand = m.group(1).strip()
            if 2 < len(cand) < 20 and norm(cand):
                return cand
    return None


def manual_procedure():
    print()
    print("MANUAL PROCEDURE for layers 2-3 (needs a real browser; no script")
    print("can do this, and no attempt should be made to make one)")
    print("  1. Open https://vrsws.sos.ky.gov/liveresults/Statewide in a")
    print("     browser. Note: the bare directory /liveresults/ returns 403")
    print("     even from a working browser session - use /Statewide.")
    print("  2. Layer 3, the 120 PDFs: visit")
    print("       https://vrsws.sos.ky.gov/liveresults/PrecinctPdf/<id>")
    print("     for id 3..122 and save each as")
    print("       _raw/KY/precinct_pdf/PrecinctPdf_<id>.pdf")
    print("     ids 1, 2 and 123+ return HTTP 500 - 3..122 is the whole set.")
    print("     Throttle: the app 403s everything for several minutes after")
    print("     roughly 60 requests in a window.")
    print("  3. Layer 2, the 5 counties in step 4 below: on a County page")
    print("     (/liveresults/County?id=<id>) click the contest's 'Precinct")
    print("     Results' button, which POSTs")
    print("       /liveresults/GetPrecinctsForContestAndCounty")
    print("       body: contest=<contestId>&county=<countyId>")
    print("     contest ids " + repr(CONTEST_ID))
    print("     and record precinct / candidate / partyid / votes into")
    print("       _raw/KY/enr_precinct_5counties.tsv")
    print("     (partyid 1=DEM 2=REP 6=IND 7=LIB 10=Kentucky Party,")
    print("      blank=Write-In)")
    print("  4. Counties whose PDF is unusable, so they need step 3:")
    for c in sorted(NO_PDF):
        print(f"       id {SBE_ORDER.index(c) + 3:>4}  {c:<9} "
              f"{NO_PDF[c]}")
    print("  5. Re-run this script to verify the set, then KY_build.py.")
    print()
    print("id -> county mapping (ENR county id = index into the State Board's")
    print("own 2026 results-page <select> + 3):")
    for i in range(0, 120, 6):
        print("  " + "  ".join(f"{i + j + 3:>3}={SBE_ORDER[i + j]:<13}"
                               for j in range(6) if i + j < 120))


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layer", choices=["1", "2", "3", "all"], default="all")
    ap.add_argument("--no-probe", action="store_true",
                    help="skip the two one-shot 403 probes of vrsws.sos.ky.gov")
    ap.add_argument("--no-download", action="store_true",
                    help="layer 1: enumerate only, do not download")
    ap.add_argument("--no-extract", action="store_true",
                    help="layer 3: verify only, do not write "
                         "_raw/KY/precinct_txt/*.txt")
    ap.add_argument("--selftest-2024", action="store_true",
                    help="run layer 1 against the populated 2024 library to "
                         "prove the enumerate+download path works, writing to "
                         "a scratch dir; nothing in _raw/KY is touched")
    a = ap.parse_args()

    if a.selftest_2024:
        import tempfile
        tmp = tempfile.mkdtemp(prefix="ky_selftest_")
        print("SELF-TEST: layer 1 against 2024ElectionReports, which is "
              "already populated.")
        print(f"  writing to {tmp} (scratch; _raw/KY untouched)\n")
        n, want, posted = layer1(download=True, year=2024, outdir=tmp)
        got = len(os.listdir(tmp))
        bad = [f for f in os.listdir(tmp)
               if os.path.getsize(os.path.join(tmp, f)) < 5_000]
        print(f"\nSELF-TEST RESULT: enumerated {len(posted)} folders, "
              f"{n} of {want} counties downloaded, {got} files on disk")
        if bad:
            print(f"  !! {len(bad)} suspiciously small: {bad[:5]}")
        ok = n == want and not bad
        print("  -> enumerate+download PROVEN. The 2026 branch is this same "
              "code with year=2026; it will work once the files are posted."
              if ok else
              "  !! the download path is NOT proven - fix before "
              "certification day.")
        return 0 if ok else 1

    n1, want1, _ = (0, 120, [])
    ok2 = ok3 = True
    if a.layer in ("1", "all"):
        n1, want1, _ = layer1(download=not a.no_download)
        print()
    if a.layer in ("2", "all"):
        ok2 = layer2_probe()
        print()
    if a.layer in ("3", "all"):
        ok3 = layer3_verify(probe=not a.no_probe, extract=not a.no_extract)

    if a.layer == "all":
        manual_procedure()

    print()
    if n1 < 0:
        print("RESULT: layer 1 could not be enumerated - investigate.")
        return 1
    if n1 >= want1:
        print(f"RESULT: all {want1} certified CSVs in "
              f"{os.path.relpath(CSV_DIR, HERE)}. These supersede the "
              f"election-night PDFs for vote counts; re-point KY_build.py at "
              f"them, and keep the PDFs as the only source of "
              f"undervotes/overvotes and mode splits.")
        return 0
    if not (ok2 and ok3):
        print("RESULT: layer 1 not posted AND the on-disk layer 2/3 set is "
              "incomplete or damaged. Follow the manual procedure above.")
        return 1
    print(f"RESULT: layer 1 posted {n1} of {want1} - expected before "
          f"2026-11-23 (KRS 118.425(5)). Layers 2-3 verified on disk, so "
          f"KY_build.py can rebuild the election-night CSV unchanged. "
          f"Exiting 2: not an error, just not certified yet.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
