#!/usr/bin/env python3 -I
"""Write manifest.csv (one row per state) and raw_files.csv (one row per raw
file) from _fetch_state.json, the registry in fetch_boundaries.py and
joins/summary.json.

    python3 -I fetch_boundaries.py && python3 -I join_check.py && python3 -I build_manifest.py
"""
import csv, datetime, importlib.util, json, os, sys
sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("fb", os.path.join(ROOT, "fetch_boundaries.py"))
fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fb)

FIELDS = {  # state: (id field(s), name field)
    "AK": ("Precinct_N (leading HD-precinct code NN-NNN)", "Precinct_N"),
    "IN": ("p26_stfid (state+county+precinct); county + p26", "p26"),
    "LA": ("GEOID20 (= state+parish+VTD); COUNTYFP20 + VTD", "VTD / UNIT_NAME"),
    "MN": ("vtdid; countycode + pctcode", "pctname"),
    "NC": ("county_nam + prec_id (county_id numeric)", "enr_desc"),
    "WA": ("St_Code; County + PrecinctNu", "PrecinctNa"),
    "AR": ("globalid; county_fips + precinct_code_1 (no stable precinct code)", "precinct"),
    "DE": ("RDED (RD-ED)", "RDED"),
    "KY": ("PrecinctID (= StCoFIPS + PrecinctCode)", "PrecinctName"),
    "HI": ("dp (house district - precinct, DD-PP)", "dp"),
    "MA": ("TOWN + WARD + PRECINCT (TOWN_ID numeric)", "WP_NAME"),
    "MD": ("JURSCODE + VTD; NAME", "LABEL / NAME"),
    "MI": ("PrecinctID (WP-county-MCD-precinct); PrecinctCode; VTD", "PrecinctLongName"),
    "MT": ("GEOID20; COUNTYFP20 + VTDST20; SOSPRECINC", "NAME"),
    "ND": ("PPartID (precinct PART); Precinct (6-digit precinct)", "PPartName"),
    "SC": ("FIPS + PCode", "PName"),
    "UT": ("VistaID; CountyID + PrecinctID + SubPrecinctID", "AliasName"),
    "VA": ("GEOID (51+LocalityFI+PrecinctFI) / LocalityFI + PrecinctFI; locality (added)", "PrecinctNa / Precinct_1"),
    "WI": ("GEOID / WARD_FIPS (municipal ward, not a reporting unit)", "LABEL"),
    "CA": ("PREC_KEY (county FIPS + precinct); PRECINCT", "PRECINCT"),
    "TX": ("PCTKEY (= CNTY FIPS + PREC); CNTY is the county FIPS", "PREC"),
}

