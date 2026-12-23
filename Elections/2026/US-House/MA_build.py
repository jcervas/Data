#!/usr/bin/env python3
"""Build MA_2026_house_precinct.csv from the ElectionStats certified precinct CSVs.

Usage (from US-House/):

    python3 -I MA_build.py [--raw _raw/MA/<stamp>] [--out MA_2026_house_precinct.csv]

--raw defaults to the snapshot in _raw/MA/latest.txt (MA_fetch.py).

SOURCE: one CSV per CD, 'City/Town, Ward, Pct, <candidates...>, All Others,
Blanks, Total Votes Cast'; row 2 holds each candidate's party (not data); the
last row is TOTALS (comma-formatted) = the published district total.  TOTALS
is excluded from the data and used as the check.

PRECINCT: Massachusetts reports by city/town x ward x precinct.  The three
source fields are composed, unaltered, as
    '<City/Town>, Ward <Ward> Precinct <Pct>'   when Ward is not '-'
    '<City/Town>, Precinct <Pct>'               when Ward is '-'
(the source's own strings, so 'N. Adams', '2A' stay as printed).
precinct_id = NA (ElectionStats publishes no precinct code).

ROWS: each candidate (party from row 2: Democratic DEM, Republican REP,
Unenrolled IND); 'All Others' -> WRITEIN; 'Blanks' -> UNDER (candidate
'Blanks').  'Total Votes Cast' is a control column, never a row; every
precinct must satisfy candidates + All Others + Blanks == Total Votes Cast.

COUNTY: ElectionStats' precinct CSV carries no county.  The town -> county map
is built here from the Census Bureau 2024 Gazetteer county-subdivision file
(_raw/MA/MA_census_gaz_extracted/2024_Gaz_cousubs_national.txt; county FIPS =
GEOID[:5], names checked against the Census 2020 county file).  No MA
municipality spans a county line.  ElectionStats abbreviates 16 names
('E. Bridgewater', 'N. Adams', 'S. Hadley', 'W. Tisbury' ...); the only
rewrite allowed is a leading 'E. '/'N. '/'S. '/'W. ' -> East/North/South/West
for the LOOKUP (the CSV keeps the source string), and the result must be an
exact 351 <-> 351 bijection or the build fails.

TOWNS IN SEVERAL CDs: nine towns are split between two districts on
2026-11-26 (Billerica 3/6, Bedford 5/6, Boston 7/8, Cambridge 5/7, Milton 7/8,
Raynham 4/9, Webster 1/2, Wellesley 4/5, Westminster 2/3); each precinct
appears under the CD(s) whose file lists it.  A precinct listed in two CDs is
reported, not merged.

ASSERTED BEFORE WRITING: per-row control column; every candidate/column sum
== that file's TOTALS row; every CD's candidate totals and Total Votes Cast ==
the contest summary on the ElectionStats search page (a separately generated
surface); 351 towns mapped to 14 counties.
"""
import argparse, collections, csv, html, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id", "district",
        "office", "candidate", "party", "party_raw", "votes", "source_url", "retrieved"]
PARTY = {"Democratic": "DEM", "Republican": "REP", "Unenrolled": "IND"}
ABBR = {"E.": "East", "N.": "North", "S.": "South", "W.": "West"}
SUFFIX = {"Jr.", "Jr", "Sr.", "Sr", "II", "III", "IV"}


def n(s):
    return int(s.replace(",", ""))


def last_first(name):
    parts = name.split()
    if parts[-1] in SUFFIX:
        raise SystemExit(f"suffix in candidate name, handle explicitly: {name!r}")
    return f"{parts[-1]}, {' '.join(parts[:-1])}" if len(parts) > 1 else name


def county_map():
    root = os.path.join(HERE, "_raw", "MA")
    cn = {}
    for ln in open(os.path.join(root, "MA_census_national_county2020.txt"), encoding="utf-8"):
        p = ln.rstrip("\n").split("|")
        if p[0] == "MA":
            cn[p[1] + p[2]] = p[4].replace(" County", "")
    if len(cn) != 14:
        raise SystemExit(f"{len(cn)} MA counties in the Census file")
    g = {}
    for ln in open(os.path.join(root, "MA_census_gaz_extracted", "2024_Gaz_cousubs_national.txt"), encoding="utf-8"):
        p = ln.split("\t")
        if p[0] != "MA" or "not defined" in p[3]:
            continue
        name = re.sub(r"( Town)? (city|town)$", "", p[3].strip())
        if name in g:
            raise SystemExit(f"duplicate gazetteer name {name}")
        g[name] = (cn[p[1][:5]], p[1][:5])
    if len(g) != 351:
        raise SystemExit(f"{len(g)} MA municipalities in the gazetteer")
    return g


def lookup_name(town):
    t = town.split(" ", 1)
    return ABBR[t[0]] + " " + t[1] if len(t) == 2 and t[0] in ABBR else town


