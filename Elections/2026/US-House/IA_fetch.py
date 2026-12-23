#!/usr/bin/env python3
"""Harvest Iowa's 2026 General precinct detail from electionresults.iowa.gov.

electionresults.iowa.gov is a WHITE-LABELED Clarity/Scytl deployment on the
state's own domain. The statewide site is county level only; the precinct
numbers live on 99 per-county Clarity sub-sites. Nothing versioned is
hard-coded -- every run re-reads the whole chain:

    /IA/elections.json                       -> the state EID whose Date is
        11/3/2026 and whose ElectionName says General (Recount / Runoff names
        are rejected; "take the highest id" is never used -- SCHEMA)
    /IA/{eid}/current_ver.txt                -> statewide version
    /IA/{eid}/{sver}/json/en/electionsettings.json
        -> the site's own banner ("Unofficial Results" / official) and
           settings.electiondetails.participatingcounties,
           "County|countyEID|ver|timestamp|N" -- the county EIDs come from HERE
           (and are cross-checked against the stateEID + alphabetical-rank rule
           the November 7 pass found; a disagreement is a hard failure)
    /IA/{eid}/{sver}/json/en/summary.json    -> statewide district totals
    /IA/{eid}/{sver}/json/ALL.json           -> statewide county x contest
                                                totals (A = county name)
    per county, serially:
      /IA/{County}/{ceid}/current_ver.txt    -> the county's OWN version
                                                (the list above can lag)
      /IA/{County}/{ceid}/{ver}/reports/detailxml.zip   (stored as served)
      /IA/{County}/{ceid}/{ver}/json/en/electionsettings.json  (county banner)

That is 5 + 3 x 99 = 302 requests, all through
_pipeline/probes/clarity_common.py: strictly serial, >= 1.6 s apart, 405
backed off 30 / 120 / 120 s and reported as a throttle, and a 403 aborts the
whole run (exit 3) -- never retried around. Never scan or enumerate EIDs.

Output: a NEW snapshot directory _raw/IA/snapshots/<YYYYmmddTHHMMSSZ>/
    state/{elections.json, electionsettings.json, summary.json, ALL.json}
    counties/<Slug>/{_ver.txt, detailxml.zip, electionsettings.json}
    IA_fetch_manifest.json   (eids, versions, status codes, first bytes,
                              banners, retrieval stamp)
and, only if every county succeeded, _raw/IA/LATEST -> that directory. The
November 7 pull stays where it was (_raw/IA/counties, _raw/IA/state).

Run:  python3 -I IA_fetch.py [--raw DIR]        (DIR defaults to _raw/IA)
Then: python3 -I IA_build.py _raw/IA .
"""
import datetime
import io
import json
import os
import sys
import zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "_pipeline", "probes"))
import clarity_common as cc  # noqa: E402

HOST = "https://electionresults.iowa.gov"
ELECTION_DATE = "11/3/2026"