NOTES = {
    "AK": "Zip is named 2023Final; its DBF says last update 2024-04-25 and the server's Last-Modified is 2026-08-06 (re-posted). Shapefile has some rings with invalid winding order (GDAL autocorrected on read). No borough field: the precinct code is unique statewide. The results' code-less units are house-district absentee / early / questioned / overseas pools.",
    "IN": "Same layer and rule as sources.csv (5,121 / 5,123 measured there); the two leftovers are zero-vote NV placeholders.",
    "LA": "Results split precincts into parts ('002 A'/'002 B', '04 -1', 'C04 AK'); those parts are folded onto the whole precinct (N:1, flagged REVIEW in the join file).",
    "MN": "Layer has no editingInfo; vintage is the item metadata ModDate (the survey saw 9/18/2026 elsewhere).",
    "NC": "Results carry only precinct codes, so no name check is possible; the code-less units are county pools (one-stop early-voting sites, absentee, provisional, transfer, curbside).",
    "WA": "The results CSV has no King County rows today, so King's 2,769 features are unhit for that reason alone. 8 non-closed rings in the source (accepted by GDAL). The unmatched units are 6 Snohomish precincts not in the 10/19 layer (LYNNWOOD 37, SNOHOMISH 12, EVERETT 99 and 100, WARM BEACH, ISABEL) and zero-vote Yakima rows.",
    "AR": "Join is by NAME only (the results' precinct_id is the Tally feed's internal id). The leftovers are mostly county abbreviations (Ashley 'CW1' = Crossett Ward 1, Monroe 'BW1 STR61', Phillips 'P1-ST.FII') that need a per-county alias table. Hub item modified 2026-11-25; layer lastEditDate 2026-03-12. Server pages are 200 rows.",
    "DE": "OLDER vintage (Nov. 2023). Three 2026 election districts are not in it: 31-16, 02-27, 41-16.",
    "KY": "Kentucky DGI's hosted copy of the SBE precinct layer (Ky_SBE_VTD_Boundaries_WM). The kygisserver Temp_Services MapServer used before serves null geometry. Split-precinct suffixes (A114A, 'B102 - COL') fold onto the base precinct (N:1, REVIEW).",
    "HI": "2024 LINES: the Office of Elections' precinct set for the 2024 elections (May 2024); no 2026 layer is posted. 250 shapes, 247 results precincts; the map labels it as 2024 lines.",
    "MA": "2022 ward and precinct set (after the 2021 redistricting), file posted November 2023. Precincts split by a district line (5A, A1, AN) fold onto the layer's precinct; Warren re-precincted (results A, B; layer 1) and is drawn whole. Newburyport Ward 1 Precinct P has no shape.",
    "MD": "No 2026 general precinct results yet (primary only). The server returned HTTP 500 for 1,000-row GeoJSON pages, so pages are 500 rows (retried serially; count asserted). Item metadata ModDate 2026-07-20.",
    "MI": "Boundary layer fetched without trouble; the results host (MVIC) is Cloudflare-blocked, so there is no results CSV to join.",
    "MT": "One fuzzy pair to review: results 'P 8 RED LODGE WARD 1' -> layer 'P 8 RED LODGE WARD 2' (the layer also has 'P 9 RED LODGE WARD 2', so possibly a layer typo). Powell's 'PCT 01' = layer 'PRECINCT #1.80'.",
    "ND": "Layer is precinct PARTS (912), split by city, school, ward and other districts; 358 precincts. A results unit maps to all its parts (1:N).",
    "SC": "Each feature carries the act that set it (EffectiveD, ActNumber). Name spellings differ in places (Donald's / Donalds, ORNAGEBURG WD 7); fuzzy pairs are flagged REVIEW.",
    "UT": "Ballot areas = precinct x subprecinct (VISTA). No statewide machine-readable precinct results CSV yet (county PDFs/XLSX), so no join.",
    "VA": "133 locality zips merged into one layer with a 'locality' column and 'source_zip'; all 133 are EPSG:3857, so nothing was reprojected. Join requires code AND name first; 161 pairs match on code only with differing names (renamed precincts or polling-place names), flagged REVIEW.",
    "WI": "These are municipal WARDS (7,161), the building blocks of Wisconsin's reporting units, not reporting units themselves. WEC results are Cloudflare-blocked; no results CSV.",
    "CA": "PRIMARY vintage: precincts consolidated for the June 2, 2026 primary, not the November general. 84,947 features (all PREC_TYPEs). Zip members dated 11/21/2026. No results CSV (state certifies about 12/11).",
    "TX": "PRIMARY vintage: precincts of the March 3, 2026 primary. Results cover 28 counties only. Ballot-style and split parts ('1005 - F99', '4640-01', '137 - BS1') fold onto the precinct (N:1). Dallas's letter-coded units (30A6-01 ...) have no counterpart in the layer. CRS is TLC's custom Lambert Conformal Conic (no EPSG code; WKT in the .prj).",
}


