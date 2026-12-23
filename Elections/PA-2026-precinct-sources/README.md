# Pennsylvania 2026 general — precinct-level sources

Shapiro v. Garrity, November 3, 2026. Surveyed November 11, 2026.

## The short answer

**Pennsylvania publishes no precinct-level results at the state level, and did
not in any past cycle either.** Precinct returns in Pennsylvania are a county
product, and the 67 counties do not share a system.

`electionreturns.pa.gov` stops at the county. The county breakdown page —

    https://www.electionreturns.pa.gov/general/countybreakdownresults
        ?countyName=ALLEGHENY&officeId=3&districtId=1&ElectionID=117
        &ElectionType=G&IsActive=1&isRetention=0

— gives one county's totals with a split by vote method, and nothing below it.
The Report Center (`/ReportCenter/Reports`) offers exactly three report types:
**County**, **Districts**, **Statewide**. There is no precinct option for 2026
and none for any prior election in its list.

So the question is per-county. `pa_2026_precinct_sources.csv` is the answer
for all 67, assembled by the crawl and the probes described below.

## What this folder fetches today

> **December 1: Forest moved to its official precinct report.** The
> unofficial file it was read from had a TOTAL column only and stopped
> serving on 11/24. The official report is an image-only scan, now
> transcribed by eye (`transcriptions/Forest.csv`) for all three contests on
> it. It equals the state in every candidate and method, and every precinct
> total is the same as before, so the counts below do not change; Forest
> gains its Election Day / mail / provisional split. See *What the December
> 1 pass changed*.
>
> **November 26 build: 63 counties, 8,846 precincts, 4,912,717 governor
> votes — 97.9% of the state's 5,020,411** (state figures fetched 11/26 4:16
> PM). 50 of the 63 reconcile to the vote. Venango joined after a reader fix
> for its new "Undated Ballots" column, and Warren from a by-eye
> transcription of its official precinct scan; both match the state in every
> method and join their boundaries 44 of 44 and 33 of 33. Luzerne's results
> system now ships a precinct map with the 2026 names, which joins all 186.
> See *What the November 26 pass changed* under *The other 7 counties*.
>
> **November 24 (post-certification) build: 61 counties, 8,769 precincts,
> 4,879,426 governor votes — 97.2% of the state's 5,019,125** (state figures
> fetched 11/24 9:19 AM). 47 of the 61 reconcile to the vote. Cameron joined,
> from its official per-precinct report. Blair, Carbon, Centre, Potter and
> Schuylkill moved to their OFFICIAL per-precinct files, and all five now
> reconcile exactly. See *What the November 24 pass changed* under *The other
> 7 counties*. The figures below are from November 14 and are kept as a
> record.

**60 counties, 8,759 precincts, 4,872,083 governor votes** — 97.2% of the
statewide vote, as of the November 14 build. That count is Shapiro + Garrity
+ Krawchuk, the same three the state reports, so it is directly comparable to
the 5,012,874 statewide; the 6,726 scattered write-ins we also hold are kept
out of it. Forty-four of the 60 reconcile to the state's own county totals.
The other sixteen are flagged in the table and in the inventory: Adams posted
a partial file; Bedford, Berks, Butler, Clinton, Fayette, Fulton, Jefferson,
Lebanon, McKean, Mifflin, Northumberland and Schuylkill post a precinct file
the canvass has moved past; and Elk, York and Somerset run *ahead* of the
state's county figure (see the caveats for both directions).

Somerset is the clearest case of that second kind and worth a sentence,
because it looks like a regression and is not. It reconciled exactly this
morning against an unofficial file, and is now **+33** against the state — 30
provisionals and 3 late mail — because the county has posted its **OFFICIAL**
134-page report and the state is still on an earlier snapshot. A county that
moves ahead of the state has given you better data, not worse.

**That list is mostly a clock, not a defect.** The state is certifying, and
between the 11/12 and 11/13 builds it added 16,110 votes statewide without a
single county file here changing — which on its own pushed nine more counties
into the "off" column. Re-polling every fetcher pulled twelve counties' fresh
files and closed most of it: Beaver, Washington and Westmoreland went to
exact, and York from +1,340 to +2. The gap that remains is the state moving
ahead of counties that have not re-posted yet, and each one closes when they
do. This is the expected shape of the fortnight after an election and the
reason every figure here carries a date.

**Poll everything, not just what looks wrong.** The 11/13 pass was started to
re-poll six counties that had drifted; the drift turned out to be general,
and the counties that had *not* been flagged — Allegheny, Crawford, Fayette,
Pike, Carbon, Clinton, Lawrence, Mercer, Bucks, Northampton, Montgomery,
Philadelphia — were the ones sitting on new files. Twelve of them, 0
mismatches on re-parse.

These figures move. Counties are still canvassing and several sessions are
still adding counties, so the headline is a reading with a date on it; the
numbers on the coverage map are computed from the pipeline's own output at
build time and are the ones to trust.

`state_counties.py` is what settles that, in one command: the Department of
State publishes every county's governor total, split by vote method, through a
single call, so `python3 state_counties.py --check` holds all 55 against it at
once and prints which match. The canvass keeps moving, so this is a reading
with a date on it rather than a fact, and the cached figures carry the time
they were fetched.

| County | System | precincts | governor votes | split | geometry |
|---|---|---|---|---|---|
| Allegheny | Clarity | 1,327 | 518,348 | eday/mail/prov | yes |
| Philadelphia | ASP.NET county export | 1,703 | 492,048 | eday/mail/prov | yes |
| Montgomery | **county GIS open data** | 428 | 390,197 | **eday/mail** | yes |
| Bucks | Live Voter Turnout | 304 | 304,046 | **none** | 302/304 |
| Chester † | Live Voter Turnout | 230 | 244,974 | **none** | yes |
| Delaware † | Clarity | 383 | 235,989 | eday/mail/prov | yes |
| Lancaster | **Enhanced Voting JSON API** | 241 | 216,492 | eday/mail/prov | yes |
| York † | Clarity | 162 | 181,088 | eday/mail/prov | 160/162 |
| Westmoreland | Clarity | 306 | 143,540 | eday/mail/prov | yes |
| Berks | **Esri feature layer** | 202 | 143,007 | **eday/mail** | yes |
| Lehigh | Live Voter Turnout | 158 | 136,946 | **none** | yes |
| Northampton † | Live Voter Turnout | 155 | 127,363 | **none** | yes |
| Dauphin | **county's own app (HTML)** | 158 | 115,468 | eday/mail/prov | yes |
| Cumberland | Electionware PDF | 118 | 115,181 | eday/mail/prov | yes |
| Luzerne | Clarity | 186 | 111,901 | eday/mail/prov | yes |
| Erie | Clarity | 149 | 95,384 | eday/mail/prov | yes |
| Lackawanna | Electionware PDF | 163 | 86,808 | eday/mail/prov | yes |
| Butler † | Electionware PDF **x96** | 95 | 85,549 | eday/mail/prov | yes |
| Washington | Clarity | 156 | 82,270 | eday/mail/prov | — |
| Beaver | Clarity | 129 | 64,889 | eday/mail/prov | yes |
| Monroe | **county's own app (HTML)** | 55 | 61,205 | **none** | yes |
| Franklin | Electionware PDF | 73 | 57,525 | eday/mail/prov | yes |
| Centre † | Electionware PDF | 87 | 56,771 | eday/mail/prov | yes |
| Lebanon | Electionware PDF | 60 | 51,056 | eday/mail/prov | yes |
| Cambria | Clarity | 125 | 48,527 | eday/mail/prov | yes |
| Schuylkill | Electionware PDF | 125 | 48,004 | eday/mail/prov | 123/125 |
| Blair | Electionware PDF | 93 | 44,052 | eday/mail/prov | 89/93 |
| Mercer | Electionware PDF | 90 | 38,771 | eday/mail/prov | 87/90 |
| Fayette | Clarity | 66 | 38,589 | eday/mail/prov | yes |
| Lawrence | Electionware PDF | 74 | 31,247 | eday/mail/prov | yes |
| Crawford | Clarity | 61 | 28,824 | eday/mail/prov | yes |
| Northumberland † | Electionware PDF | 74 | 28,154 | eday/mail/prov | yes |
| Indiana | Electionware PDF | 69 | 27,970 | eday/mail/prov | yes |
| Clearfield | Electionware PDF | 63 | 26,989 | eday/mail/prov | yes |
| Somerset | Electionware PDF | 67 | 26,875 | eday/mail/prov | 65/67 |
| Carbon | Dominion SOVC **cross-tab** PDF | 51 | 24,507 | **none** | 49/51 |
| Pike | Clarity | 17 | 24,274 | eday/mail/prov | yes |
| Wayne | Dominion SOVC PDF | 35 | 21,557 | eday/mail/prov | yes |
| Bedford | **Dominion 'by Portion' in an Esri layer** | 40 | 18,873 | eday/mail/prov | yes |
| Perry | Dominion SOVC PDF | 31 | 17,984 | eday/mail/prov | yes |
| Huntingdon | Electionware PDF | 58 | 15,994 | eday/mail/prov | yes |
| Susquehanna | Clarity | 41 | 15,304 | eday/mail/prov | yes |
| Jefferson | **Dominion SOVC cross-tab, by counting group** | 38 | 15,090 | eday/mail/prov | yes |
| Tioga | Electionware PDF | 41 | 14,770 | eday/mail/prov | yes |
| Mifflin † | Electionware PDF | 26 | 14,324 | eday/mail/prov | — |
| Union | **Hart PDFs, one per precinct** **x26** | 26 | 14,296 | **none** | yes |
| Snyder | Electionware PDF | 25 | 13,582 | **none** | yes |
| Clinton | Electionware PDF **x33** | 33 | 12,692 | eday/mail/prov | yes |
| McKean † | Electionware PDF | 42 | 12,460 | eday/mail/prov | yes |
| Elk | Electionware PDF | 29 | 11,700 | eday/mail/prov | yes |
| Greene | **CountySuite HTML** | 42 | 11,007 | **none** | yes |
| Juniata | Electionware PDF | 18 | 8,233 | eday/mail/prov | yes |
| Potter | Electionware PDF | 32 | 6,233 | eday/mail/prov | yes |
| Fulton † | **SSRS report** | 13 | 5,013 | eday/mail/prov | yes |
| Adams † | Electionware PDF | 5 | 3,138 | eday/mail/prov | yes |
| Forest | **Official scan, transcribed by eye** | 9 | 1,879 | eday/mail/prov | yes |

**† does not reconcile to the state**, and in two opposite directions. Adams
posted only 5 of its precincts. Butler's, Centre's, Mifflin's and McKean's
precinct files are election-night snapshots the canvass has passed, so they sit
*below* the state and close as the counties re-post — Butler a precinct at a
time. Delaware and York sit *above* it, because their own snapshots are newer
than the state's upload and the state has yet to catch up. Both kinds are
described in the caveats; everything else matches the state to the vote.

Eight county systems, eight fetchers:

| System | Counties | Fetcher | What it reads |
|---|---|---|---|
| Clarity / Scytl | 12 | `fetch_results.py` | `detailxml.zip` + polyline outlines |
| ES&S Electionware | 19 | `fetch_pdf.py` | "Summary Results Report" PDF |
| Dominion | 2 | `fetch_pdf.py` | "Statement of Votes Cast" PDF |
| Esri feature layer | 1 | `fetch_arcgis.py` | results table + precinct polygons + turnout |
| Live Voter Turnout | 2 | `fetch_lvt.py` | contest-by-precinct PDF + turnout JSON + GeoJSON |
| Philadelphia's own app | 1 | `fetch_philly.py` | whole-county CSV export |
| County GIS open data | 1 | `fetch_montco.py` | `results.json` — precinct x candidate, split, turnout |
| CountySuite (Teleosoft) | 1 | `fetch_countysuite.py` | one HTML page per precinct |

`fetch_arcgis.py` also fetches **boundaries alone** for 32 counties whose
results come from somewhere else or not at all — one entry in
`arcgis_sources.json` per county, `geometry_only`. That is the other axis of
this folder and it has its own section below, *Boundaries, which were the
weaker half and no longer are*: 46 counties now have precinct polygons, and
`check_geo_join.py` is what proves each layer meets the precinct names in the
results.

**Fourteen of those counties were added by loading their results pages in a
browser rather than over HTTP** — the sweep described under *What is actually
blocking the rest*. Not one needed a new parser; four needed one regex each,
and Clinton needed a fetcher that can take a list of URLs for a county that
posts one PDF per precinct.

The `split` column above says which vote-method columns a county actually
publishes, because a county that reports no provisional column writes zeros
into one, and a reader cannot otherwise tell that from a column that is
genuinely zero.

### Why the Clarity EIDs are hand-verified

`/PA/{County}/elections.json` is an archive list and omits the live event for
most of these counties — it is **empty** for Allegheny, Cambria, Erie,
Luzerne, Pike, Washington and Westmoreland even though five of those are
reporting 11/3/2026. Scanning the id band for a `current_ver.txt` that answers
200 found three of them and then started getting throttled, which is the same
pushback `../TX-2026-precinct-sources/fetch_clarity.py` documents. The reliable
route turned out to be the counties' own websites: Crawford, Delaware, York
and Susquehanna all link their November site from their results page. A county
missing from `known_eids.json` is unproven, never proven absent — and
**Washington (127563) and Pike (127581) have now been proven present** by
exactly that route: each links Clarity straight off its homepage, which no
amount of scanning `elections.json` would have found.

### The Electionware PDF, and why it is worth a parser

A good share of Pennsylvania's counties run ES&S, and the report they post is
the same one every time — the footer says so outright, "Report generated with
Electionware". It repeats, once per precinct, a statistics block and then one
block per contest, with a TOTAL column beside Election Day / mail /
provisional. One parser reads it for fifteen counties, and `pdf_sources.json`
is the list, so adding a county is one line there.

Finding the first nine took `probe_pdf.py`, because the only way to know whether a
county's PDF is that report — rather than the county-wide summary sitting next
to it under a near-identical name — is to parse it and see whether precinct
sections come out. It walks each county's results page for PDF links,
downloads the plausible ones and tries every parser on each. Two counties post
the report for an election that is not this one (Schuylkill its 2025 primary,
Northumberland the May 2026 primary), so both are worth re-probing after
certification; the inventory records that.

### Berks is the easy one, and it nearly got away

Berks publishes everything this folder works to reconstruct, in one queryable
Esri feature service: a results table with `contest`, `candidate_name`,
`party_code`, `precinct_name`, `votes`, `votes_in` and `mail_in_vote`, and a
polygon layer in the same service carrying the precinct boundaries *and* the
turnout. 2,216 rows for the whole county. No parsing at all, and all 202
precincts join across results, turnout and geometry.

**Finding it was the hard part.** `berkscounty.org` returns 403 to scripted
clients, so `discover_county_sites.py` never reached the page that links the
dashboard, and Berks sat in the inventory as `unknown` with the note "HTTP 403
(blocks scripted clients)" — never classified, never probed. It took the user
pointing at the dashboard URL.

Even with the dashboard in hand the obvious route fails: its config names only
web maps, and those web maps are not publicly readable (403 on `/data`). What
works is searching the county's ArcGIS organization for its public feature
services —

    {portal}/sharing/rest/search?q=owner:{owner} type:"Feature Service"

— which is how this one turned up. So `arcgis_sources.json` stores the service's
**item id** rather than its URL: a hosted service's URL carries a hash that
changes when the county republishes the layer for a new election, while the
item id survives it. `fetch_arcgis.py` resolves the URL at run time and works
out which layer is which from the field names, so adding another ArcGIS county
is one entry in that file.

Two things about the data. Berks reports **in-person and mail and has no
provisional column**, so its `split` reads `eday/mail` and `*_prov` is zero —
the county's own reporting, not a gap here. And its own `votes` column
under-counts write-ins: on 37 rows, all of them write-in rows, `votes` reads 0
while `mail_in_vote` is 1, 2 or 3, so the county's write-in total comes to 136
while its own buckets add to 150. The fetcher writes the buckets, which are
internally consistent; for the three named candidates the two agree exactly, so
the choice only moves write-ins. The fetcher prints a warning for every one of
those rows rather than hiding the disagreement.

### Montgomery was filed as a trap and was the easiest county in the state

Montgomery sat in the ruled-out list because its results page posts a
county-wide Election Summary under a name that reads like a precinct report —
one of the five standing near misses. That was true, and it was also beside
the point. The county's **GIS** department publishes the same election at
`gis.montcopa.org/opendata/GE2026/results.json`: one record per precinct per
candidate, 3,634 of them, with election-day, mail and provisional columns and
registration and ballots cast alongside. 428 precincts, 390,197 governor
votes, no parsing, and it reconciles to the state to the vote on every
candidate *and* on the election-day and mail splits. The file even carries its
own county-wide contest totals, so it checks itself: 46 candidate totals, none
off.

Nothing linked it from any elections page, and it is on a different hostname,
which is why the crawl never saw it. This is the Berks lesson a second time,
and sharper: **a county's results page is not the only place a county puts
results, and the GIS site is worth a look on its own.** Montgomery is the
third-largest county in Pennsylvania; it was two HTTP requests away the whole
time.

Its precinct boundaries came from the same department —
`Montgomery_County_Voting_Districts`, 431 polygons, with registration by
party — and all 428 precincts join.

**Three precincts are split between two districts and share one name.**
Horsham 4-1, Lower Merion 11-3 and Upper Dublin 2-1 each appear twice per
contest, once per portion, each portion with its own registration: Horsham
4-1's halves vote in the 1st and the 4th congressional districts and register
615 and 500. The votes sum under the one name, which is right, but turnout has
to be summed the same way, and the obvious reading — treat a repeated
registration figure as a repeat and keep one — silently drops 2,788 registered
voters and 1,766 ballots, leaving county-wide ballots cast only 714 above the
governor vote. Summing the portions gives a 2,480-ballot undervote gap, which
is credible. The boundary layer settles it independently: it carries 431
polygons for 428 precincts and names them "Horsham 4-1 1st Congressional",
"Upper Dublin 2-1 151st State House" and so on — exactly those three, split
exactly that way.

### Greene needed a reader, not a discovery

Greene was in the nine the crawl called unreachable, and it was never
unreachable: `co.greene.pa.us` now redirects to `greenecountypa.gov`, and the
crawl had the old domain. The county runs **CountySuite** by Teleosoft, which
nothing here read, and it is the gentlest source in the folder once looked at
— server-rendered ASP.NET, no JavaScript, no file to download. One page lists
the 42 precincts; one page per precinct gives its contests as small HTML
tables. 43 requests and a table scraper: 42 precincts, 11,007 governor votes,
reconciling to the state's 10,997 plus 10 write-ins.

