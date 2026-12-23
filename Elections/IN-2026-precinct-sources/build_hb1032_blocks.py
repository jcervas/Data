#!/usr/bin/env python3
"""Turn HB 1032's legal description into a 2020 census block assignment file.

`parse_hb1032.py` produces the bill's own nesting -- whole counties, whole
townships, whole precincts, individual blocks. This resolves that nesting
against census geography so every one of Indiana's 204,568 blocks carries the
district the rejected map would have put it in. That is the same shape as the
119th Congress block equivalency file the enacted maps come from, so the two
are directly comparable.

Three lookups do the work:

  county     the block GEOID carries it (characters 3-5).
  precinct   the 2020 VTD block assignment file gives each block a VTD code,
             and the TIGER VTD layer gives that code a name.
  township   point in polygon against the TIGER county subdivision layer,
             using the block's census internal point. Only the seven split
             counties need it, so this stays cheap.

Precinct names, and why the match is not just a string compare: Marion County's
precinct names in the bill are the 2020 VTD names with the township component
dropped -- the bill's `WS-01` is the census `WAS-WS-01`, its `20-01` is
`LAW-20-01`. All 600 of Marion's stripped names are distinct, so dropping the
leading component is unambiguous; the script checks that before relying on it.
Every other split county matches on the name as printed.

Precedence runs from the specific to the general -- an individually named block
beats the precinct it sits in, which beats the township, which beats the county.
A legal description is meant to make the levels disjoint, so any block that two
levels claim for different districts is a contradiction in the bill rather than
a tie to break: those are counted and reported, not silently resolved.

Inputs, downloaded to geo/downloads/census/ if absent:
  BlockAssign_ST18_IN.zip        2020 VTD block assignment file
  tl_2020_18_vtd20.zip           VTD names
  tl_2020_18_cousub.zip          township polygons
and, already in the tree:
  hb1032_plan.json
  ../../../createMaps/national/blocks/by_state/IN.csv.gz

Output: hb1032_block_district.csv   GEOID20, district, basis
"""
import argparse
import collections
import csv
import gzip
import json
import pathlib
import re
import subprocess
import sys
import zipfile

from shapely.geometry import shape, Point
from shapely.strtree import STRtree

HERE = pathlib.Path(__file__).resolve().parent
GH = HERE.parents[2]
CENSUS = HERE / "geo" / "downloads" / "census"
PLAN = HERE / "hb1032_plan.json"
BLOCKS = GH / "createMaps" / "national" / "blocks" / "by_state" / "IN.csv.gz"
OUT = HERE / "hb1032_block_district.csv"

SOURCES = {
    "BlockAssign_ST18_IN.zip":
        "https://www2.census.gov/geo/docs/maps-data/data/baf2020/"
        "BlockAssign_ST18_IN.zip",
    "tl_2020_18_vtd20.zip":
        "https://www2.census.gov/geo/tiger/TIGER2020PL/LAYER/VTD/2020/"
        "tl_2020_18_vtd20.zip",
    "tl_2020_18_cousub.zip":
        "https://www2.census.gov/geo/tiger/TIGER2020/COUSUB/"
        "tl_2020_18_cousub.zip",
    "national_county2020.txt":
        "https://www2.census.gov/geo/docs/reference/codes2020/"
        "national_county2020.txt",
}

CSV_QUOTE = re.compile(r'^"(.*)"$')


def norm(s):
    return re.sub(r"\s+", " ", s.strip().upper())


def key(s):
    """A precinct name with its numbers compared as numbers.

    The bill writes Greene County's precincts unpadded -- `RICHLAND 1` where
    the census VTD is `RICHLAND 01` -- so every run of digits is reduced to its
    value before comparing. The same rule makes Marion's `01-01` meet
    `CENTER-01-01`.
    """
    return re.sub(r"\d+", lambda m: str(int(m.group())), norm(s))


def fetch():
    CENSUS.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        p = CENSUS / name
        if p.exists() and p.stat().st_size > 1000:
            continue
        print(f"fetching {name}", flush=True)
        subprocess.run(["curl", "-sS", "-f", "-o", str(p), url], check=True)
    return CENSUS


def shp_to(fmt, zip_path, layer, out, fields):
    """ogr2ogr straight out of the zip, so nothing is unpacked to disk."""
    if out.exists():
        return out
    subprocess.run(["ogr2ogr", "-f", fmt, str(out),
                    f"/vsizip/{zip_path}/{layer}", "-select", ",".join(fields)],
                   check=True, capture_output=True)
    return out


