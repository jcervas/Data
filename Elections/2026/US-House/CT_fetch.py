#!/usr/bin/env python3
"""CT 2026 US House: fetch the SOTS ENR (EMS) data layer and Report-tab exports.

Usage (from US-House/):  python3 -I CT_fetch.py [--raw _raw/CT]

Writes a new snapshot directory _raw/CT/<UTC stamp>/ (earlier snapshots are
never touched) and points _raw/CT/latest.txt at it.  Then run CT_build.py.

Resolution chain, re-derived every run (nothing hard-coded but the host):
  ng-app/data/Elections.json                -> the election whose Name is the
                                               November 2026 State Election (id 108)
  ng-app/data/election/<id>/Version.json    -> data version (it moves: 52930 on
                                               11/07, 56968-56972 on 11/26)
  ng-app/data/election/<id>/<ver>/*.json    -> 12 data-layer feeds (town level)
  Default.aspx  (session cookie)
  POST Default.aspx/GetDownloadValues       -> stages a report (all towns, all
  GET  Default.aspx                            polling places, Congressional 1-5,
                                               csv); the GET returns the file
Version.json is read again at the end; if it moved during the pull the
snapshot is mixed and the script exits non-zero (re-run it).

The statewide report identifies a polling place by NAME only.  For names
shared by two or more polling places in one town (55 groups / 119 places on
11/07) each polling place is requested on its own and the group sum is
verified against the statewide report.  The report generator is NOT
concurrency-safe (SCHEMA.md): under parallel load it returned header-only CSVs
for 337 of 774 requests.  So every request here is serial, at least 1 s apart,
and each body must start with the CSV header AND carry US House rows, or it
is retried (a header-only body is a failure, never zero).

Provenance (status code, bytes, first bytes, row count per request) goes to
manifest.json and fetch_log.txt in the snapshot.
"""
import argparse, collections, csv, datetime as dt, hashlib, http.cookiejar, io, json, os, sys, time
import urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import CT_build  # noqa: E402  (collision_groups, house_rows)

HOST = "https://ctemspublic.tgstg.net/"
ELECTION_NAME_KEY = "November 2026 State Election"
FEEDS = ["Lookupdata", "stateVotes_Electiondata", "election_Electiondata",
         "voterTurnout_Electiondata", "townVotes_Electiondata", "townStatus_Electiondata",
         "reports_Electiondata", "districts_Electiondata", "officePrecincts_Electiondata",
         "ballotQuestion_Electiondata", "candidateGrouping_Electiondata"]
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
op.addheaders = [("User-Agent", UA), ("Referer", HOST)]
LOG = []
_last = [0.0]


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def req(url, data=None, headers=None, timeout=180):
    wait = 1.1 - (time.time() - _last[0])
    if wait > 0: time.sleep(wait)
    r = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with op.open(r, timeout=timeout) as resp:
            body = resp.read(); code = resp.status; ct = resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        body = e.read(); code = e.code; ct = e.headers.get("Content-Type", "")
    _last[0] = time.time()
    line = f"{now()} {'POST' if data else 'GET '} {code} {len(body):>8}B {ct[:30]:<30} {body[:12]!r} {url}"
    print(line, flush=True); LOG.append(line)
    if code in (403, 429) or b"captcha" in body[:4000].lower():
        raise SystemExit(f"BLOCKED ({code}) at {url}; not working around it")
    return code, body


def get_json(url):
    code, body = req(url)
    if code != 200 or body.lstrip()[:1] not in (b"{", b"["):
        raise SystemExit(f"bad JSON response {code} from {url}: {body[:80]!r}")
    return body, json.loads(body.decode("utf-8-sig"))


def report(eid, ename, towns, pps):
    payload = json.dumps({"townID": "".join(t + "(" for t in towns), "fileType": "csv",
                          "Congressional": "1(2(3(4(5(", "Senatorial": "", "Assembly": "",
                          "Probational": "", "pollingplaces": "".join(p + "(" for p in pps),
                          "stateOffice": "", "electionID": eid, "electionName": ename}).encode()
    code, _ = req(HOST + "Default.aspx/GetDownloadValues", data=payload,
                  headers={"Content-Type": "application/json; charset=utf-8"})
    if code != 200: raise IOError(f"stage {code}")
    code, body = req(HOST + "Default.aspx")
    if code != 200 or not body.lstrip(b"\xef\xbb\xbf").startswith(b"Candidate Name"):
        raise IOError(f"report not CSV ({code}) {body[:40]!r}")
    return body


def house_count(body):
    txt = body.decode("utf-8-sig")
    return sum(1 for r in csv.DictReader(io.StringIO(txt)) if r["Office Name"].startswith(CT_build.HOUSE))


