#!/usr/bin/env python3
"""Municipality first, then down: cells for a county with no precinct map.

A Pennsylvania precinct never crosses a municipal line, so a county's
municipal map is a precinct map that has not been split yet. The Census
publishes municipal boundaries every year as county subdivisions, and on
2026-11-16 the 2024 ones were checked against five counties' precincts: not
one of 310 voting districts crosses a 2024 municipal line (see the README,
"Municipal lines as precinct lines, checked against 2024"). So for a county
whose precincts cannot be drawn, the municipality is the floor, and the work
is going down from it as far as the evidence allows.

Every cell says how far down it got and how. **None of this is a real
precinct map, and every cell is marked so that it can be swapped out when
the county's own layer arrives.**

    level       confidence    what the polygon is
    precinct    exact         the precinct IS the whole municipality, which
                              holds no other: its boundary is the
                              municipal boundary by law
    precinct    provisional   a district from a sub-municipal source (the
                              county's own older layer), taken only where
                              that municipality's district names match its
                              2026 precinct names one for one, and clipped
                              to the current municipal boundary
    precinct    provisional   a whole ward, rebuilt as the union of that
                              ward's older districts, for a precinct named
                              by its ward alone ("MONONGAHELA 2W")
    ward        aggregate     a ward whose districts were redrawn: the ward
                              line holds, the lines inside it do not
    municipality aggregate    the municipality holds several precincts and
                              nothing says how it is split

"Provisional" means matching names, not confirmed lines. A municipality
could keep three districts with the same numbers and still have moved the
lines between them, and only the county can say it did not.

Nothing here goes into `pa_2026_governor_precinct.csv` or into
`geo/{County}_precincts.geojson`, which mean real precinct maps. The cells go
to `pa_2026_governor_cells.csv` and `geo/{County}_cells.geojson`, and
`cell_precincts` on every row names the precincts that were added up.

    python3 build_muni_cells.py
    python3 build_muni_cells.py --county Washington

Mifflin was here until its own 26-precinct layer was found; a county leaves
COUNTIES the day it gets one.
"""
import argparse
import collections
import csv
import glob
import json
import math
import os
import re
import urllib.parse

from shapely.geometry import mapping, shape
from shapely.ops import transform, unary_union

import fetch_arcgis as A
import state_counties

HERE = os.path.dirname(os.path.abspath(__file__))
GEO = os.path.join(HERE, "geo")
GOV = os.path.join(HERE, "pa_2026_governor_precinct.csv")
OUT = os.path.join(HERE, "pa_2026_governor_cells.csv")
MCD = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
       "Places_CouSub_ConCity_SubMCD/MapServer/1")
MUNI_SOURCE = "Census county subdivision (TIGERweb current)"

# A county belongs here only when its precincts cannot be drawn. `down` is an
# optional sub-municipal source -- an older districting, used only where its
# names agree with the 2026 precincts. Each district is placed in the
# municipality containing its interior point, and its name is read with that
# municipality's name taken off the front.
#
# Washington's is the state's 2020 voting districts, not the county's own
# July 2022 layer on PASDA, although the two are the same 180-district plan
# with the same names. The county's layer draws its own municipal lines, and
# they are not the Census's: Washington city's districts spill 11% outside
# the city and Canonsburg's leave 5% of the borough uncovered, with no water
# to explain either. The 2020 districts are built from Census blocks and fit
# the current municipal lines to an IoU of 0.999 or better in every one of
# the 33 municipalities that hold more than one, so cells cut from them tile
# the municipal map instead of overlapping it.
VTD = ("https://services3.arcgis.com/dBSpWiMm4bd648G0/arcgis/rest/services/"
       "Voting_Districts/FeatureServer/0")
def vtd(fips, label="the state's 2020 voting district (Census VTD)"):
    return {"url": VTD, "where": f"GEOID LIKE '{fips}%'", "name": "BASENAME",
            "label": label}


