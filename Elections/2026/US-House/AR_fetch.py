#!/usr/bin/env python3
"""Re-runnable fetcher for Arkansas 2026 general-election precinct results.

    python3 -I AR_fetch.py [--raw-dir DIR] [--election-id UUID] [--offline]

Writes into _raw/AR/ (override with --raw-dir):

    snapshots/<UTC>_<sha12>/FullDataFile.json   content-addressed snapshot
    AR_fetch_manifest.json                      latest snapshot + the whole
                                                resolution chain, per run
    AR_published_district_totals.json           the 4 published CD totals, read
                                                back by AR_build.py
    AR_vote_types_prod.json                     the 3 production VoteType GUIDs
                                                and their US House totals

Snapshots are never overwritten: the directory name carries a content hash, so
re-running on unchanged data reuses the existing snapshot and says so, and the
certified pull (after 2026-11-18, Ark. Code 7-5-701(a)(1)) lands beside the
election-night one and diffs against it.

==============================================================================
HOW ARKANSAS PUBLISHES (discovered 2026-11-07; do not re-derive this)
==============================================================================
Arkansas LEFT Clarity/Scytl for 2026. results.enr.clarityelections.com/AR/ now
returns a hard nginx 403 on every path while /CO/ and /OH/ on the same host
return 200. There is no Clarity EID for AR 2026. The SoS's own historical
results page (sos.arkansas.gov/elections/for-election-results) still has
nothing newer than 2022 and never links the 2026 site; the only path in is a
"Click Here >" banner on the sos.arkansas.gov HOME page.

The vendor is Tally ENR (KNOWiNK). The chain, re-read on every run below:

    https://arkansas.tally-enr.com/appConfig.json
        -> publicResultsBaseUrl  (https://results.tally-enr.com)
        -> totalResultsBaseUrl   (https://enr-results-api.totalresults.com)
    {totalResultsBaseUrl}/Client/GetClientConfig?cId=<subdomain>
        -> clientStateId / totalResultsClientId / clientCountyId
    {publicResultsBaseUrl}/results/{CLIENT_ID}/{electionId}/FullDataFile.json

*** THE SEGMENT AFTER /results/ IS THE CLIENT ID, NOT THE STATE NAME. ***
Both strings are "arkansas" here, which hides the distinction. Missouri proved
it: MO's client is "stl", and /results/missouri/... returns S3 403. This script
resolves the client id the way the site's own JS does (function IT in the app
bundle): totalResultsClientId, else clientCountyId when isCountyClient, else
clientStateId -- see resolve_client_id().

==============================================================================
TRAPS. Re-read before "simplifying" anything below.
==============================================================================
1. *** NEVER TAKE VOTE COUNTS OR THE VOTE-TYPE DICTIONARY FROM
   enr-dev-results-api.totalresults.com. ***
   That host answers 200 while prod is 503, so it is very tempting. Its
   PartyID GUIDs matched prod byte for byte -- which is exactly what makes the
   trap dangerous -- but it REGENERATES VoteType GUIDs PER ELECTION, so the
   mode mapping does NOT transfer, and its elections are simulations ("SIM AR
   GEN ...") whose counts are fabricated. Dev is used nowhere in this script.
   If you need the vote-type names, wait for prod (step 6) or ask the SoS.

2. *** AN S3 403 IS INCONCLUSIVE, NEVER ABSENCE. ***
   results.tally-enr.com is S3-backed and returns 403 for a key that does not
   exist exactly as it does for one that is private, and the bucket will not
   list. So a bare 403 cannot distinguish "wrong election id", "wrong client
   id", "not published yet" and "never public". s3_probe() therefore always
   runs two controls and prints an interpretation; see CONTROL_* below.

3. *** VERIFY CONTENT, NOT STATUS. ***
   A 200 proves nothing: an empty-but-well-formed payload would sail through.
   assert_payload() requires the 4 House contest GUIDs, 5-digit 05xxx county
   keys, non-empty precinct nesting and non-zero vote totals.

4. The electionId is a UUID and must be READ, not guessed. Prod's
   Election/GetElectionList is the right source but was IIS 503 on every path
   throughout the original collection, so the UUID was actually recovered from
   Internet Archive CDX captures of arkansas.tally-enr.com (the staged
   election's hash-fragment URLs). Both routes are implemented, in that order,
   with the recorded UUID as a last resort.

5. Fetch serially. Concurrency here collapses distinct failures (503 vs 403 vs
   404) into one exception type, which is how other states in this collection
   got mis-recorded as "unresolved" when they were plain 404s.
"""

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request

