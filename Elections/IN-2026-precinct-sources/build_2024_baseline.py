#!/usr/bin/env python3
"""The 2024 presidential vote under each of Indiana's three maps.

HB 1032 was drawn in December 2025 against 2024 results, and in 2026 it would
have elected nine Democrats. That is not evidence the reconstruction is wrong,
but saying so is worth more if the same map, measured against the election it
was drawn for, comes out nine Republican. This builds that baseline.

The arithmetic is kept honest by doing as little of it as possible:

  A county that one map holds whole needs no estimate at all. Its certified
  2024 total goes to its district and nothing is apportioned. The enacted map
  holds 84 of 92 counties whole; HB 1032 holds 85. So for all but a handful
  the answer is the state's own certified number, unmodified.

  A county a map splits needs the vote divided inside it, and that is the only
  place an estimate enters. The division uses 2024 precinct returns, and the
  county's certified total is the control: precinct shares say how the vote is
  distributed, the certified total says how large it is. Precincts that do not
  match are not dropped on the floor -- scaling to the certified total
  redistributes their votes across the matched ones in proportion, and the
  matched share of each split county is reported so the exposure is visible.

Sources, and why these:

  Certified county totals come from the state's own 2024 archive instance,
  enr.indianavoters.in.gov/archive/2024General, whose settings carry
  Certified: "T". Its OffCatC_1019_A.json holds the presidential race for all
  92 counties and sums to Trump 1,720,347 / Harris 1,163,603, the official
  figures. Note that this archive is the older county-level application: its
  "Download Results" button exports voter statistics only, and it has no
  precinct export. The statewide precinct file is a 2026 feature.

  Precinct returns come from MIT Election Data + Science Lab's 2024
  precinct-level returns (doi:10.7910/DVN/NYTPDU, Indiana file 13731143), the
  open option that needs no credentials. RDH's block-level 2024 file would be
  better still, but its bulk API authenticates with an account password.

MEDSL's Indiana file has two counties that would be a problem if they were
split, and neither is: St. Joseph carries 428 precinct labels for 214
precincts and roughly double the real vote, and Monroe carries 26 labels for
83 precincts and a fraction of it. Scaling to certified county totals absorbs
both, because those counties are held whole by every map here. They are
reported anyway, because the next person to reach for this file should know.

Precinct names are matched to the 2026 precinct layer rather than to 2020
VTDs, because that is what MEDSL's 2024 labels actually are in the counties
that matter -- all 621 of Marion's match exactly, and Marion is the county
HB 1032 cuts four ways. Joining there also means the weights already built for
the three maps can be reused unchanged.

Inputs:
  in_precinct_district_weights.csv    from build_in_weights.py
  geo/downloads/in_2026_vtd.geojson   precinct names -> STFID
  2024-in-precinct-general.tab        MEDSL, downloaded if absent
  (the certified county file is fetched)

Output: in_2024_pres_districts.csv    map, district, pres_dem, pres_rep,
                                      pres_other, pres_total,
                                      two_party_dem_share, basis
"""
import argparse
import collections
import csv
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
GH = HERE.parents[2]
WEIGHTS = HERE / "in_precinct_district_weights.csv"
GEOJSON = HERE / "geo" / "downloads" / "in_2026_vtd.geojson"
MEDSL = HERE / "geo" / "downloads" / "2024" / "2024-in-precinct-general.tab"
MEDSL_URL = ("https://dataverse.harvard.edu/api/access/datafile/13731143"
             "?format=original")
CERT_URL = ("https://enr.indianavoters.in.gov/archive/2024General/data/"
            "OffCatC_1019_A.json")
CERT = HERE / "geo" / "downloads" / "2024" / "OffCatC_1019_A.json"
OUT = HERE / "in_2024_pres_districts.csv"

# The certified statewide result, as a tripwire. If the county file stops
# summing to this, it is not the file this script was written against.
OFFICIAL = {"rep": 1_720_347, "dem": 1_163_603}

MAPS = ("old", "new", "proposed")
LABEL = {"old": "2024 enacted", "new": "2026 enacted",
         "proposed": "HB 1032, rejected"}


def key(s):
    """Precinct names compared on their letters and the value of their digits.

    Punctuation varies freely between sources (`GERMAN - 4250`), and padding
    does too (`BOONE 1` against `BOONE 01`), so neither is allowed to matter.
    """
    s = re.sub(r"[^A-Z0-9]+", " ", s.upper()).strip()
    return re.sub(r"\d+", lambda m: str(int(m.group())), s)


