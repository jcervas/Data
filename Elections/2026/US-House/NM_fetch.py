#!/usr/bin/env python3
"""Fetch New Mexico 2026 US House precinct results into _raw/NM/.

    python3 -I NM_fetch.py <raw_dir>                 # live unofficial feed
    python3 -I NM_fetch.py <raw_dir> --eid auto      # certified pull, eid discovered
    python3 -I NM_fetch.py <raw_dir> --eid 2882      # a specific election id
    python3 -I NM_fetch.py <raw_dir> --promote       # also refresh the flat
                                                     # filenames NM_build.py reads

Every pull lands in its own snapshot directory, `<raw_dir>/snapshots/<stamp>/`,
so the post-canvass pull can be diffed against this one rather than destroying
it.  `--promote` additionally copies the snapshot over the flat names in
<raw_dir> that NM_build.py consumes; it is OFF by default on purpose.

Stdlib only.  Requests are serial: the SoS app is a single Azure Web App and a
concurrent probe that collapses failures into one exception type produces false
"unresolved" results.

------------------------------------------------------------------------------
WHY THIS SCRIPT TALKS TO A WCF SERVICE AND NOT TO THE PUBLISHED EXPORT
------------------------------------------------------------------------------
electionresults.sos.nm.gov is classic ASP.NET WebForms (origin
nmresults.azurewebsites.net).  There are three surfaces.  Two are decoys and
both cost real time once already.

DECOY 1 -- the advertised CSV export has NO GEOGRAPHY AT ALL.
    ResultsMedia.aspx ("Media/Results Export", reached from the site's own
    nav) links resultsCSV.aspx.  Its `map` parameter looks like the geography
    selector and is not:

        resultsCSV.aspx?text=All&type=FED&map=CTY   -> 1,150 bytes
        resultsCSV.aspx?text=All&type=FED&map=PREC  -> 1,150 bytes, BYTE-IDENTICAL
        resultsCSV.aspx?text=All&type=FED           -> 1,150 bytes, BYTE-IDENTICAL

    All three are the same statewide-totals file: RaceID, RaceName, PartyCode,
    AreaNum, CandidateID, CandidateName, VoteFor, CandidateVotes, ... and not
    one county or precinct column.  Same shape as the Delaware trap, where the
    CSV printed on the page had no geography column either.  assert_decoys()
    below re-checks this every run, because the day it stops being true is the
    day NM started publishing a real export and this script should be replaced.
    The file is still worth keeping: it is the PUBLISHED CONTROL TOTAL that
    NM_build.py reconciles against, and it is where the race ids come from.

DECOY 2 -- the hidden ASP.NET postback is real but inferior.
    Each race block on resultsSW.aspx?type=FED&map=CTY carries an invisible
    "PrecinctExport" control.  POST the page's __VIEWSTATE / __EVENTVALIDATION
    back with

        __EVENTTARGET = ctl00$MainContent$rptRace$ctl0N$PrecinctExport

    and it returns "FED Results Precinct.xlsx", one worksheet per county, with
    genuine precinct detail.  Do not use it as the primary source:
      * it has neither StatePrecinctID nor PartyCode -- only the printed
        precinct name and the candidate's display name;
      * it MASKS MORE than the JSON (see NM_build.py): the XLSX suppresses
        counts <= 5, the JSON suppresses counts < 5, so five cells that the
        spreadsheet hides are plainly printed in the feed.
    fetch_xlsx_decoy() grabs it anyway, as a second independent control.

THE REAL SOURCE -- an unauthenticated WCF service named in a page script.
    /Scripts/BuildPrecincts.js defines ServiceRoot and the route:

        https://nmresultswebservice.azurewebsites.us/NMResultsAjax.svc
            /GetMapData?type=FED&category=PREC&raceID=<rid>&osn=<osn>
                       &county=0&party=0

    county=0 returns EVERY precinct in the race in one response, with
    StatePrecinctID, PartyCode, calcCandidateVotes and the never-masked
    calcCandidatePercentage.  No key, no cookie, no referer check.
    category=CTY is the same call at county scope and is the second control.
    GetMapDataArchive with &electionID=<eid> serves a past or certified
    election; the 2024 general is eid=2882.

------------------------------------------------------------------------------
WHEN TO RE-RUN
------------------------------------------------------------------------------
The numbers fetched here are UNOFFICIAL.  Certification:
  * county canvassing board approves the county canvass report under
    Section 1-13-13 NMSA 1978 -- within 10 days of the election for counties
    under 150,000 (Nov 13, 2026), 13 days for larger counties (Nov 16, 2026);
  * the state canvassing board (secretary of state, governor, chief justice;
    NM Const. art. V, Sec. 2) meets in the state capitol on the THIRD TUESDAY
    after the election under Section 1-13-15 NMSA 1978 = NOVEMBER 24, 2026.
Procedures are codified at 1.10.39 NMAC (effective April 7, 2026), archived in
_raw/NM/.

CAVEAT ON THOSE DAY COUNTS: law.justia.com and codes.findlaw.com (Cloudflare)
and law.counselstack.com (Vercel checkpoint) all refuse scripted clients even
with full browser headers -- UA plus sec-fetch-* plus referer plus
accept-language -- so the statutory text itself could not be read here.  The
day counts above come from the SoS's own 1.10.39 NMAC rule, which cites
1-13-13 and 1-13-15 without restating their deadlines, plus county canvass
notices.  RE-VERIFY the exact wording of 1-13-13 and 1-13-15 against a source
that will serve a script before relying on the dates.

Official results are republished in the SAME app under a NEW election id, not
at a new path -- which is why --eid exists and why nothing here hard-codes one.
`--eid auto` reads the id off the SoS's own 2026 results page.

MEASURED 2026-11-26, AFTER THE NOV 24 STATE CANVASS -- USE THE LIVE FEED:
  * The live page (no eid) now heads itself "Official Results", last updated
    11/24/2026 2:58 PM MT, and the live GetMapData feed carries the canvassed
    numbers: every (county, StatePrecinctID, candidate) cell equals the
    archive pull of eid 2917 ("2026 General Election Official Results").
  * The ARCHIVE pull of eid 2917 is DEFECTIVE as a precinct file: 35
    precincts come back with an EMPTY PrecinctName (Bernalillo, Sandoval, San
    Juan, Santa Fe), and 7 Lincoln precincts appear TWICE in CD 1 under two
    names ('023' and 'PRECINCT 023') with identical votes, so a naive sum
    over-counts CD 1 by 1,751 votes.  The content assertions here and the
    (county, name) keying in NM_build.py both reject it, loudly.
  So the certified build is: `NM_fetch.py _raw/NM --promote` (live feed);
  `fetch_meta.json` records official=true from the page's own label.
  `--eid auto` still works as an independent cross-check pull.
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

RESULTS_HOST = "https://electionresults.sos.nm.gov"
SERVICE_ROOT = "https://nmresultswebservice.azurewebsites.us"
SVC = SERVICE_ROOT + "/NMResultsAjax.svc"
SOS_2026 = ("https://www.sos.nm.gov/voting-and-elections/election-results/"
            "2026-election-results/")
# Census county FIPS, the authority for the county set.  NEW MEXICO IS NOT
# ODD-NUMBERED ONLY: 35006 Cibola and 35028 Los Alamos are even, so any rule
# that generates 35001..35061 step 2 is wrong for this state.
CENSUS_COUNTY = ("https://www2.census.gov/geo/docs/reference/codes2020/"
                 "national_county2020.txt")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HDR = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": RESULTS_HOST + "/",
}

# What a correct pull of the 2026 general looks like.  These are measurements
# from the site itself (its header reports 2204 precincts fully reported;
# 778 + 663 + 763 = 2204), not assumptions -- precinct geography is fixed for
# the 2026 cycle, so the certified pull must still produce them.  Override with
# --expect 1=778,2=663,3=763 if New Mexico ever reorganizes precincts.
EXPECT_PRECINCTS = {1: 778, 2: 663, 3: 763}
EXPECT_COUNTIES = 33
OSN_US_HOUSE = "190"          # OfficeSeqNo for United States Representative
PAUSE = 1.0                   # seconds between requests


class Fail(SystemExit):
    pass


def get(url, want=None, tries=3):
    """Serial GET with retries.  Returns bytes.  Verifies CONTENT, not status:
    CivicPlus-style hosts return 200 + HTML for things that hold nothing, and
    an Azure Web App cold start can return 200 with an error page."""
    last = None
    for attempt in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, headers=HDR)
            with urllib.request.urlopen(req, timeout=180) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "")
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
            last = f"{type(exc).__name__}: {exc}"
            time.sleep(PAUSE * attempt)
            continue
        if not body:
            last = "empty body"
            time.sleep(PAUSE * attempt)
            continue
        if want == "json":
            if "json" not in ctype.lower():
                last = f"expected JSON, Content-Type was {ctype!r}"
                time.sleep(PAUSE * attempt)
                continue
            try:
                json.loads(body)
            except ValueError as exc:
                last = f"body is not parseable JSON: {exc}"
                time.sleep(PAUSE * attempt)
                continue
        time.sleep(PAUSE)
        return body
    raise Fail(f"GET {url} failed after {tries} tries: {last}")


# --------------------------------------------------------------------------
# race-id discovery -- NEVER hard-code 11186/11187/11188.  Those ids belong to
# the 2026 general unofficial feed; the certified republish has its own.
# --------------------------------------------------------------------------

def discover_eid():
    """Read the 2026 general election id off the SoS's own results page."""
    html = get(SOS_2026).decode("utf-8", "replace")
    hits = {}
    for m in re.finditer(
            # The 2026 general official link is "/?eid=2917", not
            # "default.aspx?eid=" like its siblings (seen 2026-11-26), so
            # accept either form.
            r'href="[^"]*(?:[Dd]efault\.aspx|/)\?eid=(\d+)"[^>]*>([^<]{3,160})', html):
        label = re.sub(r"\s+", " ", m.group(2)).strip()
        if label:
            hits.setdefault(m.group(1), label)
    want = [(e, l) for e, l in hits.items()
            if re.search(r"general", l, re.I) and re.search(r"official", l, re.I)
            and not re.search(r"recount|primary|municipal|runoff", l, re.I)]
    print(f"  eid candidates on {SOS_2026}:")
    for e, l in sorted(hits.items()):
        print(f"    eid={e}  {l}")
    if len(want) != 1:
        raise Fail(
            "could not pin a single 2026 general official eid "
            f"(matched {want}); pass --eid <n> explicitly")
    print(f"  --> using eid={want[0][0]} ({want[0][1]})")
    return want[0][0]


