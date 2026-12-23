#!/usr/bin/env python3
"""Re-pull New Jersey's precinct-level US House results into _raw/NJ/.

New Jersey's Division of Elections publishes NOTHING below MUNICIPALITY, and as
of 2026-11-07 nothing at all for 2026: every 2026 results URL templated on its
2026 page 404s, because that page is a copy of the 2024 template. The 2024 US
House files break CDs out by municipality only, and an Internet Archive CDX
sweep of nj.gov/state/elections* shows no precinct-level path ever served.
NJ's precinct equivalent -- the ELECTION DISTRICT within a municipality -- lives
only on the 21 county sites.

15 of the 21 counties are on Clarity/Scytl. For those, precinct detail is at

    /NJ/{County}/{eid}/{current_ver}/json/ALL.json

joined to that county's json/en/summary.json for contest names, choices and
parties. This script walks them and saves ALL.json, summary.json, vt.json,
electionsettings.json and (where generated) detailxml.zip.

THERE IS NO STATEWIDE NJ CLARITY ROLL-UP. /NJ/current_ver.txt and
/NJ/elections.json both 404, and a county's
settings.electiondetails.participatingcounties is []. The CO-style walk from a
statewide electionsettings.json therefore does not exist here, and every NJ
county carries its own distinct election id. The authoritative, re-readable
directory of all 21 counties is the state's own election-night page:

    nj.gov/state/elections/election-night-results.shtml
      -> per-county Clarity URLs carrying the county slug and eid
      -> /NJ/{County}/elections.json          (fallback when the state links a
             bare county directory with no eid, as it does for Passaic and
             Somerset; matched on Date == 11/3/2026)
      -> /NJ/{County}/{eid}/current_ver.txt   (authoritative per-county version)

NOTHING VERSIONED IS HARD-CODED. County versions WILL bump at the Nov 18
County Board of Canvassers meeting and again before the Nov 23 transmittal
deadline, which is exactly why the page, the election ids and every
current_ver.txt are re-read on each run. The only hard-coded strings are the
state page URL, the Clarity host, the nj.gov asset prefix, and the list of 21
county names used to assert that the state page still lists them all.

Every county's electionsettings.json is checked to carry electiondate
11/3/2026, so pointing at the wrong election trips an error instead of
silently producing a plausible file.

TWO CORRECTNESS RULES THIS SCRIPT ENCODES -- a naive re-run gets both wrong:

 1. SNIFF THE FIRST BODY BYTE. Clarity serves its "404 The requested page was
    not found" HTML page with HTTP *200* and Content-Type *application/json*.
    Neither the status code nor the content type can be trusted. A body whose
    first non-space byte is not '{' or '[' is recorded as a failure for that
    county and reported at the end -- never silently skipped.
 2. FETCH SERIALLY, with Connection: close. This state's own first pass is the
    cautionary case: a parallel probe reported detailxml.zip 404 for six
    counties that in fact publish full precinct data via ALL.json, and
    concluded NJ had no usable precinct source. One request at a time, with
    the status code and first byte logged per county.

ALSO REPORTED EACH RUN, because both are expected to change:

 - MERCER is excluded by NJ_build.py because every precinct vote value in BOTH
   ALL.json and detailxml.zip is the literal string "protected", including the
   per-choice totals. Nothing flags this in electionsettings.json --
   precinctdatahidden is '0' for Mercer exactly as for every other county -- so
   the string itself is the only detector. This script re-probes Mercer and says
   whether the suppression has lifted.
 - The Division's templated 2026 paths are probed so the script notices when
   the statewide MUNICIPALITY files appear after the Nov 23 transmittal. They
   are municipality-level and are NOT a precinct source; they are worth having
   for reconciliation, since NJ has no statewide district totals until then.

Writes _raw/NJ/clarity_json/<County>.{ALL,summary,vt,electionsettings}.json
       _raw/NJ/clarity_<County>/detail.xml      (only counties that generated a
                                            detail report; the sole source of
                                            per-precinct under/overvotes and
                                            mode splits, which ALL.json lacks)
       _raw/NJ/cands_2026_ushouse.pdf       (Division's certified candidate list)
       _raw/NJ/cands.txt                    (its text layer; NJ_build.py reads
                                            this, so no PDF dep in the build)
       _raw/NJ/NJ_fetch_manifest.json       (eids, versions, status codes, first
                                            bytes, protected flags, the state
                                            page's county directory, the nj.gov
                                            probe results, and the retrieval
                                            timestamp NJ_build.py stamps in)
       _raw/NJ/election-night-results.html  (the state page, as pulled)

SNAPSHOTS AND POLITENESS (November 26, 2026). Each run now writes everything
above into a NEW directory _raw/NJ/snapshots/<YYYYmmddTHHMMSSZ>/ and points
_raw/NJ/LATEST at it (NJ_build.py follows LATEST); the November 7 pull stays
in the flat layout directly under _raw/NJ/. Every Clarity request goes through
_pipeline/probes/clarity_common.py: strictly serial, >= 1.6 s apart, 405
backed off 30 / 120 / 120 s as a throttle, and HTTP 403 aborts the run with
exit code 3, never retried around. Election ids come only from the state page
or a county's own elections.json -- never scanned.

Run:  python3 -I NJ_fetch.py [--raw DIR]

Needs pdftotext (poppler) only for cands.txt. If it is missing the script says
so and still writes everything else; cands.txt from a previous run is reused.
"""
import datetime
import gzip
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "_pipeline", "probes"))
import clarity_common as cc  # noqa: E402

