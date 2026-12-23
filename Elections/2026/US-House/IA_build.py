#!/usr/bin/env python3
"""Build IA_2026_house_precinct.csv (+ _bymode) from an IA_fetch.py snapshot.

Usage: python3 -I IA_build.py <raw_root> <outdir> [--retrieved ISO8601]

  <raw_root>  normally _raw/IA; LATEST there names the snapshot to read
              (snapshots/<stamp>/ with state/, counties/<Slug>/ and
              IA_fetch_manifest.json). A snapshot directory works directly.
  <outdir>    where IA_2026_house_precinct.csv and _bymode.csv are written

Parse. Each county's detail.xml: Contest[@text='United States Representative
District N'] > Choice[@text,@party,@totalVotes] > VoteType[@name] >
Precinct[@name,@votes]. The district comes from the contest TEXT, never from
@key. A Contest-level VoteType 'regVotersCounty' is registered voters (skipped);
Contest-level 'Undervotes' / 'Overvotes' (Iowa Code 50.24(3) puts them in the
certified canvass report) become UNDER / OVER rows. Any other unexpected name
is a hard failure, as is an unmapped party or vote type.

ASSERTIONS -- it exits non-zero and writes NOTHING on any failure:
  * every detail.xml's <Region> equals the county its directory/EID names
  * per county x choice: precinct sum == that Choice's own @totalVotes
  * per county x district x candidate against the STATE aggregate
    (state json/ALL.json, A = county, positional to state summary.json CH):
    exact, except in a county whose own version is NEWER than the state
    aggregate's (SCHEMA: Iowa's +401) -- those are listed, never adjusted,
    and the build still fails if a not-ahead county disagrees by one vote
  * district sums vs the state summary.json V, reported per CD; the build
    fails unless every difference is explained by ahead counties
  * bymode sidecar sums to the main file key by key (UNDER/OVER have no mode
    split in Clarity, so they appear in the main file only)
"""
import csv
import io
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
FIPSF = os.path.join(HERE, "_raw", "IA", "state",
                     "census_2020_IA_county_fips.txt")
PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "GRN": "GRN"}
MODE = {"Election Day": "ELECTION DAY", "Absentee": "ABSENTEE",
        "Provisional": "PROVISIONAL"}
CD = re.compile(r"United States Representative District (\d+)")
COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party", "party_raw",
        "votes", "source_url", "retrieved"]


def die(msg):
    sys.exit(f"IA_build: FAILED -- {msg}")