CONTROL_CSV = "resultsCSV_FED_statewide_district_totals.csv"
CONTROL_COLS = ["RaceID", "RaceName", "PartyCode", "AreaNum", "CandidateID",
                "CandidateName", "VoteFor", "CandidateVotes",
                "CandidatePercentage", "PrecinctsReporting",
                "CandidateAbsenteeVotes", "CandidateElectionDayVotes",
                "CandidateEarlyVotes"]
PARTY_CODE = {"democrat": "DEM", "republican": "REP", "libertarian": "LIB",
              "green": "GRN", "independent": "IND", "constitution": "CON",
              "no party affiliation": "NPA"}


def parse_results_page(sw, eid, known_rids):
    """Published district totals scraped off resultsSW.aspx, in resultsCSV's
    own column shape.

    Needed because resultsCSV.aspx IGNORES `eid`: on an archive pull it
    returns a bare header with no rows, so the certified control total has to
    come off the rendered page.  Each candidate block carries
    id="bar<raceID><candidateID>", which is what ties a name and a vote total
    to a race without guessing at block boundaries.
    """
    import csv as _csv
    import html as _html
    import io

    def txt(s):
        return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()

    # every race heading, in document order: display-results-box-a > h1 holds
    # "United States Representative DISTRICT 2", "United States Senator", ...
    heads = [(m.start(), txt(m.group(1))) for m in re.finditer(
        r'display-results-box-a["\'>][\s\S]{0,400}?<h1>([\s\S]*?)</h1>', sw)]
    if not heads:
        raise Fail("no display-results-box-a headings on resultsSW.aspx")

    # one candidate row = name + party in display-results-box-d, the
    # id="bar<raceID><candidateID>" that ties it to a race, then the vote
    # total in display-results-box-f
    block = re.compile(
        r'display-results-box-d["\'>][\s\S]*?<h1>([\s\S]*?)</h1>\s*'
        r'<h2[^>]*>([\s\S]*?)</h2>[\s\S]*?id="bar(\d+)"[\s\S]*?'
        r'display-results-box-f["\'>][\s\S]*?<h1>([\s\S]*?)</h1>')

    rows = []
    for m in block.finditer(sw):
        name, pname, ident, votes = (txt(g) for g in m.groups())
        votes = re.sub(r"[^\d]", "", votes)
        before = [h for h in heads if h[0] < m.start()]
        if not (name and votes and before):
            continue
        heading = before[-1][1]
        area = ""
        am = re.search(r"\b(DISTRICT\s*\d+)\s*$", heading, re.I)
        rname = heading
        if am:
            area = re.sub(r"\s+", " ", am.group(1)).upper()
            rname = heading[:am.start()].strip()
        # the id is raceID concatenated with candidateID; split it against the
        # race ids the page's own BuildCounty handlers declared, never by a
        # guessed field width
        hit = [r for r in known_rids
               if ident.startswith(r) and len(ident) > len(r)]
        if len(hit) != 1:
            raise Fail(f"bar id {ident!r} matches race ids {hit} -- cannot "
                       f"split raceID from candidateID unambiguously")
        rid, cid = hit[0], ident[len(hit[0]):]
        rows.append({
            "RaceID": rid, "RaceName": rname,
            "PartyCode": PARTY_CODE.get(pname.lower(), pname[:3].upper()),
            "AreaNum": area, "CandidateID": cid,
            "CandidateName": name, "VoteFor": "1",
            "CandidateVotes": votes, "CandidatePercentage": "",
            "PrecinctsReporting": "", "CandidateAbsenteeVotes": "",
            "CandidateElectionDayVotes": "", "CandidateEarlyVotes": "",
        })
    if not rows:
        raise Fail("could not scrape any candidate totals off resultsSW.aspx; "
                   "the page markup changed -- re-read it")
    buf = io.StringIO()
    w = _csv.DictWriter(buf, fieldnames=CONTROL_COLS, lineterminator="\n",
                        quoting=_csv.QUOTE_MINIMAL)
    w.writeheader()
    w.writerows(rows)
    print(f"  resultsCSV.aspx ignores eid={eid}; scraped {len(rows)} candidate "
          f"totals off resultsSW.aspx instead")
    return buf.getvalue().encode("utf-8")


