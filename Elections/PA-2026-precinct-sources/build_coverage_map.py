#!/usr/bin/env python3
"""Build the data files behind the coverage map artifact.

The point of the map is to show where this folder has precinct boundaries and
where it does not, so the next county to chase is obvious. That needs three
things, and all three are derived rather than maintained by hand:

    pa_counties.json     the 67 county outlines, with each county's status
    pa_precincts.json    every precinct boundary we hold, simplified to fit
    pa_coverage.json     the numbers and the per-county notes

`geo/` holds 27 MB of precinct polygons, which is both too large for a page and
far more detail than a statewide map can show, so the rings are thinned with
Douglas-Peucker and the coordinates rounded. The tolerance is raised per county
until that county's share of the budget is met, so a county with very detailed
boundaries (Cambria's file is 9 MB on its own) is thinned harder than one
that is already coarse, instead of applying one tolerance everywhere and
either blowing the budget or flattening the small counties.

County outlines are the Census cartographic boundaries in WGS84, cached as
`coverage_map/pa_counties_src.geojson` so a rebuild needs no network. They are
*not* taken from `../../../maps/assets/pa-population-change/pa-counties.topo.json`,
which looks like the obvious source and is not: that file is already projected
to display coordinates (its PA bounding box runs 274,062 to 648,474 on x), so
drawing it beside precinct rings in lon/lat puts the two layers in different
worlds and the precinct lines land off the canvas entirely. That file is still
read, but only for its 2020 population figures, which is what ranks the
counties still to find.

**Republishing takes two files, not one.** The page fetches
`pa_precincts.json` at load rather than inlining it, so publishing only
`index.html` leaves the artifact serving the previous run's polygons while the
page's own headline tiles quote the new counts -- a map that says 3,841
polygons and draws 3,411. Send the JSON alongside the page every time
(`files: {"pa_precincts.json": ".../coverage_map/pa_precincts.json"}`); the
artifact keeps files that are not passed, which is exactly what makes the
mistake quiet.

    python3 build_coverage_map.py [--budget-mb 3.5] [--out DIR]
"""
import argparse
import csv
import glob
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# The statewide governor total (Shapiro + Garrity + Krawchuk). Read from the
# state's own county figures cached by `state_counties.py` so it moves with
# the canvass; until 2026-11-24 it was a constant from 11/11 (4,994,008) and
# the page's share went stale as the state certified. The constant is only
# the fallback when the cache is missing.
def _statewide():
    try:
        with open(os.path.join(HERE, "snapshots", "state_counties.json")) as f:
            data = json.load(f)
        return sum(v["total"] for cand in data["counties"].values()
                   for v in cand.values())
    except (OSError, KeyError, ValueError):
        return 4_994_008


STATEWIDE = _statewide()
GEO = os.path.join(HERE, "geo")
COUNTIES_GEO = os.path.join(HERE, "coverage_map", "pa_counties_src.geojson")
# Read for its population column only; its geometry is in display coordinates.
POP_TOPO = os.path.normpath(os.path.join(
    HERE, "..", "..", "..", "maps", "assets", "pa-population-change",
    "pa-counties.topo.json"))
CENSUS = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
          "State_County/MapServer/1/query?where=STATE%3D%2742%27"
          "&outFields=NAME,GEOID&returnGeometry=true&outSR=4326&f=geojson")


# ---------------------------------------------------------------- TopoJSON

def cell_files():
    """The *_cells.geojson files to show.

    A county drawn from cells before it had any 2026 results (stand_in says
    "NO 2026 RESULTS YET") is superseded the moment it gets a real precinct
    map. build_muni_cells.py does not remove that file when the new map joins
    every precinct, so skip it here rather than draw vote-less stand-ins over
    real precincts (Cameron, 2026-11-24).
    """
    keep = []
    for p in sorted(glob.glob(os.path.join(GEO, "*_cells.geojson"))):
        county = os.path.basename(p).split("_cells")[0]
        if os.path.exists(os.path.join(GEO, f"{county}_precincts.geojson")):
            with open(p) as f:
                note = json.load(f).get("stand_in", "")
            if "NO 2026 RESULTS YET" in note:
                print(f"   skipping stale pre-results cells for {county} "
                      f"({os.path.basename(p)}): it now has a precinct map")
                continue
        keep.append(p)
    return keep


