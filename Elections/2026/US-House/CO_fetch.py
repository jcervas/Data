#!/usr/bin/env python3
"""Re-pull Colorado's precinct-level US House results into _raw/CO/.

Colorado's statewide ENR (Clarity/Scytl) roll-up is COUNTY-level only -- its
reports/detailxml.zip has no <Precinct> elements. Precinct detail lives on the
64 per-county Clarity sub-sites, at

    /CO/{County_slug}/{eid}/{current_ver}/json/ALL.json

joined to that county's json/en/summary.json for contest names, choices and
parties. This script walks all 64 and saves ALL.json, summary.json and vt.json,
plus the statewide detail.xml (county-level, used only to derive the published
district totals that CO_build.py asserts against).

NOTHING VERSIONED IS HARD-CODED. The chain is re-read on every run:

    coloradosos.gov/pubs/elections/resultsData.html   (the SoS's own
        "See the results" link)
      -> Clarity election id        (127407 for the 2026 General, today)
      -> /CO/{eid}/current_ver.txt  (statewide version)
      -> .../json/en/electionsettings.json
           settings.electiondetails.participatingcounties
             -> per-county "Name|eid|ver|timestamp|x"
      -> /CO/{County}/{eid}/current_ver.txt  (authoritative per-county version;
             the version in participatingcounties can lag)

County versions WILL bump at the Nov 25 canvass and the Nov 27 ENR upload
deadline (SoS Rule 11.9.7), which is exactly why they are re-read.

The only hard-coded strings are the SoS page URL above and the Clarity host.
If the SoS ever stops printing a Clarity link there, the script says so and
exits rather than guessing an election id.

TWO CORRECTNESS RULES THIS SCRIPT ENCODES -- a naive re-run gets both wrong:

 1. SNIFF THE FIRST BODY BYTE. Clarity serves its "404 The requested page was
    not found" HTML page with HTTP *200* and Content-Type *application/json*.
    Neither the status code nor the content type can be trusted. A body whose
    first non-space byte is not '{' or '[' is recorded as a failure for that
    county and reported at the end -- never silently skipped.
 2. FETCH SERIALLY. A batched/parallel curl loop over these URLs reused
    connections and crossed responses: it reported "200 application/json
    139865" for a body that was in fact the 2,616-byte 404 page. One request
    at a time, with the status code and first byte logged per county.

Writes _raw/CO/all_json/<County>.{ALL,summary,vt}.json,
       _raw/CO/CO_fetch_manifest.json      (versions, status codes, first bytes,
                                             and the retrieval timestamp that
                                             CO_build.py stamps into the CSV)
       _raw/CO/CO_published_district_totals.csv   (reconciliation targets)
       _raw/CO/clarity_state/detail.xml
       _raw/CO/clarity_<County>/detail.xml        (only the counties that have
                                             generated a detail report; it is
                                             the sole source of per-precinct
                                             undervotes/overvotes)
       _raw/CO/national_county2020.txt      (Census county FIPS, authoritative)

SNAPSHOTS (November 26, 2026). Each run writes a NEW directory
_raw/CO/snapshots/<YYYYmmddTHHMMSSZ>/ with the layout above and, only when the
whole walk succeeded, points _raw/CO/LATEST at it. Earlier snapshots are never
overwritten; the November 7 pull is the flat layout directly under _raw/CO/.

CLARITY POLITENESS. Every Clarity request goes through
_pipeline/probes/clarity_common.py: strictly serial, >= 1.6 s apart, 405 is
backed off (30 s / 120 s / 120 s) and treated as a throttle, and a 403 aborts
the whole run with exit code 3 -- it is never retried or worked around. Never
scan or enumerate election ids; they come from the SoS page and
participatingcounties only.

The manifest also records the statewide site's own results banner
(electionsettings.json 'header', e.g. "Unofficial Results"), which is what
--official in status_update.py should follow.

Run:  python3 -I CO_fetch.py [--raw DIR]      (DIR defaults to _raw/CO)
"""
import datetime
import gzip
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "_pipeline", "probes"))
import clarity_common as cc  # noqa: E402
SOS_PAGE = "https://www.coloradosos.gov/pubs/elections/resultsData.html"
CLARITY = "https://results.enr.clarityelections.com"
FIPS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
            "national_county2020.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CD = re.compile(r"^Representative to the 1\d\dth United States Congress"
                r" - District (\d+)$")