PAGE = {}   # header of the resultsSW page read by discover_races()


def discover_races(eid):
    """Return {district: (raceID, osn)} plus the published control-total CSV.

    The race ids and the published district totals come out of the SAME place:
    resultsCSV.aspx (decoy 1) for a live pull -- useless as a results export,
    perfect as a race index and a control total -- or the rendered
    resultsSW.aspx page for an archive pull, since resultsCSV.aspx ignores
    `eid`.  The OfficeSeqNo always comes off the resultsSW page's
    BuildCounty('FED','<rid>','<osn>','') handlers.
    """
    sw_q = "type=FED&map=CTY" + (f"&eid={eid}" if eid else "")
    sw = get(f"{RESULTS_HOST}/resultsSW.aspx?{sw_q}").decode("utf-8", "replace")
    PAGE["html"] = sw
    txt = re.sub(r"<[^>]+>", "|", re.sub(r"<script.*?</script>", " ", sw, flags=re.S))
    txt = re.sub(r"\s*\|[\s|]*", "|", txt)
    lab = re.search(r"\|((?:Un)?[Oo]fficial Results)\|", txt)
    upd = re.search(r"\|Results last updated:\|([^|]+)\|", txt)
    PAGE["label"] = lab.group(1) if lab else None
    PAGE["results_last_updated"] = upd.group(1).strip() if upd else None
    print(f"  resultsSW header: {PAGE['label']!r}, last updated {PAGE['results_last_updated']!r}")
    osn = {rid: o for rid, o in
           re.findall(r"BuildCounty\('FED',\s*'(\d+)',\s*'(\d+)'", sw)}
    if not osn:
        raise Fail("no BuildCounty('FED', ...) handlers on resultsSW.aspx -- "
                   "the page changed; re-read it before trusting this script")

    q = "text=All&type=FED&map=CTY" + (f"&eid={eid}" if eid else "")
    csv_bytes = get(f"{RESULTS_HOST}/resultsCSV.aspx?{q}")

    import csv as _csv
    rows = list(_csv.DictReader(
        csv_bytes.decode("utf-8-sig", "replace").splitlines()))
    if not rows:
        csv_bytes = parse_results_page(sw, eid, set(osn))
        rows = list(_csv.DictReader(
            csv_bytes.decode("utf-8-sig", "replace").splitlines()))

    races = {}
    for r in rows:
        if not re.search(r"United States Representative", r.get("RaceName", ""), re.I):
            continue
        m = re.search(r"(\d+)", r.get("AreaNum", "") or "")
        if not m:
            raise Fail(f"US House row with no district in AreaNum: {r}")
        cd = int(m.group(1))
        rid = r["RaceID"].strip()
        got = races.get(cd)
        if got and got[0] != rid:
            raise Fail(f"CD{cd} maps to two race ids: {got[0]} and {rid}")
        races[cd] = (rid, osn.get(rid, OSN_US_HOUSE))
    if not races:
        raise Fail("no 'United States Representative' rows in resultsCSV.aspx")
    for cd, (rid, o) in sorted(races.items()):
        if o != OSN_US_HOUSE:
            print(f"  NOTE CD{cd} osn={o}, not the expected {OSN_US_HOUSE}")
        print(f"  CD{cd}: raceID={rid} osn={o}")
    return races, csv_bytes


