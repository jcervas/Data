#!/usr/bin/env python3
"""VT 2026 US House: pull the SoS election-night JSON into _raw/VT, re-runnably.

Usage:  python3 -I VT_fetch.py <RAW_DIR>          # e.g. _raw/VT
        python3 -I VT_fetch.py <RAW_DIR> --no-census   # reuse a local Census file

Writes a timestamped snapshot directory under <RAW_DIR> and prints the
VT_build.py command to run against it.  Nothing already in <RAW_DIR> is
overwritten, so the canvassed pull diffs cleanly against this one.

WHY THIS SCRIPT IS MANDATORY FOR VERMONT
----------------------------------------
Every data path Vermont serves is TIMESTAMPED and changes on every refresh of
the results portal.  Today's federal file is

    elections/68d61e96-...-f-20261107164314.json

and that exact URL is dead the moment the state pushes the next update.  A
recorded data URL therefore goes stale; the only durable thing is the manifest
chain, which this script re-reads from the top on every run:

    1. https://electionresults.vermont.gov/           (the Angular portal)
         -> the <script> tag names a HASHED bundle, main-<hash>.js.  The hash
            changes whenever the state redeploys the app, so the bundle
            filename must be DISCOVERED from the page, never hard-coded.
    2. main-<hash>.js
         -> the compiled environment object gives
            baseUrl           = https://static.electionresults.vermont.gov
            electionsEndpoint = elections/elections.json
            reportEndPoint    = https://api.electionresults.vermont.gov/api
    3. {baseUrl}/{electionsEndpoint}
         -> catalog of every election with its GUID.  The 2026 general is
            68d61e96-1d28-4210-8c1d-8e90512ae105, but the GUID is RESOLVED by
            matching the 2026 statewide general in the catalog rather than
            hard-coded, so this script keeps working for later elections.
    4. {baseUrl}/elections/{guid}.json
         -> the per-election manifest.  Its federal / stateWide / senate /
            house / county / town / turnOut keys each hold a timestamped path.
            THIS FILE MUST BE RE-READ BEFORE EVERY PULL.  (Paths use Windows
            backslashes; normalize them.)

DO NOT "SIMPLIFY" THIS TO THE XLSX EXPORT
-----------------------------------------
The portal's FEDERAL -> CONTEST DETAILS tab has an EXPORT XLSX button, and it
is tempting.  Do not use it: that table collapses every minor candidate into a
single "Others" column (Town | Rep District | Sen District | Balint | Malloy |
Seymour | Others | Total).  The JSON fetched here is strictly richer -- it
carries every ballot candidate AND every individually tallied write-in name,
plus overvotes and blank votes per reporting unit.

The REPORTS tab is backed by
    POST https://api.electionresults.vermont.gov/api/Report/GetReport
    POST https://api.electionresults.vermont.gov/api/Report/GetCanvasReport
and returns XLSX/PDF, but it was DISABLED for this election
(manifest report.isEnable == false).  This script probes it every run and says
so if it turns on -- a canvass report would be the official artifact to add.

WHAT IS VERIFIED (content, not HTTP status)
-------------------------------------------
An empty-but-well-formed 200 is treated as a failure.  Each pull must satisfy:
  * exactly one federal office, (4, 'REPRESENTATIVE TO CONGRESS')
  * 247 towns and 283 sub-town reporting units
  * the reporting-unit key is the TRIPLE (townId, repDistrict, senateDistrict)
  * the town -> county crosswalk agrees across two independent state files
  * ballots cast per town equal the separate turnout feed, all 247 towns
  * the Census county file carries all 14 Vermont counties
Fetches are SERIAL.
"""
import collections
import datetime
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request

PORTAL = "https://electionresults.vermont.gov/"
CENSUS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
              "national_county2020.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PAUSE = 1.0          # serial, polite
N_TOWNS = 247
N_UNITS = 283