SITE = "https://arkansas.tally-enr.com"
APP_CONFIG = SITE + "/appConfig.json"
SUBDOMAIN = "arkansas"           # == the Tally "cId"; the site derives it from its own hostname

ELECTION_DATE = "2026-11-03"
# Last resort only, and reported as such. Recovered 2026-11-07 from Internet
# Archive CDX captures of arkansas.tally-enr.com dated 2026-10-21.
RECORDED_ELECTION_ID = "11b07106-031e-4d7c-911a-d01fb473d6dd"
RECORDED_CLIENT_ID = "arkansas"

# Positive control: a key known to exist and be public (the election-night
# export). If this 200s, the host and bucket policy are healthy, so a 403 on
# some other key means that key is absent or private -- not that the host is
# blocking us.
CONTROL_PUBLIC_KEY = f"/results/{RECORDED_CLIENT_ID}/{RECORDED_ELECTION_ID}/FullDataFile.json"
# Negative control: a key under a prefix that definitely EXISTS but which S3
# does not serve. It 403s. That is the proof that 403 != absence.
CONTROL_PRIVATE_KEY = f"/results/{RECORDED_CLIENT_ID}/{RECORDED_ELECTION_ID}/ElectionInfo.json"

HOUSE_CONTESTS = {
    "1fb26d77-3a4c-4c93-ae14-2bb1b5d5031a": 1,
    "8c69fac1-a18e-4c3a-b296-2d2e7c79f1b6": 2,
    "5ad007d9-457d-431f-8374-3c7c91712eae": 3,
    "10b097d0-dfb0-4446-bd86-075ffb53bf30": 4,
}
# Arkansas has 75 counties, FIPS 05001-05149 odd. Verified against the Census
# 2020 national county file, not inferred from the stride.
AR_COUNTY_FIPS = frozenset(f"05{n:03d}" for n in range(1, 150, 2))
EXPECTED_COUNTIES = 75
EXPECTED_PRECINCTS = 2768          # unique (county_fips, precinct_id)
EXPECTED_CONTESTS = 1315           # whole ballot, all offices, 2026-11-07 pull

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PAUSE = 0.7                        # serial, polite


# ----------------------------------------------------------------- transport

def get(url, timeout=180, accept="application/json, text/plain, */*"):
    """Serial GET. Returns (status, body_bytes, note). Never raises on HTTP."""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": accept,
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": SITE,
        "Referer": SITE + "/",
    })
    time.sleep(PAUSE)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), ""
    except urllib.error.HTTPError as e:
        try:
            body = e.read()[:400]
        except Exception:
            body = b""
        return e.code, body, ""
    except Exception as e:                      # DNS, TLS, timeout, reset
        return None, b"", f"{type(e).__name__}: {e}"


def get_json(url, **kw):
    st, body, note = get(url, **kw)
    if st != 200:
        return None, st, note or f"HTTP {st}"
    try:
        return json.loads(body), st, ""
    except Exception as e:
        return None, st, f"200 but unparseable JSON: {e}"


# ------------------------------------------------- step 2: client resolution

def resolve_client_id(cfg):
    """Mirror the app bundle's IT(): the /results/ segment is the CLIENT id.

        IT = ({totalResultsClientId, isCountyClient, clientCountyId,
               clientStateId}) => totalResultsClientId
                                  || (isCountyClient ? clientCountyId
                                                     : clientStateId)

    For AR every candidate string is "arkansas", so this function looks like a
    no-op. It is not: for a county client (Missouri's "stl") the state name is
    the WRONG segment and yields an S3 403.
    """
    if not cfg:
        return None
    if cfg.get("totalResultsClientId"):
        return str(cfg["totalResultsClientId"])
    if cfg.get("isCountyClient") and cfg.get("clientCountyId"):
        return str(cfg["clientCountyId"])
    if cfg.get("clientStateId"):
        return str(cfg["clientStateId"])
    return None


# --------------------------------------------- step 3: election id discovery