def main():
    state = json.load(open(os.path.join(ROOT, "_fetch_state.json")))
    summ_p = os.path.join(ROOT, "joins", "summary.json")
    summ = json.load(open(summ_p)) if os.path.exists(summ_p) else {}
    rows, rawrows = [], []
    for st in fb.ORDER:
        src = fb.SOURCES[st]
        e = state.get(st, {})
        files = {n: r for n, r in (e.get("files") or {}).items() if not n.startswith("_")}
        layer = (e.get("files") or {}).get("_layer") or {}
        b = e.get("build") or {}
        for n, r in sorted(files.items()):
            rawrows.append(dict(state=st, file=f"{st}/raw/{n}", url=r.get("url"), final_url=r.get("final_url") or r.get("url"),
                                size=r.get("size"), sha256=r.get("sha256"), content_type=r.get("content_type"),
                                etag=r.get("etag") or "", last_modified=r.get("last_modified") or "",
                                retrieved=r.get("retrieved")))
        rets = sorted(r["retrieved"] for r in files.values() if r.get("retrieved"))
        url = src.get("url") or src.get("api") or ""
        if src["kind"] == "multi":
            url = f"{len(files)} zips under https://www.elections.virginia.gov/media/redistricting/gis/-zip-files/ (each listed in raw_files.csv)"
        elif src["kind"] in ("file", "ckan") and files:
            url = next(iter(files.values())).get("final_url") or next(iter(files.values())).get("url")
        v = b.get("vintage", "")
        vmeaning = src["vintage_meaning"]
        if layer:
            extra = []
            if layer.get("lastEditDate"):
                extra.append("editingInfo.lastEditDate " + datetime.datetime.fromtimestamp(
                    layer["lastEditDate"] / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"))
            if layer.get("metadataModDate"):
                extra.append("item metadata ModDate " + layer["metadataModDate"])
            if extra:
                vmeaning += " [" + "; ".join(extra) + "]"
        elif files:
            lm = next(iter(files.values())).get("last_modified")
            if lm and src["vintage"] != "last_modified":
                vmeaning += f" [HTTP Last-Modified {lm}]"
        s = summ.get(st, {})
        if "units_matched" in s:
            join = (f"{s['units_matched']}/{s['units_place']} results units placed "
                    f"({s['units_excluded_nonplace']} non-place units excluded, {s['votes_excluded_share']:.1%} of votes); "
                    f"{s['features_matched']}/{s['features_total']} features hit"
                    + (f" ({s['features_matched_in_result_counties']}/{s['features_in_result_counties']} in the {s['result_counties']} counties the results cover)"
                       if s.get("features_in_result_counties") is not None and s["features_in_result_counties"] != s["features_total"] else "")
                    + f"; cardinality {s['cardinality']}; name check {s['name_check']}; rule: {s['rule']}")
        else:
            join = s.get("results_join") or "not attempted: no results CSV in US-House"
        fmt = {"arcgis": "ArcGIS REST layer -> GeoJSON pages (f=geojson) + layer metadata",
               "file": "zipped shapefile", "multi": "133 zipped shapefiles", "ckan": "zipped shapefile (CKAN resource)"}[src["kind"]]
        rows.append(dict(
            state=st, source_name=src["source_name"],
            source_url=f"{src['page']} | {url}", publisher=src["publisher"],
            vintage=f"{v}: {vmeaning}" if v else vmeaning,
            retrieved=(rets[-1] if rets else ""), raw_files=";".join(f"{st}/raw/{n}" for n in sorted(files)),
            sha256=";".join(f"{n}={files[n]['sha256']}" for n in sorted(files)),
            format=fmt, crs=b.get("crs", "") + (" (layer native wkid %s; GeoJSON served in EPSG:4326)" % layer.get("wkid") if layer else ""),
            n_features=b.get("n_features", ""), id_fields=FIELDS[st][0], name_field=FIELDS[st][1],
            results_join=join, gpkg=b.get("gpkg", ""), status=e.get("status", "not fetched"),
            notes=NOTES.get(st, "") + (f" ERROR: {e['error']}" if e.get("error") else "")))
    with open(os.path.join(ROOT, "manifest.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(ROOT, "raw_files.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rawrows[0]))
        w.writeheader()
        w.writerows(rawrows)
    print(f"manifest.csv: {len(rows)} states; raw_files.csv: {len(rawrows)} files")


if __name__ == "__main__":
    main()