Two things it does not publish, and both were checked against the whole site
rather than the one layout: SUMMARY, OFFICELIST, CANDIDATES, SCHOOLS and
ELECTIONS were each fetched, and not one of them contains the words Absentee,
Mail, Provisional, Election Day, Registered or Turnout anywhere. The header
says "Unofficial Results with MI/Abs/Prov", meaning mail, absentee and
provisional are folded into the totals without being broken out, so Greene's
split is `none` for the same honest reason Bucks's is. And there is no registration figure anywhere on the
site, so turnout carries ballots cast — from the "Ballots Cast - Total"
pseudo-contest, which the contest index confirms is `OfficeID=5` beside
"Ballots Cast - Blank" at 819 — with `registered` left empty rather than
invented. The site stamps nothing either, so the snapshot is the date it was
read, and the page's own status line is kept in `snapshots/state.json` to
compare run to run. `Election=30069` is the only 2026 general id the ELECTIONS
layout lists, so no official re-post has appeared yet.

**It is also twenty years of precinct history.** The same layouts hold all 48
elections back to 2006, and `fetch_countysuite.py` parses them unchanged —
tested on 2010 (`Election=20`), 2020 (`10047`) and 2024 (`20062`). Nothing
here fetches them, because this folder is the 2026 general and mixing years
into `long/` would corrupt the build, but the capability is one id away.

That archive answers a question worth asking of any county: **has the precinct
geography moved?** For Greene, almost not at all. Comparing the precinct sets
across the 2010, 2018, 2020, 2022, 2024 and 2026 generals turns up exactly one
real change in sixteen years — between 2018 and 2020, Dunkard Township went
from four precincts (Bobtown, Dilliner, Lower, Upper) to two (#1, #2), which
is the whole of the 44 → 42 drop. 2010 through 2018 are an identical 44 and
2020 through 2026 an identical 42. Everything else that looks like a change is
the county respelling its own names each cycle: "Morgan Chart/t Grdn" against
"Morgan Chart T Garden", "Greene" against "Greenetownship". So a 2020–2026
panel needs a name map and no geographic reallocation, and only crossing
2018/2020 needs Dunkard folded. It also means **a Greene boundary file
published any time from 2020 on is still current for 2026**, which widens what
counts as a usable source.

One caution that generalizes: the county's public notices are about **polling
places**, not precincts. `resources/59643` moves the polling place shared by
Jefferson Borough and Jefferson Township #3 to St. Marcellus Church for ADA
compliance — two precincts, one polling place, no boundary touched. That is
also why a polling-place layer is never a precinct layer: Bucks publishes 200
polling places against 304 precincts.

### Butler: a wrong link, not an overlapping precinct

Butler posts 96 per-precinct Electionware PDFs, and summing them as posted
lands 621 votes over the state. The earlier reading of this was that the set
double counts because "Butler Twp 1" overlaps "Butler Twp 1-1" and "1-2". It
does not. The link captioned **"Butler Twp 1 (PDF)" serves a document whose
own header says BUTLER CITY 1** — there is no Butler Twp 1 precinct any more,
it was split into 1-1 and 1-2, and the stale link was left pointing at the
wrong file. So Butler City 1 arrives twice: once in that leftover, printed on
election night, and once in the file correctly named for it, re-printed on
11/10 at 9:18 AM after the computation board and reading 943 against the
election-night 935.

`fetch_pdf.py` resolves this generally rather than with an exclusion list:
**believe each file's own header over the link that served it, and where two
files claim one precinct, keep the one generated later.** A county that fixes
a link, re-posts a precinct or splits one needs no change. The console says
which file it set aside.

What is left is honest and temporary. 95 of the 96 files are still the
election-night print, so Butler is 222 governor votes short of the state's
85,771 — 99.74% of it — and sits with Centre, Mifflin and McKean as behind
the canvass. The county is replacing files one precinct at a time, so a later
poll closes the gap without anything here changing.

### Bucks publishes no vote-method split

Bucks runs `livevoterturnout.com`, whose precinct export has one "Total Votes"
column and nothing else. The Absentee / Election Day / Provisional columns
exist only in the county's `summary_{id}.csv`, county-wide. Rather than invent
a precinct split, those rows carry the vote type "Total", which `build.py`
keeps out of the `_eday/_mail/_prov` columns; the wide file's **`split`**
column says `none` for them, and the county-level split is saved alongside as
`county_splits/Bucks.csv`. Anyone summing the split columns gets Bucks as
zero, which is why that column is there.

Finding it was worth the trip, though: the ENR page's own download buttons
resolve to plain URLs one directory up, and the same place yields the precinct
results, the county summary, a `precinctData` blob with every precinct's
registered voters and check-ins, and a GeoJSON of all 304 precinct boundaries.

**The missing split was chased to the end, and it is not there.** Two places
were left to look and both came up empty. `DownloadReport` in the page's own
JavaScript names ten reports, and the one the fetcher does not use,
`Precincts_{eid}.csv`, is a 374 KB per-precinct CSV whose columns are
Precinct, Contest Name, Candidate Name, Votes, Voter Turnout — the same totals
as the PDF, no split — while `Precinct_detail_{eid}` and
`contestbyPrecinct_{eid}.csv` both 404. And the county's own Esri organization
(`SP47Tddf7RK32lBU`, 534 items, reached from its polling-place locator)
publishes `Elections_gdb` and `Bucks County Voting Precincts`, which between
them hold the 304 precinct polygons and 200 polling places and no results
layer at all. The split exists county-wide and nowhere below it, so `none` is
the county's reporting rather than a gap here.

### Nothing is trusted on faith

Every parser checks itself against arithmetic the county printed:

- **Electionware**: every data row's TOTAL column must equal the sum of its
  buckets, and where the report prints "Total Votes Cast" every contest in
  every precinct is held against it. Cumberland, Huntingdon and Lebanon turned
  those rows off, so for them the row check is the only one available.
- **Dominion SOVC**: the same two checks, against its "Total" row.
- **Live Voter Turnout**: the precinct PDF prints no totals, so every contest
  and candidate is checked against the county's own summary export instead.

**3,209 contest totals checked across the twenty PDF counties and 94 county
totals across the two Live Voter Turnout counties — none off, no warnings.**
Lackawanna alone contributes 827 of them and Blair 372, so the two biggest
PDF additions are also the two most heavily checked.

None of that says anything about the *order* of the bucket columns, a sum
being a sum. That order comes from where the header words sit on the page, and
it was confirmed against the counties already reconciled on their vote-method
splits: the Electionware counties come out at 13–24% mail with mail running 23
to 40 points more Democratic than election day, inside the band the eleven
Clarity counties and Philadelphia sit in (18–27%, +7 to +38). A swapped pair
would put the mail share near 80% and invert the skew, which is not subtle.

Boundaries get the same treatment, with their own test: `check_geo_join.py`
holds every polygon we hold against the precinct names in the results, and a
layer that does not join is not finished. See the next section.

## Boundaries, which were the weaker half and no longer are

Results and geometry are two different hunts in Pennsylvania and they do not
use the same sources. A county's election office posts the returns; a county's
**GIS department** posts the precincts, on a different hostname, usually with
no link between the two anywhere on the county's website. That is how Berks's
results turned up and how Montgomery's did, and run the other way it is how
**47 counties got boundaries in this pass** — from 15 counties and 3,841
polygons to **62 counties and 8,873 polygons**. Of the 8,759 precincts this
folder holds results for, **8,581 now have a polygon that joins** — 98.0%;
within the counties that have boundaries at all the join is 8,581 of 8,603, or
99.7%, and the 156 precincts outside them are Washington's, the only county
left in `not_yet` that has results. In vote terms the geometry now covers
**4,789,874 of the 4,872,083 counted, 98.3%**.
Three further counties — Bradford, Clarion and Wyoming — have polygons
waiting for results.

Three probes find a county's GIS, in this order:

1. **ArcGIS Online search**, `arcgis.com/sharing/rest/search?q=<county> county
   pennsylvania voting precincts`, then — once any item gives an org id —
   `orgid:<id> AND type:"Feature Service"` to page out everything that
   organization has made public. Cumberland came straight out of the first
   query; McKean, Huntingdon, Mercer, Dauphin, Schuylkill, Bedford and Monroe
   out of the second.
2. **Guess the organization's subdomain and ask it who it is.**
   `https://<county>county.maps.arcgis.com/sharing/rest/portals/self?f=json`
   answers anonymously with the org's id and name, which turns a guess into an
   org sweep. Use the name it returns: `butlerco` is **County of Butler,
   Iowa**, `clintoncountygis` is **Clinton County, Ohio**, `greenecounty` is in
   New York, `adamscounty` in Indiana, `franklin` is a city in Tennessee,
   `northumberland` and `lancaster` are both in **England**. A same-named
   county somewhere else is the single most common false positive in this whole
   exercise — the "Election Districts" service for Tioga is Tioga County, **New
   York** (Candor, Owego), the "Somerset County Polling Locations and Election
   Districts 2026" is Somerset County, **New Jersey** (Hillsborough Township),
   and every "Washington County" precinct layer a search returns is in
   Maryland, Oregon, Tennessee or Walla Walla.
3. **A bounding-box search**, which is the one that pays. `bbox` is its own
   parameter rather than part of `q` —
   `search?q=precinct AND type:"Feature Service"&bbox=-80.6,39.6,-74.6,42.4` —
   and filtering the results to items whose own extent lies **inside**
   Pennsylvania (rather than merely crossing it, which catches every national
   layer) leaves a few hundred real candidates. Centre, Chester, Clinton,
   Lancaster, Lehigh, Philadelphia, Union and Lebanon all came out of that
   list.

What a dead end looks like: **Blair** has an `Elections` folder on its own
ArcGIS Server and every service in it answers `{"error":{"code":499,"message":
"Token Required"}}`; **Lehigh**'s `gis.lehighcounty.org` is behind Imperva and
returns a JavaScript interstitial to every scripted client — but Lehigh
publishes the same layer to ArcGIS Online, which answers, so the wall was
worth going around rather than through.

### Two ways a precinct map hides

Eight counties were written off here with measured join rates and reasoned
notes, and all eight were wrong. Neither was found by running the three probes
above harder; each needed a different question, and both are worth stating
because the same trap will be set in other states.

**1. The polygon is there and cannot be told apart from its neighbor.** The
Department of State's statewide `Voting_Districts` layer is the only precinct
geography Pennsylvania publishes, and the nine counties here with no boundaries
were all tested against it and rejected on joins between 71% and 87%. The
shortfall was mostly not a missing polygon. It was that **a borough and the
township wrapped around it arrive as two polygons with one name** — Forest's
two `TIONESTA Voting District` rows, one 116.5 km² and one 3.6 km² — and the
matcher must refuse both, because a key that picks out two precincts is
ambiguous. Nothing in the layer resolves it: `LSADC` is `V2` on every row, that
being the code for a voting district, and there is no municipal field at all.

The type has to come from somewhere else, and guessing from relative area is
not good enough for a file other people will use. It comes from the Census
county-subdivision layer instead, by asking which municipality contains the
voting district's **own published interior point** (`INTPTLAT`/`INTPTLON`,
which TIGER guarantees falls inside the polygon). That is an authority
answering the question. `fetch_arcgis.py`'s `muni_label` does it — see
`muni_namer` — and it is worth noting that the type goes *where the
municipality's name ends*, not on the end of the string: `WILKES-BARRE WARD 01`
is a voting district in Wilkes-Barre **city** and also one in Wilkes-Barre
**township**, so it has to become `WILKES-BARRE CITY WARD 01`.

That one change, plus dropping the `(CD 16)` suffix on 2020 districts that a
congressional line cut and 2026 does not, moved: Forest 78% → **100%**, Tioga
85% → **100%**, Potter 84% → **100%**, Elk 79% → **100%**, Luzerne 85% →
**99%** (186 precincts, the largest rescued), Perry 87% → **97%**, Butler
71% → 91%. Every polygon involved had been sitting in a layer this folder
already fetched from.

**2. The layer is public but nothing about it says "precinct".** Butler was
recorded as having no county GIS at all, and the note was carefully argued:
`butlercountypa.gov` serves no ArcGIS endpoint, `butlerco.maps.arcgis.com` is
County of Butler **Iowa**, and no ArcGIS Online or Hub search returns a Butler
County, Pennsylvania precinct layer. All of that is true. The layer is still
public, and it joins **95 of 95 with no name repair of any kind** — because it
is layer 4 of a service called `ELECTION_POLLING_LOCATIONS_2025`, in an
organization whose public face is crash dashboards, bridge conditions and
farmland preservation. No search for the thing itself will ever return it.

What found it was an **app**. A Web Experience's configuration lists every
service it draws, so the way in is to ask the app what it uses:

    /sharing/rest/content/items/<app id>/data?f=json

then pull the `/rest/services/` URLs out of the config and enumerate each
service's layers. So there is a fourth probe, and it should be run before a
county is written off: **find the county's public apps and read what they
draw.** Butler's layer also carries `MCN_CODE`, the same numeric precinct code
the county's own State House and State Senate precinct lists use, and an
`Old_New` field marking 14 precincts `NEW` — which is exactly why the state's
2020 voting districts could only reach 91% there.

The honest version of this entry is that the two counties still without
boundaries, **Mifflin and Washington**, have now had both techniques run
against them. Washington's own `Elections_Precincts` service still answers
`Token Required`, and a sweep of all 482 public items in its organization finds
no other precinct polygons; Mifflin has no ArcGIS organization at all. Those
two are a real wall rather than an unasked question — but Butler is the reason
to say that with less confidence than before.

### A layer that does not join is not done

Geometry has a reconciliation test of its own, and it is not that the polygon
count matches. It is that the layer's names meet the precinct names in
`pa_2026_governor_precinct.csv`, because the name is the only key the two
halves share. They rarely meet on the first try:

    Lackawanna results   Archbald W-01 P-01
    Lackawanna polygons  Archbald Ward 01 District 01

    McKean results       Bradford City 1st Ward
    McKean polygons      BRADFORD CITY WD 01

    Mercer results       Clark Borough
    Mercer polygons      CLARK

`check_geo_join.py` is the test, and it prints a line per county. It holds one
canonical key for a Pennsylvania precinct name and applies it in four passes,
strict to loose, each pass only resolving what the one before it left over:
ward/district bookkeeping words and a bare `W`/`P`/`D` in front of a number
thrown away, ordinals and roman numerals to digits, a zero ward or district
dropped (`W-00 P-00` means neither), `TWP` and `BORO` spelled out; then the
municipal type dropped as well, for a layer that leaves it off; then a trailing
solitary "1" dropped from one side only, because a municipality with a single
voting district gets written both ways. **In every pass a key is accepted only
when it picks out exactly one precinct**, so Potter's two "ULYSSES" polygons —
a borough and a township the Census VTD layer gives the same name — stay
unmatched rather than being assigned at random. That is the only reason the
number it prints can be believed.

Four per-county escape hatches, all living in the county's own entry in
`arcgis_sources.json` so that everything about a county sits in one place:

- **`name_sub`** — `[regex, replacement]` pairs that `fetch_arcgis.py` applies
  when it writes each polygon's label, so the GeoJSON carries the county's own
  spelling. This is the general form of `name_strip`, which Montgomery still
  uses. Philadelphia's divisions layer says `0101` where the results say
  `01-01`; Clinton numbers the two Pine Creek districts 1 and 2 where the
  results use I and II; Franklin's GIS misspells Fannett's Sulphur Springs.
- **`res_sub`** — the same thing applied to the *results* names, by the
  checker, for a results file carrying something the geometry cannot know.
  Lehigh suffixes every precinct with its four-digit code (`Alburtis- 0068`),
  Lebanon prefixes every one with its ballot code (`01E LEBANON FIRST WARD
  EAST`), Schuylkill with its ballot number (`002 Ashland Borough 1st`).
  Neither is a disagreement about ground; both would otherwise read as a total
  failure to join — Lebanon joined 0 of 60 before it and 60 of 60 after.
- **`name_concat`** — build the label from several columns, for a layer that
  splits the name across them. Dauphin's keeps the municipality in `MCD_NAME`
  and the ward and precinct in `NAME2` ("STEELTON" + "WD 04"), and neither
  alone identifies a precinct.
- **`key_sub`** — substitutions applied to *both* sides before keying, for a
  county where the join runs on a code that both sides carry inside a longer
  string. This exists because of a trap in Northampton. Its layer does carry a
  precinct name beside the id, and its results string is exactly id-plus-name
  (`010001-1 ALLEN TWSP NORTH`), so matching on the name looks like the obvious
  thing to do — but **the results file hard-truncates precinct names at thirty
  characters**: 46 of its 155 land exactly on the limit and several are cut
  mid-word (`060001-1 BUSHKILL TWSP BUSHKIL`, `150100-1 HELLERTOWN BORO 1ST
  W`). Matching the name half joins 116 of 155; matching the id joins all 155.
  `key_sub` reduces both sides to the id, which lets the GeoJSON keep the
  county's full, untruncated label while the join runs on the only complete key
  it has. Lancaster works the same way, on its voter-registration code.

**Eighteen counties came from their own county's GIS**, and all but two join
completely: **Bedford** 40 of 40, **Centre** 87 of 87, **Chester** 230 of 230,
**Clinton** 33 of 33, **Cumberland** 118 of 118, **Dauphin** 158 of 158,
**Franklin** 73 of 73, **Huntingdon** 58 of 58, **Lancaster** 241 of 241,
**Lawrence** 74 of 74, **Lehigh** 158 of 158, **McKean** 42 of 42,
**Northampton** 155 of 155, **Philadelphia** 1,703 of 1,703, **Union** 26 of
26, and then **Schuylkill** 123 of 125 and **Mercer** 87 of 90. Both shortfalls
are the same kind of thing and both are left unjoined rather than guessed:
Schuylkill's layer calls Cass Township's two precincts 01 and 02 where the
results call them North and South, and Mercer's four Farrell polygons are
numbered DIST 1 to DIST 4 where the results label them by ward and district
(1-1, 1-3, 2-3, 2-4) — nothing published says which is which. **Monroe** is the
eighteenth: 55 precinct polygons and no results here yet, so like Clearfield
was, it is geometry waiting for them. Monroe publishes that solution **three
times over and the copies disagree** — two carry 52 precincts and one carries
55, which is the number the county's own results page reports, so the row count
against the county's own precinct count is what picks the live copy. Counting
rows is the same check that keeps a polling-place layer from being mistaken for
a precinct layer: Bucks publishes 200 polling places against 304 precincts, and
a point layer and a polygon layer sit side by side in several of these
services.

**Bedford is worth a line of its own**, because it was in `not_yet` and stayed
there for the right reason and the wrong layer. The Esri election solution it
runs really does publish a "Voting Precincts" layer that returns zero features,
and its results really are still the 2022 election. But a *different* layer in
the same organization — plain `Voting_Precinct`, 40 polygons — names every
precinct exactly as Bedford's results file does, code and all. The negative in
the inventory was about the solution, not about the county.

