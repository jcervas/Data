# 2026 precinct-level results: where to get them, for the other eight states

Built and verified October 25, 2026, for the nine states where a mid-decade
congressional redraw was in play. **One of the nine, Indiana, did not redraw**
— its Senate rejected the map 31–19 on December 11, 2025, after the House had
passed it, so the 2023 districts stood for the midterm. That makes Indiana a
control rather than a treatment here: the state that went through a special
session under the same pressure as the others and came out the other side with
the same map. Confirmed in the data as well as the record — of its 5,076
precincts carrying both assignments, none is in a different district and not
one person moved.

**Indiana still has a counterfactual, and it is the map that lost.** HB 1032
has no shapefile, but its SECTION 7 defines the nine districts as exact census
geography — counties, townships, precincts, individual blocks — so the plan can
be read straight out of the bill PDF and resolved into a block assignment. It
reconstructs to within **one person** of equal population in every district,
which is the proof it was read correctly. Run both maps against both
elections:

| map | 2024 president | 2026 secretary of state | lean spread |
| --- | --- | --- | --- |
| enacted | **7 R – 2 D** | **5 D – 4 R** | 39.3 / 34.9 |
| HB 1032 | **9 R – 0 D** | **9 D – 0 R** | 4.9 / 5.5 |

![Indiana's nine congressional districts by Democratic two-party vote share, under the enacted map and under the rejected HB 1032, in the 2024 presidential and 2026 secretary of state elections. The enacted map's districts spread across the chart; HB 1032's cluster tightly around the statewide result in both years, all nine on the Republican side in 2024 and all nine on the Democratic side in 2026.](../IN-2026-precinct-sources/in_2026_hb1032_vs_enacted.svg)

The map drawn to produce nine Republican seats does produce them on the data
it was drawn with — and loses all nine on the election it would have run in,
because it left every district within a few points of the statewide average
and so put the whole delegation inside a 4.9-point window of statewide vote
share. The enacted map spreads the same nine thresholds over 39.3 points. The
enacted column for 2024 is Indiana's actual delegation, and it agrees with
Dave's Redistricting App to 0.03 of a point, which is the independent check on
the reconstruction. See `../IN-2026-precinct-sources/`.

Texas was surveyed separately and in more depth; see
`../TX-2026-precinct-sources/`.

Indiana was added November 5, 2026 and likewise surveyed separately; see
`../IN-2026-precinct-sources/`.

**Correction, November 6, 2026.** This file previously called Indiana "the one
with no statewide precinct results path of any kind." That was wrong, and it
was my error rather than a change at the state. Indiana publishes a single
statewide precinct-level file:

    https://enr.indianavoters.in.gov/site/download/AllOfficeResults.csv   (.xml, .json)

195,057 rows, every one `DataEntryLevelName = Precinct`, all 92 counties,
5,123 precincts, 3,992 offices. Summing its precinct rows reproduces the
state's own published statewide totals **to the vote**, and it joins to the
2026 precinct geography at **5,121 of 5,123, with nothing unmatched on the
geography side**. It is linked from the words "Download Results" in the
navigation of the state's election-night site. I had reverse-engineered that
site's AngularJS data files, found them county-level — which they are — and
never tried the `download/` path beside them.

So Indiana is now the **second-best** state in this survey after North
Carolina, not the worst. The 92-county survey is kept as a fallback and as an
independent check, and because the traps it documents are real, but it is no
longer the route.

The lesson generalizes, and it is the main reason this paragraph is this long:
**reverse-engineering a site's data layer can be strictly worse than reading
its navigation.** Three of the nine states here were written off on the
strength of an unresolved JavaScript app — Louisiana, Utah, and Indiana. One
of those three turned out to have a plain download link. The other two deserve
the same look before anyone trusts the "unresolved" verdict below.

The purpose is a **counterfactual**: 2026 votes reaggregated onto the 2024
district lines, to isolate what each redraw did. That works because the precinct
crosswalk in `wapo-redistricting-2026` is keyed on RDH's `PRECINCTID`, which is
county-plus-county-precinct — the same namespace a county or state election feed
reports in. Verified end to end on Denton County, TX: a county feed pushed
through the crosswalk reproduced RDH's block-built district totals to the vote.

## A rejected map is still a map

Indiana is the reason to check, in every state where a redraw failed or was
enjoined, whether the plan exists in statutory form. A bill that defines
districts by enumerating census geography is **better** than a shapefile: it is
exact, it is citable, it cannot be silently revised, and it reconstructs to the
person. The sequence that worked:

1. The legislature's own bill text, in its final printing. Indiana's
   `iga.in.gov` serves PDFs through a client-side route, so the direct URL
   returns the app shell; the `billtexts.s3.amazonaws.com` mirror serves the
   same files. Compare printings — Indiana's House-passed and Senate committee
   versions carry a byte-identical map, which settles which map was rejected.
2. The 2020 census block assignment files, for block → VTD.
3. The TIGER VTD and county subdivision layers, for VTD and township names.
4. Equal population as the test. A congressional map is drawn to zero
   deviation, so if the reconstruction does not come out within a person or two
   per district, a rule in it is wrong.
5. The election the map was drawn against as the second test. A plan built for
   a particular result should reproduce that result; if it does not, the
   reading is wrong, not the drafters. Indiana's rejected map comes out 9 R – 0
   D on 2024 presidential votes, which is what its sponsors said it was for.

For the election data to run through it, note that certified **county** totals
plus precinct shares inside the handful of counties a map splits is usually
enough, and is sturdier than hunting for a clean statewide precinct file: most
counties are held whole, so most of the answer is the state's own certified
number with no estimate in it at all.

The redistricting pages that aggregate maps — the Lawyers' Committee's
`redistricting.lls.edu`, the American Redistricting Project — carry PDFs and
enacted-map shapefiles, and link a failed bill only to its status page. Do not
stop there.

## One statute worth checking in every state

Indiana's canvass law, **IC 3-12-4-10(a)**, requires the certified county
statement to contain "the total number of votes received by each candidate and
cast for and against each public question **in each precinct**," and obliges
the clerk to sell a copy for no more than $0.25 per page.

That turns the hardest counties from a discovery problem into a records
request. Roughly two-thirds of Indiana runs vote centers, and a vote-center
county reporting only by vote center on election night looks exactly like a county
whose precinct data does not exist — but the data must exist for the canvass
regardless. The sixteen Indiana counties still unresolved below are not
counties whose results have to be found; they are counties whose results have
to be asked for after November 16.

Worth looking for the equivalent provision in Ohio, Tennessee, Alabama,
Louisiana and Utah before concluding that any of their counties cannot supply
precinct results. A statutory floor is more reliable than a website.

## The answer per state

| State | Election-night precinct source | Exact counterfactual available |
|---|---|---|
| **NC** | **statewide, machine-readable, live** | partially on election night; fully at canvass |
| **IN** | **statewide, machine-readable, live** | n/a — no redraw; rollup validated exactly in all 9 districts |
| **TX** | 32 Clarity counties (no state source) | election night, for Clarity counties |
| **OH** | Hamilton County on Clarity; rest unresolved | after certification |
| **FL** | not established | after counties submit (2024 files: July 2025) |
| **AL** | none found | after certification, **and partly modeled even then** |
| **TN** | none found | after certification |
| **LA** | unresolved (portal is a JS app) | unknown |
| **UT** | unresolved (portal is a JS app) | unknown |
| **CA** | none — 58 counties individually | months later, via Statewide Database |

Indiana and North Carolina are the two states with a real statewide
machine-readable precinct feed. Nothing here is on statewide Clarity. Alabama, Florida and Ohio have Clarity
sites for many counties, but in Alabama and Florida the latest staged elections
are from 2006–2017: archives, not a live path. Only Ohio's Hamilton County has
November 3, 2026 staged (EID 127473).

One caveat on that: Clarity's `elections.json` is an archive list and omits the
current event for some counties, which is why `../TX-2026-precinct-sources/fetch_clarity.py`
carries hand-verified EIDs. So a county with no 2026 entry is *suggestive* of
absence, not proof. The Alabama and Florida readings are strong because their
archives stop a decade or more back.

## North Carolina is the good case

NCSBE publishes two statewide files, both fetched and parsed here.

**Election night** — `https://s3.amazonaws.com/dl.ncsbe.gov/ENRS/<YYYY_MM_DD>/results_pct_<YYYYMMDD>.zip`
(3.7 MB for 2024; 233,510 rows). Tab-separated, with a header. Columns:
`County`, `Election Date`, `Precinct`, `Contest Group ID`, `Contest Type`,
`Contest Name`, `Choice`, `Choice Party`, `Vote For`, `Election Day`,
`Early Voting`, `Absentee by Mail`, `Provisional`, `Total Votes`,
`Real Precinct`.

**After canvass** — `.../results_precinct_sort/<NAME>_PRECINCT_SORT.txt`, which
places every ballot in the voter's own precinct. `<NAME>` is a county, or
**`STATEWIDE`** for all 100 at once (412 MB uncompressed for 2024, so one fetch
rather than a hundred). Nineteen columns including `precinct_code` and
`voting_method_lbl` (`V` election day, `EV` early, `M` mail, `P` provisional,
`T` transfer). NUL bytes are used as the empty-field marker, so a plain CSV
reader fails with "line contains NUL" — strip `\x00` first. The 2024 files are
dated December 3, 2024.

The join is `<COUNTY>-:-<precinct_code>`, which matches **2,657 of our 2,658** NC
crosswalk precincts. The single miss is `WAKE-:-01-07 & WAKE-:-01-07A`, a merged
label on RDH's side.

Validated against the full statewide file, not a sample: of the 2,657 matched
precincts, **2,655 are vote-identical** to our crosswalk. The two exceptions are
both Wake and both explained by that merged label — the feed reports `01-07` and
`01-07A` separately, so our `01-07` is short by the 189 votes RDH folded into
the merged row, and `16-09` differs by one vote. Residual vote in labels we
cannot place: **2,375 of 5,612,736, or 0.042%**, spread over 55 labels such as
`HALIFAX-:-EV SCOTLAND NECK` — ballots the county itself could not return to a
precinct. In other words, after canvass North Carolina is exact for practical
purposes, and it is the file RDH built from.

### Why election night is only partly usable in NC

In 37 of 100 counties the election-night file reports early, absentee and
provisional votes as county-level pseudo-precincts (`Real Precinct = N`), named
`EARLY VOTING`, `ABSENTEE BY MAIL`, `TRANSFER`. That is **31.2% of the
statewide vote** with no precinct attached. The other 63 counties, Alamance
among them, allocate every method to real precincts on the night.

Eleven NC counties straddle an old district line, and four of them are
affected: Wake (79% of its vote in buckets), Guilford (81%), Cabarrus (75%),
Mecklenburg (7%).

Spreading those buckets across each county's precincts is tempting and wrong.
Measured against the precinct-sorted truth, the error on **full district**
two-party share:

| | worst | CD-02 | CD-13 | CD-09 | CD-05 |
|---|---|---|---|---|---|
| spread by election-day vote | 3.25% | −3.25% | +2.59% | +1.89% | −1.82% |
| spread by 2020 population | 3.22% | −3.22% | +2.19% | +1.70% | −1.62% |

For scale, NC's redraw moved CD-01 from 48.4% to 44.1% — a 4.3-point change.
A 2–3 point apportionment error would swamp the thing being measured. The cause
is not subtle: where 75–81% of a county's vote is in the bucket, spreading it by
election-day geography assumes early and election-day voters live in the same
places, and in North Carolina in 2024 they did not.

**But five of fourteen NC districts have no affected county at all** — CD-01,
03, 07, 10 and 11 are exact on election night. That is what the `coverage`
column in `wapo-redistricting-2026/scripts/counterfactual.py` is for: publish
the districts that are clean, blank the ones that are not, and fill them in at
canvass.

## Florida

`https://dos.fl.gov/media/708761/2024-gen-outputofficial1.zip` — 4.9 MB, 67
county files named `<ABB>_PctResults20241105.txt`. Tab-separated, **no header
row**, 19 columns; the ones that matter are `[1]` county name, `[5]` precinct,
`[11]` contest, `[14]` candidate, `[15]` party (`DEM`/`REP`), `[18]` votes.
Field definitions are published separately as
`/media/709209/final-precinct-level-elections-data-definitions-and-field-codes_20250624.pdf`.

The statewide presidential two-party total is **10,793,164, matching the
official certified result exactly**. The join is `<County>-:-<Precinct>`, giving
5,357 of 5,712 feed precincts directly. The remainder are mechanical: zero
padding (`Desoto-:-01` vs our `Desoto-:-1`, `Bay-:-4A` vs `Bay-:-011A`) and
pseudo-precincts (`BROWARD-:-NP`, `Brevard-:-999`).

One thing to know before trusting precinct-level FL comparisons: **1,536 of the
5,357 matched precincts have different totals** in the official file than in our
RDH-derived crosswalk, by up to 746 votes. In aggregate the two differ by only
1,989 votes out of 10.06 million (0.02%), so these are reallocations between
precincts, not missing votes — RDH did its own precinct processing. It does not
break the counterfactual, which uses the feed's votes with our weights, but it
does mean Florida cannot be validated end-to-end the way Denton was.

Florida's 2022 primary file is named `enightprecinctfiles2022_pri.zip`, which
suggests an election-night precinct product exists. I did not find a 2024 or
2026 equivalent, so treat election-night Florida as unestablished.

## Alabama needs a warning label

RDH's own readme for Alabama says the Secretary of State reports some votes **at
the county level** (and by Judicial Division in Jefferson County), and that RDH
**allocated them to precincts in proportion to each precinct's share of
election-day votes for each candidate.**

That is the same method measured above at 2–3 points of district error in North
Carolina. So Alabama's precinct-level numbers — including the ones already in
our 2024 counterfactual and on the published map — are partly modeled rather
than measured. Six Alabama counties straddle an old district line, holding 28.5%
of the state's vote, and that is where the error lands. Worth quantifying before
leaning on Alabama's district figures, and worth a footnote either way.

## The unresolved three

**Louisiana.** RDH used `https://voterportal.sos.la.gov/static/2024-11-05`,
which is a JavaScript application; the underlying data endpoint was not
resolved. The static dated path is a good sign for automation once the endpoint
is known. No Clarity parishes found.

**Utah.** `https://electionresults.utah.gov/` is an Angular single-page app and
the JS bundle path advertised in its HTML returned nothing, so its API was not
resolved. No Clarity counties found. Utah is also the one state of the nine with
**no statewide partisan race in 2026** — no Senate seat up (classes 1 and 3,
2024 and 2028) and the governor elected in 2024 — so a Utah counterfactual has
to run on House votes, with the candidate-contamination caveat that implies.

**California.** No statewide precinct feed, on election night or otherwise. RDH
and our own crosswalk both come from the
[Statewide Database](https://statewidedatabase.org/), which processes each
county's Statement of Vote months after certification. Fifty-eight counties
publish individually on the night. California is the largest state in the
project and the least tractable for a fast counterfactual.

## What was actually fetched

Indiana's statewide precinct export was downloaded in all three formats and
parsed: 195,057 rows, summed against the state's own published totals, and
joined to the 2026 geography at 5,121 of 5,123 precincts. Its county-level
retrievals are listed in `../IN-2026-precinct-sources/README.md`;
the join there is validated end to end on seven counties (Jasper, Noble,
Kosciusko, Warrick, Switzerland, Monroe and Hancock — 334 printed precincts,
every one placed) by `validate_join.py`. The same script records what the *wrong* join would have
done: on Kosciusko, multiplying the printed precinct ID by ten matches all 65
crosswalk codes and puts 29 of them on the wrong precinct.

Indiana also produced the first **many-to-one** precinct join in the project.
Switzerland reports 15 units over 12 precincts and Monroe 103 over 83, both
splitting precincts along town lines, and the parts have to be summed — a
matcher that assumes a bijection pairs one part, drops the rest, and still
reports a clean join. Monroe additionally reports `Bloom Federal 20`, zero
registered voters and 241 ballots: the overseas and military federal-only
ballot, which belongs to no polygon and sits one character from the real
precinct `Bloomington 20`. That is the same species as North Carolina's
county-level `EARLY VOTING` rows, and worth looking for in every state here.

Verified by retrieval and parsing: the NC election-night zip, the NC
`STATEWIDE` precinct-sort file (412 MB) plus Alamance and the ten counties that
straddle an old district line, the FL 2024 official zip and all 67 county files
inside it, the Clarity probes for AL (67 counties), OH, FL, TN, UT, CA and
LA, and the RDH readmes for AL, FL, LA, OH, TN and CA.

Not fetched: any Alabama, Ohio, Tennessee, Louisiana or Utah results file. Those
rows in `sources.csv` are marked `partial` or `not verified` and should be
treated as leads.

## Files

| File | What it is |
| --- | --- |
| `sources.csv` | One row per source, 11 columns, with a `verification` column that does not flatter itself |
| `fetch_nc.py` | Pulls either NC file for a given election date; `--kind sort` defaults to the single `STATEWIDE` file |
| `clarity_probe.py` | Probes a state's counties for live Clarity sites and a staged election |
