#!/usr/bin/env python3
"""Does every precinct polygon we hold actually join to a precinct we have results for?

A boundary file is worth nothing here unless its names meet the results. The
counties in this folder arrive from eight different systems and no two of them
spell a precinct the same way, so "join" cannot mean string equality:

    Lackawanna results   Archbald W-01 P-01
    Lackawanna polygons  Archbald Ward 01 District 01

    McKean results       Bradford City 1st Ward
    McKean polygons      BRADFORD CITY WD 01

    Mercer results       Clark Borough
    Mercer polygons      CLARK

Those are the same precinct three times over. What follows is one canonical key
for a Pennsylvania precinct name, applied in four passes from strict to loose,
so that each pass only has to resolve what the stricter one left over -- and so
that a pass is never allowed to resolve anything ambiguous.

    pass 1  strict  upper case, punctuation to space, ordinals and roman
                    numerals to digits, "WARD"/"DISTRICT"/"PRECINCT"/"DIVISION"
                    and a bare W/P/D in front of a number thrown away, a zero
                    ward or district thrown away ("W-00 P-00" means neither),
                    TWP and BORO spelled out, compass points and MT/ST/PT
                    expanded. The municipal type is KEPT, because a borough and
                    the township around it are different precincts with the
                    same name and nothing may merge them.
    pass 2  loose   also drops TOWNSHIP / BOROUGH / CITY / VILLAGE, for a layer
                    that leaves the type off entirely (Mercer).
    pass 3  sole    drops a trailing solitary "1" from the POLYGON name only:
                    a municipality with one voting district gets written both
                    ways, "Bessemer Borough, 1st District" in Lawrence's layer
                    against "Bessemer Boro" in its results.
    pass 4  sole    the same, the other way round.

In every pass a key is only accepted when it picks out exactly ONE precinct, so
Potter's two "ULYSSES" polygons -- a borough and a township the Census VTD layer
gives the same name -- stay unmatched rather than being assigned at random. That
is the whole point: the number this prints is a floor, and an honest one.

Two per-county escape hatches, both read from `arcgis_sources.json` so that
everything about a county sits in one entry:

    name_sub   [regex, replacement] pairs applied by fetch_arcgis.py when it
               writes the polygon's label, so they are already baked into the
               GeoJSON by the time this runs.
    res_sub    [regex, replacement] pairs applied HERE to the county's own
               results names, for a results file that carries something the
               geometry cannot know -- Lehigh suffixes every precinct with its
               four-digit code, Lebanon prefixes every one with its ballot code.
    key_sub    the same, applied to BOTH sides, for a county where the join is
               on a code that both sides carry inside a longer string.
               Northampton's results name a precinct "010001-1 ALLEN TWSP
               NORTH" and truncate that at thirty characters -- 46 of its 155
               land on the limit, several cut mid-word ("BUSHKILL TWSP
               BUSHKIL") -- so the name half cannot be matched on and the
               PRECINCTID is the only complete key. Reducing both sides to the
               code joins all 155 while the GeoJSON still carries the county's
               full, untruncated precinct name.

`--write` is what makes the measurement true of the files themselves. This
folder's contract, stated in `fetch_geo.py`, is that a polygon's name is the
same string the results file uses, "because it means results and geography join
on the precinct name with no crosswalk". A layer fetched from a county's GIS
does not satisfy that on arrival -- Greene's says `ALEPPO` where the results say
`Aleppo Township` -- so `--write` stamps each polygon with the results spelling
this matcher found for it, and **keeps the county's own string beside it in
`precinct_gis`**. Nothing is thrown away and nothing is asserted silently:

    precinct        the results file's own string, so a plain merge joins
    precinct_gis    what the county's GIS called it, always preserved
    joined: false   on a polygon this matcher could not place, which keeps its
                    GIS name in `precinct` and says so in the data

That last flag is the point of doing it this way. The polygons that cannot be
placed are not errors to be smoothed over -- Potter's two `ULYSSES` polygons
are a borough and a township the Census layer gives one name, and guessing
which is which would be worse than leaving them marked. `--write` is
idempotent: it re-reads `precinct_gis` when it is there, so re-running it after
a re-fetch, or after the results file moves, produces the same thing.

Order of operations: fetch the geometry, then `--write`, then the builds. A
re-fetch resets a county's labels to its GIS spelling, so `--write` runs after.

Usage:
    python3 check_geo_join.py             # every county in geo/
    python3 check_geo_join.py Mercer      # one of them, with the misses listed
    python3 check_geo_join.py --verbose   # list the misses for all of them
    python3 check_geo_join.py --write     # stamp the results spelling into geo/
"""
import csv
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GEO = os.path.join(HERE, "geo")
GOV = os.path.join(HERE, "pa_2026_governor_precinct.csv")
SOURCES = os.path.join(HERE, "arcgis_sources.json")

