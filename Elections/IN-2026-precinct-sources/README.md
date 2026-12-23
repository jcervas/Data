# Indiana 2026 precinct-level results: where to get them

> ## Correction, November 6, 2026
>
> **Everything below the Headline was written on a false premise.** This file
> spent several passes concluding that Indiana publishes no statewide
> precinct-level results and that all 5,121 precincts must be collected from 92
> county websites one at a time. That is wrong. The state publishes a single
> statewide precinct-level file, and it is linked from the words "Download
> Results" in the navigation bar of its own election-night site.
>
> I reverse-engineered the AngularJS app's `site/data/JurR_<fips>.json` files,
> found that each exposes exactly one reporting region, and concluded the feed
> bottomed out at the county. The JSON files really are county-level. I never
> tried the `site/download/` sibling path, and I never clicked the link that
> says what it does in plain words.
>
> The county-by-county survey is kept below because it is still worth
> something — it is the fallback if the state file is withdrawn or revised, it
> is an independent check on the state's numbers, and the traps it documents
> are real. But it is no longer the way to get Indiana's results.

## Headline

**Geography: solved, in one request.** IndianaMap publishes
`Voting_District_Boundaries_2026` — 5,121 precincts statewide, compiled from the
Indiana General Assembly and the Election Division in June 2026, refreshed
annually. Every polygon already carries its congressional, state senate and
state house district, so district rollups need no spatial join.

**Results: also solved, in one request.**

    https://enr.indianavoters.in.gov/site/download/AllOfficeResults.csv
                                              .../AllOfficeResults.xml
                                              .../AllOfficeResults.json
                                              .../AllRefResults.csv    (referendums)

35 MB, **195,057 rows, every one of them `DataEntryLevelName = Precinct`**, all
92 counties, 5,123 distinct precincts, 3,992 offices down to the local level.
Columns: `Election`, `JurisdictionName`, `ReportingCountyName`,
`DataEntryJurisdictionName` (the precinct), `DataEntryLevelName`, `Office`,
`OfficeCategory`, `BallotOrder`, `NameonBallot`, `PoliticalParty`, `Winner`,
`NumberofOfficeSeats`, `TotalVotes`.

**Validated end to end.** Summing the precinct rows for Secretary of State
gives Beau Bayh 1,004,066 and Max Engling 826,014 — identical, to the vote, to
the totals the state's own front page reports. `join_enr_statewide.py` then
joins the file to the 2026 geography and places **5,121 of 5,123 precincts
(99.96%), with nothing left unmatched on the geography side at all**. The two
leftovers are `Elkhart / Baugo A Nv` and `White / Nv`, both zero-vote
no-registered-voter placeholders that correspond to no polygon and should not
match anything.

That join needs real normalization, and the tiers are reported rather than
hidden: 4,873 match outright, and the rest resolve through no-voter markers
(10), compass abbreviations (6), spelled-out numbers such as Jasper's
`Keener One` (14), `Twp` tokens (37), digits glued to letters like
`BAINBRIDGE 2E` (10), spacing as in `DEERCREEK`/`DEER CREEK` (8), Roman
numerals in LaGrange (11), and a hand-verified per-county alias table (133),
most of which is Porter abbreviating its thirteen township prefixes to three
letters — `BNE`, `CEN`, `PTG` for Boone, Center, Portage.

**What is still true about the state's other surfaces**, all of which I checked
and none of which is the answer:

- The AngularJS app's own `site/data/JurR_<fips>.json` files are county-level:
  92 of 92 expose exactly one reporting region. This is what misled me.
- The **historical** archive (`indianavoters.in.gov/ENRHistorical`) is a
  separate application and is genuinely county-level — its record schema has no
  precinct field. Still useful as the certified county control total.
- The Secretary of State's "Precinct-Level Election Results" page is a dead
  archive of scattered 2006 county PDFs.
- **There is no Clarity tier.** All 20 of the largest counties 404 under
  `results.enr.clarityelections.com/IN/`, against a TX/Denton control that
  returns 200.
- RDH and VEST stop at 2024.