# Counties with no 2026 results take their precinct names from
# nomap_precincts.json -- the county's own latest per-precinct file -- and get
# geometry only; they go into no results file because there are no votes.
NAMES = os.path.join(HERE, "nomap_precincts.json")
COUNTIES = {
    "Washington": {
        "fips": "42125",
        "down": vtd("42125", "the state's 2020 voting district (Census VTD), "
                    "which is the county's pre-consolidation plan"),
    },
    # Cameron left on 2026-11-24: its official per-precinct report arrived
    # and the tested VTD config moved to arcgis_sources.json "sources".
    "Columbia": {"fips": "42037", "down": vtd("42037")},
}

CAND = ("shapiro", "garrity", "krawchuk")
PROPS = ("cell_id", "level", "confidence", "municipality", "muni_type",
         "geoid", "precincts", "cell_precincts", "geometry_source", "check",
         "total")
SPLIT = ("eday", "mail", "prov")
COLS = (["county", "cell_id", "level", "confidence", "municipality",
         "muni_type", "geoid", "precincts", "cell_precincts",
         "geometry_source", "check"]
        + list(CAND) + [f"{c}_{s}" for c in CAND for s in SPLIT]
        + ["total"])

# "MT PLEASANT 1" is Mount Pleasant township. Expanded before matching so the
# precinct's tokens and the Census basename's tokens can be compared directly.
# "RIEGLESVILLE" is Bucks's own results misspelling Riegelsville borough, its
# only precinct; the borough's polygon in the county's map is spelled right,
# which is why the join refuses it.
EXPAND = {"MT": "MOUNT", "ST": "SAINT", "RIEGLESVILLE": "RIEGELSVILLE"}
# "BOROUGH OF KISTLER" names the municipality last (Mifflin wrote two that way).
INVERTED = re.compile(r"^(?:BOROUGH|TOWNSHIP|CITY|TWP|BORO)\s+OF\s+(.+)$", re.I)


def tokens(s):
    """A precinct or municipality name -> comparable tokens.

    Punctuation becomes a separator rather than disappearing, because the
    municipality ends at it: "ARMAGH-EAST" is Armagh township.
    """
    s = re.sub(r"[^A-Z0-9]+", " ", str(s or "").upper()).strip()
    return [EXPAND.get(t, t) for t in s.split()]


TYPES = {"BOR": "BOROUGH", "BORO": "BOROUGH", "BOROUGH": "BOROUGH",
         "TWP": "TOWNSHIP", "TWSP": "TOWNSHIP", "TOWNSHIP": "TOWNSHIP",
         "CITY": "CITY", "TOWN": "TOWN"}


def assign(precinct, munis):
    """-> ((name, type, geoid), suffix) for one precinct name, or (None, why).

    `munis` is {tuple of tokens: [(name, type, geoid), ...]} -- a list,
    because a borough and the township around it share a name (Tyrone,
    Addison). The municipality must match the precinct's leading tokens
    exactly, and the longest match wins, so "EAST WASHINGTON" goes to East
    Washington borough and "NORTH CHARLEROI" never lands on Charleroi. When
    two municipalities share that name, the type word that follows it
    ("TYRONE BOR 1", "Addison Township") decides, and nothing else does. A
    leading ballot code ("015 Cass Township North") is skipped. `suffix` is
    what is left once the name and its type word are taken off.
    """
    got = tokens(precinct)
    inv = INVERTED.match(re.sub(r"\s+", " ", str(precinct or "").strip()))
    if inv:
        got = tokens(inv.group(1))
    while got and got[0].isdigit() and len(got) > 1:
        got = got[1:]
    best = None
    for start in range(len(got)):        # leading first, then one word in
        for key, infos in munis.items():
            n = span(got[start:], key)
            if n and (best is None or len("".join(key)) > len("".join(best[0]))):
                best = (key, infos, start, n)
        if best:
            break
    if not best:
        return None, f"no municipality is named in {precinct!r}"
    key, infos, start, n = best
    # A name that only matches after its first word ("East Ward Emporium
    # Borough", "East Shippen Township") carries its district in front.
    lead = got[:start]
    best = (key, infos)
    rest = got[start + n:]
    kind = TYPES.get(rest[0]) if rest else None
    infos = best[1]
    if len(infos) > 1:
        infos = [i for i in infos if i[1] == kind]
        if len(infos) != 1:
            return None, (f"{precinct!r} names {' '.join(best[0])} without "
                          "saying which of its municipalities")
    if kind:
        rest = rest[1:]
    return infos[0], " ".join(lead + rest)


