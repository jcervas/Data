#!/usr/bin/env python3
"""Re-pull Virginia's precinct-level US House results into _raw/VA/.

Run:  python3 -I VA_fetch.py [--raw DIR] [--election SLUG] [--force]

Source: the Virginia Department of Elections election-night reporting site,
https://enr.elections.virginia.gov/results/public/virginia/elections/2026-November-General
(vendor: Enhanced Voting). results.elections.virginia.gov and
enr.elections.virginia.gov both 302 to the informational site; the live app and
its API live on the enr host.

WHAT THIS SCRIPT RE-READS RATHER THAN HARD-CODES
------------------------------------------------
Nothing in a path here is guessable, so every id is read back out of a prior
response on each run:

  * the two GUIDs in the statewide CSV export URL
    (/cdn/results/<jurisdictionGuid>/Election%20Results_<reportGuid>.csv) come
    from `jurisdictions/virginia` and from `publicReportCategories` in the
    election JSON. Both change whenever ELECT regenerates the report.
  * the 11 statewide House ballot-item ids come from the statewide /data call.
  * the 145 locality-contest pairs -- each locality's `shortName` plus the
    `parentBallotItemId` that identifies the same contest at locality scope --
    come from each statewide contest's `breakdownResults`. There is no way to
    derive a locality ballot-item id from the statewide one.
  * each locality's county FIPS comes from `mapFeatureId` in
    `jurisdictions/virginia`.

HARD-CODED, AND WHY
-------------------
  * ELECTION ("2026-November-General"): the publicElectionId, which is also in
    the page URL. Override with --election. The script asserts the returned
    electionDate is 2026-11-03 so a wrong slug fails loudly instead of
    silently fetching another election.
  * CENSUS_FIPS: a static Census 2020 reference file, not an election artifact.
    It is the authoritative check that the ENR's mapFeatureId values really are
    COUNTYFP for all 95 counties and all 38 independent cities.

PRECINCT DETAIL IS AT LOCALITY SCOPE ONLY. The statewide /data call returns
`precincts: []` and the statewide ballot-item id returns
`ballotItemWithBreakdown: null` when passed to a locality -- both look like "no
precinct data exists" and are not. That is why this script makes 145 calls.

ALSO FETCHED, as cross-checks the build does not depend on:
  * export-2026-November-General.json (27 MB) -- the whole-state bulk export.
    `jurisdiction.mediaExportPath` is null for Virginia, which looks like "no
    bulk export," but the file sits at the conventional
    /cdn/results/<lowercase shortName>/export-<publicElectionId>.json anyway
    (the same trap documented for Idaho). It carries localResults[] keyed by
    3-digit COUNTYFP, with both locality-level groupResults and
    ballotOptions[].precinctResults[]. VA_build.py cross-checks against it.
  * Election Turnout and EnrAbsenteeRawCSV, the other two published reports.

Re-runnable: existing files are kept unless --force, so a re-run after
certification can be diffed against the election-night snapshot. Prefer a
NEW --raw directory per pull (e.g. _raw/VA/2026-11-26) over --force, which
overwrites; copy VA_known_residuals.json into it for VA_build.py.
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "https://enr.elections.virginia.gov"
API = HOST + "/results/public/api"
ELECTION = "2026-November-General"
ELECTION_DATE = "2026-11-03"
JURISDICTION = "virginia"
CENSUS_FIPS = ("https://www2.census.gov/geo/docs/reference/codes2020/"
               "national_county2020.txt")
UA = {"User-Agent": "Mozilla/5.0 (compatible; election-data-collection/1.0)"}


def fetch(url, dest, force=False, tries=4, as_json=True):
    """GET url to dest. Returns parsed JSON (or None for binary)."""
    if os.path.exists(dest) and os.path.getsize(dest) > 200 and not force:
        return json.load(open(dest, encoding="utf-8")) if as_json else None
    last = None
    for attempt in range(tries):
        time.sleep(1.1)      # serial, >= 1 s between requests (2026-11-26)
        try:
            with urllib.request.urlopen(
                    urllib.request.Request(url, headers=UA), timeout=180) as r:
                body = r.read()
                code = r.status
            if not body.strip():
                raise ValueError("empty body")
            if as_json:
                # parse before writing: Azure blob 404s are XML served happily
                parsed = json.loads(body.decode("utf-8"))
            elif body.lstrip()[:1] == b"<":
                raise ValueError("body is XML/HTML, not the expected file "
                                 f"(first 120 bytes: {body[:120]!r})")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(body)
            print(f"  HTTP {code} {os.path.basename(dest)}  {len(body):,} bytes "
                  f"first {body[:1]!r}")
            return parsed if as_json else None
        except Exception as exc:                       # noqa: BLE001
            last = exc
            time.sleep(2 + 3 * attempt)
    sys.exit(f"FAILED {url}\n  {last}")


EN = lambda l: next((x["text"] for x in l if x.get("languageId") == "en"),
                    l[0]["text"]) if l else None


def latest_pull(base):
    """Newest dated pull directory under _raw/VA (2026-11-26, then
    2026-12-07T150000Z style); None if there is none."""
    ds = sorted(d for d in os.listdir(base)
                if re.match(r"^\d{4}-\d{2}-\d{2}", d)
                and os.path.exists(os.path.join(base, d, "api", "state_data.json")))
    return os.path.join(base, ds[-1]) if ds else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(HERE, "_raw", "VA"))
    ap.add_argument("--election", default=ELECTION)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--all-reports", action="store_true",
                    help="also fetch the Election Change Log (147 MB)")
    ap.add_argument("--skip-bulk", action="store_true",
                    help="skip the 27 MB cross-check export")
    ap.add_argument("--new-dir", action="store_true",
                    help="write into a fresh _raw/VA/<YYYY-MM-DDTHHMMSSZ>/ "
                         "(nothing earlier is overwritten), seeded with "
                         "VA_known_residuals.json from the newest earlier "
                         "pull; VA_build.py --latest reads it")
    a = ap.parse_args()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if a.new_dir:
        base = os.path.join(HERE, "_raw", "VA")
        prior = latest_pull(base)
        a.raw = os.path.join(base, time.strftime("%Y-%m-%dT%H%M%SZ", time.gmtime()))
        os.makedirs(a.raw, exist_ok=False)
        src = os.path.join(prior or base, "VA_known_residuals.json")
        shutil.copy2(src, os.path.join(a.raw, "VA_known_residuals.json"))
        print(f"new pull dir {a.raw}; residuals seeded from {src}")
    raw, eid, force = a.raw, a.election, a.force
    api_dir = os.path.join(raw, "api")
    os.makedirs(api_dir, exist_ok=True)
    A = lambda n: os.path.join(api_dir, n)

    print("1. jurisdiction + election metadata")
    jur = fetch(f"{API}/jurisdictions/{JURISDICTION}",
                A("jurisdictions_virginia.json"), force)
    n_loc = len(jur["childLocalities"])
    if n_loc != 133:
        sys.exit(f"expected 133 Virginia localities (95 counties + 38 "
                 f"independent cities), got {n_loc}")
    fips = {c["shortName"]: c["mapFeatureId"] for c in jur["childLocalities"]}
    if len(set(fips.values())) != 133:
        sys.exit("mapFeatureId values are not unique across localities")

    elect = fetch(f"{API}/elections/{JURISDICTION}/{eid}", A("election.json"),
                  force)
    if elect.get("electionDate") != ELECTION_DATE:
        sys.exit(f"election {eid} has electionDate "
                 f"{elect.get('electionDate')!r}, expected {ELECTION_DATE} -- "
                 f"wrong publicElectionId?")
    print(f"   {EN(elect['name'])}  asOf={elect.get('asOf')}  "
          f"official={elect.get('isOfficialResults')}")
    if not elect.get("includePrecinctResults"):
        sys.exit("includePrecinctResults is false -- precinct detail has been "
                 "withdrawn from this feed; stop and re-read the site")

    print("2. published reports (GUIDs re-read from publicReportCategories)")
    jur_guid = jur.get("id") or elect["jurisdictionId"]
    reports = []
    for cat in (elect.get("publicReportCategories") or []):
        for rep in (cat.get("reports") or []):
            reports.append(rep["blobName"])
    if not any(b.startswith("Election Results") for b in reports):
        sys.exit("no 'Election Results' report in publicReportCategories -- "
                 "the statewide precinct CSV export is gone; VA_build.py needs "
                 "it for the state's own PrecinctId codes")
    report_urls = {}
    for blob in reports:
        if blob.startswith("Election Change Log") and not a.all_reports:
            # 147 MB on 2026-11-26 and not read by VA_build.py; skipped on a
            # Drive-synced tree unless --all-reports.
            print(f"  skipping {blob} (--all-reports to fetch it)")
            continue
        # local name is stable across regenerations; the URL's GUID is not
        stem = blob.split("_")[0].replace(" ", "_")
        url = f"{HOST}/cdn/results/{jur_guid}/{urllib.request.quote(blob)}"
        report_urls[stem] = url
        fetch(url, os.path.join(raw, f"{stem}.csv"), force, as_json=False)
    json.dump(report_urls, open(os.path.join(raw, "report_urls.json"), "w"),
              indent=2)

    print("3. statewide US House contests")
    state = fetch(f"{API}/elections/{JURISDICTION}/{eid}/data",
                  A("state_data.json"), force)
    house = [b for b in state["ballotItems"]
             if "House of Representatives" in EN(b["name"])]
    if len(house) != 11:
        sys.exit(f"expected 11 US House contests, found {len(house)}")

    pairs = []
    published = {}
    for b in house:
        d = fetch(f"{API}/elections/{JURISDICTION}/{eid}/data/ballot-item/{b['id']}",
                  A(f"state_bi_{b['id']}.json"), force)
        bw = d["ballotItemWithBreakdown"]
        if bw is None:
            sys.exit(f"ballotItemWithBreakdown is null for {b['id']}")
        published[EN(bw["name"])] = bw["voteTotal"]
        for br in bw["breakdownResults"]:
            sn = br["locality"]["shortName"]
            if sn not in fips:
                sys.exit(f"locality {sn!r} is not in jurisdictions/virginia")
            pairs.append((sn, br["parentBallotItemId"]))
    print(f"   {len(pairs)} locality-contest pairs")

    print("4. precinct detail, locality scope (the statewide call has none)")
    for i, (sn, bid) in enumerate(pairs, 1):
        d = fetch(f"{API}/elections/{sn}/{eid}/data/ballot-item/{bid}",
                  A(f"loc_{sn}_{bid}.json"), force)
        if d.get("ballotItemWithBreakdown") is None:
            sys.exit(f"no ballotItemWithBreakdown for {sn}/{bid} -- a "
                     f"statewide ballot-item id passed to a locality returns "
                     f"null; check parentBallotItemId")
        if i % 25 == 0 or i == len(pairs):
            print(f"   {i}/{len(pairs)}")

    print("5. reference + cross-check artifacts")
    fetch(CENSUS_FIPS, os.path.join(raw, "census_national_county2020.txt"),
          force, as_json=False)
    if not a.skip_bulk:
        # mediaExportPath is null for VA, yet the conventional path serves a
        # full 27 MB export. Lowercase shortName; /cdn/results/Virginia/ 404s.
        fetch(f"{HOST}/cdn/results/{jur['shortName'].lower()}/export-{eid}.json",
              os.path.join(raw, f"export-{eid}.json"), force)

    json.dump({"started": started,
               "retrieved": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "election_asOf": elect.get("asOf"),
               "isOfficialResults": elect.get("isOfficialResults"),
               "publishVersionId": elect.get("publishVersionId")},
              open(os.path.join(raw, "fetch_manifest.json"), "w"), indent=1)
    print("\ndone. published district totals read from this pull:")
    cd_of = lambda s: int(re.search(r"\((\d+)", s).group(1))
    for name in sorted(published, key=cd_of):
        print(f"   {name:<48} {published[name]:>9,}")
    print(f"   {'TOTAL':<48} {sum(published.values()):>9,}")
    print(f"\nraw dir: {raw}\nnext:    python3 -I VA_build.py "
          f"--raw {raw} --out <dir>")


if __name__ == "__main__":
    main()