**And the counterfactual is the map that lost.** Indiana did not redraw — the
Senate rejected HB 1032 31–19 on December 11, 2025 — so there is no
before-and-after, and the 2024 and 2026 district assignments agree for all
5,076 precincts that carry both. But HB 1032 itself is recoverable: its
SECTION 7 defines the nine districts as exact census geography, and
`parse_hb1032.py` reads it out of the bill PDF. Run the 2026 Secretary of
State vote through both maps and the enacted districts give **5 D – 4 R**
while HB 1032 gives **9 D – 0 R** — a map drawn for nine Republican seats,
flattened to within 3.1 points of the statewide average in every district, and
therefore a map that hands all nine to whoever wins statewide. Measured against
the election it was *drawn* against, the same lines give **9 R – 0 D** on 2024
presidential votes — so it is a dummymander, not a reconstruction error, and
the enacted column of that run reproduces Indiana's actual 2024 delegation
(7 R – 2 D) and agrees with Dave's Redistricting App to 0.03 of a point. See
[the counterfactual is the map that lost](#the-counterfactual-is-the-map-that-lost).

**One caveat before relying on it.** This is the election-night file, read
three days after the election and before the canvass. Counties amend their
numbers up to the noon November 16 filing and the November 24 certification,
so re-download after both dates and diff. The county sources below are how you
check it.

## Files

| File | What it is |
| --- | --- |
| `in_2026_precinct_sources.csv` | One row per county (92), ranked by registered voters |
| `fetch_geo.py` | **Run first.** Pulls the 2026 state precinct layer, writes the crosswalk |
| `fetch_enr.py` | Pulls the state feed: county turnout, election-office contacts, and the proof that the feed stops at the county |
| `build_tracker.py` | Assembles the inventory from the geo + feed outputs plus hand-verified rows |
| `discover_county_sites.py` | Finds a county's site, elections page and results page by convention |
| `sweep_unresolved.py` | Second pass: breadth-first search of a county's own site, ranked candidates rather than one pick |
| `resolve_hosts.py` | Third pass: works out which of a county's plausible hostnames is real, and classifies the rest as parked, lapsed, off-domain or a shared shell |
| `host_resolution.csv` | Every candidate host tried per county, with its verdict |
| `county_sites_resolved.csv` | The winners only, in the shape `sweep_unresolved.py --sites` wants |
| `probe_platforms.py` | Fourth pass: asks each CMS for its own file list (WordPress REST, eGov, CivicPlus) rather than crawling the page graph |
| `platform_probe.csv` | Ranked candidates per county from those endpoints |
| `scan_inline.py` | Reads page TEXT rather than links, for results printed into a page instead of linked from it (how Bartholomew was missed); grades precinct / summary / vote-center |
| `inline_scan.csv` | Per-county grade and the snippet it was graded on |
| `mine_wayback.py` | Asks the Internet Archive what results files a county has ever served, to learn its path convention when the current file is not up |
| `wayback_patterns.csv` | Archived results-file URLs per county, newest first, with the years seen |
| `sweep_pass5.csv` | Candidate links from the third-pass sweep, run against the resolved hosts |
| `verify_and_merge.py` | Fetches what the crawl found, throws out the junk, merges survivors at an honest grade |
| `join_enr_statewide.py` | **Start here.** Joins the state's statewide precinct export to the geography and reports the match in tiers; 5,121 of 5,123 placed. `resolve_feed_to_stfid()` is the reusable form |
| `parse_hb1032.py` | Reads the rejected mid-decade map out of the bill that would have enacted it: HB 1032's SECTION 7 as counties, townships, precincts and blocks |
| `hb1032_plan.json` | That legal description, structured — 85 whole counties, 88 townships, 475 precincts, 1,126 blocks |
| `build_hb1032_blocks.py` | Resolves the plan against census geography into a block assignment file. All 204,568 blocks placed, every district within one person of ideal |
| `hb1032_block_district.csv` | GEOID20 → district, with the rule that placed it |
| `build_in_weights.py` | Puts every 2020 census block in a 2026 precinct and reads its district on each of the three maps, giving each precinct its split |
| `in_precinct_district_weights.csv` | The result, in the schema of the shared `precinct_district_weights.csv`, into which it is merged |
| `aggregate_in_districts.py` | Rolls precinct votes up to congressional districts through those weights, and reports each map's lean and swing |
| `in_2026_district_results.csv` | Nine districts on each of the three maps for the index race (Secretary of State): contest, dem, rep, other, two-party share, precincts, pop20 |
| `in_2026_district_results_ushouse.csv` | The same for the US House contest — the validation run, not a counterfactual |
| `build_2024_baseline.py` | The 2024 presidential vote under all three maps: certified county totals, MEDSL precinct shares inside split counties only, and the three-map weights |
| `in_2024_pres_districts.csv` | Nine districts on each map: Harris, Trump, other, two-party share, and which rule placed each county |
| `chart_two_maps.py` | Draws the four runs as one chart, straight from the two result files |
| `in_2026_hb1032_vs_enacted.svg` | That chart — dot plot of district Democratic share, both maps against both elections, light and dark |
| `validate_join.py` | Joins a single county's precinct report to the geography and refuses to guess — see "the join that looks right" |
| `sweep_candidates.csv` | Ranked candidate links per unresolved county, with the pages-crawled count |
| `county_sites.csv` | Raw output of the discovery crawl, failures included |
| `site_verification.csv` | Per-county grade, HTTP status, content type, and why a hit was rejected |
| `enr_county_turnout_2026.csv` | 92 rows: registered voters, ballots cast, in-person/absentee |
| `county_election_offices.csv` | 92 rows: election office name, address, phone, reporting regions |
| `enr_snapshot.json` | `settings.json` as fetched, for the audit trail |
| `geo/precinct_key_crosswalk.csv` | 5,121 precincts: county FIPS, name, STFID, CD/SD/HD |
| `geo/county_precinct_counts.csv` | Precinct count and CDs touched, per county |
| `geo/downloads/in_2026_vtd.geojson` | The polygons as served, EPSG:4326, 48.8 MB |

Pipeline order: `fetch_geo.py` → `fetch_enr.py` → `build_tracker.py` →
`discover_county_sites.py --all` → `resolve_hosts.py` → `sweep_unresolved.py`
(`--sites` the hosts it found) → `verify_and_merge.py`.
The crawlers are re-runnable; `build_tracker.py` rebuilds **from seeds only**,
so it drops every crawl-merged row and `verify_and_merge.py` must be run after
it, not merged twice onto the same file.
`validate_join.py` is a per-county check you run on a downloaded report, not
part of the chain.

The district chain is separate and runs: `parse_hb1032.py` →
`build_hb1032_blocks.py` → `build_in_weights.py` → `aggregate_in_districts.py`.
It needs `fetch_geo.py`'s output and the statewide results file, and nothing
from the county survey. `build_2024_baseline.py` hangs off the same weights and
can be run any time after `build_in_weights.py`.

### Join key

`p26_stfid` is `18` + 3-digit county FIPS + 5-digit county precinct code, and it
is unique across all 5,121 rows. One defect to normalize: **Wayne County's
`CENTER 03` carries a 4-character code** (`0050`), making its STFID 9 characters
instead of 10. Zero-pad `p26county` to 5 before joining and all 5,121 keys are
unique and uniform.

### CSV columns

`fips`, `fips3`, `county`, `rank_by_rv`, `registered_voters`, `ballots_cast`,
`absentee_pct`, `reports_turnout`, `precincts`, `platform`, `results_url`,
`precinct_data_url`, `format_notes`, `verification`, `office_phone`.

`verification` means what it means in the Texas file: `verified` = the artifact
was fetched, `verified-pattern` = the equivalent file was fetched for a prior
election and the 2026 path exists, `partial` = the results page is identified but
the report type is not, `not verified` = unresolved.

`rank_by_rv` is 0 where the county has filed no turnout — see below.

## The counterfactual is the map that lost

The counterfactual in this project counts the same ballots under the map that
was replaced and the map that replaced it, so the difference is the redraw.
**Indiana replaced nothing.** The Senate rejected the mid-decade congressional
map 31–19 on December 11, 2025, after the House had passed it, so the 2023
districts stood for the 2026 midterm.

That conclusion was reached from the data before it was checked against the
record, which is the right order. `build_in_weights.py` assigns every 2020
census block to a 2026 precinct and reads its 2024 district from the 119th
Congress block equivalency file; the 2026 district comes from the state's own
`c` field on the precinct layer. Comparing them:

| | |
| --- | --- |
| precincts carrying both maps | 5,076 |
| precincts in a different district | **0** |
| population in a different district | **0** of 6,785,528 |

So there is no before-and-after. But there is still a counterfactual, and it
is the better one: **the map that lost.** HB 1032 is a real, fully specified
plan, drawn by the people who wanted it, that came within one chamber of being
the law. Running 2026's votes through it answers what the redraw would have
done — the same question the eight redrawing states answer, asked of a state
where the answer stayed hypothetical.

### Getting a map out of a bill

HB 1032 has no shapefile. The Legislative Services Agency published PDF maps
and the bill text, and the Lawyers' Committee page for Indiana links only to
the bill's status page. Nobody published GIS.

The bill text is better than a shapefile, because **the bill *is* the map.**
Its SECTION 7 adds IC 3-3-7, which defines each district as an exact set of
census geography, nested from the general to the specific:

```
Sec. 6. The Sixth Congressional District consists of the following:
   COUNTIES:
     Bartholomew County, Decatur County, Fayette County, ...
   Marion County TOWNSHIPS:
     Franklin Township, Perry Township, Warren Township
   Marion County PRECINCTS:
     02-02, 02-03, 02-04, 09-01, ..., WR-34, CO-01, CO-02
   Marion County CENSUS BLOCKS:
     180973521002019, 180973521002020, ...
```

A legal description has to be unambiguous, so the levels are exclusive: a
county named whole appears nowhere else, and a block named individually
overrides the precinct it sits in. `parse_hb1032.py` reads that structure out
of the PDF and `build_hb1032_blocks.py` resolves it against census geography —
county from the block GEOID, precinct from the 2020 VTD block assignment file,
township by point in polygon against the TIGER county subdivision layer.

Only seven of the 92 counties are split: Delaware, Elkhart, Greene, LaPorte,
Marion, Porter, Tippecanoe. 85 are named whole, 88 townships, 475 precincts
and 1,126 individual blocks.

**The result validates itself.** All 204,568 Indiana census blocks are
assigned, the population sums to 6,785,528 — the state's 2020 count exactly —
and every district lands within **one person** of the ideal 753,947.6:

```
CD      pop20   deviation
01    753,948          +0
02    753,948          +0
03    753,948          +0
04    753,947          -1
05    753,947          -1
06    753,947          -1
07    753,948          +0
08    753,947          -1
09    753,948          +0
```

A congressional map is drawn to zero deviation, so reproducing it to ±1 is a
hard test: any wrong rule in the resolution — one precinct matched to the
wrong VTD, one township on the wrong side — would show up as hundreds or
thousands of people out of place. The reconstruction also matches the
contemporaneous reporting on the parts that were described in words: Marion
County divided among the 4th, 6th, 7th and 9th, and the 1st growing from two
counties to nine.

Two name-space problems had to be solved, both worth knowing about:

- **Marion County's precincts are named differently in the bill than in the
  census.** The bill's `WS-01` is the census VTD `WAS-WS-01`, and its `20-01`
  is `LAW-20-01` — the bill drops the township component. All 600 of Marion's
  stripped names are distinct, so dropping it is unambiguous; the script
  verifies that before relying on it.
- **Greene County's precincts are unpadded in the bill.** `RICHLAND 1` where
  the census VTD is `RICHLAND 01`. Every run of digits is compared as a number
  rather than a string, which fixes Greene and also makes Marion's `01-01`
  meet `CENTER-01-01`.

> **A parser bug that looked like a drafting error.** The first run left six
> blocks unassigned, and the five with population were *exactly* the amount
> each short district needed to reach 753,947. It was tempting to call them
> omissions in the bill and resolve them by population balance. They were in
> the bill. The page-number filter — "a line that is nothing but digits" —
> was eating the last block of every list, which is the one item that lands
> on a line with no trailing comma. A 15-digit GEOID is nothing but digits.
> The lesson is that an inference which fits the data perfectly is still an
> inference: check the source before writing it down. The rule is now capped
> at three digits.

### What the rejected map would have done

Rolling the 2026 Secretary of State vote — the right index race, since it is
on every ballot in all 5,121 precincts — through both maps:

| CD | enacted D | enacted R | enacted D share | HB 1032 D | HB 1032 R | HB 1032 D share |
| --- | --- | --- | --- | --- | --- | --- |
| 01 | 135,507 | 79,695 | 63.0% | 119,315 | 86,518 | 58.0% |
| 02 | 92,783 | 91,361 | 50.4% | 107,381 | 90,826 | 54.2% |
| 03 | 90,311 | 100,459 | 47.3% | 95,130 | 86,040 | 52.5% |
| 04 | 101,329 | 98,022 | 50.8% | 120,388 | 95,180 | 55.8% |
| 05 | 134,201 | 111,622 | 54.6% | 127,381 | 110,802 | 53.5% |
| 06 | 93,566 | 94,992 | 49.6% | 101,361 | 79,197 | 56.1% |
| 07 | 157,233 | 34,034 | 82.2% | 118,806 | 96,133 | 55.3% |
| 08 | 95,384 | 105,293 | 47.5% | 111,472 | 93,438 | 54.4% |
| 09 | 103,752 | 110,536 | 48.4% | 102,829 | 87,877 | 53.9% |

**Enacted: 5 D – 4 R. HB 1032: 9 D – 0 R.** The map drawn to elect nine
Republicans would, on these votes, have elected nine Democrats.

That is not a paradox, and it is not evidence that the reconstruction is
wrong — the next section measures the same lines against the 2024 votes they
were drawn with and gets 9 R – 0 D. It is the map working exactly as designed,
in the wrong year. Compare each district's Democratic two-party share with the
statewide 54.9%:

| | enacted | HB 1032 |
| --- | --- | --- |
| district lean vs. statewide | −7.5 to **+27.3** | −2.4 to **+3.1** |
| spread across nine districts | **34.9 points** | **5.5 points** |
| uniform swing that turns the delegation | −0.4 | −4.4 |
| uniform swing that turns *every* seat | −32.2 | −8.0 |

HB 1032 made every district a near-replica of the state. It cracked
Indianapolis four ways and attached each piece to rural counties, split
Evansville's and Fort Wayne's hinterlands, and left no district more than 3.1
points from the statewide average. Under 2024 conditions — Indiana was
Trump +19 — nine districts at the statewide average are nine safe Republican
seats, which is what the map was for. Under 2026's statewide result, the same
nine districts are nine Democratic seats. A map with no spread hands every
seat to whoever wins statewide, in **either** direction; its entire margin of
safety is the assumption that the state does not move. A 4.4-point uniform
swing back toward Republicans would have taken the delegation; 8.0 points
would have taken all nine.

The enacted map behaves the opposite way. Its 34.9-point spread means CD-07 at
82.2% D and CD-01 at 63.0% D are unreachable by any plausible swing, while the
middle five decide the delegation on a knife edge of 0.4 points.

For context, the same spread measured across the other eight states in this
project (on 2024 presidential, so the levels are not directly comparable —
a down-ballot state race is usually less geographically polarized than a
presidential one):

| state | map | spread |
| --- | --- | --- |
| UT | old (pre-litigation) | **3.8** |
| **IN** | **HB 1032, rejected** | **5.5** |
| TN | new | 19.0 |
| NC | new | 33.3 |
| UT | new (court-ordered) | 33.4 |
| **IN** | **enacted** | **34.9** |
| FL | new | 38.3 |
| AL | new | 42.5 |
| LA | new | 43.9 |
| OH | new | 49.2 |
| TX | new | 54.9 |
| CA | new | 55.3 |

Utah's old map — the four-way split of Salt Lake City that litigation
eventually replaced — is the only plan in the set flatter than HB 1032. That
is the family HB 1032 belongs to, and the comparison is worth more than the
seat count, because the spread is a property of the lines and does not depend
on which election you measure it with.

The honest caveat: this is one statewide race pushed through different lines.
Actual House races under HB 1032 would have had different candidates,
incumbents and spending, and the nine-seat result should be read as what the
lines do to a given statewide vote, not as a forecast of nine Democratic wins.

### It did work, in the year it was drawn for

HB 1032 was written in December 2025 against 2024 results, so the test that
settles whether the reconstruction is right is to measure it against 2024.
[build_2024_baseline.py](build_2024_baseline.py) does that, and the map comes
out exactly as advertised:

| CD | enacted Harris | enacted Trump | enacted D share | HB 1032 Harris | HB 1032 Trump | HB 1032 D share |
| --- | --- | --- | --- | --- | --- | --- |
| 01 | 161,572 | 160,330 | 50.2% | 139,478 | 178,265 | 43.9% |
| 02 | 107,743 | 187,349 | 36.5% | 128,490 | 184,974 | 41.0% |
| 03 | 107,807 | 208,018 | 34.1% | 112,851 | 176,282 | 39.0% |
| 04 | 115,025 | 212,983 | 35.1% | 137,474 | 202,602 | 40.4% |
| 05 | 150,105 | 212,150 | 41.4% | 143,550 | 212,000 | 40.4% |
| 06 | 107,012 | 212,902 | 33.5% | 117,575 | 179,863 | 39.5% |
| 07 | 189,586 | 77,134 | 71.1% | 138,023 | 203,948 | 40.4% |
| 08 | 103,743 | 222,830 | 31.8% | 126,739 | 195,952 | 39.3% |
| 09 | 121,011 | 226,651 | 34.8% | 119,422 | 186,462 | 39.0% |

**2024 president: enacted 7 R – 2 D, HB 1032 9 R – 0 D.** Nine districts
between 39.0% and 43.9% Harris, against a statewide 40.35%. That is the map
the sponsors described, and the enacted column is Indiana's actual 2024
delegation — Mrvan in the 1st and Carson in the 7th, seven Republicans
everywhere else.

So the same lines give 9 R on 2024 numbers and 9 D on 2026 numbers. Put the
four runs together and the mechanism is plain:

| map | 2024 president | 2026 secretary of state | lean spread |
| --- | --- | --- | --- |
| enacted | **7 R – 2 D** | **5 D – 4 R** | 39.3 / 34.9 |
| HB 1032 | **9 R – 0 D** | **9 D – 0 R** | 4.9 / 5.5 |

![Indiana's nine congressional districts by Democratic two-party vote share, under the enacted map and under the rejected HB 1032, in the 2024 presidential and 2026 secretary of state elections. The enacted map's districts spread across the chart; HB 1032's cluster tightly around the statewide result in both years, all nine on the Republican side in 2024 and all nine on the Democratic side in 2026.](in_2026_hb1032_vs_enacted.svg)

Both blocks plot the same nine seats on the same axis, so the chart carries
the whole argument: the enacted rows stay spread out and keep an Indianapolis
seat at the far right, while HB 1032's rows collapse onto the statewide tick
and cross it together. [chart_two_maps.py](chart_two_maps.py) regenerates it
from the two result files.

Indiana's statewide two-party Democratic share went from 40.35% in 2024 to
54.87% in 2026 — a 14.5-point shift. The uniform swing each district needs to
change hands, measured from 2024:

```
enacted   -21.1  -0.2  +8.6  +13.5  +14.9  +15.2  +15.9  +16.5  +18.2
HB 1032    +6.1  +9.0  +9.6   +9.6   +9.6  +10.5  +10.7  +11.0  +11.0
```

Every HB 1032 seat turns inside a **4.9-point** window, and the actual shift
was 14.5 — half again as large as the furthest threshold. The enacted map
spreads its nine thresholds over **39.3 points**, so the same shift moves part
of the delegation and leaves the rest where it was. Uniform swing is only an
approximation and it shows: it predicts four Democratic seats on the enacted
map where 2026 actually produced five, because the swing was not uniform. For
HB 1032 the margin is wide enough that non-uniformity cannot rescue it — every
district would have to run 3.5 points more Republican than the statewide
movement to hold a single seat.

That is what makes HB 1032 a dummymander rather than a bad map. It did not
misjudge the districts; it drew them correctly for the data in front of it and
left no margin for the state moving. Nine seats resting on a 4.9-point window
of statewide vote share is the gamble, and 2026 is what collecting on it looks
like from the other side.

#### Where these numbers come from

Three sources, and the division of labor matters more than any of them:

- **Certified county totals** from Indiana's own 2024 archive instance,
  `enr.indianavoters.in.gov/archive/2024General`, whose settings carry
  `Certified: "T"`. Its `OffCatC_1019_A.json` holds the presidential race for
  all 92 counties and sums to Trump 1,720,347 / Harris 1,163,603 — the
  official figures, to the vote. Note this is the older county-level
  application: its own "Download Results" button exports **voter statistics
  only**, and there is no 2024 precinct export. The statewide precinct file is
  a 2026 feature of the newer app.
- **Precinct returns** from MIT Election Data + Science Lab's 2024
  precinct-level returns (`doi:10.7910/DVN/NYTPDU`, Indiana file `13731143`),
  which needs no credentials. RDH's block-level 2024 file would be better, but
  its bulk API authenticates with an account password.
- **The three-map weights** already built here.

**A county a map holds whole needs no estimate.** Its certified total goes to
its district untouched — 84 of 92 counties on the enacted map, 85 on HB 1032.
An estimate enters only inside a county a map splits, where precinct shares
give the shape and the certified county total gives the size. Precincts whose
names do not match are not dropped: scaling to the certified total
redistributes their votes across the matched ones in proportion.

The exposure, stated per split county as the share of its own two-party vote
that matched:

| map | split counties | matched |
| --- | --- | --- |
| enacted | 8 | six at 100%, Kosciusko 98.8%, Fountain 92.1%, Cass 85.2% |
| HB 1032 | 7 | six at 100%, Tippecanoe 95.5% |

**Marion — the county HB 1032 cuts four ways, and the one that decides the
result — matches at 100%**, all 621 precincts. MEDSL's 2024 Indiana labels
turn out to be the *2026* precinct names in the counties that matter, not the
2020 VTD names, which is why the join goes to the 2026 layer and the existing
weights can be reused unchanged.

Two counties in the MEDSL file are broken, and it is luck rather than design
that neither is split: **St. Joseph** carries 428 precinct labels for 214
precincts and roughly double the real vote, and **Monroe** carries 26 labels
for 83 precincts and a fraction of it. Scaling to certified county totals
absorbs both, because every map here holds those counties whole. Anyone
reaching for this file for another purpose should know.

**The validation.** `district_2024_pres_national.csv` in the parent project
already carries Indiana's 2024 presidential share per district on the enacted
map, sourced from Dave's Redistricting App — which gets there through RDH and
VEST precinct data, a completely different path from certified county totals
plus MEDSL plus block weights. The two agree to **0.028 of a percentage point
at worst, 0.006 on average**:

| CD | DRA | this build | diff |
| --- | --- | --- | --- |
| 01 | 50.20% | 50.19% | −0.008 |
| 02 | 36.54% | 36.51% | −0.028 |
| 03 | 34.14% | 34.13% | −0.001 |
| 04 | 35.06% | 35.07% | +0.006 |
| 05 | 41.44% | 41.44% | 0.000 |
| 06 | 33.45% | 33.45% | 0.000 |
| 07 | 71.08% | 71.08% | 0.000 |
| 08 | 31.75% | 31.77% | +0.013 |
| 09 | 34.81% | 34.81% | 0.000 |

### The bill knew it would split precincts

HB 1032's SECTION 8 amends IC 3-11-1.5-4, which forbids a precinct from
crossing a congressional district line, to add:

> (b) Notwithstanding subsection (a), for purposes of the 2026 primary and
> general election, a precinct may cross the boundary of a district of the
> House of Representatives of the Congress of the United States. This
> subsection expires November 4, 2026.

The drafters knew the new lines would cut through existing precincts and
waived the rule that forbids it. That is why apportioning votes by population
is the right treatment here and not an approximation of one: **33 of the 5,076
precincts straddle an HB 1032 line, holding 52,495 people.** The enacted maps
need no apportionment at all — not one 2026 precinct straddles a 2024 line —
so Indiana is the one state in this project where the only split precincts are
hypothetical ones.

### What the rollup proves on its own

`aggregate_in_districts.py` also validates the whole chain, independently of
any counterfactual. Run on the US House contest instead of Secretary of
State, it routes each precinct to a district using 2020 census blocks and the
119th Congress file, knowing nothing about which race that precinct voted in.
The state separately publishes each US House race, and a House race *is* a
district. If the two agree, then the results file, the precinct geography and
the block assignment are all consistent. They agree **exactly, in all nine
districts, on both candidates**:

| CD | Dem | Rep | Dem share |
| --- | --- | --- | --- |
| 01 | 127,573 | 73,823 | 63.3% |
| 02 | 84,973 | 93,698 | 47.6% |
| 03 | 90,248 | 109,724 | 45.1% |
| 04 | 97,142 | 115,014 | 45.8% |
| 05 | 134,448 | 125,870 | 51.6% |
| 06 | 90,542 | 111,104 | 44.9% |
| 07 | 159,211 | 42,208 | 79.0% |
| 08 | 94,979 | 117,555 | 44.7% |
| 09 | 97,845 | 121,402 | 44.6% |

This is the Denton County check from the Texas work, run statewide: a feed
pushed through the crosswalk reproducing the official district totals to the
vote. Note that this is the *validation*, not the counterfactual — the House
races cannot be reaggregated onto a different map, because the ballots differ
district to district. That is what the Secretary of State race is for.

Two things to know before reusing it:

- **Every one of Indiana's 204,568 census blocks landed inside a 2026
  precinct**, and the placed population sums to 6,785,528 — the state's 2020
  census count exactly. The spatial join has no residual.
- **45 precincts hold no 2020 population** — vote-center and mail-only
  precincts — so population cannot divide them and they carry no old-map or
  proposed-map row. They hold **6 US House votes between them, 0.0003% of the
  state**. The new map is unaffected, because it uses the state's own
  precinct-level district field rather than an apportionment.

The 15,306 Indiana rows are merged into the project's shared
`precinct_district_weights.csv`, which now holds 133,466 rows across nine
states. Indiana is the only state there with a third `map` value, `proposed`;
`counterfactual.py` compares a replaced map with its replacement and skips any
other map value, so the eight existing states load byte-identically.

## Coverage

*This section, and everything after it, is the county-by-county fallback
survey. The statewide export above is the route; these numbers measure the
backup.*

- **76 of 92 counties have an identified results source, covering 4,745 of
  5,121 precincts (93%)**
- 12 `verified`, 22 `verified-pattern`, 37 `partial`, 21 `not verified`
- 376 precincts in 16 counties still unresolved, none larger than 40

**558 precincts of 2026 general results are already on the web, per precinct,
and every one of these was fetched and read to confirm it:**

| County | Precincts | Artifact |
| --- | --- | --- |
| Monroe | 83 | **ArcGIS FeatureServer** — 5,460 rows, precinct x contest x choice, absentee/early/election-day split out, no parsing needed |
| Delaware | 78 | `delawarecountyelectionday.com`, one `Delaware_PrecSumm_<NN>.htm` per precinct |
| Howard | 78 | `unofficial-precinct-summary-G26.pdf` |
| Kosciusko | 69 | eGov document `id=4300`, `INKOSG26`, 242 pages, 65 of 65 precincts |
| Warrick | 53 | public Google Drive folder, one PDF per precinct, named for the precinct |
| Hancock | 50 | `DocumentCenter/View/3533/precinct` — a different vendor's layout, joins 47/47 |
| Huntington | 37 | `huntington.in.us/election_results/2026General/`, live app, 36 named precincts |
| Jasper | 29 | `2026-general-election-precinct-by-precinct-report` (PDF), `INJASG26` |
| Noble | 29 | EMS report rendered inline as HTML on its `in.gov` county page |
| Wells | 22 | `Precinct-Summary-Report-2.pdf`, `INWELG26`, 78 pages — **a scan, needs OCR** |
| Fulton | 18 | `2026-Unofficial-General-Election-Precinct-Results` (PDF) |
| Switzerland | 12 | `Precinct Results-11-4-2026 ….xlsx` — the only spreadsheet, and **15 reporting units over 12 precincts** |

A further 1,056 precincts in 16 counties are `verified-pattern` — the county has
posted the 2026 *primary* by precinct, or published the per-precinct files for a
prior general at a path that still exists. Largest: Allen (278), Vanderburgh
(139), Porter (124), Elkhart (117), LaPorte (92), Clark (74), Wayne (59),
Morgan (46).

Largest still unresolved: Lawrence (40), Shelby (40), Clinton (39),
Putnam (31), Jennings (22), Orange (22), Sullivan (20). The long tail is now
genuinely small — the median unresolved county has 19 precincts.

Two of them are closed questions rather than open ones. **Orange** has no
website at all: `orangecounty.in.gov` redirects to a datapitstop contact card
with a login and no documents, so its 22 precincts have to come from the clerk
directly or from the Election Division after certification. **Bartholomew**
does publish, but only by vote center.

Bartholomew was opened in a browser and genuinely has nothing posted, which is
recorded in its tracker row so the next pass does not re-spend the time. **An
earlier pass said the same of Monroe and was wrong** — see below.

Two of those are vote-center counties (Bartholomew, and Clark in part), where
per-precinct reporting may not exist at all rather than merely not be posted.
Huntington shows it *can* exist in a vote-center county, so this is a question
to settle per county, not an assumption.

### A county can publish results and have no results page

Monroe is the correction worth reading before trusting any "nothing posted"
verdict in this file, including the ones still in it.

Three passes recorded Monroe as unresolved, and the last of them opened the
county's election board page in a real browser and confirmed that the word
"result" does not appear on it anywhere. All of that was accurate. The
conclusion drawn from it — that Monroe had published nothing — was wrong.
Monroe publishes **more** than any other county in the state: a live ArcGIS
dashboard over a FeatureServer carrying 5,460 rows of precinct x contest x
choice, with absentee, early and election-day votes separated and each
carrying its own overvotes and undervotes. It is simply not on the county
website, and nothing on the county website links to it.

Finding it took the item API rather than the page graph:

    /sharing/rest/content/items/<experience-id>/data   -> two dashboard ids
    /sharing/rest/content/items/<dashboard-id>/data    -> one web map id
    /sharing/rest/content/items/<webmap-id>/data       -> the FeatureServer

Searching ArcGIS Online for the other 91 counties turned up nothing, so Monroe
appears to be alone in this. The lesson is not "check ArcGIS" though — it is
that **absence of a results page is not absence of results**, and a county that
hands its election data to its GIS department will look identical to a county
that has posted nothing at all.

### Results printed into a page, not linked from it

Bartholomew cost three passes and a wrong entry in this file. Its 2026 general
results sit on `clerk.html`, behind a tab, as an EMS HTML export pasted into
the page body — no PDF, no document link, no "Election Results" anchor, and
nothing on the homepage. There was nothing for a link-following crawler to
follow, so every crawler here reported the county as having no results page,
correctly and uselessly.

`scan_inline.py` ignores links and reads the text, looking for what a results
table says and a navigation page never does: the EMS report headers, the
`IN<CCC>G26` code, the statistics block, and the vote-center roll-call. It
grades what it finds, because the useful distinction is not results/no results
but which kind — `precinct`, `summary`, or `votecenter`.

Run against the sixteen counties still open it returned **nothing on all
fifteen with a host**, which is worth something precisely because the same
tool grades Bartholomew `votecenter` correctly. The negative is a finding, not
a tool failure.

### Ask the archive what the path looks like

Every other pass asks a county what it is publishing now. `mine_wayback.py`
asks the Internet Archive what it has published before, through the CDX API:

    http://web.archive.org/cdx/search/cdx?url=<host>/*&output=json
        &collapse=urlkey&filter=urlkey:.*(precinct|result|canvass).*

That answers a more durable question — when this county posts precinct
results, what does the path look like? — and separates two states a live crawl
cannot tell apart: a county that has **never** published precinct results, and
one that publishes them every cycle and has not got to this one yet. The first
is a dead end; the second is a URL to re-check after the canvass.

Six of the twenty remaining counties had a usable pattern:

| County | What the archive holds | Reading |
| --- | --- | --- |
| Brown | `Portals/0/forms/clerk/<year> General Official Results by Precincts.pdf`, 2008–2018 | the strongest pattern left; a DotNetNuke path no other county here uses |
| Morgan | `wp-content/uploads/2020/12/G20-Precinct-Summary-FINAL.pdf` | expect `G26-…`; note the **December** directory — the 2020 final went up a month late |
| Knox | `…/precinct-summary-report-november-16-2022.pdf` | the right half of the EMS pair, dated the **statutory canvass deadline** — re-checking before noon Nov 16 is wasted effort |
| Franklin | `2024-Results-for-upload.pdf`, back to `2006PRIMARYPRECINCT.pdf` | publishes every cycle but renames it every cycle, so the 2026 file must be found, not guessed |

Archive coverage of small county sites is thin, so a county with no hits has
not been shown to lack a pattern — only to lack one the crawler saw. The CSV
says which.

### in.gov has a search index, and it cannot see this election

Every in.gov county subsite's search box is a thin client over one shared Solr
core, which the page's own JavaScript gives away:

    https://explore.in.gov/solr/locals/select
        ?q=<terms>&q.op=AND&df=content&fq=type:application

`df=content` means it searches the **extracted text of the documents**, not
just their titles, across 43,300 indexed files from every county, city and town
on the platform at once. It is the best discovery tool in this survey.

It also cannot answer the question this survey is about. **The newest document
in the index is dated October 28, 2026** — six days before the election. So the
index is the right way to learn *where* a county puts things and the wrong way
to conclude that a county has posted nothing.

What it was worth: in.gov hosts some counties' **clerks** as separate subsites
under slugs no convention predicts, and that is where the results are.

| County | County site | Where the results are |
| --- | --- | --- |
| Clark | `clarkcounty.in.gov` — no results | `in.gov/counties/clarkcountyclerkofcourts/` |
| Gibson | `gibsoncounty-in.gov` | also `in.gov/counties/gibsoncountyclerk/` |
| Jennings | `jenningscounty-in.gov` | `in.gov/counties/jennings-courts/` |

Three passes had missed Clark — 74 precincts, the largest county outstanding at
the time — because every hostname rule points at `clarkcounty.in.gov`, which
genuinely has no results page. There are only twenty county subsites and
<https://www.in.gov/counties/> lists them all, so this is worth checking once
rather than guessing.

Clark is also a reminder that a stable path is not guaranteed: its files are
dotCMS assets at `/dA/<random hash>/<name>.pdf`, so the 2026 general's URL
cannot be derived from the 2024 one and has to be read off the page.

### Ask the CMS, do not crawl it

A breadth-first crawl reaches a document only if some page links to it, and on
these sites many do not: the file is uploaded and then linked from one news
post that has already scrolled off, or from a document center that paginates
behind JavaScript. Two full crawls missed Kosciusko's precinct file for exactly
that reason, and it appeared the moment the eGov document center was asked to
list everything it holds.

`probe_platforms.py` skips the page graph and queries the platform instead:

| Platform | Endpoint |
| --- | --- |
| WordPress | `/wp-json/wp/v2/media?search=…` — the uploads table itself |
| WordPress | `/?s=…` where the REST API is switched off |
| eGov | `/egov/apps/document/center.egov?view=all` |
| CivicPlus | `/DocumentCenter/Home/Search?searchText=…` |

That found Fayette's results file, and the same `view=all` trick had already
found Kosciusko's. It is cheaper than a crawl and it does not depend on the
county's navigation being sane.

### Finding the county at all

The third pass was mostly about hostnames, not elections. The counties that
survived two crawls were not the ones that publish nothing; they were the ones
whose obvious hostname is wrong — and it is wrong in four ways that all answer
HTTP 200, so a crawler cannot tell them from a county site with no election
page. `resolve_hosts.py` classifies rather than just reaching, and found a live
host for **35 of the 36**:

| Failure | Looks like | Actually |
| --- | --- | --- |
| **parked** | `kosciuskocounty.com`, `hancockcounty.org`, `monroecounty.org` — 200 OK | 114 bytes of JavaScript redirecting to `/lander`, a domain-parking page |
| **lapsed** | `wellscounty.us` — 200 OK | redirects off-domain to a gambling site; the county is at `wellscounty.org` |
| **shell** | `gov.<county>.in.datapitstop.us` — 200 OK, says "County Government" | an 8 KB directory stub listing only Auditor/Treasurer/Council. Useful anyway: **it names the county's real website** |
| **wrong state** | `bartholomewcounty.org`, `knoxcounty.org` — 200 OK, a real county site | Bartholomew County **Georgia** and Knox County **Tennessee**. See the false leads below; this one is the dangerous failure, because the page it returns is a genuine election page for the wrong place |

Hostname conventions that actually occur, none predictable from the others:
`<slug>county.in.gov`, `in.gov/counties/<slug>/`, `co.<slug>.in.us`,
`<slug>county.org`, `<slug>county.gov` (Warrick), `<slug>county-in.gov` with a
hyphen (Gibson, Brown), `<slug>.in.gov` (Starke, Kosciusko), `<slug>.org`
(Daviess), `<slug>gov.com` (Tipton), and the datapitstop alias
`<slug>county<N>.us` where **N is the county's position in the alphabetical
list of Indiana's 92 counties** — Orange is the 59th, hence
`orangecounty59.us`.

## The join that looks right and is not

Nearly every Indiana county runs the same EMS. Its precinct report prints

    Precinct ID: 003
    Precinct Name: Carpenter East

and the crosswalk built from the state geography has `p26county = 00030`.
Multiply the printed ID by ten, zero-pad to five, and in Jasper County that
matches **29 of 29** precincts. It looks like the join rule.

It is not. Crosswalk `00030` is GILLAM. Carpenter East is `00210`. The county's
EMS numbers its precincts 1..N in its own current alphabetical order, while the
state allotted its codes earlier, in a different order, in steps of ten. Two
sequences, same length, same stride — so the arithmetic lands on a real
precinct every time and silently attributes the votes to the wrong polygons. On
Jasper it puts 27 of 29 precincts in the wrong place; on Noble, all 29.

**Join on the precinct name**, uppercased, punctuation stripped, with standalone
one- and two-digit numbers zero-padded to two (`Keener 1` = `KEENER 01`). That
is 29/29 and bijective on Jasper, and 29/29 on Noble once two precincts the
county prefixes with their city (`Kendallville-Allen 23` for `ALLEN 23`) are
resolved on an unambiguous suffix. `validate_join.py` does this, reports the
affix cases separately rather than folding them into the exact count, and exits
non-zero if anything is unmatched in either direction:

    ./validate_join.py jasper.pdf --county Jasper

Validated on seven counties now, 334 printed precincts, every one placed:

| County | Printed | Placed | `int(ID)*10` would "match" | …of which land right |
| --- | --- | --- | --- | --- |
| Jasper | 29 | 29 exact | 29/29 | **2** |
| Noble | 29 | 27 exact + 2 affix | 29/29 | **0** |
| Kosciusko | 65 | 64 exact + 1 affix | 65/65 | **36** |
| Warrick | 53 | 53 exact (on *filenames*) | n/a | n/a |
| Switzerland | 15 | 9 exact + 6 folded into 3 | 12/15 | **4** |
| Monroe | 103 | 78 exact + 25 folded into 8, 1 not a place | 83/103 | **0** |
| Hancock | 47 | 43 exact + 4 after spelling out compass points | 47/47 | **0** |

Kosciusko is the clearest statement of the trap: the arithmetic matches every
single code and puts 29 precincts in the wrong place.

### The join is not always one-to-one

Switzerland County reports **below** the state's resolution. It splits three
precincts along a town line and reports each half separately:

| The county reports | The geography has |
| --- | --- |
| `JEFFERSON 1 - VEVAY` + `JEFFERSON 1 - OUTSIDE` | `JEFFERSON 01` |
| `JEFFERSON 2 - VEVAY` + `JEFFERSON 2 - OUTSIDE` | `JEFFERSON 02` |
| `POSEY 1 - PATRIOT` + `POSEY 1 - OUTSIDE` | `POSEY 01` |

Fifteen reporting units over twelve precincts, and the halves **must be
summed**. This is the quietest failure in the whole survey: a matcher that
assumes a bijection pairs `JEFFERSON 01` with whichever half it reaches first
and discards the other, so the county still "joins cleanly" while a third of
three precincts' votes vanish. Nothing in the output says so.

Switzerland has twelve precincts, so it is easy to dismiss. **Monroe is the
same shape at eight times the size**: 103 reporting units over 83 precincts,
with `Bean Blossom 1` in three parts and `Richland 1` in five. It is the
largest county in the unresolved set, and the splits carry a real share of its
vote.

### Some reporting units are not places

Monroe also reports **`Bloom Federal 20`: zero registered voters, 241 ballots
cast.** That is the federal-races-only ballot that overseas and military voters
receive. It belongs to no polygon, and it sits one character away from
`Bloomington 20`, which is a real precinct. A harvest has to decide what to do
with those 241 ballots rather than drop them silently or, worse, add them to
Bloomington 20.

This is the same species as North Carolina's county-level `EARLY VOTING` and
`ABSENTEE BY MAIL` rows, which hold 31.2% of that state's vote. Indiana's
version is small so far, but it is the kind of thing that is only small until
it is not. `validate_join.py` names these rather than counting them as misses:

    NOT A PLACE, votes cannot be placed: 8 'Bloom Federal 20'

The fix is to group candidates before resolving any of them, rather than
resolving each report row on its own — resolve row by row and the city-affix
rule claims `JEFFERSON 01` for the `- OUTSIDE` half and strands `- VEVAY`.
`validate_join.py` now groups first, folds a many-to-one group explicitly, and
prints each fold:

    SPLIT, must be summed: 'JEFFERSON 01' <- 'JEFFERSON 1 - OUTSIDE' + 'JEFFERSON 1 - VEVAY'

### Compass points get abbreviated

Hancock's geography says `G-03 NORTHEAST`, `G-04 CENTRAL`, `M-01 SOUTHEAST`;
its report says `G-03 NE`, `G-04 C`, `M-01 SE`. `norm()` now spells compass
abbreviations out rather than shortening the other side, which keeps both
spellings on one form without inventing a fuzzy match.

That is safe here, and checked rather than assumed: across all 5,121 Indiana
precincts, 58 names carry an abbreviation and 249 the spelled-out word, and
expanding every one of them produces **no duplicate within any county**. With
that in place Hancock joins 47 of 47.

Two further refinements Kosciusko forced, both in `validate_join.py`:

- **The city affix goes on either side.** Noble writes `Kendallville-Allen 23`
  for `ALLEN 23`; Kosciusko writes `Plain 05 City Of Warsaw` for `PLAIN 05`.
  The fallback now tries prefix and suffix, still one precinct at a time and
  still skipped whenever two geography rows could absorb the same report row.
- **`(NV)` means no registered voters.** The EMS omits such a precinct rather
  than printing a page of zeros, so it is a precinct with no votes, not a
  precinct the join failed to find. Kosciusko has three, which is most of why
  its geography holds 69 precincts and its report 65. They are now listed
  apart and do not fail the run; the fourth, `PRAIRIE 02 - WARSAW`, is a
  genuine gap and still does.

## Traps worth writing down

**1. "Election Summary Report" and "Precinct Summary Report" are different
documents.** The first is countywide, the second is per precinct, and the EMS
gives both the same three header lines — `<County> County, Indiana`,
`2026 General Election`, `IN<CCC>G26`. A crawler keying on the election name
grabs the wrong one about half the time. **Five counties so far have posted only
the countywide summary** — LaPorte, Hendricks, Marshall, Tipton and LaGrange —
which is why they are `partial` and not `verified` despite having a live 2026
general results file. `validate_join.py` refuses a summary report by name rather
than returning zero precincts.

LaGrange is the trap at its worst. Its document center lists **two** entries,
both labeled `November 3rd 2026 Election Results`, ids 2284 and 2285 — which
looks exactly like the summary/precinct pair every other county posts. Both ids
return byte-identical 321,149-byte files, and it is the summary. Kosciusko is
the same shape with a happy ending: `id=4299` is "2026 General Election Summary
Results" and `id=4300` is "2026 General Election Results by Precinct". The
labels differ by one word and the ids by one digit.

**2. The state feed's version suffix is a letter, not a timestamp.** Filenames
are `<name>_<VersionType>.json` — currently `statewideTurnout_A.json`. The
obvious candidate, `VersionCode` (`20261105_163044`), 404s on everything.

**3. 26 of 92 counties had filed nothing to the state turnout feed two days
after the election** — all zeros, not absent rows, so a naive read scores them
as zero-turnout counties. Marion, Lake, Porter, Tippecanoe, Vanderburgh,
Elkhart, Monroe, Vigo, LaPorte, Howard, Clark and Floyd are among them, so the
feed's statewide total (1,027,513 ballots) is missing the two largest counties
in the state. `reports_turnout` flags these, and they get `rank_by_rv = 0` rather
than a fabricated rank.

**4. The host conventions fail on exactly the counties that matter.** Five of
the biggest gaps were not missing data but a wrong hostname:

| County | Convention says | Actually |
| --- | --- | --- |
| LaPorte | `laportecounty.in.gov` (auth gate) | `laporteco.in.gov` |
| Delaware | `co.delaware.in.us` (403) | `delawarecountyelectionday.com` on election night |
| Elkhart | `elkhartcounty.com` (403) | `clerk.elkhartcounty.com`, also 403 — browser only |
| Huntington | a county domain | the **city** site, `huntington.in.us` |
| Vanderburgh | `vanderburghgov.org` (lapsed) | `evansvillegov.org/county` |

Allen, Delaware and Elkhart 403 every scripted client, document paths included,
with or without full browser headers; they were resolved in a real browser.

**5. Five counties publish their results as photocopies.** Hendricks and
Marshall post Toshiba e-STUDIO scans; Wells a Ricoh MP C3004 scan; Tipton a PFU
ScanSnap iX500 scan; LaGrange another. `pdftotext` returns 5 to 78 bytes from
files of 300 KB to 2 MB, so the failure looks like an empty document rather than
an image. Check `pdfinfo` for a copier in the `Creator` field and render a page
to grade it honestly. **Wells is the one that hurts**: it is the *right* report
— `Precinct Summary Report / INWELG26`, 78 pages, 22 of 22 precincts — and
unusable without OCR. Append `&dt=f` to an eGov `center.egov?view=item&id=N` URL
to get the file rather than the viewer.

**6. A county document center will lie to a status-code probe.** CivicPlus
answers `200 OK` with an HTML error page for `/DocumentCenter/View/<n>` ids that
hold nothing, so sweeping a numeric range reports dozens of hits that are all
the same page. Check `Content-Type`, not the status. The eGov equivalent is more
helpful than harmful: `center.egov?view=all` lists every document a county
holds, which is the fastest way into an eGov site and is how Kosciusko's
precinct file turned up after two crawls had missed it.

**7. Google Drive hides the tail of a folder.** Warrick publishes its 53
precinct PDFs in a public Drive folder. The folder page is virtualized and stops
at 50 rows, so Owen, Pigeon and Skelton simply are not there — and nothing says
so. `drive.google.com/embeddedfolderview?id=<folder>` returns all 53 as plain
HTML with no JavaScript. Fetch a file with
`drive.google.com/uc?export=download&id=<id>`; its `Content-Disposition` carries
the precinct name, which for Warrick *is* the join key.

**False leads worth recording so nobody re-finds them:**

- Searching for Monroe County's clerk returns `mococlerk.com`, which is Monroe
  County **Illinois** — consolidated elections, a 618 area code,
  `monroecountyil.gov`. The same decoy has a second face:
  `platinumelectionresults.com/history/raceprecincts/...` serves precinct-level
  results for "Monroe County" that are Illinois too, with Regional
  Superintendent of Schools races and Consolidated elections on the ballot.
  Indiana's Monroe County is still unresolved.
- Pulaski County's crawl hit was `elections.virginia.gov` — Pulaski County
  **Virginia**. Cross-state county-name collisions are the single most common
  false positive in this survey, and the generic hostname almost always went
  to the bigger county in some other state: `knoxcounty.org` is Knox County
  **Tennessee** (Indiana's is `knoxcounty.in.gov`), and guessing
  `pulaskigov.com` or `carroll.org` lands nowhere useful. `resolve_hosts.py`
  therefore refuses a host unless something ties it to Indiana — the hostname
  is Indiana-only by construction (`in.gov`, `.in.us`, `-in.gov`,
  `<name><N>.us`) or the page says "Indiana" — and prefers the
  Indiana-by-construction host even over a larger generic one. That last rule
  is not pedantry: `parkecounty.org` passes the Indiana check and is the
  county's **covered-bridge tourism site**, not its government.

  Applied to the counties still open on November 6, the check rejected six
  hosts outright — and two of them were hosts the earlier passes had been
  crawling all along, recorded in `county_sites.csv` as the county's site:

  | Recorded as | Actually | Indiana's is |
  | --- | --- | --- |
  | Bartholomew — `bartholomewcounty.org` | Bartholomew County **Georgia** | `bartholomew.in.gov` |
  | Pulaski — `pulaskicounty.org` | Pulaski County **Virginia** | no site of its own found |
  | Knox — `knoxcounty.org` | Knox County **Tennessee** | `knoxcounty.in.gov` |
  | Pulaski — `pulaskigov.com` | Pulaski County **Kentucky** | — |

  So two of the "no results page found" verdicts from the first two passes were
  never about Indiana at all. Worth assuming the same wherever a county-name
  survey comes up empty.
- Orange County's "General Summary" at `gov.orangecounty59.us/cgi.exe?
  CALL_PROGRAM=LOGREPORTS&SHOWREPORT=GENERAL.HTML` is a **web-server log
  analyzer** — Analog and Report Magic — reporting page hits, not votes. It
  scores well on every keyword a results crawler looks for.

## Every county must produce precinct results, by law

This is the most useful thing in this file, and it was found in the statute
rather than on a county website.

**IC 3-12-4-10(a)** sets the contents of the certified statement the circuit
court clerk prepares for the county canvass:

> The statement prepared under section 9 of this chapter must contain: (1) the
> name of each candidate; (2) the elected offices; (3) the total number of
> votes received by each candidate; **(4) the total number of votes received
> by each candidate and cast for and against each public question in each
> precinct**; and (5) the total number of votes cast at the election.

Precinct results are therefore not something some Indiana counties happen to
publish. **Every county must produce them**, and must hand a copy to any
candidate who asks for no more than $0.25 per page (subsection (b)).

That matters most for the vote-center counties. Roughly two-thirds of Indiana
now runs vote centers, and Bartholomew reporting all 15 of its centers as
"Reported" beside a single countywide summary reads like evidence that its
precinct data does not exist. It does exist, or will by the canvass. What
Bartholomew has made is a publishing choice.

So the counties still open in this file are **not a discovery problem**. After
noon November 16 every one of them holds a precinct-level statement as a
matter of law. The last mile is a records request to sixteen clerks, not a
better crawler — and the counterfactual this survey feeds is achievable for
all 92 counties, not only the ones with tidy websites.

Source note: this is Justia's mirror of the 2025 Indiana Code, read in a
browser because `iga.in.gov` serves its statutes through a JavaScript
application and both Justia and FindLaw block scripted clients. The section
was last amended by P.L.98-2004, so it is long-standing. Re-read it on
iga.in.gov before quoting it in print.

## What to expect after November 16

Noon November 16 is when certified precinct files start appearing. Marion County
states it outright: "Certified 2026 General Election Results by Precinct,"
downloadable after noon 11/16/2026. Then noon November 24, the Election Division
tabulates and the Secretary of State certifies.

Three joining headaches to plan for:

- **Vote centers.** Allen, Tippecanoe, Elkhart, Rush and others run vote-center
  plans, so returns may be keyed to the center a ballot was cast at rather than
  the voter's home precinct. The state layer has no vote-center geography to
  join to. Not fatal on its own, though: Huntington runs six vote centers and
  still reports all 36 precincts separately, so check the county's actual report
  before writing one off.
- **Countywide batches.** Statewide absentee share is 45.6% of ballots cast
  among reporting counties, and some counties report absentee and early votes in
  county-level rows no precinct can hold. `absentee_pct` per county is the
  advance warning. This is the same failure mode that puts 31.2% of North
  Carolina's statewide vote in non-precinct rows.
- **An OCR backlog.** Five counties publish results as photocopier scans, and
  the number will grow as the small counties post. Wells is already the awkward
  case: the correct per-precinct report, 22 of 22 precincts, with no text layer.
  Budget an OCR step in the harvest rather than treating a scan as a missing
  file — `validate_join.py` names the county and the scanner when it refuses
  one, so the backlog is at least visible.