ORD = {"FIRST": "1", "SECOND": "2", "THIRD": "3", "FOURTH": "4", "FIFTH": "5",
       "SIXTH": "6", "SEVENTH": "7", "EIGHTH": "8", "NINTH": "9", "TENTH": "10",
       "ELEVENTH": "11", "TWELFTH": "12", "THIRTEENTH": "13",
       "FOURTEENTH": "14", "FIFTEENTH": "15",
       # Cardinals as well as ordinals: Monroe's results name its precincts
       # "Barrett One" and "Chestnuthill Four" where its GIS writes "Barrett 1"
       # and "Chestnuthill 4".
       "ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5",
       "SIX": "6", "SEVEN": "7", "EIGHT": "8", "NINE": "9", "TEN": "10",
       "ELEVEN": "11", "TWELVE": "12", "THIRTEEN": "13", "FOURTEEN": "14",
       "FIFTEEN": "15"}
ROMAN = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5"}
# Ward / district / precinct bookkeeping words, which carry no identity.
MARK = {"WARD", "WD", "W", "DISTRICT", "DIST", "DIS", "D", "PRECINCT", "PCT",
        "P", "DIVISION", "DIV", "VOTING", "VTD", "NO", "NUM", "OF", "THE"}
# Municipal types: dropped only in the loose pass.
MUNI = {"TOWNSHIP", "TWP", "TWSP", "TWNSHIP", "TOWNHIP", "BOROUGH", "BORO",
        "BOR", "CITY", "VILLAGE", "TOWN"}
CANON = {"TWP": "TOWNSHIP", "TWSP": "TOWNSHIP", "TWNSHIP": "TOWNSHIP",
         "TOWNHIP": "TOWNSHIP", "BORO": "BOROUGH", "BOR": "BOROUGH"}
EXPAND = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "SO": "SOUTH",
          "NE": "NORTHEAST", "NW": "NORTHWEST", "SE": "SOUTHEAST",
          "SW": "SOUTHWEST", "NORTHERN": "NORTH", "SOUTHERN": "SOUTH",
          "EASTERN": "EAST", "WESTERN": "WEST",
          "CENTRAL": "CENTER", "CTR": "CENTER",
          "CEN": "CENTER", "MT": "MOUNT", "ST": "SAINT", "PT": "POINT",
          "SPG": "SPRING", "SPGS": "SPRINGS", "M": "MIDDLE",
          "MID": "MIDDLE"}


def _tokens(s):
    s = str(s or "").upper().replace("&", " AND ")
    return re.sub(r"[^A-Z0-9]+", " ", s).split()


def _key(s, drop_muni):
    toks, out = _tokens(s), []
    for i, t in enumerate(toks):
        if re.fullmatch(r"\d+(ST|ND|RD|TH)", t):
            t = t[:-2]
        t = ORD.get(t, t)
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if t in ("W", "P", "D") and re.fullmatch(r"0*\d+", nxt):
            continue                      # "W-01 P-02": a marker, not a name
        if t == "W":
            # A lone W is the one genuinely ambiguous token in Pennsylvania
            # precinct names: "Archbald W-01" is a ward and "N Coventry W" is
            # the west half of the township. A number after it settles it --
            # that case is handled just above -- and anything else is west.
            t = "WEST"
        if t in MARK:
            continue
        if drop_muni and t in MUNI:
            continue
        t = CANON.get(t, t)
        if t in ROMAN and len(toks) > 1:
            t = ROMAN[t]
        t = EXPAND.get(t, t)
        if re.fullmatch(r"0*\d+", t):
            n = int(t)
            if n == 0:                    # no ward, no district
                continue
            t = str(n)
        out.append(t)
    return " ".join(out)


def strict(s):
    return _key(s, False)


def loose(s):
    return _key(s, True)


def sole(s):
    """loose(), minus a trailing solitary "1" -- "district 1 of 1"."""
    return re.sub(r"\s+1$", "", loose(s))


def squashed(s):
    """loose(), with the spaces taken out, for a municipality written as one
    word on one side and two on the other -- Chester's layer has HONEY BROOK
    where its results have Honeybrook, Greene's results have Greenetownship."""
    return loose(s).replace(" ", "")


PASSES = [(strict, strict), (loose, loose), (sole, loose), (loose, sole),
          (squashed, squashed)]


def match(polys, results):
    """-> (pairs, polygons left over, results left over).

    `pairs` maps a polygon label to the results precinct it joins to. Several
    polygons may share one precinct -- a precinct split between two
    congressional districts has two -- but a key that picks out more than one
    precinct is refused in every pass.
    """
    pairs = {}
    pleft = list(dict.fromkeys(polys))
    rleft = list(dict.fromkeys(results))
    for pfn, rfn in PASSES:
        pk, rk = {}, {}
        for p in pleft:
            pk.setdefault(pfn(p), []).append(p)
        for r in rleft:
            rk.setdefault(rfn(r), []).append(r)
        for k, ps in pk.items():
            rs = rk.get(k)
            if rs and len(rs) == 1:
                for p in ps:
                    pairs[p] = rs[0]
        hit = set(pairs.values())
        pleft = [p for p in pleft if p not in pairs]
        rleft = [r for r in rleft if r not in hit]
    return pairs, pleft, rleft