# --------------------------------------------------------------------------
# the real pull
# --------------------------------------------------------------------------

def svc_url(category, rid, osn, eid):
    base = "GetMapDataArchive" if eid else "GetMapData"
    q = (f"type=FED&category={category}&raceID={rid}&osn={osn}"
         f"&county=0&party=0")
    if eid:
        q += f"&electionID={eid}"
    return f"{SVC}/{base}?{q}"


def fetch_results(races, eid, dest):
    """Pull PREC and CTY for every race.  Returns {district: parsed PREC}."""
    out = {}
    for cd, (rid, osn) in sorted(races.items()):
        for category in ("PREC", "CTY"):
            url = svc_url(category, rid, osn, eid)
            body = get(url, want="json")
            data = json.loads(body)
            # an empty-but-well-formed [] is the classic false negative: the
            # Utah export reported includePrecinctResults:false and parsed
            # fine, and RI's statewide scope returns precincts:[].  Treat it
            # as a hard failure, never as "no precinct data exists".
            if not isinstance(data, list) or not data:
                raise Fail(
                    f"CD{cd} {category}: well-formed but EMPTY response from "
                    f"{url} -- that is a failure, not an absence of data")
            path = os.path.join(dest, f"{category}_{rid}.json")
            with open(path, "wb") as fh:
                fh.write(body)
            print(f"  CD{cd} {category}: {len(data):>5} rows, "
                  f"{len(body):>8} bytes -> {os.path.basename(path)}")
            if category == "PREC":
                out[cd] = data
    return out


