#!/usr/bin/env python3
"""Build RI_2026_house_precinct.csv (+ _bymode sidecar) from the raw ENR payloads.

Usage: python3 -I ri_build.py <rawdir> <outdir> <cousub_file> <retrieved_iso>
"""
import csv
import glob
import json
import os
import re
import sys

RAW, OUT, COUSUB, RETRIEVED = sys.argv[1:5]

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

manifest = {m["file"]: m for m in json.load(open(os.path.join(RAW, "manifest.json")))}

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
            row = list(base)
            row[11] = str(o["voteCount"])
            main_rows.append(row)
            for gr in (o["groupResults"] or []):
                mr = list(base)
                mr[11] = str(gr["voteCount"])
                mode_rows.append(mr + [MODE[tx(gr["groupName"])]])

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
