#!/usr/bin/env python3
"""Re-runnable retrieval of Texas county precinct feeds for the 2026 US House.

    python3 -I TX_fetch.py --raw _raw/TX
    python3 -I TX_fetch.py --raw _raw/TX --only Comal,Clay,Guadalupe,Montague
    python3 -I TX_fetch.py --raw _raw/TX --discover          # resolve blank eids

WHY THIS IS A COUNTY HARVEST AND NOTHING ELSE
---------------------------------------------
The Texas Secretary of State publishes **no precinct-level results at all**,
in any election, ever. There is no statewide precinct file to fall back to, so
Texas is inherently a county-by-county harvest and this script is the only
retrieval path.

The SoS election-night API is not a fallback at any level either. Its index,

    https://results.texas-election.com/static/data/ElectionConstants_404.json

was read on 2026-11-07, four days after the election, and **indexes nothing
past 2024** -- no 2026 general election is loaded, not even county totals.
`check_sos_is_not_a_fallback()` below re-reads it every run and shouts if that
ever changes, because the day it does is the day this script stops being the
only option. It is a notice, never a data source.

WHAT THE FEEDS LIE ABOUT
------------------------
* **Clarity's 404 page returns HTTP 200 with `Content-Type: application/json`.**
  Both signals lie. The only honest test is the first body byte: a real
  `detailxml.zip` starts with `P` (PK), a real JSON object with `{`. Every
  download here is sniffed, and a wrong first byte is recorded as a failure for
  that county and reported at the end -- never skipped silently.
* **A refused scan is not an absent county.** HTTP 403/405/429/503 from
  CloudFront means Clarity is throttling, not that the county has no data.
  Conflating the two is exactly what left Comal, Guadalupe, Montague and Clay
  unresolved in the first pass. Those are classified REFUSED, retried on later
  passes with exponential backoff, and reported as REFUSED at the end.
* **`current_ver.txt` is re-read every run.** The version in any saved manifest
  is a fact about the past. On 2026-11-07 all 28 counties still answered with
  the 2026-11-06 versions; detecting the bump is this script's whole job, so
  the version is never taken from a manifest.
* **An empty well-formed response is a failure.** Hood County's feed parses
  perfectly and contains its CD 25 contest, and every one of the 31 precincts
  carries `votes="N/A"` for both candidates while the same contest publishes
  per-precinct undervotes and the same *file* publishes full precinct detail
  for Governor and Senator. So verification checks **the contest it wants**,
  not the file as a whole, and demands at least one numeric per-precinct
  candidate vote inside it.

The county list lives in `<raw>/county_targets.csv`, not in this file, so it
can grow from 28 toward 254 without a code change. A blank `eid` means the
county is on Clarity's Texas list but its election id has never resolved;
`--discover` probes for it and writes `<raw>/discovered_eids.json`, which is
read as an overlay on later runs.

Snapshots, not overwrites: a changed feed is written to
`<raw>/snapshots/<runstamp>/<County>_detail.xml.gz` before the working copy in
`<raw>/clarity/` is replaced, so the canvass pull after 2026-11-14 diffs
against what we already have. An unchanged feed (same sha256) writes nothing.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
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

CLARITY = "https://results.enr.clarityelections.com/TX"
HARRIS = "https://appfiles.harrisvotes.com/harrisvotes/prd/Data/1126"
SOS_INDEX = ("https://results.texas-election.com/static/data/"
             "ElectionConstants_404.json")
# CloudFront 403s a bare client; a browser UA is the difference between 403 and
# 200 on every one of these hosts.
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
REFUSED_CODES = (403, 405, 429, 503)
ELECTION_DATE = "11/3/2026"
HARRIS_DATE = "November 03, 2026"
# US House, and not the state legislature or either Senate.
HOUSE = re.compile(r"u\.?\s*s\.?\s*rep|united states rep|congress", re.I)
NOT_HOUSE = re.compile(r"state rep|senator", re.I)
MAGIC = {"zip": b"P", "json": b"{"}


class Refused(Exception):
    """Clarity is throttling. The county is not absent and must be retried."""


class Failure(Exception):
    """The response was served but is not the thing we asked for."""


def stamp():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def iso(ts=None):
    t = dt.datetime.fromtimestamp(ts, dt.timezone.utc) if ts else \
        dt.datetime.now(dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def raw_get(url, timeout=90):
    """One serial request, bytes plus Content-Type, no content judgement.

    Raises Refused on a throttle code so the caller can retry it later, and
    Failure on anything that came back but is not usable.
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        if e.code in REFUSED_CODES:
            raise Refused(f"HTTP {e.code} (throttled, not absent)") from None
        raise Failure(f"HTTP {e.code}") from None
    except Exception as e:
        raise Failure(f"{type(e).__name__}: {e}") from None