# The 9 unorganized towns and gores.  Vermont lists them as separate entities
# in the manifest's `unorganisedTowns`, but they appear in NO reporting unit
# and cast NO votes -- they are absent from the results by the source's own
# accounting, not dropped by us.  Asserted below, not left as prose.
UNORGANIZED = [
    "AVERILL (UNORGANIZED)", "AVERY'S GORE (UNORGANIZED)",
    "BUEL'S GORE (UNORGANIZED)", "FERDINAND (UNORGANIZED)",
    "GLASTENBURY (UNORGANIZED)", "LEWIS (UNORGANIZED)",
    "SOMERSET (UNORGANIZED)", "WARREN'S GORE (UNORGANIZED)",
    "WARNER'S GRANT (UNORGANIZED)",
]
# Essex Junction City incorporated in 2022 and is a 247th town DISTINCT from
# Essex Town.  That is why the town count is 247 and not the 246 often quoted.
DISTINCT_TOWNS = ("ESSEX JUNCTION CITY", "ESSEX TOWN")


def get(url, what, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        ctype = r.headers.get("Content-Type", "")
    # Check content, not just status: the CDN happily serves 200 + an HTML
    # "WebContentNotFound" page, and a truncated push is a well-formed 200.
    if not body or len(body) < 64:
        raise IOError("%s: empty/short response (%d bytes) from %s"
                      % (what, len(body), url))
    if b"WebContentNotFound" in body[:400] or b"<!DOCTYPE html" in body[:200]:
        if not url.endswith("/"):
            raise IOError("%s: got an HTML error page from %s (Content-Type "
                          "%s) -- check the manifest, not the status code"
                          % (what, url, ctype))
    print("    %-26s %8d bytes  %s" % (what, len(body), ctype))
    time.sleep(PAUSE)
    return body


def get_json(url, what):
    return json.loads(get(url, what).decode("utf-8"))


def main():
    raw = sys.argv[1]
    want_census = "--no-census" not in sys.argv[2:]
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    snap = os.path.join(raw, stamp)
    os.makedirs(snap, exist_ok=True)
    saved = {}

    def save(name, body):
        path = os.path.join(snap, name)
        with open(path, "wb") as fh:
            fh.write(body)
        saved[name] = path

    # --- 1. the portal page: discover the HASHED bundle name --------------
    print("[1] portal")
    html = get(PORTAL, "index.html").decode("utf-8", "replace")
    m = re.search(r'src="(main-[A-Za-z0-9]+\.js)"', html)
    assert m, ("could not find the main-<hash>.js bundle in the portal HTML; "
               "the app was redeployed with a different tag shape")
    bundle = m.group(1)
    print("    bundle (hashed, discovered):", bundle)

    # --- 2. the bundle: baseUrl / electionsEndpoint / reportEndPoint ------
    print("[2] bundle config")
    js = get(PORTAL + bundle, bundle).decode("utf-8", "replace")
    cfg = {}
    for key in ("baseUrl", "electionsEndpoint", "reportEndPoint"):
        mm = re.search(key + r'\s*:\s*"([^"]+)"', js)
        assert mm, "no %s in %s" % (key, bundle)
        cfg[key] = mm.group(1)
    base = cfg["baseUrl"].rstrip("/")
    print("    baseUrl           =", base)
    print("    electionsEndpoint =", cfg["electionsEndpoint"])
    print("    reportEndPoint    =", cfg["reportEndPoint"])

    # --- 3. the catalog: RESOLVE the GUID, do not hard-code it ------------
    print("[3] election catalog")
    cat_url = "%s/%s" % (base, cfg["electionsEndpoint"].lstrip("/"))
    cat_body = get(cat_url, "elections.json")
    catalog = json.loads(cat_body.decode("utf-8"))
    save("elections_catalog.json", cat_body)
    hits = [e for e in catalog
            if e.get("electionYear") == 2026
            and e.get("isStateWideElection") and e.get("isGeneralElection")
            and e.get("electionTypeCode") == "G"
            and e.get("electionCategoryCode") == "S"]
    assert len(hits) == 1, ("expected exactly one 2026 statewide general in "
                            "the catalog, got %d: %r"
                            % (len(hits), [h.get("electionName") for h in hits]))
    guid = hits[0]["electionGuid"]
    print("    resolved: %s  %s  (official=%s)"
          % (guid, hits[0]["electionName"], hits[0].get("isOfficial")))

    # --- 4. the manifest: timestamped paths, re-read every run ------------
    print("[4] election manifest (timestamped paths live here)")
    man_url = "%s/elections/%s.json" % (base, guid)
    man_body = get(man_url, "manifest")
    man = json.loads(man_body.decode("utf-8"))
    save("election_index.json", man_body)
    paths = {}
    for key in ("federal", "stateWide", "senate", "house", "county", "town",
                "turnOut"):
        node = man.get(key) or {}
        if node.get("isEnable") and node.get("path"):
            paths[key] = node["path"].replace("\\", "/")
            print("    %-10s %s" % (key, paths[key]))
    for key in ("federal", "county", "turnOut"):
        assert key in paths, "manifest has no enabled %s feed" % key

    # --- 5. the three feeds the build actually uses, SERIALLY -------------
    # federal  = the US House contest by reporting unit (the results)
    # county   = county contests by town; an INDEPENDENT town -> county map
    # turnOut  = ballots cast per town; independently verifies all 247 towns
    print("[5] data feeds (serial)")
    want = {"federal": "vt2026_f.json", "county": "vt2026_cty.json",
            "turnOut": "vt2026_turnout.json"}
    data = {}
    for key, name in want.items():
        body = get("%s/%s" % (base, paths[key]), name)
        data[key] = json.loads(body.decode("utf-8"))
        save(name, body)

    # --- 6. Census county FIPS, taken BY NAME (never from the state's ids)
    print("[6] Census county FIPS")
    cname = "census_national_county2020.txt"
    if want_census:
        body = get(CENSUS_URL, cname)
    else:
        with open(os.path.join(raw, cname), "rb") as fh:
            body = fh.read()
        print("    reused local copy (%d bytes)" % len(body))
    vt_rows = [ln for ln in body.decode("utf-8").splitlines()
               if ln.startswith("VT|")]
    assert len(vt_rows) == 14, "Census file has %d VT counties" % len(vt_rows)
    save(cname, body)

    # --- 7. verify CONTENT -----------------------------------------------
    print("[7] verification")
    fed = data["federal"]
    offices = [(o["oid"], o["on"]) for d in fed["d"] for o in d["o"]]
    assert offices == [(4, "REPRESENTATIVE TO CONGRESS")], offices
    contest = fed["d"][0]["o"][0]
    units = [e for e in contest["cs"] if e["tid"] != 0]
    sw = [e for e in contest["cs"] if e["tid"] == 0]
    assert len(sw) == 1 and sw[0]["tn"] == "STATE WIDE", "no STATE WIDE row"
    sw = sw[0]
    assert len(units) == N_UNITS, "%d reporting units, expected %d" % (
        len(units), N_UNITS)
    assert sw["sc"] > 0 and any(e["sc"] > 0 for e in units), \
        "well-formed but empty: every vote total is zero"

    # TRAP 1 -- the reporting-unit key is a TRIPLE, not a pair.
    # Colchester's CHITTENDEN-20 appears twice under two DIFFERENT senate
    # districts (GRAND ISLE_ and CHITTENDEN-CENTRAL_).  Keying on
    # (town, repDistrict) silently drops one of them -- 327 ballots in the
    # 2026-11-07 pull.  The triple must be unique; the pair need not be.
    triples = [(e["tid"], e["repd"], e["send"]) for e in units]
    assert len(set(triples)) == len(units), \
        "the (town, repDistrict, senateDistrict) triple is NOT unique"
    pairs = {(t, r) for t, r, _ in triples}
    if len(pairs) < len(triples):
        seen, dropped = set(), 0
        for e in units:
            k = (e["tid"], e["repd"])
            if k in seen:
                dropped += e["sc"]
            seen.add(k)
        print("    TRAP 1 live: %d units collapse to %d (town, repDistrict) "
              "pairs; a pair join would drop %d ballots"
              % (len(triples), len(pairs), dropped))
        assert dropped > 0
    else:
        print("    TRAP 1 gone this pull: pair == triple (still key on the "
              "triple -- the source has reintroduced it before)")

    # the manifest's own townDistricts table must describe exactly these units
    td = man["townDistricts"]
    assert len(td) == N_UNITS, "townDistricts has %d rows" % len(td)
    td_keys = {(t["townId"], t["repDistrict"], t["senateDistrict"])
               for t in td}
    assert td_keys == set(triples), \
        "reporting units and townDistricts describe different geographies"

    # TRAP 2 -- the town -> county crosswalk comes from the STATE's own files,
    # two independent ways, and they must agree.  Leg A: townDistricts carries
    # countyId/countyName for all 283 units.  Leg B: the county-contest feed
    # tags every town row with ctyid/ctyn.  FIPS are then taken BY NAME from
    # the Census file -- never computed from the state's ctyid 1-14 (they do
    # happen to line up with 50001-50027 odd, which is exactly the kind of
    # arithmetic that is right until it isn't).
    leg_a = {}
    for t in td:
        prev = leg_a.setdefault(t["townId"], t["countyName"])
        assert prev == t["countyName"], ("townDistricts puts town %d in two "
                                         "counties" % t["townId"])
    leg_b = {}
    for c in data["county"]["d"][0]["co"]:
        for s in c["cs"]:
            if s["tn"] == "County Wide":
                continue
            prev = leg_b.setdefault(s["tid"], s["ctyn"])
            assert prev == s["ctyn"], ("county feed puts town %d in two "
                                       "counties" % s["tid"])
    assert leg_a == leg_b, "the two state crosswalks DISAGREE: %r" % (
        {k: (leg_a.get(k), leg_b.get(k)) for k in set(leg_a) | set(leg_b)
         if leg_a.get(k) != leg_b.get(k)},)
    assert len(leg_a) == N_TOWNS, "%d towns, expected %d" % (
        len(leg_a), N_TOWNS)
    census_names = {r.split("|")[4][:-len(" County")].upper()
                    for r in vt_rows}
    missing = set(leg_a.values()) - census_names
    assert not missing, "county names absent from the Census file: %r" % missing
    print("    TRAP 2 ok: both state crosswalks agree on all %d towns; all "
          "%d county names resolve in the Census file"
          % (len(leg_a), len(set(leg_a.values()))))

    # TRAP 3 -- name collisions require SUMMING, not picking.  The same
    # candidate STRING can appear twice in one town under different candidate
    # ids: Burlington has a write-in "GERALD MALLOY" beside ballot candidate
    # Malloy, and Rutland City has a write-in "BECCA BALINT" plus two separate
    # "FICTIOUS" write-in records.  Aggregation is by
    # (unit, candidate string, party) and the parts are summed.  The invariant
    # asserted here is that aggregating is LOSSLESS.
    tname = {t["townId"]: t["townName"] for t in td}
    raw_total, col = 0, collections.defaultdict(set)
    agg = collections.Counter()
    for e in units:
        for c in e["rc"]:
            raw_total += c["vc"]
            agg[(e["tid"], c["cn"], "BALLOT")] += c["vc"]
            col[(e["tid"], c["cn"])].add(c["cid"])
        for c in e["wc"]:
            raw_total += c["vc"]
            agg[(e["tid"], c["cn"], "WRITEIN")] += c["vc"]
            col[(e["tid"], c["cn"])].add(c["cid"])
    assert sum(agg.values()) == raw_total, \
        "aggregation lost votes -- a collision was picked instead of summed"
    dups = {k: v for k, v in col.items() if len(v) > 1}
    if dups:
        print("    TRAP 3 live: %d (town, candidate string) pairs carry "
              "multiple candidate ids -- summed, not picked:" % len(dups))
        for (tid, cn), cids in sorted(dups.items(),
                                      key=lambda x: tname.get(x[0][0], "")):
            print("        %-18s %-16s cids %s"
                  % (tname.get(tid, tid), cn, sorted(cids)))
    else:
        print("    TRAP 3 gone this pull: no collisions (keep summing anyway)")

    # ballots cast per town must equal the separate turnout feed
    tvc = {t["tid"]: t["tvc"] for t in data["turnOut"]["d"]}
    assert len(tvc) == N_TOWNS, "turnout feed has %d towns" % len(tvc)
    sc = collections.Counter()
    for e in units:
        sc[e["tid"]] += e["sc"]
    assert dict(sc) == tvc, "ballots cast disagree with the turnout feed: %r" % (
        {k: (sc.get(k), tvc.get(k)) for k in set(sc) | set(tvc)
         if sc.get(k) != tvc.get(k)},)
    print("    turnout cross-check ok: ballots cast match for all %d towns"
          % N_TOWNS)

    # the 9 unorganized towns and gores: listed, but in NO reporting unit and
    # casting NO votes.  Absent by the source's own accounting.
    uo = {t["townName"] for t in man.get("unorganisedTowns", [])}
    for name in UNORGANIZED:
        assert name in uo, "%s is no longer in unorganisedTowns" % name
    uo_ids = {t["townId"] for t in man["unorganisedTowns"]}
    assert not (uo_ids & set(leg_a)), \
        "an unorganized town/gore now has a reporting unit -- it must be " \
        "carried into the CSV rather than left out"
    for name in DISTINCT_TOWNS:
        assert name in set(tname.values()), "%s missing from the towns" % name
    print("    %d unorganized towns/gores present in the manifest, in 0 "
          "reporting units, 0 votes" % len(uo))
    print("    %s and %s both present -> the count is %d towns, not 246"
          % (DISTINCT_TOWNS[0], DISTINCT_TOWNS[1], N_TOWNS))

    # statewide published figures, for the record
    total = sw["sc"]
    print("    statewide: Total Votes Cast %d, overvotes %d, blank votes %d"
          % (total, sw["sv"], sw["bv"]))
    for c in sorted(sw["rc"], key=lambda x: -x["vc"]):
        print("        %-26s %-12s %7d" % (c["cn"], c["pn"], c["vc"]))

    # --- 8. probe the REPORTS tab ----------------------------------------
    print("[8] REPORTS tab probe")
    rep = (man.get("report") or {})
    print("    manifest report.isEnable =", rep.get("isEnable"))
    for ep in ("Report/GetReport", "Report/GetCanvasReport"):
        url = cfg["reportEndPoint"].rstrip("/") + "/" + ep
        try:
            req = urllib.request.Request(
                url, data=b"{}", method="POST",
                headers={"User-Agent": UA,
                         "Content-Type": "application/json; charset=utf-8"})
            with urllib.request.urlopen(req, timeout=60) as r:
                print("    %s -> HTTP %d (%s)"
                      % (ep, r.status, r.headers.get("Content-Type")))
        except urllib.error.HTTPError as e:
            print("    %s -> HTTP %d (expected while the tab is off)"
                  % (ep, e.code))
        except Exception as e:                       # network, TLS, timeout
            print("    %s -> unreachable: %s" % (ep, e))
        time.sleep(PAUSE)
    if rep.get("isEnable"):
        print("    *** REPORTS IS NOW ON: an official canvass report (XLSX/"
              "PDF) is available. Capture it -- it supersedes this JSON. ***")

    # --- 9. provenance ----------------------------------------------------
    prov = {
        "state": "VT",
        "retrieved": datetime.datetime.now(datetime.timezone.utc)
                     .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "portal_url": PORTAL,
        "bundle": bundle,
        "base_url": base,
        "catalog_url": cat_url,
        "election_guid": guid,
        "election_name": hits[0]["electionName"],
        "official": bool(hits[0].get("isOfficial")),
        "manifest_url": man_url,
        "manifest_last_updated": man.get("lastUpdatedDate"),
        "towns_reporting": man.get("townsReportingFormat"),
        "report_is_enable": rep.get("isEnable"),
        "source_url": "%s/%s" % (base, paths["federal"]),
        "feed_urls": {k: "%s/%s" % (base, v) for k, v in paths.items()},
        "census_url": CENSUS_URL if want_census else "local copy",
        "n_towns": len(leg_a),
        "n_units": len(units),
        "total_votes": total,
    }
    with open(os.path.join(snap, "provenance.json"), "w",
              encoding="utf-8") as fh:
        json.dump(prov, fh, indent=2)
        fh.write("\n")

    # a stable pointer to the newest snapshot; snapshots are never overwritten
    link = os.path.join(raw, "latest")
    if os.path.islink(link) or os.path.exists(link):
        if os.path.islink(link):
            os.unlink(link)
        else:
            shutil.rmtree(link) if os.path.isdir(link) else os.remove(link)
    os.symlink(stamp, link)

    print("\nsnapshot: %s" % snap)
    print("files:    %s" % ", ".join(sorted(saved) + ["provenance.json"]))
    print("\nnext:")
    print('  python3 -I VT_build.py "%s" .' % snap)
    print("  python3 -I validate.py VT")
    print("\nVT_build.py reads provenance.json from the snapshot for")
    print("source_url/retrieved, so the CSV records the timestamped path that")
    print("was actually live for this pull.  Expect ONE validate warning:")
    print("whitespace in `candidate` -- the write-in strings 'MOLLY GRAY ' and")
    print("'KEITH MARINO ' are kept verbatim as provenance.  Do not strip them.")


if __name__ == "__main__":
    main()