def election_id_from_prod(api_base, log):
    """Preferred route. Was 503 on every path for the whole 2026-11-07 run."""
    url = f"{api_base}/Election/GetElectionList?cid={SUBDOMAIN}"
    data, st, err = get_json(url)
    log("prod election list", url, st, err or f"{len(data) if data else 0} elections")
    if not isinstance(data, list):
        return None, f"prod API unavailable ({st})"
    hits = [e for e in data
            if str(e.get("electionDate", "")).startswith(ELECTION_DATE)
            and "SIM " not in str(e.get("electionName", ""))
            and "LT-" not in str(e.get("electionName", ""))]
    if not hits:
        return None, f"prod answered but listed no {ELECTION_DATE} election"
    hits.sort(key=lambda e: (not e.get("isDefault"), e.get("electionName", "")))
    return str(hits[0]["electionID"]), f"prod: {hits[0].get('electionName')!r}"


def election_id_from_cdx(log):
    """Documented fallback -- and the route that actually worked.

    The SPA keeps the election UUID in the URL fragment, and the Wayback
    Machine captured those fragments while the election was staged. CDX gives
    us the paths a host has served, which is how we read a UUID out of a site
    whose API is down.
    """
    url = ("http://web.archive.org/cdx/search/cdx?url=" + SUBDOMAIN
           + ".tally-enr.com*&output=text&fl=original,timestamp"
             "&collapse=urlkey&limit=20000")
    st, body, note = get(url, timeout=180, accept="text/plain")
    if st != 200:
        log("archive CDX", url, st, note or "unavailable")
        return None, f"CDX unavailable ({st}{': ' + note if note else ''})"
    text = body.decode("utf-8", "replace")
    pat = re.compile(r"election(?:%3D|=)([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}"
                     r"-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
    seen = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        for uid in pat.findall(parts[0]):
            uid = uid.lower()
            seen.setdefault(uid, []).append(parts[1])
    log("archive CDX", url, st, f"{len(seen)} distinct election UUIDs in captures")
    if not seen:
        return None, "CDX returned no election UUIDs"
    # Prefer the UUID whose captures cluster closest to the election date:
    # the staged general is crawled heavily in the run-up, specials are not.
    stamp = ELECTION_DATE.replace("-", "")
    best = max(seen.items(),
               key=lambda kv: (sum(1 for t in kv[1] if abs(int(t[:8]) - int(stamp)) <= 30),
                               len(kv[1])))
    return best[0], f"archive CDX: {len(best[1])} captures"


# ------------------------------------------------------- step 4: the payload

def s3_probe(results_base, client_id, election_id, log):
    """Fetch the export, with controls that make a 403 interpretable.

    S3 gives 403 for a missing key and for a private key alike, so a bare 403
    tells you nothing. Resolving it needs the controls, always run:

      target  control_public  control_private  ->  reading
      ------  --------------  ---------------  ->  -------
      200     *               *                ->  fine
      403     200             403              ->  host healthy, bucket policy
                                                   normal: THIS key is absent
                                                   or private. Most likely a
                                                   wrong client id or election
                                                   id -- re-check step 2/3.
      403     403             403              ->  host-wide block or policy
                                                   change. Says nothing about
                                                   this key. INCONCLUSIVE.
      403     200             200              ->  policy loosened; re-read
                                                   these controls before
                                                   trusting any 403 again.
    """
    target = f"{results_base}/results/{client_id}/{election_id}/FullDataFile.json"
    st, body, note = get(target, timeout=600)
    log("export", target, st, note or f"{len(body):,} bytes")
    if st == 200:
        return body, target, "200"

    cp = results_base + CONTROL_PUBLIC_KEY
    cs, _, cnote = get(cp, timeout=120)
    log("control (known-public key)", cp, cs, cnote or "")
    qp = results_base + CONTROL_PRIVATE_KEY
    qs, _, qnote = get(qp, timeout=120)
    log("control (known-private key)", qp, qs, qnote or "")

    if st == 403 and cs == 200 and qs == 403:
        verdict = ("403 INCONCLUSIVE-BUT-NARROWED: host and bucket policy are "
                   "healthy (known-public key still 200s, known-private key "
                   "still 403s), so THIS key is absent or not public. Suspect "
                   "the client id or the election id, not the host. "
                   "Absence is NOT proven.")
    elif st == 403 and cs == 403:
        verdict = ("403 INCONCLUSIVE: the known-public control key also 403s, "
                   "so this is a host-wide block or a policy change and says "
                   "nothing whatever about this key.")
    elif st == 403:
        verdict = (f"403 INCONCLUSIVE: controls read public={cs} private={qs}, "
                   "which does not match any recorded pattern. Re-read the "
                   "controls before concluding anything.")
    else:
        verdict = f"HTTP {st} ({note or 'no transport note'}) -- not a 403; treat as a plain failure."
    return None, target, verdict


def assert_payload(data):
    """Content checks. A 200 is not evidence; an empty well-formed body fails.

    Returns (ok, [problem, ...], stats).
    """
    bad, stats = [], {}
    if not isinstance(data, dict):
        return False, ["payload is not a JSON object"], stats
    for k in ("ElectionData", "TurnoutData", "ContestData"):
        if k not in data:
            bad.append(f"missing top-level {k!r}")
    if bad:
        return False, bad, stats

    contests = data["ContestData"]
    if not isinstance(contests, list) or not contests:
        return False, ["ContestData is empty or not a list"], stats
    stats["n_contests"] = len(contests)
    if len(contests) != EXPECTED_CONTESTS:
        # A WARNING, not a gate (changed 2026-11-26). The certified export
        # carries 1,291 contests against election night's 1,315 -- the
        # election identity is proven by the four House contest GUIDs, the
        # 75 county keys and the 2,768 precincts asserted below, which is
        # what matters here. Recorded in the manifest as n_contests.
        print(f"  ~ contest count {len(contests)} != election-night {EXPECTED_CONTESTS} "
              "(warning only; House GUIDs / counties / precincts are the gate)")

    turnout = data["TurnoutData"] or {}
    stats["total_ballots_cast"] = turnout.get("TotalBallotsCast") or 0
    stats["precincts_reporting"] = turnout.get("PrecinctsReporting")
    stats["total_precincts"] = turnout.get("TotalPrecincts")
    stats["is_official"] = (data["ElectionData"] or {}).get("IsOfficial")
    stats["election_id"] = (data["ElectionData"] or {}).get("ElectionID")
    if not stats["total_ballots_cast"]:
        bad.append("TurnoutData.TotalBallotsCast is 0/absent -- well-formed but empty")

    by_id = {c.get("ContestID"): c for c in contests}
    missing = [g for g in HOUSE_CONTESTS if g not in by_id]
    if missing:
        bad.append(f"US House contest GUIDs absent: {missing}")
        return False, bad, stats

    counties, precincts, cd_totals = set(), set(), {}
    for guid, cd in sorted(HOUSE_CONTESTS.items(), key=lambda kv: kv[1]):
        c = by_id[guid]
        cd_totals[cd] = int(c.get("TotalVotes") or 0)
        if cd_totals[cd] <= 0:
            bad.append(f"CD{cd} TotalVotes is {cd_totals[cd]} -- empty payload")
        locs = c.get("Locations") or {}
        if not locs:
            bad.append(f"CD{cd} has no county Locations")
            continue
        for cfips, L in locs.items():
            # county keys must be full 5-digit FIPS, and real Arkansas ones
            if not re.fullmatch(r"05\d{3}", str(cfips)):
                bad.append(f"CD{cd} county key {cfips!r} is not a 5-digit 05xxx FIPS")
                continue
            if cfips not in AR_COUNTY_FIPS:
                bad.append(f"CD{cd} county key {cfips} is not an Arkansas county FIPS")
            counties.add(cfips)
            sub = L.get("Locations") or {}
            if not sub:
                bad.append(f"CD{cd} county {cfips} has no precinct Locations "
                           "(precinct nesting collapsed -- do NOT fall back to county level)")
            for pid in sub:
                precincts.add((cfips, str(pid)))
    stats["n_counties"] = len(counties)
    stats["n_precincts"] = len(precincts)
    stats["published_district_totals"] = cd_totals
    if len(counties) != EXPECTED_COUNTIES:
        bad.append(f"{len(counties)} counties across the 4 CDs, expected {EXPECTED_COUNTIES}")
    if len(precincts) != EXPECTED_PRECINCTS:
        bad.append(f"{len(precincts)} unique (county,precinct) keys, expected "
                   f"{EXPECTED_PRECINCTS} (a change here is real news -- "
                   "reconcile before building)")
    return (not bad), bad, stats


# ----------------------------------------- step 6: prod vote-type dictionary

def vote_type_sums(data):
    """Statewide US House votes per production VoteTypeID."""
    sums = {}
    by_id = {c.get("ContestID"): c for c in data["ContestData"]}
    for guid in HOUSE_CONTESTS:
        for ch in (by_id[guid].get("Choices") or []):
            for v in (ch.get("Votes") or []):
                vid = v.get("VoteTypeID")
                sums[vid] = sums.get(vid, 0) + int(v.get("Votes") or 0)
    return sums


def prod_vote_type_names(api_base, election_id, log):
    """The ONLY acceptable source for the three bucket names.

    Retried every run: the moment prod answers, this is what unlocks
    AR_2026_house_precinct_bymode.csv from the snapshot already on disk.

    DO NOT substitute enr-dev-results-api.totalresults.com. It answers 200 and
    its PartyID GUIDs match prod exactly, but it mints fresh VoteType GUIDs per
    election, so its names map onto nothing here. See TRAPS note 1.
    """
    url = (f"{api_base}/Election/GetElectionInfo?cid={SUBDOMAIN}"
           f"&electionID={election_id}")
    data, st, err = get_json(url, timeout=120)
    if not data:
        log("prod election info", url, st, err or "unavailable")
        return None, f"prod API unavailable ({st})"
    vt = ((data.get("response") or {}).get("voteTypes")) or {}
    log("prod election info", url, st, f"{len(vt)} vote types")
    return {k: v.get("description") for k, v in vt.items()}, "prod"


# ------------------------------------------------------------------ plumbing

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=os.path.join(here, "_raw", "AR"))
    ap.add_argument("--election-id", default=None,
                    help="skip discovery and use this UUID")
    ap.add_argument("--offline", action="store_true",
                    help="re-derive the sidecar files from the newest snapshot "
                         "already on disk; make no network requests")
    args = ap.parse_args()
    raw = os.path.abspath(args.raw_dir)
    os.makedirs(os.path.join(raw, "snapshots"), exist_ok=True)
    run_utc = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    chain = []

    def log(step, url, status, note):
        chain.append({"step": step, "url": url, "status": status, "note": note})
        print(f"  [{str(status):>4}] {step}: {note}", flush=True)

    print(f"AR_fetch.py  run={run_utc}  raw={raw}")

    if args.offline:
        snaps = sorted(d for d in os.listdir(os.path.join(raw, "snapshots")))
        if not snaps:
            sys.exit("--offline but no snapshot on disk")
        path = os.path.join(raw, "snapshots", snaps[-1], "FullDataFile.json")
        print(f"  offline: reading {path}")
        body = open(path, "rb").read()
        results_base = api_base = client_id = None
        election_id, how_eid = json.loads(body)["ElectionData"]["ElectionID"], "offline snapshot"
        target = "(offline)"
    else:
        # --- step 1: appConfig, re-read every run rather than hard-coded
        print("step 1  appConfig")
        cfg, st, err = get_json(APP_CONFIG, timeout=60)
        log("appConfig", APP_CONFIG, st, err or json.dumps(cfg))
        if not cfg:
            sys.exit("FATAL: cannot read appConfig.json; the whole chain hangs off it")
        results_base = (cfg.get("publicResultsBaseUrl") or "").rstrip("/")
        api_base = (cfg.get("totalResultsBaseUrl") or "").rstrip("/")
        if not results_base:
            sys.exit("FATAL: appConfig has no publicResultsBaseUrl")

        # --- step 2: client id (NOT the state name -- see module docstring)
        print("step 2  client config -> client id for the /results/ segment")
        ccfg, st, err = get_json(f"{api_base}/Client/GetClientConfig?cId={SUBDOMAIN}",
                                 timeout=60)
        log("client config", f"{api_base}/Client/GetClientConfig?cId={SUBDOMAIN}", st,
            err or f"clientStateId={ccfg.get('clientStateId')!r} "
                   f"totalResultsClientId={ccfg.get('totalResultsClientId')!r} "
                   f"isCountyClient={ccfg.get('isCountyClient')!r}")
        client_id = resolve_client_id(ccfg)
        if client_id:
            how_cid = "live client config"
        else:
            client_id, how_cid = RECORDED_CLIENT_ID, "RECORDED FALLBACK (prod API down)"
            print(f"  !! client id unresolved from the API; using recorded {client_id!r}")
        print(f"        client id = {client_id!r}  ({how_cid})")

        # --- step 3: election id, read not guessed
        print("step 3  election id")
        if args.election_id:
            election_id, how_eid = args.election_id, "--election-id"
        else:
            election_id, how_eid = election_id_from_prod(api_base, log)
            if not election_id:
                print(f"        prod route failed: {how_eid}; trying Internet Archive CDX")
                election_id, how_eid = election_id_from_cdx(log)
            if not election_id:
                election_id = RECORDED_ELECTION_ID
                how_eid = "RECORDED FALLBACK (prod 503 and CDX unavailable)"
                print(f"  !! {how_eid}")
        print(f"        election id = {election_id}  ({how_eid})")

        # --- step 4: the export, with interpretable controls
        print("step 4  export (S3; 403 is inconclusive -- controls run on failure)")
        body, target, verdict = s3_probe(results_base, client_id, election_id, log)
        if body is None:
            print("\n" + "=" * 72)
            print("FAILED TO FETCH. Verdict:\n  " + verdict)
            print("=" * 72)
            man = {"state": "AR", "run_utc": run_utc, "ok": False,
                   "verdict": verdict, "election_id": election_id,
                   "client_id": client_id, "chain": chain}
            with open(os.path.join(raw, "AR_fetch_manifest.json"), "w") as fh:
                json.dump(man, fh, indent=2)
            return 1

    # --- step 5: content assertions
    print("step 5  content assertions")
    try:
        data = json.loads(body)
    except Exception as e:
        sys.exit(f"FATAL: export is not JSON: {e}")
    ok, problems, stats = assert_payload(data)
    for p in problems:
        print(f"  !! {p}")
    print(f"  contests={stats.get('n_contests')} counties={stats.get('n_counties')} "
          f"precincts={stats.get('n_precincts')} "
          f"ballots={stats.get('total_ballots_cast'):,} "
          f"official={stats.get('is_official')}")
    print(f"  published district totals: {stats.get('published_district_totals')}")
    if not ok:
        print("\nCONTENT ASSERTIONS FAILED -- nothing written. "
              "A 200 with a well-formed but wrong/empty body is a failure, "
              "not a result.")
        return 1
    if stats.get("election_id") and election_id and \
            str(stats["election_id"]).lower() != str(election_id).lower():
        print(f"  !! payload ElectionID {stats['election_id']} != requested {election_id}")
        return 1

    # --- snapshot, content-addressed so re-runs do not overwrite or duplicate
    sha = hashlib.sha256(body).hexdigest()
    existing = None
    for d in sorted(os.listdir(os.path.join(raw, "snapshots"))):
        if d.endswith("_" + sha[:12]):
            existing = d
            break
    if existing:
        snap_dir = os.path.join(raw, "snapshots", existing)
        print(f"step 6  snapshot unchanged (sha256 {sha[:12]}) -> reusing {existing}")
    else:
        snap_dir = os.path.join(raw, "snapshots",
                                run_utc.replace(":", "").replace("-", "") + "_" + sha[:12])
        os.makedirs(snap_dir, exist_ok=True)
        tmp = os.path.join(snap_dir, ".FullDataFile.json.part")
        with open(tmp, "wb") as fh:
            fh.write(body)
        os.replace(tmp, os.path.join(snap_dir, "FullDataFile.json"))
        print(f"step 6  snapshot written -> {snap_dir}")

    # --- published district totals, read back by AR_build.py
    totals_path = os.path.join(raw, "AR_published_district_totals.json")
    prev = None
    if os.path.exists(totals_path):
        try:
            prev = json.load(open(totals_path))
        except Exception:
            prev = None
    new_totals = {str(k): v for k, v in stats["published_district_totals"].items()}
    rec = {
        "state": "AR",
        "office": "US House",
        "_what": "Contest-level TotalVotes as published by the state's own feed, "
                 "one per congressional district. AR_build.py reads THIS file "
                 "and refuses to write the CSV unless the precinct rows sum to "
                 "these numbers exactly. Derived by AR_fetch.py; never edited "
                 "by hand, and never adjusted to make a build pass.",
        "source_url": target,
        "election_id": election_id,
        "retrieved": run_utc,
        "official": stats.get("is_official"),
        "snapshot": os.path.relpath(snap_dir, raw),
        "district_totals": new_totals,
        "total_votes": sum(new_totals.values()),
    }
    if prev and prev.get("district_totals") and prev["district_totals"] != new_totals:
        rec["previous"] = {"retrieved": prev.get("retrieved"),
                           "district_totals": prev["district_totals"],
                           "official": prev.get("official")}
        print("  !! published district totals CHANGED since the last run:")
        for k in sorted(set(new_totals) | set(prev["district_totals"])):
            a = prev["district_totals"].get(k)
            b = new_totals.get(k)
            if a != b:
                print(f"       CD{k}: {a} -> {b}")
        print("     This is expected after certification. Rebuild the CSV.")
    elif prev:
        rec["previous"] = prev.get("previous")
    with open(totals_path, "w") as fh:
        json.dump(rec, fh, indent=2, sort_keys=False)
    print(f"        wrote {os.path.relpath(totals_path, raw)}")

    # --- vote types: GUIDs + totals now, names when prod answers
    sums = vote_type_sums(data)
    names, how_names = (None, "not attempted (offline)")
    if not args.offline and api_base:
        print("step 7  prod vote-type dictionary (retried every run)")
        names, how_names = prod_vote_type_names(api_base, election_id, log)
    vt_path = os.path.join(raw, "AR_vote_types_prod.json")
    vt = {
        "state": "AR",
        "election_id": election_id,
        "retrieved": run_utc,
        "_what": "The production VoteTypeIDs in the US House contests and their "
                 "statewide sums. Recorded so AR_2026_house_precinct_bymode.csv "
                 "can be built straight from the snapshot the moment the names "
                 "are known, with no re-derivation.",
        "_why_no_sidecar_yet": (
            "The feed gives a clean per-precinct, per-candidate split across "
            "these GUIDs, but naming the buckets needs "
            "Election/GetElectionInfo on enr-results-api.totalresults.com, "
            "which was IIS 503 on every path on 2026-11-07. The AR vote-type "
            "set on this vendor is consistently {Election Day, Early Voting, "
            "Absentee, Provisional Vote}, but mapping four labels onto these "
            "three GUIDs by relative size would be a GUESS, and this "
            "collection is measurements only. So no sidecar until prod answers."),
        "_do_not_use_dev": (
            "enr-dev-results-api.totalresults.com answers 200 and its PartyID "
            "GUIDs match prod byte for byte, but it REGENERATES VoteType GUIDs "
            "per election and its AR elections are simulations with fabricated "
            "counts. Its names map onto nothing here. Not a shortcut."),
        "names_source": how_names,
        "vote_types": [
            {"vote_type_id": vid,
             "us_house_votes_statewide": n,
             "share_of_us_house_vote": round(n / sum(sums.values()), 5) if sums else None,
             "description": (names or {}).get(vid)}
            for vid, n in sorted(sums.items(), key=lambda kv: -kv[1])
        ],
        "us_house_total": sum(sums.values()),
        "sidecar_ready": bool(names) and all((names or {}).get(v) for v in sums),
    }
    with open(vt_path, "w") as fh:
        json.dump(vt, fh, indent=2)
    print(f"        wrote {os.path.relpath(vt_path, raw)} "
          f"(sidecar_ready={vt['sidecar_ready']})")

    # --- manifest
    man = {
        "state": "AR", "run_utc": run_utc, "ok": True,
        "source_url": target,
        "site": SITE,
        "results_base": results_base, "api_base": api_base,
        "client_id": client_id,
        "client_id_note": "the /results/ path segment is the CLIENT id, not the "
                          "state name; both are 'arkansas' for AR but MO's is 'stl'",
        "election_id": election_id, "election_id_source": how_eid,
        "snapshot": os.path.relpath(snap_dir, raw),
        "sha256": sha, "bytes": len(body),
        "stats": stats,
        "prod_api_up": any(c["step"].startswith("prod") and c["status"] == 200
                           for c in chain),
        "chain": chain,
    }
    with open(os.path.join(raw, "AR_fetch_manifest.json"), "w") as fh:
        json.dump(man, fh, indent=2)
    print(f"        wrote AR_fetch_manifest.json")
    print(f"\nOK. Build with:\n  python3 -I AR_build.py "
          f"{os.path.join(snap_dir, 'FullDataFile.json')!r} "
          f"AR_2026_house_precinct.csv <census_county_file> <retrieved_iso>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