def search_summary(path):
    """contest id -> {candidate name: votes, 'All Others', 'Blanks', 'Total Votes Cast'}"""
    s = open(path, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r'<tr id="election-id-(\d+)".*?<table class="candidates".*?</table>', s, flags=re.S):
        d = {}
        for c, v in re.findall(r'<td class="candidate">(.*?)</td>\s*<td class="number">([\d,]+)</td>', m.group(0), flags=re.S):
            nm = re.search(r'<div class="name">(.*?)</div>', c, flags=re.S)
            d[html.unescape(re.sub(r"<[^>]+>|\s+", " ", nm.group(1) if nm else c)).strip()] = n(v)
        out[m.group(1)] = d
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw")
    ap.add_argument("--out", default=os.path.join(HERE, "MA_2026_house_precinct.csv"))
    a = ap.parse_args()
    root = os.path.join(HERE, "_raw", "MA")
    RAW = a.raw or os.path.join(root, open(os.path.join(root, "latest.txt")).read().strip())
    man = json.load(open(os.path.join(RAW, "manifest.json"), encoding="utf-8"))
    retrieved = man["retrieved"]
    cmap = county_map()
    summ = search_summary(os.path.join(RAW, "search.html"))
    print(f"snapshot {RAW}  retrieved {retrieved}")

    out, towns, ok = [], collections.defaultdict(set), True
    for d in range(1, 10):
        f = man["files"][str(d)]
        rows = list(csv.reader(open(os.path.join(RAW, f["file"]), encoding="utf-8-sig", newline="")))
        hdr, prow = rows[0], rows[1]
        if hdr[:3] != ["City/Town", "Ward", "Pct"] or hdr[-3:] != ["All Others", "Blanks", "Total Votes Cast"]:
            raise SystemExit(f"CD{d}: unexpected header {hdr}")
        if any(prow[:3]):
            raise SystemExit(f"CD{d}: row 2 is not the party row: {prow}")
        cands = hdr[3:-3]
        parties = prow[3:3 + len(cands)]
        tot = [r for r in rows[2:] if r[0] == "TOTALS"]
        data = [r for r in rows[2:] if r and r[0] != "TOTALS"]
        if len(tot) != 1 or rows[-1][0] != "TOTALS":
            raise SystemExit(f"CD{d}: TOTALS row not found once at the end")
        tot = [n(x) for x in tot[0][3:]]
        sums = [0] * (len(cands) + 3)
        seen = set()
        for r in data:
            town, ward, pct = r[0], r[1], r[2]
            if not town or not pct or len(r) != len(hdr):
                raise SystemExit(f"CD{d}: malformed row {r}")
            vals = [n(x) for x in r[3:]]
            if sum(vals[:-1]) != vals[-1]:
                raise SystemExit(f"CD{d}: candidates + All Others + Blanks != Total Votes Cast in {r}")
            for i, v in enumerate(vals): sums[i] += v
            prec = f"{town}, Precinct {pct}" if ward == "-" else f"{town}, Ward {ward} Precinct {pct}"
            if prec in seen:
                raise SystemExit(f"CD{d}: precinct listed twice: {prec}")
            seen.add(prec)
            ln = lookup_name(town)
            if ln not in cmap:
                raise SystemExit(f"CD{d}: town {town!r} ({ln!r}) not in the Census gazetteer")
            towns[ln].add(d)
            county, fips = cmap[ln]
            base = {"state": "MA", "state_fips": "25", "county": county, "county_fips": fips,
                    "precinct": prec, "precinct_id": "NA", "district": d, "office": "US House",
                    "source_url": f["url"], "retrieved": retrieved}
            for i, c in enumerate(cands):
                if parties[i] not in PARTY:
                    raise SystemExit(f"CD{d}: unmapped party {parties[i]!r} for {c}")
                out.append({**base, "candidate": last_first(c), "party": PARTY[parties[i]],
                            "party_raw": parties[i], "votes": vals[i]})
            out.append({**base, "candidate": "All Others", "party": "WRITEIN", "party_raw": "NA", "votes": vals[-3]})
            out.append({**base, "candidate": "Blanks", "party": "UNDER", "party_raw": "NA", "votes": vals[-2]})
        good = sums == tot
        sm = summ.get(f["election_id"], {})
        want = {**{c: tot[i] for i, c in enumerate(cands)}, "All Others": tot[-3], "Blanks": tot[-2],
                "Total Votes Cast": tot[-1]}
        good2 = sm == want
        print(f"CD{d} ({f['election_id']}): {len(data)} precincts, Total Votes Cast {tot[-1]:,}; "
              f"rows==TOTALS {'yes' if good else 'NO'}; TOTALS==search-page summary {'yes' if good2 else 'NO ' + str(sm)}")
        ok &= good and good2

    if set(towns) != set(cmap):
        raise SystemExit(f"towns not covered: {sorted(set(cmap) - set(towns))}; extra {sorted(set(towns) - set(cmap))}")
    split = {t: sorted(v) for t, v in towns.items() if len(v) > 1}
    print(f"351 towns, {len({cmap[t][1] for t in towns})} counties; towns in more than one CD: {split}")
    keys = collections.Counter((r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"]) for r in out)
    if any(v > 1 for v in keys.values()):
        raise SystemExit("duplicate precinct x candidate keys")
    pd = collections.defaultdict(set)
    for r in out: pd[(r["county_fips"], r["precinct"])].add(r["district"])
    multi = {k[1]: sorted(v) for k, v in pd.items() if len(v) > 1}
    print(f"precincts listed in more than one CD: {len(multi)} {list(multi.items())[:10]}")
    if not ok:
        raise SystemExit("*** RECONCILIATION FAILED -- CSV NOT WRITTEN ***")
    out.sort(key=lambda r: (r["district"], r["county_fips"], r["precinct"], r["candidate"]))
    tmp = a.out + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader(); w.writerows(out)
    os.replace(tmp, a.out)
    print(f"ALL 9 CDs RECONCILE EXACTLY. rows={len(out)} precincts={len(pd)} total={sum(r['votes'] for r in out):,}")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