def get(url, kind, timeout=90):
    """raw_get plus the first-body-byte test, which is the only honest one."""
    body, ctype = raw_get(url, timeout)
    if not body:
        raise Failure("empty body")
    want = MAGIC[kind]
    if body[:1] != want:
        # Clarity's 404 page arrives as HTTP 200 + application/json. The status
        # line and the Content-Type both lie; the first byte does not.
        raise Failure(f"first byte {body[:1]!r} != {want!r} for {kind} "
                      f"(Content-Type said {ctype!r}, which is not evidence)")
    return body


def get_version(url, timeout=30):
    """current_ver.txt is a bare integer, so it has no magic byte -- the whole
    body being digits is the test. Clarity serves its 404 page here too, HTTP
    200 and all, and that page is not digits."""
    body, _ = raw_get(url, timeout)
    txt = body.decode("utf-8", "replace").strip()
    if not re.fullmatch(r"\d+", txt):
        raise Failure(f"current_ver.txt is not a version: {txt[:60]!r}")
    return txt


def attempt(fn, label, tries, log):
    """Run fn, re-trying only a REFUSED scan, with exponential backoff."""
    delay = 5
    for i in range(1, tries + 1):
        try:
            return fn()
        except Refused as e:
            log(f"    {label}: {e}; pass {i}/{tries}")
            if i == tries:
                raise
            time.sleep(delay)
            delay *= 3
    raise AssertionError("unreachable")


def check_sos_is_not_a_fallback(log):
    """The SoS indexes nothing past 2024. Verify that is still true, loudly."""
    try:
        d = json.loads(get(SOS_INDEX, "json", timeout=30))
    except (Refused, Failure) as e:
        log(f"  SoS index unreadable ({e}) -- unchanged conclusion: not a "
            f"fallback, the state publishes no precinct results at all")
        return None
    years = sorted(d.get("electionInfo", {}))
    has26 = "2026" in years
    log(f"  SoS ElectionConstants years: {years[0]}-{years[-1]}"
        f"{'  *** 2026 NOW PRESENT ***' if has26 else '  (no 2026)'}")
    if has26:
        log("  NOTE: the SoS has loaded 2026. It still publishes no PRECINCT "
            "results -- verify before treating it as anything but county "
            "totals -- but this is the first change since 2024.")
    return years


# ---------------------------------------------------------------- verification

def house_contests(root):
    """-> {district: Contest} for the US House contests in a Clarity detail."""
    out = {}
    for c in root.iter("Contest"):
        t = (c.get("text") or "").strip()
        if not HOUSE.search(t) or NOT_HOUSE.search(t):
            continue
        nums = {int(x) for x in re.findall(r"\d+", t)}
        if len(nums) == 1:
            out[nums.pop()] = c
    return out


def numeric_candidate_votes(contest):
    """Count per-precinct candidate numbers that are actually numbers.

    Hood prints votes="N/A" for every precinct of its CD 25 contest while
    publishing per-precinct undervotes for the same contest, so counting rows,
    precincts or undervotes would all say the contest reported. Only the
    candidate numbers settle it.
    """
    n = 0
    for choice in contest.findall("Choice"):
        for vt in choice.findall("VoteType"):
            for p in vt.findall("Precinct"):
                v = p.get("votes")
                if v is not None and re.fullmatch(r"-?\d+", v):
                    n += 1
    return n


