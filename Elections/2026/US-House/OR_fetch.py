#!/usr/bin/env python3
"""Re-runnable fetch of Oregon 2026 general US House precinct results.

    python3 -I OR_fetch.py [raw_dir]          # default: ./_raw/OR

Standard library only. Fetches SERIALLY. Snapshots rather than overwrites:
every run writes a timestamped directory under <raw_dir>/snapshots/ and then
refreshes the stable working copies under <raw_dir>/api/ that OR_build.py reads.

WHAT OREGON PUBLISHES, AND WHERE
---------------------------------
Oregon is CENTRALIZED, not a 36-vendor landscape. All 36 county clerks feed one
ASP.NET WebForms app (results.oregonvotes.gov) backed by a WCF JSON service on
an Azure CDN (orresultswebservices.azureedge.us). There is no Clarity/Scytl, no
Enhanced Voting, and no per-county results vendor to enumerate. No host in the
chain rejects a scripted client; a plain urllib request with an ordinary browser
User-Agent is served everywhere. The hard part was discovery, not access.

Resolution chain that produced the precinct endpoint:
    results.oregonvotes.gov page
      -> var ServiceRoot = 'https://orresultswebservices.azureedge.us/'
      -> <ServiceRoot>/Scripts/BuildPrecincts.js
      -> ServiceRoot + 'ResultsAjax.svc/GetMapData?type=' + type
         + '&category=PREC&raceID=' + raceID + '&osn=' + osn
         + '&county=' + countyID + '&party=' + party
The site's own inline handlers always pass osn='0' and party='' for a General.
Passing county=0 is the key move: it returns EVERY county's precincts for the
race in ONE call instead of one call per county.

DEAD ENDS, MEASURED - do not re-walk these
------------------------------------------
* resultsSW.aspx?type=FED&map=PCT returns bytes IDENTICAL to map=CTY (104,279
  bytes). The map parameter accepts PCT and silently ignores it; the Leaflet
  map is county-only. A dead end that looks like a live one.
* The "Statewide and County Exports" page (ResultsExport.aspx) offers 4
  statewide exports + 36 per-county exports in CSV / Excel / RSS / XML. ALL 40,
  in ALL FOUR formats including XML, are COUNTY x contest x candidate. There is
  zero precinct detail in any of them (the XML tag set is just RaceID /
  RaceName / NominatingParty / calcCandidate / calcCandidateVotes /
  calcStatePrecinctsReporting). They are also __doPostBack LinkButtons, not GET
  URLs, so they need __VIEWSTATE + __EVENTVALIDATION + ctl00$MainContent$rblTypes.
* sos.oregon.gov/elections/Pages/electionsresults.aspx is a 404 that returns
  ~101 KB of CMS error chrome. Check the status code, not the body size.
* The .svc has no metadata: ?wsdl and every guessed Get* method name 404. The
  method names and parameters exist only in the front-end scripts.

THE CRITICAL TRAP: A FULL ROSTER OF ZEROS
-----------------------------------------
The PREC feed returns ALL 1,318 Oregon precincts for EVERY district whether or
not the county has transmitted precinct detail. 35 of 36 counties come back
with a complete, correctly-named, correctly-id'd precinct list in which
calcCandidateVotes is 0 for every candidate. A naive ingest therefore yields a
beautiful 1,318-precinct statewide file that is ~80% FICTIONAL ZEROS. Those
zeros are "not reported", NOT a measurement of zero.

So the reporting set is COMPUTED here, as a measured condition, never
hard-coded to "Multnomah only". Any county that starts transmitting is picked
up automatically on the next run, and each run prints the set it measured.

THE FEED'S OWN COUNTERS LIE, IN BOTH DIRECTIONS
-----------------------------------------------
Do not gate on any reporting counter. Measured 2026-11-07:
  * Statewide PrecinctsReporting = '0/1318' and hidPrecinctsReported = 0, and
    EVERY Multnomah precinct row carries IsReported = false -- while Multnomah
    carries 356,929 real votes across 110 precincts.
  * Conversely the certified 2024 archive (eid=107) advertises
    hidPrecinctsReported = 1194 of 1314, which has nothing to do with whether
    precinct-level vote detail is present.
Measure coverage by SUMMING VOTES PER COUNTY. That is what this script does.

IT DOES NOT SELF-HEAL - VERIFIED AGAINST THE CERTIFIED 2024 ARCHIVE
-------------------------------------------------------------------
Unlike Utah's Enhanced Voting export (where precinct detail is a post-canvass
republish of the same URL), the Oregon live feed does NOT complete itself. I
checked the CERTIFIED 2024 general through the same service
(GetMapDataArchive&electionID=107, raceIDs 300031512-300031517 for CD1-CD6):
even post-certification only 5 OF 36 counties ever populated precinct-level US
House votes -- Multnomah 397,065, Jackson 114,361, Wasco 12,690, Hood River
11,998, Jefferson 11,232; about 27% of the 2024 House vote. The other 31 were
still a full roster of zeros. Expect 2026 to improve to roughly a third of the
vote and stop. Do NOT wait on this feed for the other two thirds -- the real
phase-two source is the archive ZIP this script polls for (see below).

Re-run the 2024 check with --check-2024.

THE REAL PRIZE: THE STATEWIDE PRECINCT ZIP
------------------------------------------
The SoS receives every county's precinct results by statute -- ORS 254.545(7),
the clerk "shall electronically send each precinct's election results to the
Secretary of State" -- and archives them as ONE ZIP per election in its records
system (ORMS / Content Manager WebDrawer). This is machine-readable and is the
preferred phase-two source under the no-PDF rule, unlike the county-level
"Abstract of Votes" (which is county-level per office and therefore not a
precinct source at all; the 2024 edition is dated December 12, 2024).

Found via a plain-text "Precinct Data" block near the bottom of
sos.oregon.gov/elections/Pages/electionhistory.aspx -- easy to miss, and the
SoS "Election Results" landing page does not mention it.

Container ESNF/18/1 holds 22 of these, titled
"<YEAR> <Election> Precinct Level Results by County", back to 2010, including
"2026 Primary Election Precinct Level Results by County" (EPD/26/113, record
16272789, 170.52 MB) and "2022 General Election Precinct Level Results by
County" (EPD/26/115, 116.99 MB). This script polls that container every run and
reports whether the 2026 GENERAL edition has appeared.

RETRIEVAL QUIRK - CASE AND PATH BOTH MATTER (measured, exactly as encoded)
-------------------------------------------------------------------------
Working:  https://records.sos.state.or.us/ORSOSWebDrawer/RecordView/<id>
          -> HTTP 200, Content-Type application/zip, 178,804,397 bytes for
             record 16272789. That exact path, that exact casing.
Traps:
  * /Record/<id>/File/document  -> HTTP 404, text/html.
  * /Record/<id>/File/Document  -> HTTP 500 WITH 409,600 bytes of
    application/zip body: a TRUNCATED file behind an error status. Checking
    only the status code LOSES the file; checking only the Content-Type SHIPS A
    CORRUPT ONE. Verify the FULL byte length against the record's stated
    "File size" -- which is why download_archive() does all three.
  * /Record/<id>/file/document.zip -> HTTP 200 but text/html.
  * The ORSOSCMSearch/Search/SearchMain.aspx search UI returns the bare form
    with "Total - 0 Records" even when fed the SoS's own query string; it needs
    a real postback. Enumerate via the container listing instead, which is a
    plain GET.

COUNTY JOIN - NEVER ON THE SoS id
---------------------------------
The SoS internal CountyID is NEITHER alphabetical NOR the FIPS county code:
01=Josephine, 02=Curry, 03=Jackson, 04=Coos, 05=Klamath, 06=Lake, 07=Douglas,
08=Harney, 09=Lane, 10=Deschutes, 11=Malheur, 12=Crook, 13=Benton, 14=Linn,
15=Jefferson, 16=Grant, 17=Lincoln, 18=Wheeler, 19=Polk, 20=Baker, 21=Marion,
22=Yamhill, 23=Clackamas, 24=Wasco, 25=Hood River, 26=Multnomah, 27=Sherman,
28=Washington, 29=Tillamook, 30=Gilliam, 31=Union, 32=Morrow, 33=Wallowa,
34=Umatilla, 35=Columbia, 36=Clatsop. Arithmetic on it is wrong for 34 of 36
counties. ALWAYS join on CountyName, via _raw/OR/OR_sos_county_id_map.csv
(regenerated by this script), whose FIPS column is verified against
www2.census.gov/geo/docs/reference/codes2020/national_county2020.txt.
"""