def span(got, key):
    """How many of `got`'s leading tokens spell municipality `key`, or 0.

    Token for token first; failing that, with the spaces squeezed out,
    because counties write as one word what the Census writes as two:
    BRIARCREEK for Briar Creek, Oilcreek for Oil Creek, Pinegrove for Pine
    Grove."""
    n = len(key)
    if list(got[:n]) == list(key):
        return n
    want, acc = "".join(key), ""
    for k, tok in enumerate(got):
        acc += tok
        if acc == want:
            return k + 1
        if len(acc) >= len(want):
            break
    return 0


LABELS = {"WARD", "PRECINCT", "DISTRICT", "DIST", "PCT", "WD", "DIVISION",
          "DIV"} | set(TYPES)


def code(s):
    """What is left of a precinct name once its municipality is removed,
    reduced so both sources write it alike. Label words go, a ward marker W
    after a number goes, and leading zeros go, so the results' "1W 3" and
    the 2020 layer's "WARD 01 PRECINCT 03" are both 13, "2W" and "WARD 02"
    are both 2, and "A1" and "DISTRICT A 01" are both A1."""
    out = []
    for tok in re.sub(r"[^A-Z0-9]+", " ", str(s or "").upper()).split():
        if tok in LABELS:
            continue
        tok = re.sub(r"^([0-9]+)(?:ST|ND|RD|TH)$", r"\1", tok)
        tok = re.sub(r"(?<=[0-9])W$", "", tok)
        tok = re.sub(r"(?<=[0-9])W(?=[0-9])", "", tok)
        out.append(re.sub(r"(?<![0-9])0+(?=[0-9])", "", tok))
    return "".join(out)


def ward_only(s):
    """'2W' -> '2': a precinct named by its ward alone."""
    m = re.fullmatch(r"([0-9]+)W", re.sub(r"[^A-Z0-9]", "", str(s).upper()))
    return m.group(1) if m else None


def ward_of(s):
    """'5W2' -> '5', or None when the name carries no ward."""
    m = re.fullmatch(r"([0-9]+)W[0-9]+",
                     re.sub(r"[^A-Z0-9]", "", str(s).upper()))
    return m.group(1) if m else None


def municipalities(fips):
    """Census county subdivisions for one county, with geometry."""
    url = MCD + "/query?" + urllib.parse.urlencode({
        "where": f"STATE='{fips[:2]}' AND COUNTY='{fips[2:]}'",
        "outFields": "NAME,BASENAME,LSADC,GEOID", "outSR": "4326",
        "f": "geojson"})
    return json.loads(A.get(url)).get("features", [])


def muni_index(feats):
    """Census features -> ({tokens: [info, ...]}, {geoid: (info, geometry)})."""
    munis, by_geoid = collections.defaultdict(list), {}
    for f in feats:
        p = f["properties"]
        info = (p["BASENAME"], A.LSADC.get(p["LSADC"], p["LSADC"]), p["GEOID"])
        munis[tuple(tokens(p["BASENAME"]))].append(info)
        by_geoid[p["GEOID"]] = (info, shape(f["geometry"]).buffer(0))
    return munis, by_geoid


def districts(cfg, by_geoid):
    """The sub-municipal source -> {geoid: {code: shapely geometry}}."""
    url = cfg["url"] + "/query?" + urllib.parse.urlencode({
        "where": cfg["where"], "outFields": cfg["name"],
        "outSR": "4326", "f": "geojson"})
    feats = json.loads(A.get(url)).get("features", [])
    out, problems = collections.defaultdict(dict), []
    for f in feats:
        name = f["properties"][cfg["name"]] or ""
        g = shape(f["geometry"]).buffer(0)
        pt = g.representative_point()
        home = [k for k, (_, mg) in by_geoid.items() if mg.contains(pt)]
        if len(home) != 1:
            problems.append(f"district {name!r} is in {len(home)} municipalities")
            continue
        base = tokens(by_geoid[home[0]][0][0])
        got = tokens(name)
        if got[:len(base)] != base:
            problems.append(f"district {name!r} lies in {by_geoid[home[0]][0][0]}"
                            " but is not named for it")
            continue
        c = code(" ".join(got[len(base):]))
        if c in out[home[0]]:
            problems.append(f"two districts {name!r} in one municipality")
            continue
        out[home[0]][c] = g
    return out, len(feats), problems