def assert_content(prec_by_cd, expect):
    """Content checks, not status checks."""
    bad = []
    all_counties, total = set(), 0
    for cd, data in sorted(prec_by_cd.items()):
        precincts = {(e["CountyName"], e["PrecinctName"]) for e in data}
        counties = {e["CountyName"] for e in data}
        all_counties |= counties
        total += len(precincts)
        # TotalPrecincts / PrecinctsReporting are REPORTED FIELDS AND ARE NOT
        # TRUSTWORTHY -- a warning, never a failure.  They agree with the row
        # count in the live 2026 feed (778/663/763) and are plainly wrong in
        # the certified 2024 archive, which declares 610/263/176 against
        # 773/656/747 rows actually present.  Same class of defect as Clarity's
        # precinctsReported (Travis County TX: 0 of 167 reported, 304,426
        # votes) and RI's groupReportingStatus.  Count the rows instead.
        declared = {e.get("TotalPrecincts") for e in data}
        if len(declared) == 1 and declared != {len(precincts)}:
            print(f"  ~ CD{cd}: feed declares TotalPrecincts="
                  f"{declared.pop()} but carries {len(precincts)} distinct "
                  f"precincts -- the declared field is unreliable, going by "
                  f"the row count", file=sys.stderr)
        want = expect.get(cd)
        if want is not None and len(precincts) != want:
            bad.append(f"CD{cd}: {len(precincts)} precincts, expected {want}")
        cands = {e["calcCandidate"] for e in data}
        if len(cands) != 2:
            bad.append(f"CD{cd}: {len(cands)} candidates {sorted(cands)} -- the "
                       f"two-candidate assumption the masking recovery in "
                       f"NM_build.py relies on no longer holds")
        for e in data:
            if not (e.get("StatePrecinctID") or "").strip():
                bad.append(f"CD{cd} {e['CountyName']} {e['PrecinctName']}: "
                           f"empty StatePrecinctID")
                break
        print(f"  CD{cd}: {len(precincts)} precincts, {len(counties)} counties, "
              f"candidates {sorted(cands)}")
    if len(all_counties) != EXPECT_COUNTIES:
        bad.append(f"{len(all_counties)} distinct counties across all races, "
                   f"expected {EXPECT_COUNTIES}")
    want_total = sum(expect.values()) if expect else None
    if want_total and total != want_total:
        bad.append(f"{total} precincts statewide, expected {want_total}")
    print(f"  statewide: {total} precincts, {len(all_counties)} counties")
    if bad:
        for b in bad:
            print("  ! " + b, file=sys.stderr)
        raise Fail("content assertions failed; nothing promoted")


