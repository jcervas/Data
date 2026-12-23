# Official precinct boundaries for the 2026 general

Retrieved November 26, 2026, from official state sources only (the list in
`../../2026-precinct-sources/survey-2026-11-26.md`). Nineteen states.
1.6 GB on disk, most of it California (584 MB).

## What is here

- `<ST>/raw/`: each file exactly as served (zips stay zipped). For an ArcGIS
  layer: `layer_metadata.json` (the layer's `?f=json`), `layer_metadata.xml`
  (its item metadata, where published), `count.json` (`returnCountOnly`) and
  `page_NNNN.geojson`; the saved feature total equals the server count.
- `<ST>/<ST>_precincts_<vintage>.gpkg`: one layer, `<ST>_precincts`, every
  source attribute kept, source CRS kept (ArcGIS GeoJSON comes in EPSG:4326).
  Virginia's 133 locality shapefiles are merged into one layer with `locality`
  and `source_zip` columns.
- `manifest.csv`: one row per state (source, publisher, vintage and what it
  means, retrieval time, raw files and their sha256, CRS, feature count, id and
  name fields, join result, notes). `raw_files.csv`: one row per raw file.
- `joins/<ST>_join.csv`: every results unit with its matched feature(s),
  method and cardinality, plus the features nothing matched.
  `joins/summary.json` holds the counts and the sha256 of the results CSV used.

## Vintages

| State | Vintage | Meaning |
|---|---|---|
| AK | 2026-08-06 | file re-posted then; named "2023Final", DBF dated 4/25/2024 |
| IN | 2026-09-11 | layer last edit |
| LA | 2026-01-27 | date in the Legislature's file name |
| MN | 2026-10-09 | item metadata ModDate (no edit date on the layer) |
| NC | 2026-08-24 | date in the SBE file name |
| WA | 2026-10-19 | file date; labeled "2026 General" |
| AR | 2026-03-12 | layer last edit |
| DE | **2023-11** | stated vintage of the political boundaries service (older) |
| KY | 2026-11-03 | layer description: in effect through the 11/3/2026 general |
| MD | 2026-07-13 | latest DATE_AGGREGATED in the layer |
| MI | 2026-09-29 | layer last edit |
| MT | 2026-05-21 | file date |
| ND | 2026-05-05 | layer last edit (precinct parts) |
| SC | 2025-05-12 | latest precinct act effective date in the layer |
| UT | 2026-11-19 | layer last edit (VISTA ballot areas) |
| VA | 2026-09-11 | newest of the 133 locality files |
| WI | 2026-08-26 | layer last edit (municipal wards, July 2026 collection) |
| CA | **2026-06-02 primary** | Statewide Database mprec for the June primary |
| TX | **2026-03-03 primary** | TLC Precincts26P, the March primary set |

## Refresh

    python3 -I fetch_boundaries.py [ST ...]   # serial; skips unchanged files (ETag / Last-Modified / sha256 / lastEditDate)
    python3 -I join_check.py [ST ...]
    python3 -I build_manifest.py

A refused request (403, 429, Cloudflare / Imperva / WAF challenge) marks the
state `blocked` in `_fetch_state.json` and is never worked around. None was
met today. Maryland's server returned HTTP 500 for 1,000-row pages; the
script retried serially and fell back to 500-row pages.

## Join to the 2026 US House results

Results units are the distinct (county_fips, precinct, precinct_id) in
`../US-House/<ST>_2026_house_precinct.csv` as of today. Those files were
being refreshed during this run (WA's unit count changed between two passes),
so rerun `join_check.py` after they settle. Units that are not places (absentee, early-voting sites,
provisional, transfer, federal-only, questioned, district-level pools) are
excluded from the denominator.

| State | Units placed | Non-place excluded (share of votes) | Features hit | Rule |
|---|---|---|---|---|
| AK | 402/402 | 121 (45.6%) | 402/402 | HD-precinct code |
| IN | 5,121/5,123 | 0 | 5,121/5,121 | sources.csv name tiers (as measured there) |
| LA | 3,722/3,722 | 128 (36.2%) | 3,569/3,574 | ward/precinct code; 293 split parts folded |
| MN | 4,105/4,105 | 0 | 4,105/4,105 | county code + precinct code |
| NC | 2,625/2,625 | 217 (27.8%) | 2,625/2,625 | sources.csv `<COUNTY>-:-<Precinct>` |
| WA | 5,255/5,262 | 2 | 5,242/5,350 in results counties (no King County rows in the results) | name, then precinct number |
| AR | 2,454/2,768 | 0 | 2,460/2,928 | name only; 139 fuzzy or tag-stripped pairs to review |
| DE | 527/530 | 0 | 527/531 | RD-ED code; 3 new districts missing from the 2023 layer |
| KY | 3,215/3,220 | 1 | 3,184/3,194 | county + precinct code |
| MT | 728/728 | 0 | 728/728 | name |
| ND | 358/358 | 0 | 911/912 parts | precinct code, one unit maps to all its parts |
| SC | 2,300/2,312 | 138 (0.2%) | 2,300/2,315 | name; 23 fuzzy pairs to review |
| VA | 2,528/2,529 | 0 | 2,529/2,532 | locality + code + name; 161 code-only pairs to review |
| TX | 6,953/6,983 | 2 | 5,804/5,833 in the 28 results counties | precinct number; primary-vintage layer |

The join files flag everything below an exact rule with `REVIEW` in the
method. `name_tokens_shared = no` marks matched pairs whose names disagree.
Watch for those in VA: same code, different name, usually a renamed precinct.
Joins are not 1:1: `N:1` means several reporting parts sum to one polygon
(LA, KY, TX, WA), and `1:N` means one unit covers several polygons (ND parts).
No join for MD, MI, UT, WI, CA: none of them has a results CSV in
`../US-House` yet (MI and WI results hosts are Cloudflare-blocked, MD and CA
have not posted precinct results, UT posts county PDFs/XLSX). WI's layer is
wards, not reporting units.

## Not found

From the survey, these states have no current official statewide precinct
layer. Only the Census 2020 VTDs were found for AL, AZ, CO, CT, ID, IL, ME,
MO, MS, NE, NV, NY, OH, SD and WY. GA, IA and WV had nothing official, FL and
OR had no statewide file and TN publishes by county. HI, KS, MA, NH, NJ, NM,
OK, PA, RI and VT have only older official layers, none fetched here.