def decode_topo(topo, name=None):
    """TopoJSON -> {county name: [[ring, ...], ...]} in lon/lat."""
    tx = topo.get("transform") or {}
    sx, sy = tx.get("scale", [1, 1])
    dx, dy = tx.get("translate", [0, 0])

    def arc(points):
        out, x, y = [], 0, 0
        for px, py in points:
            x += px
            y += py
            out.append([x * sx + dx, y * sy + dy] if tx else [px, py])
        return out

    arcs = [arc(a) for a in topo["arcs"]]

    def ring(idx):
        pts = []
        for i in idx:
            a = arcs[~i][::-1] if i < 0 else arcs[i]
            pts += a[1:] if pts else a
        return pts

    key = name or next(iter(topo["objects"]))
    out = {}
    for g in topo["objects"][key]["geometries"]:
        props = g.get("properties", {})
        polys = []
        if g["type"] == "Polygon":
            polys = [[ring(r) for r in g["arcs"]]]
        elif g["type"] == "MultiPolygon":
            polys = [[ring(r) for r in poly] for poly in g["arcs"]]
        out[props.get("name", "")] = {"polys": polys, "props": props}
    return out


# ------------------------------------------------------------ simplifying

def dp(points, tol):
    """Douglas-Peucker, iterative so a long ring cannot blow the stack."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    t2 = tol * tol
    while stack:
        lo, hi = stack.pop()
        if hi <= lo + 1:
            continue
        ax, ay = points[lo]
        bx, by = points[hi]
        ex, ey = bx - ax, by - ay
        den = ex * ex + ey * ey
        worst, at = -1.0, lo
        for i in range(lo + 1, hi):
            px, py = points[i]
            if den:
                t = ((px - ax) * ex + (py - ay) * ey) / den
                t = 0.0 if t < 0 else (1.0 if t > 1 else t)
                qx, qy = ax + t * ex, ay + t * ey
            else:
                qx, qy = ax, ay
            d = (px - qx) ** 2 + (py - qy) ** 2
            if d > worst:
                worst, at = d, i
        if worst > t2:
            keep[at] = True
            stack += [(lo, at), (at, hi)]
    return [p for p, k in zip(points, keep) if k]


def thin(poly, tol, nd=5):
    """One polygon's rings, thinned and rounded. Rings that collapse go."""
    out = []
    for ring in poly:
        pts = dp(ring, tol)
        if len(pts) < 4:
            continue
        pts = [[round(x, nd), round(y, nd)] for x, y in pts]
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        out.append(pts)
    return out


def rings_of(geom):
    """Any GeoJSON geometry -> a list of polygons (each a list of rings)."""
    t, c = geom.get("type"), geom.get("coordinates") or []
    if t == "Polygon":
        return [c]
    if t == "MultiPolygon":
        return list(c)
    return []


def fit(features, budget):
    """Thin a county's precincts until its JSON fits `budget` bytes."""
    for tol in (0.0002, 0.0004, 0.0008, 0.0015, 0.003, 0.006, 0.012):
        out = []
        for name, geom in features:
            polys = [thin(p, tol) for p in rings_of(geom)]
            polys = [p for p in polys if p]
            # A precinct smaller than the tolerance collapses to nothing, and
            # dropping it would silently erase it from the map (Westmoreland
            # lost 9 small boroughs' wards this way on 11/26, when two new
            # counties shrank every county's share of the budget). Keep it at
            # a finer tolerance instead; it costs a few hundred bytes.
            for fine in (tol / 8, tol / 64, 0):
                if polys:
                    break
                polys = [q for q in (thin(p, fine) for p in rings_of(geom)) if q]
            if polys:
                out.append({"n": name, "p": polys})
        size = len(json.dumps(out, separators=(",", ":")))
        if size <= budget:
            return out, tol, size
    return out, tol, size


# ------------------------------------------------------------------- main