def get(url, timeout=90):
    """Serial GET. Clarity URLs go through clarity_common (rate limit, 405
    backoff, 403 abort); anything else is a plain GET with a 1 s pause.
    Returns (status, content_type, body). Transparently gunzips."""
    if "clarityelections.com" in url:
        return cc.get(url, timeout)
    time.sleep(1.0)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body, status = r.read(), r.status
            ctype = r.headers.get("Content-Type", "")
            if r.headers.get("Content-Encoding") == "gzip" \
                    or body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), b""
    except Exception as e:                      # noqa: BLE001 - reported below
        return None, repr(e)[:120], b""
    return status, ctype, body


def first_byte(body):
    s = body.lstrip()
    return s[:1].decode("latin-1") if s else ""


def get_json(url):
    """GET + the first-byte sniff. Returns (ok, status, ctype, fb, body)."""
    status, ctype, body = get(url)
    fb = first_byte(body)
    return (status == 200 and fb in "{["), status, ctype, fb, body


def discover_election_id():
    """Read the Clarity election id off the SoS's own results page."""
    status, ctype, body = get(SOS_PAGE)
    if status != 200 or not body:
        sys.exit(f"could not read {SOS_PAGE}: status={status} ctype={ctype!r}")
    html = body.decode("utf-8", "replace")
    ids = re.findall(r"results\.enr\.clarityelections\.com/CO/(\d+)", html)
    if not ids:
        sys.exit(f"no Clarity election id linked from {SOS_PAGE}. The SoS may "
                 f"have moved its results link; find the new one and re-point "
                 f"this script rather than guessing an id.")
    eid = sorted(set(ids), key=int)[-1]
    if len(set(ids)) > 1:
        print(f"  note: page links ids {sorted(set(ids))}; using {eid}")
    return eid


def current_ver(path_prefix):
    status, ctype, body = get(f"{CLARITY}/{path_prefix}/current_ver.txt", 45)
    txt = body.decode("latin-1", "replace").strip()
    if status != 200 or not txt.isdigit():
        return None, f"{status} {ctype!r} {txt[:40]!r}"
    return txt, None


def unzip_one(body, want_suffix=".xml"):
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(want_suffix)]
        if len(names) != 1:
            raise ValueError(f"expected one {want_suffix} in zip, got {names}")
        return names[0], z.read(names[0])


def main():
    try:
        return _main()
    except (cc.ClarityBlocked, cc.ClarityThrottled) as e:
        cc.die_blocked(e, "CO")