def assert_decoys(eid, dest, control_csv):
    """Re-prove decoy 1 every run: the published CSV export has no geography,
    and `map` does nothing.  If this ever stops holding, NM has started
    publishing a real export and this script should be reconsidered.

    `control_csv` is the published district total discover_races() already
    resolved -- from resultsCSV.aspx on a live pull, or scraped off
    resultsSW.aspx on an archive pull, since resultsCSV.aspx ignores eid.
    """
    suffix = f"&eid={eid}" if eid else ""
    variants = {
        "map=CTY": f"text=All&type=FED&map=CTY{suffix}",
        "map=PREC": f"text=All&type=FED&map=PREC{suffix}",
        "no map": f"text=All&type=FED{suffix}",
    }
    bodies = {}
    for label, q in variants.items():
        bodies[label] = get(f"{RESULTS_HOST}/resultsCSV.aspx?{q}")
        print(f"  resultsCSV.aspx {label:<9} {len(bodies[label]):>6} bytes")
    if len(set(bodies.values())) != 1:
        print("  ! resultsCSV.aspx now VARIES with `map` -- re-read it, New "
              "Mexico may have started publishing a real geographic export",
              file=sys.stderr)
    else:
        print("  decoy 1 confirmed: all three byte-identical, `map` is inert")
    lines = bodies["map=CTY"].decode("utf-8-sig", "replace").splitlines()
    cols = [c.strip().strip('"') for c in lines[0].split(",")] if lines else []
    geo = [c for c in cols
           if re.search(r"county|precinct(?!sreporting)", c, re.I)]
    if geo:
        print(f"  ! resultsCSV.aspx header now carries geography columns {geo}",
              file=sys.stderr)
    elif cols:
        print(f"  decoy 1 confirmed: no geography column in {cols}")
    if len(lines) <= 1:
        print("  (and no data rows at all with an eid -- the export ignores it)")
    with open(os.path.join(dest, CONTROL_CSV), "wb") as fh:
        fh.write(control_csv)


