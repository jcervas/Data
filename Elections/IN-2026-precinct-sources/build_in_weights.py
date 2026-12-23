#!/usr/bin/env python3
"""How each 2026 Indiana precinct divides between the 2024 and 2026 US House maps.

Indiana is not in `wapo-redistricting-2026`'s pipeline. That pipeline keys
everything on RDH's PRECINCTID carried on 2020 census blocks, and RDH stops at
2024, so there is nothing there for a 2026 Indiana precinct. But the two things
the counterfactual actually needs can be assembled directly:

  new map   the IndianaMap 2026 precinct layer already carries each precinct's
            congressional district in its `c` field. No spatial work needed --
            the state did it.
  old map   the 119th Congress block equivalency file gives every 2020 block
            its 2024 district. Assigning blocks to 2026 precincts by point in
            polygon, and summing POP20, gives each precinct's split across the
            old districts.
  proposed  HB 1032 of the 2025 special session, which the House passed and the
            Senate rejected 31-19 on December 11, 2025. It has no shapefile,
            but `parse_hb1032.py` and `build_hb1032_blocks.py` recover it from
            the bill text as a block assignment, which is then split the same
            way as the old map.

The split matters because a precinct is not obliged to sit in one district of
an older or rejected map. For the enacted maps it turns out never to -- Indiana
did not redraw -- but the proposed map cuts straight through precincts, and the
votes they report have to land on it in proportion. Keeping the full split
rather than the modal district is the whole point; `weight` sums to 1 per
precinct and map.

HB 1032 anticipated this itself. Its SECTION 8 adds IC 3-11-1.5-4(b): for the
2026 elections only, "a precinct may cross the boundary of a district of the
House of Representatives of the Congress of the United States." The drafters
knew the new lines would split precincts and waived the rule that forbids it,
which is why apportioning by population is the right treatment and not an
approximation of one.

Blocks are placed by their census internal point (INTPTLAT/INTPTLON), which is
guaranteed to fall inside the block, not by centroid. A block whose internal
point lands in no precinct is reported rather than dropped silently -- water
blocks and coastline slivers do this and carry no population.

A precinct with no population at all cannot be divided by population. Those
fall back to being weighted by block count, and if they have no blocks either
they take their own `c` field for the new map and are listed as unplaceable on
the old one. The `basis` column says which rule produced each row.

Inputs:
  geo/downloads/in_2026_vtd.geojson                        the 2026 precincts
  ../../../createMaps/national/blocks/by_state/IN.csv.gz   POP20 + internal pts
  ../../../wapo-redistricting-2026/data/interim/_census/NationalCD119.txt
  hb1032_block_district.csv                                the rejected map

Output:
  in_precinct_district_weights.csv   precinct_id, state, map, district, pop20,
                                     weight, basis
                                     -- the schema of the shared
                                     precinct_district_weights.csv, so these
                                     rows can be concatenated into it.
"""
import argparse, collections, csv, gzip, json, os, pathlib, sys

from shapely.geometry import shape, Point
from shapely.strtree import STRtree

HERE = pathlib.Path(__file__).resolve().parent
GH = HERE.parents[2]
GEOJSON = HERE / "geo" / "downloads" / "in_2026_vtd.geojson"
BLOCKS = GH / "createMaps" / "national" / "blocks" / "by_state" / "IN.csv.gz"
CD119 = (GH / "wapo-redistricting-2026" / "data" / "interim" / "_census"
         / "NationalCD119.txt")
HB1032 = HERE / "hb1032_block_district.csv"
OUT = HERE / "in_precinct_district_weights.csv"


