#!/usr/bin/env python3
"""Per-precinct results for the Pennsylvania counties on Clarity, on a loop.

Each county's site exposes `current_ver.txt`, a counter it bumps only when it
posts a new snapshot. This script reads that first and downloads detail.xml
only when the number has moved, so running it every fifteen minutes through
the canvass costs five small requests on a quiet cycle.

Every snapshot it does download is kept, gzipped, under snapshots/ -- Clarity
overwrites in place, so the only way to have the election-night sequence later
is to have saved it at the time.

Writes its rows to long/clarity_<County>.csv (and turnout/), then calls
build.py, which merges every fetcher's output into the statewide files. Keeping
the merge separate is what lets Philadelphia and the other county systems land
in the same three files without this script knowing about them.

Usage:
    python3 fetch_results.py                  # all counties, skip unchanged
    python3 fetch_results.py Allegheny        # one county
    python3 fetch_results.py --force          # re-download regardless
    python3 fetch_results.py --rebuild        # re-parse saved snapshots only
"""
import gzip
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

import build
import clarity_pa as C

SNAP = os.path.join(C.HERE, "snapshots")
STATE = os.path.join(SNAP, "state.json")
GOV = re.compile(r"^governor", re.I)


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    os.makedirs(SNAP, exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(st, f, indent=1, sort_keys=True)


def snapshot_path(slug, ver):
    return os.path.join(SNAP, f"{slug}_{ver}_detail.xml.gz")


def download(slug, eid, ver):
    """detail.xml for one county snapshot, saved gzipped and returned."""
    blob = C.get(f"{C.BASE}/{slug}/{eid}/{ver}/reports/detailxml.zip", binary=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        xml = z.read(z.namelist()[0])
    os.makedirs(SNAP, exist_ok=True)
    with gzip.open(snapshot_path(slug, ver), "wb") as f:
        f.write(xml)
    return xml


def latest_snapshots():
    """The newest saved snapshot per county, for --rebuild."""
    best = {}
    for name in os.listdir(SNAP) if os.path.isdir(SNAP) else []:
        m = re.match(r"(.+?)_(\d+)_detail\.xml\.gz$", name)
        if m and int(m.group(2)) >= int(best.get(m.group(1), (0,))[0] or 0):
            best[m.group(1)] = (m.group(2), os.path.join(SNAP, name))
    return best


def parse(slug, xml):
    """(result rows, turnout rows, stamp) from one county's detail.xml."""
    root = ET.fromstring(xml)
    stamp = (root.findtext("Timestamp") or "").strip()

    turnout = []
    for p in root.findall("./VoterTurnout/Precincts/Precinct"):
        turnout.append({
            "county": slug, "precinct": p.get("name"),
            "registered": p.get("totalVoters"), "ballots_cast": p.get("ballotsCast"),
            "turnout_pct": p.get("voterTurnout"), "snapshot": stamp,
        })

    rows = []
    for contest in root.findall("Contest"):
        ctext = contest.get("text") or ""
        for choice in contest.findall("Choice"):
            chtext = choice.get("text") or ""
            party = choice.get("party") or ""
            for vt in choice.findall("VoteType"):
                vtname = vt.get("name") or ""
                for p in vt.findall("Precinct"):
                    # regVotersCounty is a registration column Clarity emits as
                    # a vote type; it is always zero here and is not a tally.
                    if vtname == "regVotersCounty":
                        continue
                    rows.append({
                        "county": slug, "precinct": p.get("name"),
                        "contest": ctext, "contest_key": contest.get("key"),
                        "choice": chtext, "party": party,
                        "vote_type": vtname, "votes": p.get("votes"),
                        "snapshot": stamp,
                    })
    return rows, turnout, stamp


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    force, rebuild = "--force" in flags, "--rebuild" in flags

    table = C.eids()
    todo = {k: v for k, v in table.items() if not args or k in args}
    state = load_state()
    all_rows, all_turn, changed = [], [], []

    for slug, eid in sorted(todo.items()):
        xml, note = None, "new"
        if rebuild:
            note = "saved"
            saved = latest_snapshots().get(slug)
            if not saved:
                print(f"{slug:<14} no saved snapshot")
                continue
            ver = saved[0]
            with gzip.open(saved[1], "rb") as f:
                xml = f.read()
        else:
            try:
                ver = C.current_ver(slug, eid)
            except Exception as e:
                print(f"{slug:<14} ERROR current_ver: {type(e).__name__}: {e}")
                continue
            seen = str(state.get(slug, {}).get("version") or "")
            have = os.path.exists(snapshot_path(slug, ver))
            if ver == seen and have and not force:
                note = "unchanged"
                with gzip.open(snapshot_path(slug, ver), "rb") as f:
                    xml = f.read()
            else:
                try:
                    xml = download(slug, eid, ver)
                except Exception as e:
                    print(f"{slug:<14} ERROR download: {type(e).__name__}: {e}")
                    continue
                changed.append(slug)
                note = "NEW"

        rows, turn, stamp = parse(slug, xml)
        all_rows += rows
        all_turn += turn
        state[slug] = {"eid": eid, "version": ver, "snapshot": stamp,
                       "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                       "precincts": len({r["precinct"] for r in turn}),
                       "rows": len(rows)}
        gov = sum(int(r["votes"] or 0) for r in rows if GOV.search(r["contest"]))
        print(f"{slug:<14} {note:<9} ver {ver}  {len(turn):>5} precincts  "
              f"{gov:>8,} governor votes  {stamp}")

    if not all_rows:
        return

    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)
    # One file per county, not one for all of Clarity: running this for a
    # single county must not wipe the others out of the merge.
    for slug in sorted({r["county"] for r in all_rows}):
        build.write_csv(os.path.join(build.LONG, f"clarity_{slug}.csv"),
                        build.LONG_COLS,
                        [r for r in all_rows if r["county"] == slug])
        build.write_csv(os.path.join(build.TURN, f"clarity_{slug}.csv"),
                        build.TURN_COLS,
                        [r for r in all_turn if r["county"] == slug])
    save_state(state)
    print("", flush=True)
    build.main()


if __name__ == "__main__":
    main()