Two counties came with a key rather than a name. **Lancaster**'s layer and
results share no spelling whatever — the layer has `DISTRICT_NAME` "5 WARD" with
`MUNICIPALITY` "CITY OF LANCASTER", the results have "0503 City 5-3" — but
`VR_DISTRICT` is the four-digit voter-registration code the results file
prefixes to every precinct name, so `key_sub` reduces both sides to that code
while the label stays readable ("0100 CITY OF LANCASTER 1 WARD"). All 241 join,
including the two halves of district 708, which the layer stores as the
fractions 708.2 and 708.3. **Northampton** is the same trick on its own
PRECINCTID, for the truncation reason described above, and its server needs the
same AIA certificate-chain completion as Clearfield's.

**Chester took more subs than any other county**, and the reason is worth
recording: it writes the west half of a township as `W-1`, which is
indistinguishable from a ward number — and writes it on both sides, `W-1` in
the layer for Tredyffrin and `WEST 1` in the layer for North Coventry, against
`West 1` and `W-1` respectively in the results. The fix is to normalize both
sides to the spelled-out direction for Chester alone, rather than to teach the
checker that `W-1` is a direction everywhere, which would break Lackawanna's
163 wards.

Philadelphia's layer settles a question about the results as a side effect: the
city has exactly **1,703** divisions, which is how the three extra rows in its
export were identified as not-precincts (see the caveats).

### A portal is not an organization

Bradford was recorded in `not_yet` as having nothing public, and the note was
specific about how hard it had been looked for: no ArcGIS Server under any
`bradfordco` hostname, no ArcGIS Online organization, nothing in the PA-bbox
feature-service sweep, nothing in an ArcGIS Hub search. All of that was true
and all of it missed the layer, because every one of those searches looks in
**ArcGIS Online** and Bradford runs its own **ArcGIS Enterprise portal** at
`bcmaps.bradfordco.org/portal`. A self-hosted portal is invisible to an AGOL
org sweep by construction: it is not in the directory being swept. Its
`/sharing/rest/portals/self` even answers with an `id` of
`0123456789ABCDEF`, the placeholder Esri ships, which is a fair summary of
how much the AGOL namespace knows about it.

The way in is the one that found Butler, and it works identically against a
private portal because the sharing REST API is the same API:

    GET {portal}/sharing/rest/content/items/{appid}/data   -> the app's config
    GET {portal}/sharing/rest/content/items/{webmapid}/data -> operationalLayers

The app's config names a Web Map id; that map's `operationalLayers` name their
service URLs outright. Two reads and the layer is in hand —
`Hosted/Bradford_County_Voting_Precincts/FeatureServer/4`, 61 polygons,
`precinctna` spelled out in full ("ATHENS BORO - 1ST WARD").

**So "no ArcGIS Online organization" is not the same finding as "no county
GIS", and this folder had been treating them as one.** The lesson applies to
every county still in `not_yet` for geometry: a `maps.`, `gis.` or `*maps.`
hostname serving `/portal` or `/arcgis/rest` is a place the sweeps cannot
reach, and it has to be visited rather than searched for.

Bradford also needs the STRICT join key rather than the loose one, which is
worth knowing before its results arrive. Eight of its precincts are
borough/township pairs that differ only in the municipal type — Athens Boro
1st Ward against Athens Twp 1st Ward, and so on — so the loose key, which
drops BORO and TWP, collapses 61 precincts into 53 and would refuse all
sixteen of them as ambiguous. Pass 1 keeps the type and resolves them.

### Three channels, and a sweep of one says nothing about the other two

Bradford's lesson got applied to the eight counties still missing geometry, and
the sweep turned up two more precinct layers and six firm negatives. It also
turned the lesson into something more general than "visit the portal", because
there are **three** places a Pennsylvania county's precinct layer can live and
a clean sweep of one is silent about the rest. The three are written into
`arcgis_sources.json` under `_where_layers_hide`; what follows is what each
cost to search.

**1. ArcGIS Online organizations.** Searchable, but only with the org's id, and
*guessing the urlKey fails more often than it works*. Sullivan's is `sullcopa`;
Washington's is `washingtoncopa`; `clarion.maps.arcgis.com` is PennWest
University. Worse, a urlKey that does exist usually answers
`/sharing/rest/portals/self` with `"access":"private"` and withholds its `id`,
which reads like a locked door and is not one. Take any public item belonging
to the county, read its `orgId`, and search `q=orgid:<id>`. The cheapest source
of that id is an **ArcGIS Hub site**: its HTML carries `"orgId"` in plain text
even when the site's own pages are empty. That is exactly how Clarion was
found — a link on the county's website to `gis-clarioncounty.hub.arcgis.com`,
one `grep` for `orgId`, and `vPnMbqTxbhNgGUqs` opened an org of 241 items
holding a web map called "Election Map" whose `operationalLayers` name
`Map_WFL1/FeatureServer/11`: **41 Voting_Districts polygons**. Named for
nothing, like Butler's.

**2. On-premises ArcGIS Enterprise portals.** Invisible to any AGOL search, as
Bradford showed. Finding the *host* is the hard part, and prefix guessing is
weak: Bradford's is `bcmaps`, Columbia's is `gismaps`. Read the county's own
GIS page for the link instead. Two traps here. The first is **wildcard DNS** —
`clarioncounty.org`, `columbiapa.org`, `mifflincounty.org` and
`washingtoncounty.org` resolve *every* subdomain to a parking IP, so a
hostname resolving proves nothing and a resolve-then-probe sweep returns pages
of noise. The second is that **the service root is not the inventory**:
`gis.mifflincountypa.gov/arcgis/rest/services` answers with three imagery
services and three folder names, which is what got Mifflin written off as
"serves only imagery and contours — no election folder". Inside the `Hosted`
folder is `voting_districts`, **26 polygons** with `MUNICIPALITY` and
`PRECINCT`, next to a `voting_places` point layer and a web map called "Mifflin
County Elections Map_2026". All 26 join, on one spelling rule — the layer
abbreviates Brown Township's Big Valley precinct to `BV` — against 77% for the
state's 2020 slice, whose Lewistown and Armagh districts have since been
renamed. Same mistake as Armstrong's 62 PDFs: *read the links, not the headline
file*.

**3. PASDA**, the state clearinghouse, at
`mapservices.pasda.psu.edu/server/rest/services/pasda/{County}County/MapServer`.
Neither of the above: Penn State republishes county-contributed layers, for some
counties and not others. This is where **Washington County's own election
precinct layer is public** — layer 5, `Washington County Election Precincts
202207`, 180 polygons, credited to the county, no token — while the county's
AGOL org refuses the live one. One practical gotcha: PASDA's TLS chain needs a
complete CA bundle. With Anaconda's `cacert.pem`, `curl` fails with "unable to
get local issuer certificate" and reports **no HTTP status at all**, which
reads exactly like the host being down. Pass `certifi`'s bundle.

What the sweep did not find is as much of the result as what it did, and the
negatives are now specific rather than "nothing public". **Cameron**,
**Venango** and **Sullivan** each have an organization that was located and
inventoried — 15, 33 and 93 public items — with no voting layer in any of them;
Venango's `not_yet` entry had said "no county endpoint or organization", and
both halves were wrong. **Columbia** runs a full Enterprise 11.3 stack at
`gismaps.columbiapa.org` that also serves Montour County's web apps, the first
shared county GIS here, and shares no precinct layer anonymously. **Warren** is
the one county with no county GIS to find at all: no portal, no org, and the
only mapping its website links is a Vision Government Solutions reassessment
viewer and a tax-claim portal. And the Cameron "Voting Precincts" layer that an
AGOL search returns is **Cameron County, Texas** — its own spatial reference
says so, wkid 6586, NAD83(2011) Texas South, over features named Laguna
Heights and Paso Real.

**Washington stays unmapped, and now for a reason confirmed twice.** PASDA's
180 polygons are the same pre-consolidation districting as the state's 2020
slice, against 156 precincts in results that reconcile to the state to the
vote. The differences are not spelling: the results have DONORA 1 and 2 where
the layer has 4, 5 and 7, and SMITH 1 to 3 where it has 4 to 7. Two independent
sources now agree that Washington's *public* precinct geography is the map it
used before it consolidated and renumbered, and the current one is the layer
its own organization will not serve. Worth noting for the ask: the county
already publishes through PASDA, so the layer it declines to share from AGOL it
has a standing habit of publishing there.

### The state does publish precinct geography, just not this year's

The Department of State's own PennMap organization serves a statewide
`Voting_Districts` feature service — 9,419 polygons for Pennsylvania, plus one
stray from Trumbull County, Ohio, which is why the per-county slice filters on
`GEOID LIKE '42nnn%'` rather than on the `COUNTY` code. In a folder whose first
sentence is that the state publishes nothing below the county, that is worth
saying out loud.

It is **not** current. `POP100`, `HU100` and `MTFCC G5240` give it away as the
**2020 Census VTD layer**: the 2020 precinct map, not the 2026 one. So it is
used only where the county itself publishes nothing and only where the join
clears 95%, and every county taken from it is marked `vintage` in
`arcgis_sources.json` and **`2020 VTD`** in the table above rather than `yes`:
**Lackawanna** 163 of 163, **Lebanon** 60 of 60, **Northumberland** 74 of 74,
**Indiana** 69 of 69, **Greene** 42 of 42, **Wayne** 35 of 35, **Juniata** 18
of 18, **Fulton** 13 of 13, **Somerset** 65 of 67, **Carbon** 49 of 51,
**Blair** 89 of 93, and **Adams** 5 of 5 — Adams against the five precincts its
partial results file holds, out of 50 polygons for the whole county. **Snyder
started here and has since moved off it**, onto Union County's own layer: the
two counties share one service, separated by a `COUNTY` field, so a neighbour
publishing it was the only route and it beats a Census-vintage layer at the
same 25-of-25 join.

How stable precinct lines are over six years is most of what those numbers
measure — and for one county that is now settled rather than assumed. Greene's
CountySuite site archives every election back to 2010, and its precinct set is
**identical across the 2020, 2022, 2024 and 2026 generals**; the only real
change in sixteen years is Dunkard Township going from four precincts to two
between 2018 and 2020, which is the whole of the 44-to-42 drop. For Greene the
2020 map *is* the current map, and that is the thing the vintage caveat is
really asking about. The two counties that fall short say the same in reverse. Somerset's two
misses are a *naming* collision: the Census layer gives Addison Borough and
Addison Township the same `NAME`, so neither can be told from the other by name
alone, and both polygons are there. Blair's four are a *real* change: the 2020
layer divides Tyrone Borough into seven wards and Tyrone Township into two
districts, where Blair's 2026 results have two precincts in each. Indiana is
the encouraging case — White Township's districts 4 and 5 have been merged into
one precinct since 2020, which is a change a single sub absorbs. Carbon's two
are one of each: Banks Township was four districts in 2020 and is one precinct
now, and one Lansford district the layer calls FIRST the results call East.

### Three counties have boundaries waiting for results

Geometry is worth taking before the returns arrive — that was Clearfield's
argument and Monroe's, and both have since been joined by their results. So
has **Lycoming**, and it is the case that pays the argument off: its 81
polygons sat here unjoinable for days, and the moment its results were found
on 11/13 they measured at **79 of 80** with no work at all. The reasoning
that justified taking them untested — that 81 is *exactly* the county's 2020
VTD count, which is consistent with a precinct layer and would not be true of
a municipal one — turned out to be sound.

**Wyoming** (28 polygons), **Bradford** (61) and **Clarion** (41) are the
three that are left, on the same reasoning and the same arithmetic: each
number is exactly that county's 2020 VTD count. Clarion is the one where that
arithmetic should be trusted least, and the entry says so: the two layers each
hold 41, but they are not the same 41 — the Census slice carries an EMLENTON
polygon for the Clarion County part of a borough otherwise in Venango, and the
county's layer carries a second Monroe Township ward the Census slice does not.
Two differences that happen to cancel are not agreement, so Clarion is to be
checked precinct by precinct when its returns appear rather than by count.

Bradford's corroboration, by contrast, is the strongest of any county
taken untested, and it is worth spelling out what "corroboration" can mean
when a join is impossible. Three independent things say 61: the county's own
layer has 61 polygons; the county's own county-wide report says "61 of 61
Precincts Reporting"; and the state's 2020 VTD layer also has 61. Better
still, the two layers can be held against *each other* — they agree on 51 of
53 keys, and the two disagreements are word order rather than geography
(the county writes "BURLINGTON TWP, WEST" where the Census writes WEST
BURLINGTON). A fourth check comes free: the layer's `preccode` field runs 01
to 61 in the same alphabetical order as the county's 61 sample-ballot PDFs.

Lycoming is also a lesson about provenance. Its layer is owned by a named
person rather than a GIS account, which looks like a hobbyist's upload — but
the *organization* is "County of Lycoming" and the item's source field says so
too. **The owner tells you nothing and the org tells you everything**; resolve
it with `/sharing/rest/portals/{orgId}` before judging a layer by its owner.

The counties with neither results nor geometry were searched and have
nothing public, and are recorded in `not_yet` with what was checked; four
remain — Cameron, Columbia, Venango and Warren. Armstrong, Jefferson,
Montour and Sullivan were on this list and are not any more: all four turned
out to have results after all — Sullivan's by transcription — and the state's
2020 VTD layer joined once there was something to join it to: Armstrong at 62
of 62, Montour and Sullivan at 15 of 15, all complete. Clarion left the list
the other way, when its own layer was found (see *Three channels* above). Four of them are false-positive traps worth naming:
Clarion's organization is PennWest University, Jefferson's is Jefferson County
**Colorado** (which publishes a precinct archive back to 1996, so it looks
exactly right), Sullivan's "Election Boundaries 2025" is Sullivan County **New
York**, and Warren's "Election Districts" is Warren County **New Jersey**. The
state's 2020 VTD layer could supply polygons for any of the four still
listed, but with no results here there is nothing to join-test them against,
so none was taken.

### Municipal lines as precinct lines, checked against 2024

The obvious fallback for a county with no precinct map is its municipal
map: Pennsylvania's precincts never cross a municipal line, and the Census
publishes municipal boundaries every year. On 11/16 that was tested for all
five counties that have no precinct layer of their own, against the Census
**2024** county subdivisions (TIGERweb `tigerWMS_ACS2024`, layer 22). Every
2020 state voting district was assigned to the 2024 municipality holding
most of its area, and each municipality was compared with the union of its
districts.

| County | 2024 precincts | Municipalities | Precincts that are a whole municipality | Worst fit, municipality vs its districts |
|---|---|---|---|---|
| Cameron | 10 | 7 | 5 | 1.000 |
| Columbia | 42 | 34 | 29 | 0.9995 |
| Venango | 44 | 31 | 27 | 1.000 |
| Warren | 33 | 27 | 25 | 1.000 |
| Washington | 156 in 2026, not checked for 2024 (180 in 2020) | 66 | 37 (33 in 2020) | 0.9954 (Houston borough) |

The fit is intersection over union. For the first four counties the 2020
districts are the 2024 precinct list, because their names join that list
one-for-one (`not_yet.{County}.join_tested`). Columbia's 34th municipality
is a zero-population sliver of Ashland borough, which sits mostly in
Schuylkill.

Two findings:

- **The municipal lines have not moved** (against the 2024 Census; one has
  moved since, in Emlenton, see *Stand-in cells before the results*). Not one of 310 districts
  straddles a 2024 municipal line (every one is at least 99% inside a
  single municipality), and each municipality's districts tile it to an IoU
  of 0.995 or better. So the 2020 districts and the 2024 municipalities are
  the same map at the municipal level, and either one can be trusted there.
- **No county's precincts are its municipalities.** Every one has wards or
  districts inside its larger places: Emporium's three wards, Bloomsburg's
  five, Oil City's seven, Warren city's six, Peters township's twelve. Only
  half to three-quarters of the precincts are whole municipalities. **For
  Cameron, Columbia, Venango and Warren the municipal map would therefore
  be a downgrade**, because their 2020 districts already join every 2024
  precinct at full resolution. The fallback only earns its place where the
  district names fail, which is **Washington**, and this check confirms it
  rests on sound lines: the county's consolidation from 180 districts to
  156 precincts happened entirely inside municipalities.

**So the rule since 11/16: a county with no precinct map starts from its
municipal map and goes down from there.** A municipality holding one
precinct *is* that precinct. A municipality holding several is split only
where an older districting carries the same names as the current
precincts, and every resulting cell is marked with how far down it got
(`level`) and on what evidence (`confidence`: exact, provisional or
aggregate). That way nobody mistakes a stand-in for the county's own map,
and a cell can be replaced when the real precincts arrive. Washington
gets this treatment, described next.

### One county has results and still no boundaries

Only **Washington** is left, and it is drawn with stand-in cells instead,
built municipality-first by `build_muni_cells.py` into
`geo/Washington_cells.geojson`:

| Cells | Precincts | What the polygon is |
|---|---|---|
| 37 | 37 | `precinct`, **exact**: the precinct is the whole municipality |
| 97 | 97 | `precinct`, **provisional**: a 2020 voting district clipped to its municipality, where that municipality's district names match its 2026 precincts one for one (20 municipalities, 87 precincts), or a whole ward rebuilt from its 2020 districts (Washington city 2W, 3W, 4W, 6W, 8W; Monongahela 1W to 3W) |
| 1 | 2 | `ward`, aggregate: Washington city's 7th ward, whose three 2020 districts are now two precincts |
| 7 | 20 | `municipality`, aggregate: California, Charleroi, Donora, Fallowfield, Mount Pleasant, Smith and Union, which consolidated and renumbered so nothing says which old districts went where |

All 156 precincts and all 82,209 votes are carried over, and the cells tile
the county with no overlap. **Provisional means matching names, not
confirmed lines**: a municipality could keep its district numbers and still
redraw the lines between them, so the 97 still need the county's own layer.
The sub-municipal geometry is the state's 2020 voting districts rather than
the county's own 2022 layer on PASDA, although the two have the same 180
districts under the same names. The county's layer draws municipal lines of
its own: Washington city's districts spill 11% outside the Census city, and
Canonsburg's leave 5% of the borough uncovered, with no water to explain
either. The 2020 districts fit the current municipal lines to 0.999 or
better, so cells cut from them tile the municipal map instead of overlapping
it. On the coverage map, exact cells draw like precincts, provisional ones
dotted and aggregates dashed. Mifflin's old municipality cells were removed
once its own 26-precinct layer was found. How the nine counties that were
once in this position got diagnosed is under *How the nine counties without
boundaries were diagnosed*, below; eight of them were fixed by the
diagnosis, and the split is the reusable part.

### The same rule fills the precincts a map does not join

