#!/usr/bin/env python3
"""Re-runnable fetch of Washington's statewide 2026 general precinct export.

    python3 -I WA_fetch.py [--raw-dir DIR] [--date 2026-11-03] [--timeout 180]

Writes into _raw/WA/ (default: the _raw/WA next to this script):

    WA_2026G_Summary_and_Precinct_Results.xlsx   statewide precinct export
    WA_2026G_All_Results.xlsx                    county-level export
    WA_api_jurisdictions_Washington.json         jurisdiction + election list
    WA_api_elections_washington_<pid>_data.json  election payload
    WA_api_stats_<asOf>.json                     SNAPSHOT, never overwritten
    WA_fetch_provenance.json                     what this run actually resolved
    national_county2020.txt                      Census county FIPS (if absent)
    WA_2026_house_county_totals_published.csv    reconciliation target
    WA_2026_house_district_totals_published.csv  reconciliation target

Standard library only, except that the two reconciliation-target CSVs are
extracted from the workbook with openpyxl (same dependency WA_build.py needs);
pass --no-totals to skip that step.  All requests are serial.

================================  WHY THIS SCRIPT EXISTS  ====================

Washington is on the Enhanced Voting platform.  `jurisdiction.mediaExportPath`
is NULL, so there is no `export-<id>.json` bulk file as in GA/UT.  The
statewide precinct data is an XLSX whose blob name is a GUID that CHANGES ON
EVERY PUBLISH, and there is no "latest" alias.

    /results/public/api/elections/washington/<publicElectionId>/data
        -> election.publicReportCategories[].reports[].blobName
    /cdn/results/<jurisdiction.id>/<blobName>        <- 200
    /cdn/results/<blobName>                          <- 404 (XML error body)

A SUPERSEDED BLOB URL KEEPS RETURNING HTTP 200 WITH THE OLD BYTES.  Virginia
measured this first, and Washington has now been measured doing exactly the
same thing.  WA's blobName rotated from

    Results_58a871ca-c83f-46fd-a4dc-4e75c524bee9.xlsx   (publish 12:34:56Z)
 -> Results_8fc2881f-7279-4051-aff2-4c2f32f12911.xlsx   (publish 22:43:31Z)

and after the rotation the OLD url still answered:

    HTTP 200, Content-Type application/octet-stream, 38,905,394 bytes,
    sha256 d6a21a99...  -- the superseded snapshot, served intact.

No 404, no redirect, no change in content type, and the workbook's own
internal dates do not move either.  A hard-coded GUID therefore serves a
silently frozen snapshot forever, and nothing about the response reveals it.
So:

    NEVER read a recorded URL back.  Re-derive blobName from the API on
    every single run.  This script has no blob URL constant, by design.

The election is resolved BY DATE, not by id.  Georgia found that
publicElectionIds are assigned by hand, so an amended canvass can land as a
NEW id on the SAME date -- precisely the risk at a certification re-run.
Resolving by date surfaces that as an extra candidate rather than quietly
pinning the superseded id.

=========================  DO NOT "SIMPLIFY" TO THE JSON API  ===============

The public ballot-item API returns the same geography and is STRICTLY WORSE:

  * IT REDACTS SMALL PRECINCTS.  Any precinct under roughly 10 ballots cast
    comes back with `voteCount: null` for every ballot option.  The XLSX
    publishes those same precincts as real integers.  Coercing null to 0 drops
    real votes and makes most counties miss their published control by 1-30
    (Snohomish CD 1: 5 such precincts, 23 votes).  NULL IS NOT ZERO.  If you
    ever do fall back to the API, carry null through as missing.

  * Its "nothing here" signals are all FALSE NEGATIVES.  The statewide /data
    call returns `precincts: []` and `ballotItemWithBreakdown: null`, and every
    county in `childLocalities` carries `hasPrecinctStatus: false` and
    `precinctsReporting: null` -- while 9,035 precinct units sit one hop away
    at locality scope.  Do not record a negative off those fields.

The fallback walk, for the record (RI pattern):
    .../elections/washington/<pid>/data/ballot-item/<statewide contest id>
        -> breakdownResults[] per county: locality.shortName + parentBallotItemId
    .../elections/<county shortName>/<pid>/data/ballot-item/<parentBallotItemId>
        -> breakdownResults[] per precinct

===========================  CONTENT, NOT STATUS CODE  ======================

The precinct data exceeds Excel's 1,048,576-row limit, so it is SPLIT ACROSS
TWO SHEETS: 'Precinct Results' and 'Precinct Results (2)'.  Reading only the
first silently loses about half the state.  This script asserts both sheets
exist and both carry data rows before it accepts the download.
"""

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HOST = "https://results.votewa.gov"
API = HOST + "/results/public/api"
CDN = HOST + "/cdn/results"
JURISDICTION = "Washington"          # path segment for /jurisdictions/<J>
SHORTNAME = "washington"             # path segment for /elections/<shortName>
DEFAULT_DATE = "2026-11-03"
CENSUS_COUNTY_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
                     "national_county2020.txt")

