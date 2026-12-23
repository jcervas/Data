#!/usr/bin/env python3
"""Fetch Missouri 2026 general precinct results from Tally ENR (KNOWiNK).

    python3 -I MO_fetch.py            # snapshot -> _raw/MO/snapshots/<UTC>/

Missouri has NO statewide precinct source. See _status/MO.json. Two Tally
clients exist:

    stl = St. Louis County Board of Elections, county FIPS 29189,
          isCountyClient true, showPrecincts TRUE.
    mo  = the SoS's statewide PILOT ("This is a pilot displaying participating
          counties. Full results: sos.mo.gov/elections/results"), ownerFips 29,
          isCountyClient false, showPrecincts FALSE. Launched after Nov 7;
          its export is public (32 MB on 11/17).

Each run, serially (>= 1.5 s between requests):
  for each client: Client/GetClientConfig?cId=  -> the /results/ path segment
                   Election/GetElectionList?cid= -> the 2026-11-03 election UUID
                                                    (READ, never guessed)
                   Election/GetElectionInfo      -> isOfficial, lastUpdated,
                                                    versionID, voteTypes
                   {results}/results/<client>/<uuid>/FullDataFile.json
and writes ElectionInfo_<client>.json, FullDataFile_<client>.json and
_fetch_log.tsv (url, status, bytes, first byte) into a new snapshot directory,
plus _raw/MO/LATEST naming it. Earlier snapshots and the Nov 7 flat file
(MO_stl_tally_FullDataFile_a3c1db39.json) are never touched.

TRAP: the bulk-export path segment is the CLIENT id, not the state name
(/results/missouri/... is S3 403). An S3 403 is returned for a nonexistent key
as well as a private one, so a 403 here does NOT prove absence.

TRAP: never take counts or vote-type names from enr-dev-results-api; dev
regenerates vote-type GUIDs per election and serves simulated counts. The prod
API was IIS 503 on Nov 7 (the stl GUID was then recovered from an Internet
Archive CDX capture); it answers again as of 2026-11-26. If prod is down, the
stl fallback GUID below is used and the run says so; the mo client is skipped.

enr.sos.mo.gov / sos.mo.gov sit behind a Cloudflare WAF that blocks scripted
clients. This script never contacts them.
"""
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "MO")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PUBLIC_FILES = "https://results.tally-enr.com"
PROD_API = "https://enr-results-api.totalresults.com"
DATE = "2026-11-03"
PAUSE = 1.5

# Last resort only (prod API down). Recovered 2026-11-07 from Internet Archive
# CDX; confirmed by prod GetElectionList?cid=stl on 2026-11-26.
STL_FALLBACK_GUID = "a3c1db39-6def-4ac8-b9bd-b33592113c8a"

LOG = []
_last = [0.0]


def get(url, timeout=300):
    wait = PAUSE - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, ct, body = r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        code, ct, body = e.code, e.headers.get("Content-Type", ""), b""
    except (urllib.error.URLError, OSError) as e:
        code, ct, body = None, type(e).__name__, b""
    _last[0] = time.time()
    first = body[:1].decode("latin-1") if body else ""
    LOG.append((url, code, ct, len(body), repr(first)))
    print(f"  [{code}] {len(body):>10,} first={first!r} {url}", flush=True)
    return code, ct, body


def get_json(url):
    code, ct, body = get(url)
    if code != 200 or body[:1] not in (b"{", b"["):
        return None, code
    return json.loads(body), code


def election_for(client):
    lst, code = get_json(f"{PROD_API}/Election/GetElectionList?cid={client}")
    if not isinstance(lst, list):
        return None, f"prod election list HTTP {code}"
    hits = [e for e in lst if str(e.get("electionDate", "")).startswith(DATE)
            and "SIM " not in str(e.get("electionName", ""))
            and "LT-" not in str(e.get("electionName", ""))]
    if len(hits) != 1:
        return None, f"{len(hits)} {DATE} elections listed for {client}: {hits}"
    return str(hits[0]["electionID"]), f"prod: {hits[0].get('electionName')!r}"