def polygonal(g):
    """Only the areal part of a clip. Two polygons that share an edge
    intersect in that edge as well, so a clip can come back as a
    GeometryCollection carrying stray lines, which no map can fill."""
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    return unary_union([p for p in getattr(g, "geoms", [])
                        if p.geom_type in ("Polygon", "MultiPolygon")])


def split(muni_geom, precincts, dist):
    """Go down inside one municipality.

    -> list of (level, confidence, [precinct names], geometry, how), or None
    when the municipality has to stay one cell. Every older district must be
    used exactly once and every precinct placed exactly once, or nothing is.
    """
    if not dist:
        return None
    clip = lambda g: polygonal(g.intersection(muni_geom))
    want = {p["code"]: p for p in precincts}
    if len(want) != len(precincts):
        return None
    if set(want) == set(dist):                      # names agree one for one
        return [("precinct", "provisional", [want[c]], clip(dist[c]),
                 "district") for c in sorted(dist)]
    # Otherwise only by ward, and only if every precinct names its ward.
    wards = collections.defaultdict(list)
    for p in precincts:
        w = ward_only(p["suffix"]) or ward_of(p["suffix"])
        if w is None:
            return None
        wards[w].append(p)
    used, out = set(), []
    for w, ps in sorted(wards.items(), key=lambda kv: int(kv[0])):
        mine = {c: g for c, g in dist.items() if c == w or
                (c.startswith(w) and len(c) == len(w) + 1)}
        if not mine or used & set(mine):
            return None
        used |= set(mine)
        whole = clip(unary_union(list(mine.values())))
        if len(ps) == 1 and ward_only(ps[0]["suffix"]):
            out.append(("precinct", "provisional", [ps[0]], whole, "ward"))
            continue
        here = {p["code"]: p for p in ps}
        if set(here) == set(mine):
            out += [("precinct", "provisional", [here[c]], clip(mine[c]),
                     "district") for c in sorted(mine)]
        else:
            out.append(("ward", "aggregate", ps, whole, "ward"))
    if used != set(dist):
        return None
    return out


