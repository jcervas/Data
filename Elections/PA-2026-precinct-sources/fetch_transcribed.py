#!/usr/bin/env python3
"""Counties whose precinct results exist only as images, read by eye.

Some counties publish precinct results that no parser can read: Sullivan
posts each precinct as a screenshot of its Dominion results screen, and
Warren its official precinct report as a 99-page copier scan, neither with a
text layer, and OCR on those scans is worse than useless -- it returns
plausible wrong digits. A transcription is the honest route, and it is held
to the same standard as every fetcher here, more strictly if anything:

    transcriptions/<County>.csv    one row per precinct, one column per choice,
                                   plus the source file and its PDF timestamp
    transcriptions/<County>.json   provenance, the contest/choice map, and the
                                   county's OWN totals for every column
                                   (or the state's, where the county printed
                                   no county-wide figure -- Forest)

A transcription whose JSON says "turnout": true also carries registered,
ballots_eday/_mail/_prov and turnout_pct, and gets a turnout/ file like any
fetcher's.

This script refuses to write a county unless every column sums exactly to the
county's own published totals. Nothing is re-read here; the check is what
makes a hand transcription safe to merge.

    python3 fetch_transcribed.py            # every county in transcriptions/
    python3 fetch_transcribed.py Sullivan
"""
import csv
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TDIR = os.path.join(HERE, "transcriptions")
LONG = os.path.join(HERE, "long")
TURN = os.path.join(HERE, "turnout")
TURN_COLS = ["county", "precinct", "registered", "ballots_cast", "turnout_pct",
             "snapshot"]
COLS = ["county", "precinct", "contest", "contest_key", "choice", "party",
        "vote_type", "votes", "snapshot"]


def one(county):
    meta = json.load(open(os.path.join(TDIR, f"{county}.json")))
    rows = list(csv.DictReader(open(os.path.join(TDIR, f"{county}.csv"))))
    want = meta["county_totals"]
    off = {k: sum(int(r[k]) for r in rows) - v for k, v in want.items()}
    off = {k: d for k, d in off.items() if d}
    if off:
        sys.exit(f"{county}: transcription does not sum to the county's own "
                 f"totals, refusing to write: {off}")
    # A transcription with a "methods" map carries one column per choice per
    # vote method (Warren: shapiro_eday, shapiro_mail, ...); one without it
    # carries one total per choice (Sullivan).
    methods = meta.get("methods")
    out = []
    for r in rows:
        stamp = r.get("pdf_moddate") or r.get("report_stamp", "")
        for c in meta["contests"].values():
            for key, label, party in c["choices"]:
                cells = ([(name, r[f"{key}_{m}"]) for m, name in methods.items()]
                         if methods else [("Total", r[key])])
                for vote_type, v in cells:
                    out.append({"county": county, "precinct": r["precinct"],
                                "contest": c["contest"], "contest_key": "",
                                "choice": label, "party": party,
                                "vote_type": vote_type, "votes": int(v),
                                "snapshot": stamp})
    os.makedirs(LONG, exist_ok=True)
    path = os.path.join(LONG, f"transcribed_{county}.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, COLS)
        w.writeheader()
        w.writerows(out)
    print(f"{county}: {len(rows)} precincts, {len(out)} rows, all "
          f"{len(want)} columns equal the county's own totals -> "
          f"{os.path.relpath(path, HERE)}")
    if meta.get("turnout"):
        turn = [{"county": county, "precinct": r["precinct"],
                 "registered": int(r["registered"]),
                 "ballots_cast": sum(int(r[f"ballots_{m}"]) for m in methods),
                 "turnout_pct": r.get("turnout_pct", ""),
                 "snapshot": r.get("pdf_moddate") or r.get("report_stamp", "")}
                for r in rows]
        os.makedirs(TURN, exist_ok=True)
        tpath = os.path.join(TURN, f"transcribed_{county}.csv")
        with open(tpath, "w", newline="") as f:
            w = csv.DictWriter(f, TURN_COLS)
            w.writeheader()
            w.writerows(turn)
        print(f"{county}: turnout for {len(turn)} precincts -> "
              f"{os.path.relpath(tpath, HERE)}")


def main():
    names = sys.argv[1:] or sorted(
        os.path.basename(p)[:-5] for p in glob.glob(os.path.join(TDIR, "*.json")))
    for n in names:
        one(n)


if __name__ == "__main__":
    main()
