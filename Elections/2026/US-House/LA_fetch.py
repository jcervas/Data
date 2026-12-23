#!/usr/bin/env python3
"""Re-pull Louisiana's precinct-level US House results into _raw/LA/<yyyyMMdd>/.

THE ENDPOINT
------------
The SoS voter portal serves a text-based results SPA at

    https://voterportal.sos.la.gov/static/<YYYY-MM-DD>

whose page <head> inlines its own configuration:

    dataUrl: '/ElectionResults/ElectionResults/Data'

Every data file is one GET against that path with a ?blob= query:

    GET https://voterportal.sos.la.gov/ElectionResults/ElectionResults/Data?blob=<path>

No auth, no cookie, no referer, no viewstate. Blob paths below the election
level are prefixed with the election date rendered as a yyyyMMdd folder (the
app's own `prefixWithDateFolder`), so 2026-11-03 -> "20261103/".

The precinct-level export is NOT part of the app's data layer -- it is built by
`getCsvFilePath()` in the /bundles/staticresults JS bundle:

    <yyyyMMdd>/csv/ByPrecinct_<raceId>.csv     one file per race, statewide
    <yyyyMMdd>/csv/ByParish_<raceId>.csv       the same, aggregated to parish

Six fetches cover a Louisiana general for US House. Both exports are WIDE:
one column per candidate, with the candidate's party in the header string.

DEAD END -- do not re-explore: the S3 bucket
s3-us-west-2.amazonaws.com/mediaresults.sos.la.gov serves only one
human-readable .xlsx per election
(HumanReadableElectionResults/<yyyyMMdd>/Election+Results+(MM-DD-YYYY).xlsx)
and returns 403 AccessDenied for ListBucket. It carries nothing the CSV
exports do not, in a worse format. The portal's per-parish JSON
(<yyyyMMdd>/VotesRaceByPrecinct/Votes_<raceId>_<parishId>.htm) is the same
numbers one parish at a time -- more requests, no extra information.

NOTHING IS HARD-CODED PER ELECTION
----------------------------------
The election date is an argument; the yyyyMMdd blob folder is derived from it;
and the race ids are RE-READ from <yyyyMMdd>/ElectionRaces.htm on every run.
Louisiana's majority-vote system sends races that clear no 50% majority to a
December runoff, which is a separate election with its own date AND its own
race ids -- 2026-11-03 used CD1=70195 ... CD6=70200 and the 2026-12-12 runoff
will not. Never hard-code them.

Run:
    python3 -I LA_fetch.py                 # defaults to 2026-11-03
    python3 -I LA_fetch.py 2026-12-12      # the CD5/CD6 runoff
    python3 -I LA_fetch.py 2026-12-12 --outdir /somewhere/else

Writes, into _raw/LA/<yyyyMMdd>/:
    ElectionDates.json  ElectionRaces.json
    RacesCandidates_Multiparish.json   candidate ids, names, CanHaveRunoff
    Votes_Multiparish.json             race-level totals + Outcome, the control
    ParishesInElection.json
    ByPrecinct_<raceId>.csv  ByParish_<raceId>.csv   per US House race
    fetch_manifest.json                what was fetched, when, and how big
and, into _raw/LA/ (state-level, not per-election):
    national_county2020_LA.txt         Census parish FIPS, for LA_build.py

Then:  python3 -I LA_build.py _raw/LA/<yyyyMMdd> LA_2026_house_precinct.csv
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import time
import shutil
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "LA")

HOST = "https://voterportal.sos.la.gov"
DATA = HOST + "/ElectionResults/ElectionResults/Data"
CENSUS = ("https://www2.census.gov/geo/docs/reference/codes2020/"
          "national_county2020.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# "U. S. Representative -- 1st Congressional District" -> 1.  The office level
# is checked separately; this is what carries the district number.
CD_RE = re.compile(r"(\d+)\s*(?:st|nd|rd|th)\s+Congressional\s+District",
                   re.IGNORECASE)
US_REP_RE = re.compile(r"^U\.?\s*S\.?\s+Representative", re.IGNORECASE)


def blob_url(path):
    return DATA + "?blob=" + urllib.parse.quote(path, safe="/")


def get(url, what):
    time.sleep(1.0)                     # serial, >= 1 s between requests
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = r.read()
            ctype = r.headers.get("Content-Type", "")
            print("    %s %s %d B first=%r  %s" % (r.status, ctype, len(body),
                                                  body[:1], what))
    except urllib.error.HTTPError as e:
        raise SystemExit("%s: HTTP %s for %s" % (what, e.code, url))
    except urllib.error.URLError as e:
        raise SystemExit("%s: %s for %s" % (what, e.reason, url))
    # Check Content-Type, not just status: this host answers 200 + an HTML
    # error page for a blob that does not exist.
    if "html" in ctype.lower():
        raise SystemExit(
            "%s: got HTML (%s) not data from %s -- the blob path is probably "
            "wrong for this election date. Check that "
            "<yyyyMMdd>/ElectionRaces.htm exists for it." % (what, ctype, url))
    if not body:
        raise SystemExit("%s: 200 with an empty body from %s" % (what, url))
    return body, ctype


def save(body, path, what, sizes):
    with open(path, "wb") as fh:
        fh.write(body)
    sizes[os.path.basename(path)] = len(body)
    print("  wrote %-42s %8d bytes  (%s)" % (os.path.basename(path),
                                             len(body), what))


def house_races(election_races):
    """[(raceId, district)] read from ElectionRaces.htm -- never hard-coded."""
    races = election_races["Races"]["Race"]
    if isinstance(races, dict):
        races = [races]
    found = []
    for r in races:
        title = (r.get("OfficeTitleAndDesc") or "")
        if not US_REP_RE.match(title.strip()):
            continue
        m = CD_RE.search(title)
        if not m:
            raise SystemExit(
                "US House race %r has no parseable district in its title %r. "
                "Louisiana may have changed the title format; fix CD_RE "
                "rather than guessing a district." % (r.get("RaceID"), title))
        found.append((str(r["RaceID"]), int(m.group(1))))
    dups = {d for _, d in found if [x for _, x in found].count(d) > 1}
    if dups:
        raise SystemExit("district(s) %s appear in more than one race: %r"
                         % (sorted(dups), found))
    return sorted(found, key=lambda t: t[1])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("date", nargs="?", default="2026-11-03",
                    help="election date, YYYY-MM-DD (default 2026-11-03)")
    ap.add_argument("--outdir", default=None,
                    help="where to write (default _raw/LA/<yyyyMMdd>)")
    ap.add_argument("--skip-census", action="store_true",
                    help="do not re-download the Census parish FIPS file")
    args = ap.parse_args()

    try:
        day = datetime.date.fromisoformat(args.date)
    except ValueError:
        raise SystemExit("date must be YYYY-MM-DD, got %r" % args.date)
    folder = day.strftime("%Y%m%d")          # prefixWithDateFolder
    out = args.outdir or os.path.join(RAW, folder)
    # Keep the previous pull: copy it to _raw/LA/snapshots/<folder>/<its
    # retrieved stamp>/ before overwriting (added 2026-11-26; earlier runs
    # overwrote the folder in place).
    old_man = os.path.join(out, "fetch_manifest.json")
    if os.path.exists(old_man):
        with open(old_man, encoding="utf-8") as fh:
            old_ret = json.load(fh).get("retrieved", "unknown")
        dst = os.path.join(RAW, "snapshots", folder,
                           old_ret.replace("-", "").replace(":", ""))
        if not os.path.exists(dst):
            shutil.copytree(out, dst)
            print("previous pull kept at %s" % dst)
    os.makedirs(out, exist_ok=True)
    retrieved = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")

    print("election date %s  ->  blob folder %s/" % (day.isoformat(), folder))
    print("writing to %s" % out)
    sizes = {}

    # 1. election-level: which elections exist, and is this one official yet
    body, _ = get(blob_url("ElectionDates.htm"), "ElectionDates")
    save(body, os.path.join(out, "ElectionDates.json"), "election list", sizes)
    dates = json.loads(body)["Dates"]["Date"]
    if isinstance(dates, dict):
        dates = [dates]
    stamp = day.strftime("%m/%d/%Y")
    this = [d for d in dates if d.get("ElectionDate") == stamp]
    if not this:
        raise SystemExit(
            "the portal lists no election on %s. Available: %s"
            % (stamp, ", ".join(sorted({d["ElectionDate"] for d in dates}))))
    official = this[0].get("ResultsOfficial") == "1"
    print("  PKElectionID=%s  ResultsOfficial=%s -> official=%s"
          % (this[0].get("PKElectionID"), this[0].get("ResultsOfficial"),
             official))

    # 2. race ids, RE-READ every run
    body, _ = get(blob_url("%s/ElectionRaces.htm" % folder), "ElectionRaces")
    save(body, os.path.join(out, "ElectionRaces.json"), "race ids", sizes)
    races = house_races(json.loads(body))
    if not races:
        raise SystemExit(
            "no 'U. S. Representative' race found for %s. Either this election "
            "has no US House contest, or the office title changed." % stamp)
    print("  US House races: " + ", ".join("CD%d=%s" % (d, r)
                                           for r, d in races))

    # 3. per-election metadata, including the reconciliation controls
    for name, what in (
        ("RacesCandidates_Multiparish.htm", "candidate ids / CanHaveRunoff"),
        ("Votes_Multiparish.htm", "race-level totals + Outcome (CONTROL)"),
        ("ParishesInElection.htm", "parish reporting status"),
    ):
        body, _ = get(blob_url("%s/%s" % (folder, name)), name)
        save(body, os.path.join(out, name.replace(".htm", ".json")),
             what, sizes)

    # 4. the precinct and parish CSV exports, one pair per race
    for rid, dist in races:
        for kind in ("ByPrecinct", "ByParish"):
            path = "%s/csv/%s_%s.csv" % (folder, kind, rid)
            body, ctype = get(blob_url(path), "%s CD%d" % (kind, dist))
            if "csv" not in ctype.lower():
                raise SystemExit("%s CD%d: expected text/csv, got %r"
                                 % (kind, dist, ctype))
            save(body, os.path.join(out, "%s_%s.csv" % (kind, rid)),
                 "CD%d" % dist, sizes)

    # 5. parish name -> Census FIPS, as data rather than inline literals
    cpath = os.path.join(RAW, "national_county2020_LA.txt")
    if args.skip_census and os.path.exists(cpath):
        print("  kept existing %s" % os.path.basename(cpath))
    else:
        body, _ = get(CENSUS, "Census national_county2020")
        la = b"".join(l + b"\n" for l in body.split(b"\n")
                      if l.startswith(b"LA|"))
        n = la.count(b"\n")
        if n != 64:
            raise SystemExit("expected 64 Louisiana parishes in the Census "
                             "file, got %d" % n)
        os.makedirs(RAW, exist_ok=True)
        with open(cpath, "wb") as fh:
            fh.write(la)
        print("  wrote %-42s %8d bytes  (64 parishes)"
              % ("national_county2020_LA.txt", len(la)))

    # 6. manifest: what this run actually retrieved. LA_build.py reads
    #    `retrieved` from here so the CSV's timestamp is the real fetch time
    #    and a rebuild of an old pull reproduces that pull byte for byte.
    manifest = {
        "state": "LA",
        "election_date": day.isoformat(),
        "blob_folder": folder,
        "retrieved": retrieved,
        "official": official,
        "pk_election_id": this[0].get("PKElectionID"),
        "endpoint": DATA + "?blob=<path>",
        "races": [{"race_id": r, "district": d,
                   "by_precinct_blob": "%s/csv/ByPrecinct_%s.csv" % (folder, r),
                   "by_parish_blob": "%s/csv/ByParish_%s.csv" % (folder, r)}
                  for r, d in races],
        "bytes": sizes,
    }
    mpath = os.path.join(out, "fetch_manifest.json")
    with open(mpath, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print("  wrote %-42s           (retrieved=%s)"
          % ("fetch_manifest.json", retrieved))

    print("\nnext:  python3 -I LA_build.py %s LA_2026_house_precinct.csv"
          % os.path.relpath(out, HERE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
