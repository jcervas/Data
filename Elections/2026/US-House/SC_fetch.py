#!/usr/bin/env python3
"""Re-pull South Carolina's precinct-level US House results into _raw/SC/.

South Carolina runs Clarity/Scytl. The precinct data is excellent -- SC
allocates early and absentee-by-mail ballots back to the voter's HOME precinct,
so only ~0.17% of the vote sits in county-pooled buckets -- but the artifact is
two levels down a chain that no Clarity discovery endpoint will tell you about.

THE TWO FACTS THAT MAKE THIS STATE LOOK EMPTY
=============================================

 1. EVERY CLARITY DISCOVERY ENDPOINT RETURNS AN EMPTY ARRAY, and the old vanity
    host is parked:

        https://results.enr.clarityelections.com/SC/elections.json       -> []
        https://results.enr.clarityelections.com/SC/{County}/elections.json -> []
        https://enr-scvotes.org/                 -> 114-byte parked "/lander"
                                                    redirect, no election list

    A pure data-layer crawl therefore concludes that South Carolina publishes
    nothing. It is wrong. The election id was reachable ONLY FROM THE SITE
    NAVIGATION -- the results link printed on

        https://scvotes.gov/elections-statistics/election-results/

    as "Statewide General Election (November 3, 2026)" ->
        https://www.enr-scvotes.org/SC/127300/web.345435/#/summary

    This script re-reads that page every run and refuses to guess an id.
    DEAD_ENDS below is probed on every run so the manifest carries live
    evidence that those endpoints are still empty, rather than folklore.

 2. THE STATEWIDE SITE IS COUNTY LEVEL ONLY. The statewide
    reports/detailxml.zip has ZERO <Precinct> elements -- every <Choice> breaks
    down <VoteType> -> <County> and stops there. Precinct detail lives
    exclusively on the 46 per-county drill-down sites, whose
    "County|EID|version|timestamp|16" tuples are listed in

        json/en/electionsettings.json
          -> settings.electiondetails.participatingcounties

    (EIDs 127301 Abbeville ... 127346 York for this election; sequential in
    Census alphabetical order, but READ, never assumed.) The statewide file is
    still fetched, because it is the independent reconciliation target that
    SC_build.py asserts against.

NOTHING VERSIONED IS HARD-CODED. The chain is re-read on every run:

    scvotes.gov/elections-statistics/election-results/   (the SEC's own nav)
      -> statewide Clarity election id       (127300 for the 2026 General today)
      -> /SC/{eid}/current_ver.txt           (statewide version)
      -> .../json/en/electionsettings.json
           settings.electiondetails.participatingcounties
             -> 46x "County|eid|ver|timestamp|16"
      -> /SC/{County}/{eid}/current_ver.txt  (AUTHORITATIVE per-county version;
             the version printed in participatingcounties can lag)

Per-county versions WILL BUMP AT CERTIFICATION, which is the entire point of
the re-run: county boards certified by 1:00 p.m. Nov 6, 2026 (SC Code 7-17-10,
7-17-280) and the STATE BOARD OF CANVASSERS MEETS NOV 10, 2026 to canvass and
certify federal and multi-county offices (SC Code 7-17-220, 7-17-280); protests
of federal offices are due noon Nov 17. So re-run this on or after Nov 10 and
diff the new snapshot against the old one.

ELECTION-ID SELECTION IS NOT "TAKE THE HIGHEST". SC stages recounts and runoffs
as SEPARATE, HIGHER election ids sharing the same election date (2024: general
122436, recounts 122917, runoffs 122966). After Nov 10 a recount site may well
outrank the general. So candidates are filtered by link text, then VERIFIED by
reading ElectionName/ElectionDate out of each candidate's own detail.xml, and
any name containing "Recount" or "Runoff" is rejected.

FOUR CORRECTNESS RULES THIS SCRIPT ENCODES -- a naive re-run gets all four wrong:

 1. SNIFF THE FIRST BODY BYTE ON JSON. Clarity serves its "404 The requested
    page was not found" HTML page with HTTP *200* and Content-Type
    *application/json*. Both signals lie. A body whose first non-space byte is
    not '{' or '[' is recorded as a failure for that county and reported at the
    end -- never silently skipped.
 2. VERIFY THE ZIP ACTUALLY OPENS. Same 404-as-200 problem: detailxml.zip is
    accepted only if zipfile can open it and it holds exactly one .xml.
 3. CLARITY GZIPS ITS JSON REGARDLESS OF Accept-Encoding. An identity request
    still comes back gzip-compressed, so json.load fails on a perfectly good
    body. An earlier version of the sibling Clarity probe reported those as
    missing sites. get() gunzips on the magic bytes, not on the header.
 4. FETCH SERIALLY. Parallel probing of these URLs is what produced false "no
    data" verdicts in NJ and OH this run and crossed responses in CO, where a
    reused connection reported "200 application/json 139865" for a body that
    was in fact the 2,616-byte 404 page. One request at a time, status code and
    first byte logged per county.

ALSO RECORDED: the per-county json/ALL.json route (a per-precinct contest ->
choice vote matrix). That route rescued Colorado (2 counties -> all 64) and New
Jersey (0 -> 14); where both routes exist they have agreed exactly (CO 60/60
pairs, NJ 748/748). SC's answer is cheap to record and worth having, so every
county's ALL.json is pulled, joined to that county's json/en/summary.json for
choice ordering, and compared cell-by-cell against detailxml.zip. The verdict
lands in the manifest as all_json_agreement.

Writes, under _raw/SC/snapshots/<UTC stamp>/ (SNAPSHOT, never overwrite, so the
post-certification pull diffs cleanly against this one):

    SC_fetch_manifest.json          ids, versions, status codes, first bytes,
                                    ALL.json agreement, and the single
                                    `retrieved` timestamp SC_build.py stamps
                                    into every CSV row
    SC_published_district_totals.csv  reconciliation targets, read back by
                                    SC_build.py -- never hard-coded there
    clarity_state/detailxml.zip     statewide, COUNTY level (target, not source);
                                    stored as the zip exactly as served
    clarity_state/electionsettings.json, status.json, summary.json
    counties/<County>/detailxml.zip THE PRECINCT SOURCE, 46 of these, each
                                    stored as the zip exactly as served (the
                                    XML inflates ~25x and is not worth syncing)
    all_json/<County>.ALL.json, <County>.summary.json
    national_county2020.txt         Census county FIPS, authoritative

and refreshes _raw/SC/LATEST with the snapshot's directory name, which
SC_build.py reads when it is given no explicit snapshot.

CLARITY POLITENESS (November 26, 2026). Every Clarity request now goes
through _pipeline/probes/clarity_common.py: strictly serial, >= 1.6 s apart,
405 backed off 30 / 120 / 120 s and reported as a throttle, and HTTP 403 aborts
the run with exit code 3 (no retry, no header changes -- an October 30 burst
got this machine WAF-blocked for ~30 minutes). Never scan election ids. The
manifest records the statewide site's own banner (electionsettings 'header')
as site_banner / site_official.

Run:  python3 -I SC_fetch.py [--raw DIR] [--keep-going]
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
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "_pipeline", "probes"))
import clarity_common as cc  # noqa: E402
SEC_PAGE = "https://scvotes.gov/elections-statistics/election-results/"
CLARITY = "https://results.enr.clarityelections.com"
FIPS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
            "national_county2020.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

ELECTION_DATE = "11/3/2026"
N_COUNTIES = 46
N_DISTRICTS = 7
# Contest text carries the district, so no geographic inference is ever needed.
# Note the doubled spaces in the source: "U.S.  House of Representatives,
# District  3". norm() collapses whitespace before this is applied.
CD = re.compile(r"^U\.S\. House of Representatives, District (\d+)$")

# Probed every run so the manifest holds live evidence, not folklore (fact 1).
DEAD_ENDS = [f"{CLARITY}/SC/elections.json",
             f"{CLARITY}/SC/Abbeville/elections.json",
             "https://enr-scvotes.org/"]

PAUSE = 0.0          # Clarity spacing is enforced in clarity_common.get
# Clarity throttles a run of back-to-back requests with HTTP 405 (yes, 405) and
# an empty body -- not 429. Left unhandled that reads as "this election id does
# not exist" and the script declares SC unpublished, which is the exact wrong
# conclusion. Retried with backoff, and a persistent 405 is reported as a
# throttle, never as absence.
RETRY_STATUS = {408, 429, 500, 502, 503, 504}   # never 403 (a WAF block)
RETRIES = 5
BACKOFF = 6.0        # seconds, times the attempt number


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def get(url, timeout=90, retries=RETRIES):
    """Serial GET -> (status, content_type, body), with backoff on throttling.

    Gunzips on the MAGIC BYTES, not on Content-Encoding: Clarity gzips its
    JSON regardless of Accept-Encoding, and does not always say so (rule 3).
    """
    if "clarityelections.com" in url:
        return cc.get(url, timeout)
    time.sleep(1.0)
    status = ctype = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body, status = r.read(), r.status
                ctype = r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            status, ctype, body = e.code, e.headers.get("Content-Type", ""), b""
        except Exception as e:                  # noqa: BLE001 - reported below
            status, ctype, body = None, repr(e)[:120], b""
        if status == 200 and body:
            break
        if status not in RETRY_STATUS and status is not None:
            break
        if attempt < retries:
            wait = BACKOFF * attempt
            print(f"      throttled ({status}) on {url.rsplit('/', 2)[-1]}; "
                  f"retry {attempt}/{retries - 1} in {wait:.0f}s")
            time.sleep(wait)
    if body[:2] == b"\x1f\x8b":
        try:
            body = gzip.decompress(body)
        except Exception:                       # noqa: BLE001
            pass
    return status, ctype, body


def first_byte(body):
    s = body.lstrip()
    return s[:1].decode("latin-1") if s else ""


def get_json(url):
    """GET + the first-byte sniff (rule 1) -> (ok, status, ctype, fb, obj, body).

    Clarity's 404 page arrives as HTTP 200 with Content-Type application/json,
    so neither is evidence. Only a body that starts '{' or '[' AND parses is ok.
    """
    status, ctype, body = get(url)
    fb = first_byte(body)
    obj = None
    ok = status == 200 and fb in "{["
    if ok:
        try:
            obj = json.loads(body.decode("utf-8", "replace"))
        except Exception as e:                  # noqa: BLE001
            ok, ctype = False, f"{ctype} / json parse: {e}"
    return ok, status, ctype, fb, obj, body


def get_zip_xml(url):
    """GET a Clarity report zip and verify it OPENS (rule 2).

    Returns (ok, status, ctype, note, xml_bytes, zip_bytes). A 200 +
    application/zip that zipfile cannot open is the 404 page wearing a costume.
    The ZIP bytes are what gets snapshotted -- the exact artifact as served,
    and ~25x smaller than the XML inside it (59 MB -> 2.4 MB statewide).
    """
    status, ctype, body = get(url, 150)
    if status != 200 or not body:
        return False, status, ctype, "no body", b"", b""
    if body[:2] != b"PK":
        return False, status, ctype, f"not a zip (first bytes {body[:4]!r})", b"", b""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".xml")]
            if len(names) != 1:
                return False, status, ctype, f"expected 1 .xml, got {names}", b"", b""
            return True, status, ctype, names[0], z.read(names[0]), body
    except Exception as e:                      # noqa: BLE001
        return False, status, ctype, f"zip will not open: {e}", b"", b""


def current_ver(prefix):
    """Per-county current_ver.txt is AUTHORITATIVE; participatingcounties lags."""
    status, ctype, body = get(f"{CLARITY}/{prefix}/current_ver.txt", 45)
    txt = body.decode("latin-1", "replace").strip()
    if status != 200 or not txt.isdigit():
        return None, f"status={status} ctype={ctype!r} body={txt[:40]!r}"
    return txt, None


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(data, bytes) else "w"
    with open(path, mode, **({} if isinstance(data, bytes)
                             else {"encoding": "utf-8", "newline": "\n"})) as f:
        f.write(data)


# --------------------------------------------------------------------------
# step 1: the election id, off the SEC's own navigation (fact 1)
# --------------------------------------------------------------------------
def discover_election_id():
    status, ctype, body = get(SEC_PAGE)
    if status != 200 or not body:
        sys.exit(f"could not read {SEC_PAGE}: status={status} ctype={ctype!r}\n"
                 f"This page IS the discovery mechanism -- every Clarity "
                 f"elections.json for SC returns []. Find where the SEC moved "
                 f"its results list and re-point SEC_PAGE; do not guess an id.")
    html = body.decode("utf-8", "replace")
    # Many of the SEC's links are wrapped in Outlook safelinks, which percent-
    # encode the path (%2FSC%2F127300%2F), so unquote before matching.
    flat = urllib.parse.unquote(urllib.parse.unquote(html))
    pat = re.compile(r"(?:enr-scvotes\.org|clarityelections\.com)/SC/(\d+)")

    # (eid, nearby link text) pairs, so a recount/runoff can be told apart.
    cands = {}
    for m in re.finditer(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
                         flat, re.I | re.S):
        href, text = m.group(1), norm(re.sub(r"<[^>]+>", " ", m.group(2)))
        for eid in pat.findall(href):
            cands.setdefault(eid, set()).add(text)
    for eid in pat.findall(flat):               # ids not inside an <a>
        cands.setdefault(eid, set())
    if not cands:
        sys.exit(f"no Clarity election id linked from {SEC_PAGE}")

    def label(eid):
        return " | ".join(sorted(t for t in cands[eid] if t))

    # Narrow by link text first: a general, not a recount/runoff/primary. The
    # date is often OUTSIDE the anchor, so do not require it here -- the
    # ElectionDate check below is what actually pins the election.
    wanted = [e for e in cands
              if re.search(r"general", label(e), re.I)
              and not re.search(r"recount|runoff|primary|municipal",
                                label(e), re.I)]
    if not wanted:                              # fall back to the newest ids
        wanted = sorted(cands, key=int)[-8:]
        print("  note: link text matched nothing; verifying newest ids "
              f"{sorted(wanted, key=int)}")
    # Newest first: fewer probes before the hit, and after a recount is staged
    # the general is still selected because recounts are rejected by name.
    wanted = sorted(wanted, key=int, reverse=True)

    # Then VERIFY each candidate against its own detail.xml header. Recounts and
    # runoffs share the election DATE but get their own, higher, id.
    rejected = []
    for eid in wanted:
        ver, err = current_ver(f"SC/{eid}")
        if not ver:
            rejected.append((eid, label(eid), f"no current_ver ({err})"))
            continue
        ok, st, ct, note, xml, zb = get_zip_xml(
            f"{CLARITY}/SC/{eid}/{ver}/reports/detailxml.zip")
        if not ok:
            rejected.append((eid, label(eid), f"no detail.xml ({st} {note})"))
            continue
        root = ET.fromstring(xml)
        name = norm(root.findtext("ElectionName"))
        date = norm(root.findtext("ElectionDate"))
        if date != ELECTION_DATE:
            rejected.append((eid, name, f"date {date!r} != {ELECTION_DATE}"))
            continue
        if re.search(r"recount|runoff", name, re.I):
            rejected.append((eid, name, "recount/runoff, not the general"))
            continue
        for eid2, nm, why in rejected:
            print(f"  rejected {eid2}: {nm[:60]!r} -- {why}")
        print(f"  election id {eid} = {name!r} ({date}), version {ver}")
        return eid, ver, name, xml, zb, {e: label(e) for e in cands}
    for eid, nm, why in rejected:
        print(f"  rejected {eid}: {nm[:60]!r} -- {why}")
    sys.exit(f"no id linked from {SEC_PAGE} is the {ELECTION_DATE} general. "
             f"If a recount has superseded it, decide deliberately which "
             f"snapshot you want rather than loosening this check.")


def main():
    raw = os.path.join(HERE, "_raw", "SC")
    if "--raw" in sys.argv:
        raw = os.path.abspath(sys.argv[sys.argv.index("--raw") + 1])
    keep_going = "--keep-going" in sys.argv
    started = datetime.datetime.now(datetime.timezone.utc)
    retrieved = started.strftime("%Y-%m-%dT%H:%M:%SZ")
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(raw, "snapshots", stamp)
    os.makedirs(snap, exist_ok=True)
    print(f"snapshot {snap}")
    man = {"state": "SC", "retrieved": retrieved, "snapshot": stamp,
           "sec_page": SEC_PAGE, "clarity_host": CLARITY,
           "election_date": ELECTION_DATE, "dead_ends": {}, "counties": {},
           "failures": []}

    # ---- fact 1, re-proved live --------------------------------------------
    print("\nprobing the endpoints that make SC look empty (fact 1):")
    for url in DEAD_ENDS:
        status, ctype, body = get(url, 40)
        txt = body.decode("utf-8", "replace")[:160]
        man["dead_ends"][url] = {"status": status, "content_type": ctype,
                                 "bytes": len(body), "body_head": txt}
        print(f"  {status} {len(body):>6}B  {url}\n            {txt[:90]!r}")
        time.sleep(PAUSE)

    # ---- step 1: election id from the SEC's navigation ---------------------
    print(f"\nreading the SEC results page: {SEC_PAGE}")
    eid, sver, ename, sw_xml, sw_zip, labels = discover_election_id()
    man.update({"statewide_eid": eid, "statewide_version": sver,
                "election_name": ename, "ids_linked_on_sec_page": labels})
    write(os.path.join(snap, "clarity_state", "detailxml.zip"), sw_zip)

    # ---- fact 2, asserted rather than assumed -----------------------------
    sw = ET.fromstring(sw_xml)
    n_prec = len(sw.findall(".//Precinct"))
    man["statewide_precinct_elements"] = n_prec
    if n_prec:
        print(f"\n  !! the statewide file now has {n_prec} <Precinct> elements."
              f" Fact 2 has changed -- SC may have started publishing precinct"
              f" detail statewide. Worth reworking the build to use it.")
    else:
        print("\n  statewide detail.xml has 0 <Precinct> elements, as expected:"
              " county level only (fact 2). Using it only as the"
              " reconciliation target.")

    # published district totals -> the file SC_build.py asserts against
    tot, rows = {}, []
    for c in sw.iter("Contest"):
        m = CD.match(norm(c.get("text")))
        if not m:
            continue
        d = int(m.group(1))
        for ch in c.findall("Choice"):
            rows.append((d, norm(ch.get("text")), ch.get("party") or "NA",
                         int(ch.get("totalVotes"))))
            tot[d] = tot.get(d, 0) + int(ch.get("totalVotes"))
            for vt in ch.findall("VoteType"):
                for cty in vt.findall("County"):
                    rows.append((d, norm(ch.get("text")),
                                 ch.get("party") or "NA", None))
    rows = [r for r in rows if r[3] is not None]
    if len(tot) != N_DISTRICTS:
        sys.exit(f"statewide file has {len(tot)} US House contests, "
                 f"expected {N_DISTRICTS}: {sorted(tot)}")
    out = ["district,choice_text,party,total_votes"]
    out += [f'{d},"{t}",{p},{v}' for d, t, p, v in sorted(rows)]
    write(os.path.join(snap, "SC_published_district_totals.csv"),
          "\n".join(out) + "\n")
    print(f"  published totals: {N_DISTRICTS} CDs, "
          f"{sum(tot.values()):,} US House votes")

    for name, path in (("electionsettings.json", "json/en/electionsettings.json"),
                       ("status.json", "json/status.json"),
                       ("summary.json", "json/en/summary.json")):
        ok, st, ct, fb, obj, body = get_json(f"{CLARITY}/SC/{eid}/{sver}/{path}")
        if not ok:
            sys.exit(f"statewide {path}: status={st} ctype={ct!r} first={fb!r}")
        write(os.path.join(snap, "clarity_state", name), body)
        time.sleep(PAUSE)
        if name == "electionsettings.json":
            es = obj
            site_official, site_banner = cc.header_status(obj)
            print(f"site banner {site_banner!r} -> official={site_official}")
            man["site_banner"], man["site_official"] = site_banner, site_official

    # ---- step 2: the 46 county drill-downs, READ not assumed ---------------
    try:
        pcs = es["settings"]["electiondetails"]["participatingcounties"]
    except Exception as e:                      # noqa: BLE001
        sys.exit(f"participatingcounties missing from electionsettings.json "
                 f"({e}). That array IS the county chain (fact 2); without it "
                 f"there is no precinct source.")
    counties = []
    for row in pcs:
        p = str(row).split("|")
        if len(p) >= 3:
            counties.append((p[0], p[1], p[2]))
    if len(counties) != N_COUNTIES:
        sys.exit(f"participatingcounties lists {len(counties)} counties, "
                 f"expected {N_COUNTIES}")
    print(f"\nparticipatingcounties -> {len(counties)} counties, "
          f"eids {counties[0][1]}..{counties[-1][1]}")

    # ---- step 3: serially (rule 4) ----------------------------------------
    print(f"\nfetching {len(counties)} counties serially "
          f"(parallel probing is what produced false 'no data' verdicts):")
    districts, agree_tot, agree_bad, all_ok = set(), 0, 0, 0
    for county, ceid, vhint in counties:
        rec = {"eid": ceid, "version_hint": vhint}
        ver, err = current_ver(f"SC/{county}/{ceid}")
        if not ver:
            rec["error"] = f"current_ver.txt: {err}"
            man["counties"][county] = rec
            man["failures"].append(f"{county}: {rec['error']}")
            print(f"  {county:<14} FAIL {rec['error']}")
            continue
        rec["version"] = ver
        rec["version_bumped_since_participatingcounties"] = ver != vhint
        url = f"{CLARITY}/SC/{county}/{ceid}/{ver}/reports/detailxml.zip"
        rec["detailxml_url"] = url

        ok, st, ct, note, xml, zbody = get_zip_xml(url)
        rec.update({"detailxml_status": st, "detailxml_ctype": ct,
                    "detailxml_note": note})
        if not ok:
            rec["error"] = f"detailxml.zip: {st} {ct!r} {note}"
            man["counties"][county] = rec
            man["failures"].append(f"{county}: {rec['error']}")
            print(f"  {county:<14} FAIL {rec['error']}")
            time.sleep(PAUSE)
            continue

        root = ET.fromstring(xml)
        region, date = norm(root.findtext("Region")), norm(root.findtext("ElectionDate"))
        cds, by_key = {}, {}
        for c in root.iter("Contest"):
            m = CD.match(norm(c.get("text")))
            if not m:
                continue
            d = int(m.group(1))
            cds[c.get("key")] = d
            districts.add(d)
            cell = {}
            for ch in c.findall("Choice"):
                for vt in ch.findall("VoteType"):
                    for p in vt.findall("Precinct"):
                        k = (p.get("name"), norm(ch.get("text")))
                        cell[k] = cell.get(k, 0) + int(p.get("votes"))
            by_key[c.get("key")] = cell
        rec.update({"region": region, "election_date": date,
                    "precinct_elements": len(root.findall(".//Precinct")),
                    "us_house_districts": sorted(set(cds.values()))})
        problems = []
        if region != county:
            problems.append(f"Region={region!r} != {county!r}")
        if date != ELECTION_DATE:
            problems.append(f"ElectionDate={date!r} != {ELECTION_DATE}")
        if not cds:
            problems.append("no US House contest in this county's file")
        if not root.findall(".//Precinct"):
            problems.append("no <Precinct> elements -- this is the precinct source")
        if problems:
            rec["error"] = "; ".join(problems)
            man["counties"][county] = rec
            man["failures"].append(f"{county}: {rec['error']}")
            print(f"  {county:<14} FAIL {rec['error']}")
            time.sleep(PAUSE)
            continue
        write(os.path.join(snap, "counties", county, "detailxml.zip"), zbody)
        all_ok += 1

        # ---- the ALL.json cross-route, recorded either way ----------------
        aok, ast, act, afb, aobj, abody = get_json(
            f"{CLARITY}/SC/{county}/{ceid}/{ver}/json/ALL.json")
        time.sleep(PAUSE)
        sok, sst, sct, sfb, sobj, sbody = get_json(
            f"{CLARITY}/SC/{county}/{ceid}/{ver}/json/en/summary.json")
        rec.update({"all_json_status": ast, "all_json_first_byte": afb,
                    "all_json_ok": aok, "summary_json_ok": sok})
        if aok:
            write(os.path.join(snap, "all_json", f"{county}.ALL.json"), abody)
        if sok:
            write(os.path.join(snap, "all_json", f"{county}.summary.json"), sbody)
        if aok and sok:
            # summary.json gives the choice ORDER per contest key; ALL.json's V
            # arrays are all-modes per-choice totals in that order, per precinct.
            choices = {str(c.get("K")): [norm(x) for x in (c.get("CH") or [])]
                       for c in sobj if isinstance(c, dict)}
            # ALL.json carries ONE EXTRA ROW PER CONTEST with A == "-1": that is
            # Clarity's county-total aggregate, not a precinct, and it has no
            # counterpart in detail.xml's precinct list. Comparing it naively
            # reports exactly one bad "precinct" per contest -- 192 cells
            # statewide, which looks alarmingly like the 192 district x county x
            # candidate cells and is pure coincidence. Excluded here and checked
            # separately against the per-choice county total.
            cmp_n = cmp_bad = 0
            agg_n = agg_bad = 0
            missing = []
            totals = {k: {} for k in by_key}
            for k, cell in by_key.items():
                for (_p, ch), v in cell.items():
                    totals[k][ch] = totals[k].get(ch, 0) + v
            for ent in (aobj.get("Contests") or []):
                prec = ent.get("A")
                for key, vals in zip(ent.get("C") or [], ent.get("V") or []):
                    key = str(key)
                    if key not in by_key:
                        continue
                    chs = choices.get(key) or []
                    if len(chs) != len(vals):
                        cmp_bad += 1
                        continue
                    for ch, v in zip(chs, vals):
                        if str(prec) == "-1":           # county aggregate row
                            agg_n += 1
                            if totals[key].get(ch) != int(v):
                                agg_bad += 1
                            continue
                        got = by_key[key].get((prec, ch))
                        if got is None:
                            missing.append(f"{prec} / {ch}")
                            continue
                        cmp_n += 1
                        if got != int(v):
                            cmp_bad += 1
            rec.update({"all_json_cells_compared": cmp_n,
                        "all_json_cells_disagreeing": cmp_bad,
                        "all_json_aggregate_cells": agg_n,
                        "all_json_aggregate_disagreeing": agg_bad,
                        "all_json_rows_absent_from_detailxml": missing[:10]})
            agree_tot += cmp_n
            agree_bad += cmp_bad + agg_bad + len(missing)
        man["counties"][county] = rec
        flag = "" if not rec.get("version_bumped_since_participatingcounties") \
            else " (ver bumped)"
        print(f"  {county:<14} ok  ver {ver}  CD{rec['us_house_districts']}  "
              f"ALL.json {'ok' if aok else 'MISSING'}"
              f" {rec.get('all_json_cells_compared', 0)} cells/"
              f"{rec.get('all_json_cells_disagreeing', '?')} bad"
              f" +{rec.get('all_json_aggregate_cells', 0)}agg/"
              f"{rec.get('all_json_aggregate_disagreeing', '?')}bad{flag}")
        time.sleep(PAUSE)

    # ---- Census FIPS, authoritative ---------------------------------------
    status, ctype, body = get(FIPS_URL, 90)
    if status == 200 and b"|" in body:
        write(os.path.join(snap, "national_county2020.txt"), body)
        n = sum(1 for l in body.decode("utf-8", "replace").splitlines()
                if l.startswith("SC|"))
        man["census_sc_counties"] = n
        print(f"\nCensus FIPS: {n} SC counties")
        if n != N_COUNTIES:
            man["failures"].append(f"Census lists {n} SC counties, expected {N_COUNTIES}")
    else:
        man["failures"].append(f"Census FIPS: status={status} ctype={ctype!r}")

    man["all_json_agreement"] = {
        "cells_compared": agree_tot, "cells_disagreeing": agree_bad,
        "verdict": ("ALL.json agrees with detailxml.zip exactly"
                    if agree_tot and not agree_bad else
                    "DISAGREEMENT -- investigate before trusting either route"
                    if agree_tot else "not comparable (ALL.json unavailable)")}
    man["counties_ok"] = all_ok
    man["districts_seen"] = sorted(districts)
    write(os.path.join(snap, "SC_fetch_manifest.json"),
          json.dumps(man, indent=1, sort_keys=True) + "\n")

    # ---- assert before declaring success ----------------------------------
    print(f"\n{'='*70}")
    print(f"counties with a usable precinct detail.xml : {all_ok}/{N_COUNTIES}")
    print(f"US House districts present                : {sorted(districts)}")
    print(f"ALL.json vs detailxml.zip                 : {agree_tot:,} cells, "
          f"{agree_bad} disagreeing")
    print(f"  -> {man['all_json_agreement']['verdict']}")
    if man["failures"]:
        print(f"\n{len(man['failures'])} FAILURE(S):")
        for f in man["failures"]:
            print(f"  ! {f}")
    bad = (all_ok != N_COUNTIES or sorted(districts) != list(range(1, N_DISTRICTS + 1))
           or bool(man["failures"]))
    if bad and not keep_going:
        print(f"\nmanifest: {os.path.join(snap, 'SC_fetch_manifest.json')}")
        sys.exit("INCOMPLETE -- not declaring success. Nothing was skipped "
                 "silently; every failure is listed above and in the manifest.")
    write(os.path.join(raw, "LATEST"), stamp + "\n")
    print(f"\nsnapshot complete: {snap}")
    print(f"_raw/SC/LATEST -> {stamp}")
    print(f"next: python3 -I SC_build.py            (reads LATEST)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (cc.ClarityBlocked, cc.ClarityThrottled) as e:
        cc.die_blocked(e, "SC")