def report_retry(eid, ename, towns, pps, min_rows, tries=5):
    for a in range(tries):
        try:
            body = report(eid, ename, towns, pps)
            n = house_count(body)
            if n >= min_rows:
                return body, n
            print(f"   header-only / short report ({n} House rows); retry", flush=True)
        except IOError as e:
            print(f"   {e}; retry", flush=True)
        time.sleep(3 + 3 * a)
    raise SystemExit(f"report for towns={towns[:3]} pps={pps[:3]} failed {tries} times")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "CT"))
    a = ap.parse_args()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(a.raw, stamp)
    os.makedirs(os.path.join(snap, "pollingplace"))
    started = now()

    eb, elections = get_json(HOST + "ng-app/data/Elections.json")
    hits = [e for e in elections if ELECTION_NAME_KEY in e["Name"]]
    if len(hits) != 1: raise SystemExit(f"election not resolved: {hits}")
    eid, ename = hits[0]["ID"], hits[0]["Name"]
    open(os.path.join(snap, "Elections.json"), "wb").write(eb)
    vb, ver = get_json(HOST + f"ng-app/data/election/{eid}/Version.json")
    version = int(ver["Version"])
    open(os.path.join(snap, "Version.json"), "wb").write(vb)
    dpath = HOST + f"ng-app/data/election/{eid}/{version}/"
    feeds = {}
    for f in FEEDS:
        b, j = get_json(dpath + f + ".json")
        open(os.path.join(snap, f + ".json"), "wb").write(b)
        feeds[f] = j
    lk = feeds["Lookupdata"]
    towns = sorted(lk["townIds"], key=int)
    pps = sorted({str(p) for ids in lk["townPollingPlaces"].values() for p in ids}, key=int)
    ts = collections.Counter(v["TS"] for v in feeds["townStatus_Electiondata"].values())
    print(f"election {eid} {ename!r} version {version}: {len(towns)} towns, {len(pps)} polling places; town status {dict(ts)}")

    req(HOST)                                   # session cookie
    body, n = report_retry(eid, ename, towns, pps, min_rows=2000)
    open(os.path.join(snap, CT_build.REPORT), "wb").write(body)
    print(f"statewide report: {len(body)} bytes, {n} US House rows")

    multis, pt = CT_build.collision_groups(snap)
    need = sorted({p for v in multis.values() for p in v}, key=int)
    print(f"{len(multis)} name-collision groups, {len(need)} polling places to fetch one by one")
    bulk = CT_build.bulk_counter(snap)
    per = {}
    for i, p in enumerate(need, 1):
        b, n = report_retry(eid, ename, [pt[p]], [p], min_rows=0)
        per[p] = n
        open(os.path.join(snap, "pollingplace", p + ".csv"), "wb").write(b)
        print(f"  [{i}/{len(need)}] pp {p}: {n} House rows", flush=True)
    # verify each group against the statewide report; refetch a group that is off
    for rnd in range(3):
        off = []
        for k, ids in multis.items():
            s = collections.Counter()
            for p in ids:
                for r in CT_build.house_rows(os.path.join(snap, "pollingplace", p + ".csv")):
                    s[(r["Town Name"], r["Local District"], r["Candidate Name"], r["Party Name"])] += int(r["Vote Totals"])
            want = collections.Counter({x: v for x, v in bulk.items() if x[0] == k[0] and x[1] == k[1]})
            if +s != +want: off.append(k)
        print(f"group check round {rnd + 1}: {len(off)} of {len(multis)} groups off")
        if not off: break
        for k in off:
            for p in multis[k]:
                b, n = report_retry(eid, ename, [pt[p]], [p], min_rows=0)
                open(os.path.join(snap, "pollingplace", p + ".csv"), "wb").write(b)
    else:
        raise SystemExit(f"collision groups unresolved: {off}")

    # The data version is bumped often (56968 -> 56972 -> 56974 within hours on
    # 11/26) and a pull takes ~15 min, so a moved version is normal.  It is
    # accepted only if the US House content of the town- and state-level feeds
    # at the new version is identical to what this snapshot holds; otherwise the
    # snapshot is mixed and the run fails (re-run it).
    vb2, ver2 = get_json(HOST + f"ng-app/data/election/{eid}/Version.json")
    version_end = int(ver2["Version"])
    if version_end != version:
        house = {e2 for e in lk["officeList"] for e2, o in e.items()
                 if o["NM"].startswith("Representative in Congress ")}
        for f in ("stateVotes_Electiondata", "townVotes_Electiondata"):
            _, j2 = get_json(HOST + f"ng-app/data/election/{eid}/{version_end}/{f}.json")
            j1 = feeds[f]
            if f.startswith("state"):
                a1 = {k: v for k, v in j1.items() if k in house}; a2 = {k: v for k, v in j2.items() if k in house}
            else:
                a1 = {t: {k: v for k, v in o.items() if k in house} for t, o in j1.items()}
                a2 = {t: {k: v for k, v in o.items() if k in house} for t, o in j2.items()}
            if a1 != a2:
                raise SystemExit(f"data version moved {version} -> {version_end} AND US House numbers in {f} changed; re-run")
        print(f"data version moved {version} -> {version_end} during the pull; US House feeds identical, accepted")

    man = {"state": "CT", "retrieved": started, "finished": now(), "host": HOST,
           "election_id": eid, "election_name": ename, "version": version, "version_end": version_end,
           "data_path": dpath, "town_status": dict(ts),
           "official": all("Unofficial" not in t for t in ts) and bool(ts),
           "reports_feed": feeds["reports_Electiondata"],
           "election_feed": feeds["election_Electiondata"],
           "statewide_report_house_rows": house_count(body),
           "pollingplace_requests": len(need),
           "sha256": {f: hashlib.sha256(open(os.path.join(snap, f), "rb").read()).hexdigest()
                      for f in sorted(os.listdir(snap)) if f.endswith((".json", ".csv"))}}
    json.dump(man, open(os.path.join(snap, "manifest.json"), "w"), indent=2)
    open(os.path.join(snap, "fetch_log.txt"), "w").write("\n".join(LOG) + "\n")
    open(os.path.join(a.raw, "latest.txt"), "w").write(stamp + "\n")
    print(f"snapshot {snap}  (latest.txt -> {stamp})")
    print("next: python3 -I CT_build.py && python3 -I validate.py CT")


if __name__ == "__main__":
    main()
