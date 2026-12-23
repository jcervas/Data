#!/usr/bin/env python3
"""Merge every fetcher's output into the three statewide files.

Each fetcher owns one county system and writes its rows to `long/<source>.csv`
(and `turnout/<source>.csv` where the source reports turnout), all in the same
schema. This script is what turns those into the files anything downstream
reads, so adding a county system means adding a fetcher and nothing else.

    python3 build.py

Long schema (what a fetcher must write):
    county, precinct, contest, contest_key, choice, party, vote_type, votes,
    snapshot

Turnout schema:
    county, precinct, registered, ballots_cast, turnout_pct, snapshot
"""
import csv
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LONG = os.path.join(HERE, "long")
TURN = os.path.join(HERE, "turnout")

LONG_COLS = ["county", "precinct", "contest", "contest_key", "choice", "party",
             "vote_type", "votes", "snapshot"]
TURN_COLS = ["county", "precinct", "registered", "ballots_cast", "turnout_pct",
             "snapshot"]

GOV = re.compile(r"governor", re.I)
# The one row a county means as "all write-ins together". Electionware
# labels it "Write-In Totals" and lists each name under it; Clarity and
# Philadelphia just say "Write-in".
AGG_WRITEIN = re.compile(r"^(write[\s-]?in(\s+(votes?|totals?))?"
                         r"|scattering)$", re.I)
# A label a county reports beside its precincts that is not one. Philadelphia
# prints "2nd Congressional", "3rd Congressional" and "5th Congressional"
# alongside its 1,703 divisions (which are all numbered WW-DD): they hold mail
# ballots the county could not assign to a division -- 659 votes in all, every
# one of them Mail and every one in a congressional race, zero for governor.
# The votes are real, so they stay in the long file; what they are not is
# precincts, and counting them made Philadelphia read 1,706 and the statewide
# precinct count three high.
NOT_A_PRECINCT = re.compile(r"^\d+(?:st|nd|rd|th)\s+Congressional$", re.I)
CANDIDATES = [("shapiro", re.compile(r"shapiro", re.I)),
              ("garrity", re.compile(r"garrity", re.I)),
              ("krawchuk", re.compile(r"krawchuk", re.I))]


def canon_choice(text):
    for key, pat in CANDIDATES:
        if pat.search(text or ""):
            return key
    return "writein" if AGG_WRITEIN.match((text or "").strip()) else None


def canon_votetype(name):
    """A county's own label -> eday / mail / prov, or "all".

    "all" is for a county that publishes no split below the county line --
    Bucks prints one "Total Votes" column per precinct and nothing else. Those
    votes are real and belong in the candidate total; what would be wrong is
    to let them land in the election-day column by default, so they are kept
    out of the split columns and the wide file says so.
    """
    n = (name or "").strip().lower()
    if not n or n in ("total", "total votes", "all", "votes"):
        return "all"
    if "provisional" in n:
        return "prov"
    if "mail" in n or "absentee" in n:
        return "mail"
    return "eday"


def read_all(folder, cols):
    rows = []
    for path in sorted(glob.glob(os.path.join(folder, "*.csv"))):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                rows.append({c: r.get(c, "") for c in cols})
    return rows


def wide_governor(rows):
    """Governor only, one row per precinct, names made the same across counties.

    Every county writes the ballot its own way -- Allegheny "Josh Shapiro",
    Beaver "DEM JOSH SHAPIRO / AUSTIN DAVIS", Fayette "Josh Shapiro - Austin
    Davis", Philadelphia "JOSH SHAPIRO & AUSTIN DAVIS DEM" -- and the vote-type
    labels differ too ("Absentee", "Mail-in", "Mail and Absentee", "Mail
    Votes"). A wide file keyed on the raw strings is unusable; surnames are
    unambiguous in this race.

    Write-ins need care: Erie lists each write-in name as its own choice *and*
    an aggregate "Write-in" that equals their sum (54 either way on 11/10), so
    taking both double counts. Where a county publishes the aggregate, the
    named rows are dropped here; they stay in the long file.
    """
    gov = [r for r in rows if GOV.search(r["contest"])
           and not NOT_A_PRECINCT.match((r["precinct"] or "").strip())]
    has_agg = {r["county"] for r in gov
               if AGG_WRITEIN.match((r["choice"] or "").strip())}

    per = {}
    for r in gov:
        who = canon_choice(r["choice"])
        if who is None:
            if r["county"] in has_agg:
                continue          # named write-in, already in the aggregate
            who = "writein"
        key = (r["county"], r["precinct"])
        d = per.setdefault(key, {"county": r["county"], "precinct": r["precinct"],
                                 "snapshot": r["snapshot"]})
        v = int(r["votes"] or 0)
        vt = canon_votetype(r["vote_type"])
        d[who] = d.get(who, 0) + v
        d.setdefault("_vt", set()).add(vt)
        if vt != "all":
            d[f"{who}_{vt}"] = d.get(f"{who}_{vt}", 0) + v

    names = ["shapiro", "garrity", "krawchuk", "writein"]
    cols = (["county", "precinct"] + names
            + [f"{n}_{s}" for n in names for s in ("eday", "mail", "prov")]
            + ["total", "split", "snapshot"])
    out = []
    order = {"eday": 0, "mail": 1, "prov": 2}
    for d in per.values():
        d["total"] = sum(d.get(n, 0) for n in names)
        # Which vote-method columns the county actually publishes. "none" is
        # Bucks, which reports one total per precinct and no split at all;
        # "eday/mail" is Berks, which has no provisional column. Saying which
        # is safer than a yes/no, because a county missing a column writes
        # zeros into it and a reader cannot otherwise tell that from a column
        # that is genuinely zero.
        vt = d.pop("_vt", set())
        d["split"] = "/".join(sorted(vt - {"all"}, key=lambda k: order[k])) \
            or "none"
        out.append({k: d.get(k, "" if k in ("county", "precinct", "snapshot",
                                            "split") else 0)
                    for k in cols})
    out.sort(key=lambda r: (r["county"], r["precinct"]))
    return cols, out


def write_csv(path, cols, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def main():
    rows = read_all(LONG, LONG_COLS)
    if not rows:
        sys.exit(f"no long/*.csv to merge -- run a fetcher first")
    turn = read_all(TURN, TURN_COLS)

    write_csv(os.path.join(HERE, "pa_2026_precinct_results.csv"), LONG_COLS,
              sorted(rows, key=lambda r: (r["county"], r["contest"],
                                          r["precinct"], r["choice"],
                                          r["vote_type"])))
    if turn:
        write_csv(os.path.join(HERE, "pa_2026_precinct_turnout.csv"), TURN_COLS,
                  sorted(turn, key=lambda r: (r["county"], r["precinct"])))
    cols, gov = wide_governor(rows)
    write_csv(os.path.join(HERE, "pa_2026_governor_precinct.csv"), cols, gov)

    counties = sorted({r["county"] for r in gov})
    votes = sum(r["total"] for r in gov)
    print(f"{len(gov):,} precincts in {len(counties)} counties, "
          f"{votes:,} governor votes")
    for c in counties:
        rs = [r for r in gov if r["county"] == c]
        v = sum(r["total"] for r in rs)
        kinds = {r["split"] for r in rs}
        flag = "" if kinds == {"eday/mail/prov"} else f"  ({'/'.join(sorted(kinds))})"
        print(f"  {c:<14}{len(rs):>6} precincts {v:>10,}{flag}")


if __name__ == "__main__":
    main()