CLARITY = "https://results.enr.clarityelections.com"
STATE_PAGE = "https://nj.gov/state/elections/election-night-results.shtml"
NJ_ASSETS = "https://nj.gov/state/elections/assets/pdf/election-results/2026"
CANDS_PDF = f"{NJ_ASSETS}/2026-official-general-candidates-us-house-0904.pdf"
ELECTION_DATE = "11/3/2026"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/129.0 Safari/537.36")

# The 21 NJ counties, as the state prints them. Used only to assert that the
# state page still lists every one -- never to supply an election id.
NJ_COUNTIES = [
    "Atlantic", "Bergen", "Burlington", "Camden", "Cape May", "Cumberland",
    "Essex", "Gloucester", "Hudson", "Hunterdon", "Mercer", "Middlesex",
    "Monmouth", "Morris", "Ocean", "Passaic", "Salem", "Somerset", "Sussex",
    "Union", "Warren",
]

# Counties NJ_build.py cannot use, and why. Reported each run so that a county
# moving onto Clarity, or publishing a structured file, gets noticed.
NON_CLARITY = {
    "Bergen": "county site; results widget is an unrendered AngularJS template",
    "Camden": "county site; election-district x candidate results in a PDF "
              "'District Table Report' (PDF is last-resort under SCHEMA)",
    "Hunterdon": "county site; municipality is the finest geography published",
    "Salem": "LiveVoterTurnout HTML; election-district results inline",
    "Sussex": "county site; countywide summary PDFs only",
    "Warren": "county site; returns HTTP 403 to automated fetch",
}

# The Division's templated 2026 paths. All 404 as of 2026-11-07.
NJ_TEMPLATED = ["2026-official-general-results-us-house.pdf"] + [
    f"2026-official-general-results-us-house-district{i}.pdf"
    for i in range(1, 13)]


# ------------------------------------------------------------------ fetching
def fetch(url, timeout=120):
    """Return (status, ctype, body). Never raises for an HTTP error status,
    except that a Clarity 403 raises cc.ClarityBlocked (stop everything)."""
    if "clarityelections.com" in url:
        return cc.get(url, timeout)
    time.sleep(1.0)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Encoding": "gzip", "Connection": "close"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body, status, ctype = r.read(), r.status, r.headers.get(
                "Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()
    except Exception as e:                                  # noqa: BLE001
        return f"{type(e).__name__}: {str(e)[:60]}", "", b""
    if body[:2] == b"\x1f\x8b":
        try:
            body = gzip.decompress(body)
        except Exception:                                   # noqa: BLE001
            pass
    return status, ctype, body


def first_byte(body):
    """First non-whitespace byte, as a str. '' for an empty body."""
    i = 0
    while i < len(body) and body[i:i + 1].isspace():
        i += 1
    return body[i:i + 1].decode("latin-1") if i < len(body) else ""