def main():
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(RAW, "snapshots", stamp)
    os.makedirs(snap, exist_ok=False)
    print(f"MO fetch -> {snap}")
    meta = {"retrieved": stamp[:4] + "-" + stamp[4:6] + "-" + stamp[6:8] + "T"
            + stamp[9:11] + ":" + stamp[11:13] + ":" + stamp[13:15] + "Z",
            "clients": {}}
    for client in ("stl", "mo"):
        print(f"\nclient {client}")
        cfg, code = get_json(f"{PROD_API}/Client/GetClientConfig?cId={client}")
        if cfg:
            seg = cfg.get("totalResultsClientId") or (
                cfg.get("clientCountyId") if cfg.get("isCountyClient") else cfg.get("clientStateId"))
            print(f"  config: totalResultsClientId={cfg.get('totalResultsClientId')!r} "
                  f"isCountyClient={cfg.get('isCountyClient')} showPrecincts={cfg.get('showPrecincts')}")
        else:
            seg = client
            print(f"  config unavailable (HTTP {code}); using path segment {client!r}")
        eid, how = election_for(client)
        if not eid:
            if client == "stl":
                eid, how = STL_FALLBACK_GUID, f"FALLBACK archived GUID ({how})"
            else:
                print(f"  skipping {client}: {how}")
                meta["clients"][client] = {"skipped": how}
                continue
        print(f"  election {eid} ({how})")
        info, code = get_json(f"{PROD_API}/Election/GetElectionInfo?cid={client}&electionID={eid}")
        if info:
            json.dump(info, open(os.path.join(snap, f"ElectionInfo_{client}.json"), "w"))
        url = f"{PUBLIC_FILES}/results/{seg}/{eid}/FullDataFile.json"
        code, ct, body = get(url)
        if code != 200 or body[:1] != b"{":
            sys.exit(f"FATAL: {url} -> {code} {ct}, first byte {body[:1]!r}")
        d = json.loads(body)
        if not d.get("ContestData"):
            sys.exit(f"FATAL: {url} has empty ContestData (a failure, not zero)")
        ed = d.get("ElectionData") or {}
        if str(ed.get("ElectionID")) != eid:
            sys.exit(f"FATAL: {url} carries ElectionID {ed.get('ElectionID')}, wanted {eid}")
        path = os.path.join(snap, f"FullDataFile_{client}.json")
        open(path, "wb").write(body)
        meta["clients"][client] = {
            "path_segment": seg, "election_id": eid, "election_id_source": how,
            "url": url, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
            "IsOfficial_export": ed.get("IsOfficial"),
            "isOfficial_api": (info or {}).get("isOfficial"),
            "lastUpdated_api": (info or {}).get("lastUpdated"),
            "versionID_api": (info or {}).get("versionID"),
            "message_api": (info or {}).get("message"),
            "n_contests": len(d["ContestData"]),
            "show_precincts_config": (cfg or {}).get("showPrecincts"),
        }
        print(f"  ok: {len(d['ContestData'])} contests, IsOfficial={ed.get('IsOfficial')}, "
              f"lastUpdated={(info or {}).get('lastUpdated')}")
    with open(os.path.join(snap, "_fetch_log.tsv"), "w") as fh:
        fh.write("url\tstatus\tcontent_type\tbytes\tfirst_byte\n")
        for r in LOG:
            fh.write("\t".join(str(x) for x in r) + "\n")
    json.dump(meta, open(os.path.join(snap, "_meta.json"), "w"), indent=1)
    open(os.path.join(RAW, "LATEST"), "w").write(os.path.join("snapshots", stamp) + "\n")
    print(f"\nOK {snap}")


if __name__ == "__main__":
    main()