def fetch_xlsx_decoy(eid, dest):
    """Decoy 2, kept as a second control: drive the hidden PrecinctExport
    postback.  Inferior to the JSON (no StatePrecinctID, no PartyCode, and it
    masks counts <= 5 where the JSON masks < 5) but independent of it."""
    import http.cookiejar
    import html as _html
    page_url = (f"{RESULTS_HOST}/resultsSW.aspx?type=FED&map=CTY"
                + (f"&eid={eid}" if eid else ""))
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    req = urllib.request.Request(page_url, headers=HDR)
    with op.open(req, timeout=180) as resp:
        page = resp.read().decode("utf-8", "replace")
    fields = {}
    for tag in re.findall(r"<input[^>]*>", page, flags=re.I):
        if not re.search(r'type=["\']hidden', tag, re.I):
            continue
        n = re.search(r'name="([^"]+)"', tag)
        v = re.search(r'value="([^"]*)"', tag)
        if n:
            fields[_html.unescape(n.group(1))] = (
                _html.unescape(v.group(1)) if v else "")
    targets = sorted(set(re.findall(
        r"__doPostBack\('(ctl00\$MainContent\$rptRace\$ctl\d+\$PrecinctExport)'",
        page)))
    if not targets:
        print("  (no PrecinctExport controls on the page; decoy 2 skipped)")
        return
    for t in targets:
        f = dict(fields, __EVENTTARGET=t, __EVENTARGUMENT="")
        data = urllib.parse.urlencode(f).encode()
        req = urllib.request.Request(page_url, data=data, headers={
            **HDR, "Content-Type": "application/x-www-form-urlencoded",
            "Origin": RESULTS_HOST})
        with op.open(req, timeout=240) as resp:
            body = resp.read()
            cd_hdr = resp.headers.get("Content-Disposition", "")
        ctl = t.split("$")[-2]
        if not body.startswith(b"PK") or "attachment" not in cd_hdr.lower():
            print(f"  ! {ctl}: expected an xlsx attachment, got "
                  f"{cd_hdr!r} / {body[:16]!r}", file=sys.stderr)
            continue
        path = os.path.join(dest, f"FED_Results_Precinct_{ctl}.xlsx")
        with open(path, "wb") as fh:
            fh.write(body)
        print(f"  {ctl}: {len(body):>7} bytes -> {os.path.basename(path)}")
        time.sleep(PAUSE)


