import csv, glob, json, os, re, sys, collections

RAW = sys.argv[1]           # _raw/WV/clarity_counties
FIPSFILE = sys.argv[2]      # national_county2020.txt
OUT = sys.argv[3]
RETR = sys.argv[4]

fips = {}
with open(FIPSFILE, encoding="utf-8") as fh:
    next(fh)
    for line in fh:
        p = line.rstrip("\n").split("|")
        if len(p) > 4 and p[0] == "WV":
            fips[p[4].replace(" County", "")] = p[1] + p[2]
assert len(fips) == 55, len(fips)

PARTY = {"REP": "REP", "DEM": "DEM", "CST": "CON", "LBN": "LIB", "GRN": "GRN",
         "IND": "IND", "MTN": "OTH", "NPA": "NPA", "NON": "IND", "": "OTH"}
# Clarity prints names as "FIRST [MIDDLE] LAST" in caps; the five House
# candidates are mapped explicitly, no splitting heuristic.
NAME = {
    "CAROL MILLER": "Miller, Carol",
    "VINCE GEORGE": "George, Vince",
    "BELINDA FOX-SPENCER": "Fox-Spencer, Belinda",
    "RILEY MOORE": "Moore, Riley",
    "ACE PARSI": "Parsi, Ace",
}
CD = re.compile(r"U\.S\. HOUSE OF REPRESENTATIVES, (\d+)(?:st|nd|rd|th) Congressional District$")

rows = []
by_cd = collections.Counter()
precincts = set()
counties = set()
zero_prec = []

files = sorted(glob.glob(os.path.join(RAW, "*_summary.json")))
assert len(files) == 55, len(files)

for sf in files:
    base = os.path.basename(sf)
    county, eid, ver, _ = base.split("_")
    allf = os.path.join(RAW, f"{county}_{eid}_{ver}_all.json")
    summ = json.load(open(sf, encoding="utf-8"))
    allj = json.load(open(allf, encoding="utf-8"))["Contests"]
    cfips = fips[county]
    counties.add(county)

    house = {}
    for x in summ:
        m = CD.match(x["C"])
        if m:
            house[x["K"]] = (int(m.group(1)), x["CH"], x["P"], x["V"])
    assert len(house) == 1, (county, list(house))

    src = (f"https://results.enr.clarityelections.com/WV/{county}/{eid}/{ver}"
           f"/json/ALL.json")

    county_sum = collections.Counter()
    for p in allj:
        name = p["A"]
        if name == "-1":          # Clarity county-total aggregate row
            continue
        for k, votes in zip(p["C"], p["V"]):
            if k not in house:
                continue
            dist, chs, parties, _tot = house[k]
            assert len(votes) == len(chs), (county, name, k, votes, chs)
            precincts.add((cfips, name))
            tot = 0
            pid = name.split()[-1] if name.split()[-1] != name else "NA"
            for ch, pty, v in zip(chs, parties, votes):
                v = int(v)
                tot += v
                county_sum[ch] += v
                by_cd[(dist, ch)] += v
                rows.append({
                    "state": "WV", "state_fips": "54", "county": county,
                    "county_fips": cfips, "precinct": name, "precinct_id": pid,
                    "district": dist, "office": "US House",
                    "candidate": NAME[ch], "party": PARTY[pty],
                    "party_raw": pty, "votes": v,
                    "source_url": src, "retrieved": RETR,
                })
            if tot == 0:
                zero_prec.append((county, name))
    # per-county reconciliation against the county's own published totals
    dist, chs, parties, cv = next(iter(house.values()))
    for ch, v in zip(chs, cv):
        if county_sum[ch] != int(v):
            print(f"MISMATCH {county} {ch}: precincts={county_sum[ch]} "
                  f"published={v}", file=sys.stderr)

rows.sort(key=lambda r: (r["county_fips"], r["precinct"], r["candidate"]))
COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]
with open(OUT, "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)

print(f"rows={len(rows)} precincts={len(precincts)} counties={len(counties)} "
      f"total_votes={sum(r['votes'] for r in rows)}")
print(f"zero-vote precincts ({len(zero_prec)}): {zero_prec}")
for (d, ch), v in sorted(by_cd.items()):
    print(f"CD{d} {ch}: {v}")