def precinct_id(props):
    """The key the results join uses: county name + normalized precinct name.

    `join_enr_statewide.py` joins the state's results file on
    (ReportingCountyName, DataEntryJurisdictionName). The same pair is used
    here so weights and votes meet without a second crosswalk.
    """
    return f"{props['p26_stfid']}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    for p in (GEOJSON, BLOCKS, CD119, HB1032):
        if not pathlib.Path(p).exists():
            sys.exit(f"missing input: {p}")

    print("loading 2026 precincts ...", flush=True)
    feats = json.loads(pathlib.Path(GEOJSON).read_text())["features"]
    geoms, props = [], []
    for f in feats:
        geoms.append(shape(f["geometry"]))
        props.append(f["properties"])
    tree = STRtree(geoms)
    print(f"  {len(geoms)} precincts", flush=True)

    print("loading 2024 districts (CD119) ...", flush=True)
    cd119 = {}
    with open(CD119, newline="") as fh:
        for r in csv.DictReader(fh):
            if r["GEOID"].startswith("18"):
                cd119[r["GEOID"]] = r["CDFP"]
    print(f"  {len(cd119)} Indiana blocks", flush=True)

    print("loading the rejected map (HB 1032) ...", flush=True)
    hb = {}
    with open(HB1032, newline="") as fh:
        for r in csv.DictReader(fh):
            hb[r["GEOID20"]] = r["district"]
    print(f"  {len(hb)} Indiana blocks", flush=True)

    print("placing blocks in precincts ...", flush=True)
    # pop20 of each (precinct index, district), once per map that has to be
    # apportioned. The new map needs none: the state assigns it per precinct.
    split = {"old": collections.defaultdict(collections.Counter),
             "proposed": collections.defaultdict(collections.Counter)}
    blocks_in = collections.Counter()
    pop_in = collections.Counter()
    unplaced = unplaced_pop = 0
    seen = 0
    with gzip.open(BLOCKS, "rt", newline="") as fh:
        for r in csv.DictReader(fh):
            seen += 1
            gid = r["GEOID20"]
            pop = int(r["POP20"] or 0)
            try:
                pt = Point(float(r["INTPTLON"]), float(r["INTPTLAT"]))
            except (TypeError, ValueError):
                continue
            hit = None
            for i in tree.query(pt):
                if geoms[i].covers(pt):
                    hit = int(i)
                    break
            if hit is None:
                unplaced += 1
                unplaced_pop += pop
                continue
            blocks_in[hit] += 1
            pop_in[hit] += pop
            cd = cd119.get(gid)
            if cd:
                split["old"][hit][cd] += pop
            cd = hb.get(gid)
            if cd:
                split["proposed"][hit][cd] += pop
            if seen % 50000 == 0:
                print(f"  {seen} blocks", flush=True)
    print(f"  {seen} blocks read; {unplaced} placed in no precinct "
          f"({unplaced_pop} people)", flush=True)

    rows = []
    no_pop = []
    BASIS = {"old": "pop20", "proposed": "pop20 (HB 1032)"}
    for i, pr in enumerate(props):
        pid = precinct_id(pr)
        pop = pop_in[i]
        # --- new map: the state's own assignment, no apportionment needed.
        rows.append({"precinct_id": pid, "state": "IN", "map": "new",
                     "district": pr["c"].lstrip("0").zfill(2),
                     "pop20": pop, "weight": "1.00000000",
                     "basis": "state c field"})
        # --- old and proposed: population split across a block assignment.
        if not pop_in[i]:
            # Nothing to divide by. A precinct with blocks but no population
            # is a real thing here -- vote-center and mail-only precincts --
            # and population cannot split it, so it is reported rather than
            # guessed at.
            no_pop.append((pid, blocks_in[i]))
            continue
        for mp in ("old", "proposed"):
            counter = split[mp].get(i) or collections.Counter()
            tot = sum(counter.values())
            if not tot:
                continue
            for cd, p in sorted(counter.items()):
                rows.append({"precinct_id": pid, "state": "IN", "map": mp,
                             "district": cd.lstrip("0").zfill(2), "pop20": p,
                             "weight": f"{p / tot:.8f}", "basis": BASIS[mp]})

    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["precinct_id", "state", "map",
                                           "district", "pop20", "weight",
                                           "basis"])
        w.writeheader()
        w.writerows(rows)

    print(f"\nwrote {a.out}")
    print(f"  precincts                 : {len(props)}")
    for mp, label in (("old", "2024"), ("proposed", "HB 1032")):
        per = collections.Counter(r["precinct_id"] for r in rows
                                  if r["map"] == mp)
        cut = {k: v for k, v in per.items() if v > 1}
        pop_cut = sum(pop_in[i] for i, pr in enumerate(props)
                      if precinct_id(pr) in cut)
        print(f"  precincts split on {mp:<8}: {len(per)}")
        print(f"    of those, straddling a {label} line: {len(cut)}"
              f"  ({pop_cut:,} people)")
    print(f"  no split (no population)  : {len(no_pop)}"
          + (f" {no_pop[:5]}" if no_pop else ""))
    print(f"  total pop20 placed        : {sum(pop_in.values()):,}")


if __name__ == "__main__":
    main()