def one(county, cfg, rows, state, listed=None):
    feats = municipalities(cfg["fips"])
    munis, by_geoid = muni_index(feats)

    groups, problems = collections.OrderedDict(), []
    for r in rows:
        name = r["precinct"]
        for pat, repl in cfg.get("name_sub", ()):
            name = re.sub(pat, repl, name)
        info, suffix = assign(name, munis)
        if not info:
            problems.append(suffix)
            continue
        r = dict(r, suffix=suffix, code=code(suffix))
        groups.setdefault(info[2], []).append(r)

    down, n_dist, dprob = ({}, 0, [])
    if cfg.get("down"):
        down, n_dist, dprob = districts(cfg["down"], by_geoid)
    problems += dprob

    cells, counts = [], collections.Counter()
    for geoid, prs in groups.items():
        (name, kind, _), mgeom = by_geoid[geoid]
        if len(prs) == 1:
            parts = [("precinct", "exact", prs, mgeom, "muni")]
        else:
            got = split(mgeom, prs, down[geoid]) if geoid in down else None
            parts = got or [("municipality", "aggregate", prs, mgeom, "muni")]
            if got:
                fit = unary_union([g for *_, g, _ in got])
                iou = fit.intersection(mgeom).area / fit.union(mgeom).area
                if iou < 0.99:
                    problems.append(f"{name}: districts cover the municipality "
                                    f"only to IoU {iou:.3f}; kept whole")
                    parts = [("municipality", "aggregate", prs, mgeom, "muni")]
        for level, conf, ps, geom, how in parts:
            src = (f"{MUNI_SOURCE} {geoid}" if how == "muni" else
                   f"{cfg['down']['label']}, "
                   + ("one district" if how == "district"
                      else "the union of one ward's districts")
                   + f", clipped to {MUNI_SOURCE} {geoid}")
            cell = {"county": county, "level": level, "confidence": conf,
                    "municipality": name, "muni_type": kind, "geoid": geoid,
                    "precincts": len(ps),
                    "cell_precincts": [p["precinct"] for p in ps],
                    "geometry_source": src, "_geom": geom}
            cell["cell_id"] = geoid if len(parts) == 1 else (
                f"{geoid}-" + "+".join(p["code"] for p in ps))
            for c in CAND:
                cell[c] = sum(int(p[c] or 0) for p in ps)
                for s in SPLIT:
                    cell[f"{c}_{s}"] = sum(int(p[f"{c}_{s}"] or 0) for p in ps)
            cell["total"] = sum(cell[c] for c in CAND)
            cells.append(cell)
            counts[(level, conf)] += len(ps)

    # Reconciliation: every precinct in exactly one cell, every vote carried.
    # Checked against the precinct file, not the state -- a county's own gap
    # against the state is in the precinct file too and aggregation cannot
    # move it.
    placed = [p for c in cells for p in c["cell_precincts"]]
    got_votes = sum(c["total"] for c in cells)
    want = sum(sum(int(r[c] or 0) for c in CAND) for r in rows)
    bad = (bool(problems) or len(placed) != len(rows)
           or len(set(placed)) != len(placed) or got_votes != want)
    print(f"{county:<12}{len(rows):>4} precincts -> {len(cells):>3} cells "
          f"from {len(feats)} municipalities"
          + (f" and {n_dist} older districts" if n_dist else ""))
    for (level, conf), n in sorted(counts.items()):
        k = sum(1 for c in cells if (c["level"], c["confidence"]) == (level, conf))
        print(f"    {n:>4} precincts in {k:>3} {level} cells, {conf}")
    for p in problems[:8]:
        print("    !!", p)
    if not bad and listed:
        print(f"    every precinct placed once; no votes -- names from "
              f"{listed['election']}")
    elif not bad:
        print(f"    every precinct placed once and every vote carried "
              f"({want:,} = {got_votes:,})")
        state_votes = sum(v["total"] for v in state.get(county.upper(), {}).values())
        if state_votes and state_votes != got_votes:
            print(f"    the county's own gap against the state, "
                  f"{got_votes - state_votes:+,}, is in the precinct file too")
    else:
        print(f"    !! {len(placed)} placed of {len(rows)}, "
              f"{got_votes - want:+,} votes against the precinct file")
    empty = [by_geoid[g][0][0] for g in by_geoid if g not in groups]
    if empty:
        print(f"    {len(empty)} municipality/ies with no precinct: "
              + ", ".join(sorted(empty)))

    note = ("Not a precinct map. Municipal boundaries split as far as the "
            "evidence allows; replace with the county's own precinct layer "
            "when it is obtained.")
    if listed:
        note += (f" NO 2026 RESULTS YET: the precinct names are the county's "
                 f"own, from {listed['source']} ({listed['election']}), so "
                 "the cells carry no votes and must be rebuilt against the "
                 "2026 file when it appears.")
    write(county, cells, note)
    return cells, bad


def meters(g):
    """Rough metric copy of a lon/lat geometry, for widths and areas only."""
    k = math.cos(math.radians(g.centroid.y))
    return transform(lambda x, y, z=None: (x * 111320 * k, y * 110540), g)


def solid(g, min_width=40, min_area=20000):
    """Drop slivers. Where a county's own precinct lines and the Census's
    municipal lines disagree by a few meters, subtracting one from the other
    leaves ribbons along every shared edge; a real precinct is never 40 m
    wide on average or smaller than two hectares."""
    keep = []
    for part in getattr(g, "geoms", [g]):
        if part.is_empty or part.geom_type != "Polygon":
            continue
        m = meters(part)
        if m.area >= min_area and 2 * m.area / m.length >= min_width:
            keep.append(part)
    return unary_union(keep) if keep else None


