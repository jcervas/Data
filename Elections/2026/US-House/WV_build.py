#!/usr/bin/env python3
"""Build WV_2026_house_precinct.csv from a WV_fetch.py snapshot.

Usage: python3 -I WV_build.py <raw_root> <out.csv> [--retrieved ISO8601]

  <raw_root>  normally _raw/WV; LATEST there names the snapshot
              (snapshots/<stamp>/ with state/, counties/, WV_fetch_manifest.json)
County FIPS come from _raw/WV/national_county2020.txt (Census 2020).

Each county's json/ALL.json element is a reporting unit: A = precinct name,
C = contest keys, V = votes aligned POSITIONALLY to that contest's CH / P in
the same county's json/en/summary.json. A == "-1" is Clarity's county
aggregate and is excluded (include it and every number doubles).

ASSERTIONS -- exits non-zero and writes nothing on any failure:
  * exactly one A == "-1" aggregate per county; len(V) == len(CH)
  * exactly one US House contest per county (no WV county is split)
  * per county x candidate: precinct sum == the county summary.json V
  * per county x candidate against the STATE aggregate (state ALL.json,
    A = county): exact, except counties whose own version is newer than the
    state's -- listed, never adjusted
  * district x candidate sums vs the state summary.json; any difference must
    be wholly explained by counties ahead of the state version
  * every candidate name and party code is mapped (no silent "OTH")

precinct_id is the trailing token of the printed name ("PRECINCT 103A" ->
"103A"); Clarity publishes no separate code. No undervotes / overvotes and no
mode split are published for WV, so neither is written.
"""
import collections
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIPSF = os.path.join(HERE, "_raw", "WV", "national_county2020.txt")
PARTY = {"REP": "REP", "DEM": "DEM", "CST": "CON", "LBN": "LIB", "GRN": "GRN",
         "IND": "IND", "MTN": "OTH", "NPA": "NPA", "NON": "IND"}
# Clarity prints "FIRST [MIDDLE] LAST" in caps; mapped explicitly, no splitting.
NAME = {
    "CAROL MILLER": "Miller, Carol",
    "VINCE GEORGE": "George, Vince",
    "BELINDA FOX-SPENCER": "Fox-Spencer, Belinda",
    "RILEY MOORE": "Moore, Riley",
    "ACE PARSI": "Parsi, Ace",
}
CD = re.compile(r"U\.S\. HOUSE OF REPRESENTATIVES, (\d+)(?:st|nd|rd|th) "
                r"Congressional District$")
COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]


def die(msg):
    sys.exit(f"WV_build: FAILED -- {msg}")


def house_meta(summary):
    out = {}
    for x in summary:
        m = CD.match(x["C"].strip())
        if m:
            out[str(x["K"])] = (int(m.group(1)), x["CH"], x["P"], x["V"])
    return out