Eleven counties with a precinct map join all but 22 of their precincts, and
`build_muni_cells.py` fills those gaps the same way, municipality first. A
precinct that is a whole municipality gets the municipal boundary. One that
is the only precinct missing from its municipality gets what is left once
the precincts that did join are taken out. Several missing from one
municipality share that remainder, unless the map's own unjoined polygons
inside it carry the same numbers. Slivers narrower than 40 m on average, left
where the map's lines and the Census's disagree by a few meters, are dropped.
`geo/{County}_precincts.geojson` is not touched, so `check_geo_join.py`
still reports these 22 as unjoined; the fills go to `geo/{County}_cells.geojson`.

| County | Precincts | Cell | Check against the map's unjoined polygon |
|---|---|---|---|
| Blair | Tyrone Bor 1, 2; Tyrone Twp 1, 2 | 4 precincts, provisional (the map's own WARD 01/02 and DISTRICT 01/02 inside each municipality) | — |
| Bucks | Rieglesville Boro | precinct, exact (the results misspell Riegelsville) | IoU 0.979 |
| Carbon | Banks Township | precinct, exact | IoU 1.000 (BANKS DISTRICT 04) |
| Carbon | Lansford Borough - East | precinct, provisional (remainder) | IoU 1.000 (LANSFORD DISTRICT FIRST) |
| Jefferson | Falls Creek Borough 2 | precinct, provisional (remainder) | no unjoined polygon to check |
| Luzerne | Dallas Boro Ward 01, 02 | municipality, aggregate | IoU 1.000 (WARD NORTH + SOUTH) |
| Lycoming | Williamsport 11th Ward | precinct, provisional (remainder) | IoU 1.000 (Ward11) |
| Mercer | Farrell 1-3, 2-3, 2-4 | remainder, aggregate | IoU 0.985 (FARRELL 2, 3, 4) |
| Schuylkill | Cass Township North, South | municipality, aggregate | IoU 1.000 (PRECINCT 01 + 02) |
| Somerset | Addison Borough; Addison Township | 2 precincts, exact | IoU 1.000 each (both ADDISON) |
| York | Jackson Township 1-10, 1-11 | remainder, aggregate | IoU 0.998 (Jackson Township 1) |

That is 20 of the 22, with every vote carried over. Wherever the map had an
unjoined polygon to compare against, the remainder found the same ground to
0.979 or better. So these were mostly the right polygons under names the
join refuses, and the remainder method recovers them without having to
trust the names. Two are left unfilled, and both are recorded rather than
guessed:

- **Bensalem Twp Lower Middle #3 (Bucks).** Nothing of Bensalem is left
  once its joined precincts are taken out, apart from ribbons at most 25 m
  wide. The likely reason is in the map itself: it labels **two** polygons
  "Lower Middle #4" and none "#3", so #3 is probably one of the two. Only
  the county can say which.
- **Sandy Hill District (Perry).** It is not named for a municipality. The
  only municipalities in Perry with no precinct named for them are
  Northeast Madison and Southwest Madison townships, which the results
  report as a single "MADISON TOWNSHIP" (the map already gives that
  precinct both townships). Sandy Hill may be one of the two, but nothing
  found on 11/16 says which, so it waits for the county.

### Stand-in cells before the results: Cameron, Columbia, Venango, Warren

The four counties with no precinct map also have no 2026 precinct results,
but each has published per-precinct results before. So each is drawn
municipality-first against **the county's own latest precinct names**,
stored in `nomap_precincts.json` with the file they came from:

| County | Names from | Precincts | Exact (whole municipality) | Provisional (2020 district, same name) |
|---|---|---|---|---|
| Cameron | May 2026 primary Precinct Summary | 10 | 5 | 5 |
| Columbia | April 2024 primary Statement of Votes Cast (its latest precinct-level file) | 42 | 29 | 13 |
| Venango | November 2024 general precinct report (its latest) | 44 | 27 | 17 |
| Warren | May 2026 primary per-precinct scans, `View/3836`, header lines OCR'd (33 of 33 legible) | 33 | 25 | 8 |

Every precinct in all four comes out at full resolution: no municipality
had to stay whole. The cells tile each county, and every provisional cell
sits on the 2020 district of the same name (IoU 0.997 or better). That is
the 11/15 join tests (`not_yet.{County}.join_tested`) reached from the other
direction. The cells carry **no votes** and are kept out of
`pa_2026_governor_cells.csv`. They stand in for boundaries on the coverage
map only. The tested `ready_config` is still what moves to `sources` once
2026 precinct results exist, and at that point the cells are rebuilt or
dropped.

To get there the matcher learned four name forms these counties use:
- ordinal wards ("BERWICK 1ST WARD")
- one-word spellings of two-word municipalities ("BRIARCREEK" for Briar Creek, "Oilcreek", "Pinegrove")
- the municipality written second ("East Ward Emporium Borough", "East Shippen Township")
- "WARD 03 DIVISION 01"

Venango's "Sugarcreek Boro 1/4" is mapped to the 2020 district 01, as the join test established.

**One municipal line has moved.** Emlenton borough's Venango part is 1.74
km² of land in the current Census county subdivisions against 1.26 km² in
the 2024 ones, and Scrubgrass and Richland townships are smaller by the same
amount. Emlenton's exact cell follows the current line, so it is larger than
its 2020 district: 29% of it lies in the 2020 Scrubgrass district and 7% in
Richland's. A precinct follows its municipality, so the current line is the
one to expect in 2026. It also means the "lines have not moved" finding
above holds against the 2024 Census, not against the current one, everywhere.

### How the nine counties without boundaries were diagnosed

All nine were recorded in `arcgis_sources.json` under `not_yet` with the
measured 2020-VTD join rate and the reason: **Butler** (71%), **Mifflin**
(77%), **Forest** (78%), **Elk** (79%), **Potter** (84%), **Tioga**,
**Washington** and **Luzerne** (85%), **Perry** (87%). The diagnosis split
them cleanly in two, and the distinction is the useful part:

- **The polygons exist and the names are ambiguous** — Potter (Ulysses and
  Oswayo each have a borough and a township sharing one `NAME`), Tioga
  (Liberty, Tioga and Westfield, the same way), Forest (Tionesta), Perry
  (Liverpool). Every polygon is present; two to six precincts per county cannot
  be told apart by name. A county shapefile, or an area-based tie-break, would
  finish these.
- **The precinct map itself has moved** — Butler (Middlesex and Cranberry are
  cut by congressional district in 2020 and not in 2026; Butler City and Butler
  Township share a `NAME`), Mifflin (Lewistown was six wards and is now four
  named districts; Armagh's two were New and Old and are now East and West),
  Washington (180 polygons against 156 precincts — the county consolidated
  after 2020 and renumbered Canonsburg, East Bethlehem and Charleroi, which
  PASDA's copy of the county's own 2022 layer independently confirms, having
  the same 180), Luzerne
  (Dallas Borough's wards were North and South and are now 01 and 02, Kingston
  and Wilkes-Barre are renumbered, Hazle was cut by congressional district),
  Elk (the 2020 layer nests Ridgway, Highland and Jones precincts inside their
  townships). For these five the 2020 layer is the wrong map rather than a
  mislabelled one, and waiting for the county is the honest answer. Luzerne is
  also the one Clarity county besides Washington that ships no outlines of its
  own. Four of the five have since been answered by the county's own layer, the
  last of them Mifflin, whose portal turned out to hold the current map in a
  folder the service root does not show; Washington is the only one left.

**Washington deserves its own sentence**, being the largest county with results
and no geometry. It is not that the county has no precinct layer — it is that
the county will not serve it. Washington County, PA GIS is a real ArcGIS Online
organization (`washingtoncopa`, org `LgK9DpUhNjdU0HLy`) whose **public**
"Elections Precinct Map" web map names
`services2.arcgis.com/LgK9DpUhNjdU0HLy/.../Elections_Precincts/FeatureServer/0`,
and that service answers `Token Required`. The public map is a window onto a
private layer. The only public polygon layer in the organization is "Political
Polygons", which is 66 municipalities, not 156 precincts. That is a different
kind of negative from the other eight and the inventory now says so. The
November 14 sweep added a second, public copy of the wrong map rather than the
right one: PASDA republishes the county's own `Washington County Election
Precincts 202207`, 180 polygons, token-free — the same pre-consolidation
districting, now confirmed from two independent sources.

## The other 7 counties

Seven counties have no precinct results here, together **100,440 governor
votes — 2.0% of the statewide total**. Every one was re-probed on November
13, ten days after the election, and again on November 14, one county per investigator, and the table
says what each posts *now* rather than what it posted on election night. For
all seven the reason is that the county has not published precinct results at
all:

| County | votes | why it is not here |
|---|---|---|
| Columbia | 22,513 | the 11/3/2026 PDF is the county-wide summary; it runs Hart Verity, whose precinct reports it posted only for 2020 and the 2024 primary. `hart_pdf.py` reads both layouts and the map joins 42 of 42, so a 2026 precinct file is a one-line add |
| Bradford | 20,990 | its FINALDETAILREPORT is a two-page county-wide Election Detail Report |
| Venango | 18,147 | county-wide only for 11/3/2026; its precinct report (text PDF, parser-ready, map 44 of 44) came 20 days after each election 2023-2024, 47 after the 2022 general, but not for 2025 or the 2026 primary |
| Warren | 13,858 | county-wide summary; its per-precinct DocumentCenter files are sample ballots. Its precinct-level scans came ~3 weeks after each election since 2025, so watch for the 2026 one around certification week |
| Clarion | 12,882 | county-wide, and the county says results "can be viewed IN PERSON at the Clarion County Election Office". Its **boundaries are now here** — 41 polygons from the county's own org — so only the returns are missing |
| Wyoming | 10,440 | nothing below the county line yet; its hand-built per-precinct sheet (text PDF) came 3-73 days after each election 2022-2025, but not for the 2026 primary |
| Cameron | 1,610 | county-wide Electionware summary; it posted precinct files for the 2026 primary and Nov 2025, but for Nov 2024 the per-precinct scans came five months later (3/28/2025) |

All seven publish nothing below the county line this election. Warren, Cameron, Wyoming and Venango look likeliest to appear,
each having published precinct files in other cycles, and each has a path or
page recorded above to watch.

**December 1 re-check of the four counties still without results.** Nothing
below the county line from any of them.

- **Bradford:** the Elections page (`/302/Elections`) still ends at
  `DocumentCenter/View/1738`, the November 10 county-wide detail report.
  View/1743 through 1746 return 404. The per-municipality PDFs on that page
  (View/1626-1686) are numbered before the election, below 1718.
- **Clarion:** `SummaryReport2026.pdf` is unchanged (upload stamp 11/23), the
  county-wide report. Results by precinct are still "in person" only.
- **Columbia:** `/voter/index.php` lists the same `2026GeneralCertifiedResults.pdf`,
  the one-page certified summary. The archive page has no 2026 section.
- **Wyoming:** the 30 newest media uploads (through 11/30) are agendas, a
  budget and planning documents. The newest election file is still the 11/5
  unofficial rollup.

Together these four are 66,826 governor votes, 1.3% of the state. All four
have their boundaries here (Columbia on the state's 2020 districts), so each is
a results-only add when its file appears.

**December 4 re-check: the four counties without results, and the two without a current map.** Nothing new from any of them.

- **Bradford:** the Elections page still ends at `DocumentCenter/View/1738`,
  the November 10 county-wide detail report. View/1739, 1740 and 1742 are the
  2027 proposed budget, a CDBG design RFP and a public defender application;
  1741 and 1743-1762 return 404.
- **Clarion:** `SummaryReport2026.pdf` still carries its 11/23 upload stamp
  (county-wide). The archive page has no 2026 general entry.
- **Columbia:** `2026GeneralCertifiedResults.pdf` is unchanged (Last-Modified
  11/19, 77,275 bytes), still the one-page county summary.
- **Wyoming:** the only newer uploads are the 11/30 agendas and, on 12/4, two
  copies of one 8-page scan titled "November 2026": the commissioners'
  meeting minutes, not results. The unofficial 11/6 rollup is unchanged
  (Last-Modified 11/6).
- **Washington's map:** its GIS organization edited the public "Elections
  Precinct Map" web map on 11/24 and published a "Location Information
  Viewer" on 12/2, but the web map still draws `Elections_Precincts`
  (180 polygons, data last edited 2024-05-16, the pre-consolidation map), and
  the viewer has congressional, legislative, magisterial, school-district and
  municipal layers but no precincts. Its Clarity results still have
  `maptype 0` and no KML map. PASDA still has only `Election Precincts
  202207`.
- **Columbia's map:** the county's Enterprise portal (`gismaps.columbiapa.org`)
  still lists no services at its root and returns only Esri template apps for
  a precinct/election search. An ArcGIS Online search finds no Columbia
  County, PA precinct layer, and PASDA's four Columbia layers are unchanged
  (February 2024). The stand-in cells stay.
- The state's `Voting_Districts` layer is unchanged (last edit 2026-05-19).

**What the December 1 pass changed.** One county, Forest, and no number.

- **Forest now reads from its OFFICIAL precinct report**
  (`Official Precinct Report.pdf`, footer 11/19/2026 8:14 AM), transcribed by
  eye into `transcriptions/Forest.csv`. The file is an 18-page copier scan
  with no text layer: two pages per precinct, the statistics block and
  governor on the first, Congress (15th) and state House (65th) on the
  second. All three contests were transcribed with their Election Day /
  Mail / Provisional columns, plus registered voters, ballots cast by method,
  printed turnout, each table's Total Votes Cast and its undervotes.
- **Five checks, all exact.** Each row adds across to its printed TOTAL.
  Each column adds down to the printed Total Votes Cast. Total Votes Cast
  plus over- and undervotes equals that method's ballots cast, in all three
  contests separately, and the printed turnout equals ballots over registered.
  The nine precincts sum to the Department of State's Forest figures for
  every candidate and method in all three contests. And every precinct total
  equals the unofficial 11/6 file it replaces: the canvass changed no Forest
  number.
- **The state's congressional and legislative county figures** come from the
  same `GetCountyBreak` call `state_counties.py` uses for governor, with a
  different office and district id: officeId 11 / districtId 16 is the 15th
  Congressional District, and officeId 13 / districtId 137 is the 65th
  Legislative District. The district id is an internal number, not the
  district's own (districtId 15 is the 14th Congressional, 73 the 1st
  Legislative).
- **The unofficial rows are retired, not deleted.** `pdf_sources.json` moves
  Forest from `sources` to a new `superseded` key that records the old URL
  and why it changed, so `fetch_pdf.py` no longer writes a second Forest file
  for `build.py` to double-count. The old long and turnout files are in
  `snapshots/superseded/`.
- `fetch_transcribed.py` now writes a `turnout/` file for a transcription
  whose JSON says `"turnout": true`.

**What the November 26 pass changed.** Every fetcher was re-run, every
boundary layer re-downloaded and compared, and the four counties still
without results re-checked.

- **New snapshots:** Butler (all 16 files), Fayette, Lancaster, Lehigh,
  Mercer and Philadelphia. 50 of 63 counties now reconcile. Still off:
  Adams (5 of about 57 precincts posted), Bedford, Berks, Butler, Elk,
  Fulton, Jefferson, Lebanon, McKean, Mifflin, Northumberland, Perry and
  York. Nearly all of the gaps are provisional and late mail ballots in files
  posted before the canvass closed.
- **Venango added.** Its official precinct report adds a fifth vote-method
  column, "Undated Ballots". These are mail ballots with no handwritten date
  on the envelope. `electionware_pdf.py` now reads the column as "Mail
  (undated)", which `build.py` folds into mail; it is 0 in every governor
  row. 44 precincts, 133 contest totals checked, 0 off, exact to the state in
  every method. The change leaves the output of all 321 saved PDFs identical.
  The VTD config moved from `not_yet` to `sources` and joins 44 of 44.
- **Warren added, transcribed by eye** (`transcriptions/Warren.csv`). Its
  official precinct report is a 99-page copier scan with no text layer. OCR
  was tried and rejected: it dropped cells and put numbers in the wrong
  columns. The 33 governor tables were read by eye, keeping the Election Day
  / Mail-In / Provisional split, and held to three checks, all exact:
  - every row adds across to its printed Total;
  - every column adds down to its printed Total Votes, write-ins included;
  - the county sums equal both the county's own official county-wide report
    (`View/4047`) and the state, in every candidate and method, with each
    named write-in in the precinct where it was read.

  `fetch_transcribed.py` now carries a vote-method split when a
  transcription has one; Sullivan's totals-only file loads as before. The
  VTD config moved to `sources` and joins 33 of 33.
- **Luzerne now has its own precinct map.** Its Clarity election now names a
  map file, where it named none before, so `fetch_geo.py` writes it. The map
  has 188 polygons with the county's 2026 names ("Dallas Boro Ward 01", not
  the 2020 "DALLAS BOROUGH WARD NORTH"), and it joins 186 of 186, against
  184 for the state's 2020 districts. The VTD config is kept under a new
  `superseded` key in `arcgis_sources.json`, because both fetchers write
  the same file and the last to run wins. Luzerne's two Dallas fill cells
  are gone with it.
- **Washington's own precinct service is now public**, no longer "Token
  Required" (`services2.arcgis.com/LgK9DpUhNjdU0HLy/…/Elections_Precincts`).
  It is still the 180-district map from before the consolidation, data last
  edited 2024-05-16, so it cannot replace the stand-in cells for the 156
  precincts. The request for the current layer, or the 60-row crosswalk,
  still stands.
- **No other boundary layer changed.** All 65 precinct files were
  re-downloaded and fingerprinted, and only Luzerne's differed.
- **Still no precinct results** from Bradford (new document IDs are a
  budget, an RFP and a job application), Columbia (its "certified" file is a
  one-page county-wide summary), Clarion (county-wide only) or Wyoming (still
  its unofficial 11/6 file).
- `build_muni_cells.py` now deletes its own pre-results stand-in file once a
  county's real map joins every precinct. It removed Cameron's, Venango's,
  Warren's and Luzerne's.
- **The coverage map had been dropping small precincts.** Each county's
  polygons are thinned to fit a share of a fixed 3.5 MB budget, and a
  precinct smaller than the tolerance used to vanish. Adding two counties
  shrank every share, and 9 Westmoreland wards fell off the map.
  `build_coverage_map.py` now retries such a precinct at finer tolerances
  instead of dropping it. Every precinct in every county is drawn; the only
  pieces left out are a few 3- to 4-point slivers of multi-part precincts
  whose main part is drawn.

**What the November 24 pass changed** (the day after the 11/23 county
certification deadline). Every fetcher was re-run, then the seven
results-less counties were re-probed.

- **New snapshots.**
  - Clarity: Allegheny, Beaver, Crawford, Fayette, Westmoreland and York.
  - Live Voter Turnout: Bucks, Chester, Lehigh and Northampton.
  - Others: Montgomery, Lancaster, Dauphin, Philadelphia and Berks.
  - PDFs, all marked OFFICIAL: Clearfield, Clinton, Franklin, Juniata and
    Tioga. Snyder's new file still says UNOFFICIAL.
- **Five PDF counties replaced their file with the official one under a new
  name, and the old URL died.** These are Blair, Carbon, Centre, Potter and
  Schuylkill. On Revize hosts a dead link now **302s** to `cms*.revize.com`
  and then 404s, so it looks like a redirect rather than a 404. Each new URL
  is in `pdf_sources.json`, and all five reconcile exactly. Blair's official
  file has a TOTAL column only, so Blair loses its vote-method split. Potter's
  official file is off its numbered counter.
- **Forest** posted its official per-precinct report as an image-only scan.
  Read by eye, it matches the state, and it has the eday/mail/prov split. No
  parser reads it, so the unofficial rows stay for now.
- **Greene's** CountySuite app returned "Database Error" on every page, which
  looks like an outage. The 11/13 rows stand.
- **`pdf_sources.json` gained a `notes` section.** Every key under `stale` is
  marked "behind the canvass", and county notes had been filed there, so
  counties that reconcile exactly were reported as behind. Now only Butler,
  McKean, Mifflin and Northumberland remain in `stale`.
- **The coverage map's statewide denominator** is now read from the state's
  cached county totals. It had been a constant from 11/11, 4,994,008.

The seven counties without precinct results:

| County | Found 11/24 | Status |
|---|---|---|
| Cameron | `2026 OFFICIAL RESULTS BY PRECINCT BY GROUP.pdf`, a 10-page Electionware text PDF dated 11/23, on the *official canvass* page | **Added.** 10 precincts, 30 totals, 0 off. Exact to the state in every method (537 / 1,043 / 31). The VTD config moved from `not_yet` to `sources` and joins 10 of 10. Removed from `build_muni_cells.COUNTIES` and `nomap_precincts.json` |
| Venango | `2026 General Official precinct Results.pdf` in the archive, 176 pages, OFFICIAL, 11/17 | **Not added: needs a reader change.** A new fifth method column, "Undated Ballots", breaks `electionware_pdf.py` (0 rows). A scratch sum of the governor rows matches the state exactly in every method, and the Undated column is 0 throughout. See `NEEDS_READER['Venango']` |
| Warren | `DocumentCenter/View/4048`, 99-page image-only scan, 11/19 | **Not added: needs transcription,** as Sullivan did (33 precincts × 3 pages) |
| Columbia | `2026GeneralCertifiedResults.pdf`, 11/19 | County-wide summary only, one page |
| Clarion | `SummaryReport2026.pdf`, re-uploaded 11/23 | Marked "OFFICIAL … COUNTYWIDE", county-wide only |
| Bradford | Nothing. New ids 1739-1742 are a budget, an RFP and a job application | No results file |
| Wyoming | Nothing since the 11/5 rollup | Its tally has come as late as 73 days out |

Cameron's old stand-in cells file, `geo/Cameron_cells.geojson`, is left in
place, because this pass deletes no files. `build_coverage_map.py` now skips
any pre-results stand-in for a county that has a precinct map. You can delete
the file. **The state has not certified statewide.** There is no fixed date,
and it has historically come in mid-December, so the state's county totals
can still move. Run a final reconciliation pass once the Department of State
publishes its certified totals.

**What the November 14 pass changed.** All eight watch points were re-read
and seven are exactly as they were on the 13th: no Cameron precinct summary,
no Columbia 2026 file below the county line, nothing new in Venango's
archive, Warren's DocumentCenter still ending at 4040 (4041-4080 all 404 on
GET), no new Wyoming upload, nothing on Clarion's page. Bradford has one new
file, DocumentCenter `1738/FINALCOUNT_NOV10DETAIL`, and it is the same
two-page county-wide Election Detail Report as 1737, run again on 11/10.

The eighth came in, and it came in by changing the method, not the source.
**Sullivan is now here, transcribed by eye.** Its 15 per-precinct scans were
always legible — what failed was OCR, which returns plausible wrong digits,
and a county here is only believed once it reconciles, so guessed digits were
worse than no county. Read by a person instead, and held to a stricter test
than any parsed county gets:

- **Every column, not just governor.** All nine choices across the three
  contests on Sullivan's ballot — governor, Congress, and the State House —
  sum *exactly* to the county's own 11/13 Statement of Votes Cast for "All
  Precincts", and that report's governor rows equal the Department of
  State's figures for Sullivan exactly, vote method included. 135 numbers,
  nine independent sums, zero off.
- **A cross-contest check per precinct**, which catches what a column sum
  cannot — two errors in one column that cancel. In every precinct the
  governor and congressional ballots agree to within four votes, and Meuser
  runs ahead of Garrity in all fifteen, so a single transposed digit (56 read
  as 65) would stand out even where the column still balanced.
- **Read by name, not by position.** The screens sort each contest by
  votes, so Eagles Mere and Laporte Borough list Shapiro above Garrity.
  Copying the rows in order would have swapped them and still summed
  correctly — which is exactly the kind of error the per-precinct check
  exists to catch.

The transcription lives in `transcriptions/Sullivan.csv` beside a
`Sullivan.json` that records the source, the method, and the county's own
totals; `fetch_transcribed.py` refuses to write the long file unless every
column still sums to them. All 16 scans are snapshotted under
`snapshots/Sullivan/`. And with results to join against at last, the state's
2020 VTD slice for Sullivan was taken: 15 polygons, **15 of 15 joining** once
`muni_label` told Laporte Borough from the Laporte Township around it (the
Census names both LAPORTE) and two `name_sub` rules turned the Census's
`CHERRY PRECINCT BERNICE` and `COLLEY PRECINCT LOPEZ` into the county's
`BERNICE PRECINCT` and `LOPEZ PRECINCT`. Sullivan is the first county here
with both results and boundaries that the folder had written off for both.

**A second look at the six, for anything missed.** Re-reading the same
pages is how this folder kept being wrong, so on November 14 six of the
seven results-less counties (Cameron, Clarion, Columbia, Venango, Warren and
Wyoming; Bradford was read the same day) were checked through channels not tried before.
Nothing below the county line turned up, but three things were worth finding:

- **Venango has a second domain nobody swept.** Its results file lives on
  `venangopa.us`, and that domain also carries `gis.venangopa.us`, linked from
  the county home page. The geometry sweep probed `venangocountypa.gov`
  only. The host is real (no wildcard) and is a WorldView Solutions
  ParcelViewer of about 2009 with no map services behind it, so it holds
  parcels and no precincts. A county can have more than one domain, though,
  and its results host and its GIS host can share the one nobody looked at.
- **Venango's results file answers only over plain HTTP.** An https request
  fails at TLS with no status at all, which reads exactly like a missing file
  — the same trap as PASDA's certificate chain.
- **Wyoming's watch query was too narrow.** `search=precinct` misses some of
  the precinct tallies it is meant to catch. The newest uploads are listed
  instead now, and since 11/5 they are all agendas. *Corrected 11/15:* the
  example first given here was wrong. `2024-official-tally.pdf` (11/12/2024)
  is the county-wide "All Precincts" Dominion rollup, not a precinct file;
  2024's precinct file is `2024-OFFICIAL-PRECINCT-Presidential.pdf`, which
  `search=precinct` does catch. The real miss is 2025: both that year's
  precinct files are named `…Totals` — `2025-Municipal-Primary-Totals.pdf` and
  `2025-Municipal-Totals-v2.pdf` — with neither "precinct" nor "tally" in
  the name, so the conclusion stands on a different example.

What came back empty, recorded so it is not repeated: no county Esri
organization among Clarion, Wyoming, Cameron and Venango holds a results
layer or dashboard — every election-shaped item is districts or polling
places; no local outlet turned up a precinct table for any of the six; no
Wyoming upload since the 11/5 rollup; Columbia's file still stamped 11/13;
Warren's DocumentCenter still ends at 4040, now checked through 4130. The
Internet Archive went offline partway through, so whether Warren or Clarion
posted and pulled a file was not checked. Clarion is the one county here
that has said in writing it will not post: results "can be viewed IN PERSON
at the Clarion County Election Office", and its archive is county-wide back
to 2015 bar one 2020 precinct report, so a records request is likelier to
work than waiting.

**What the November 13 re-probe changed.** Ten counties were re-probed, one
investigator each, and two came in — the other eight were confirmed rather
than merely assumed, which is the point of doing it one county at a time.

- **Montour is now here.** It had posted on 11/12, and the reason it read as
  empty is worth keeping: the county's results page has a "Current Election
  Results" block of three **fixed-GUID** files that are overwritten each
  election, and the dated archive below it still ends at the May primary.
  November went into the slot, not the archive. 15 precincts, 45 contest
  totals checked, 0 off, reconciling to the state exactly at 6,956. Because
  that URL will one day serve a different election's numbers, the snapshot
  under `snapshots/` is the only durable copy.
- **Lycoming is now here, and the note that kept it out was wrong** — see
  *One stem is not an archive* below. At 40,451 votes it was the largest
  county missing.
- **Venango has posted something at last**, though still county-wide: a
  2-page Electionware summary at `venangopa.us/vcresults/ElectionDay.pdf`,
  stamped 11/13 4:38 AM and linked from the county home page. Note it is on a
  *different host* from the county site, so the 502-without-token rule
  recorded below does not apply to it.
- **Columbia's site record was wrong.** `ww17.columbiacounty.org`, carried in
  `county_sites.csv` until now, is a **parked domain** — an ad page whose
  only real content is a "Do Not Sell My Personal Information" link — and
  Wayback shows it was a 1990s chamber-of-commerce site that was never the
  county. The county is `columbiapa.org`. The results URL in that row was
  right all along; only the site column was wrong.
- **Two more sample-ballot traps confirmed.** Bradford's DocumentCenter ids
  1626-1686 are one PDF per precinct, named for all 61 precincts, and are
  ballot faces with empty ovals. Warren's 3989-4022 are the same thing. In
  both counties the per-precinct *naming* is real and the per-precinct
  *results* do not exist.
- **Sullivan got worse, not better**: a county-total scan was added and Forks
  re-posted, making 16 files, and `pdftotext` still returns zero
  non-whitespace characters on every one of them. Four are now 1-bit fax
  scans rather than JPEG screenshots — a format change, not a text layer.
- **Wyoming has the best watch signal of the eight.** It publishes a separate
  hand-built per-precinct tally in most cycles (2022, 2023, 2024, 2025), 3 weeks to
  2.5 months after the election, and its WordPress media endpoint
  `/wp-json/wp/v2/media?orderby=date&order=desc` surfaces an
  upload before the page links it. Against that, it posted only the rollup
  for the 2026 primary. *Checked file by file on 11/15:* the tallies are
  Excel sheets printed to PDF **with a text layer** — one row per district,
  one sheet per contest — so unlike Cameron's and Warren's scans they need
  a small reader, not transcription. Each lag, from upload dates: 2022
  general 22 days (11/30), 2023 primary 6 (5/22), 2023 municipal 22
  (11/29), 2024 primary 48 (6/10), 2024 general 73 (1/17/2025, 12 pages,
  its presidential column summing to the certified 4,680 / 10,222), 2025
  primary 3 (5/23), 2025 general 17 (11/21). The 2026 primary had none,
  and none has come for 11/3/2026. Being hand-typed, the district names drift
  between years ("Factoryville Boro Wards 1" in 2024, "Nicholson Borough at
  Large" and "Nicholson Towhsip" in 2025). Against the county's own 28-polygon
  layer, 26 of 28 join as typed in each year, and three fixes —
  `Wards`→`Ward`, drop ` at Large`, `Towhsip`→`Township` — make both years
  **28 of 28**. A 2026 sheet will need its own check rather than those fixes
  carried over blind.
- **Venango's 2024 general precinct file was there all along, under a date.**
  *Checked file by file on 11/15.* The folder had said 2024's precinct
  report was `2024 Precinct Summary Report - with write-ins.pdf`; that file
  is the **April primary** (printed 5/13/2024). The general's is
  `11 25 2024.pdf`: 837 pages, an Electionware "Summary Results Report"
  marked UNOFFICIAL and run once per precinct, printed 11/25/2024, a week
  before the 12/2 official summary. Its sibling `11 25 2024 summary.pdf` is
  the county-wide run. Both are text PDFs. The parser reads the precinct
  file as it stands (44 precincts, 356 totals checked, none off), and every
  party candidate's precinct sum equals the official 12/2 county summary.
  Precinct reports by election, from their print stamps: 2022 general
  12/19/2022 (47 days; uploaded 12/20 per the filename), 2023 primary 6/5
  (20), 2023 municipal 11/27 (20), 2024 primary 5/13 (20), 2024 general
  11/25 (20). **None for 2025's primary or general or the 2026 primary**,
  which got only the county-wide "Election Summary Report - w/Write-in
  Names". The pattern, if it holds, puts a 2026 file around **11/23** —
  but the last three elections broke it. Last-Modified cannot date
  uploads: every file in the archive reads 7/30/2026, a site migration.
- **Venango's 2022 governor race reconciles to the vote**, once the footer
  fix is in (see *And one that was correctly refused* below). Its
  precinct file sums to the state's county figure for every candidate and
  every vote method: Shapiro 7,777 (5,153 / 2,600 / 24), Mastriano 12,741,
  Hackenburg 220, DiGiulio 81, Soloski 100. That is the closest precedent
  for 2026, and before the fix it had parsed with 88 of 180 totals off.
- **Venango's boundaries are ready.** The state's 2020 VTD slice joins
  **44 of 44** against the precinct names of all five reports, as typed,
  with one rename. The layer has Sugarcreek districts 01, 02, 03 and 05
  and no 04, and the county reports "Sugarcreek Boro 1/4", so district 01
  is the merged precinct. Its 2020 population of 1,761 against about
  1,190 for 03 and 05 fits two districts. Config in
  `not_yet.Venango.join_tested.ready_config`; no `muni_label` needed.
  When a file comes, keep the precinct run apart from the county-wide run
  of the same title: the county-wide one parses to 0 rows rather than
  wrongly, but only the per-precinct run says a precinct name under the
  date.
- **Columbia's 2024 general really was county-wide, and its vendor is Hart,
  not Dominion.** *Checked file by file on 11/15.* The 2024 general has two
  results files, both county-wide, both uploaded 11/20/2024:
  `1152024General.pdf` (2 pages, Election Summary Report, 11/13) and
  `1152024electionsummary.pdf` (4 pages, an image-only scan of the
  county-wide Election Detail Report, "42 of 42 Precincts Reporting").
  Wayback has seen exactly the 13 files the archive lists for 2024, so no
  precinct file was posted and pulled. The 152-page `…PRIMARYOFFICIALd.pdf`
  for 2025 is the same county-wide Detail Report, long only because a
  municipal primary has hundreds of local contests. The reports are **Hart
  Verity** (Registered Voters … - Total Ballots, ED / A / P columns, times
  in Pacific), which this folder had been calling Dominion. Columbia has
  posted precinct results three times in seven years:
  - 2020 primary: Statement of Votes Cast, 188 pages, 6/18/2020 (16 days)
  - 2020 general: **Precinct Detail Report**, 126 pages, 11/13/2020 (10
    days) — one section per precinct, every contest, with ED / A / P / M/O
    columns. Its sums match the county summary exactly (Biden 10,532, Trump
    20,098, Shapiro 11,690 for attorney general).
  - 2024 primary: **Statement of Votes Cast**, 26 pages, 5/23/2024 (30
    days) — precincts as rows and candidates as columns, with registration
    and turnout, and its own total row. Biden 2,964 matches the official
    summary.

  Nothing for 2021, 2022 (a governor year), 2023, the 2024 general, 2025 or
  the 2026 primary. All are text PDFs, and on 11/15 no parser here read
  either layout: the Dominion readers and `electionware_pdf.py` returned 0
  rows, and `fetch_hart.py` reads only the one-precinct-per-file Precinct
  Summary that Union posts. **`hart_pdf.py` now reads both** (see *A Hart
  reader, built before the file it is for* below), so a 2026 precinct file
  from Columbia is a one-line add to `pdf_sources.json`.
- **Columbia's boundaries are ready.** The state's 2020 VTD slice has 43
  polygons; with `muni_label` (which tells Benton and Catawissa boroughs
  from their townships) they join **42 of 42** precincts in both the 2020
  general and the 2024 primary. The 43rd is `420370335P1`, a zero-population
  sliver of Schuylkill's Ashland Borough that crosses the county line, and it
  has no voters to join, like the Emlenton piece in Clarion's slice.
  Config in `not_yet.Columbia.join_tested.ready_config`.

**What the November 12 re-probe changed.** One county came in and the rest
were confirmed rather than merely assumed:

- **Jefferson is now here** — see *A redaction that is only a subtraction*
  below. It was the one county written off for redacting its own data, and
  the redaction turned out to be recoverable.
- **Armstrong is now here too, and was never county-wide** — see *The file
  the page leads with is not the file* below. The note in this folder said
  the county "posts a county-wide Election Summary Report only", and that was
  a statement about one file rather than about the county: the page opens
  with `totals.pdf`, which really is just the roll-up, and then links 62 more
  files one municipality at a time, which are the precinct reports. Nobody
  followed the links. It cost nine days and 24,000 votes.
- **Venango cannot be guessed at.** Its archive names files inconsistently
  year to year, so the obvious move is to construct the 2026 URL from the
  2025 one. That cannot work: the document server answers 502 to any deep
  link without the `?t=` timestamp the page itself supplies, including to the
  2025 file that is definitely there. Only what the page links can be
  fetched, and the page links no 2026 general.
- **Sullivan's scans were put through OCR and it failed.** The per-precinct
  files are clean, legible screenshots of the Dominion results table —
  Cherry Township reads Garrity 304, Shapiro 186, Krawchuk 9 to the human
  eye. Tesseract will not read the vote column: the dotted row leaders wreck
  `--psm 6`, and cropping the column and upscaling it returned two digits out
  of nine at zero confidence. Since a county here is only believed once it
  reconciles to the vote, guessed digits are worse than no county, so
  Sullivan stays out. It is 2,670 votes.
- **Confirmed county-wide this week, with the file read rather than the page
  skimmed**: Cameron (`CAMERON_ENR REPORT.pdf`, a
  3-page Summary Results Report), Clarion (4 pages, headed "COUNTYWIDE
  INCLUDING WRITE INS"), Columbia (1 page), Lycoming and Wyoming (both a
  one-page "All Precincts" rollup of the Dominion report — Wyoming's is even
  titled "Statement of Votes Cast by Geography", which is the precinct
  report's own title restricted to a single row).

The fifty-nine that are here were read by seventeen different systems:

| System | Counties | Fetcher |
|---|---|---|
| ES&S Electionware PDF | 26 | `fetch_pdf.py` |
| Clarity / Scytl | 13 | `fetch_results.py` |
| Live Voter Turnout | 4 | `fetch_lvt.py` |
| Dominion SOVC PDF | 3 | `fetch_pdf.py` |
| Dominion SOVC cross-tab PDF | 1 (Carbon) | `fetch_pdf.py` |
| Dominion SOVC cross-tab, by counting group | 1 (Jefferson) | `fetch_pdf.py` via `sovc_crosstab_grouped.py` |
| Dominion Election Summary Report, one PDF per precinct | 1 (Armstrong) | `fetch_pdf.py` via `dominion_summary_pdf.py` |
| Enhanced Voting JSON API | 1 (Lancaster) | `fetch_enhanced_voting.py` |
| county GIS open data | 1 (Montgomery) | `fetch_montco.py` |
| CountySuite HTML | 1 (Greene) | `fetch_countysuite.py` |
| the county's own app | 2 (Dauphin, Monroe) | `fetch_dauphin.py`, `fetch_monroe.py` |
| Esri feature layer | 1 (Berks) | `fetch_arcgis.py` |
| Dominion "by Portion" in an Esri layer | 1 (Bedford) | `fetch_arcgis.py` |
| SSRS report | 1 (Fulton) | its own reader |
| Hart PDFs, one per precinct | 1 (Union) | `fetch_pdf.py` |
| Philadelphia's own app | 1 | `fetch_philly.py` |

Nothing in that list was predictable from the county's size or its vendor. The
sections below are how each was found, including the ones that were found by
being looked for in the wrong place first.

### The file the page leads with is not the file

Armstrong sat in this folder's "checked and ruled out" list for nine days with
a note that read: *posts a county-wide Election Summary Report only -- the
Dominion two-pager at `electionresults/unofficial/totals.pdf`*. Every word of
that was true, and the conclusion drawn from it was wrong, because it is a
statement about one file and was filed as a statement about a county.

The county's results page opens with a link captioned "Total Precinct
Results". That is `totals.pdf`, and it is the county-wide roll-up. Below it,
the page lists **62 more links, one per municipality** — Apollo Borough,
Applewold Borough, Atwood Borough, down to Worthington Borough — and each of
those is a real precinct report. The note was written from the file the page
leads with. Nobody followed the links underneath it.

The lesson generalizes to everything still in that list, and it is now written
at the top of `NOT_PRECINCT` in `build_inventory.py`: **a county-wide file
sitting beside a precinct file proves nothing about the county, only about
that file.** Read what a page links, not the document it opens with. The
county-wide file is usually first because it is the one most visitors want.

There is a second half to it worth keeping too. The `official/` tree has the
same 62 links, and as of November 12 every single one is still the one-page
placeholder reading "No results reported. Please check back soon!" — so the
page that a human would call authoritative is empty, and the "unofficial" one
is the only place the numbers exist. Checking only the official path would
have found nothing on either date.

#### A summary report is not a Statement of Votes Cast

What those 62 files hold is not the report any reader here already knew. It is
the Dominion **Election Summary Report** — the same county-wide summary that
Lycoming posts and that this folder rejects as too coarse (Columbia's and
Cameron's county-wide files look alike but come from Hart and Electionware)
— run once per precinct, with the precinct named only inside the
report's own filter sentence:

    Summary for: All Contests, Apollo Borough, All Tabulators, All Counting
                              Groups

So `dominion_summary_pdf.py` reads the filter line rather than a section
heading, and refuses a file whose filter says "All Districts", which is how
the same parser cannot be fooled into accepting the roll-up. Three further
things in the layout are worth naming:

**A candidate's name wraps around its own numbers.** The ticket is wider than
its column, so the row is set as three lines with the votes in the middle:

    STACY GARRITY/JASON
                            REP               178     14            0      192
    RICHEY

Reading the label as the text left of the first number gives "REP". Taking
the line above gives "STACY GARRITY/JASON" and silently loses "RICHEY". What
resolves it with no rule about how many lines a name takes: this is a table,
and a table sets a cell vertically centered against its own row, so every
loose line of text is attached to the **nearest** numeric row. The line above
and the line below land on the same candidate; a name that fits on one line
leaves nothing loose; a three-line name would work unchanged. The one row that
must be kept out of that contest is "Total Votes", which sits directly under
the last candidate and would otherwise be equidistant from its wrapped
surname every time.

**Write-ins are inside the contest total.** Each contest prints a second,
unheaded table of write-in choices below "Total Votes", and those votes are
already *in* that total — Apollo's congressional race prints 214 + 175 = 389
for its two candidates against a total of 390, the difference being one
scattered write-in. A reader that treated the write-in table as separate would
report every contest in the county one or two votes short.

**The precinct name wraps too**, because it is inside a sentence rather than
in a field, so the filter line is joined until it reaches its closing "All
Tabulators" before the name is taken out of it.

The check is the usual one and it is not internal: 62 files, 558 contest
totals held against the report's own "Total Votes" line per vote method, none
off — and the county sums to Garrity 14,483 / 920 / 24, Shapiro 5,920 / 2,205
/ 21, Krawchuk 394 / 32 / 1, which is exactly the nine figures the Department
of State publishes for Armstrong.

One detail nearly cost the county a second time. The per-precinct files are
stamped from 2:11 PM, and the county-wide roll-up that matches the state is
stamped 4:07 PM — so the precinct set looked like it predated the provisional
ballots, and a precinct file short by 46 provisionals would have been
unusable. It is not: the stamps across the 62 run from 2:11 PM to 4:07 PM,
each precinct's file having been regenerated when that precinct's provisionals
were added. Reconciliation is what settled it, not the stamp on the first
file.

### One stem is not an archive

Lycoming was the largest county missing from this folder — 40,451 governor
votes — and the note that kept it out was a generalization from a sample of
one. It read: *every file in its `PreviousResults/` archive is county-wide
too*. That conclusion came from opening `2024GEOfficial.pdf`, finding a
2-page, 16 KB "All Precincts" rollup, and extending it to the archive.

The archive uses **four filename stems per election**, not one:

| stem | what it is |
|---|---|
| `{year}{GE,GP}Official.pdf` | the All Precincts rollup — the one that was checked |
| `{year}{GE,GP}Precinct.pdf` | **the per-precinct report** |
| `{year}{GE,GP}SOVC.pdf` | the same data as a precinct × candidate cross-tab |
| `{year}{GE,GP}VR.pdf` | voter registration |

`2026GEPrecinct.pdf` is 27 pages, 80 precincts, Dominion "Official Results by
Precinct" in the Choice / Votes / Vote % / ED / MI / PR layout `sovc_pdf.py`
has read since the first week. It parses at 242 contest totals checked, 0 off.
No parser work, no discovery problem — the file had been sitting at a
predictable path, beside the one that was opened, since 11/10.

Two things compounded it, and both are worth knowing about this host:

**It answers 403 to a default user agent**, on URLs that exist. An earlier
probe of `2026GEOfficial.pdf` and `2026GEUnofficial.pdf` recorded them as
404s; `2026GEOfficial.pdf` was there. `download()` already sends a browser UA,
so the fetcher is unaffected — but a quick `curl` check of this county will
lie to you.

**The archive page's own links for the 2026 row point at the site root**
rather than at `PreviousResults/`, while every earlier year's row points at
the folder. Both paths serve the file. It is a CMS slip, not a move, and the
folder form is used here because it is the one the rest of the archive uses.

The lesson is the same one Armstrong taught from the other direction, and the
two together are why this folder now states it twice: **what one file in a
directory is tells you about that file.** Armstrong's page led with a rollup
and hid 62 precinct files under it; Lycoming's archive led with a rollup and
hid a precinct file beside it under a different stem. In both cases the
recorded note was a true sentence about a document, filed as a false sentence
about a county.

### Armstrong's boundaries came free with its results

Armstrong had been searched for geometry and had none: no ArcGIS Server on any
`armstrongcounty` host, no ArcGIS Online organization, nothing in the
statewide feature-service sweep. The honest fallback would have been
municipality cells, since 56 of its 62 precincts are a whole municipality.

It did not need them. The Department of State's 2020 VTD layer holds **exactly
62 polygons for Armstrong against exactly 62 precincts polled in 2026**, and
after three spelling rules every one joins — 62 of 62, the only county here to
reach a complete join on that layer. All three rules are the county writing a
name shorter than the Census does, not a boundary that moved:

| 2020 VTD | 2026 precinct | what it is |
|---|---|---|
| `KISKIMINETAS DISTRICT HORRELL` | Kiski Township-Horrell | the township's full name against the one the county uses |
| `KISKIMINETAS DISTRICT ORCH.HILLS-NORTH` | Kiski Township-Orchard Hills North | "Orchard" abbreviated to fit the column |
| `GILPIN DISTRICT 02 DIVISION SCHENLEY` | Gilpin Township-#2 | a district's lone division, which needs no name of its own |

The county's own polling-place list confirms the 62 independently: 56 polling
places for 62 precincts, several shared between two (East Franklin's east and
west vote in one church, Gilpin's two districts in one firehall, Hovey
Township and Parker City in one community building), and not one municipality
in it that is absent from the 62.

Armstrong also found a real bug in the municipality labeler. The 2020 layer
has no municipal-type field, so the type is fetched from the Census
county-subdivision layer and inserted where the municipality's name ends —
which is correct for Luzerne, where "WILKES-BARRE WARD 01" exists in both a
city and a township. Parker is a *city* whose Census subdivision is named
"Parker" and whose voting districts are already called "PARKER CITY WARD 01",
so inserting the type produced "PARKER CITY CITY WARD 01". `muni_namer` now
leaves a name alone when the type is already sitting exactly where it would
have been put.

### A redaction that is only a subtraction

Jefferson was the one county here ruled out not for publishing too little but
for publishing it censored. Its Statement of Votes Cast is a real
precinct-level report, and 404 of its cells read `****`, against a legend
saying "**** - Insufficient Turnout to Protect Voter Privacy". The note in
this folder concluded that "even parsed it could not reconcile to the vote",
and left the county out.

That was wrong, and the reason is visible in any four lines of the file:

    Beaver Township   Election Day      31       155
                           Mail-In    ****      ****
                       Provisional       0         0
                             Total      39       157

**The report withholds the parts and still prints the Total.** Shapiro's
withheld mail figure is 39 − 31 − 0 = 8, and Garrity's is 157 − 155 − 0 = 2.
A precinct's totals were therefore never in doubt at all, and a withheld part
is plain arithmetic as long as it is the only one missing for that candidate
— which it always is here, because the rule that hides a cell triggers on one
small bucket at a time. All 200 withheld cells in the contests this folder
carries were recovered that way, and none had to be guessed.

The proof that the arithmetic is right is not internal. Jefferson's recovered
splits are **9,336 / 717 / 19** for Garrity, **3,394 / 1,308 / 18** for
Shapiro and **254 / 30 / 2** for Krawchuk, and the Department of State
publishes exactly those nine numbers. A subtraction that was wrong anywhere
would have to be wrong in a way that cancels across three candidates and
three vote methods.

Reading the file at all needed `sovc_crosstab_grouped.py`, a sibling of the
reader written for Carbon. The layout is the same rotated cross-tab, except
that Dominion can break each precinct out by counting group, which turns one
row into four. Handed that, the ungrouped reader returns four "precincts"
called Election Day, Mail-In, Provisional and Total, each holding the whole
county — so the two shapes are told apart in `fetch_pdf.py` before either is
called, on whether the file has indented counting-group lines at all. Carbon
has none and Jefferson has 828.

Two things in that file are worth knowing for the next county that posts one.
The county's closing total, `Jefferson County - Total`, is printed as a
**single ungrouped line** with no counting-group rows under it, so a reader
that only looks inside groups never sees it. And Dominion emits an empty
`Cumulative` group in every contest, zero in every cell, which *is* grouped —
so a check that takes "the last total-looking row" compares every column
against zero and reports the parser as broken when it is right. Both are
handled, and both produced exactly that false alarm first.

With the results in, the county's boundaries followed: its `not_yet` note
said the state's 2020 voting districts could serve but there was nothing to
join-test them against. There is now, and they join 37 of 38.

### "arcgis" meant two different things

`probe_vendors.py` reads "arcgis" off any `arcgis.com` link on a results page,
and for the four counties it tagged, that link was a parcel viewer or a
find-your-representative map rather than results. Resolving each app's item
config confirmed it: Bucks's was "My Elected Representative", Wayne's a
"Parcel and Address Viewer". So the tag was wrong about those four — but not
about the technology. Berks runs a genuine results dashboard on exactly that
stack and it is the best source here (above). The lesson is the opposite of
what those four suggested: when a county's results page *is* an ArcGIS
dashboard, that is a win rather than a dead end, and worth resolving to the
feature service behind it. What the four actually publish:

- **Bucks** → Live Voter Turnout, now fetched (304 precincts).
- **Lebanon** → an Electionware precinct report, now fetched (60 precincts).
  Its results page offers both a county summary and a "General Precinct Level
  Summary Report"; only the second is per-precinct.
- **Wayne** → a Dominion "Statement of Votes Cast by Precincts", now fetched
  (35 precincts).
- **Carbon** → posts a Statement of Votes Cast after every election, which
  `sovc_pdf.py` would read, but the 11/3/2026 one was not up as of November 11.
  Its newest posted precinct file is the November 2025 municipal.

Two more counties came in the same way, from dashboards the user found, and
both are in `arcgis_sources.json`:

- **Clearfield** publishes a "2026 Voting Precincts" layer on its own ArcGIS
  Server — 63 precinct polygons and the polling places, and **no results layer
  anywhere on the host**. Boundaries are worth taking on their own, so
  `fetch_arcgis.py` supports a `geometry_only` source: the county shows as
  `precinct_level=boundaries only` and the geometry is ready for whenever its
  results appear. Its certificate is a valid Sectigo one served without the
  intermediate that signs it, which `urllib` and `curl` both reject; rather
  than skip verification, the fetcher reads the issuer URL out of the
  certificate's own AIA extension, walks that chain up to a public root and
  verifies normally.
- **Bedford** runs the identical Esri solution to Berks — same dashboard, same
  `ElectionResults_dashboard` service, so one line would fetch it. But what is
  published is the **2022** election (Mastriano/Shapiro, plus the 2022
  primary) with no election or date column to filter on, and its public
  "Voting Precincts" layer returns zero features. Recorded under `not_yet`
  with its item id, to re-check once Bedford publishes 11/3/2026. Re-checked
  in the sweep below and still 2022: its layer's Shapiro total is 4,721
  against the state's 4,570 for 11/3/2026, and it carries both a "Governor"
  (the primary) and a "Governor and Lieutenant Governor" (the general) with
  no column that separates them.

**An Experience is not a Dashboard, and that matters.** A *Dashboard*'s config
names only web maps and those are usually `403` on `/data`, which is the dead
end above. An **Experience Builder** app is different: its item config is
public and lists the feature service URLs outright —

    arcgis.com/sharing/rest/content/items/{id}/data?f=json

Centre's results page links one, and reading its `/data` gave
`services3.arcgis.com/HDjl48g0Y109Q9wX/.../PrecinctStats/FeatureServer/0` in
one request — 87 precinct polygons carrying the results, the turnout and a
`VotingType` field of InPerson / Mail / Provisional. It sums to **exactly**
what Centre's PDF does, so it is the same election-night snapshot and does not
close that county's canvass gap; its value is that it is the only **geometry**
Centre publishes, and the PDF route brings none.
So the order to try is: Experience config, then the org search above, then give
up on the dashboard.

**Centre's geometry is now taken**, from `ElectionResults_gdb/FeatureServer`
layer 0 in that same organization, which carries a `join_` field spelling the
precinct exactly as the results file does — "40 BURNSIDE TOWNSHIP", number
prefix and all — so all 87 polygons join on the nose. Layer 1 of it is the
results table described above, and the fact that it agrees with the Electionware
PDF to the vote (34,292 Shapiro) is what proves the PDF parse and puts Centre's
shortfall against the state squarely on canvass timing.

McKean has an "Unofficial Election Results Viewer" too, but on its own on-prem
portal at `gismaps.mckeancountypa.org`, which times out from here; its ArcGIS
Online org holds only an `ElectionGeography_public` layer. Its PDF is the
better route and is what was added — **and that `ElectionGeography_public`
layer is now McKean's boundaries**, all 42 of them joining.

### Counties checked and ruled out

Recorded in the inventory so the next pass does not spend the time again.
Columbia and Lycoming post a county-wide Election Summary Report
only, Monroe's linked PDF is an Act 88 mail-ballot notice, and Chester's
DocumentCenter export is a 2024 director's report. Three more came out of the
browser sweep:

- **Bradford** — its `FINALDETAILREPORT` is a two-page county-wide "Election
  Detail Report" with an ED / A / P / MI split and "61 of 61 Precincts
  Reporting", and no precinct sections at all. *Checked against 2024 on
  11/16:* the county has never posted a precinct file. Its elections page (an
  October 2025 Wayback capture) lists one results file per election back to
  2006, and both 2024 files are county-wide: the primary (`View/358`, an
  11-page Election Summary Report) and the general (`View/914`, a 4-page
  Election Detail Report). The 60- and 86-page files from 2023 and 2025 are
  long only because of local contests; precinct names appear in them only
  inside contest titles ("SAYRE BOROUGH WARD 1 JUDGE OF ELECTIONS").
- **Warren** — `DocumentCenter/View/4040` is a three-page county-wide Election
  Summary Report. It does post per-precinct files under `/DocumentCenter/`,
  but those are **sample ballots**, not results; its precinct-level results
  files for 2024 and 2025 exist and the 11/3/2026 one does not yet.
  Those files, opened 11/15, are copier scans with no text layer of the
  county's Dominion Election Summary Report run once per precinct ("Summary
  for: All Contests, BEAR LAKE BORO, …"), every contest split Election Day /
  Mail-in / Provisional. Their timing is the useful part. The 2024 general
  (View/2958, 33 precincts × 4 pages) was scanned 2/24/2025, three and a half
  months out; but the 2025 primary (View/3057, scanned 6/6/2025), the 2025
  general (View/3304, 11/24/2025) and the 2026 primary (View/3836, 6/8/2026,
  the same day as its official county-wide results) each came about three
  weeks after election day. So for 11/3/2026 the likely window is
  certification week, around 11/23-11/30. DocumentCenter still ends at 4040
  (walked through 4180 on 11/15). When it comes it will need transcribing,
  as Sullivan did. Its boundaries are ready: the state's 2020 slice is
  exactly 33 polygons, and with `muni_label` telling Sugar Grove Borough from
  Sugar Grove Township (both `SUGAR GROVE` in the Census) all **33 of 33** join
  the names in both the 2024 and 2026-primary reports, with no `name_sub`
  needed. The tested config is in `not_yet.Warren.join_tested.ready_config`.
- **Cameron** — `CAMERON_ENR REPORT.pdf` is the county-wide Electionware
  summary. It posted a precinct summary for the 2026 primary and for November
  2025, so the file should appear; re-probe after certification. But the
  last general is the warning: for November 2024, election night and the
  certified return were county-wide, and the per-precinct returns — ten
  image-only scans, one five-page Electionware report per precinct, under
  "2024 November 5_Official Returns by Precinct" on the official canvass page
  — went up on March 28, 2025, five months later. They are flat files at the
  site root named for the precinct (`Driftwood Borough.pdf`, `Gibosn
  Township.pdf` [sic]), and a later upload under the same name replaces the
  earlier one: four of the 2024 *primary* links now open the November
  files. Opened 11/15 and all 16 are still the March 2025 scans, so a 2026
  upload would show first as a new Last-Modified on those same URLs. If it
  comes as scans again, it is a Sullivan-style transcription.
  Its boundaries are ready ahead of it: the state's 2020 slice for Cameron is
  exactly 10 polygons, and with two `name_sub` rules (`EMPORIUM DISTRICT EAST`
  → East Ward Emporium Borough, `SHIPPEN DISTRICT EAST` → East Shippen
  Township, and their siblings) all **10 of 10** join the names the county's
  tabulator has used unchanged since 2024. The tested config sits in
  `not_yet.Cameron.join_tested.ready_config`, to move into `sources` once there
  are results to stamp.
- **Clarion** — `SummaryReport2026.pdf` is a four-page county-wide Election
  Summary Report, and the county says so itself: results "can be viewed IN
  PERSON at the Clarion County Election Office". Every file in its archive
  back to 2015 is county-wide too, bar one 2020 "per Precinct" report.
- **Venango** — has posted nothing at all for 11/3/2026; the newest file in
  its archive is the 2026 *primary*. It does publish a precinct report most
  cycles, but see the title problem below. *11/15:* the title problem was
  really a footer problem and is fixed. The 2024 general's precinct report
  was `11 25 2024.pdf`, not the file this folder had named, which was the
  primary's. See the 11/15 bullets above.

**Greene is no longer on this list either.** It runs **CountySuite** by
Teleosoft, a vendor new to this folder and the most approachable of the
sources that were unread when this section was written: plain server-rendered
ASP.NET, no JavaScript and no file to download.
`/elections/Default.aspx?PageLayout=PRECINCTS&Election=30069` indexes its 42
precincts and `PageLayout=BYPRECINCT&Election=30069&Precinct=<id>` gives one
precinct's contests as HTML tables. `fetch_countysuite.py` is those forty-three
fetches and a table scraper; Greene reconciles to the state exactly (10,997),
and a re-fetch on November 14 matched the November 13 file row for row.
Election 30069 is still the only 2026 general the site lists, so the county
has not yet posted an official re-run. The totals fold mail, absentee and
provisional in without breaking them out, so Greene's split reads "none".

**Montgomery is no longer on this list.** It was ruled out on the strength of
its county-wide summary report, which is indeed county-wide — but the same
page links a dashboard that loads a full precinct CSV, and that is what the
inventory now records.

### What is actually blocking the rest

Parsing was never the constraint and still is not: **fourteen counties were
added in this pass and not one needed a new parser.** Discovery is the
constraint, and the browser sweep showed that the two labels the inventory had
for these counties — "the page is rendered client-side" and "the site could not
be reached" — were each covering several unrelated problems. Five, in the end.

**0. The crawler never reached the site (11 counties), and mostly for no good
reason.** This bucket was never classified, never probed and never counted
against any vendor, and it held Berks — the richest source in the project. Nine
of the eleven have now been opened by hand, one host at a time, and
"`HTTPError`/`URLError` on fetch" turned out to be seven different things:

| County | What was actually wrong |
|---|---|
| Lackawanna | **nothing** — plain `urllib` reaches it today; the crawl had the wrong path |
| McKean | **nothing** — same |
| Clarion | **nothing** — same |
| Greene | **nothing** — `co.greene.pa.us` now redirects to `greenecountypa.gov` |
| Venango | 403s a bare `urllib` request and answers a **Chrome User-Agent**. One header. |
| Westmoreland | 403s every scripted client, headers or not — but its results are on **Clarity**, so it does not matter |
| Clinton | 403s `urllib` **on the TLS handshake**, not on the request (below) |
| Berks | 403 — the sibling's find, now the best source here |
| Bedford | reachable; its Esri layer holds the **2022** election (above) |

So only two of the nine were genuinely hard, and for one of those the results
were somewhere else entirely. Four of them are now fetched: **Westmoreland**
(Clarity **127568**, linked from its own results page), **Lackawanna**
(Electionware PDF, 163 precincts), **Clinton** (33 per-precinct PDFs) and
**McKean** (Electionware PDF). `build_inventory.py` records the diagnosis per
county in `UNREACHED` so this is not re-derived.

Westmoreland is the **third** county whose Clarity `elections.json` is empty
and whose EID was sitting on its own website, after Washington and Pike. That
pattern is 3 for 3.

**1. The crawler had the wrong domain (8 counties).** This is the one worth
knowing. `lehighcountypa.gov`, `washingtoncounty.org`, `mifflincounty.org` and
`perrycounty.org` are **parked domains for sale**; `blaircounty.org` redirects
to an ad tracker; `cameroncountypa.org` is parked; `co.elk.pa.us` serves an
error page at its root. Each of those answered a clean `200` and contained no
results link, which is exactly what "0 pdf(s)" looks like — so the crawl
recorded a plausible-looking county site that was never the county at all. The
real ones are `www.lehighcounty.org`, `www.washcopa.gov`,
`www.mifflincountypa.gov`, `perryco.org`, `www.blaircountypa.gov`,
`www.cameroncountypa.com`, `countyofelkpa.gov`, and for Union a Google Site at
`sites.google.com/unionco.org/unioncoelections`. `build_inventory.py` now keeps
these in `CORRECT_SITE` so a re-crawl cannot quietly put the parked ones back.

Two of them were the counties the README had been calling unreachable:
**Washington** links Clarity straight off its homepage (EID **127563**) and so
does **Pike** (EID **127581**) — both named in *Why the Clarity EIDs are
hand-verified* as counties whose `elections.json` is empty. **Lehigh** runs
Live Voter Turnout, the same platform as Bucks, so it was one line in
`fetch_lvt.py`.

**2. Links genuinely injected by JavaScript (4 counties).** Butler, Centre,
Montgomery and Lancaster. Centre's rendered page carries a single "Unofficial
Precinct Summary" PDF that the Electionware parser reads whole; the other
three are recorded in the inventory and discussed above.

**3. The file was simply somewhere else (5 counties).** Elk, Mifflin, Perry,
Potter and Somerset all publish a precinct report at a plain URL — it just was
not on the page the crawl had. Perry's is not on its own "Historical Election
Results" page either; it is a news post, `/november-3-2026-unofficial-general-
election-results/`, that the site search finds and the navigation does not.

**4. Still unopened (3 counties).** Of the eleven the crawler never reached,
Montour and Snyder remain, along with Northampton, whose hosts resolve but
answer nothing. Those three are the only counties in Pennsylvania this folder
has never seen a page for, and Northampton is a large one.

### Three parser variants, four regexes

Four of the fourteen additions failed on a *label* rather than on a layout, and
each was one regex. None changed any county already in the pipeline: the
existing PDF counties re-parse byte for byte after every one, and Bucks still
reports 304 precincts and 46 county totals checked.

- **Blair** titles its pages "**Precinct** Summary Results Report". `HEADER1`
  anchored on "Summary Results Report" at line start, so every page was
  skipped as "not a report page" and the county came out as 0 precincts.
  `fetch_pdf.py`'s own sniffer had always matched it, which is why the file
  looked parseable and produced nothing.
- **Perry** prints `Choice Votes ED MI PR`, with no `Vote %` column. `HEADER`
  required one, so the column list stayed empty and every row reported "4
  values, expected 1" — `header_buckets` had handled the missing column
  correctly all along.
- **Lehigh** spells its Party column out ("Democrat") where Bucks abbreviates
  it ("Dem"). An unrecognized party word is read as part of the candidate's
  name, so all of Lehigh's choices came out as "DEM Shapiro / Davis Democrat"
  and none could join the summary export that checks them — 24 mismatches on
  numbers that were in fact exactly right.
- **Lackawanna** footers read `LACKAWANNA PRECINCT - 11/09/2026 11:33AM   Page
  1 of 326`. `FOOTER` has a `Page n of m` arm, but it is applied with
  `.match()`, which anchors the whole alternation at the start of the line — so
  a page number sitting after the county's name never matched, the footer
  parsed as a choice with two numbers, and 326 warnings followed with no
  snapshot stamp. `^.*?Page \d+ of \d+\s*$` and a widened `STAMP` fixed both.

**And one that was correctly refused.** Venango publishes a `Precinct Summary
Report - w/Write-In Names` — the same family, without the word "Results", so
`HEADER1` does not match it. Making "Results" optional looks like the same
one-token fix as Blair's, and it is not: run against Venango's 2023 file it
parsed 44 precincts with **882 of 1,086 totals mismatched**, because that
report is structurally a different thing. The change was not made. Four
variants were worth supporting and a fifth was not, and the only way to tell
which is to parse the file and check its own arithmetic.
*Corrected 11/15:* the refusal was wrong and the measurement was misread.
The 882 of 1,086 came from Venango's 2023 *primary* file, and the cause was
its **footer**, not its title: "Precinct Summary Report - w/Write-In Names -
06/05/2023 8:07 AM  1 of 943" carries the full title before the date and
no "Page" before the count, so `FOOTER` missed it and every page added a
phantom choice. The title was widened later anyway; `FOOTER` now also takes
"… Summary <anything> - <date>", and with it all five of Venango's precinct
reports from 2022 to 2024 parse with no total off. Re-parsing all 277
readable snapshot PDFs gave identical output for each.

### A Hart reader, built before the file it is for

Columbia is the one county here on **Hart Verity**, and it has posted
precinct results three times in seven years, in two layouts nothing else in
this folder read. `hart_pdf.py` was written on 11/15 against those three
files, so that a 2026 precinct file is a one-line add on the day it appears
rather than a day's work after it:

- **Precinct Detail Report** (Nov 2020): one section per precinct, every
  contest, split ED / A / P (and an M/O column, zero throughout and not
  explained in the file; a non-zero value is a warning, because build.py
  would file it as election day). Read from the laid-out text, which is
  enough: the page header ends at "Registered Voters" and the line above it
  is the precinct, and a wrapped candidate name is a line with no numbers.
- **Statement of Votes Cast** (June 2020, April 2024): precincts as rows,
  each contest a block of columns, several side by side. This one is read
  from the PDF's **word boxes** (`pdftotext -bbox`), not the laid-out text,
  and that was learned the hard way. With the layout text, every total
  checked out and the *names* were wrong — "ERIN MCCLELLAND Write-in",
  "DONALD TRUMP / J Write-in", "Paul" from "Paul J Fedder (W)" filed under
  Heidelbaugh — because `-layout` does not keep a header line's columns
  registered with the data's, and no character-column rule fixed every
  page. In the PDF the geometry is exact: every candidate column is the
  same width and every name starts 2 points right of the previous
  candidate's percentage. The totals check could not have caught this.
  Votes were under the right candidate; only the label was wrong, so the
  names were read back contest by contest instead.

Three things in the cross-tab are settled by numbers, not words. A contest
too wide for a page continues two pages on under a title cut shorter still
("DELEGATE TO THE / REPUBLICAN NATIONAL"). The title is clipped to two lines,
so in a primary the Democratic and Republican "REPRESENTATIVE IN CONGRESS 9TH
DISTRICT" print identically. A precinct outside a district prints "-" in
every cell. Every column block repeats each precinct's Total Votes, so a
block joins an earlier contest of the same (or longer) title only if no
precinct's total disagrees. Otherwise it is a contest of its own, written
"… (2)". Rows are cut into contests by the x of each "Reg." header.

**Write-ins.** Hart lists named write-ins as "(W)" rows *and* a "Write-in"
row that is the remainder, not the sum: Columbia's 2020 presidential 31,280
is the candidates plus 87 unnamed plus 22 named. `build.py` takes a plain
"Write-in" row as the aggregate and drops named rows beside it, which would
lose the 22. So named rows are written "Write-in: <name>", and in a contest
that has any, the remainder becomes "Write-in: (unresolved)". Through
`build.py` the 2020 presidential write-ins come to 109 and the contest to
31,280, as printed.

**How it was checked.**

| File | Precincts | Totals checked | Off |
|---|---|---|---|
| 2020 general, Precinct Detail | 42 | 294 | 0 |
| 2020 primary, Statement of Votes Cast | 42 | 806 | 0 |
| 2024 primary, Statement of Votes Cast | 42 | 857 | 0 |

The cross-tab checks hold each precinct's choices against its Total Votes
*and* every column against the report's own Total row. Against the state's
own Columbia figures for the 2020 general, president matches exactly in
every method (Biden 10,532 = 4,945 / 5,489 / 98; Trump 20,098; Jorgensen
541). Attorney general, auditor general and treasurer match on election day
and provisional, but the state is 1-19 votes higher in mail only. The parse
equals the county's own 11/12/2020 summary in every one of those (Shapiro
11,690, Heidelbaugh 17,991), so the gap is between that report and the
state's final count, not in the reading. Mail-only, and absent for
president, it fits the post-Election-Day 2020 mail ballots Pennsylvania
counted separately, though nothing here confirms that.

**Routing.** `fetch_pdf.py` and `probe_pdf.py` try Hart before Dominion,
since both title a report "Statement of Votes Cast"; `hart_pdf.is_hart`
tells them apart by Hart's "Reg." / "Voters" column header and its
"Jurisdiction Wide" line. Re-routing all 280 readable snapshot PDFs plus
Columbia's own files: every snapshot goes to the parser it went to before.
Only Columbia's three precinct files moved, two of them from the Dominion
cross-tab reader that found nothing in them. Columbia's county-wide Summary
and Detail Reports are refused, as before.

### Three hosts that fight the fetcher, each differently

All three were measured rather than guessed, because they fail differently and
the right fix differs:

- **`www.mifflincountypa.gov`** sits behind a load balancer where some nodes
  omit the intermediate, so verification fails about half of all attempts on
  any interpreter and succeeds on a retry. `fetch_pdf.py`'s `download()` now
  retries four times.
- **`www.blaircountypa.gov`** is not flaky but trust-store dependent: it
  verifies every single time under macOS's own store — `/usr/bin/python3`,
  LibreSSL, which is what the cron lines use — and never under anaconda's
  OpenSSL 1.1.1 bundle. Retrying does not help; **run these with
  `/usr/bin/python3`**.

- **`www.clintoncountypa.gov`** is not a certificate problem at all. Its WAF
  rejects `urllib` **on the TLS handshake**: the identical header set that
  curl gets a `200` with gets a `403` from `urllib` — full Chrome
  `User-Agent`, `Accept`, `Accept-Language`, `Accept-Encoding`, `Referer`,
  `Sec-Fetch-*`, in curl's own order. There is nothing to add to the request,
  so `download()` falls back to shelling out to `curl` after `urllib` fails,
  and goes straight there on a 403 rather than sleeping through four retries.
  `curl` ships with macOS and this folder already depends on an outside binary
  for `pdftotext`, so Clinton is fetched rather than given up. It is the only
  county that needs this.

The first two are recorded under `flaky_tls` in `pdf_sources.json` and Clinton
under `multi_file`. Clearfield's certificate is a fourth variant and
`fetch_arcgis.py` solves it properly, by walking the AIA chain (above).

The biggest uncovered counties are now Montgomery, Lancaster, Chester,
Northampton, Luzerne, Dauphin and Butler — and for Montgomery, Lancaster,
Dauphin and Butler the file has been found and only wants a reader.

### One PDF per precinct

Three counties do this now and no two of them the same way: Clinton posts 33
Electionware reports, Butler 96 for 95 precincts, and Armstrong 62 Dominion
Election Summary Reports. Clinton is where the shape came from.

Clinton posts no county-wide precinct report: it posts 33 PDFs, one per
precinct, each the Electionware report for that precinct alone. So a county's
entry in `pdf_sources.json` may now be a **list** of URLs as well as a single
one, and `one()` reads the set as one county — parsing each file, summing the
contest checks, and taking the first snapshot stamp it finds. Multi-file
counties keep their snapshots in `snapshots/{county}/`, one gzipped file per
URL named by its own digest, so `--rebuild` reads the set back and a county
that re-posts a single precinct rewrites only that file.

The trap this shape brings is double counting: two URLs can hold the same
precinct under different names, and a precinct counted twice is invisible in
the totals. So `one()` compares the number of files against the number of
distinct precincts and warns when they differ. That is exactly how Butler's
overlap shows up — 95 of its files hold only 95 precincts but *include* both
"Butler Twp 1" and its successors "Butler Twp 1-1" and "1-2", which is why its
files sum above the county total.

## Running it

    python3 fetch_results.py             # Clarity; skips counties that have not moved
    python3 fetch_pdf.py                 # the Electionware and Dominion PDF counties
                                         #   (Clinton 33 files, Butler 96; the rest one each)
    python3 fetch_arcgis.py              # Esri layers (Berks results; 32 counties' boundaries)
    python3 fetch_lvt.py                 # Bucks and Lehigh: results, turnout, boundaries
    python3 fetch_montco.py              # Montgomery's GIS open-data results.json
    python3 fetch_countysuite.py         # Greene: one HTML page per precinct
    python3 fetch_philly.py              # Philadelphia divisions
    python3 fetch_geo.py                 # Clarity precinct outlines, once
    python3 build.py                     # re-merge without fetching

    python3 state_counties.py --check    # hold every county's votes against the state
    python3 check_geo_join.py            # hold every county's polygons against its precincts
    python3 check_geo_join.py Mercer     #   one county, with the misses named
    python3 build_muni_cells.py          # stand-in cells: counties with no map, and unjoined precincts

    python3 discover_county_sites.py     # find county sites and results pages
    python3 probe_vendors.py             # classify what those pages are
    python3 probe_pdf.py --all           # try every parser on every candidate PDF
    python3 build_inventory.py           # fold it all into pa_2026_precinct_sources.csv

Flags: `--force` re-downloads regardless, `--rebuild` re-parses saved
snapshots with no network, `--no-geo` skips the boundary download, and
`fetch_results.py` / `fetch_pdf.py` / `fetch_lvt.py` / `fetch_arcgis.py` /
`fetch_countysuite.py` take county names to do one county (safely — each county writes its own file under `long/`). To judge
a county's PDF by hand, run the parser on it directly:

```bash
python3 electionware_pdf.py some-county.pdf   # or: python3 sovc_pdf.py some-county.pdf
python3 hart_pdf.py columbia.pdf Columbia     # Hart Verity, Columbia's two layouts
```

**Run these with `/usr/bin/python3`, not whichever `python3` is on `PATH`.**
Blair's host serves an incomplete certificate chain that macOS's own trust
store accepts and anaconda's OpenSSL bundle does not, so under a conda Python
that county fails every time with `URLError on download`. The cron lines below
already use the absolute path.

`current_ver.txt` is the Clarity refresh key: it changes only when a county
posts a new snapshot, so a quiet poll costs eleven small requests and downloads
nothing. Berks's feature layer has the equivalent — `max(last_edited_date)`,
which ArcGIS maintains for the county's edits — so that poll is one cheap
statistics query. The rest have no counter, so those fetchers compare the
sha256 of the file against the last one kept. Every snapshot that *is* new is
kept gzipped under `snapshots/` — all of these systems overwrite in place, so
the only way to have the election-night sequence later is to have saved it at
the time.

To poll through the canvass:

    */15 * * * * cd /path/to/PA-2026-precinct-sources && /usr/bin/python3 fetch_results.py >> poll.log 2>&1
    5-59/15 * * * * cd /path/to/PA-2026-precinct-sources && /usr/bin/python3 fetch_philly.py >> poll.log 2>&1
    10-59/30 * * * * cd /path/to/PA-2026-precinct-sources && /usr/bin/python3 fetch_pdf.py >> poll.log 2>&1
    25-59/30 * * * * cd /path/to/PA-2026-precinct-sources && /usr/bin/python3 fetch_lvt.py --no-geo >> poll.log 2>&1
    */20 * * * * cd /path/to/PA-2026-precinct-sources && /usr/bin/python3 fetch_arcgis.py --no-geo >> poll.log 2>&1

The PDF counties re-post by hand rather than continuously, so twice an hour is
plenty — and it matters more than it did: a run now pulls 19 single-file
counties plus Clinton's 33, so 52 downloads an hour rather than 104.

### How it fits together

Each fetcher owns one county system and writes its rows to `long/<source>.csv`
in one shared schema; `build.py` merges every one of them into the statewide
files. Adding a county system means adding a fetcher and nothing else.

| File | What |
|---|---|
| `pa_2026_precinct_results.csv` | long: county, precinct, contest, choice, party, vote type, votes — every contest on the ballot, not just governor |
| `pa_2026_governor_precinct.csv` | wide: one row per precinct, `shapiro/garrity/krawchuk/writein`, each one's `_eday/_mail/_prov` split, and `split` saying whether that breakdown exists |
| `pa_2026_precinct_turnout.csv` | registered voters, ballots cast, turnout % (37 counties, 5,295 precincts) |
| `pa_2026_precinct_sources.csv` | the inventory: where every one of the 67 counties publishes |
| `geo/{County}_precincts.geojson` | precinct outlines, 62 counties, 8,873 polygons. **A plain merge on `precinct` joins 8,581 precincts** — 99.7% of the 8,603 inside these counties, 98.0% of the 8,759 the folder holds results for; `check_geo_join.py` prints both denominators, because quoting only the first overstates the coverage. `--write` is what puts the results' own spelling in the file, and `precinct_gis` keeps the county's. The 70 polygons with no precinct to join carry `joined: false`. |
| `geo/{County}_cells.geojson` | **stand-in cells**: municipal boundaries split as far as the evidence allows. All of Washington (142 cells for 156 precincts); Cameron, Columbia, Venango and Warren (129 cells, one per precinct, no votes yet); plus fills for 20 of the 22 precincts that ten other counties' maps do not join (15 cells). Deliberately a separate file: a polygon in `_precincts.geojson` comes from a real precinct map and these do not. Each carries `level` (precinct / ward / municipality), `confidence` (exact / provisional / aggregate), `geometry_source`, `precincts` and `cell_precincts`, the names that were summed; the collection's `stand_in` says to replace it with the county's own layer. |
| `nomap_precincts.json` | the precinct names, and the file each list was read from, for the four counties with no map and no 2026 results; replace an entry when the county's 2026 file appears |
| `pa_2026_governor_cells.csv` | the governor result for those cells, with the same `level`, `confidence`, `geometry_source` and `check` (where a fill was compared with the map's unjoined polygon) and the same candidate and split columns as the precinct file. **Not a superset and not a substitute** — every precinct in it is already in the precinct file, so adding it would double-count. |
| `county_splits/{County}.csv` | the county-level vote-method split, where that is all a county gives |
| `coverage_map/` | the coverage map artifact and the data behind it, rebuilt by `build_coverage_map.py` |
| `county_sites.csv`, `vendor_probe.csv` | the crawl and the classification behind the inventory |
| `known_eids.json`, `pdf_sources.json`, `arcgis_sources.json`, `countysuite_sources.json` | the hand-verified source tables |
| `snapshots/state_counties.json` | the state's own county totals, cached with the time they were fetched, for `state_counties.py --check` |
| `geo/manifest.json`, `snapshots/state.json` | provenance: EID, Clarity version, snapshot timestamp, parser used, rows parsed, checks passed |

### Seven things the parsers have to get right

**Candidate names differ by county.** Allegheny writes "Josh Shapiro", Beaver
"DEM JOSH SHAPIRO / AUSTIN DAVIS", Fayette "Josh Shapiro - Austin Davis",
Franklin "DEM Shapiro / Davis", Bucks "Josh Shapiro/Austin Davis",
Philadelphia "JOSH SHAPIRO & AUSTIN DAVIS DEM", and the vote-type labels
differ too ("Absentee", "Mail-in", "Mail and Absentee", "Mail Votes",
"Absentee/Mail-in Ballots", "MAIL VOTE", "MI"). The wide file normalizes on
surname and on eday/mail/prov; the long file keeps the county's own strings.

**Erie double counts write-ins if you let it.** It lists each write-in name as
its own choice *and* an aggregate "Write-in" that equals their sum — 54 either
way on 11/10. Electionware does the same with "Write-In Totals" and the
"Write-In: <name>" rows under it. The wide file takes the aggregate where a
county publishes one and drops the named rows; they stay in the long file.

**Philadelphia's export is an ASP.NET postback, not a link.** The button
carries `CommandArgument="Philadelphia|04"` and the file only comes back if
you read the hidden form state and post it. Every cell is written Excel-style
as `="value"` and has to be unwrapped.

**The Electionware header wraps, and reading order is not column order.** A
column's label is split over two or three lines, and pdftotext leaves each
piece under the last, so the words have to be put back together by horizontal
position. Reading order would get Franklin wrong — its "Provisional" sits on
the line above its "Mail Votes". Words that a single space held together
("Election Absentee Provision", in Tioga) have to be split and placed
individually, or three columns collapse into one. Lebanon breaks labels
mid-word ("ELECTIO / N DAY", "PROVISI / ONAL"), so the words are matched on a
prefix.

**The Electionware statistics block comes out of order.** In Franklin,
Juniata, Lawrence, Lebanon and Cumberland the numbers are extracted *above*
their own label: the row reads "1,226 1,062 164 0" and then "Ballots Cast -
Total" on the next line. Mercer, Tioga and Huntingdon put label and numbers on
one line. Both orderings appear within a single block, so each label is paired
with whichever numeric row is adjacent to it.

**Names wrap, and so do contest headings.** Juniata has a choice literally
named "Write-In: scattered 1", so a label is taken as a whole column before
any digit-hunting. Lebanon splits a write-in's name across two lines
("Write-In: JEFFREY" / "SCHOTT"); what tells a continued name from the next
contest is that a contest always has "Vote For" under it.

**Not every geography is a precinct.** Wayne's Dominion report adds an "All
Precincts" section after its 35 precincts, carrying the county totals in the
same shape with numbers fifty times larger; Tioga's Electionware report leads
with the equivalent. Taking either for a precinct would double the county.

## The coverage map

`python3 build_coverage_map.py` rebuilds the page that shows which counties are
in and what blocks the rest — county outlines shaded by coverage, every
precinct boundary held drawn over them, and the counties with no results ranked
by population. Every headline number on it is computed from the pipeline's own
output at build time, so a rebuild after another county lands cannot leave the
page quoting an old count.

Republishing it takes **two** files. The page fetches `pa_precincts.json` at
load rather than inlining it, and an artifact keeps whatever files a publish
does not mention, so sending `index.html` alone leaves the old polygons in
place under a page whose tiles quote the new counts — it claimed 3,841
polygons while drawing 3,411, which looks like nothing at all until you go
hunting for a county that should be there. Pass the JSON with the page.

Two things that cost time, recorded so they do not again. The 32.4 MB of
precinct polygons are thinned to 1.7 MB with a per-county tolerance, raised
until that county's share of the page budget is met, so Cambria's very detailed
9 MB file is thinned harder than an already-coarse one instead of one tolerance
flattening the small counties. And the county outlines are the Census
cartographic boundaries in WGS84, cached in `coverage_map/`, **not**
`../../../maps/assets/pa-population-change/pa-counties.topo.json`, which looks
like the obvious source and is already projected to display coordinates — its
PA bounding box runs 274,062 to 648,474 on x, so drawing it beside precinct
rings in lon/lat puts the precinct layer off the canvas. That file is still
read, for its 2020 population column.

## Caveats

- **Unofficial, and not all as of the same moment.** Counties certify by late
  November. The snapshot stamp travels with every row, and it ranges from
  Lawrence's election-night 11/03 9:39 PM to 11/11. Provisionals are still
  being adjudicated and several counties' provisional columns read 0.
- **Bucks and Lehigh have no precinct-level vote-method split** (see above).
  Both run Live Voter Turnout, whose precinct export has one "Total Votes"
  column; the method split exists only county-wide, saved as
  `county_splits/{County}.csv`. Nine counties now read `none` in the `split`
  column, for three different reasons: Bucks, Chester, Lehigh and Northampton
  because Live Voter Turnout's precinct export carries only a total; Greene
  and Carbon because the county folds mail, absentee and provisional into the
  printed figure without breaking it out; Forest, Snyder and Union because
  their report has no method columns at all, Union's being election-day only. Lehigh's own results page asks for
  `lehighpaenr_13.txt`, the boundary file Bucks publishes, and on Lehigh's
  site that file 404s — but the county's **GIS** publishes all 158 precinct
  polygons to ArcGIS Online, and those are what `geo/Lehigh_precincts.geojson`
  holds.
- **Seven counties are behind the canvass**, and Butler, Northampton,
  Northumberland and Fulton join Centre, Mifflin and McKean in that group —
  all for the same reason, that the posted precinct file predates the
  computation boards of November 6-9 while the state has moved on. Northampton
  is short 137 (stamped 11/04 3:29 PM), Northumberland 63, Fulton 24. Each has
  its own bullet or inventory note; the pattern to remember is that the file
  parses correctly and the gap is the calendar.
- **Centre, Mifflin and McKean are the clearest case of it.** All three post a
  precinct file that parses perfectly — 261, 104 and 126 contest totals
  checked, none off — but the file is the election-night one (Centre 11/04
  12:40 AM, Mifflin 11/03 9:26 PM, McKean 11/03 10:42 PM, the last of those
  despite "FINAL" in its filename) and the state has since canvassed. Centre is
  short 116 Shapiro and 26 Garrity; Mifflin 30, 26 and 2; McKean 29 and 27.
  Mifflin's own county-wide summary for the same election reads exactly the
  state's 4,649 / 9,405 / 279, which is what proves the gap is the canvass and
  not the parse. Every one of the URLs is stable — a DocumentCenter id, a
  `getmedia` GUID, a fixed filename — so a repost lands at the same place and
  the next poll picks it up; the inventory marks all three
  `precinct_level=behind the canvass`.
- **Adams posted only 5 of its ~60 precincts.** Its "2026 General Election
  Precinct Summary Results" holds Bendersville, Butler, Carroll Valley 2,
  Gettysburg 2 and Highland and nothing else; the rest of the county is in the
  county-wide summary only. The inventory marks it `precinct_level=partial`.
  Re-probe after certification.
- **The Clarity geography is a display product.** Those outlines are what the
  county gave Scytl to render, generalized, with no stated CRS — treat as
  EPSG:4326 and as a picture of the precincts. For analysis, join to the
  county's own precinct shapefile, or wait for the 2026 VTD release. Bucks's
  boundaries come from the county's own GIS and are better, but two of its 304
  precincts do not join on name: the results call them "Bensalem Twp Lower
  Middle #3" and "Rieglesville Boro", the boundary file spells both
  differently.
- **A county can run *ahead* of the state, and Chester, Delaware and York all do.**
  Chester's Live Voter Turnout export is stamped 11/11 1:12 PM, Delaware's
  Clarity snapshot 11/11 3:22 PM and York's 11/10 5:09 PM, all newer than the
  state's own upload, so the surplus (chiefly
  provisionals) is the state's lag rather than an error here, and it closes on
  its own as the state ingests. A county ahead of the state and a county
  behind it look identical in a totals check and are opposite problems; the
  snapshot timestamp in `snapshots/state.json` is what tells them apart.
- **Butler's shortfall moves, and mostly because the state moves.** It was 222
  votes short of the state when added and 313 short an hour later, having
  gained nothing: the state had posted more Butler provisionals in between.
  Treat any of these gaps as a reading with a time on it, not a property of
  the county — `state_counties.py` records when it fetched the state figures
  for that reason.
- **The state's own total does not always equal the sum of its own vote-method
  columns.** For Lancaster the published `Votes` field is 3 below its
  `ElectionDayVotes + MailInVotes + ProvisionalVotes`, and for Bedford it is
  46 above. Lancaster matches the state's nine split cells to the vote, so
  reporting it as a mismatch would send someone hunting three votes that are
  not missing. `state_counties.py --check` marks this case `ok*` and names it
  rather than blaming the county.
- **Philadelphia reports three things that are not precincts.** Beside its
  1,703 numbered divisions (`01-01` through `66-46`) the export carries "2nd
  Congressional", "3rd Congressional" and "5th Congressional", holding 659
  mail ballots the county could not assign to a division — every one of them
  Mail, every one in a congressional race, none for governor. The votes are
  real and stay in the long file; `build.py`'s `NOT_A_PRECINCT` keeps them out
  of the governor wide file, because counting them made Philadelphia read
  1,706 and the statewide precinct count three high.
- **Washington is the one Clarity county with no outlines, and that is the
  county's doing, not the fetcher's.** Eleven of the twelve ship a map;
  Washington's `electionsettings.json` has `maptype: 0`, `kmlmap: ""` and
  `districtmaps: []`, meaning it never gave Scytl a precinct map to render, so
  there is nothing on the site to fetch. Nor is an older one reachable: unlike
  Greene's CountySuite archive, Clarity keeps no election index for the county
  — `/PA/Washington/elections.json` returns `[]` — so a previous cycle's map
  cannot be borrowed. Its results are fine and reconcile to the vote (156
  precincts, version 386580, 11/10/2026 12:06 PM EST); only the geography has
  to come from the county's own GIS.
- **The join is written into the files, and the county's own label is kept
  beside it.** Boundaries exist for 62 counties and 8,873 polygons, and
  **8,581 of the 8,603 precincts inside those counties join on `precinct` as
  the files stand — 99.7%, a plain merge, no crosswalk**, which is the
  contract `fetch_geo.py` states for the Clarity counties and now holds for
  all 62. Across every precinct the folder holds results for, including the
  156 in the one county with no boundaries at all, it is 8,581 of 8,759 —
  **98.0%**, and that is the number to quote when the question is how much of
  the state can be mapped rather than how good the matching is.
  Getting there is a step rather than a given: a layer fetched from a county's
  GIS arrives with its own spelling, `ALEPPO` against the results' `Aleppo
  Township`, `Antrim 1` against `ANTRIM 1`, `Alburtis` against `Alburtis-
  0068`. `python3 check_geo_join.py --write` resolves each one through the
  matcher and stamps the results string in. **So the order is fetch, then
  `--write`, then the builds** — a re-fetch resets a county to its GIS
  spelling.

  Nothing is thrown away to achieve it, which was the whole worry about
  rewriting names. Every polygon keeps what the county called it in
  `precinct_gis`, so the crosswalk is visible in the data rather than implied
  by it, and `--write` re-reads that field, which makes it idempotent. The 68
  polygons the matcher cannot place keep their GIS name and carry
  `joined: false` — those are the cases that ought to stay unresolved, and
  marking them is better than smoothing them over: 45 of them are Adams, whose
  results file holds 5 of its 57 precincts, and the rest are the named
  exceptions (Blair's Tyrone, Mercer's Farrell, Schuylkill's Cass, Somerset's
  Addison, Carbon's Banks and Lansford). The checker refuses any key matching
  more than one precinct, in all five passes, which is what makes the matching
  figure trustworthy rather than optimistic. The denominator is the thing to
  watch instead: `check_geo_join.py` originally summed precincts only over
  counties that *have* geometry, which quietly excluded 605 precincts and
  turned 97.6% into 99.8%. It now prints both and says which is which.

- **No results fetcher here brings geometry except Clarity and Bucks's**, so
  for every other county the boundaries are a separate hunt against the
  county's GIS department rather than its election office — see *Boundaries*
  above. Thirty-eight counties were closed that way in this pass and **two with
  results still have none: Mifflin and Washington**, each recorded in
  `arcgis_sources.json` under `not_yet` with the reason and a measured join
  rate. The seven that closed last were not found by looking harder in the
  same places — see *Two ways a precinct map hides* below.
- **Those two were mapped at the municipality instead** (Mifflin has since
  found its own layer, and Washington's cells have since gone below the
  municipality: see *One county has results and still no boundaries*).
  `build_muni_cells.py` summed each county's precincts into the municipality
  named in the precinct's own name — `CANONSBURG 1W 3` into Canonsburg
  borough, `ARMAGH-EAST` into Armagh township — and drew them on Census
  county subdivisions, which are current and authoritative where the 2020
  voting districts are neither.
  Washington's 156 precincts became 66 cells, Mifflin's 26 became 16, and
  **every precinct and every vote is carried over exactly**; the script checks
  that against the precinct file rather than against the state, because both
  counties are already a little short of the state (Mifflin 58 on mail and
  provisional, Washington 2 on mail) and aggregating does not change that
  either way. More than half the cells are a single precinct — 37 of 66 in
  Washington, 10 of 16 in Mifflin — so those lose no resolution at all and
  gain a current boundary. The ones that cost something are named: Peters
  township's twelve precincts become one polygon and North Strabane's nine
  become another. On the coverage map they are drawn **dashed**, so the unit
  reads as different without opening the panel.
- **Berks reports no provisional column**: its `split` reads `eday/mail` and
  `*_prov` is zero, which is the county's own reporting rather than a gap here.
  Its `votes` column also under-counts write-ins by 14 across the county; the
  fetcher writes the in-person and mail buckets, which are internally
  consistent, and warns on each of the 37 rows where the two disagree.
- **`pdftotext` is a real dependency** of `fetch_pdf.py` and `fetch_lvt.py`.
  Both parsers are written against poppler's layout output, which is what
  preserves the column positions; `pypdf`'s layout mode is the fallback if
  poppler is missing.
- For the counties with no fetcher, the realistic statewide precinct file is
  the post-certification compilation — OpenElections (`openelections-data-pa`)
  or the Redistricting Data Hub — which lands months later. Allegheny's own
  certified precinct file also appears on WPRDC (`data.wprdc.org`,
  "Allegheny County Election Results") after certification; the 2026 general
  was not posted there as of November 11.