def fill(county, fips, rows):
    """Cells for the precincts a county's own precinct map does not join.

    The same rule as above, applied to a gap instead of a whole county: start
    from the municipality, and take out every precinct that did join. A
    precinct that is its whole municipality gets the municipal boundary
    (exact). A precinct that is the only one missing from its municipality
    gets what is left of it (provisional: it is only as right as its
    neighbors' lines). Several missing from one municipality share what is
    left, unless the map's own unjoined polygons inside it carry the same
    numbers, in which case they go down to those.

    Every remainder is checked against the map's unjoined polygons in that
    municipality, when there are any: they are usually the same precinct
    under a name the join would not accept, and if the two shapes disagree
    the cell says so in `check`.
    """
    path = os.path.join(GEO, f"{county}_precincts.geojson")
    with open(path) as f:
        feats = json.load(f).get("features", [])
    joined_names = {x["properties"].get("precinct") for x in feats
                    if x["properties"].get("joined") is not False}
    missing = [r for r in rows if r["precinct"] not in joined_names]
    if not missing:
        # Nothing to fill. A cells file left from before the county had a map
        # (Cameron, Venango) is superseded by that map, so it goes.
        stale = os.path.join(GEO, f"{county}_cells.geojson")
        if os.path.exists(stale):
            os.remove(stale)
            print(f"{county:<12} map joins every precinct; removed "
                  f"superseded {os.path.basename(stale)}")
        return [], False
    joined = unary_union([shape(x["geometry"]).buffer(0) for x in feats
                          if x["properties"].get("joined") is not False
                          and x.get("geometry")])
    orphans = [(x["properties"].get("precinct_gis")
                or x["properties"].get("precinct", ""),
                shape(x["geometry"]).buffer(0)) for x in feats
               if x["properties"].get("joined") is False and x.get("geometry")]
    munis, by_geoid = muni_index(municipalities(fips))

    per_muni, groups, problems = collections.Counter(), {}, []
    for r in rows:
        info, suffix = assign(r["precinct"], munis)
        if info:
            per_muni[info[2]] += 1
    for r in missing:
        info, suffix = assign(r["precinct"], munis)
        if not info:
            problems.append(f"{r['precinct']!r}: {suffix}; left unfilled")
            continue
        groups.setdefault(info[2], []).append(
            dict(r, suffix=suffix, code=code(suffix)))

    cells = []
    for geoid, prs in groups.items():
        (name, kind, _), mg = by_geoid[geoid]
        whole = per_muni[geoid] == len(prs)
        mine = [(n, g) for n, g in orphans if mg.contains(g.representative_point())]
        dist = {}
        base = tokens(name)
        for n, g in mine:
            got = tokens(n)
            if got[:len(base)] == base:
                dist[code(" ".join(got[len(base):]))] = g
        if whole and len(prs) == 1:
            area, parts = mg, [("precinct", "exact", prs, mg, "muni")]
        else:
            area = mg if whole else solid(polygonal(mg.difference(joined)))
            if area is None:
                problems.append(
                    f"{'; '.join(p['precinct'] for p in prs)}: nothing of "
                    f"{name} is left once its joined precincts are taken out "
                    "-- the map has already given this ground to its "
                    "neighbors; left unfilled")
                continue
            got = split(area, prs, dist) if len(prs) > 1 and dist else None
            if got:
                parts = [(lv, cf, ps, g, "orphan") for lv, cf, ps, g, _ in got]
            elif len(prs) == 1:
                parts = [("precinct", "provisional", prs, area, "remainder")]
            else:
                parts = [("municipality" if whole else "remainder",
                          "aggregate", prs, area,
                          "muni" if whole else "remainder")]
        for level, conf, ps, geom, how in parts:
            src = {
                "muni": f"{MUNI_SOURCE} {geoid}",
                "remainder": (f"what is left of {MUNI_SOURCE} {geoid} once "
                              "the county map's joined precincts are taken out"),
                "orphan": ("the county map's own unjoined polygon, matched "
                           f"by number inside {MUNI_SOURCE} {geoid}"),
            }[how]
            check = ""
            if mine and how in ("remainder", "muni") and len(parts) == 1:
                u = unary_union([g for _, g in mine])
                iou = geom.intersection(u).area / geom.union(u).area
                check = (f"IoU {iou:.3f} against the map's unjoined "
                         f"polygon(s) here: {', '.join(n for n, _ in mine)}")
            cell = {"county": county, "level": level, "confidence": conf,
                    "municipality": name, "muni_type": kind, "geoid": geoid,
                    "precincts": len(ps),
                    "cell_precincts": [p["precinct"] for p in ps],
                    "geometry_source": src, "check": check, "_geom": geom,
                    "cell_id": f"{geoid}-" + "+".join(
                        p["code"] or "0" for p in ps)}
            for c in CAND:
                cell[c] = sum(int(p[c] or 0) for p in ps)
                for s in SPLIT:
                    cell[f"{c}_{s}"] = sum(int(p[f"{c}_{s}"] or 0) for p in ps)
            cell["total"] = sum(cell[c] for c in CAND)
            cells.append(cell)

    placed = sum(c["precincts"] for c in cells)
    print(f"{county:<12}{len(missing):>4} unjoined -> {len(cells)} fill cell(s), "
          f"{placed} precinct(s) placed")
    for c in cells:
        print(f"    {c['level']:<12} {c['confidence']:<11} "
              f"{'; '.join(c['cell_precincts'])}  [{c['municipality']} "
              f"{c['muni_type'].lower()}] {c['check']}")
    for p in problems:
        print("    !!", p)
    if not cells:
        stale = os.path.join(GEO, f"{county}_cells.geojson")
        if os.path.exists(stale):
            os.remove(stale)
        return [], False
    write(county, cells, "Fills for the precincts this county's own precinct "
          "map does not join: municipal boundaries less the precincts that "
          "did join. Replace each when the map is fixed or its name "
          "mismatch resolved; geo/{County}_precincts.geojson is untouched.")
    return cells, False