def verify_clarity(body, county, want_contests, want_districts, log):
    """Unpack, parse and prove the thing we wanted is in there. -> xml bytes."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(body))
        name = next(n for n in zf.namelist() if n.lower().endswith("detail.xml"))
        xml = zf.read(name)
    except Exception as e:
        raise Failure(f"not a readable detailxml.zip ({type(e).__name__}: {e})")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise Failure(f"detail.xml does not parse ({e})")
    date = (root.findtext("ElectionDate") or "").strip()
    if date != ELECTION_DATE:
        raise Failure(f"ElectionDate {date!r} != {ELECTION_DATE!r}")
    found = house_contests(root)
    if not found:
        raise Failure("no US House contest in the file")
    if want_contests and len(found) < want_contests:
        raise Failure(f"{len(found)} US House contests, expected at least "
                      f"{want_contests} (districts found {sorted(found)})")
    missing = sorted(set(want_districts) - set(found))
    if missing:
        raise Failure(f"US House districts {missing} absent (found "
                      f"{sorted(found)})")
    # Empty-but-well-formed is a failure, per contest, never zero-filled.
    reporting, silent = [], []
    for cd, contest in sorted(found.items()):
        (reporting if numeric_candidate_votes(contest) else silent).append(cd)
    if not reporting:
        raise Failure(f"every US House contest present but no contest has a "
                      f"single numeric per-precinct candidate vote "
                      f"(districts {sorted(found)}) -- the Hood pattern")
    if silent:
        log(f"    {county}: CD {silent} present with NO numeric per-precinct "
            f"candidate votes (Hood pattern) -- TX_build.py will EXCLUDE "
            f"those, not zero-fill them")
    # precinctsReported is unusable and is never read for a data decision:
    # Travis reported 0 of 167 while carrying 304,426 votes. Report the
    # contradiction so the attribute's uselessness stays on the record.
    for cd, contest in sorted(found.items()):
        rep, tot = contest.get("precinctsReported"), contest.get("precinctsReporting")
        if rep is not None and rep.isdigit() and int(rep) == 0 and \
                numeric_candidate_votes(contest):
            log(f"    {county}: CD{cd} precinctsReported={rep}/{tot} while "
                f"carrying real votes -- attribute ignored, as designed")
    return xml, sorted(found), reporting, silent


def verify_harris(summary, pvs, want_contests, log):
    d = json.loads(summary)
    if (d.get("edt") or "").strip() != HARRIS_DATE:
        raise Failure(f"Harris edt {d.get('edt')!r} != {HARRIS_DATE!r}")
    house = [c for c in d.get("contests", [])
             if HOUSE.search(c.get("t") or "") and
             not NOT_HOUSE.search(c.get("t") or "")]
    if len(house) < (want_contests or 1):
        raise Failure(f"{len(house)} Harris US House contests, expected at "
                      f"least {want_contests}")
    districts = []
    for c in house:
        nums = {int(x) for x in re.findall(r"\d+", c["t"])}
        if len(nums) != 1:
            raise Failure(f"cannot read one district from {c['t']!r}")
        cd = nums.pop()
        pv = json.loads(pvs[c["i"]])
        if not pv.get("p") or not pv.get("v"):
            raise Failure(f"Harris CD{cd}: pv-{c['i']} has no precincts")
        if len(pv["p"]) != len(pv["v"]):
            raise Failure(f"Harris CD{cd}: {len(pv['p'])} precincts vs "
                          f"{len(pv['v'])} vote rows")
        got = [sum(col) for col in zip(*pv["v"])]
        if got != list(c["tv"]):
            raise Failure(f"Harris CD{cd}: precinct sums {got} != contest tv "
                          f"{c['tv']} (this is the reconciliation control)")
        if not any(got):
            raise Failure(f"Harris CD{cd}: well-formed but every total is 0")
        districts.append(cd)
    log(f"    Harris: {len(house)} US House contests, districts "
        f"{sorted(districts)}, every one reconciles to its contest tv")
    return sorted(districts)


# -------------------------------------------------------------------- the pull

def sha(b):
    return hashlib.sha256(b).hexdigest()


def snapshot(raw, runstamp, name, data):
    d = os.path.join(raw, "snapshots", runstamp)
    os.makedirs(d, exist_ok=True)
    with gzip.open(os.path.join(d, name + ".gz"), "wb") as fh:
        fh.write(data)
    return os.path.join("snapshots", runstamp, name + ".gz")


def seed_baseline(raw, state, log):
    """First run: record what the poller already left in <raw>, so a later pull
    has something to diff against without re-downloading or re-copying it."""
    base = "20261107T125700Z-poller"
    cdir = os.path.join(raw, "clarity")
    if not os.path.isdir(cdir):
        return
    n = 0
    for f in sorted(os.listdir(cdir)):
        if not f.endswith("_detail.xml"):
            continue
        county = f[: -len("_detail.xml")].replace("_", " ")
        p = os.path.join(cdir, f)
        body = open(p, "rb").read()
        state.setdefault("clarity", {})[county] = {
            "ver": None, "sha256": sha(body), "bytes": len(body),
            "retrieved": iso(os.path.getmtime(p)), "snapshot": base,
            "note": "baseline recorded from the poller's download, not re-fetched",
        }
        n += 1
    hp = os.path.join(raw, "harris_nov2026_resultsbyballot.json")
    if os.path.exists(hp):
        body = open(hp, "rb").read()
        # Hash the pv files too, not just the summary: without them the first
        # real run compares every pv against None and reports Harris CHANGED
        # when nothing moved.
        pvdir = os.path.join(raw, "harris_pv")
        pv = {}
        if os.path.isdir(pvdir):
            for f in os.listdir(pvdir):
                mt = re.fullmatch(r"pv-(\d+)\.json", f)
                if mt:
                    pv[mt.group(1)] = sha(open(os.path.join(pvdir, f), "rb").read())
        state["harris"] = {"summary_sha256": sha(body), "pv": pv,
                           "retrieved": iso(os.path.getmtime(hp)),
                           "snapshot": base,
                           "note": "baseline recorded from the poller's download"}
    log(f"  seeded baseline hashes for {n} Clarity counties + Harris "
        f"(label {base}); nothing downloaded, nothing copied")


def discover(raw, targets, state, tries, log):
    """Probe current_ver.txt for counties whose election id never resolved.

    The band comes from the eids that did resolve, not from a guess. Serial,
    with backoff, and a refused probe is reported as refused.
    """
    known = sorted(int(t["eid"]) for t in targets if t["eid"].isdigit())
    if not known:
        log("  --discover: no known eid to derive a band from; skipping")
        return {}
    lo, hi = known[0] - 50, known[-1] + 50
    blanks = [t for t in targets if t["kind"] == "clarity" and not t["eid"]]
    log(f"  --discover: probing eids {lo}-{hi} for {len(blanks)} "
        f"county/counties with no eid ({[t['county'] for t in blanks]})")
    found, refusals = {}, {}
    # A transient throttle must not end a county's scan and must never be
    # recorded as "no data": that conflation is what left these counties
    # unresolved. Keep probing, count the refusals, and give up on the county
    # only when they dominate -- then say so, as REFUSED, not as absent.
    give_up_after = 8
    for t in blanks:
        slug = t["clarity_slug"] or t["county"].replace(" ", "_")
        hit, probed, nref = None, 0, 0
        for eid in range(lo, hi + 1):
            url = f"{CLARITY}/{slug}/{eid}/current_ver.txt"
            probed += 1
            try:
                # A hit is a body of pure digits. Nothing else counts: the 404
                # page is HTTP 200 and would otherwise read as a find.
                hit = (eid, attempt(lambda u=url: get_version(u, timeout=20),
                                    f"{t['county']} eid {eid}", tries, log))
                break
            except Refused:
                nref += 1
                if nref >= give_up_after:
                    break
                time.sleep(2 * nref)
            except Failure:
                continue
        refusals[t["county"]] = nref
        if hit:
            found[t["county"]] = str(hit[0])
            log(f"    {t['county']}: eid {hit[0]}, current ver {hit[1]} "
                f"(after {probed} probes, {nref} refused)")
        elif nref >= give_up_after:
            log(f"    {t['county']}: REFUSED -- gave up after {nref} throttled "
                f"probes in {probed} attempts. NOT absent; re-run later.")
        else:
            log(f"    {t['county']}: no eid responds in {lo}-{hi} "
                f"({probed} probes, {nref} refused, rest 404)")
    refused = {c for c, n in refusals.items() if n >= give_up_after}
    if refused:
        log(f"    REFUSED while probing: {sorted(refused)} -- these are "
            f"throttled, NOT absent; re-run --discover later")
    if found:
        p = os.path.join(raw, "discovered_eids.json")
        prev = json.load(open(p)) if os.path.exists(p) else {}
        prev.update(found)
        json.dump(prev, open(p, "w"), indent=1, sort_keys=True)
        log(f"  wrote {len(found)} eid(s) to discovered_eids.json")
    return found


def ver_of(slug, eid, tries, log):
    """Re-read the county's live version every run.

    Never taken from a saved manifest: the version in a manifest is a fact
    about the past. All 28 counties answered on 2026-11-07 with the versions
    from 2026-11-06, and noticing the bump is the point of this script.
    """
    url = f"{CLARITY}/{slug}/{eid}/current_ver.txt"
    return attempt(lambda: get_version(url), "current_ver.txt", tries, log)


def pull_clarity(raw, t, state, runstamp, tries, log, check_only=False):
    slug = t["clarity_slug"] or t["county"].replace(" ", "_")
    eid = t["eid"]
    if not eid:
        return dict(status="EID_UNKNOWN", detail="no election id; run --discover")
    ver = ver_of(slug, eid, tries, log)
    prev = state.get("clarity", {}).get(t["county"], {})
    url = f"{CLARITY}/{slug}/{eid}/{ver}/reports/detailxml.zip"
    body = attempt(lambda: get(url, "zip"), "detailxml.zip", tries, log)
    want_n = int(t["expected_house_contests"] or 0)
    want_cd = [int(x) for x in (t["known_districts"] or "").split()]
    xml, found, reporting, silent = verify_clarity(
        body, t["county"], want_n, want_cd, log)
    h = sha(xml)
    bumped = prev.get("ver") not in (None, ver)
    if h == prev.get("sha256"):
        return dict(status="UNCHANGED", ver=ver, url=url, sha256=h,
                    districts=found, bytes=len(xml),
                    detail=f"same bytes as {prev.get('snapshot') or 'baseline'}")
    if check_only:
        return dict(status="WOULD_CHANGE", ver=ver, url=url, sha256=h,
                    districts=found, bytes=len(xml),
                    detail=f"differs from the recorded bytes"
                           f"{'; version bumped' if bumped else ''} "
                           f"-- re-run without --check-only to take it")
    snap = snapshot(raw, runstamp, f"{slug}_detail.xml", xml)
    work = os.path.join(raw, "clarity", f"{slug}_detail.xml")
    os.makedirs(os.path.dirname(work), exist_ok=True)
    tmp = work + ".part"
    with open(tmp, "wb") as fh:
        fh.write(xml)
    os.replace(tmp, work)          # working copy replaced only after it verified
    state.setdefault("clarity", {})[t["county"]] = dict(
        ver=ver, sha256=h, bytes=len(xml), retrieved=iso(), snapshot=runstamp,
        url=url, districts=found, silent_districts=silent)
    return dict(status="CHANGED" if prev else "NEW", ver=ver, url=url, sha256=h,
                districts=found, bytes=len(xml), snapshot=snap,
                detail="version bumped" if bumped else "content changed")


def pull_harris(raw, t, state, runstamp, tries, log, check_only=False):
    summary = attempt(lambda: get(f"{HARRIS}/resultsbyballot.json", "json"),
                      "resultsbyballot.json", tries, log)
    d = json.loads(summary)
    ids = [c["i"] for c in d.get("contests", [])
           if HOUSE.search(c.get("t") or "") and
           not NOT_HOUSE.search(c.get("t") or "")]
    pvs = {}
    for i in ids:
        pvs[i] = attempt(lambda i=i: get(f"{HARRIS}/pv-{i}.json", "json"),
                         f"pv-{i}.json", tries, log)
    districts = verify_harris(summary, pvs, int(t["expected_house_contests"] or 0),
                              log)
    h = sha(summary)
    prev = state.get("harris", {})
    changed = h != prev.get("summary_sha256") or any(
        sha(pvs[i]) != prev.get("pv", {}).get(str(i)) for i in ids)
    if not changed:
        return dict(status="UNCHANGED", districts=districts,
                    detail="same bytes as the recorded snapshot")
    if check_only:
        return dict(status="WOULD_CHANGE", districts=districts,
                    detail="differs from the recorded bytes -- re-run without "
                           "--check-only to take it")
    snapshot(raw, runstamp, "harris_resultsbyballot.json", summary)
    with open(os.path.join(raw, "harris_nov2026_resultsbyballot.json"), "wb") as fh:
        fh.write(summary)
    pvdir = os.path.join(raw, "harris_pv")
    os.makedirs(pvdir, exist_ok=True)
    for i in ids:
        snapshot(raw, runstamp, f"harris_pv-{i}.json", pvs[i])
        with open(os.path.join(pvdir, f"pv-{i}.json"), "wb") as fh:
            fh.write(pvs[i])
    state["harris"] = dict(summary_sha256=h, retrieved=iso(), snapshot=runstamp,
                           districts=districts,
                           pv={str(i): sha(pvs[i]) for i in ids})
    return dict(status="CHANGED" if prev else "NEW", districts=districts,
                snapshot=runstamp, detail=f"{len(ids)} House contests written")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, help="the _raw/TX directory")
    ap.add_argument("--only", default="", help="comma-separated county names")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--check-only", action="store_true",
                    help="re-read versions, download, sniff and verify "
                         "everything, but write no working copy and no "
                         "snapshot; reports WOULD_CHANGE instead of CHANGED")
    ap.add_argument("--tries", type=int, default=3,
                    help="passes over a REFUSED scan, with 5s/15s/45s backoff")
    ap.add_argument("--pause", type=float, default=1.0,
                    help="seconds between counties; this is a serial fetch")
    a = ap.parse_args()
    raw = os.path.abspath(a.raw)
    runstamp = stamp()
    lines = []

    def log(s):
        print(s, flush=True)
        lines.append(s)

    tpath = os.path.join(raw, "county_targets.csv")
    if not os.path.exists(tpath):
        sys.exit(f"no county list at {tpath} -- that file, not this script, "
                 f"is what grows from 28 counties toward 254")
    with open(tpath, newline="", encoding="utf-8") as fh:
        targets = [r for r in csv.DictReader(fh)]
    overlay = os.path.join(raw, "discovered_eids.json")
    if os.path.exists(overlay):
        found = json.load(open(overlay))
        for t in targets:
            if not t["eid"] and t["county"] in found:
                t["eid"] = found[t["county"]]
    spath = os.path.join(raw, "fetch_state.json")
    state = json.load(open(spath)) if os.path.exists(spath) else {}

    log(f"TX_fetch {runstamp}  targets={len(targets)}  raw={raw}")
    log("  Texas SoS publishes no precinct results, ever: this is inherently a "
        "county harvest and there is no statewide fallback.")
    check_sos_is_not_a_fallback(log)
    if not state:
        seed_baseline(raw, state, log)
    if a.discover:
        # discover() only writes the overlay when it actually resolved an eid,
        # so an empty scan must not be an error here.
        for county, eid in discover(raw, targets, state, a.tries, log).items():
            for t in targets:
                if t["county"] == county and not t["eid"]:
                    t["eid"] = eid

    want = {c.strip().lower() for c in a.only.split(",") if c.strip()}
    results = []
    for t in targets:
        if want and t["county"].lower() not in want:
            continue
        log(f"  {t['county']} ({t['county_fips']}, {t['kind']})")
        try:
            if t["kind"] == "harris":
                r = pull_harris(raw, t, state, runstamp, a.tries, log,
                                a.check_only)
            else:
                r = pull_clarity(raw, t, state, runstamp, a.tries, log,
                                 a.check_only)
        except Refused as e:
            r = dict(status="REFUSED", detail=str(e))
        except Failure as e:
            r = dict(status="FAILED", detail=str(e))
        r["county"], r["county_fips"] = t["county"], t["county_fips"]
        results.append(r)
        log(f"    -> {r['status']}: {r.get('detail', '')}")
        time.sleep(a.pause)

    if not a.check_only:
        json.dump(state, open(spath, "w"), indent=1, sort_keys=True)
    elif not os.path.exists(spath):
        json.dump(state, open(spath, "w"), indent=1, sort_keys=True)
    ldir = os.path.join(raw, "fetch_log")
    os.makedirs(ldir, exist_ok=True)
    cols = ["county", "county_fips", "status", "ver", "sha256", "bytes",
            "districts", "url", "snapshot", "detail"]
    with open(os.path.join(ldir, f"{runstamp}.csv"), "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore",
                           lineterminator="\n")
        w.writeheader()
        for r in results:
            w.writerow({**r, "districts": " ".join(
                str(x) for x in r.get("districts", []))})
    with open(os.path.join(ldir, f"{runstamp}.log"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

    by = {}
    for r in results:
        by.setdefault(r["status"], []).append(r["county"])
    log("")
    log("  ".join(f"{k}={len(v)}" for k, v in sorted(by.items())))
    for k in ("FAILED", "REFUSED", "EID_UNKNOWN"):
        if by.get(k):
            log(f"{k}: {sorted(by[k])}")
            for r in results:
                if r["status"] == k:
                    log(f"    {r['county']}: {r['detail']}")
    if by.get("REFUSED") or by.get("EID_UNKNOWN"):
        log("A REFUSED scan is Clarity throttling, NOT an absent county. "
            "Re-run those counties later with --only; do not record them as "
            "having no data.")
    log(f"log: {os.path.join('fetch_log', runstamp + '.csv')}")
    return 1 if by.get("FAILED") else 0


if __name__ == "__main__":
    sys.exit(main())