# results.votewa.gov serves scripted clients fine, but send browser headers
# anyway: several state election hosts 403 a default urllib UA (sos.nh.gov,
# enr.indianavoters.in.gov), and a 403 is usually a header problem.
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": HOST + "/results/public/washington",
}

OFFICE_RE = re.compile(
    r"^Congressional District (\d+) - U\.S\. Representative$", re.I)
XLNS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELNS = ("{http://schemas.openxmlformats.org/officeDocument/2006/"
         "relationships}")


class FetchError(RuntimeError):
    pass


def log(msg):
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def get(url, timeout, want_json=False):
    """One serial GET.  Returns (bytes, content_type)."""
    req = urllib.request.Request(url, headers=HEADERS)
    time.sleep(1.1)          # serial, >= 1 s between requests (2026-11-26)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            code = resp.status
        log(f"  HTTP {code} {len(body):,} bytes first {body[:2]!r}  {url[-80:]}")
    except urllib.error.HTTPError as exc:
        raise FetchError(f"{url} -> HTTP {exc.code}") from exc
    except Exception as exc:
        raise FetchError(f"{url} -> {exc.__class__.__name__}: {exc}") from exc
    # "Check Content-Type, not HTTP status": a 200 with an HTML or XML error
    # body is the normal failure mode on these hosts, not a 4xx.
    if not body:
        raise FetchError(f"{url} -> HTTP {code} with an EMPTY body")
    if want_json:
        if "json" not in ctype.lower():
            raise FetchError(f"{url} -> HTTP {code} but Content-Type={ctype!r}"
                             f"; first bytes {body[:120]!r}")
        try:
            return json.loads(body.decode("utf-8")), ctype
        except Exception as exc:
            raise FetchError(f"{url} -> undecodable JSON: {exc}") from exc
    return body, ctype


def head_status(url, timeout):
    """Status code only, for the path-rule assertion.  Never raises."""
    req = urllib.request.Request(url, headers=HEADERS, method="GET")
    time.sleep(1.1)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:
        return None


def en(texts):
    """Enhanced Voting stores display text as [{languageId, text}]."""
    if not texts:
        return ""
    for t in texts:
        if t.get("languageId") == "en":
            return t.get("text") or ""
    return texts[0].get("text") or ""


def safe_name(s):
    return re.sub(r"[^0-9A-Za-z._-]+", "_", s).strip("_")


def parse_ts(s):
    """Parse this feed's timestamps, or None.

    The feed is inconsistent about fractional seconds: it emits SEVEN digits
    on most entries ('...T04:11:49.8866667+00:00') and as few as TWO on others
    ('...T21:29:26.18+00:00').  datetime.fromisoformat accepts only 3 or 6
    before Python 3.11, so a naive call raises ValueError on BOTH shapes -- and
    if that exception is swallowed, a staleness check silently reports nothing
    stale.  Normalize the fraction to exactly 6 digits first.
    """
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    s = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), s)
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


# --------------------------------------------------------------------------
# step 1-2: jurisdiction, then resolve the election BY DATE
# --------------------------------------------------------------------------

