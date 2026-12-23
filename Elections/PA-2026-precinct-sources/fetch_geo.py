#!/usr/bin/env python3
"""Precinct outlines for the Pennsylvania counties on Clarity.

Clarity draws its own precinct map, so each site ships the boundaries it is
drawing: `electionsettings.json` names a map file, and that file is a flat list
of {Name, GCords} where GCords is a Google encoded polyline. Decoding it gives
a polygon per precinct whose Name is the same string the results file uses --
which is the whole point, because it means results and geography join on the
precinct name with no crosswalk.

These are display outlines, not a survey product: they are what the county gave
Scytl to render, generalized, and they carry no CRS. Treat them as EPSG:4326
and as a picture of the precincts, not as authoritative boundaries. For
analysis, join these results to the county's own precinct shapefile or to the
2026 VTD release when it lands.

Usage:
    python3 fetch_geo.py                 # every county in known_eids.json
    python3 fetch_geo.py Allegheny Erie  # just these

Writes geo/{County}_precincts.geojson and geo/manifest.json.
"""
import json
import os
import sys

import clarity_pa as C

OUT = os.path.join(C.HERE, "geo")


def one(slug, eid):
    ver = C.current_ver(slug, eid)
    st = C.settings(slug, eid, ver)
    name = st.get("kmlmap") or (st.get("districtmaps") or [None])[0]
    if not name:
        return slug, ver, None, "no map file in electionsettings.json"

    shapes = json.loads(C.get(f"{C.BASE}/{slug}/{eid}/{ver}/json/{name}"))
    feats, empty = [], 0
    for s in shapes:
        ring = C.decode_polyline(s.get("GCords") or "")
        if len(ring) < 4:
            empty += 1
            continue
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        feats.append({
            "type": "Feature",
            "properties": {"county": slug, "precinct": s.get("Name")},
            "geometry": {"type": "Polygon", "coordinates": [[list(p) for p in ring]]},
        })

    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3/CRS84"}},
        "source": f"{C.BASE}/{slug}/{eid}/{ver}/json/{name}",
        "features": feats,
    }
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"{slug}_precincts.geojson")
    with open(path, "w") as f:
        json.dump(fc, f)
    return slug, ver, {"precincts": len(feats), "dropped": empty,
                       "map": name, "file": os.path.basename(path)}, None


def main():
    want = sys.argv[1:]
    table = C.eids()
    todo = {k: v for k, v in table.items() if not want or k in want}
    manifest = {}
    for slug, eid in sorted(todo.items()):
        try:
            slug, ver, info, err = one(slug, eid)
        except Exception as e:  # a county can be mid-publish; keep going
            print(f"{slug:<14} ERROR {type(e).__name__}: {e}")
            continue
        if err:
            print(f"{slug:<14} {err}")
            continue
        manifest[slug] = dict(info, eid=eid, version=ver)
        print(f"{slug:<14} {info['precincts']:>5} precincts"
              f"{'  (' + str(info['dropped']) + ' empty)' if info['dropped'] else ''}"
              f"  -> geo/{info['file']}")
    if manifest:
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, "manifest.json"), "w") as f:
            json.dump(manifest, f, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
