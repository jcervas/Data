#!/usr/bin/env python3
"""Precinct results from a "Colorado Export by Portion" table (Bedford).

Dominion's ImageCast export, one record per precinct per contest per
candidate, with a Election Day / Mail-In / Provisional breakdown beside the
total -- the same export Montgomery's GIS department publishes as a CSV
(`fetch_montco.py`). Bedford's planning office loads it into an ArcGIS Online
feature service on election night and a dashboard reads it:

    https://services2.arcgis.com/tXFMtuwRfEDEFdnG/arcgis/rest/services/
        Colorado_Export_by_Portion/FeatureServer/0        480 rows, 40 precincts

    Precinct_name, Split_name, Reg_voters, Turn_Out, Contest_title,
    candidate_name, Party_Code, total_votes, Election_Day_votes,
    Mail_In_votes, Provisional_votes, total_ballots, ...

**This is not the layer `arcgis_sources.json` had.** Bedford's recorded
service, `ElectionResults_dashboard` (owner Bedford_Planning), holds the *2022*
election and was last edited in 2023; the crawl and a first sweep both stopped
there. The county's results page links a *different* dashboard,
`Election_Results` (owner **ATCS_bedford**, modified 11/3/2026 8:39 PM), whose
data is this service, modified 11/3/2026 10:02 PM. The way in was the results
page's own links, not a search of the old owner's org -- the same lesson as
every other county where the dashboard was the key.

**Item id, not URL.** As in `fetch_arcgis.py`, `portion_sources.json` stores
the item id and the service URL is looked up at run time.

**It is election night, and the state has moved on.** Election Day and Mail-In
match the state's own figures for Bedford to the vote for all three
candidates (Shapiro 3,015 + 1,541, Garrity 12,792 + 1,253, Krawchuk 223 + 41).
The state's county total is higher by 14 / 30 / 2 -- votes the county's three
columns do not hold, so they were counted into the state's total after this
layer was last written. There is no provisional here to hold them: the column
reads 0 everywhere. The layer has no edit timestamp to key a refresh on, so
change detection is the sha256 of the response.

**Portions.** `Split_name` is empty for every Bedford row, so no precinct is
divided between districts and nothing needs summing across portions the way
Montgomery's three split precincts do. The fetcher warns if that ever changes.

Every precinct and contest is held against the layer's own arithmetic: the
candidates plus under- and over-votes must equal `total_ballots`, and each
candidate's three method columns must equal `total_votes`.

    python3 fetch_portion.py
    python3 fetch_portion.py --rebuild     # re-parse the saved snapshot
    python3 fetch_portion.py --force       # re-snapshot even if unchanged
"""
import glob
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
SOURCES = os.path.join(HERE, "portion_sources.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/140.0.0.0 Safari/537.36"
METHODS = [("Election Day", "Election_Day_votes"), ("Mail", "Mail_In_votes"),
           ("Provisional", "Provisional_votes")]


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def sources():
    with open(SOURCES) as f:
        return json.load(f)["sources"]


def service_url(entry):
    """Item id -> feature service URL, so a republish does not break this."""
    meta = json.loads(get(f"{entry['portal']}/sharing/rest/content/items/"
                          f"{entry['item']}?f=json"))
    if not meta.get("url"):
        raise RuntimeError(f"item {entry['item']} has no service URL: {meta}")
    return meta["url"], meta


def fetch(entry):
    base, meta = service_url(entry)
    rows, offset = [], 0
    while True:
        q = urllib.parse.urlencode({
            "where": "1=1", "outFields": "*", "returnGeometry": "false",
            "orderByFields": "ObjectId", "resultOffset": offset,
            "resultRecordCount": 1000, "f": "json"})
        page = json.loads(get(f"{base}/{entry.get('layer', 0)}/query?{q}"))
        if "error" in page:
            raise RuntimeError(page["error"])
        rows += [f["attributes"] for f in page["features"]]
        if not page.get("exceededTransferLimit"):
            break
        offset += len(page["features"])
    return rows, meta


def to_rows(recs, county, stamp):
    out, turn, warns, bad, checked = [], {}, [], [], 0
    by = {}
    for r in recs:
        precinct = (r["Precinct_name"] or "").strip()
        if r.get("Split_name"):
            warns.append(f"{precinct}: has a Split_name ({r['Split_name']}) -- "
                         "portions would need summing")
        for label, col in METHODS:
            out.append({"county": county, "precinct": precinct,
                        "contest": r["Contest_title"], "contest_key": "",
                        "choice": r["candidate_name"],
                        "party": r["Party_Code"] or "", "vote_type": label,
                        "votes": r[col] or 0, "snapshot": stamp})
        if sum((r[c] or 0) for _, c in METHODS) != (r["total_votes"] or 0):
            bad.append((f"{precinct} / {r['candidate_name']}",
                        r["total_votes"], sum((r[c] or 0) for _, c in METHODS)))
        g = by.setdefault((precinct, r["Contest_title"]),
                          {"votes": 0, "ballots": r["total_ballots"] or 0,
                           "under": r["total_under_votes"] or 0,
                           "over": r["total_over_votes"] or 0})
        g["votes"] += r["total_votes"] or 0
        if "governor" in r["Contest_title"].lower():
            turn[precinct] = (r["Reg_voters"], r["total_ballots"])
    for (precinct, contest), g in sorted(by.items()):
        checked += 1
        if g["votes"] + g["under"] + g["over"] != g["ballots"]:
            bad.append((f"{precinct} / {contest}", g["ballots"],
                        g["votes"] + g["under"] + g["over"]))
    trows = [{"county": county, "precinct": p, "registered": reg or "",
              "ballots_cast": cast or "",
              "turnout_pct": round(100.0 * cast / reg, 2) if reg and cast else "",
              "snapshot": stamp} for p, (reg, cast) in sorted(turn.items())]
    return out, trows, warns, bad, checked


def saved(county):
    return sorted(glob.glob(os.path.join(SNAP, f"{county}_portion_*.json.gz")),
                  key=os.path.getmtime)


def one(county, entry, rebuild=False, force=False):
    if rebuild:
        paths = saved(county)
        if not paths:
            print(f"{county:<14} no saved snapshot")
            return None
        with gzip.open(paths[-1], "rt", encoding="utf-8") as f:
            doc = json.load(f)
        recs, meta, note = doc["records"], doc["item"], "saved"
        stamp = doc["stamp"]
    else:
        recs, meta = fetch(entry)
        # The layer stamps nothing per row; the item's own modified time is
        # the nearest thing and is what the dashboard's page shows.
        stamp = time.strftime("%m/%d/%Y %I:%M %p",
                              time.localtime(meta.get("modified", 0) / 1000))
        body = json.dumps(recs, sort_keys=True).encode()
        name = f"{county}_portion_{hashlib.sha256(body).hexdigest()[:12]}.json.gz"
        path = os.path.join(SNAP, name)
        fresh = not os.path.exists(path)
        if fresh or force:
            with gzip.open(path, "wt", encoding="utf-8") as f:
                json.dump({"stamp": stamp, "item": {
                    k: meta.get(k) for k in ("id", "title", "owner", "url",
                                             "modified")}, "records": recs}, f)
        note = "NEW" if fresh else "unchanged"

    rows, turn, warns, bad, checked = to_rows(recs, county, stamp)
    precincts = len({r["precinct"] for r in rows})
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{county:<14} {note:<9} portion{precincts:>4} precincts "
          f"{gov:>8,} governor  {checked:>4} contests ok  {stamp}{flag}")
    for w in warns[:3]:
        print("    warn", w)
    for k, a, b in bad[:3]:
        print(f"    mismatch {k}: stated {a}, parsed {b}")
    return note, rows, turn, stamp, warns, bad, checked


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)
    src = sources()
    if args:
        want = {a.lower() for a in args}
        src = {k: v for k, v in src.items() if k.lower() in want}
        if not src:
            sys.exit(f"not in {os.path.basename(SOURCES)}: {', '.join(args)}")
    done = 0
    for county, entry in sorted(src.items()):
        got = one(county, entry, rebuild, force)
        if not got:
            continue
        note, rows, turn, stamp, warns, bad, checked = got
        if not rows:
            continue
        build.write_csv(os.path.join(build.LONG, f"portion_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"portion_{county}.csv"),
                            build.TURN_COLS, turn)
        state_path = os.path.join(SNAP, "state.json")
        try:                     # shared with the other fetchers: re-read first
            with open(state_path) as f:
                state = json.load(f)
        except Exception:
            state = {}
        state[county] = {
            "source": entry["dashboard"], "parser": "portion",
            "snapshot": stamp, "precincts": len({r["precinct"] for r in rows}),
            "rows": len(rows), "contests_checked": checked,
            "mismatches": len(bad), "warnings": len(warns),
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        with open(state_path, "w") as f:
            json.dump(state, f, indent=1, sort_keys=True)
        done += 1
    if done:
        build.main()


if __name__ == "__main__":
    main()