def get_json(url, timeout=120):
    """(data, rec) -- data is None unless the BODY really starts { or [.

    Clarity's 404 page is HTTP 200 + application/json, so the status code and
    the content type are both ignored in favor of the first body byte.
    """
    status, ctype, body = fetch(url, timeout)
    fb = first_byte(body)
    rec = {"url": url, "status": status, "content_type": ctype,
           "bytes": len(body), "first_byte": fb, "ok": False}
    if fb not in "{[":
        rec["error"] = f"body does not begin with JSON (first byte {fb!r})"
        return None, rec, body
    try:
        data = json.loads(body)
    except Exception as e:                                  # noqa: BLE001
        rec["error"] = f"{type(e).__name__}: {str(e)[:80]}"
        return None, rec, body
    rec["ok"] = True
    return data, rec, body


def save(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(body)


# ------------------------------------------------- state page -> county/eid
def county_directory(raw):
    """Re-read nj.gov's election-night page: {county: {url, slug, eid}}.

    This is the state's own directory of where its 21 counties publish. It is
    re-read because the eids and the hosting choices are the state's to change.
    """
    status, ctype, body = fetch(STATE_PAGE)
    if first_byte(body) != "<":
        sys.exit(f"could not read {STATE_PAGE}: status={status} "
                 f"ctype={ctype!r} bytes={len(body)}")
    save(os.path.join(raw, "election-night-results.html"), body)
    text = body.decode("utf-8", "replace")

    found = {}
    for m in re.finditer(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', text,
                         re.S | re.I):
        url = html.unescape(m.group(1)).strip()
        label = html.unescape(re.sub(r"<[^>]+>", " ", m.group(2))).strip()
        cm = re.search(r"clarityelections\.com/NJ/([A-Za-z_]+)(?:/(\d+))?", url)
        if cm:
            slug, eid = cm.group(1), cm.group(2)
            name = slug.replace("_", " ")
            found.setdefault(name, {"url": url, "slug": slug, "eid": eid,
                                    "label": label, "host": "clarity"})
            continue
        for c in NJ_COUNTIES:
            if label.lower() == c.lower() and url.startswith("http"):
                found.setdefault(c, {"url": url, "slug": None, "eid": None,
                                     "label": label, "host": "county-site"})
    missing = [c for c in NJ_COUNTIES if c not in found]
    if missing:
        print(f"  ! state page did not yield a link for: {missing}")
    return found


def discover_eid(slug):
    """A county's 11/3/2026 election id, when the state links a bare directory.

    Used for Passaic and Somerset today. NOTE: Somerset's correct id is 127569
    and its contests are titled 'U.S. Representative 7th' / '12th' -- no
    'House' and no 'Congress' token at all, which is why a matcher keyed on
    those words finds nothing there. NJ_build.py's contest regex covers it.
    """
    data, rec, _ = get_json(f"{CLARITY}/NJ/{slug}/elections.json", 60)
    if not isinstance(data, list):
        return None, rec
    for e in data:
        if str(e.get("Date", "")).startswith(ELECTION_DATE):
            rec["discovered_eid"] = e.get("EID")
            return e.get("EID"), rec
    rec["error"] = (f"no election dated {ELECTION_DATE} in "
                    f"{len(data)} listed elections")
    return None, rec


# --------------------------------------------------------------------- main
def main():
    here = os.path.dirname(os.path.abspath(__file__))
    top = os.path.join(here, "_raw", "NJ")
    if "--raw" in sys.argv:
        top = os.path.abspath(sys.argv[sys.argv.index("--raw") + 1])
    now = datetime.datetime.now(datetime.timezone.utc)
    retrieved = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    raw = os.path.join(top, "snapshots", stamp)
    os.makedirs(os.path.join(raw, "clarity_json"), exist_ok=True)
    # cands.txt fallback if pdftotext or the PDF is unavailable this run
    if os.path.exists(os.path.join(top, "cands.txt")):
        shutil.copy2(os.path.join(top, "cands.txt"),
                     os.path.join(raw, "cands.txt"))

    man = {"state": "NJ", "retrieved": retrieved, "election_date": ELECTION_DATE,
           "state_page": STATE_PAGE, "clarity_host": CLARITY,
           "counties": {}, "failures": [], "nj_gov_templated": {},
           "notes": []}

    print(f"NJ_fetch  retrieved={retrieved}")
    print(f"re-reading the state's county directory: {STATE_PAGE}")
    directory = county_directory(raw)
    man["state_page_directory"] = {
        k: {kk: vv for kk, vv in v.items() if kk != "label"}
        for k, v in directory.items()}
    clarity = {k: v for k, v in directory.items() if v["host"] == "clarity"}
    print(f"  state page lists {len(directory)} of {len(NJ_COUNTIES)} counties; "
          f"{len(clarity)} on Clarity")

    # ---- 1. certified candidate list (identity + party authority) ---------
    status, ctype, body = fetch(CANDS_PDF)
    pdf_path = os.path.join(raw, "cands_2026_ushouse.pdf")
    txt_path = os.path.join(raw, "cands.txt")
    if body[:4] == b"%PDF":
        save(pdf_path, body)
        man["cands_pdf"] = {"url": CANDS_PDF, "status": status,
                            "bytes": len(body), "ok": True}
        print(f"  certified candidate list: {len(body):,} bytes")
        if shutil.which("pdftotext"):
            subprocess.run(["pdftotext", "-layout", pdf_path, txt_path],
                           check=True)
            print(f"  -> cands.txt ({os.path.getsize(txt_path):,} bytes)")
        elif os.path.exists(txt_path):
            man["notes"].append("pdftotext missing; reused existing cands.txt")
            print("  ! pdftotext not found -- reusing the existing cands.txt")
        else:
            man["failures"].append("pdftotext missing and no cands.txt on disk; "
                                   "NJ_build.py cannot run")
            print("  ! pdftotext not found and no cands.txt -- build will fail")
    else:
        man["cands_pdf"] = {"url": CANDS_PDF, "status": status,
                            "content_type": ctype, "bytes": len(body),
                            "ok": False}
        if os.path.exists(txt_path):
            man["notes"].append("candidate PDF unavailable; reused cands.txt")
            print(f"  ! candidate list not a PDF (status={status}) -- "
                  f"reusing existing cands.txt")
        else:
            man["failures"].append(f"candidate list unavailable: {status}")
            print(f"  ! candidate list unavailable: {status} {ctype!r}")

    # ---- 2. walk the Clarity counties, serially --------------------------
    print(f"\nwalking {len(clarity)} Clarity counties serially "
          f"(Connection: close)")
    for name in sorted(clarity):
        info = clarity[name]
        slug = info["slug"]
        rec = {"host": "clarity", "slug": slug, "state_page_url": info["url"],
               "eid": info["eid"], "eid_source": "state page", "probes": {}}

        if not rec["eid"]:
            eid, erec = discover_eid(slug)
            rec["probes"]["elections.json"] = erec
            rec["eid"], rec["eid_source"] = eid, f"elections.json {ELECTION_DATE}"
            if not eid:
                rec["error"] = "no election id"
                man["failures"].append(f"{name}: could not resolve an election id")
                man["counties"][name] = rec
                print(f"  {name:<12} ! no election id")
                continue
        eid = rec["eid"]
        base = f"{CLARITY}/NJ/{slug}/{eid}"

        # per-county current_ver.txt is authoritative and WILL bump
        status, ctype, body = fetch(f"{base}/current_ver.txt", 60)
        ver = body.decode("utf-8", "replace").strip()
        rec["probes"]["current_ver.txt"] = {
            "status": status, "bytes": len(body), "value": ver[:40]}
        if not ver.isdigit():
            rec["error"] = f"current_ver.txt not a version: {ver[:40]!r}"
            man["failures"].append(f"{name}: {rec['error']}")
            man["counties"][name] = rec
            print(f"  {name:<12} ! current_ver.txt = {ver[:30]!r}")
            continue
        rec["version"] = ver

        cdir = os.path.join(raw, "clarity_json")
        wanted = {
            "electionsettings": f"{base}/{ver}/json/en/electionsettings.json",
            "summary": f"{base}/{ver}/json/en/summary.json",
            "ALL": f"{base}/{ver}/json/ALL.json",
            "vt": f"{base}/{ver}/json/vt.json",
        }
        for key, url in wanted.items():
            data, prec, body = get_json(url)
            rec["probes"][f"json/{key}"] = prec
            if data is None:
                man["failures"].append(
                    f"{name}: {key}.json -- {prec.get('error')} "
                    f"(status={prec['status']}, ctype={prec['content_type']!r})")
                continue
            save(os.path.join(cdir, f"{slug}.{key}.json"), body)
            if key == "electionsettings":
                rec["site_official"], rec["site_banner"] = \
                    cc.header_status(data)
                ed = (data.get("settings", {})
                          .get("electiondetails", {}))
                got = str(ed.get("electiondate", ""))
                internal = str(ed.get("internalname", ""))
                rec["electiondate"] = got
                rec["internalname"] = internal
                rec["website_updated_at"] = data.get("websiteupdatedat")
                # Cape May mis-entered electiondate as 10/29/2026 for an
                # election whose internalname is '2026 General Election',
                # whose contests are the Nov 3 ballot and whose site updated
                # 11/3/2026 10:47 PM EST. Its elections.json is [], so there
                # is no other id to prefer. Corroborate on internalname rather
                # than dropping a county over a bad metadata field -- but say
                # so every run, loudly, because the other reading of a wrong
                # date is genuinely the wrong election.
                if got != ELECTION_DATE:
                    if re.search(r"2026\s+general", internal, re.I):
                        rec["electiondate_mismatch_accepted"] = True
                        note = (f"{name}: electiondate is {got!r}, not "
                                f"{ELECTION_DATE!r}, but internalname is "
                                f"{internal!r} -- accepted as the 2026 general "
                                f"on that corroboration. VERIFY if this county "
                                f"ever looks wrong.")
                        man["notes"].append(note)
                        print(f"  {name:<12} ~ {note}")
                    else:
                        rec["error"] = (
                            f"electiondate is {got!r}, expected "
                            f"{ELECTION_DATE!r}, and internalname "
                            f"{internal!r} does not say 2026 general")
                        man["failures"].append(f"{name}: {rec['error']}")
            if key == "ALL":
                elems = (data.get("Contests") if isinstance(data, dict)
                         else data) or []
                prec_elems = [e for e in elems
                              if isinstance(e, dict) and str(e.get("A")) != "-1"]
                rec["n_precinct_elements"] = len(prec_elems)
                rec["has_county_aggregate"] = any(
                    isinstance(e, dict) and str(e.get("A")) == "-1"
                    for e in elems)
                # the ONLY detector for suppressed values: the literal string
                rec["protected"] = any(
                    v == "protected" for e in prec_elems
                    for lst in (e.get("V") or []) if isinstance(lst, list)
                    for v in lst)

        # detail.xml: not all counties generate one. It is the sole source of
        # per-precinct under/overvotes and mode splits, which ALL.json lacks.
        status, ctype, body = fetch(f"{base}/{ver}/reports/detailxml.zip", 180)
        drec = {"status": status, "content_type": ctype, "bytes": len(body),
                "first_bytes": body[:2].decode("latin-1", "replace")}
        if body[:2] == b"PK":
            save(os.path.join(raw, f"clarity_{slug}", "detailxml.zip"), body)
            drec["ok"] = True
        else:
            drec["ok"] = False
            drec["note"] = ("no detail report generated for this county "
                            "(expected; ALL.json is the precinct source)")
        rec["probes"]["reports/detailxml.zip"] = drec

        man["counties"][name] = rec
        flag = "  PROTECTED" if rec.get("protected") else ""
        print(f"  {name:<12} eid={eid} ver={ver} "
              f"prec={rec.get('n_precinct_elements', '?'):>5} "
              f"detailxml={'yes' if drec['ok'] else 'no ':>3}{flag} "
              f"banner={rec.get('site_banner')!r}")

    # ---- 3. the non-Clarity counties, recorded not fetched ---------------
    for name, why in NON_CLARITY.items():
        man["counties"].setdefault(name, {
            "host": "county-site", "usable_by_build": False, "reason": why,
            "state_page_url": directory.get(name, {}).get("url")})

    # ---- 4. assert the county set ---------------------------------------
    have = set(man["counties"])
    missing = [c for c in NJ_COUNTIES if c not in have]
    extra = sorted(have - set(NJ_COUNTIES))
    if missing:
        man["failures"].append(f"counties absent from this run: {missing}")
    if extra:
        man["failures"].append(f"unexpected county names: {extra}")

    usable = sorted(c for c, r in man["counties"].items()
                    if r.get("host") == "clarity"
                    and r.get("probes", {}).get("json/ALL", {}).get("ok")
                    and not r.get("protected") and not r.get("error"))
    unusable = sorted(set(NJ_COUNTIES) - set(usable))
    man["counties_usable_by_build"] = usable
    man["counties_not_usable_by_build"] = unusable

    # ---- 5. Mercer: has the suppression lifted? -------------------------
    mer = man["counties"].get("Mercer", {})
    if mer.get("host") == "clarity":
        if mer.get("protected"):
            msg = ("Mercer STILL PROTECTED: every precinct value in ALL.json is "
                   "the literal string 'protected'. Nothing in "
                   "electionsettings.json flags it (precinctdatahidden='0'), so "
                   "the string is the only detector. Excluded by NJ_build.py; "
                   "county totals must NOT be substituted.")
        elif mer.get("probes", {}).get("json/ALL", {}).get("ok"):
            msg = ("Mercer SUPPRESSION HAS LIFTED -- ALL.json now carries real "
                   "integers. Re-run NJ_build.py; it will pick Mercer up and "
                   "NJ's county count should rise from 14 to 15.")
        else:
            msg = f"Mercer ALL.json did not load: {mer.get('error', 'see manifest')}"
        man["mercer_status"] = msg
        print(f"\nMERCER: {msg}")

    # ---- 6. has the Division posted its statewide files yet? ------------
    print(f"\nprobing the Division's templated 2026 paths "
          f"(all 404 as of 2026-11-07; municipality-level, NOT precinct)")
    live = []
    for fn in NJ_TEMPLATED:
        status, ctype, body = fetch(f"{NJ_ASSETS}/{fn}", 60)
        is_pdf = body[:4] == b"%PDF"
        man["nj_gov_templated"][fn] = {
            "status": status, "content_type": ctype, "bytes": len(body),
            "is_pdf": is_pdf}
        if is_pdf:
            live.append(fn)
            save(os.path.join(raw, "nj_gov_2026", fn), body)
    if live:
        man["notes"].append(
            f"Division has posted {len(live)} of {len(NJ_TEMPLATED)} templated "
            f"2026 US House files: {live}. These are MUNICIPALITY-level, not "
            f"precinct -- do not substitute them for precinct data, but they "
            f"are the first statewide control NJ has had, so update "
            f"_status/NJ.json validation and county_level_share from them.")
        print(f"  {len(live)} NOW LIVE: {live}")
        print("  -> municipality-level; use for reconciliation, NOT as precincts")
    else:
        print(f"  none live yet (0 of {len(NJ_TEMPLATED)}); "
              f"county clerks transmit by Nov 23, state certifies Dec 3")

    # ---- 7. manifest + summary ------------------------------------------
    with open(os.path.join(raw, "NJ_fetch_manifest.json"), "w") as fh:
        json.dump(man, fh, indent=1, sort_keys=False)

    print(f"\n{'-' * 68}")
    print(f"usable by NJ_build.py ({len(usable)} of 21): {', '.join(usable)}")
    print(f"NOT usable ({len(unusable)}):")
    for c in unusable:
        r = man["counties"].get(c, {})
        why = (r.get("reason") or r.get("error")
               or ("precinct values suppressed ('protected')"
                   if r.get("protected") else "see manifest"))
        print(f"    {c:<12} {why}")
    if man["failures"]:
        print(f"\n{len(man['failures'])} FAILURE(S):")
        for f in man["failures"]:
            print(f"  ! {f}")
    print(f"\nmanifest: {os.path.join(raw, 'NJ_fetch_manifest.json')}")
    man["request_log"] = cc.LOG
    with open(os.path.join(raw, "NJ_fetch_manifest.json"), "w") as fh:
        json.dump(man, fh, indent=1, sort_keys=False)
    # A county site going dark is news, not a crash: report, exit non-zero.
    if man["failures"]:
        return 1
    with open(os.path.join(top, "LATEST"), "w") as fh:
        fh.write(os.path.relpath(raw, top) + "\n")
    print(f"LATEST -> {os.path.relpath(raw, top)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (cc.ClarityBlocked, cc.ClarityThrottled) as e:
        cc.die_blocked(e, "NJ")