def main():
    args = sys.argv[1:]
    retrieved = None
    if "--retrieved" in args:
        i = args.index("--retrieved")
        retrieved = args[i + 1]
        del args[i:i + 2]
    if len(args) != 2:
        die("usage: IA_build.py <raw_root> <outdir> [--retrieved ISO]")
    raw, outdir = os.path.abspath(args[0]), args[1]
    if os.path.exists(os.path.join(raw, "LATEST")):
        raw = os.path.join(raw, open(os.path.join(raw, "LATEST")).read().strip())
    mpath = os.path.join(raw, "IA_fetch_manifest.json")
    if not os.path.exists(mpath):
        die(f"no {mpath}; run IA_fetch.py")
    man = json.load(open(mpath))
    retrieved = retrieved or man["retrieved"]
    sver = int(man["state_ver"])
    print(f"snapshot {raw}\nstate EID {man['state_eid']} ver {sver}, banner "
          f"{man['state_banner']!r}")

    fips = {}
    for ln in open(FIPSF, encoding="utf-8"):
        p = ln.rstrip("\n").split("|")
        if len(p) > 4 and p[0] == "IA":
            fips[p[4].replace(" County", "")] = p[1] + p[2]
    if len(fips) != 99:
        die(f"{FIPSF}: {len(fips)} Iowa counties")
    recs = man["counties"]
    if len(recs) != 99 or any("ver" not in r for r in recs):
        die("manifest does not hold 99 fetched counties")

    rows, mrows = [], []
    ctot = defaultdict(int)           # (county, district, candidate) -> votes
    for rec in sorted(recs, key=lambda r: r["county"]):
        cty, slug, ver = rec["county"], rec["slug"], rec["ver"]
        if cty not in fips:
            die(f"{cty!r} not in the Census county file")
        cf, url = fips[cty], rec["detail_url"]
        with zipfile.ZipFile(os.path.join(raw, "counties", slug,
                                          "detailxml.zip")) as z:
            names = z.namelist()
            if len(names) != 1:
                die(f"{cty}: zip holds {names}")
            root = ET.fromstring(z.read(names[0]))
        if (root.findtext("Region") or "").strip() != cty:
            die(f"{cty}: Region is {root.findtext('Region')!r}")
        n_house = 0
        for c in root.findall("Contest"):
            m = CD.fullmatch(c.get("text", "").strip())
            if not m:
                continue
            n_house += 1
            dist = int(m.group(1))
            for vt in c.findall("VoteType"):
                nm = vt.get("name")
                if nm == "regVotersCounty":
                    continue
                if nm not in ("Undervotes", "Overvotes"):
                    die(f"{cty} CD{dist}: unexpected contest-level VoteType "
                        f"{nm!r}")
                party = "UNDER" if nm == "Undervotes" else "OVER"
                for p in vt.findall("Precinct"):
                    n = int(p.get("votes"))
                    rows.append(["IA", "19", cty, cf, p.get("name"), "NA", dist,
                                 "US House", nm, party, "NA", n, url,
                                 retrieved])
            for ch in c.findall("Choice"):
                cand, praw = ch.get("text"), ch.get("party")
                if cand.strip().lower() == "write-in":
                    party = "WRITEIN"
                elif praw in PARTY:
                    party = PARTY[praw]
                elif not praw:
                    # Iowa "No Party" petition candidates; the feed prints none
                    party = "IND"
                else:
                    die(f"{cty}: unmapped party {praw!r} for {cand!r}")
                tot = defaultdict(int)
                for v in ch.findall("VoteType"):
                    mode = MODE.get(v.get("name"))
                    if mode is None:
                        die(f"{cty}: unmapped vote type {v.get('name')!r}")
                    for p in v.findall("Precinct"):
                        n = int(p.get("votes"))
                        tot[p.get("name")] += n
                        mrows.append(["IA", "19", cty, cf, p.get("name"), "NA",
                                      dist, "US House", cand, party,
                                      praw or "NA", n, url, retrieved, mode])
                s = sum(tot.values())
                if s != int(ch.get("totalVotes")):
                    die(f"{cty} CD{dist} {cand}: precincts {s} != own "
                        f"totalVotes {ch.get('totalVotes')}")
                ctot[(cty, dist, cand)] += s
                for pn, n in tot.items():
                    rows.append(["IA", "19", cty, cf, pn, "NA", dist,
                                 "US House", cand, party, praw or "NA", n, url,
                                 retrieved])
        if n_house == 0:
            die(f"{cty}: no US House contest in detail.xml")

    # ---- against the state aggregate --------------------------------------
    summ = json.load(open(os.path.join(raw, "state", "summary.json")))
    meta = {}
    for c in summ:
        m = CD.fullmatch(c["C"].strip())
        if m:
            meta[str(c["K"])] = (int(m.group(1)), c["CH"], c["V"])
    sall = json.load(open(os.path.join(raw, "state", "ALL.json")))["Contests"]
    stot = defaultdict(int)
    for u in sall:
        if u["A"] == "-1":
            continue
        for k, v in zip(u["C"], u["V"]):
            if str(k) in meta:
                d, chs, _ = meta[str(k)]
                if len(v) != len(chs):
                    die(f"state ALL {u['A']} contest {k}: {len(v)} values for "
                        f"{len(chs)} choices")
                for ch, n in zip(chs, v):
                    stot[(u["A"].replace("_", " "), d, ch)] += int(n)
    ahead = {r["county"] for r in recs if int(r["ver"]) > sver}
    bad, explained = [], defaultdict(int)
    for key in sorted(set(ctot) | set(stot)):
        a, b = ctot.get(key, 0), stot.get(key, 0)
        if a != b:
            if key[0] in ahead:
                explained[key[1]] += a - b
            else:
                bad.append((key, a, b))
    if bad:
        die(f"{len(bad)} county x CD x candidate cells disagree with the state "
            f"aggregate in counties NOT ahead of it: {bad[:8]}")
    dsum = defaultdict(int)
    for r in rows:
        if r[9] not in ("UNDER", "OVER"):
            dsum[r[6]] += r[11]
    print("district  precinct_sum  state_published  diff  (explained by "
          "counties ahead of the state version)")
    for k, (d, chs, v) in sorted(meta.items(), key=lambda x: x[1][0]):
        pub = sum(int(x) for x in v)
        diff = dsum[d] - pub
        print(f"  CD{d}  {dsum[d]:>10,}  {pub:>10,}  {diff:+d}  "
              f"({explained[d]:+d})")
        if diff != explained[d]:
            die(f"CD{d}: diff {diff} is not explained by ahead counties "
                f"({explained[d]})")
    print(f"counties ahead of the state aggregate: {len(ahead)} "
          f"{sorted(ahead)}")

    # ---- sidecar must equal the main file key by key ----------------------
    mk = defaultdict(int)
    for r in mrows:
        mk[(r[3], r[4], r[6], r[8])] += r[11]
    main_k = {(r[3], r[4], r[6], r[8]): r[11] for r in rows
              if r[9] not in ("UNDER", "OVER")}
    if mk != main_k:
        die("bymode sidecar does not sum to the main file")
    keys = [(r[3], r[4], r[6], r[8]) for r in rows]
    if len(keys) != len(set(keys)):
        die("duplicate precinct x candidate rows")

    for name, data, cols in (("IA_2026_house_precinct.csv", rows, COLS),
                             ("IA_2026_house_precinct_bymode.csv", mrows,
                              COLS + ["mode"])):
        with open(os.path.join(outdir, name), "w", newline="",
                  encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(cols)
            w.writerows(data)
    uo = sum(r[11] for r in rows if r[9] in ("UNDER", "OVER"))
    print(f"wrote {len(rows)} rows ({len(mrows)} bymode); precincts "
          f"{len({(r[3], r[4]) for r in rows})}; candidate votes "
          f"{sum(dsum.values()):,}; under/over {uo:,}")


if __name__ == "__main__":
    main()