def resolve_election(raw_dir, date, timeout):
    url = f"{API}/jurisdictions/{JURISDICTION}"
    juris, _ = get(url, timeout, want_json=True)
    with open(os.path.join(raw_dir, "WA_api_jurisdictions_Washington.json"),
              "w", encoding="utf-8") as fh:
        json.dump(juris, fh, indent=1)

    jid = juris.get("id")
    if not jid:
        raise FetchError(f"{url} -> no jurisdiction id in payload")
    counties = juris.get("childLocalities") or []
    log(f"jurisdiction id {jid}  childLocalities {len(counties)}")
    if len(counties) != 39:
        log(f"  ! WARNING: expected 39 Washington counties, feed has "
            f"{len(counties)}")

    # If this ever stops being null, Enhanced Voting has given WA the GA/UT
    # style bulk export and that is a much better source than the XLSX.
    if juris.get("mediaExportPath"):
        log("  ! NOTE: jurisdiction.mediaExportPath is now populated: "
            f"{CDN}/{juris['mediaExportPath']} -- a bulk JSON export now "
            "exists; prefer it over the XLSX and re-check the build.")

    elections = juris.get("elections") or []
    matches = [e for e in elections if e.get("electionDate") == date]
    if not matches:
        have = sorted({e.get("electionDate") for e in elections})
        raise FetchError(f"no election dated {date}; feed offers {have}")
    for e in matches:
        log(f"  election on {date}: publicElectionId={e['publicElectionId']!r} "
            f"name={en(e.get('name'))!r}")
    if len(matches) > 1:
        # Georgia's lesson: ids are hand-assigned, so an amended canvass can
        # appear as a second id on the same date.  Surface it; pick the one
        # that actually carries congressional contests and published last.
        log(f"  ! {len(matches)} elections share {date}; probing each")
    return juris, jid, matches


