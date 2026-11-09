#!/usr/bin/env python3
"""Build IA_2026_house_precinct.csv (+ bymode) from per-county Clarity detail.xml."""
import csv, os, re, sys, zipfile
import xml.etree.ElementTree as ET

RAW, CTY, FIPSF, OUTDIR = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
RETRIEVED = sys.argv[5]
HOST = "https://electionresults.iowa.gov"
STATE_EID = 127077

names = [l.rstrip("\n") for l in open(CTY) if l.strip()]
hdr = open(FIPSF).readline().strip().split("|")
fips = {}
for l in open(FIPSF).readlines()[1:]:
    r = l.rstrip("\n").split("|")
    if r[0] != "IA":
        continue
    fips[r[hdr.index("COUNTYNAME")].replace(" County", "")] = r[1] + r[2]
assert len(fips) == 99

PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB"}
MODE = {"Election Day": "ELECTION DAY", "Absentee": "ABSENTEE"}
COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]

rows, mrows = [], []
meta = {}
for i, cty in enumerate(names, start=1):
    slug = cty.replace(" ", "_")
    eid = STATE_EID + i
    zp = os.path.join(RAW, slug, "detailxml.zip")
    z = zipfile.ZipFile(zp)
    root = ET.fromstring(z.read(z.namelist()[0]))
    assert root.findtext("Region") == cty, (cty, root.findtext("Region"))
    ver = open(os.path.join(RAW, slug, "_ver.txt")).read().strip()
    url = f"{HOST}/IA/{slug}/{eid}/{ver}/reports/detailxml.zip"
    meta[cty] = {"eid": eid, "ver": ver, "ts": root.findtext("Timestamp"),
                 "precincts": len(root.find("VoterTurnout").find("Precincts"))}
    cf = fips[cty]
    for c in root.findall("Contest"):
        t = c.get("text", "")
        m = re.fullmatch(r"United States Representative District (\d+)", t)
        if not m:
            continue
        dist = int(m.group(1))
        for ch in c.findall("Choice"):
            cand = ch.get("text")
            praw = ch.get("party")
            if cand.strip().lower() == "write-in":
                party = "WRITEIN"
            elif praw in PARTY:
                party = PARTY[praw]
            elif not praw:
                party = "IND"  # Iowa "No Party" petition candidates; feed publishes no party string
            else:
                raise SystemExit(f"unmapped party {praw!r}")
            tot = {}
            for v in ch.findall("VoteType"):
                mode = MODE[v.get("name")]
                for p in v.findall("Precinct"):
                    pn = p.get("name")
                    n = int(p.get("votes"))
                    tot[pn] = tot.get(pn, 0) + n
                    mrows.append([ "IA", "19", cty, cf, pn, "NA", dist, "US House",
                                   cand, party, praw if praw else "NA", n, url,
                                   RETRIEVED, mode])
            for pn, n in tot.items():
                rows.append(["IA", "19", cty, cf, pn, "NA", dist, "US House",
                             cand, party, praw if praw else "NA", n, url, RETRIEVED])

with open(os.path.join(OUTDIR, "IA_2026_house_precinct.csv"), "w", newline="",
          encoding="utf-8") as fh:
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(COLS); w.writerows(rows)
with open(os.path.join(OUTDIR, "IA_2026_house_precinct_bymode.csv"), "w", newline="",
          encoding="utf-8") as fh:
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(COLS + ["mode"]); w.writerows(mrows)
import json
json.dump(meta, open(os.path.join(RAW, "_build_meta.json"), "w"), indent=1)
print("main rows", len(rows), "bymode rows", len(mrows))
print("precincts", len({(r[3], r[4]) for r in rows}))
print("total votes", sum(r[11] for r in rows))