def write(county, cells, note):
    fc = {"type": "FeatureCollection", "stand_in": note, "features": [
        {"type": "Feature",
         "properties": {k: ("; ".join(c[k]) if k == "cell_precincts"
                            else c.get(k, "")) for k in PROPS},
         "geometry": mapping(c["_geom"])} for c in cells]}
    os.makedirs(GEO, exist_ok=True)
    with open(os.path.join(GEO, f"{county}_cells.geojson"), "w") as f:
        json.dump(fc, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--county", action="append")
    args = ap.parse_args()

    res = {}
    with open(GOV) as f:
        for r in csv.DictReader(f):
            res.setdefault(r["county"], []).append(r)
    state = state_counties.load(refresh=False)["counties"]

    fips = {r["county"]: r["fips"] for r in csv.DictReader(
        open(os.path.join(HERE, "pa_2026_precinct_sources.csv")))}
    mapped = sorted(os.path.basename(p).split("_precincts")[0]
                    for p in glob.glob(os.path.join(GEO, "*_precincts.geojson")))

    names = json.load(open(NAMES)) if os.path.exists(NAMES) else {}
    rows, bad = [], False
    for county in sorted(COUNTIES):
        if args.county and county not in args.county:
            continue
        if county in res:
            got, failed = one(county, COUNTIES[county], res[county], state)
            rows += got
        elif county in names:
            blank = {c: 0 for c in CAND}
            blank.update({f"{c}_{s}": 0 for c in CAND for s in SPLIT})
            got, failed = one(county, COUNTIES[county],
                              [dict(blank, precinct=n)
                               for n in names[county]["precincts"]],
                              state, names[county])
        else:
            print(f"{county}: no results and no precinct list; skipped")
            continue
        bad = bad or failed
    print()
    for county in mapped:
        if county in COUNTIES or county not in res or (
                args.county and county not in args.county):
            continue
        got, failed = fill(county, fips[county], res[county])
        rows += got
        bad = bad or failed

    for r in rows:
        r["cell_precincts"] = "; ".join(r["cell_precincts"])
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"\n{len(rows)} cells -> {os.path.basename(OUT)}; "
          f"geometry -> geo/{{County}}_cells.geojson")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