def coverage():
    """Per county: what we hold and, where we hold nothing, what blocks it."""
    inv = {r["county"]: r for r in csv.DictReader(
        open(os.path.join(HERE, "pa_2026_precinct_sources.csv")))}
    gov = {}
    for r in csv.DictReader(open(os.path.join(
            HERE, "pa_2026_governor_precinct.csv"))):
        d = gov.setdefault(r["county"], {"precincts": 0, "votes": 0,
                                         "split": r["split"]})
        d["precincts"] += 1
        # The three named candidates, not `total`: STATEWIDE is the state's
        # own three-candidate sum, so counting our scattered write-ins here
        # too would put 4,954 extra votes in the numerator and none in the
        # denominator, and overstate the share.
        d["votes"] += sum(int(r[k] or 0)
                          for k in ("shapiro", "garrity", "krawchuk"))
    have_geo = {os.path.basename(p).split("_precincts")[0]
                for p in glob.glob(os.path.join(GEO, "*_precincts.geojson"))}
    # Cells (build_muni_cells.py: municipal boundaries split as far as the
    # evidence allows) are counted separately so the page can say what they
    # are. In a county with no precinct map they are its whole geography; in
    # one with a map they fill only the precincts the map does not join.
    cells = {}
    for p in cell_files():
        county = os.path.basename(p).split("_cells")[0]
        with open(p) as f:
            props = [x["properties"] for x in json.load(f).get("features", [])]
        cells[county] = {
            "cells": len(props),
            "exact": sum(x["precincts"] for x in props
                         if x["confidence"] == "exact"),
            "provisional": sum(x["precincts"] for x in props
                               if x["confidence"] == "provisional"),
            "aggregate": sum(x["precincts"] for x in props
                             if x["confidence"] == "aggregate"),
        }

    out = {}
    for county, r in inv.items():
        g = gov.get(county)
        out[county] = {
            "fips": r["fips"], "vendor": r["vendor"] or "unknown",
            "precincts": g["precincts"] if g else 0,
            "votes": g["votes"] if g else 0,
            "split": g["split"] if g else "",
            "geo": county in have_geo,
            "cells": cells.get(county),
            "results": bool(g),
            "note": r["note"], "url": r["results_url"],
            "label": r["results_label"],
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget-mb", type=float, default=3.5)
    ap.add_argument("--out", default=os.path.join(HERE, "coverage_map"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    cov = coverage()

    pop = {}
    if os.path.exists(POP_TOPO):
        with open(POP_TOPO) as f:
            for g in json.load(f)["objects"]["cb_2020_us_county_500k"]["geometries"]:
                pr = g.get("properties", {})
                pop[pr.get("GEOID")] = pr.get("p20")

    with open(COUNTIES_GEO) as f:
        src = json.load(f)
    shapes = []
    for feat in sorted(src["features"],
                       key=lambda f: f["properties"].get("NAME", "")):
        name = feat["properties"].get("NAME", "").replace(" County", "").strip()
        polys = [thin(p, 0.0008) for p in rings_of(feat["geometry"])]
        polys = [p for p in polys if p]
        c = cov.get(name, {})
        shapes.append({"n": name, "p": polys,
                       "pop": pop.get(feat["properties"].get("GEOID")),
                       "r": 1 if c.get("results") else 0,
                       "g": 1 if c.get("geo") else 0,
                       # stand-in cells ARE the county's geography (no real
                       # precinct map), so the page gives it its own color
                       "s": 1 if c.get("cells") and not c.get("geo") else 0})
    path = os.path.join(args.out, "pa_counties.json")
    with open(path, "w") as f:
        json.dump(shapes, f, separators=(",", ":"))
    print(f"{len(shapes)} county outlines -> {os.path.getsize(path)/1024:.0f} KB")

    files = sorted(glob.glob(os.path.join(GEO, "*_precincts.geojson")))
    total_raw = sum(os.path.getsize(p) for p in files)
    budget = args.budget_mb * 1024 * 1024
    precincts, report = {}, []
    for p in files:
        county = os.path.basename(p).split("_precincts")[0]
        with open(p) as f:
            fc = json.load(f)
        feats = [(f["properties"].get("precinct", ""), f["geometry"])
                 for f in fc.get("features", []) if f.get("geometry")]
        share = budget * os.path.getsize(p) / total_raw
        out, tol, size = fit(feats, share)
        precincts[county] = out
        report.append((county, len(out), os.path.getsize(p), size, tol))

    path = os.path.join(args.out, "pa_precincts.json")
    with open(path, "w") as f:
        json.dump(precincts, f, separators=(",", ":"))
    print(f"{sum(len(v) for v in precincts.values()):,} precinct polygons "
          f"-> {os.path.getsize(path)/1024/1024:.2f} MB "
          f"(from {total_raw/1024/1024:.1f} MB)")
    for county, n, was, now, tol in report:
        print(f"   {county:<13}{n:>5} polys  {was/1024:>7.0f} KB -> "
              f"{now/1024:>6.0f} KB  tol {tol}")

    # Cells, for the counties with no precinct map at all. They get their own
    # file and their own layer rather than being folded into pa_precincts.json,
    # because a polygon there is a precinct from a real precinct map and one of
    # these is a stand-in. Each keeps its confidence ("k") so the page can draw
    # an exact cell, a provisional one and an aggregate one differently.
    cfiles = cell_files()
    cellsets = {}
    for p in cfiles:
        county = os.path.basename(p).split("_cells")[0]
        with open(p) as f:
            fc = json.load(f)
        conf = {f["properties"]["cell_id"]: f["properties"]["confidence"]
                for f in fc.get("features", [])}
        feats = [(f["properties"]["cell_id"], f["geometry"])
                 for f in fc.get("features", []) if f.get("geometry")]
        out, tol, size = fit(feats, 180 * 1024 if county not in precincts
                             else 24 * 1024)
        for o in out:
            o["k"] = conf[o["n"]]
        cellsets[county] = out
        print(f"   {county:<13}{len(out):>5} cells  "
              f"{os.path.getsize(p)/1024:>7.0f} KB -> {size/1024:>6.0f} KB  "
              f"tol {tol}")
    if cellsets:
        path = os.path.join(args.out, "pa_cells.json")
        with open(path, "w") as f:
            json.dump(cellsets, f, separators=(",", ":"))
        print(f"{sum(len(v) for v in cellsets.values())} cells "
              f"-> {os.path.getsize(path)/1024:.0f} KB")

    path = os.path.join(args.out, "pa_coverage.json")
    with open(path, "w") as f:
        json.dump(cov, f, separators=(",", ":"))
    print(f"67 county records -> {os.path.getsize(path)/1024:.0f} KB")

    # The county outlines and the per-county record are small, so they go into
    # the page itself: the map and the focus queue are then drawn in the first
    # frame, and only the 1.6 MB of precinct lines arrives over the wire.
    tpl = os.path.join(args.out, "page.template.html")
    if os.path.exists(tpl):
        html = open(tpl).read()
        html = html.replace("/*__COV__*/{}",
                            json.dumps(cov, separators=(",", ":")))
        html = html.replace("/*__CTY__*/[]",
                            json.dumps(shapes, separators=(",", ":")))
        # Every headline number is computed here, so a rebuild after another
        # county lands cannot leave the page quoting the old count.
        nres = sum(1 for c in cov.values() if c["results"])
        ngeo = sum(1 for c in cov.values() if c["geo"])
        votes = sum(c["votes"] for c in cov.values())
        nprec = sum(c["precincts"] for c in cov.values())
        npoly = sum(len(v) for v in precincts.values())
        for k, v in {
            "__BUILT__": time.strftime("%B %-d"),
            "__NRES__": f"{nres}", "__NGEO__": f"{ngeo}",
            "__NPREC__": f"{nprec:,}", "__VOTES__": f"{votes:,}",
            "__NPOLY__": f"{npoly:,}", "__NLEFT__": f"{67 - nres}",
            "__STATE__": f"{STATEWIDE:,}",
            "__SHARE__": f"{votes / STATEWIDE * 100:.1f}%",
            "__RAWMB__": f"{total_raw / 1024 / 1024:.1f}",
            "__OUTMB__": f"{os.path.getsize(os.path.join(args.out, 'pa_precincts.json')) / 1024 / 1024:.1f}",
        }.items():
            html = html.replace(k, v)
        out = os.path.join(args.out, "index.html")
        with open(out, "w") as f:
            f.write(html)
        print(f"page -> {os.path.getsize(out)/1024:.0f} KB "
              f"(+ pa_precincts.json fetched at load)")


if __name__ == "__main__":
    main()