def save(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(body)


def need_json(url, path):
    ok, status, ctype, fb, body = cc.get_json(url)
    if not ok:
        sys.exit(f"{url}: status={status} ctype={ctype!r} first_byte={fb!r}")
    save(path, body)
    return json.loads(body)


def main():
    top = os.path.join(HERE, "_raw", "IA")
    if "--raw" in sys.argv:
        top = os.path.abspath(sys.argv[sys.argv.index("--raw") + 1])
    now = datetime.datetime.now(datetime.timezone.utc)
    retrieved = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    snap = os.path.join(top, "snapshots", now.strftime("%Y%m%dT%H%M%SZ"))
    sdir = os.path.join(snap, "state")
    print(f"retrieved {retrieved}\nsnapshot {snap}")

    # 1. state EID, by date and name -- never by "highest id"
    els = need_json(f"{HOST}/IA/elections.json",
                    os.path.join(sdir, "elections.json"))
    cand = [e for e in els if (e.get("Date") or "").split()[0] == ELECTION_DATE
            and "general" in (e.get("ElectionName") or "").lower()
            and not any(w in (e.get("ElectionName") or "").lower()
                        for w in ("recount", "runoff"))
            and not e.get("County")]
    if len(cand) != 1:
        sys.exit(f"expected exactly one statewide {ELECTION_DATE} general in "
                 f"/IA/elections.json, got {cand}")
    eid = str(cand[0]["EID"])
    sver, err = cc.current_ver(f"{HOST}/IA/{eid}/current_ver.txt")
    if err:
        sys.exit(f"state current_ver.txt: {err}")
    print(f"state EID {eid} ({cand[0]['ElectionName']}), version {sver}")

    base = f"{HOST}/IA/{eid}/{sver}"
    es = need_json(f"{base}/json/en/electionsettings.json",
                   os.path.join(sdir, "electionsettings.json"))
    ed = es["settings"]["electiondetails"]
    if ed.get("electiondate") != ELECTION_DATE:
        sys.exit(f"state electionsettings date {ed.get('electiondate')!r}")
    official, banner = cc.header_status(es)
    print(f"state banner {banner!r} -> official={official}")
    need_json(f"{base}/json/en/summary.json",
              os.path.join(sdir, "summary.json"))
    need_json(f"{base}/json/ALL.json", os.path.join(sdir, "ALL.json"))

    pcs = ed["participatingcounties"]
    if len(pcs) != 99:
        sys.exit(f"participatingcounties lists {len(pcs)}, expected 99")
    names = sorted(p.split("|")[0] for p in pcs)
    man = {"retrieved": retrieved, "host": HOST, "state_eid": eid,
           "state_ver": sver, "state_banner": banner,
           "state_official": official, "counties": []}
    failures = []
    for p in pcs:
        slug, ceid, listed_ver, listed_ts = p.split("|")[:4]
        rank = names.index(slug) + 1
        name = slug.replace("_", " ")
        if int(ceid) != int(eid) + rank:
            sys.exit(f"{name}: participatingcounties says EID {ceid} but the "
                     f"stateEID+rank rule says {int(eid) + rank}. Stop and "
                     f"look before trusting either.")
        rec = {"county": name, "slug": slug, "eid": ceid,
               "ver_in_state_list": listed_ver, "state_list_ts": listed_ts}
        ver, err = cc.current_ver(f"{HOST}/IA/{slug}/{ceid}/current_ver.txt")
        if err:
            failures.append(f"{name}: current_ver {err}")
            rec["error"] = err
            man["counties"].append(rec)
            continue
        rec["ver"] = ver
        cdir = os.path.join(snap, "counties", slug)
        save(os.path.join(cdir, "_ver.txt"), (ver + "\n").encode())
        url = f"{HOST}/IA/{slug}/{ceid}/{ver}/reports/detailxml.zip"
        status, ctype, body = cc.get(url)
        rec.update(detail_url=url, detail_status=status,
                   detail_bytes=len(body), detail_first_bytes=body[:2].hex())
        if status != 200 or body[:2] != b"PK":
            failures.append(f"{name}: detailxml.zip {status} {ctype!r} "
                            f"first={body[:2]!r}")
            man["counties"].append(rec)
            continue
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            xml = z.read(z.namelist()[0])
        root = ET.fromstring(xml)
        region = (root.findtext("Region") or "").strip()
        rec["region"], rec["timestamp"] = region, root.findtext("Timestamp")
        if region != name:
            failures.append(f"{name}: detail.xml Region is {region!r}")
        save(os.path.join(cdir, "detailxml.zip"), body)
        ok, status, ctype, fb, body = cc.get_json(
            f"{HOST}/IA/{slug}/{ceid}/{ver}/json/en/electionsettings.json")
        if ok:
            save(os.path.join(cdir, "electionsettings.json"), body)
            rec["official"], rec["banner"] = cc.header_status(body)
        else:
            rec["official"], rec["banner"] = None, f"{status} fb={fb!r}"
        man["counties"].append(rec)
        print(f"  {name:16s} eid={ceid} ver={ver} xml={rec['detail_bytes']} "
              f"banner={rec['banner']!r}", flush=True)

    man["request_log"] = cc.LOG
    with open(os.path.join(snap, "IA_fetch_manifest.json"), "w") as fh:
        json.dump(man, fh, indent=1)
    if failures:
        print(f"\n{len(failures)} FAILURE(S); LATEST not moved:")
        for f in failures:
            print("  !", f)
        return 1
    with open(os.path.join(top, "LATEST"), "w") as fh:
        fh.write(os.path.relpath(snap, top) + "\n")
    banners = {}
    for r in man["counties"]:
        banners[r["banner"]] = banners.get(r["banner"], 0) + 1
    print(f"\n99/99 counties ok; county banners {banners}; LATEST -> "
          f"{os.path.relpath(snap, top)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (cc.ClarityBlocked, cc.ClarityThrottled) as e:
        cc.die_blocked(e, "IA")