def read_csv_rows(path):
    with open(path, newline="") as fh:
        yield from csv.DictReader(fh)


def load_counties(cousub_geojson):
    """county FIPS -> set of (township name) and name -> FIPS, from COUSUB."""
    feats = json.loads(cousub_geojson.read_text())["features"]
    polys, meta = [], []
    for f in feats:
        p = f["properties"]
        polys.append(shape(f["geometry"]))
        meta.append((p["GEOID"][2:5], norm(p["NAME"])))
    return polys, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=str(PLAN))
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    d = fetch()
    vtd_csv = shp_to("CSV", d / "tl_2020_18_vtd20.zip", "tl_2020_18_vtd20.shp",
                     d / "vtd20_names.csv",
                     ["COUNTYFP20", "VTDST20", "NAME20"])
    cousub_json = shp_to("GeoJSON", d / "tl_2020_18_cousub.zip",
                         "tl_2020_18_cousub.shp", d / "cousub20.geojson",
                         ["GEOID", "NAME"])

    plan = json.loads(pathlib.Path(a.plan).read_text())
    districts = plan["districts"]

    # ---- county name -> FIPS, from the census layer rather than a typed list.
    polys, meta = load_counties(cousub_json)
    by_county = collections.defaultdict(set)
    for fips, name in meta:
        by_county[fips].add(name)

    # Nothing in the tree pairs an Indiana county name with its FIPS -- the
    # precinct crosswalk carries FIPS only -- so take the pairing from the
    # census county code file.
    cty = {}
    with open(d / "national_county2020.txt", newline="") as fh:
        for line in fh:
            f = line.rstrip("\r\n").split("|")
            if len(f) > 4 and f[1] == "18":
                cty[norm(re.sub(r"\s+County$", "", f[4]))] = f[2]
    if len(cty) != 92:
        sys.exit(f"expected 92 Indiana counties, got {len(cty)}")
    missing = [c for dd in districts.values() for c in dd["counties"]
               if c not in cty]
    if missing:
        sys.exit(f"county name not resolvable to FIPS: {sorted(set(missing))}")

    county_district = {}
    for cd, dd in districts.items():
        for c in dd["counties"]:
            county_district[cty[c]] = cd

    split_fips = {}
    for cd, dd in districts.items():
        for level in ("townships", "precincts"):
            for c, _ in dd[level]:
                if c not in cty:
                    sys.exit(f"split county not resolvable: {c}")
                split_fips[cty[c]] = c

    # ---- townships
    twp_district = {}
    for cd, dd in districts.items():
        for c, t in dd["townships"]:
            twp_district[(cty[c], norm(t))] = cd
    for (fips, t) in twp_district:
        if t not in by_county[fips]:
            sys.exit(f"township {t} not in county {fips} per census")

    # ---- precincts: 2020 VTD names, and the township-stripped variant
    vtd_name = {}
    for r in read_csv_rows(vtd_csv):
        fips = CSV_QUOTE.sub(r"\1", r["COUNTYFP20"])
        code = CSV_QUOTE.sub(r"\1", r["VTDST20"])
        vtd_name[(fips, code)] = norm(r["NAME20"])

    # Two indexes per county, each built over the whole county before anything
    # is resolved, so the looser one can never shadow a name the stricter one
    # would have taken. The stripped index is used only where it is injective.
    exact = collections.defaultdict(dict)
    stripped = collections.defaultdict(dict)
    clashes = collections.Counter()
    for (fips, _), name in vtd_name.items():
        exact[fips][key(name)] = name
        if "-" in name:
            tail = key(name).split("-", 1)[1]
            if tail in stripped[fips]:
                clashes[fips] += 1
            stripped[fips][tail] = name

    prec_district, prec_basis = {}, collections.Counter()
    for cd, dd in districts.items():
        for c, p in dd["precincts"]:
            fips, k = cty[c], key(p)
            if k in exact[fips]:
                pk = (fips, exact[fips][k])
                prec_basis["exact"] += 1
            elif k in stripped[fips] and not clashes[fips]:
                pk = (fips, stripped[fips][k])
                prec_basis["township stripped"] += 1
            else:
                sys.exit(f"precinct {c} {p!r} matches no 2020 VTD "
                         f"({'ambiguous' if clashes[fips] else 'unknown'})")
            if pk in prec_district and prec_district[pk] != cd:
                sys.exit(f"precinct {pk} claimed by CD-{prec_district[pk]} "
                         f"and CD-{cd}")
            prec_district[pk] = cd

    block_district = {}
    for cd, dd in districts.items():
        for b in dd["blocks"]:
            block_district[b] = cd

    print(f"counties whole      : {len(county_district)}")
    print(f"counties split      : {len(split_fips)}")
    print(f"townships named     : {len(twp_district)}")
    print(f"precincts named     : {len(prec_district)} "
          f"({dict(prec_basis)})")
    print(f"blocks named        : {len(block_district)}")

    # ---- block -> VTD
    baf = {}
    with zipfile.ZipFile(CENSUS / "BlockAssign_ST18_IN.zip") as z:
        with z.open("BlockAssign_ST18_IN_VTD.txt") as fh:
            next(fh)
            for line in fh:
                bid, fips, code = line.decode().rstrip("\r\n").split("|")
                baf[bid] = (fips, code)
    print(f"VTD assignments     : {len(baf)}")

    # ---- township polygons, only for the split counties
    idx, tmeta = [], []
    for poly, (fips, name) in zip(polys, meta):
        if fips in split_fips:
            idx.append(poly)
            tmeta.append((fips, name))
    tree = STRtree(idx)
    print(f"township polygons   : {len(idx)} in the split counties")

    rows = []
    basis = collections.Counter()
    pop = collections.Counter()
    unassigned, conflicts = [], []
    with gzip.open(BLOCKS, "rt", newline="") as fh:
        for r in csv.DictReader(fh):
            gid = r["GEOID20"]
            fips = gid[2:5]
            p = int(r["POP20"] or 0)
            cd = block_district.get(gid)
            how = "block"
            if cd is None and fips in county_district:
                cd, how = county_district[fips], "county"
            if cd is None:
                vt = baf.get(gid)
                if vt and (fips, vtd_name.get(vt)) in prec_district:
                    cd, how = prec_district[(fips, vtd_name[vt])], "precinct"
            if cd is None:
                try:
                    pt = Point(float(r["INTPTLON"]), float(r["INTPTLAT"]))
                except (TypeError, ValueError):
                    pt = None
                if pt is not None:
                    for i in tree.query(pt):
                        if idx[i].covers(pt) and tmeta[i][0] == fips:
                            tkey = (fips, tmeta[i][1])
                            if tkey in twp_district:
                                cd, how = twp_district[tkey], "township"
                            break
                    if cd is None:
                        # A block whose internal point falls outside every
                        # township polygon -- water, or a sliver on a township
                        # line. Take the nearest township in its own county.
                        # Indiana townships tile their county, so "nearest"
                        # here is a rounding decision on a boundary, not a
                        # guess about which county the block is in.
                        best = min(
                            (j for j in range(len(idx))
                             if tmeta[j][0] == fips
                             and (fips, tmeta[j][1]) in twp_district),
                            key=lambda j: idx[j].distance(pt), default=None)
                        if best is not None:
                            cd = twp_district[(fips, tmeta[best][1])]
                            how = "township (nearest)"
            if cd is None:
                unassigned.append((gid, p, baf.get(gid)))
                continue
            # a block named individually inside a county named whole would be
            # the bill contradicting itself
            if how == "block" and fips in county_district:
                conflicts.append((gid, cd, county_district[fips]))
            rows.append((gid, cd, how))
            basis[how] += 1
            pop[cd] += p

    with open(a.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["GEOID20", "district", "basis"])
        w.writerows(rows)

    total = sum(pop.values())
    print(f"\nwrote {a.out}")
    print(f"  blocks assigned : {len(rows):,}  {dict(basis)}")
    print(f"  unassigned      : {len(unassigned)} "
          f"({sum(p for _, p, _ in unassigned)} people)")
    for gid, p, vt in unassigned[:10]:
        print(f"      {gid} pop {p} vtd {vt} -> "
              f"{vtd_name.get(vt) if vt else None}")
    if conflicts:
        print(f"  CONTRADICTIONS  : {len(conflicts)} {conflicts[:5]}")
    print(f"  population      : {total:,}")
    ideal = total / 9
    print(f"\n{'CD':>4} {'pop20':>10} {'dev from ideal':>16}")
    for cd in sorted(pop):
        print(f"{cd:>4} {pop[cd]:>10,} {pop[cd] - ideal:>+16,.0f}")


if __name__ == "__main__":
    main()