def variants(name):
    """The forms of a MEDSL label worth trying, strictest first.

    Some counties prefix the precinct's own number (`0001 BOONE 1`,
    `01 FAIRFIELD 01`) and some suffix a no-registered-voters marker
    (`PRECINCT 05 NV`). Both are decoration on a name that is otherwise the
    county's own.
    """
    yield key(name)
    lead = re.sub(r"^\s*\d+\s+", "", name)
    if lead != name:
        yield key(lead)
    for base in (name, lead):
        nv = re.sub(r"\s+NV$", "", base.strip(), flags=re.I)
        if nv != base.strip():
            yield key(nv)


def fetch(url, path, label):
    if path.exists() and path.stat().st_size > 1000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"fetching {label}", flush=True)
    subprocess.run(["curl", "-sS", "-f", "-L", "-o", str(path), url],
                   check=True)
    return path


def load_certified():
    """county FIPS -> {dem, rep, other} from the state's certified archive.

    Fetched with curl: the host answers 403 to urllib's default user agent.
    """
    doc = json.loads(fetch(CERT_URL, CERT,
                           "certified 2024 county totals").read_text())
    out = {}
    for reg in doc["Root"]["OfficeCategory"]["Regions"]["Region"]:
        c = reg["MAP_FIPS"][2:]
        cands = reg["RegionSummary"]["Race"]["Candidates"]["Candidate"]
        if isinstance(cands, dict):
            cands = [cands]
        t = collections.Counter()
        for cand in cands:
            party = cand.get("PARTY", "")
            bucket = ("dem" if party == "D" else
                      "rep" if party == "R" else "other")
            t[bucket] += int(cand.get("TOTAL") or 0)
        out[c] = t
    return out


def load_precincts():
    """county FIPS -> {normalized precinct name: STFID}, from the 2026 layer."""
    geo = json.loads(GEOJSON.read_text())
    byc = collections.defaultdict(dict)
    for f in geo["features"]:
        p = f["properties"]
        byc[p["county"]].setdefault(key(p["p26"]), p["p26_stfid"])
    return byc


def load_medsl(path):
    """county FIPS -> {precinct label: {dem, rep, other}} for president."""
    byc = collections.defaultdict(lambda: collections.defaultdict(
        collections.Counter))
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r["office"] != "US PRESIDENT":
                continue
            try:
                v = int(round(float(r["votes"])))
            except (TypeError, ValueError):
                continue
            party = r["party_simplified"]
            bucket = ("dem" if party == "DEMOCRAT" else
                      "rep" if party == "REPUBLICAN" else "other")
            byc[r["county_fips"][2:]][r["precinct"]][bucket] += v
    return byc


def load_weights():
    """STFID -> {map: {district: weight}}, and the districts each map splits."""
    w = collections.defaultdict(lambda: collections.defaultdict(dict))
    for r in csv.DictReader(WEIGHTS.open(newline="")):
        if r["state"] != "IN":
            continue
        w[r["precinct_id"]][r["map"]][r["district"]] = float(r["weight"])
    return w