def main():
    args = sys.argv[1:]
    retrieved = None
    if "--retrieved" in args:
        i = args.index("--retrieved")
        retrieved = args[i + 1]
        del args[i:i + 2]
    if len(args) != 2:
        die("usage: WV_build.py <raw_root> <out.csv> [--retrieved ISO]")
    raw, out = os.path.abspath(args[0]), args[1]
    if os.path.exists(os.path.join(raw, "LATEST")):
        raw = os.path.join(raw, open(os.path.join(raw, "LATEST")).read().strip())
    man = json.load(open(os.path.join(raw, "WV_fetch_manifest.json")))
    retrieved = retrieved or man["retrieved"]
    sver = int(man["state_ver"])
    print(f"snapshot {raw}; state ver {sver}; banner {man['site_banner']!r}")

    fips = {}
    for line in open(FIPSF, encoding="utf-8"):
        p = line.rstrip("\n").split("|")
        if len(p) > 4 and p[0] == "WV":
            fips[p[4].replace(" County", "")] = p[1] + p[2]
    if len(fips) != 55:
        die(f"{FIPSF}: {len(fips)} WV counties")
    recs = man["counties"]
    if len(recs) != 55 or any("ver" not in r for r in recs):
        die("manifest does not hold 55 fetched counties")

    rows, ctot = [], collections.Counter()
    for rec in sorted(recs, key=lambda r: r["county"]):
        slug = rec["county"]
        county = slug.replace("_", " ")
        if county not in fips:
            die(f"{county!r} not in the Census file")
        cf = fips[county]
        summ = json.load(open(os.path.join(raw, "counties",
                                           f"{slug}.summary.json")))
        allj = json.load(open(os.path.join(raw, "counties",
                                           f"{slug}.ALL.json")))["Contests"]
        house = house_meta(summ)
        if len(house) != 1:
            die(f"{county}: {len(house)} US House contests in summary.json")
        if sum(1 for u in allj if u["A"] == "-1") != 1:
            die(f"{county}: expected exactly one A == '-1' aggregate")
        src = rec["ALL_url"]
        csum = collections.Counter()
        for u in allj:
            name = u["A"]
            if name == "-1":
                continue
            if len(u["C"]) != len(u["V"]):
                die(f"{county} {name}: len(C) != len(V)")
            for k, votes in zip(u["C"], u["V"]):
                if str(k) not in house:
                    continue
                dist, chs, parties, _ = house[str(k)]
                if len(votes) != len(chs):
                    die(f"{county} {name}: {len(votes)} votes, {len(chs)} CH")
                tok = name.split()
                pid = tok[-1] if len(tok) > 1 else "NA"
                for ch, pty, v in zip(chs, parties, votes):
                    if ch not in NAME:
                        die(f"{county}: unmapped candidate {ch!r}")
                    if pty not in PARTY:
                        die(f"{county}: unmapped party {pty!r} for {ch!r}")
                    v = int(v)
                    csum[ch] += v
                    ctot[(county, dist, ch)] += v
                    rows.append([
                        "WV", "54", county, cf, name, pid, dist, "US House",
                        NAME[ch], PARTY[pty], pty, v, src, retrieved])
        dist, chs, _, cv = next(iter(house.values()))
        for ch, v in zip(chs, cv):
            if csum[ch] != int(v):
                die(f"{county} {ch}: precincts {csum[ch]} != county "
                    f"summary {v}")

    # ---- the state aggregate ---------------------------------------------
    ssum = json.load(open(os.path.join(raw, "state", "summary.json")))
    smeta = house_meta(ssum)
    sall = json.load(open(os.path.join(raw, "state", "ALL.json")))["Contests"]
    stot = collections.Counter()
    for u in sall:
        if u["A"] == "-1":
            continue
        for k, v in zip(u["C"], u["V"]):
            if str(k) in smeta:
                for ch, n in zip(smeta[str(k)][1], v):
                    stot[(u["A"].replace("_", " "), smeta[str(k)][0], ch)] += \
                        int(n)
    ahead = {r["county"].replace("_", " ") for r in recs
             if int(r["ver"]) > sver}
    bad, explained = [], collections.Counter()
    for key in sorted(set(ctot) | set(stot)):
        a, b = ctot.get(key, 0), stot.get(key, 0)
        if a != b:
            if key[0] in ahead:
                explained[(key[1], key[2])] += a - b
            else:
                bad.append((key, a, b))
    if bad:
        die(f"{len(bad)} county x candidate cells disagree with the state "
            f"aggregate in counties not ahead of it: {bad[:8]}")
    dsum = collections.Counter()
    for r in rows:
        dsum[(r[6], r[8])] += r[11]
    for k, (d, chs, _, v) in sorted(smeta.items(), key=lambda x: x[1][0]):
        for ch, n in zip(chs, v):
            diff = dsum[(d, NAME[ch])] - int(n)
            print(f"  CD{d} {ch:22s} precincts {dsum[(d, NAME[ch])]:>8,} "
                  f"state {int(n):>8,} diff {diff:+d}")
            if diff != explained[(d, ch)]:
                die(f"CD{d} {ch}: diff {diff} not explained by ahead counties")
    print(f"counties ahead of the state aggregate: {sorted(ahead)}")

    keys = [(r[3], r[4], r[6], r[8]) for r in rows]
    if len(keys) != len(set(keys)):
        die("duplicate precinct x candidate rows")
    rows.sort(key=lambda r: (r[3], r[4], r[8]))
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLS)
        w.writerows(rows)
    zero = collections.Counter()
    for r in rows:
        zero[(r[2], r[4])] += r[11]
    print(f"wrote {out}: {len(rows)} rows, "
          f"{len({(r[3], r[4]) for r in rows})} precincts, "
          f"{sum(r[11] for r in rows):,} votes; zero-vote precincts "
          f"{sorted(k for k, v in zero.items() if v == 0)}")


if __name__ == "__main__":
    main()