import argparse
import csv
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request

RESULTS_HOST = "https://results.oregonvotes.gov"
SERVICE_ROOT = "https://orresultswebservices.azureedge.us"
SVC = SERVICE_ROOT + "/ResultsAjax.svc"
FED_PAGE = RESULTS_HOST + "/resultsSW.aspx?type=FED&map=CTY"
RECORDS_HOST = "https://records.sos.state.or.us"
ARCHIVE_CONTAINER = (
    RECORDS_HOST + "/ORSOSWebDrawer/Record?q=Container:ESNF/18/1&sortBy=recTitle+"
)
ELECTION_HISTORY = "https://sos.oregon.gov/elections/Pages/electionhistory.aspx"
CENSUS_COUNTIES = (
    "https://www2.census.gov/geo/docs/reference/codes2020/national_county2020.txt"
)

# The certified 2024 general, used by --check-2024 to demonstrate that the live
# feed does not self-heal. eid comes from hidElectionDate on Default.aspx?eid=N.
EID_2024_GENERAL = "107"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HTML_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
JSON_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": FED_PAGE,
}

PAUSE = 1.0          # seconds between requests; fetch serially, be polite
RETRIES = 3
EXPECTED_PRECINCTS = 1318   # statewide roster; see verify_roster()


# --------------------------------------------------------------------------
# transport
# --------------------------------------------------------------------------

