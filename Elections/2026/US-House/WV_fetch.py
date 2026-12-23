#!/usr/bin/env python3
"""Re-pull West Virginia's precinct-level US House results into _raw/WV/.

WV's SoS runs a statewide Clarity/Scytl site that is COUNTY level only.
Precinct detail lives on 55 per-county Clarity sub-sites, and only in the JSON
layer -- every reports/detail*.zip there 404s:

    /WV/{County}/{ceid}/{ver}/json/ALL.json        one element per precinct
    /WV/{County}/{ceid}/{ver}/json/en/summary.json contest key -> CH / P / V

Chain, re-read every run (nothing versioned is hard-coded):

    https://sos.wv.gov/elections  -> the Clarity link in its navigation
        -> statewide EID (127496 for the 2026 General when this was written)
    /WV/{eid}/current_ver.txt
    /WV/{eid}/{sver}/json/en/electionsettings.json
        -> banner (pagesettings.web.header, "Unofficial Results" until the
           state canvass) and participatingcounties "County|ceid|ver|ts|N"
    /WV/{eid}/{sver}/json/en/summary.json  statewide district totals
    /WV/{eid}/{sver}/json/ALL.json         statewide county x contest totals
    per county: current_ver.txt (authoritative), json/ALL.json,
                json/en/summary.json

If sos.wv.gov cannot be read, the script falls back to KNOWN_EID (127496, the
id the November 7 pass recorded) and says so; either way the id is verified
against its own electionsettings (date 11/3/2026, no Recount/Runoff name)
before anything else is fetched. Election ids are NEVER scanned.

The November 7 version of this script used an 8-thread pool. That is gone:
every Clarity request goes through _pipeline/probes/clarity_common.py --
strictly serial, >= 1.6 s apart, 405 backed off 30 / 120 / 120 s as a
throttle, and a 403 aborts the run with exit code 3, never retried around.
About 170 requests, ~5 minutes.

Writes a NEW snapshot _raw/WV/snapshots/<YYYYmmddTHHMMSSZ>/:
    state/{electionsettings,summary,ALL}.json
    counties/<County>.{ALL,summary}.json
    WV_fetch_manifest.json   (eids, versions, status codes, first bytes,
                              banner, retrieval stamp)
and, only if all 55 counties succeeded, _raw/WV/LATEST -> that snapshot.
The November 7 pull stays in _raw/WV/clarity_counties/.

Run:  python3 -I WV_fetch.py [--raw DIR]        (DIR defaults to _raw/WV)
Then: python3 -I WV_build.py _raw/WV WV_2026_house_precinct.csv
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "_pipeline", "probes"))
import clarity_common as cc  # noqa: E402

CLARITY = "https://results.enr.clarityelections.com"
SOS_PAGE = "https://sos.wv.gov/elections"
KNOWN_EID = "127496"
ELECTION_DATE = "11/3/2026"
N_COUNTIES = 55


def save(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(body)


def sos_eids():
    """Clarity WV election ids linked from the SoS elections page, or []."""
    time.sleep(1.0)
    try:
        req = urllib.request.Request(SOS_PAGE, headers={"User-Agent": cc.UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            status, body = r.status, r.read()
    except Exception as e:          # noqa: BLE001 - reported, then fallback
        print(f"  {SOS_PAGE}: {repr(e)[:120]} -> falling back to KNOWN_EID")
        return []
    ids = sorted(set(re.findall(rb"clarityelections\.com/WV/(\d+)", body)),
                 key=int)
    print(f"  {SOS_PAGE}: {status}, {len(body)} bytes, Clarity ids "
          f"{[i.decode() for i in ids]}")
    return [i.decode() for i in ids]


def verify(eid):
    """(sver, settings) if eid is the 11/3/2026 general, else (None, why)."""
    sver, err = cc.current_ver(f"{CLARITY}/WV/{eid}/current_ver.txt")
    if err:
        return None, f"current_ver {err}"
    ok, st, ct, fb, body = cc.get_json(
        f"{CLARITY}/WV/{eid}/{sver}/json/en/electionsettings.json")
    if not ok:
        return None, f"electionsettings {st} fb={fb!r}"
    es = json.loads(body)
    ed = es["settings"]["electiondetails"]
    name = ed.get("internalname") or ""
    if ed.get("electiondate") != ELECTION_DATE or re.search(
            r"recount|runoff|primary", name, re.I):
        return None, f"{name!r} dated {ed.get('electiondate')!r}"
    return (sver, es, body), None


def main():
    top = os.path.join(HERE, "_raw", "WV")
    if "--raw" in sys.argv:
        top = os.path.abspath(sys.argv[sys.argv.index("--raw") + 1])
    now = datetime.datetime.now(datetime.timezone.utc)
    retrieved = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    snap = os.path.join(top, "snapshots", now.strftime("%Y%m%dT%H%M%SZ"))
    print(f"retrieved {retrieved}\nsnapshot {snap}")

    linked = sos_eids()
    cands = linked or [KNOWN_EID]
    # Newest first, but each one is VERIFIED; a recount/runoff id is rejected
    # by name, so "highest" never decides on its own.
    picked, rejected = None, []
    for eid in sorted(cands, key=int, reverse=True)[:4]:
        got, why = verify(eid)
        if got:
            picked = (eid,) + got
            break
        rejected.append((eid, why))
    if not picked:
        sys.exit(f"no verified 11/3/2026 general among {cands}: {rejected}")
    eid, sver, es, es_body = picked
    source_of_eid = "sos.wv.gov link" if linked else "KNOWN_EID fallback"
    official, banner = cc.header_status(es)
    print(f"statewide EID {eid} ({source_of_eid}), ver {sver}, banner "
          f"{banner!r} -> official={official}; rejected {rejected}")
    save(os.path.join(snap, "state", "electionsettings.json"), es_body)
    for name, path in (("summary.json", "json/en/summary.json"),
                       ("ALL.json", "json/ALL.json")):
        ok, st, ct, fb, body = cc.get_json(f"{CLARITY}/WV/{eid}/{sver}/{path}")
        if not ok:
            sys.exit(f"statewide {path}: {st} {ct!r} fb={fb!r}")
        save(os.path.join(snap, "state", name), body)

    pcs = es["settings"]["electiondetails"]["participatingcounties"]
    if len(pcs) != N_COUNTIES:
        sys.exit(f"participatingcounties lists {len(pcs)}, expected 55")
    man = {"retrieved": retrieved, "state_eid": eid, "state_ver": sver,
           "eid_source": source_of_eid, "site_banner": banner,
           "site_official": official, "counties": []}
    failures = []
    for i, p in enumerate(pcs, 1):
        slug, ceid, listed_ver, listed_ts = p.split("|")[:4]
        rec = {"county": slug, "eid": ceid, "ver_in_state_list": listed_ver,
               "state_list_ts": listed_ts}
        ver, err = cc.current_ver(f"{CLARITY}/WV/{slug}/{ceid}/current_ver.txt")
        if err:
            failures.append(f"{slug}: current_ver {err}")
            rec["error"] = err
            man["counties"].append(rec)
            continue
        rec["ver"] = ver
        for label, path in (("ALL", "json/ALL.json"),
                            ("summary", "json/en/summary.json")):
            url = f"{CLARITY}/WV/{slug}/{ceid}/{ver}/{path}"
            ok, st, ct, fb, body = cc.get_json(url)
            rec[f"{label}_url"], rec[f"{label}_status"] = url, st
            rec[f"{label}_first_byte"], rec[f"{label}_bytes"] = fb, len(body)
            if ok:
                save(os.path.join(snap, "counties", f"{slug}.{label}.json"),
                     body)
            else:
                failures.append(f"{slug} {label}: {st} {ct!r} fb={fb!r}")
        man["counties"].append(rec)
        print(f"[{i:2d}/55] {slug:12s} ver={ver} ALL={rec['ALL_bytes']} "
              f"summary={rec['summary_bytes']}", flush=True)

    man["request_log"] = cc.LOG
    with open(os.path.join(snap, "WV_fetch_manifest.json"), "w") as fh:
        json.dump(man, fh, indent=1)
    if failures:
        print(f"\n{len(failures)} FAILURE(S); LATEST not moved:")
        for f in failures:
            print("  !", f)
        return 1
    with open(os.path.join(top, "LATEST"), "w") as fh:
        fh.write(os.path.relpath(snap, top) + "\n")
    print(f"\n55/55 counties ok; LATEST -> {os.path.relpath(snap, top)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (cc.ClarityBlocked, cc.ClarityThrottled) as e:
        cc.die_blocked(e, "WV")
