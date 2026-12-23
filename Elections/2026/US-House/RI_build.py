#!/usr/bin/env python3
"""Build RI_2026_house_precinct.csv (+ _bymode sidecar) from the raw ENR payloads.

Usage: python3 -I RI_build.py <rawdir | latest> <outdir> <cousub_file> [<retrieved_iso>]

<retrieved_iso> defaults to manifest.json's "retrieved" (written by
RI_fetch.py since 2026-11-26). Asserts, before writing anything, that the
precinct rows sum to the statewide-scope summaryResults for every district x
candidate, that no voteCount is null, and that the bymode sidecar sums to the
main file pair by pair.
"""
import csv
import glob
import json
import os
import re
import sys

RAW, OUT, COUSUB = sys.argv[1:4]
if RAW == "latest":         # newest dated pull under _raw/RI (RI_fetch.py --new-dir)
    _b = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_raw", "RI")
    _ds = sorted(d for d in os.listdir(_b) if re.match(r"^\d{4}-\d{2}-\d{2}", d)
                 and os.path.exists(os.path.join(_b, d, "manifest.json")))
    if not _ds:
        sys.exit("latest: no dated pull under _raw/RI")
    RAW = os.path.join(_b, _ds[-1])
    print("reading", RAW)
RETRIEVED = sys.argv[4] if len(sys.argv) > 4 else None

COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]

PARTY = {"DEM": "DEM", "REP": "REP", "Ind": "IND"}
MODE = {"Election Day": "ELECTION DAY", "Early Voting": "EARLY",
        "Mail Ballots": "ABSENTEE"}

# candidate string -> "Last, First"
CAND = {
    "Gabriel Amo (DEM)": "Amo, Gabriel",
    "Kellie Keenan (REP)": "Keenan, Kellie",
    "Pedro DeSouza (Ind)": "DeSouza, Pedro",
    "Seth Magaziner (DEM)": "Magaziner, Seth",
    "Victor Mellor (REP)": "Mellor, Victor",
    "Write-in": "Write-in",
}

# ---- authoritative municipality -> county from the Census 2020 cousub file ----
muni2county = {}
with open(COUSUB, encoding="utf-8") as fh:
    for line in fh:
        p = line.rstrip("\n").split("|")
        if len(p) < 9 or p[0] != "RI":
            continue
        if p[7] == "Z9":           # "County subdivisions not defined" (water)
            continue
        name = re.sub(r"\s+(town|city)$", "", p[6])
        cname = re.sub(r"\s+County$", "", p[3])
        muni2county[name.upper()] = (cname, p[1] + p[2])
assert len(muni2county) == 39, len(muni2county)

# the BOE's pseudo-locality for federal-only (UOCAVA) ballots: no county exists
muni2county["FEDERAL"] = ("Federal", "44000")

PRX = re.compile(r"^(?P<pp>.*)\((?P<town>[A-Z][A-Z0-9'.\- ]*?)\s+(?P<code>\d{4})\)\s*$")

def tx(x):
    return x[0]["text"] if x else None

_man = json.load(open(os.path.join(RAW, "manifest.json")))
if isinstance(_man, dict):          # RI_fetch.py since 2026-11-26
    RETRIEVED = RETRIEVED or _man["retrieved"]
    _man = _man["payloads"]
if not RETRIEVED:
    sys.exit("no retrieved stamp: pass one, or re-fetch with RI_fetch.py")
manifest = {m["file"]: m for m in _man}