def results_by_county():
    out = {}
    with open(GOV) as f:
        for r in csv.DictReader(f):
            out.setdefault(r["county"], []).append(r["precinct"])
    return out


def stamp(path, pairs, key_sub=()):
    """Write the matched results spelling into a county's GeoJSON.

    `key_sub` is the county's both-sides reduction, if it has one, because for
    Lancaster and Northampton the matcher's keys are the reduced code rather
    than the whole label and the lookup has to be made the same way.

    Keeps the county's own string in `precinct_gis` and marks every polygon
    the matcher could not place with `joined: false`, so the file says which
    of its names came from the results and which are the GIS's own.
    """
    with open(path) as f:
        fc = json.load(f)
    changed = 0
    for feat in fc.get("features", []):
        props = feat.setdefault("properties", {})
        gis = props.get("precinct_gis") or props.get("precinct", "")
        props["precinct_gis"] = gis
        look = gis
        for pat, rep in key_sub:
            look = pat.sub(rep, look).strip()
        hit = pairs.get(look)
        if hit is None:
            if props.get("precinct") != gis:
                props["precinct"] = gis
                changed += 1
            props["joined"] = False
        else:
            props.pop("joined", None)
            if props.get("precinct") != hit:
                props["precinct"] = hit
                changed += 1
    with open(path, "w") as f:
        json.dump(fc, f)
    return changed


def main():
    verbose = "--verbose" in sys.argv or "-v" in sys.argv
    write = "--write" in sys.argv
    want = [a for a in sys.argv[1:] if not a.startswith("-")]
    res = results_by_county()
    try:
        src = json.load(open(SOURCES)).get("sources", {})
    except Exception:
        src = {}

    rows, short = [], 0
    for path in sorted(glob.glob(os.path.join(GEO, "*_precincts.geojson"))):
        county = os.path.basename(path).split("_precincts")[0]
        if want and county not in want:
            continue
        with open(path) as f:
            feats = json.load(f).get("features", [])
        # `precinct_gis` when a previous --write put it there: the county's own
        # string is what the matcher works from, never its own output.
        labels = [f.get("properties", {}).get("precinct_gis")
                  or f.get("properties", {}).get("precinct", "") for f in feats]
        names = res.get(county)
        if not names:
            rows.append((county, len(feats), len(set(labels)), 0, 0, "no results yet"))
            continue
        cfg = src.get(county, {})
        subs = [(re.compile(p, re.I), r) for p, r in (cfg.get("res_sub") or [])]
        both = [(re.compile(p, re.I), r) for p, r in (cfg.get("key_sub") or [])]
        clean = []
        for n in names:
            for p, rep in subs + both:
                n = p.sub(rep, n).strip()
            clean.append(n)
        keyed = []
        for n in labels:
            for p, rep in both:
                n = p.sub(rep, n).strip()
            keyed.append(n)
        pairs, pleft, rleft = match(keyed, clean)
        joined = len(set(pairs.values()))
        note = "" if joined == len(set(clean)) else f"{len(rleft)} precinct(s) unjoined"
        if note:
            short += 1
        rows.append((county, len(feats), len(set(labels)), len(set(clean)), joined, note))
        if write:
            # pairs maps a (possibly key_sub-reduced) label to the res_sub'd
            # results name; map it back to the results file's own string.
            back = {k: names[clean.index(v)] for k, v in pairs.items()
                    if v in clean}
            n = stamp(path, back, both)
            if n:
                print(f"  {county}: wrote the results spelling to {n} polygon(s)")
        if note and (verbose or want):
            print(f"  {county}: polygons with no precinct -> {pleft[:12]}")
            print(f"  {county}: precincts with no polygon -> {rleft[:12]}")

    w = max([len(r[0]) for r in rows] + [8])
    print(f"{'county':<{w}} {'polygons':>9} {'names':>7} {'precincts':>10} "
          f"{'joined':>7}  ")
    for county, n, labs, prec, joined, note in rows:
        pct = f"{100 * joined / prec:.0f}%" if prec else "   -"
        print(f"{county:<{w}} {n:>9,} {labs:>7,} {prec:>10,} {joined:>7,} {pct:>5}"
              f"  {note}")
    tot_j = sum(r[4] for r in rows)
    tot_p = sum(r[3] for r in rows)
    # Two different denominators, and saying only the first overstates the
    # coverage: `tot_p` counts the precincts in the counties that HAVE
    # boundaries, while the folder holds results for more counties than that.
    everywhere = sum(len(set(v)) for v in res.values())
    nogeo = everywhere - tot_p
    print(f"\n{len(rows)} counties with boundaries, {sum(r[1] for r in rows):,} "
          f"polygons; {tot_j:,} of the {tot_p:,} precincts in those counties "
          f"join ({100 * tot_j / max(1, tot_p):.1f}%), "
          f"{short} county/counties short of a full join.")
    if nogeo > 0:
        print(f"{everywhere:,} precincts have results in all, so {nogeo:,} of "
              f"them ({100 * nogeo / everywhere:.1f}%) are in counties with no "
              f"boundaries at all -- see arcgis_sources.json's not_yet.")


if __name__ == "__main__":
    main()