def county_districts(w, mp):
    """county FIPS -> the district holding it whole, or None if the map splits it.

    Read off the weights rather than the block file: a county is whole on a map
    when every precinct in it sits entirely in one district.
    """
    seen = collections.defaultdict(set)
    for stfid, maps in w.items():
        for cd, weight in maps.get(mp, {}).items():
            seen[stfid[2:5]].add(cd if weight > 0.9999 else None)
            if weight <= 0.9999:
                seen[stfid[2:5]].add(None)
    return {c: (next(iter(v)) if len(v) == 1 and None not in v else None)
            for c, v in seen.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--medsl", default=str(MEDSL))
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    medsl_path = fetch(MEDSL_URL, pathlib.Path(a.medsl),
                       "MEDSL 2024 Indiana precinct returns (63 MB)")

    print("loading certified county totals ...", flush=True)
    cert = load_certified()
    tot = collections.Counter()
    for t in cert.values():
        tot.update(t)
    print(f"  {len(cert)} counties; Trump {tot['rep']:,}  "
          f"Harris {tot['dem']:,}  other {tot['other']:,}")
    for k, v in OFFICIAL.items():
        if tot[k] != v:
            sys.exit(f"certified {k} is {tot[k]:,}, expected {v:,} -- the "
                     f"county file is not what this was written against")
    print("  matches the official certified statewide result")

    p26 = load_precincts()
    med = load_medsl(medsl_path)
    w = load_weights()

    # ---- match MEDSL labels to 2026 precincts, county by county.
    matched = {}           # (county, label) -> STFID
    mshare = {}            # county -> share of its MEDSL two-party vote matched
    for c, labels in med.items():
        idx = p26.get(c, {})
        hit = miss = 0
        for label in labels:
            v = labels[label]["dem"] + labels[label]["rep"]
            for form in variants(label):
                if form in idx:
                    matched[(c, label)] = idx[form]
                    hit += v
                    break
            else:
                miss += v
        mshare[c] = hit / (hit + miss) if hit + miss else 0.0

    # ---- tally, one map at a time.
    tally = {mp: collections.defaultdict(collections.Counter) for mp in MAPS}
    basis = {mp: collections.Counter() for mp in MAPS}
    notes = []
    for mp in MAPS:
        whole = county_districts(w, mp)
        for c, t in sorted(cert.items()):
            cd = whole.get(c)
            if cd:
                # Nothing to divide. The certified county total is the answer.
                tally[mp][cd].update(t)
                basis[mp]["county certified"] += 1
                continue
            # The map splits this county, so the vote has to be placed inside
            # it. Precinct shares give the shape, the certified total the size.
            parts = {lb: v for lb, v in med.get(c, {}).items()
                     if (c, lb) in matched}
            sub = collections.Counter()
            for v in parts.values():
                sub.update(v)
            if not sub["dem"] and not sub["rep"]:
                notes.append(f"{mp}: county {c} is split and has no usable "
                             f"precinct returns; divided by population")
                basis[mp]["population fallback"] += 1
                for stfid, maps in w.items():
                    if stfid[2:5] != c:
                        continue
                    for d, weight in maps.get(mp, {}).items():
                        for b in ("dem", "rep", "other"):
                            tally[mp][d][b] += t[b] * weight / max(
                                1, sum(1 for s in w if s[2:5] == c))
                continue
            scale = {b: (t[b] / sub[b] if sub[b] else 0.0)
                     for b in ("dem", "rep", "other")}
            placed = collections.Counter()
            for lb, v in parts.items():
                stfid = matched[(c, lb)]
                dists = w.get(stfid, {}).get(mp)
                if not dists:
                    # A precinct with no 2020 population carries no weight row.
                    continue
                for d, weight in dists.items():
                    for b in ("dem", "rep", "other"):
                        tally[mp][d][b] += v[b] * scale[b] * weight
                        placed[b] += v[b] * scale[b] * weight
            basis[mp]["precinct returns, scaled to county"] += 1
            for b in ("dem", "rep"):
                lost = t[b] - placed[b]
                if abs(lost) > 0.5:
                    notes.append(f"{mp}: county {c} {b} off by {lost:+.0f} "
                                 f"(precincts with no weight row)")

    rows = []
    for mp in MAPS:
        for d in sorted(tally[mp]):
            c = tally[mp][d]
            dem, rep, oth = c["dem"], c["rep"], c["other"]
            tp = dem + rep
            rows.append({
                "map": mp, "district": d,
                "pres_dem": round(dem), "pres_rep": round(rep),
                "pres_other": round(oth), "pres_total": round(dem + rep + oth),
                "two_party_dem_share": f"{dem / tp:.6f}" if tp else "",
                "basis": "; ".join(f"{k} {v}" for k, v in
                                   sorted(basis[mp].items()))})
    with open(a.out, "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    print(f"\nwrote {a.out}")

    print("\nmatched share of the MEDSL two-party vote, in the counties a map "
          "splits:")
    for mp in MAPS:
        whole = county_districts(w, mp)
        sp = sorted(c for c in cert if not whole.get(c))
        print(f"  {LABEL[mp]:<18} {len(sp)} split: "
              + " ".join(f"{c}:{mshare.get(c, 0):.1%}" for c in sp))
    bad = {c: s for c, s in mshare.items() if s < 0.98}
    print(f"\ncounties where MEDSL matches under 98% of its own two-party "
          f"vote: {len(bad)}")
    for c, s in sorted(bad.items(), key=lambda kv: kv[1]):
        print(f"    {c} {s:.1%}")

    for mp in MAPS:
        sub = [r for r in rows if r["map"] == mp]
        sd = sum(r["pres_dem"] for r in sub)
        sr = sum(r["pres_rep"] for r in sub)
        state = sd / (sd + sr)
        rseats = sum(1 for r in sub if r["pres_rep"] > r["pres_dem"])
        lean = sorted(100 * float(r["two_party_dem_share"]) - 100 * state
                      for r in sub)
        print(f"\n  {LABEL[mp]} -- 2024 president")
        print(f"    {'CD':>4} {'Harris':>10} {'Trump':>10} {'D share':>8}")
        for r in sub:
            print(f"    {r['district']:>4} {r['pres_dem']:>10,} "
                  f"{r['pres_rep']:>10,} "
                  f"{float(r['two_party_dem_share']):>7.1%}")
        print(f"    seats R {rseats} - D {len(sub) - rseats}"
              f"   statewide D {state:.2%}")
        print(f"    lean vs state : "
              + " ".join(f"{x:+5.1f}" for x in lean)
              + f"   spread {lean[-1] - lean[0]:.1f}")

    if notes:
        print(f"\nresiduals and fallbacks ({len(notes)}):")
        for n in notes[:12]:
            print(f"    {n}")


if __name__ == "__main__":
    main()
