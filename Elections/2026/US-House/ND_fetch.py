#!/usr/bin/env python3
"""Re-runnable retrieval of North Dakota's 2026 precinct-level results.

    python3 -I ND_fetch.py [--raw-dir .../_raw/ND] [--expect-precincts 358]
                           [--no-control] [--contest-id 22055]

Writes a timestamped SNAPSHOT under <raw-dir>/ and appends to
<raw-dir>/MANIFEST.json.  Nothing is ever overwritten, so the post-canvass
pull (revisit 2026-11-21, see below) diffs cleanly against election night.

Standard library only.  Every request is serial.


WHY THIS SCRIPT EXISTS AT ALL -- THREE ENFORCED FACTS
=====================================================
Each of these three, on its own, makes North Dakota look like a state that
published nothing.  They are asserted in code, not left in a comment, so that
a future run fails loudly instead of quietly reproducing the false negative.

(1) THE OBVIOUS HOST IS A DECOY.  results.sos.nd.gov -- the ND SoS election
    results portal, the host you reach from any search engine -- is STILL
    PARKED ON THE OFFICIAL 2024 GENERAL: eid=333, "Results last updated
    4/21/2026".  Its ResultsExport.aspx (the download/export page) and its
    ArchivedElections.aspx expose NOTHING for 2026, and vip.sos.nd.gov is
    retired ("This site is no longer active").  Crawling that host concludes
    ND has not published 2026 results.  It has.  The 2026 results are on a
    DIFFERENT host, resultsnd.sos.nd.gov, a React SPA linked only from the SoS
    CMS page (CMS_PAGE below).  check_decoy_host() re-verifies the decoy is
    still a decoy and warns if ND ever migrates back.

(2) EVERY API ENDPOINT 400s WITHOUT cId=north-dakota.  A missing-parameter 400
    is indistinguishable from a dead endpoint if you do not know the param
    exists.  api_url() refuses to build a URL without it.

(3) THE JS BUNDLE FILENAME IS CONTENT-HASHED -- index-1.6.2-C70PJYyH.js today.
    It changes whenever the vendor ships.  It MUST be discovered from the SPA
    index, never recorded.  discover_bundle() does that and rejects a
    hard-coded-looking path.

The chain is re-read end to end on every run rather than short-circuited:

    https://resultsnd.sos.nd.gov/            (SPA index)
      -> /assets/index-<hash>.js             (discovered, not recorded)
      -> /appConfig.json                     (clientId + the API bases)
      -> {publicFilesBaseUrl}/results/{clientId}/{electionId}/FullDataFile.json

The election id is resolved by MATCHING THE 2026 GENERAL in
  {totalResultsBaseUrl}/Election/GetElectionList?cId=north-dakota
rather than hard-coding 348, so the certified re-run picks up whatever id ND
is serving.

Note on the bulk-file host: the bundle writes this path against its own
`publicFilesBaseUrl` (resultsnd.sos.nd.gov), NOT `totalResultsBaseUrl`
(api.resultsnd.sos.nd.gov) -- the API host returns 404 for /results/....
fetch_full_data_file() tries the file bases in order and records which one
served it, so either arrangement keeps working.

SECOND CHANNEL.  ND has no external published statewide total to check
against (at the 2026-11-07 retrieval, AP / Ballotpedia / 270toWin carried no
vote counts for the at-large seat), so the only cross-check available is the
state's own live per-contest API:

    /Contest/GetSingleContestResults?cId=north-dakota&electionID=<eid>
        &contestType=SW&contestID=<contestID>&locationId=<countyFIPS>

verified on 2026-11-07 to return numbers identical to the bulk file at both
county and precinct level.  It is a genuinely separate code path on a separate
host, so it is worth the 53 extra requests.  --no-control skips it.

CONTENT IS VERIFIED, NOT JUST THE STATUS CODE.  A 200 that is well-formed and
empty is a failure here: verify_full_data_file() requires 53 counties with
county FIPS exactly 38001-38105 odd, EXPECT_PRECINCTS (358) precinct nodes,
TotalPrecincts == PrecinctsReporting at contest and county level, non-zero
votes, and precinct sums that equal every county total and the contest total.

versionID (v75 on 2026-11-07) and IsOfficial (false on 2026-11-07) are
recorded in each snapshot's meta.json and in MANIFEST.json, so the flip to
certified is detectable by diffing the manifest.

WHEN TO RE-RUN.  County auditors certify to the SoS by the 13th day after the
election (N.D.C.C. 16.1-15-17 / 16.1-15-25 -> 2026-11-16); the State
Canvassing Board meets not later than the 17th day (N.D.C.C. 16.1-15-35 ->
on or before 2026-11-20).  Re-run after that, then rebuild:

    python3 -I ND_build.py <snapshot>/FullDataFile_<eid>.json \\
                           <snapshot>/GetElectionInfo_<eid>.json \\
                           ND_2026_house_precinct.csv \\
                           --retrieved <snapshot meta.json "retrieved">

DO NOT "FIX" THE SINGLE-PRECINCT COUNTIES.  Eight counties -- Adams, Dickey,
Foster, Golden Valley, Oliver, Ransom, Sheridan and Wells, 9,173 votes, 3.91%
of the statewide vote -- report ONE COUNTYWIDE PRECINCT, because they vote by
mail.  That precinct carries a REAL ND precinct code (Adams = 013901), it is
ND's own reporting granularity, and it is NOT a pooled absentee / early /
countywide row.  So SCHEMA.md rule 3 does not apply to it and
county_level_share stays a true 0.0.  Nothing in ND is allocated.  See
VBM_SINGLE_PRECINCT_COUNTIES below, which this script asserts still holds.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# ---------------------------------------------------------------- fact (1)
LIVE_ORIGIN = "https://resultsnd.sos.nd.gov"
DECOY_ORIGIN = "https://results.sos.nd.gov"
DECOY_EXPECT = ("2024",)          # the decoy still advertises the 2024 general
CMS_PAGE = "https://www.sos.nd.gov/elections/election-results"

# ---------------------------------------------------------------- fact (2)
CLIENT_PARAM = "cId"
CLIENT_ID_FALLBACK = "north-dakota"      # appConfig.json is authoritative

# ---------------------------------------------------------------- fact (3)
BUNDLE_RE = re.compile(r'<script[^>]+src="(/assets/[^"]+\.js)"')
# substrings the bundle must still contain for the resolved chain to be the
# chain the bundle actually uses; if the vendor restructures, fail loudly
BUNDLE_MUST_CONTAIN = (
    "appConfig.json",
    "FullDataFile.json",
    "/results/",
    "Election/GetElectionList",
    "Contest/GetSingleContestResults",
)

# ------------------------------------------------------------- expectations
EXPECT_COUNTIES = 53
EXPECT_PRECINCTS = 358
EXPECT_FIPS = tuple(f"38{n:03d}" for n in range(1, 106, 2))   # 38001..38105 odd
CONTEST_NAME = "Representative in Congress"                   # at-large seat
ELECTION_YEAR = 2026
ELECTION_MONTH = 11

# ND's own granularity, not pooled rows -- do not reclassify (see docstring)
VBM_SINGLE_PRECINCT_COUNTIES = {
    "38001": "Adams", "38021": "Dickey", "38031": "Foster",
    "38033": "Golden Valley", "38065": "Oliver", "38073": "Ransom",
    "38083": "Sheridan", "38103": "Wells",
}

# the precinct geography join, recorded so it is not rediscovered -- see
# _status/ND.json "geography"
GIS_PRECINCT_LAYER = (LIVE_ORIGIN +
                      "/gis/states/north-dakota/counties-precincts/"
                      "{county_fips}-precincts.json")

UA = "ND-2026-house-precinct-collector/1.0 (+research; contact via repo)"
TIMEOUT = 90
PAUSE = 1.1            # serial pacing, >= 1 s between requests to one host (was 0.4)
RETRIES = 3


class Fail(SystemExit):
    def __init__(self, msg):
        super().__init__(f"ND_fetch: FAIL: {msg}")


def log(msg):
    print(f"[{datetime.now(timezone.utc):%H:%M:%S}] {msg}", flush=True)


# ------------------------------------------------------------------ fetching
def get(url, *, expect_json=False, allow_fail=False):
    """Serial GET with retries.  Returns (bytes, content_type, status)."""
    last = None
    for attempt in range(1, RETRIES + 1):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "application/json, text/html;q=0.9, */*;q=0.5",
        })
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                body = r.read()
                ctype = r.headers.get("Content-Type", "")
                status = r.status
            break
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code} {e.reason}"
            detail = ""
            try:
                detail = e.read()[:400].decode("utf-8", "replace")
            except Exception:
                pass
            # fact (2): a missing-cId 400 reads like a dead endpoint
            if e.code == 400 and CLIENT_PARAM.lower() in detail.lower():
                raise Fail(
                    f"{url}\n  HTTP 400 naming {CLIENT_PARAM!r}: {detail}\n"
                    f"  Every endpoint on this API requires "
                    f"{CLIENT_PARAM}=<clientId>.  A 400 here is a missing "
                    f"parameter, NOT a dead endpoint.")
            if e.code < 500 and not allow_fail:
                raise Fail(f"{url}\n  {last}\n  {detail}")
            if e.code < 500:
                return None, "", e.code
        except Exception as e:                       # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        if attempt < RETRIES:
            time.sleep(PAUSE * 4 * attempt)
    else:
        if allow_fail:
            return None, "", 0
        raise Fail(f"{url}\n  gave up after {RETRIES} attempts: {last}")

    # fact: check Content-Type, not just status -- a 200 of HTML where JSON
    # belongs is how parked and error pages masquerade as success
    if expect_json and "json" not in ctype.lower():
        raise Fail(f"{url}\n  expected JSON, got Content-Type {ctype!r}; "
                   f"first bytes: {body[:200]!r}")
    if not body:
        raise Fail(f"{url}\n  empty response body")
    time.sleep(PAUSE)
    return body, ctype, status


def get_json(url):
    body, _, _ = get(url, expect_json=True)
    try:
        return json.loads(body), body
    except json.JSONDecodeError as e:
        raise Fail(f"{url}\n  body is not parseable JSON: {e}")


def api_url(api_base, path, client_id, **params):
    """Build an API URL.  Refuses to omit cId -- see fact (2)."""
    if not client_id:
        raise Fail(f"refusing to request {path} without "
                   f"{CLIENT_PARAM}: every endpoint on {api_base} returns "
                   f"HTTP 400 without it")
    q = {CLIENT_PARAM: client_id}
    q.update({k: v for k, v in params.items() if v is not None})
    return f"{api_base.rstrip('/')}/{path}?{urllib.parse.urlencode(q)}"


# ------------------------------------------------------------- chain reading
def check_decoy_host(notes):
    """Fact (1).  Re-verify the obvious host is still the wrong host."""
    body, _, status = get(DECOY_ORIGIN + "/", allow_fail=True)
    if body is None:
        notes.append(f"decoy {DECOY_ORIGIN} unreachable (status {status}) -- "
                     f"harmless, it is not the source")
        log(f"  decoy host unreachable (status {status}); continuing")
        return {"reachable": False, "status": status}
    text = body.decode("utf-8", "replace")
    years = sorted(set(re.findall(r"\b(20[12]\d) General Election", text)))
    still_decoy = any(y in years for y in DECOY_EXPECT)
    if str(ELECTION_YEAR) in years:
        notes.append(
            f"ATTENTION: {DECOY_ORIGIN} now advertises a {ELECTION_YEAR} "
            f"General Election (years seen: {years}).  ND may have migrated "
            f"back to the old portal; re-check which host is authoritative.")
        log(f"  !! decoy host now shows {ELECTION_YEAR} -- see notes")
    elif not still_decoy:
        notes.append(f"{DECOY_ORIGIN} advertises years {years}, not "
                     f"{list(DECOY_EXPECT)} as recorded; recheck the host.")
    else:
        log(f"  decoy confirmed: {DECOY_ORIGIN} still serves {years} "
            f"(not {ELECTION_YEAR}) -- correct to ignore it")
    return {"reachable": True, "status": status, "years_advertised": years,
            "still_parked_on_prior_cycle": still_decoy}


def check_cms_link(notes):
    """The live host is linked ONLY from the SoS CMS page.  Confirm it."""
    body, _, status = get(CMS_PAGE, allow_fail=True)
    if body is None:
        notes.append(f"CMS page {CMS_PAGE} unreachable (status {status})")
        return {"reachable": False, "status": status}
    text = body.decode("utf-8", "replace")
    hits = sorted(set(re.findall(
        r"https://resultsnd\.sos\.nd\.gov/#election=(\d+)", text)))
    if not hits:
        notes.append(f"ATTENTION: {CMS_PAGE} no longer links "
                     f"{LIVE_ORIGIN}/#election=<id>.  The discovery path "
                     f"recorded for ND has changed.")
        log("  !! CMS page no longer links the live results host")
    else:
        log(f"  CMS page links election ids {hits} on the live host")
    return {"reachable": True, "status": status, "linked_election_ids": hits}


def discover_bundle(index_html):
    """Fact (3).  The bundle name is content-hashed; read it from the index."""
    srcs = BUNDLE_RE.findall(index_html)
    if not srcs:
        raise Fail(f"no /assets/*.js <script src> in the SPA index at "
                   f"{LIVE_ORIGIN}; the SPA shell changed and the bundle can "
                   f"no longer be discovered")
    if len(srcs) > 1:
        raise Fail(f"expected one app bundle in the SPA index, found {srcs}")
    src = srcs[0]
    if not re.search(r"index-[\w.]*-[A-Za-z0-9_-]{6,}\.js$", src):
        raise Fail(f"bundle {src!r} does not look content-hashed; refusing to "
                   f"proceed, because a stable name means the index is no "
                   f"longer the source of truth for the chain")
    return src


def resolve_chain(snap, notes):
    """SPA index -> hashed bundle -> appConfig.json.  Returns the config."""
    log(f"chain 1/3  SPA index  {LIVE_ORIGIN}/")
    body, _, _ = get(LIVE_ORIGIN + "/")
    write(snap, "index.html", body)
    index_html = body.decode("utf-8", "replace")

    src = discover_bundle(index_html)
    bundle_url = LIVE_ORIGIN + src
    log(f"chain 2/3  bundle (discovered, hashed)  {src}")
    body, _, _ = get(bundle_url)
    write(snap, os.path.join("assets", os.path.basename(src)), body)
    bundle = body.decode("utf-8", "replace")
    missing = [s for s in BUNDLE_MUST_CONTAIN if s not in bundle]
    if missing:
        raise Fail(f"bundle {src} no longer references {missing}; the "
                   f"resolved chain is not the chain the app uses any more -- "
                   f"re-derive it before trusting this script's paths")
    log(f"           bundle references all of {list(BUNDLE_MUST_CONTAIN)}")

    cfg_url = LIVE_ORIGIN + "/appConfig.json"
    log(f"chain 3/3  appConfig  {cfg_url}")
    cfg, body = get_json(cfg_url)
    write(snap, "appConfig.json", body)
    client_id = cfg.get("clientId")
    if not client_id:
        notes.append(f"appConfig.json carried no clientId; falling back to "
                     f"{CLIENT_ID_FALLBACK!r}")
        client_id = CLIENT_ID_FALLBACK
    if client_id != CLIENT_ID_FALLBACK:
        notes.append(f"appConfig clientId is {client_id!r}, not the recorded "
                     f"{CLIENT_ID_FALLBACK!r}")
    api_base = cfg.get("totalResultsBaseUrl")
    if not api_base:
        raise Fail("appConfig.json carried no totalResultsBaseUrl")
    # the bulk file hangs off the PUBLIC FILE base, not the API base
    file_bases = [cfg.get(k) for k in ("publicFilesBaseUrl",
                                       "publicResultsBaseUrl",
                                       "gisDataUrl",
                                       "totalResultsBaseUrl")]
    file_bases = [b for b in dict.fromkeys(b for b in file_bases if b)]
    log(f"           clientId={client_id!r} api={api_base} "
        f"file_bases={file_bases}")
    return cfg, client_id, api_base, file_bases


def pick_election(elections, notes):
    """Resolve the election id by MATCHING the 2026 general, not hard-coding."""
    cands = []
    for e in elections:
        name = str(e.get("electionName", ""))
        date = str(e.get("electionDate", ""))
        m = re.match(r"(\d{4})-(\d{2})", date)
        yr, mo = (int(m.group(1)), int(m.group(2))) if m else (None, None)
        if (yr == ELECTION_YEAR and mo == ELECTION_MONTH
                and re.search(r"general", name, re.I)):
            cands.append(e)
    if len(cands) != 1:
        listing = [(e.get("electionID"), e.get("electionName"),
                    e.get("electionDate")) for e in elections]
        raise Fail(
            f"expected exactly one {ELECTION_YEAR}-{ELECTION_MONTH:02d} "
            f"General Election in GetElectionList, found {len(cands)}: "
            f"{[c.get('electionID') for c in cands]}.  "
            f"Full list: {listing}")
    e = cands[0]
    if not e.get("isDefault"):
        notes.append(f"election {e['electionID']} is not isDefault; ND may "
                     f"have moved on to a later election")
    return str(e["electionID"]), e


def fetch_full_data_file(file_bases, client_id, election_id, snap, notes):
    """{fileBase}/results/{clientId}/{electionId}/FullDataFile.json"""
    tried = []
    for base in file_bases:
        url = (f"{base.rstrip('/')}/results/{client_id}/{election_id}"
               f"/FullDataFile.json")
        body, _, status = get(url, expect_json=False, allow_fail=True)
        if body is None:
            tried.append((url, status))
            continue
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            tried.append((url, "200 but not JSON"))
            continue
        if base != file_bases[0]:
            notes.append(f"bulk file served by {base}, not the first "
                         f"configured file base {file_bases[0]}")
        write(snap, f"FullDataFile_{election_id}.json", body)
        log(f"           bulk file from {base} ({len(body):,} bytes)")
        return data, url
    raise Fail("FullDataFile.json not served by any configured file base: "
               + "; ".join(f"{u} -> {s}" for u, s in tried))


# ---------------------------------------------------------------- verifying
def _choice_votes(node):
    """{choiceID: votes} from a bulk-file node (PascalCase keys)."""
    out = {}
    for ch in node.get("Choices") or []:
        v = sum(int(x["Votes"]) for x in (ch.get("Votes") or []))
        if "TotalVotes" in ch and int(ch["TotalVotes"]) != v:
            raise Fail(f"TotalVotes != sum(Votes) for choice "
                       f"{ch.get('ChoiceID')}: {ch['TotalVotes']} vs {v}")
        out[str(ch["ChoiceID"])] = v
    return out


def find_contest(data, contest_id, notes):
    contests = data.get("ContestData") or []
    if not contests:
        raise Fail("ContestData is empty -- a well-formed but empty response "
                   "is a failure, not a result")
    if contest_id:
        hit = [c for c in contests if str(c.get("ContestID")) == contest_id]
        if len(hit) != 1:
            raise Fail(f"contest id {contest_id} matched {len(hit)} contests")
        c = hit[0]
        if re.sub(r"\s+", " ", str(c.get("ContestName", ""))).strip() != \
                CONTEST_NAME:
            raise Fail(f"contest {contest_id} is "
                       f"{c.get('ContestName')!r}, not {CONTEST_NAME!r}")
        return c
    hit = [c for c in contests
           if re.sub(r"\s+", " ", str(c.get("ContestName", ""))).strip()
           == CONTEST_NAME]
    if len(hit) != 1:
        raise Fail(f"expected exactly one {CONTEST_NAME!r} contest, found "
                   f"{len(hit)}: {[c.get('ContestID') for c in hit]}")
    cid = str(hit[0]["ContestID"])
    notes.append(f"contest resolved by name to ContestID {cid}")
    return hit[0]


def verify_full_data_file(data, contest, expect_precincts, notes):
    """Content verification.  Empty-but-well-formed is a failure."""
    out = {}
    tot = int(contest.get("TotalVotes") or 0)
    if tot <= 0:
        raise Fail(f"contest TotalVotes is {tot}; refusing an empty result")

    dtp, dpr = int(contest["TotalPrecincts"]), int(contest["PrecinctsReporting"])
    if dtp != dpr:
        raise Fail(f"contest TotalPrecincts {dtp} != PrecinctsReporting "
                   f"{dpr}: reporting is incomplete, so this snapshot is not "
                   f"a full statewide measurement")
    if dtp != expect_precincts:
        raise Fail(f"contest declares {dtp} precincts, expected "
                   f"{expect_precincts}.  If ND genuinely changed its "
                   f"precinct count, re-run with "
                   f"--expect-precincts {dtp} deliberately.")

    counties = contest.get("Locations") or {}
    if len(counties) != EXPECT_COUNTIES:
        raise Fail(f"{len(counties)} counties, expected {EXPECT_COUNTIES}")
    if tuple(sorted(counties)) != EXPECT_FIPS:
        raise Fail(f"county FIPS set is not 38001-38105 odd; "
                   f"missing={sorted(set(EXPECT_FIPS) - set(counties))} "
                   f"extra={sorted(set(counties) - set(EXPECT_FIPS))}")

    sw = _choice_votes(contest)
    if sum(sw.values()) != tot:
        raise Fail(f"statewide choices sum {sum(sw.values())} != TotalVotes "
                   f"{tot}")

    n_prec, prec_sum, names, single = 0, 0, {}, {}
    for fips in EXPECT_FIPS:
        cnode = counties[fips]
        cname = re.sub(r"\s+", " ", str(cnode.get("LocationName", ""))).strip()
        ctp = int(cnode.get("TotalPrecincts") or 0)
        cpr = int(cnode.get("PrecinctsReporting") or 0)
        if ctp != cpr:
            raise Fail(f"{fips} {cname}: TotalPrecincts {ctp} != "
                       f"PrecinctsReporting {cpr}")
        precincts = cnode.get("Locations") or {}
        if not precincts:
            raise Fail(f"{fips} {cname} has no precinct children -- county-"
                       f"level only is not a substitute for precinct results")
        if len(precincts) != ctp:
            raise Fail(f"{fips} {cname}: {len(precincts)} precinct nodes != "
                       f"declared {ctp}")
        if len(precincts) == 1:
            single[fips] = cname
        csum = 0
        for pid, p in precincts.items():
            pname = re.sub(r"\s+", " ",
                           str(p.get("LocationName", ""))).strip()
            if not re.fullmatch(r"\d{6}", pname):
                raise Fail(f"{fips} {cname} precinct {pid}: printed name "
                           f"{pname!r} is not the ND 6-digit code")
            if pname in names:
                raise Fail(f"precinct code {pname} appears in both "
                           f"{names[pname]} and {fips} -- it is supposed to "
                           f"be unique statewide and is the GIS join key")
            names[pname] = fips
            unknown = set(_choice_votes(p)) - set(sw)
            if unknown:
                raise Fail(f"{fips}/{pid} has choices {unknown} absent from "
                           f"the statewide choice table")
            csum += sum(_choice_votes(p).values())
            n_prec += 1
        if csum != int(cnode["TotalVotes"]):
            raise Fail(f"{fips} {cname}: precinct sum {csum} != county total "
                       f"{cnode['TotalVotes']}")
        prec_sum += csum

    if n_prec != expect_precincts:
        raise Fail(f"{n_prec} precinct nodes, expected {expect_precincts}")
    if prec_sum != tot:
        raise Fail(f"precinct sum {prec_sum} != contest total {tot}")

    # ND's own granularity, not pooled rows -- assert the recorded set holds
    if single != VBM_SINGLE_PRECINCT_COUNTIES:
        notes.append(
            f"single-precinct (vote-by-mail) counties changed: now "
            f"{sorted(single.items())}, recorded "
            f"{sorted(VBM_SINGLE_PRECINCT_COUNTIES.items())}.  These are ND's "
            f"own countywide precincts WITH real precinct codes, not pooled "
            f"absentee rows; county_level_share stays 0.0.")
        log("  ~ single-precinct county set differs from the recorded set")
    single_votes = sum(int(counties[f]["TotalVotes"]) for f in single)

    ed = data.get("ElectionData") or {}
    td = data.get("TurnoutData") or {}
    ballots = int(td.get("TotalBallotsCast") or 0)
    out.update({
        "contest_id": str(contest["ContestID"]),
        "contest_name": CONTEST_NAME,
        "n_counties": len(counties),
        "n_precincts": n_prec,
        "total_votes": tot,
        "precincts_reporting": dpr,
        "total_precincts": dtp,
        "is_official": ed.get("IsOfficial"),
        "election_message": ed.get("ElectionMessage"),
        "ballots_cast_turnout_feed": ballots,
        "unpublished_undervote": ballots - tot if ballots else None,
        "by_choice": {str(ch["ChoiceID"]): {
            "name": re.sub(r"\s+", " ", str(ch.get("Name", ""))).strip(),
            "party_id": ch.get("PartyID"),
            "votes": sw[str(ch["ChoiceID"])]} for ch in contest["Choices"]},
        "single_precinct_vbm_counties": single,
        "single_precinct_vbm_votes": single_votes,
        "single_precinct_vbm_share": (round(single_votes / tot, 4)
                                      if tot else None),
        "zero_vote_precincts": sorted(
            f"{fips}:{re.sub(r'[^0-9]', '', str(p.get('LocationName')))}"
            for fips in EXPECT_FIPS
            for p in (counties[fips].get("Locations") or {}).values()
            if sum(_choice_votes(p).values()) == 0),
    })
    return out


def fetch_control(api_base, client_id, election_id, contest_id, bulk_contest,
                  snap, notes):
    """Second channel: the live per-contest API, county by county, serially."""
    counties = bulk_contest["Locations"]
    diffs, checked_prec = [], 0
    for i, fips in enumerate(EXPECT_FIPS, 1):
        url = api_url(api_base, "Contest/GetSingleContestResults", client_id,
                      electionID=election_id, contestType="SW",
                      contestID=contest_id, locationId=fips)
        payload, body = get_json(url)
        write(snap, os.path.join("control",
                                 f"GetSingleContestResults_{fips}.json"), body)
        resp = payload.get("response") or {}
        if not resp:
            raise Fail(f"control channel returned no response body for {fips}")

        bulk = counties[fips]
        want = _choice_votes(bulk)
        got = {str(c["choiceID"]): sum(int(v["votes"])
                                       for v in (c.get("votes") or []))
               for c in (resp.get("choices") or [])}
        if got != want:
            diffs.append(f"{fips} county-level bulk {want} != control {got}")
        if int(resp.get("totalVotes") or -1) != int(bulk["TotalVotes"]):
            diffs.append(f"{fips} totalVotes bulk {bulk['TotalVotes']} != "
                         f"control {resp.get('totalVotes')}")

        bprec = bulk.get("Locations") or {}
        cprec = resp.get("locations") or {}
        if set(cprec) != set(bprec):
            diffs.append(f"{fips} precinct id sets differ: "
                         f"bulk-only {sorted(set(bprec) - set(cprec))} "
                         f"control-only {sorted(set(cprec) - set(bprec))}")
        for pid in sorted(set(bprec) & set(cprec)):
            w = _choice_votes(bprec[pid])
            g = {str(c["choiceID"]): sum(int(v["votes"])
                                         for v in (c.get("votes") or []))
                 for c in (cprec[pid].get("choices") or [])}
            if g != w:
                diffs.append(f"{fips}/{pid} bulk {w} != control {g}")
            checked_prec += 1
        if i % 10 == 0 or i == len(EXPECT_FIPS):
            log(f"           control channel {i}/{len(EXPECT_FIPS)} counties")

    if diffs:
        raise Fail("the two channels disagree -- do NOT adjust either, "
                   "investigate:\n  " + "\n  ".join(diffs[:20]))
    log(f"           control channel agrees exactly "
        f"({len(EXPECT_FIPS)} counties, {checked_prec} precincts)")
    return {"channel": "Contest/GetSingleContestResults",
            "counties_checked": len(EXPECT_FIPS),
            "precincts_checked": checked_prec,
            "agreement": "exact at county and precinct level"}


# ----------------------------------------------------------------- snapshot
def write(snap, relpath, body):
    path = os.path.join(snap, relpath)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        raise Fail(f"refusing to overwrite {path} -- snapshots are immutable")
    with open(path, "wb") as fh:
        fh.write(body)
    return path


def sha_index(snap):
    out = {}
    for root, _, files in os.walk(snap):
        for f in sorted(files):
            p = os.path.join(root, f)
            rel = os.path.relpath(p, snap)
            with open(p, "rb") as fh:
                out[rel] = {"sha256": hashlib.sha256(fh.read()).hexdigest(),
                            "bytes": os.path.getsize(p)}
    return out


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(
        description="Fetch ND 2026 precinct-level results into a snapshot.")
    ap.add_argument("--raw-dir", default=os.path.join(here, "_raw", "ND"))
    ap.add_argument("--expect-precincts", type=int, default=EXPECT_PRECINCTS)
    ap.add_argument("--contest-id", default=None,
                    help="pin the contest id; default resolves by name")
    ap.add_argument("--no-control", action="store_true",
                    help="skip the 53-request second channel")
    args = ap.parse_args()

    started = datetime.now(timezone.utc)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(args.raw_dir, f"snapshot_{stamp}")
    if os.path.exists(snap):
        raise Fail(f"{snap} already exists")
    os.makedirs(snap)
    notes = []
    log(f"snapshot -> {snap}")

    log("fact (1)  re-verifying the decoy host and the CMS discovery path")
    decoy = check_decoy_host(notes)
    cms = check_cms_link(notes)

    cfg, client_id, api_base, file_bases = resolve_chain(snap, notes)

    log("election   resolving the 2026 general by match, not by hard-coded id")
    url = api_url(api_base, "Election/GetElectionList", client_id)
    elections, body = get_json(url)
    write(snap, "GetElectionList.json", body)
    election_id, election = pick_election(elections, notes)
    log(f"           electionID={election_id} "
        f"{election.get('electionName')!r} {election.get('electionDate')}")

    url = api_url(api_base, "Election/GetElectionInfo", client_id,
                  electionID=election_id)
    info, body = get_json(url)
    write(snap, f"GetElectionInfo_{election_id}.json", body)
    version = info.get("versionID")
    log(f"           versionID={version} isOfficial={info.get('isOfficial')} "
        f"lastUpdated={info.get('lastUpdated')}")

    log("bulk       fetching FullDataFile.json")
    data, full_url = fetch_full_data_file(file_bases, client_id, election_id,
                                          snap, notes)

    log("verify     content, not just status")
    contest = find_contest(data, args.contest_id, notes)
    stats = verify_full_data_file(data, contest, args.expect_precincts, notes)
    log(f"           {stats['n_counties']} counties, "
        f"{stats['n_precincts']} precincts, "
        f"{stats['total_votes']:,} votes, "
        f"reporting {stats['precincts_reporting']}/"
        f"{stats['total_precincts']}, isOfficial={stats['is_official']}")

    control = None
    if args.no_control:
        notes.append("second channel skipped (--no-control)")
        log("control    skipped")
    else:
        log(f"control    second channel, {EXPECT_COUNTIES} serial requests")
        control = fetch_control(api_base, client_id, election_id,
                                stats["contest_id"], contest, snap, notes)

    meta = {
        "state": "ND",
        "retrieved": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "finished": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "snapshot": os.path.basename(snap),
        "election_id": election_id,
        "election": election,
        "version_id": version,
        "is_official": stats["is_official"],
        "last_updated_feed": info.get("lastUpdated"),
        "client_id": client_id,
        "api_base": api_base,
        "file_bases": file_bases,
        "app_config": cfg,
        "source_url": full_url,
        "decoy_host_check": decoy,
        "cms_discovery_check": cms,
        "verification": stats,
        "control_channel": control,
        "gis_precinct_layer_template": GIS_PRECINCT_LAYER,
        "notes": notes,
    }
    body = json.dumps(meta, indent=2, sort_keys=False).encode("utf-8")
    write(snap, "meta.json", body)
    meta["files"] = sha_index(snap)

    man_path = os.path.join(args.raw_dir, "MANIFEST.json")
    manifest = []
    if os.path.exists(man_path):
        try:
            manifest = json.load(open(man_path, encoding="utf-8"))
        except Exception as e:                        # noqa: BLE001
            raise Fail(f"{man_path} is unparseable ({e}); move it aside")
    entry = {k: meta[k] for k in (
        "snapshot", "retrieved", "election_id", "version_id", "is_official",
        "last_updated_feed", "source_url")}
    entry.update({
        "total_votes": stats["total_votes"],
        "n_counties": stats["n_counties"],
        "n_precincts": stats["n_precincts"],
        "by_choice": {v["name"]: v["votes"]
                      for v in stats["by_choice"].values()},
        "control_channel_agrees": bool(control),
        "notes": notes,
    })
    manifest.append(entry)
    with open(man_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")

    print()
    print(f"snapshot      {snap}")
    print(f"manifest      {man_path}  ({len(manifest)} snapshot(s))")
    print(f"source_url    {full_url}")
    print(f"versionID     {version}   isOfficial={stats['is_official']}")
    print(f"counties      {stats['n_counties']}")
    print(f"precincts     {stats['n_precincts']} "
          f"({stats['precincts_reporting']}/{stats['total_precincts']} "
          f"reporting)")
    print(f"total_votes   {stats['total_votes']:,}")
    for v in sorted(stats["by_choice"].values(), key=lambda x: -x["votes"]):
        print(f"  {v['name']:<22} {v['party_id']:<4} {v['votes']:>8,}")
    if stats["unpublished_undervote"] is not None:
        print(f"ballots cast  {stats['ballots_cast_turnout_feed']:,} "
              f"(unpublished House undervote "
              f"{stats['unpublished_undervote']:,}; not in the CSV)")
    print(f"zero-vote     {stats['zero_vote_precincts']}")
    print(f"VBM 1-precinct counties  "
          f"{len(stats['single_precinct_vbm_counties'])}, "
          f"{stats['single_precinct_vbm_votes']:,} votes "
          f"({stats['single_precinct_vbm_share']:.2%}) -- ND's own "
          f"granularity, real precinct codes, NOT pooled rows")
    for n in notes:
        print(f"  note: {n}")
    print()
    print("rebuild with:")
    print(f'  python3 -I "{os.path.join(here, "ND_build.py")}" \\\n'
          f'    "{os.path.join(snap, f"FullDataFile_{election_id}.json")}" \\\n'
          f'    "{os.path.join(snap, f"GetElectionInfo_{election_id}.json")}"'
          f' \\\n'
          f'    "{os.path.join(here, "ND_2026_house_precinct.csv")}" \\\n'
          f'    --retrieved {meta["retrieved"]} --source-url "{full_url}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