def _main():
    top = os.path.join(HERE, "_raw", "CO")
    if "--raw" in sys.argv:
        top = os.path.abspath(sys.argv[sys.argv.index("--raw") + 1])
    now = datetime.datetime.now(datetime.timezone.utc)
    retrieved = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = os.path.join(top, "snapshots", now.strftime("%Y%m%dT%H%M%SZ"))
    alldir = os.path.join(raw, "all_json")
    os.makedirs(alldir, exist_ok=True)
    print(f"retrieved stamp: {retrieved}\nsnapshot dir: {raw}")

    # ---- 1. election id and statewide version, both re-read ----------------
    eid = discover_election_id()
    sver, err = current_ver(f"CO/{eid}")
    if err:
        sys.exit(f"statewide current_ver.txt failed: {err}  (note: it lives at "
                 f"/CO/{{eid}}/current_ver.txt -- /CO/current_ver.txt 404s)")
    print(f"election id {eid}, statewide version {sver}")

    # ---- 2. Census county FIPS (authoritative, not a hand-typed table) -----
    status, ctype, body = get(FIPS_URL)
    if status != 200 or b"|" not in body:
        sys.exit(f"county FIPS file failed: {status} {ctype!r}")
    with open(os.path.join(raw, "national_county2020.txt"), "wb") as fh:
        fh.write(body)
    n_co = sum(1 for ln in body.decode("utf-8", "replace").splitlines()
               if ln.startswith("CO|"))
    if n_co != 64:
        sys.exit(f"expected 64 CO counties in the FIPS file, found {n_co}")
    print(f"county FIPS file ok ({n_co} Colorado counties)")

    # ---- 3. statewide detail.xml -> published district totals -------------
    sdir = os.path.join(raw, "clarity_state")
    os.makedirs(sdir, exist_ok=True)
    url = f"{CLARITY}/CO/{eid}/{sver}/reports/detailxml.zip"
    status, ctype, body = get(url)
    if status != 200 or body[:2] != b"PK":
        sys.exit(f"statewide detailxml.zip failed: {status} {ctype!r}")
    with open(os.path.join(sdir, "detailxml.zip"), "wb") as fh:
        fh.write(body)
    _, xml = unzip_one(body)
    with open(os.path.join(sdir, "detail.xml"), "wb") as fh:
        fh.write(xml)
    root = ET.fromstring(xml)
    stamp = (root.findtext("Timestamp") or "").strip()
    totals, cand_totals = {}, []
    for c in root.findall("Contest"):
        m = CD.match(c.get("text", ""))
        if not m:
            continue
        d = int(m.group(1))
        totals[d] = sum(int(ch.get("totalVotes")) for ch in c.findall("Choice"))
        for ch in c.findall("Choice"):
            cand_totals.append((d, ch.get("text"), ch.get("party"),
                                int(ch.get("totalVotes"))))
    if sorted(totals) != list(range(1, 9)):
        sys.exit(f"expected CD1-CD8 in the statewide feed, got {sorted(totals)}")
    tfile = os.path.join(raw, "CO_published_district_totals.csv")
    with open(tfile, "w", encoding="utf-8", newline="") as fh:
        fh.write("district,votes,source_timestamp,source_url\n")
        for d in range(1, 9):
            fh.write(f"{d},{totals[d]},{stamp},{url}\n")
    print(f"statewide snapshot {stamp}; district totals -> "
          f"{os.path.basename(tfile)}")
    with open(os.path.join(raw, "CO_published_candidate_totals.csv"), "w",
              encoding="utf-8", newline="") as fh:
        fh.write("district,candidate,party_raw,votes\n")
        for d, cand, p, v in cand_totals:
            fh.write(f'{d},"{cand}",{p},{v}\n')

    # ---- 4. statewide electionsettings.json -> participating counties ------
    url = f"{CLARITY}/CO/{eid}/{sver}/json/en/electionsettings.json"
    ok, status, ctype, fb, body = get_json(url)
    if not ok:
        sys.exit(f"electionsettings.json failed: status={status} "
                 f"ctype={ctype!r} first_byte={fb!r}")
    with open(os.path.join(sdir, "electionsettings.json"), "wb") as fh:
        fh.write(body)
    es = json.loads(body)
    ed = es["settings"]["electiondetails"]
    if ed.get("electiondate") != "11/3/2026" or \
            str(ed.get("electionid")) != str(eid):
        sys.exit(f"election {eid} is {ed.get('internalname')!r} dated "
                 f"{ed.get('electiondate')!r}, not the 11/3/2026 general")
    official, banner = cc.header_status(es)
    print(f"site banner: {banner!r} -> official={official}")
    counties = ed["participatingcounties"]
    print(f"{len(counties)} participating counties listed")

    # ---- 5. serial per-county walk ----------------------------------------
    manifest = {"retrieved": retrieved, "election_id": eid,
                "statewide_ver": sver, "statewide_timestamp": stamp,
                "sos_page": SOS_PAGE, "site_banner": banner,
                "site_official": official,
                "district_totals_file": os.path.basename(tfile),
                "counties": []}
    failures = []
    for i, entry in enumerate(counties, 1):
        slug, ceid, listed_ver, cts = entry.split("|")[:4]
        rec = {"county": slug, "eid": ceid, "ver_in_state_list": listed_ver,
               "state_list_updated": cts}
        ver, err = current_ver(f"CO/{slug}/{ceid}")
        if err:
            rec["current_ver"] = None
            rec["error"] = f"current_ver.txt: {err}"
            manifest["counties"].append(rec)
            failures.append(f"{slug}: current_ver.txt {err}")
            print(f"[{i:2d}/{len(counties)}] {slug:12s} CURRENT_VER FAILED {err}")
            continue
        rec["current_ver"] = ver
        if ver != listed_ver:
            rec["note"] = (f"county is at {ver}, statewide list says "
                           f"{listed_ver}; used {ver}")
        base = f"{CLARITY}/CO/{slug}/{ceid}/{ver}"
        for label, path in (("ALL", "json/ALL.json"),
                            ("summary", "json/en/summary.json"),
                            ("vt", "json/vt.json")):
            u = f"{base}/{path}"
            ok, status, ctype, fb, body = get_json(u)
            rec[f"{label}_url"] = u
            rec[f"{label}_status"] = status
            rec[f"{label}_content_type"] = ctype
            rec[f"{label}_first_byte"] = fb
            rec[f"{label}_bytes"] = len(body)
            rec[f"{label}_is_json"] = ok
            if ok:
                with open(os.path.join(alldir, f"{slug}.{label}.json"),
                          "wb") as fh:
                    fh.write(body)
            else:
                # Clarity's 404 page comes back as 200 application/json; the
                # first byte is the only honest signal. Never skip silently.
                failures.append(f"{slug} {label}: status={status} "
                                f"ctype={ctype!r} first_byte={fb!r} "
                                f"bytes={len(body)}")
        # detail report: only some counties generate one. It is the sole source
        # of per-precinct undervotes/overvotes, so take it where it exists.
        u = f"{base}/reports/detailxml.zip"
        status, ctype, body = get(u)
        if status == 200 and body[:2] == b"PK":
            cdir = os.path.join(raw, f"clarity_{slug}")
            os.makedirs(cdir, exist_ok=True)
            with open(os.path.join(cdir, "detailxml.zip"), "wb") as fh:
                fh.write(body)
            _, xml = unzip_one(body)
            with open(os.path.join(cdir, "detail.xml"), "wb") as fh:
                fh.write(xml)
            rec["detailxml_url"] = u
            rec["detailxml_bytes"] = len(body)
        else:
            rec["detailxml_url"] = None
            rec["detailxml_status"] = status
        manifest["counties"].append(rec)
        print(f"[{i:2d}/{len(counties)}] {slug:12s} ver={ver} "
              f"ALL={rec['ALL_status']}/{rec['ALL_first_byte']!r}/"
              f"{rec['ALL_bytes']} sum={rec['summary_status']}/"
              f"{rec['summary_first_byte']!r} vt={rec['vt_status']}/"
              f"{rec['vt_first_byte']!r} "
              f"detail={'yes' if rec['detailxml_url'] else 'no'}")

    mpath = os.path.join(raw, "CO_fetch_manifest.json")
    with open(mpath, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    good = sum(1 for r in manifest["counties"] if r.get("ALL_is_json"))
    ndetail = sum(1 for r in manifest["counties"] if r.get("detailxml_url"))
    print(f"\nALL.json usable for {good}/{len(counties)} counties; "
          f"{ndetail} counties also have a detail report (undervotes)")
    print(f"manifest -> {mpath}")
    if failures:
        print(f"\n{len(failures)} FAILURE(S) -- these counties are NOT in the "
              f"raw set and CO_build.py will refuse to build:")
        for f in failures:
            print("  !", f)
        return 1
    with open(os.path.join(raw, "clarity_request_log.json"), "w") as fh:
        json.dump(cc.LOG, fh, indent=0)
    with open(os.path.join(top, "LATEST"), "w") as fh:
        fh.write(os.path.relpath(raw, top) + "\n")
    print("\nall counties fetched cleanly; LATEST -> "
          f"{os.path.relpath(raw, top)}; now run:\n"
          f"  python3 -I CO_build.py {top} CO_2026_house_precinct.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