def fetch_census(dest):
    body = get(CENSUS_COUNTY)
    nm = [l for l in body.decode("utf-8", "replace").splitlines()
          if l.startswith("NM|")]
    if len(nm) != EXPECT_COUNTIES:
        raise Fail(f"Census file lists {len(nm)} NM counties, expected "
                   f"{EXPECT_COUNTIES}")
    path = os.path.join(dest, "census_national_county2020_NM.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body.decode("utf-8", "replace").splitlines()[0] + "\n")
        fh.write("\n".join(nm) + "\n")
    evens = [l.split("|")[1] + l.split("|")[2] for l in nm
             if int(l.split("|")[2]) % 2 == 0]
    print(f"  {len(nm)} NM counties -> {os.path.basename(path)}")
    print(f"  even-numbered county FIPS (the odd-only rule is WRONG here): "
          f"{evens}")


PROMOTE_GLOBS = ("PREC_", "CTY_", CONTROL_CSV,
                 "census_national_county2020_NM.txt", "fetch_meta.json")


def promote(dest, raw):
    moved = []
    for name in sorted(os.listdir(dest)):
        if not any(name.startswith(p) or name == p for p in PROMOTE_GLOBS):
            continue
        shutil.copy2(os.path.join(dest, name), os.path.join(raw, name))
        moved.append(name)
    print("  promoted to the flat names NM_build.py reads: " + ", ".join(moved))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("raw_dir", help="_raw/NM")
    ap.add_argument("--eid", default=None,
                    help="election id for a certified/archive pull, or 'auto' "
                         "to read it off the SoS 2026 results page; omit for "
                         "the live unofficial feed")
    ap.add_argument("--label", default=None, help="snapshot directory name")
    ap.add_argument("--expect", default=None,
                    help="override precinct counts, e.g. 1=778,2=663,3=763")
    ap.add_argument("--promote", action="store_true",
                    help="also overwrite the flat filenames in raw_dir")
    ap.add_argument("--skip-xlsx", action="store_true",
                    help="skip decoy 2 (the ASP.NET postback xlsx)")
    a = ap.parse_args()

    raw = os.path.abspath(a.raw_dir)
    os.makedirs(raw, exist_ok=True)

    eid = a.eid
    print("[1/7] election id")
    if eid == "auto":
        eid = discover_eid()
    elif eid:
        print(f"  using eid={eid} as given")
    else:
        print("  no eid: live unofficial feed (GetMapData)")

    expect = dict(EXPECT_PRECINCTS)
    if a.expect:
        expect = {int(k): int(v) for k, v in
                  (p.split("=") for p in a.expect.split(","))}

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    label = a.label or f"{'eid' + str(eid) if eid else 'live'}_{stamp}"
    dest = os.path.join(raw, "snapshots", label)
    os.makedirs(dest, exist_ok=True)
    print(f"  snapshot -> {dest}")

    print("[2/7] race ids and published control totals (from resultsCSV.aspx)")
    races, control_csv = discover_races(eid)

    with open(os.path.join(dest, "resultsSW_FED.html"), "w", encoding="utf-8") as fh:
        fh.write(PAGE.get("html", ""))

    print("[3/7] decoy 1: resultsCSV.aspx has no geography, `map` is inert")
    assert_decoys(eid, dest, control_csv)

    print("[4/7] precinct and county results from NMResultsAjax.svc")
    prec = fetch_results(races, eid, dest)

    print("[5/7] content assertions")
    assert_content(prec, expect)

    print("[6/7] Census county FIPS")
    fetch_census(dest)

    print("[7/7] decoy 2: hidden PrecinctExport postback (second control)")
    if a.skip_xlsx:
        print("  skipped")
    else:
        fetch_xlsx_decoy(eid, dest)

    meta = {
        "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "election_id": eid,
        # An eid pull is the archived official republish; a live pull is
        # official only when the page itself says "Official Results" (it has
        # since the 11/24/2026 state canvass).
        "official": bool(eid) or PAGE.get("label") == "Official Results",
        "page_label": PAGE.get("label"),
        "results_last_updated": PAGE.get("results_last_updated"),
        "races": {str(cd): {"raceID": r, "osn": o} for cd, (r, o) in races.items()},
        "precinct_counts": {str(cd): len({(e["CountyName"], e["PrecinctName"])
                                          for e in d})
                            for cd, d in prec.items()},
        "service_root": SERVICE_ROOT,
        "snapshot": dest,
    }
    with open(os.path.join(dest, "fetch_meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2, sort_keys=True)

    if a.promote:
        promote(dest, raw)
    else:
        print("\nnot promoted (default).  To rebuild from this snapshot:")
        print(f"  python3 -I NM_build.py '{dest}' NM_2026_house_precinct.csv")
        print("or re-run with --promote to refresh the flat names in raw_dir.")

    print(f"\nOK  snapshot {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