def load_election_data(pid, raw_dir, timeout):
    url = f"{API}/elections/{SHORTNAME}/{pid}/data"
    data, _ = get(url, timeout, want_json=True)
    path = os.path.join(
        raw_dir, f"WA_api_elections_{SHORTNAME}_{safe_name(pid)}_data.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    return data, url, path


def pick_election(matches, raw_dir, timeout):
    """Among same-date ids, choose the one with House contests, latest publish."""
    scored = []
    for e in matches:
        pid = e["publicElectionId"]
        data, url, path = load_election_data(pid, raw_dir, timeout)
        items = data.get("ballotItems") or []
        n_house = sum(1 for b in items if OFFICE_RE.match(en(b.get("name"))))
        pub = (data.get("election") or {}).get("publishDate") or ""
        log(f"  {pid}: ballotItems={len(items)} houseContests={n_house} "
            f"publishDate={pub}")
        scored.append((n_house, pub, pid, data, url, path))
    scored.sort(key=lambda t: (t[0], t[1]))
    best = scored[-1]
    if best[0] == 0:
        raise FetchError("no election on that date carries any "
                         "'Congressional District N - U.S. Representative' "
                         "contest; refusing to guess")
    if len(scored) > 1:
        log(f"  -> chose {best[2]} ({best[0]} House contests, "
            f"publishDate {best[1]})")
    return best[2], best[3], best[4], best[5]


# --------------------------------------------------------------------------
# step 3-4: derive the blob names and download serially
# --------------------------------------------------------------------------

def report_blobs(data):
    """election.publicReportCategories[].reports[] -> {reportName: blobName}."""
    election = data.get("election") or {}
    cats = election.get("publicReportCategories") or []
    out = []
    for c in cats:
        for r in (c.get("reports") or []):
            if r.get("blobName"):
                out.append((r.get("reportName") or "", r["blobName"]))
    if not out:
        raise FetchError(
            "election.publicReportCategories carries no reports[].blobName. "
            "The precinct XLSX is published through that field only; there is "
            "no stable alias to fall back on. Check whether the SoS has "
            "stopped publishing the export, or whether mediaExportPath "
            "appeared instead.")
    return out, election


def choose_report(blobs, needles, label):
    for name, blob in blobs:
        low = name.lower()
        if all(n in low for n in needles):
            return name, blob
    raise FetchError(f"no report whose name contains {needles} ({label}); "
                     f"available: {[n for n, _ in blobs]}")


def blob_url(jid, blob):
    # The jurisdiction id segment is mandatory.  /cdn/results/<blobName>
    # without it returns 404 with an XML error body, as do
    # /cdn/results/<electionId>/<blobName> and
    # /results/public/api/reports/<blobName>.
    return f"{CDN}/{jid}/{urllib.parse.quote(blob)}"


def download(url, dest, timeout):
    body, ctype = get(url, timeout)
    if len(body) < 10000:
        raise FetchError(f"{url} -> only {len(body)} bytes; "
                         f"well-formed but empty responses are failures")
    with open(dest, "wb") as fh:
        fh.write(body)
    return body, ctype


# --------------------------------------------------------------------------
# step 5: verify CONTENT -- both precinct sheets, both populated
# --------------------------------------------------------------------------

def xlsx_sheet_rows(body):
    """{sheet name: data row count}, stdlib only (zipfile + ElementTree)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile as exc:
        raise FetchError(f"download is not a valid xlsx/zip: {exc}") from exc
    names = zf.namelist()
    if "xl/workbook.xml" not in names:
        raise FetchError(f"no xl/workbook.xml in archive; members {names[:8]}")

    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = {}
    if "xl/_rels/workbook.xml.rels" in names:
        for rel in ET.fromstring(zf.read("xl/_rels/workbook.xml.rels")):
            rels[rel.get("Id")] = rel.get("Target")

    out = {}
    for sh in wb.iter(f"{XLNS}sheet"):
        title = sh.get("name")
        target = rels.get(sh.get(f"{RELNS}id"))
        if not target:
            out[title] = None
            continue
        member = "xl/" + target.lstrip("/").replace("xl/", "", 1)
        if member not in names:
            member = "xl/" + target.lstrip("/")
        if member not in names:
            out[title] = None
            continue
        rows = 0
        with zf.open(member) as fh:                       # stream, don't slurp
            for _, elem in ET.iterparse(fh, events=("end",)):
                if elem.tag == f"{XLNS}row":
                    rows += 1
                    elem.clear()
        out[title] = max(rows - 1, 0)                     # minus header
    return out


def verify_precinct_workbook(body):
    sheets = xlsx_sheet_rows(body)
    log("  workbook sheets: " + ", ".join(
        f"{k}={v}" for k, v in sheets.items()))
    need = ["Precinct Results", "Precinct Results (2)"]
    missing = [n for n in need if n not in sheets]
    if missing:
        raise FetchError(
            f"missing sheet(s) {missing}; sheets present {list(sheets)}. "
            "The precinct data exceeds Excel's 1,048,576-row limit and is "
            "split across BOTH 'Precinct Results' sheets -- accepting only "
            "one silently loses about half the state. If the SoS has changed "
            "the sheet layout, update this check and WA_build.py's reader "
            "together.")
    for n in need:
        if not sheets[n]:
            raise FetchError(f"sheet {n!r} has {sheets[n]} data rows; "
                             "an empty but well-formed sheet is a failure")
    if "Summary Results" not in sheets or not sheets["Summary Results"]:
        raise FetchError("sheet 'Summary Results' missing or empty; it is the "
                         "county-level reconciliation target")
    return sheets


# --------------------------------------------------------------------------
# step 6: /stats SNAPSHOT (never overwrite) -- how we know the count is
#         incomplete rather than merely unofficial
# --------------------------------------------------------------------------

def fetch_stats(raw_dir, pid, as_of, timeout):
    """Per-county 'Estimated Ballots Left to Count', snapshotted per run.

    Washington is all vote-by-mail: ballots postmarked by election day keep
    arriving and keep being counted for weeks, so every total is INCOMPLETE,
    not merely unofficial.  This payload is the counties' own self-reported
    estimate of what is left, each entry carrying its own lastUpdated (several
    run days stale).  Snapshot it rather than overwrite so completion can be
    tracked run to run.
    """
    url = f"{API}/elections/{SHORTNAME}/{pid}/stats"
    stats, _ = get(url, timeout, want_json=True)
    stamp = safe_name(as_of or dt.datetime.now(dt.timezone.utc).isoformat())
    path = os.path.join(raw_dir, f"WA_api_stats_{stamp}.json")
    if os.path.exists(path):
        log(f"  stats snapshot already present, kept: "
            f"{os.path.basename(path)}")
    else:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(stats, fh, indent=1)

    blocks = stats if isinstance(stats, list) else (stats.get("data") or [])
    if not blocks:
        raise FetchError(f"{url} -> well-formed but carries no statistics; "
                         "this payload is the only measure of how incomplete "
                         "the count is, so an empty one is a failure")

    total, entries, stale, oldest = 0.0, 0, 0, None
    now = dt.datetime.now(dt.timezone.utc)
    unparsed = 0
    for s in blocks:
        for g in (s.get("groups") or []):
            for c in (g.get("children") or []):
                v = c.get("value")
                if v is None:
                    continue
                total += v
                entries += 1
                t = parse_ts(c.get("lastUpdated"))
                if t is None:
                    unparsed += 1
                    continue
                if oldest is None or t < oldest:
                    oldest = t
                if (now - t).total_seconds() > 36 * 3600:
                    stale += 1
    if unparsed:
        log(f"  ! {unparsed} lastUpdated values did not parse")
    age = f", oldest {oldest.isoformat()}" if oldest else ""
    log(f"  estimated ballots left to count: {total:,.0f} across {entries} "
        f"counties ({stale} estimates older than 36h{age})")
    if stale:
        log("    those counties' outstanding-ballot estimates are days old, "
            "so the true remainder is larger than this sum")
    return path, total, entries, stale, (oldest.isoformat() if oldest else None)


# --------------------------------------------------------------------------
# reconciliation targets extracted from the workbook's Summary sheet
# --------------------------------------------------------------------------

def write_totals(xlsx_path, raw_dir):
    """County- and district-level published House totals -> two CSVs.

    WA_build.py reads these as its reconciliation targets, so they are
    regenerated from the same workbook the precinct rows come from rather than
    hard-coded anywhere.
    """
    try:
        import openpyxl
    except ImportError:
        log("  ! openpyxl not available; skipping reconciliation-target CSVs "
            "(re-run without --no-totals once it is installed)")
        return None, None

    import csv
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    if "Summary Results" not in wb.sheetnames:
        raise FetchError("workbook has no 'Summary Results' sheet")
    ws = wb["Summary Results"]
    rows, hdr = [], None
    for row in ws.iter_rows(values_only=True):
        if hdr is None:
            hdr = [c for c in row[:8]]
            if hdr[:8] != ["County", "Office Name", "Contest ID",
                           "Ballot Name", "Choice ID", "Party", "Total",
                           "Votes Allowed"]:
                raise FetchError(f"unexpected Summary Results header: {hdr}")
            continue
        if row[0] is None:
            continue
        m = OFFICE_RE.match(str(row[1]).strip())
        if not m:
            continue
        rows.append([
            str(row[0]), m.group(1), str(row[1]), str(row[2]),
            str(row[3]).strip(),
            "" if row[4] is None else str(row[4]).strip(),
            # The Party column has a LEADING SPACE on 100 of the congressional
            # rows (' (Prefers Democratic Party)').  Strip it here and in
            # WA_build.py or the party map misses.
            "" if row[5] is None else str(row[5]).strip(),
            int(row[6]),
        ])
    if not rows:
        raise FetchError("Summary Results carries no congressional rows")

    cpath = os.path.join(raw_dir, "WA_2026_house_county_totals_published.csv")
    with open(cpath, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["county", "district", "office_name", "contest_id",
                    "ballot_name", "choice_id", "party", "total"])
        w.writerows(rows)

    agg = {}
    for r in rows:
        agg.setdefault((int(r[1]), r[4], r[5], r[6]), 0)
        agg[(int(r[1]), r[4], r[5], r[6])] += r[7]
    dpath = os.path.join(raw_dir, "WA_2026_house_district_totals_published.csv")
    with open(dpath, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["district", "ballot_name", "choice_id", "party", "total"])
        for k in sorted(agg, key=lambda x: (x[0], x[1] != "Ballots Cast", x[1])):
            w.writerow([k[0], k[1], k[2], k[3], agg[k]])
    log(f"  reconciliation targets: {len(rows)} county x choice rows, "
        f"{len(agg)} district x choice rows")
    return cpath, dpath


# --------------------------------------------------------------------------

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", default=os.path.join(here, "_raw", "WA"))
    ap.add_argument("--date", default=DEFAULT_DATE,
                    help="election date to resolve, YYYY-MM-DD "
                         "(resolved by DATE, never by a recorded id)")
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--no-totals", action="store_true",
                    help="skip extracting the reconciliation-target CSVs")
    ap.add_argument("--no-census", action="store_true",
                    help="skip fetching the Census county FIPS file")
    ap.add_argument("--new-dir", action="store_true",
                    help="write into a fresh _raw/WA/<YYYY-MM-DDTHHMMSSZ>/ so "
                         "no earlier snapshot is overwritten; WA_build.py "
                         "--latest reads the newest")
    args = ap.parse_args()
    if args.new_dir:
        args.raw_dir = os.path.join(here, "_raw", "WA", dt.datetime.now(
            dt.timezone.utc).strftime("%Y-%m-%dT%H%M%SZ"))
        os.makedirs(args.raw_dir, exist_ok=False)

    raw = args.raw_dir
    os.makedirs(raw, exist_ok=True)
    started = dt.datetime.now(dt.timezone.utc).replace(
        microsecond=0).isoformat().replace("+00:00", "Z")
    log(f"WA_fetch.py  raw_dir={raw}  date={args.date}  started={started}")

    prov_path = os.path.join(raw, "WA_fetch_provenance.json")
    prev = {}
    if os.path.exists(prov_path):
        try:
            prev = json.load(open(prov_path, encoding="utf-8"))
        except Exception:
            prev = {}

    # ---- 1-2  jurisdiction, election by date -----------------------------
    juris, jid, matches = resolve_election(raw, args.date, args.timeout)
    pid, data, data_url, data_path = pick_election(matches, raw, args.timeout)

    election = data.get("election") or {}
    as_of = election.get("asOf")
    publish_date = election.get("publishDate")
    version = election.get("publishVersionId")
    log(f"election {pid}: asOf={as_of} publishDate={publish_date} "
        f"publishVersionId={version}")

    # ---- 3-4  derive blob names fresh, download serially -----------------
    blobs, _ = report_blobs(data)
    for name, blob in blobs:
        log(f"  report {name!r} -> {blob!r}")
    prec_name, prec_blob = choose_report(
        blobs, ("precinct",), "statewide precinct export")
    all_name, all_blob = choose_report(
        blobs, ("all", "results"), "county-level export")

    prec_url = blob_url(jid, prec_blob)
    all_url = blob_url(jid, all_blob)

    # Rotation check.  A blob name that has NOT moved while publishVersionId
    # has is the Virginia failure mode showing up in reverse: note it.
    if prev.get("precinct_blob_name"):
        if prev["precinct_blob_name"] != prec_blob:
            log(f"  blobName ROTATED since last run: "
                f"{prev['precinct_blob_name']} -> {prec_blob}")
        elif prev.get("publish_version_id") not in (None, version):
            log("  ! WARNING: publishVersionId changed but blobName did not; "
                "the bytes at this URL may have been replaced in place -- "
                "compare sha256 below against the previous run's.")
        else:
            log("  blobName unchanged since last run")

    # Document the path rule live rather than in a comment that can rot.
    bare = f"{CDN}/{urllib.parse.quote(prec_blob)}"
    bare_code = head_status(bare, args.timeout)
    if bare_code == 404:
        log("  path rule confirmed: /cdn/results/<blobName> without the "
            "jurisdiction id -> 404")
    else:
        log(f"  ! NOTE: /cdn/results/<blobName> returned {bare_code}, "
            "not the expected 404; the CDN path rule may have changed")

    prec_path = os.path.join(raw, "WA_2026G_Summary_and_Precinct_Results.xlsx")
    log(f"GET {prec_url}")
    prec_body, prec_ctype = download(prec_url, prec_path, args.timeout)
    log(f"  {len(prec_body):,} bytes  Content-Type={prec_ctype}")
    prec_sha = hashlib.sha256(prec_body).hexdigest()
    log(f"  sha256 {prec_sha}")
    if prev.get("precinct_sha256") == prec_sha:
        log("  identical bytes to the previous run")

    # ---- 5  verify content ----------------------------------------------
    sheets = verify_precinct_workbook(prec_body)
    del prec_body

    all_path = os.path.join(raw, "WA_2026G_All_Results.xlsx")
    log(f"GET {all_url}")
    all_body, _ = download(all_url, all_path, args.timeout)
    all_sha = hashlib.sha256(all_body).hexdigest()
    log(f"  {len(all_body):,} bytes  sha256 {all_sha}")
    del all_body

    # ---- 6  /stats snapshot ---------------------------------------------
    (stats_path, stats_total, stats_n, stats_stale,
     stats_oldest) = fetch_stats(raw, pid, as_of, args.timeout)

    # ---- reconciliation targets -----------------------------------------
    cpath = dpath = None
    if not args.no_totals:
        cpath, dpath = write_totals(prec_path, raw)

    # ---- Census county FIPS ---------------------------------------------
    census_path = os.path.join(raw, "national_county2020.txt")
    if not args.no_census and not os.path.exists(census_path):
        log(f"GET {CENSUS_COUNTY_URL}")
        download(CENSUS_COUNTY_URL, census_path, args.timeout)

    # ---- provenance ------------------------------------------------------
    finished = dt.datetime.now(dt.timezone.utc).replace(
        microsecond=0).isoformat().replace("+00:00", "Z")
    prov = {
        "fetched_by": "WA_fetch.py",
        "retrieved": finished,
        "started": started,
        "election_date_requested": args.date,
        "public_election_id": pid,
        "same_date_election_ids": [e["publicElectionId"] for e in matches],
        "jurisdiction_id": jid,
        "api_data_url": data_url,
        "api_stats_url": f"{API}/elections/{SHORTNAME}/{pid}/stats",
        "election_as_of": as_of,
        "election_publish_date": publish_date,
        "publish_version_id": version,
        "precinct_report_name": prec_name,
        "precinct_blob_name": prec_blob,
        "precinct_source_url": prec_url,
        "precinct_sha256": prec_sha,
        "precinct_sheet_rows": sheets,
        "all_results_report_name": all_name,
        "all_results_blob_name": all_blob,
        "all_results_source_url": all_url,
        "all_results_sha256": all_sha,
        "estimated_ballots_left_to_count": stats_total,
        "stats_counties": stats_n,
        "stats_entries_stale_over_36h": stats_stale,
        "stats_oldest_last_updated": stats_oldest,
        "stats_snapshot": os.path.basename(stats_path),
        "files": {
            "precinct_xlsx": os.path.basename(prec_path),
            "all_results_xlsx": os.path.basename(all_path),
            "election_data_json": os.path.basename(data_path),
            "county_totals_csv": cpath and os.path.basename(cpath),
            "district_totals_csv": dpath and os.path.basename(dpath),
            "census_county_fips": os.path.basename(census_path),
        },
        "warning": (
            "precinct_source_url is a RECORD OF WHAT THIS RUN RESOLVED, not an "
            "input. The blobName GUID rotates on every publish and a "
            "superseded blob URL keeps returning HTTP 200 with the OLD bytes, "
            "so re-reading this URL serves a silently stale snapshot. Always "
            "re-run WA_fetch.py to re-derive it."),
        "incomplete": (
            "Washington is all vote-by-mail and these totals are INCOMPLETE, "
            "not merely unofficial. County canvass certification is 21 days "
            "after the general (RCW 29A.60.190); the Secretary of State "
            "certifies no later than the thirtieth day (RCW 29A.60.250)."),
    }
    with open(prov_path, "w", encoding="utf-8") as fh:
        json.dump(prov, fh, indent=1)
    log(f"wrote {os.path.basename(prov_path)}  finished={finished}")
    log("next: python3 -I WA_build.py  (it reads this provenance file)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FetchError as exc:
        log(f"FETCH FAILED: {exc}")
        sys.exit(2)