def _get(url, headers, timeout=240):
    """Serial GET with retries. Returns (status, info, body_bytes).

    Deliberately does NOT raise on a non-2xx status: the archive host returns
    HTTP 500 with a real (truncated) zip body, and the caller has to be able to
    see both the status and the bytes to tell a usable file from a corrupt one.
    """
    last = None
    for attempt in range(1, RETRIES + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                return f.getcode(), f.info(), f.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            return e.code, e.headers, body
        except Exception as e:                       # transport-level only
            last = e
            if attempt < RETRIES:
                sys.stderr.write(f"    retry {attempt}/{RETRIES}: {e}\n")
                time.sleep(2 * attempt)
    raise SystemExit(f"FAILED after {RETRIES} attempts: {url}\n  {last}")


def fetch_text(url, label):
    status, info, body = _get(url, HTML_HEADERS)
    ctype = info.get("Content-Type", "")
    sys.stderr.write(f"  {label}: HTTP {status} {ctype} {len(body)} bytes\n")
    if status != 200:
        raise SystemExit(f"{label}: expected HTTP 200, got {status} ({url})")
    time.sleep(PAUSE)
    return body.decode("utf-8", errors="replace")


def fetch_json(url, label):
    """GET a .svc endpoint and verify it is really the JSON envelope we expect.

    Verifies CONTENT, not just status: this service answers unknown method
    names with HTTP 404 + an HTML error page, so a status check alone is not
    enough to tell a result from an error document.
    """
    status, info, body = _get(url, JSON_HEADERS)
    ctype = info.get("Content-Type", "")
    sys.stderr.write(f"  {label}: HTTP {status} {ctype} {len(body)} bytes\n")
    if status != 200:
        raise SystemExit(f"{label}: expected HTTP 200, got {status} ({url})")
    try:
        obj = json.loads(body)
    except ValueError as e:
        raise SystemExit(f"{label}: not JSON ({e}); first 200 bytes: {body[:200]!r}")
    if not isinstance(obj, dict) or "d" not in obj:
        raise SystemExit(f"{label}: missing the WCF 'd' envelope; keys={list(obj)[:8]}")
    if not isinstance(obj["d"], list) or not obj["d"]:
        raise SystemExit(f"{label}: 'd' is empty - the feed returned no rows")
    needed = {"CountyID", "CountyName", "CandidateID", "calcCandidate",
              "calcCandidateVotes", "PartyName"}
    missing = needed - set(obj["d"][0])
    if missing:
        raise SystemExit(f"{label}: rows are missing expected fields {sorted(missing)}")
    time.sleep(PAUSE)
    return body, obj["d"]


# --------------------------------------------------------------------------
# step 1 - discover race ids from the page instead of hard-coding them
# --------------------------------------------------------------------------

# The contest list is NOT exposed as SearchResults.aspx?ID=NNN links -- that
# pattern does not exist anywhere on this site. The reliable, semantic anchor is
# the map button's own handler plus the accessibility label that follows it:
#     onclick="CreateMap('FED', '300038698', '0', ''); ToggleButton(this);"
#     value="Map" /><span class="hidden-text">for US Representative, 3rd District
# Verified to resolve all six 2026 CDs, and all six 2024 CDs on the archived
# page, while correctly excluding US Senator (2026) and President (2024).
RACE_RE = re.compile(
    r"CreateMap\(\s*'([A-Z]+)'\s*,\s*'(\d+)'[^)]*\)"      # type, raceID
    r"[^<]*(?:<[^>]+>\s*)*?for\s+([^<]{3,90})",           # the hidden-text label
    re.S,
)
CD_RE = re.compile(r"^US Representative,\s*(\d+)(?:st|nd|rd|th)\s+District\b", re.I)
TOTALS_RE = re.compile(r'id="(\d+)totals"\s*>\s*([\d,]+)\s*<')


def discover_races(page, label="FED page"):
    """{district:int -> raceID:str} parsed from the live page."""
    found = {}
    for m in RACE_RE.finditer(page):
        rtype, rid, name = m.group(1), m.group(2), html.unescape(m.group(3)).strip()
        if rtype != "FED":
            continue
        cd = CD_RE.match(name)
        if not cd:
            continue                                  # US Senator / President
        d = int(cd.group(1))
        if d in found and found[d] != rid:
            raise SystemExit(f"{label}: district {d} maps to two raceIDs: "
                             f"{found[d]} and {rid}")
        found[d] = rid
    if not found:
        raise SystemExit(
            f"{label}: discovered no US House raceIDs. The page markup changed - "
            "re-derive the anchor before trusting anything downstream.")
    missing = sorted(set(range(1, 7)) - set(found))
    if missing:
        sys.stderr.write(f"  WARNING: no raceID found for CD {missing}\n")
    sys.stderr.write("  discovered raceIDs: "
                     + ", ".join(f"CD{d}={found[d]}" for d in sorted(found)) + "\n")
    return found


def page_district_totals(page):
    """District totals printed on the page itself: <div id="<rid>totals">N</div>.

    A free third control, independent of both API categories.
    """
    return {rid: int(v.replace(",", "")) for rid, v in TOTALS_RE.findall(page)}


def page_election_identity(page):
    """Guard against the 'obvious host parked on a prior election' trap."""
    out = {}
    for key in ("hidElectionType", "hidElectionDate", "hidPrecinctsReported",
                "hidPrecinctsNotReported", "hidVoterTurnout"):
        m = re.search(r'id="%s"[^>]*value="([^"]*)"' % key, page)
        out[key] = m.group(1) if m else None
    m = re.search(r"Results last updated:\s*([^<|]+\|[^<]+)", page)
    out["results_last_updated"] = m.group(1).strip() if m else None
    return out


# --------------------------------------------------------------------------
# step 2 - the measured reporting set
# --------------------------------------------------------------------------

def reporting_counties(prec_by_cd):
    """Counties that actually transmitted precinct detail, by summing votes.

    MEASURED, never hard-coded. Returns (reporting_set, votes_by_county,
    precincts_by_county). See the module docstring: the feed hands back the full
    statewide roster with all-zero votes for counties that have sent nothing,
    and its own reporting counters are junk in both directions.
    """
    votes, precincts = {}, {}
    for recs in prec_by_cd.values():
        for r in recs:
            cn = r["CountyName"]
            votes[cn] = votes.get(cn, 0) + int(r["calcCandidateVotes"])
            precincts.setdefault(cn, set()).add(r["StatePrecinctID"])
    return {c for c, v in votes.items() if v > 0}, votes, precincts


def verify_roster(prec_by_cd):
    """Sanity-check the statewide precinct roster size and find split precincts."""
    pairs, by_pair = set(), {}
    for cd, recs in prec_by_cd.items():
        for r in recs:
            key = (r["CountyID"], r["StatePrecinctID"])
            pairs.add(key)
            by_pair.setdefault(key, set()).add(cd)
    splits = {k: sorted(v) for k, v in by_pair.items() if len(v) > 1}
    sys.stderr.write(f"  statewide precinct roster: {len(pairs)} unique "
                     f"(CountyID, StatePrecinctID) pairs\n")
    if len(pairs) != EXPECTED_PRECINCTS:
        sys.stderr.write(f"  NOTE: roster is {len(pairs)}, expected "
                         f"{EXPECTED_PRECINCTS} (reapportionment or a "
                         "county precinct change would do this)\n")
    sys.stderr.write(f"  precincts split across >1 CD: {len(splits)} "
                     "(real; keyed per district, never deduped)\n")
    return len(pairs), splits


# --------------------------------------------------------------------------
# step 3 - published control totals
# --------------------------------------------------------------------------

def write_county_totals(cty_by_cd, path):
    """county x district x candidate control totals -> CSV (what OR_build.py
    reconciles against)."""
    rows = []
    for cd in sorted(cty_by_cd):
        for r in cty_by_cd[cd]:
            rows.append({
                "district": cd,
                "county": r["CountyName"],
                "county_id_sos": r["CountyID"],
                "candidate_id": r["CandidateID"],
                "candidate": r["calcCandidate"],
                "party_raw": r["PartyName"],
                "votes": int(r["calcCandidateVotes"]),
            })
    _write_csv(path, ["district", "county", "county_id_sos", "candidate_id",
                      "candidate", "party_raw", "votes"], rows)
    return rows


def write_district_totals(cty_by_cd, path):
    """district x candidate totals, summed from the county control feed."""
    agg = {}
    for cd in sorted(cty_by_cd):
        for r in cty_by_cd[cd]:
            k = (cd, str(r["CandidateID"]), r["calcCandidate"], r["PartyName"])
            agg[k] = agg.get(k, 0) + int(r["calcCandidateVotes"])
    rows = [{"district": k[0], "candidate_id": k[1], "candidate": k[2],
             "nominating_party": k[3], "votes": v}
            for k, v in sorted(agg.items())]
    _write_csv(path, ["district", "candidate_id", "candidate",
                      "nominating_party", "votes"], rows)
    return rows


def write_county_id_map(cty_by_cd, prec_by_cd, raw_dir, path):
    """SoS CountyID -> name -> verified Census FIPS. Join on NAME, never the id."""
    names = {}
    for src in (cty_by_cd, prec_by_cd):
        for recs in src.values():
            for r in recs:
                names[r["CountyID"]] = r["CountyName"]

    census = os.path.join(raw_dir, "national_county2020.txt")
    if not os.path.exists(census):
        sys.stderr.write("  fetching Census county FIPS\n")
        status, _, body = _get(CENSUS_COUNTIES, HTML_HEADERS)
        if status != 200:
            raise SystemExit(f"Census county file: HTTP {status}")
        with open(census, "wb") as f:
            f.write(body)
        time.sleep(PAUSE)
    fips = {}
    with open(census, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("|")
            if len(p) > 4 and p[0] == "OR":
                fips[p[4].replace(" County", "")] = p[1] + p[2]
    if len(fips) != 36:
        raise SystemExit(f"expected 36 Oregon counties in the Census file, got {len(fips)}")
    unknown = sorted(set(names.values()) - set(fips))
    if unknown:
        raise SystemExit(f"SoS county names absent from the Census file: {unknown}")

    rows = [{"sos_county_id": k, "county": names[k], "county_fips": fips[names[k]]}
            for k in sorted(names, key=int)]
    _write_csv(path, ["sos_county_id", "county", "county_fips"], rows)
    ordered = [r["county"] for r in rows]
    sys.stderr.write(f"  county id map: {len(rows)} counties; "
                     f"alphabetical by SoS id? {ordered == sorted(ordered)} "
                     "(expected False - join on NAME)\n")
    return rows


def _write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------
# step 4 - poll the real archive
# --------------------------------------------------------------------------

REC_RE = re.compile(r'href="(/ORSOSWebDrawer/Record/(\d+))"[^>]*>(.*?)</a>', re.S)
SIZE_RE = re.compile(r"File size\s*(?:</[^>]+>\s*)*([\d.]+)\s*(B|KB|MB|GB)", re.I)


def poll_archive(raw_dir):
    """List container ESNF/18/1 and report whether the 2026 General ZIP exists.

    The container listing is a plain GET; the ORSOSCMSearch search UI is not
    (it returns the bare form with 'Total - 0 Records'). See module docstring.
    """
    sys.stderr.write("\n[archive] polling container ESNF/18/1\n")
    page = fetch_text(ARCHIVE_CONTAINER, "ESNF/18/1 listing")
    with open(os.path.join(raw_dir, "archive_container_ESNF_18_1.html"), "w",
              encoding="utf-8") as f:
        f.write(page)

    records, seen = [], set()
    for m in REC_RE.finditer(page):
        rid = m.group(2)
        title = html.unescape(re.sub(r"<[^>]+>", "", m.group(3))).strip()
        if not title or rid in seen or title.count("/") >= 2:
            continue                       # skip the record-number anchor
        seen.add(rid)
        records.append({"record_id": rid, "title": title,
                        "url": RECORDS_HOST + "/ORSOSWebDrawer/RecordView/" + rid})
    _write_csv(os.path.join(raw_dir, "archive_container_ESNF_18_1.csv"),
               ["record_id", "title", "url"], records)
    sys.stderr.write(f"  {len(records)} records in the container\n")

    want = re.compile(r"2026\s+General\s+Election\s+Precinct\s+Level\s+Results", re.I)
    hits = [r for r in records if want.search(r["title"])]
    if hits:
        for h in hits:
            sys.stderr.write(f"  *** 2026 GENERAL ZIP HAS APPEARED: "
                             f"{h['title']!r} record {h['record_id']}\n"
                             f"      {h['url']}\n")
        return {"present": True, "records": hits, "container": records}

    sys.stderr.write("  2026 General precinct ZIP: NOT YET PUBLISHED\n")
    for r in records[:4]:
        sys.stderr.write(f"      most recent sibling: {r['title']!r} "
                         f"(record {r['record_id']})\n")
    sys.stderr.write(
        "  Expected on/after 2026-11-30 (ORS 254.545(3), 27th-day abstract\n"
        "  deadline); be ready to retry through 2026-12-10 (ORS 254.555(1),\n"
        "  37th-day canvass). Siblings run ~117-171 MB, so expect ~120-180 MB.\n"
        "  If it has not appeared by 2026-12-10, check the 'Precinct Data' block\n"
        f"  on {ELECTION_HISTORY} -- its '2024 precinct data' link is a records\n"
        "  SEARCH rather than a container link, so the newest year is sometimes\n"
        "  filed outside ESNF/18/1.\n")
    return {"present": False, "records": [], "container": records}


def record_stated_size(record_id):
    """Bytes as the record's own detail page states them, for length checking."""
    page = fetch_text(RECORDS_HOST + "/ORSOSWebDrawer/Record/" + record_id,
                      f"record {record_id} detail")
    m = SIZE_RE.search(re.sub(r"\s+", " ", page))
    if not m:
        return None
    mult = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3}[m.group(2).upper()]
    return int(float(m.group(1)) * mult)


def download_archive(record_id, dest_dir):
    """Download one archive ZIP, verifying STATUS and TYPE and FULL LENGTH.

    All three, because of the measured quirk: /File/Document answers HTTP 500
    with 409,600 bytes of real-but-TRUNCATED application/zip. A status-only
    check loses the file; a Content-Type-only check ships a corrupt one.
    The ONLY correct path is /ORSOSWebDrawer/RecordView/<id>, that casing.
    """
    stated = record_stated_size(record_id)
    if stated:
        sys.stderr.write(f"  record states {stated} bytes\n")

    url = RECORDS_HOST + "/ORSOSWebDrawer/RecordView/" + record_id
    sys.stderr.write(f"  downloading {url}\n")
    status, info, body = _get(url, HTML_HEADERS, timeout=1800)
    ctype = (info.get("Content-Type") or "").lower()
    sys.stderr.write(f"  HTTP {status} {ctype} {len(body)} bytes\n")

    if status != 200:
        raise SystemExit(f"archive {record_id}: HTTP {status} - refusing. A non-200 "
                         "here may still carry a truncated zip body; do not keep it.")
    if "zip" not in ctype:
        raise SystemExit(f"archive {record_id}: Content-Type {ctype!r}, not zip "
                         "(/file/document.zip answers 200 text/html this way)")
    if not body.startswith(b"PK"):
        raise SystemExit(f"archive {record_id}: body is not a zip (magic "
                         f"{body[:4]!r})")
    if stated and abs(len(body) - stated) > max(2 * 1024 * 1024, stated // 50):
        raise SystemExit(f"archive {record_id}: got {len(body)} bytes but the record "
                         f"states {stated} - TRUNCATED, refusing to keep it.")

    # Untrusted download: its own new, empty directory. Never run an
    # interpreter or build tool from inside it; pass paths as arguments.
    out_dir = os.path.join(dest_dir, "archive_" + record_id)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{record_id}.zip")
    with open(path, "wb") as f:
        f.write(body)
    sys.stderr.write(f"  saved {path}\n")
    return path


# --------------------------------------------------------------------------
# optional: re-demonstrate that the live feed does not self-heal
# --------------------------------------------------------------------------

def check_2024(raw_dir):
    """Re-run the certified-2024 check through GetMapDataArchive&electionID=107."""
    sys.stderr.write("\n[2024] certified-archive check (does the feed self-heal?)\n")
    page = fetch_text(FED_PAGE + "&eid=" + EID_2024_GENERAL, "2024 FED page")
    races = discover_races(page, "2024 FED page")
    out = os.path.join(raw_dir, "api2024")
    os.makedirs(out, exist_ok=True)
    votes, rosters = {}, {}
    for cd in sorted(races):
        url = (f"{SVC}/GetMapDataArchive?type=FED&category=PREC"
               f"&raceID={races[cd]}&osn=0&county=0&party=0"
               f"&electionID={EID_2024_GENERAL}")
        body, recs = fetch_json(url, f"2024 CD{cd} PREC")
        with open(os.path.join(out, f"cd{cd}_PREC.json"), "wb") as f:
            f.write(body)
        for r in recs:
            cn = r["CountyName"]
            votes[cn] = votes.get(cn, 0) + int(r["calcCandidateVotes"])
            rosters.setdefault(cn, set()).add(r["StatePrecinctID"])
    rep = sorted(c for c, v in votes.items() if v > 0)
    tot = sum(votes.values())
    sys.stderr.write(f"\n  CERTIFIED 2024: {len(rep)} of {len(votes)} counties ever "
                     f"populated precinct-level US House votes\n")
    for c in rep:
        sys.stderr.write(f"      {c:12s} {votes[c]:>9,} votes / "
                         f"{len(rosters[c])} precincts\n")
    sys.stderr.write(f"  total at precinct level: {tot:,}\n"
                     "  => the live feed does NOT self-heal. The archive ZIP is the "
                     "phase-two source.\n")
    return {"reporting": rep, "n_counties": len(votes), "precinct_votes": tot}


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("raw_dir", nargs="?", default=os.path.join("_raw", "OR"))
    ap.add_argument("--check-2024", action="store_true",
                    help="re-verify against the certified 2024 archive")
    ap.add_argument("--download-archive", metavar="RECORD_ID",
                    help="download one archive ZIP by record id "
                         "(e.g. 16272789 = 2026 Primary)")
    ap.add_argument("--skip-archive-poll", action="store_true")
    args = ap.parse_args(argv)

    raw = os.path.abspath(args.raw_dir)
    api = os.path.join(raw, "api")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(raw, "snapshots", stamp)
    for d in (raw, api, snap):
        os.makedirs(d, exist_ok=True)
    retrieved = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sys.stderr.write(f"OR fetch {retrieved}\n  raw={raw}\n  snapshot={snap}\n")

    if args.download_archive:
        download_archive(args.download_archive, raw)
        return 0

    # --- step 1: identity + race ids, from the live page -------------------
    sys.stderr.write("\n[1] FED page: election identity and raceIDs\n")
    page = fetch_text(FED_PAGE, "FED page")
    with open(os.path.join(snap, "fed_cty.html"), "w", encoding="utf-8") as f:
        f.write(page)
    ident = page_election_identity(page)
    sys.stderr.write(f"  election: {ident['hidElectionType']} "
                     f"{ident['hidElectionDate']}  "
                     f"last updated: {ident['results_last_updated']}\n")
    # Guard the "obvious host parked on a PRIOR election" trap.
    if ident["hidElectionDate"] != "11/3/2026":
        raise SystemExit(
            f"host is serving election {ident['hidElectionDate']!r}, not 11/3/2026. "
            "Refusing to write. Find the current results host before continuing.")
    sys.stderr.write(f"  NOTE feed counters (do NOT gate on these): "
                     f"PrecinctsReported={ident['hidPrecinctsReported']} "
                     f"NotReported={ident['hidPrecinctsNotReported']}\n")
    races = discover_races(page)
    page_tot = page_district_totals(page)

    # --- step 2: PREC + CTY, serially -------------------------------------
    sys.stderr.write("\n[2] service: category=PREC (data) and category=CTY (control)\n")
    prec_by_cd, cty_by_cd, urls = {}, {}, {}
    for cd in sorted(races):
        for cat, store in (("PREC", prec_by_cd), ("CTY", cty_by_cd)):
            url = (f"{SVC}/GetMapData?type=FED&category={cat}"
                   f"&raceID={races[cd]}&osn=0&county=0&party=0")
            body, recs = fetch_json(url, f"CD{cd} {cat}")
            store[cd] = recs
            if cat == "PREC":
                urls[cd] = url
            with open(os.path.join(snap, f"cd{cd}_{cat}.json"), "wb") as f:
                f.write(body)

    n_roster, splits = verify_roster(prec_by_cd)

    # --- step 3: the MEASURED reporting set -------------------------------
    sys.stderr.write("\n[3] reporting set (measured by summing votes per county)\n")
    reporting, votes, precincts = reporting_counties(prec_by_cd)
    prec_total = sum(votes.values())
    cty_total = sum(int(r["calcCandidateVotes"])
                    for recs in cty_by_cd.values() for r in recs)
    sys.stderr.write(f"  counties transmitting precinct detail: "
                     f"{len(reporting)} of {len(votes)}\n")
    for c in sorted(reporting):
        sys.stderr.write(f"      {c:12s} {votes[c]:>9,} votes / "
                         f"{len(precincts[c])} precincts\n")
    silent = sorted(set(votes) - reporting)
    sys.stderr.write(f"  counties returning an ALL-ZERO roster "
                     f"(NOT emitted - 'not reported', not a measured zero): "
                     f"{len(silent)}\n")
    cov = prec_total / cty_total if cty_total else 0.0
    sys.stderr.write(f"  coverage: {prec_total:,} of {cty_total:,} statewide US "
                     f"House votes = {cov * 100:.2f}% at precinct level "
                     f"(county-only share {1 - cov:.4f})\n")

    # Cross-check the two API categories against the page's own printed totals.
    for cd in sorted(races):
        pc = sum(int(r["calcCandidateVotes"]) for r in cty_by_cd[cd])
        pg = page_tot.get(races[cd])
        if pg is not None and pg != pc:
            raise SystemExit(f"CD{cd}: category=CTY sums to {pc} but the page "
                             f"prints {pg} - the feeds disagree, stopping.")
    sys.stderr.write("  category=CTY agrees with the page's printed district "
                     "totals for every CD\n")

    # --- step 4: control totals + crosswalk -------------------------------
    sys.stderr.write("\n[4] writing control totals and the county crosswalk\n")
    write_county_totals(cty_by_cd, os.path.join(raw, "OR_county_totals_published.csv"))
    dist = write_district_totals(cty_by_cd,
                                 os.path.join(raw, "OR_district_totals_published.csv"))
    write_county_id_map(cty_by_cd, prec_by_cd, raw,
                        os.path.join(raw, "OR_sos_county_id_map.csv"))
    sys.stderr.write(f"  district totals: {len(dist)} candidate-district rows, "
                     f"statewide {sum(r['votes'] for r in dist):,}\n")

    # Refresh the stable working copies OR_build.py reads (snapshot is the
    # archive of record; api/ is just the newest run).
    for cd in sorted(races):
        for cat in ("PREC", "CTY"):
            shutil.copy2(os.path.join(snap, f"cd{cd}_{cat}.json"),
                         os.path.join(api, f"cd{cd}_{cat}.json"))

    # --- step 5: poll the real archive ------------------------------------
    arch = {"present": None}
    if not args.skip_archive_poll:
        arch = poll_archive(raw)

    twentyfour = check_2024(raw) if args.check_2024 else None

    manifest = {
        "retrieved": retrieved,
        "snapshot": os.path.relpath(snap, raw),
        "election": ident,
        "race_ids": {str(k): v for k, v in sorted(races.items())},
        "race_ids_discovered_from": FED_PAGE,
        "precinct_endpoints": {str(k): v for k, v in sorted(urls.items())},
        "statewide_precinct_roster": n_roster,
        "precincts_split_across_districts": {f"{c}/{p}": d
                                             for (c, p), d in sorted(splits.items())},
        "reporting_counties": sorted(reporting),
        "nonreporting_counties": silent,
        "precinct_votes": prec_total,
        "statewide_house_votes": cty_total,
        "precinct_coverage": round(cov, 6),
        "county_level_share": round(1 - cov, 6),
        "archive_2026_general_present": arch["present"],
        "archive_2026_general_records": arch.get("records", []),
        "check_2024": twentyfour,
    }
    with open(os.path.join(raw, "OR_fetch_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=False)
        f.write("\n")
    with open(os.path.join(snap, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=False)
        f.write("\n")

    sys.stderr.write(
        f"\ndone. snapshot {stamp}; api/ refreshed.\n"
        f"  reporting counties: {sorted(reporting)}\n"
        f"  2026 General ZIP present: {arch['present']}\n"
        "  next: python3 -I OR_build.py _raw/OR/api OR_2026_house_precinct.csv\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