main_rows, mode_rows = [], []
seen_pc = set()
for f in sorted(glob.glob(os.path.join(RAW, "loc_cd*.json"))):
    m = manifest[os.path.basename(f)]
    cd = m["district"]
    url = m["url"]
    d = json.load(open(f))
    biw = d["ballotItemWithBreakdown"]
    assert tx(biw["name"]) == f"Representative in Congress District {cd}", tx(biw["name"])
    for r in biw["breakdownResults"]:
        pname = tx(r["precinct"]["name"])
        g = PRX.match(pname)
        if g:
            town = g["town"]
            pid = g["code"]
        else:                       # Federal Precinct #1 / #1S / #2 / #2S
            assert pname.startswith("Federal Precinct"), pname
            town = "FEDERAL"
            pid = "NA"
        county, cfips = muni2county[town]
        key = (cfips, pname)
        assert key not in seen_pc, f"duplicate precinct {key}"
        seen_pc.add(key)
        for o in r["ballotOptions"]:
            nm = tx(o["name"])
            pa = o.get("party") or {}
            abbr = pa.get("abbreviation")
            if o["isWriteIn"]:
                party, praw = "WRITEIN", (tx(pa.get("name")) or "NA")
            else:
                party, praw = PARTY[abbr], tx(pa.get("name"))
            base = [
                "RI", "44", county, cfips, pname, pid, str(cd), "US House",
                CAND[nm], party, praw, None, url, RETRIEVED,
            ]
            if o["voteCount"] is None:
                # SCHEMA.md: on Enhanced Voting null can mean REDACTED (WA).
                # Never coerce it to 0.
                sys.exit(f"null voteCount: {pname} / {nm} (CD{cd}); refusing "
                         f"to coerce null to 0")
            row = list(base)
            row[11] = str(o["voteCount"])
            main_rows.append(row)
            for gr in (o["groupResults"] or []):
                mr = list(base)
                mr[11] = str(gr["voteCount"])
                mode_rows.append(mr + [MODE[tx(gr["groupName"])]])

# ---- reconciliation (added 2026-11-26): fail loudly, write nothing ----
# Control: the statewide-scope /data payload's own summaryResults, a different
# aggregation level from the locality-scope precinct payloads read above.
sw = json.load(open(os.path.join(RAW, "statewide_data.json"), encoding="utf-8"))
published = {}
for b in sw["ballotItems"]:
    t = tx(b["name"])
    if t and t.startswith("Representative in Congress District"):
        cd = int(t.rsplit(" ", 1)[1])
        for o in b["summaryResults"]["ballotOptions"]:
            published[(str(cd), CAND[tx(o["name"])])] = o["voteCount"]
got = {}
for r in main_rows:
    got[(r[6], r[8])] = got.get((r[6], r[8]), 0) + int(r[11])
bad = [(k, published.get(k), got.get(k)) for k in sorted(set(published) | set(got))
       if published.get(k) != got.get(k)]
for k in sorted(published):
    print(f"  CD{k[0]} {k[1]:<20} published {published[k]:>8,}  "
          f"precinct sum {got.get(k, 0):>8,}")
if bad:
    sys.exit(f"RECONCILIATION FAILED, nothing written: {bad}")
mode_sum = {}
for r in mode_rows:
    k = (r[3], r[4], r[6], r[8])
    mode_sum[k] = mode_sum.get(k, 0) + int(r[11])
main_sum = {(r[3], r[4], r[6], r[8]): int(r[11]) for r in main_rows}
mode_bad = [k for k in main_sum if mode_rows and mode_sum.get(k) != main_sum[k]]
if mode_bad:
    sys.exit(f"bymode sidecar does not sum to the main file for "
             f"{len(mode_bad)} pairs, e.g. {mode_bad[:3]}; nothing written")
print(f"reconciled: {len(published)} district x candidate totals exact")

os.makedirs(OUT, exist_ok=True)
mp = os.path.join(OUT, "RI_2026_house_precinct.csv")
with open(mp, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(COLS)
    w.writerows(main_rows)

sp = os.path.join(OUT, "RI_2026_house_precinct_bymode.csv")
with open(sp, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(COLS + ["mode"])
    w.writerows(mode_rows)

print(f"wrote {len(main_rows)} rows -> {mp}")
print(f"wrote {len(mode_rows)} rows -> {sp}")
print("precinct x district units:", len(seen_pc))
print("total votes:", sum(int(r[11]) for r in main_rows))
print("bymode total:", sum(int(r[11]) for r in mode_rows))
