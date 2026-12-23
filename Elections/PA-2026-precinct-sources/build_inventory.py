#!/usr/bin/env python3
"""Fold the crawl and the vendor probe into one row per county.

`pa_2026_precinct_sources.csv` is the answer to "where do this county's
precinct results come from", and it is assembled rather than maintained by
hand: the Clarity table is authoritative for the counties it covers, the
fetchers claim the ones they handle, and everything else is whatever
`discover_county_sites.py` and `probe_vendors.py` last found.

Re-run it after either of those, or after adding an EID.

    python3 build_inventory.py
"""
import csv
import glob
import json
import os

import clarity_pa as C

HERE = C.HERE
OUT = os.path.join(HERE, "pa_2026_precinct_sources.csv")
COLS = ["county", "fips", "vendor", "results_url", "format", "precinct_level",
        "eid", "site", "elections_url", "results_label", "verified", "note",
        "boundaries"]
TODAY = "2026-11-11"

# What a fetcher in this folder already handles, and in what shape.
FETCHED = {
    "transcribed": (
        "image-only precinct report scans, transcribed by eye",
        "fetch_transcribed.py from transcriptions/<County>.csv; written only "
        "when every column sums exactly to the county's own published "
        "totals"),
    "clarity": ("detail.xml (zip) + polyline outlines",
                "fetch_results.py / fetch_geo.py"),
    "pa_enr_aspx": ("whole-county CSV export (ASP.NET postback)",
                    "fetch_philly.py"),
    "electionware_pdf": ("ES&S Electionware Summary Results Report (PDF)",
                         "fetch_pdf.py"),
    "sovc_pdf": ("Dominion Statement of Votes Cast (PDF)", "fetch_pdf.py"),
    "dominion_summary_pdf": (
        "Dominion Election Summary Report, one PDF per precinct",
        "fetch_pdf.py via dominion_summary_pdf.py. Not a Statement of Votes "
        "Cast at all: it is the county-wide summary report run once per "
        "precinct, 62 separate PDFs, each naming its precinct only in the "
        "report's own 'Summary for: All Contests, <precinct>, All "
        "Tabulators' filter line. The candidate names are too wide for their "
        "column and wrap around their own numbers -- 'STACY GARRITY/JASON', "
        "then the row of votes, then 'RICHEY' -- so each loose line of text "
        "is attached to the nearest numeric row, which is where a table sets "
        "a centered cell and needs no rule about how many lines a name takes"),
    "sovc_crosstab_grouped": (
        "Dominion SOVC cross-tab, broken out by counting group (PDF)",
        "fetch_pdf.py via sovc_crosstab_grouped.py. The same rotated layout "
        "as Carbon's, except that each precinct is four rows -- Election "
        "Day, Mail-In, Provisional, Total -- so the ungrouped reader takes "
        "those labels for precinct names. It also recovers the cells the "
        "county withholds for voter privacy: the report prints '****' for a "
        "vote-method cell that would expose a very small group, but still "
        "prints the precinct's Total, so a single withheld part is the "
        "Total less the parts that are shown"),
    "sovc_crosstab_pdf": (
        "Dominion Statement of Votes Cast, rotated cross-tab (PDF)",
        "fetch_pdf.py via sovc_crosstab_pdf.py, which reads word bounding "
        "boxes rather than laid-out text because this layout is positional: "
        "candidates are columns printed sideways, the precinct column repeats "
        "once per panel, and a wrapped precinct name has its numbers printed "
        "between its two lines. The report carries no vote-method split -- "
        "its own header says All Counting Groups -- so the split is none, the "
        "same as Bucks and Greene"),
    "lvt": ("Live Voter Turnout contest-by-precinct export (PDF)",
            "fetch_lvt.py; no vote-method split below the county"),
    "arcgis_layer": ("Esri hosted feature layer (results table + precinct "
                     "polygons + turnout)", "fetch_arcgis.py"),
    "countysuite": ("CountySuite (Teleosoft) one HTML page per precinct",
                    "fetch_countysuite.py; totals include mail/absentee/"
                    "provisional without breaking them out, and the site "
                    "publishes no registration figure"),
    "montco_opendata": ("county GIS open-data results.json (precinct x "
                        "candidate, three-way split, turnout)",
                        "fetch_montco.py"),
    "enhanced_voting": ("Enhanced Voting JSON API (precinct x candidate, "
                        "three-way split, turnout)",
                        "fetch_enhanced_voting.py; groupResults come back in "
                        "a different order per candidate, so vote methods are "
                        "matched on their group name and never on position"),
    "hart": ("Hart Precinct Summary Report, one PDF per precinct (Google "
             "Drive files linked from a Google Site)",
             "fetch_hart.py; the reports are subtitled 'Election Day' but "
             "are NOT election-day only -- the 26 files sum to the state's "
             "all-method total, not its election-day figure -- and carry no "
             "vote-method columns, so the split is none"),
    "portion": ("Dominion 'Colorado Export by Portion' table in an ArcGIS "
                "Online feature service (precinct x candidate, three-way "
                "split, turnout)", "fetch_portion.py"),
    "ssrs": ("county-run Microsoft Reporting Services 'Cumulative Results "
             "Report', one PDF per municipality (precinct x candidate, "
             "three-way split)", "fetch_ssrs.py"),
    "monroe_app": ("the county's own app on a separate host: one HTML "
                   "table per contest, county summary then precinct x "
                   "candidate, totals only",
                   "fetch_monroe.py; the election id is read off the "
                   "index's links rather than hard-coded, since the "
                   "odd ids are primaries. ?handler=Excel is advertised "
                   "and answers with the HTML page, so the table is the "
                   "only export. No vote-method split and no "
                   "registration anywhere on the site, so the split is "
                   "none and it brings no turnout"),
    "dauphin_app": ("the county's own app: HTML tables, precinct x candidate "
                    "x Machine/Mail-in/Provisional/Total, no file of any kind",
                    "fetch_dauphin.py; the race parameter has two spellings "
                    "and the by-ballot view accepts only the long one, "
                    "answering 200 with an empty div for the other, so each "
                    "race's canonical name is read off its own race page. "
                    "The county publishes no registration and no ballots "
                    "cast, so it brings no turnout"),
}
# Checked by hand and not a precinct source, worth recording so the next pass
# does not spend the time again. A county-wide Election Summary Report is the
# usual near miss: it looks like the precinct file and is not one.
#
# Armstrong was in this list until 2026-11-12 and should not have been. Its
# note said the county "posts a county-wide Election Summary Report only",
# which was true of the file the note named -- unofficial/totals.pdf -- and
# false of the county. The page leads with that file and then links 62 more,
# one per municipality, which are the per-precinct reports; the note was
# written from the headline file without following the links below it. The
# cost was nine days and 24,000 votes. The lesson for everything still in
# this list: a county-wide file beside a precinct file proves nothing about
# the county, only about that file, so read the page's links and not just the
# document it opens with.
NOT_PRECINCT = {
    "Columbia": "county-wide only, re-probed 2026-11-13. www.columbiapa.org/voter/2026/1132026.pdf is a ONE-PAGE Hart Verity Election Summary Report (called Dominion here until 2026-11-15), 'Unofficial, Provisionals added, 42 of 42 Precincts Reporting', generated 11/9 11:43 AM and re-uploaded 11/13; it reconciles to the state exactly (Garrity 11,803 / Shapiro 10,401 / Krawchuk 309) but has no precinct rows. Columbia DOES publish precinct files, sporadically: voter/2024/SOVC_May_23_2024.pdf is a genuine 26-page Statement of Votes Cast and voter/2020/Electiondetailprecinct111220.pdf a 126-page Precinct Detail Report -- but 2024 general, 2025 municipal and the 2026 primary were all county-wide. 18 guesses at 2026 precinct filenames all 404 and Wayback shows none was ever posted and pulled. Its archive page has no 2026 section at all yet. Watch /voter/index.php and /voter/archive.php after 11/24 for a 'certified' or 'Statement of Votes Cast' link; 2025's official file appeared 11/18, two weeks out. Checked file by file 2026-11-15: the 2024 general's two files (1152024General.pdf, 2pp, and 1152024electionsummary.pdf, a 4pp image-only scan of the county-wide Election Detail Report) are both county-wide, and Wayback has seen only the 13 files the archive lists for 2024, so nothing was posted and pulled. The vendor is HART Verity, not Dominion. Its precinct files ever posted: 2020 primary SOVC (6/18/2020), 2020 general 'Precinct Detail Report' (11/13/2020, sums match the county summary), and 2024 primary SOVC (5/23/2024, a precinct-by-candidate cross-tab with its own total row) -- and as of 2026-11-15 hart_pdf.py reads both layouts (0 of 1,957 totals off across the three files; the 2020 president matches the state in every method), and fetch_pdf.py routes Hart files to it, so a 2026 file is a one-line add to pdf_sources.json. Boundaries: state VTD 42 of 42 with muni_label (not_yet.Columbia.join_tested) RE-PROBED 2026-11-24: /voter/index.php now links 2026/2026GeneralCertifiedResults.pdf, and it is a ONE-PAGE Hart Election Summary Report marked 'Certified', generated 11/19 9:56 AM -- county-wide, the same 10,401 / 11,803 / 309 as the state, no precinct rows. The archive page still has no 2026 section. The certified return having come without a precinct file, as in 2024 general and 2025, makes a 2026 precinct file unlikely.",
    "Bradford": "county-wide only, re-probed 2026-11-13; the county has now posted FIVE 11/3/2026 files and every one is the same county-wide Dominion Election Detail Report. Newest is DocumentCenter/View/1738 'FINALCOUNT_NOV10DETAIL', 2 pages, 11/10 12:58 PM, 'FINAL COUNT, 61 of 61 Precincts Reporting', Total/ED/A/P/MI columns and no precinct sections. BEWARE THE TRAP: ids 1626-1686 are one PDF per precinct, named for all 61 precincts -- and they are SAMPLE BALLOTS, two-page ballot faces with empty ovals, sitting under the page's 'Candidate Listing & Sample Ballots' heading. Probing every id 1687-1800 found no results file; 1740+ all 404. The 2024 equivalent (View/914) was county-wide too, so this is the county's established practice rather than a delay. Its own file reports Garrity 13,652 against the state's 13,651. 2024 CHECKED 2026-11-16: the October 2025 Wayback capture of /302/Elections lists one results file per election back to 2006 (View/323-359, then 914, 1006, 1555-1560), and 2024 has exactly two, both county-wide: the primary View/358 (11-page Election Summary Report, 4/29/2024) and the general View/914 (4-page Election Detail Report, 11/13/2024, no precinct sections). The long files (2023 general 60 pages, 2025 primary 86, 2025 general 47) are long because of local contests; precinct names occur only inside contest titles such as 'SAYRE BOROUGH WARD 1 JUDGE OF ELECTIONS'. No precinct file exists for any year checked RE-PROBED 2026-11-24, after the 11/23 certification deadline: the Elections page still ends at View/1738; the only new DocumentCenter ids (1739, 1740, 1742; 1741 and 1743-1775 404) are the 2027 proposed budget, a CDBG RFP and a Public Defender application. No certified file and nothing below the county line.",
    "Clarion": "county-wide only, re-probed 2026-11-13, byte-identical to the 11/11 check -- same ?t= token, same Last-Modified. SummaryReport2026.pdf is a 4-page Election Summary Report headed 'UNOFFICIAL ELECTION RESULTS COUNTYWIDE INCLUDING WRITE INS', 'Precincts Reported: 40 of 40', one Total column per contest. It matches the state exactly at county level. A whole-site sitemap.php enumeration finds exactly ONE link to any 2026 general results file. The only precinct file the county has ever posted is 'Archived Election Results/2020 Nov Election Results per Precinct.pdf' -- 6 pages, genuine per-precinct rows ('01.01 - Ashland Township') -- and its PDF Producer is Nuance PDF Create, i.e. a hand-made one-off with no recurring convention to predict from. 16 further filename guesses 404. Its 2024 official county-wide file was generated 11/25, so the 2026 official is ~a week out, but 2021-2025 and the 2026 primary were all county-wide RE-PROBED 2026-11-24: SummaryReport2026.pdf was re-uploaded 11/23 (?t=202611231355590) and is now headed 'OFFICIAL ELECTION RESULTS COUNTYWIDE', 4 pages, generated 11/23 11:07 AM, 40 of 40 precincts -- still county-wide, one Total column. The archive page has no 2026 general entry and no precinct file.",
    "Wyoming": "county-wide only, re-probed 2026-11-13, unchanged. The posted file is a one-page scanned Dominion report whose header is 'Statement of Votes Cast by Geography' -- the name of Dominion's genuine PRECINCT report -- with the geography filter set to 'All Precincts', so it names exactly ONE precinct. '28 precincts reported out of 28 total' is a reporting-status line, not 28 rows. It reconciles to the state exactly (10,440). The Act 88 PDF IS broken out by the 28 municipalities but reports only ballots issued/sent/returned, no candidate votes. Wyoming publishes a separate, hand-built per-precinct tally in most cycles -- 2024-OFFICIAL-PRECINCT-Presidential.pdf (12pp, 28 districts, uploaded 2025-01-17), official-precinct-results-Nov-8-2022.pdf, 2023-MUNICIPAL-PRECINCT-TALLY -- but the lag runs from 3 weeks to 2.5 months, and for the 2026 PRIMARY it posted only the rollup, which is a mild signal the practice may have lapsed. Cheapest watch is the WordPress media endpoint wyomingcountypa.gov/wp-json/wp/v2/media?search=precinct&orderby=date&order=desc, which surfaces an upload before the page links it RE-PROBED 2026-11-24: the media endpoint's newest 30 uploads (through 11/20) are agendas, minutes, budget and planning items; searches for precinct / totals / official return nothing newer than the 11/5 unofficial rollup. No tally sheet yet; its lag has run to 73 days, so not yet a negative.",
    "Warren": "DocumentCenter/View/4040 is a county-wide Election Summary "
              "Report (3 pages). Its per-precinct DocumentCenter files "
              "(3989-4022) are sample ballots, not results; it posted "
              "precinct-level files for 2024 and 2025 but none yet for "
              "11/3/2026. Scanning the DocumentCenter directly, on 2026-11-11 "
              "and again on 2026-11-13, shows 4040 is STILL the highest id "
              "served, with 4041-4100 all 404, so the file is unposted "
              "rather than unlinked. The two ids below it are both the "
              "county-wide summary: 4039 (11/6, 2pp) and 4040 (11/9, 3pp), "
              "each headed 'All Contests, All Districts, All Tabulators' and "
              "split by vote mode only. Watch "
              "www.warrencountypa.gov/1192/Elections-Voter-Registration for "
              "an id above 4040 captioned the way its predecessors are: "
              "View/2958/2024-General-Results-by-Precinct-Official, "
              "View/3304/Precinct-Level-Results-2025-Municipal-Election, "
              "View/3836/2026-General-Primary-Precinct-Level-Results. Note "
              "DocumentCenter answers 404 to a HEAD request even for a file "
              "it serves, so probe it with GET. Opened 2026-11-15: all four "
              "precinct-level files are image-only copier scans of the "
              "Dominion summary run per precinct. 2958 (2024 general) was "
              "scanned 2/24/2025, but 3057, 3304 and 3836 each came about "
              "three weeks after their election, so expect the 11/3/2026 one "
              "around certification week. Walked through 4180: still ends "
              "at 4040. SUPERSEDED 2026-11-24: the precinct-level scans are "
              "up as View/4048 -- see NEEDS_READER['Warren']",
}
# The results page WAS found and the file IS machine-readable, but no fetcher
# here reads that shape. Recorded in full so adding one is a known job rather
# than a rediscovery. Nothing below is a PDF problem -- see the README.
NEEDS_READER = {
    "Montgomery": (
        "csv", "yes",
        "https://gis.montcopa.org/opendata/GE2026/",
        "2026 General Election Dashboard",
        "dashboard loads its own data files: "
        "gis.montcopa.org/opendata/GE2026/data/Colorado%20Export%20by%20"
        "Portion.csv is 428 precincts x 24 contests with Election Day / "
        "Mail-in / Provisional ballots, votes, undervotes and overvotes per "
        "candidate (390,197 governor votes), and precincts.json beside it is "
        "the precinct geometry. A plain CSV; needs a reader, not a parser"),
    "Butler": (
        "electionware_pdf_per_precinct", "election night only",
        "https://www.butlercountypa.gov/812/Current-Election-Returns",
        "Precinct Reports",
        "105 per-precinct Electionware PDFs under /DocumentCenter/View/; "
        "electionware_pdf.py reads them (95 sampled: 294 totals checked, 0 "
        "off). Not added because they do not reconcile: every stamp is "
        "11/03/2026 9-10 PM, before the computation board of 11/6-11/9, and "
        "the county says precinct files are updated after it. The set also "
        "double counts -- Butler Twp 1 overlaps Butler Twp 1-1 and 1-2, so 95 "
        "files sum to 86,392 governor votes against the state's 85,771. Needs "
        "fetch_pdf.py to take a list of URLs per county, and a resolved "
        "precinct list"),
    # Found 2026-11-24, the day after the county certification deadline.
}
# Posts a precinct report one of the parsers reads, but not yet for 11/3/2026.
WAITING = {
    "Venango": "county-wide only. It HAS now posted something for 11/3/2026, "
               "which it had not on 2026-11-11: venangopa.us/vcresults/"
               "ElectionDay.pdf, a 2-page Electionware Summary Results "
               "Report stamped 11/13 4:38 AM reading 'Election Day Precincts "
               "Reporting 44 of 44', county totals only, linked from the "
               "county HOME page as a '2026 General Election Results' "
               "button. Note it sits on a DIFFERENT host from the county "
               "site, so the 502-without-?t= rule does not apply to it; its "
               "directory is 403 and 25 guessed siblings 404. The archive "
               "page is unchanged, still ending at the 2026 primary, and "
               "that is where the precinct file belongs when it comes -- "
               "2024's went there as '11 25 2024.pdf' (837 pages, an "
               "UNOFFICIAL 'Summary Results Report' run per precinct, "
               "printed 11/25/2024, a week before the official canvass; "
               "'2024 Precinct Summary Report - with write-ins.pdf', once "
               "named here as the general's, is the April PRIMARY's), so "
               "re-check the archive "
               "and not the home page. The parser is no longer the "
               "obstacle: it posts a "
               "'Precinct Summary Report - w/Write-In Names', and "
               "electionware_pdf.py's HEADER1 now matches that title, which "
               "was measured rather than assumed -- the widening gives 44 "
               "precincts with 639 contest totals checked and 0 off on its "
               "2023 general file and 929 checked and 0 off on its 2024 "
               "primary file, and changes nothing for the counties already "
               "fetched. So this is a one-line add to pdf_sources.json the "
               "moment the file appears. Watch the archive page, "
               "departments/voters_elections/election_results_archive.php, "
               "for a 'Precinct Summary Report' under Documents/Government/"
               "Voters and Elections/Election Results Archive/ -- and note "
               "the county posts a county-wide sibling under the nearly "
               "identical name 'Election Summary Report - w/Write-in Names', "
               "which is ALL that 2025 and the 2026 primary got and which "
               "HEADER1 still correctly refuses. Checked 2026-11-15: "
               "precinct reports were printed 47 days after the 2022 general "
               "and 20 days after each of the next four elections, then "
               "stopped, so 11/23/2026 is the date to watch, not a promise. "
               "The 2024 general file parses with 0 of 356 totals off and "
               "matches the official 12/2 summary for all 31 party "
               "candidates. The 2022 general file now matches the state's "
               "county figure for governor in every candidate and method, "
               "but only after a FOOTER fix: Venango's footer carries the "
               "full title and '1 of 88' with no 'Page', and that, not the "
               "title, caused the 882-of-1,086 mismatch once blamed on the "
               "title. Boundaries: state VTD 44 of 44 with one name_sub "
               "(not_yet.Venango.join_tested)",
    # Cameron is FETCHED as of 2026-11-24 (pdf_sources.json); this entry is
    # history only, kept so the watch it describes is not repeated.
    "Cameron": "CAMERON_ENR%20REPORT.pdf (11/03 10:34 PM) is the county-wide "
               "Electionware summary and is still the only results file for "
               "11/3/2026: the 2026 General Election category of its document "
               "center holds exactly two documents, that and the Act 88 12:01 "
               "report, re-checked 2026-11-11. It posted a precinct summary "
               "for the 2026 primary and for Nov 2025, both as a flat file at "
               "the site root, so watch www.cameroncountypa.com/resident/"
               "elections/unofficial__results.php (and official_canvass_"
               "results.php) for a name following 'Nov 2025 Municipal "
               "Precinct Summary.pdf' or '2026 Primary Unofficial Results "
               "Precinct Summary.pdf'. Seven guesses at that pattern were "
               "tried directly and all 404. Re-probed 2026-11-13, "
               "byte-identical and unchanged, and the official canvass page "
               "has NO 2026 General category at all yet. The sharper lead: "
               "for Nov 2024 that OFFICIAL page eventually carried an "
               "'Official Returns by Precinct' category of ten flat files at "
               "the site root, one per precinct, named '<Precinct Name>.pdf' "
               "-- including the county's own typo, 'Gibosn Township.pdf'. "
               "All 16 of those names were checked on 11/13 and every "
               "Last-Modified is still 2025 or May 2026, so none has been "
               "overwritten with November content. Opened on 2026-11-15: "
               "all 16 are image-only Ricoh copier scans (no text layer), "
               "every one dated March 2025. The ten November 2024 files "
               "(uploaded 3/28/2025) are complete five-page Electionware "
               "Summary Results Reports for one precinct each, every "
               "contest with an Election Day / Mail / Provisional split, "
               "printed 02/04/2025 -- so Cameron's 2024 general precinct "
               "returns appeared about five months after the election, while "
               "election night (11/6/2024) and the certified return (posted "
               "12/2/2024) were county-wide only. The primary set (3/11/2025, "
               "14 pages each) shares four names with the November set -- "
               "Driftwood Borough, Grove, Lumber and Portage Township -- "
               "and those four primary links now serve the November files, "
               "so a later upload under the same name silently replaces the "
               "earlier one. A 2026 per-precinct upload would therefore show "
               "up first as a new Last-Modified on these same URLs. Eight more "
               "2026 filename guesses all 404",
    "Warren": "nothing precinct-level posted for 11/3/2026, and this was "
              "settled by walking the DocumentCenter rather than the page: "
              "4040 (the county-wide Post Adjudication Summary) is the "
              "highest id the site serves at all, with 4041-4080 answering "
              "404, so there is no unlinked precinct file to find. See the "
              "ruled-out note for the files that do exist",
}
# Domains the crawl believed that are not the county. Each of these fetched a
# clean 200 and contained no results link, which is what put the county in the
# "0 pdf(s)" bucket; the page was a parked domain for sale, not a county site.
CORRECT_SITE = {
    "Lehigh": ("https://www.lehighcounty.org/",
               "lehighcountypa.gov is parked"),
    "Washington": ("https://www.washcopa.gov/",
                   "washingtoncounty.org is parked and for sale"),
    "Blair": ("https://www.blaircountypa.gov/",
              "blaircounty.org redirects to an ad tracker"),
    "Mifflin": ("https://www.mifflincountypa.gov/",
                "mifflincounty.org is parked and for sale"),
    "Perry": ("https://perryco.org/", "perrycounty.org is parked"),
    "Cameron": ("https://www.cameroncountypa.com/",
                "cameroncountypa.org is parked"),
    "Elk": ("https://countyofelkpa.gov/",
            "co.elk.pa.us serves an error page at its root"),
    "Union": ("https://sites.google.com/unionco.org/unioncoelections/home",
              "the elections office site is a Google Site"),
    "Greene": ("https://greenecountypa.gov/",
               "co.greene.pa.us now redirects to greenecountypa.gov"),
    "Northampton": ("https://www.norcopa.gov/",
                    "northamptoncounty.org times out; norcopa.gov is "
                    "the county"),
    "Snyder": ("https://www.snydercounty.org/",
               "reachable all along -- the host serves an incomplete "
               "certificate chain, so curl and LibreSSL clients fail "
               "where urllib on the macOS trust store succeeds"),
    "Montour": ("https://www.montourcounty.gov/",
                "montourco.org times out and www.montourco.org resets; "
                "the county is at montourcounty.gov, which no "
                "hostname pattern the crawl tried would reach"),
}
# Why the crawler recorded "HTTPError/URLError on fetch" for the nine counties
# it never reached -- measured one host at a time, because they are not one
# problem and only two of them are actually hard.
UNREACHED = {
    "Lackawanna": "reachable by plain urllib today; the crawl had the wrong "
                  "path, not a block",
    "McKean": "reachable by plain urllib today; wrong path, not a block",
    "Clarion": "reachable by plain urllib today; wrong path, not a block",
    "Greene": "reachable by plain urllib today, at greenecountypa.gov",
    "Venango": "403s a bare urllib request and answers a Chrome User-Agent -- "
               "one header would have reached it",
    "Westmoreland": "403s every scripted client regardless of headers; its "
                    "results are on Clarity anyway, linked from the page a "
                    "browser can read",
    "Clinton": "403s urllib on the TLS handshake, not on the request: the "
               "identical header set curl gets a 200 with gets a 403 from "
               "urllib. fetch_pdf.py falls back to curl for this county",
    "Bedford": "reachable, and not blocked -- the 'unreachable' was only "
               "the HTTPError on the first fetch. The Esri layer the crawl "
               "and arcgis_sources.json recorded is the 2022 election, but "
               "the county's results page links a different, live dashboard "
               "(see portion_sources.json)",
    "Northampton": "not unreachable -- the wrong host. "
                   "northamptoncounty.org times out; the county is "
                   "norcopa.gov, which answers 200, and its elections "
                   "section links Live Voter Turnout",
    "Snyder": "not blocked: snydercounty.org serves an incomplete "
              "certificate chain, so curl fails with 'unable to get "
              "local issuer certificate' while urllib on the macOS "
              "trust store fetches it fine. Its precinct report "
              "downloads over urllib, which is what fetch_pdf.py uses",
    "Montour": "not unreachable -- the wrong host, and not one any "
               "pattern would guess: montourco.org and its www form "
               "both fail, and the county is montourcounty.gov",
}
# Where the probe never classified a county but hand-checking since has, say
# what it actually publishes rather than leaving the row reading "unknown".
VENDOR_FIX = {
    "Clarion": ("pdf", "county-wide Election Summary Report (PDF)"),
    "Venango": ("pdf", "Electionware precinct report, titled 'Precinct "
                       "Summary Report - ...' from the 2022 general through the "
                       "2024 primary and 'Summary Results Report' for the 2024 "
                       "general; this "
                       "folder's parser reads both; none posted yet for "
                       "11/3/2026"),
    "Bedford": ("arcgis_layer_stale", "Esri feature layer, 2022 election"),
    "Montour": ("electionware_pdf", "ES&S Electionware Summary Results "
                                    "Report (PDF), posted per election "
                                    "under a getmedia GUID; none yet "
                                    "for 11/3/2026"),
}

# Things established by hand about a county we already fetch -- usually a
# question someone will otherwise ask again. Appended to whatever note the
# county's vendor produced.
EXTRA_NOTE = {
    "Wyoming": (
        "WATCH THE UPLOADS, NOT THE WORD 'precinct'. The recorded watch query "
        "is /wp-json/wp/v2/media?search=precinct, and it would have missed "
        "precinct tallies it is meant to catch -- 2025's two are named "
        "2025-Municipal-Primary-Totals.pdf and 2025-Municipal-Totals-v2.pdf "
        "(corrected 2026-11-15: 2024-official-tally.pdf, the example first "
        "given, is the county-wide 11/8/2024 rollup; 2024's precinct file is "
        "2024-OFFICIAL-PRECINCT-Presidential.pdf). List the newest uploads instead "
        "(/wp-json/wp/v2/media?orderby=date&order=desc&per_page=25) and read "
        "every election-shaped name. Re-checked 2026-11-14 that way: nothing "
        "since the 11/5 county-wide rollup, only agendas. The 2026 primary's "
        "OFFICIAL file is a 6-page 'All Precincts' Statement of Votes Cast, "
        "county-wide, which is what the folder already said. The county's "
        "Esri org holds no results layer -- its VOTING_gdb service is "
        "polling places and districts, last edited May 2023. The tallies "
        "are Excel sheets with a text layer (one row per district), so they "
        "need a reader, not transcription; names drift by year and needed "
        "three fixes for 28 of 28 against the county layer in both 2024 and "
        "2025 -- see sources.Wyoming.join_tested"),
    "Venango": (
        "ElectionDay.pdf is served over plain HTTP only -- the home page "
        "links http://venangopa.us/vcresults/ElectionDay.pdf, and an https "
        "request fails at TLS with no status at all, which reads exactly "
        "like a missing file. Re-checked 2026-11-14 over http: unchanged. "
        "The same second domain carries gis.venangopa.us, linked from the "
        "county home page and never covered by the geometry sweep, which "
        "probed hostnames under venangocountypa.gov only. It is a real host, "
        "not a wildcard -- an IIS server running a WorldView Solutions "
        "ParcelViewer of about 2009 (jQuery 1.3.2), with no /arcgis/rest, "
        "/server or /portal behind it. Parcels only; no precinct layer"),
    "Chester": (
        "was in the ruled-out list and should not have been: chesco.org/DocumentCenter holds a county summary, and the precinct report is on Live Voter Turnout, linked from /156/Voter-Services. Its 230 precincts sum to 244,574 against the state's 244,510, which is 64 AHEAD rather than behind -- the export is stamped 11/11/2026 1:12 PM and the state's county upload has not caught up, the same situation as Delaware and York. Its own summary export checks out: 41 county totals, none off"),
    "Monroe": (
        "was in the ruled-out list and should not have been: the only results link on the county's elections page is an Act 88 notice, and the app is on a different hostname nothing there points at -- the same shape of mistake as Montgomery on gis.montcopa.org. Reconciles to the state to the vote (37,246 / 22,869 / 1,004). Its boundary layer has the right 55 polygons but only 21 join by name, and the cause is one convention: the GIS layer numbers its precincts ('Barrett 1') where the results app spells them out ('Barrett One'). Normalizing one word to a digit on the join key takes it to 55 of 55; the results keep the county's own spelling"),
    "Forest": (
        "the recorded general2.xlsx is NOT 2026: it is a 2017 general "
        "PRIMARY workbook (the Excel core properties say created 2017-05-08, "
        "modified 2017-05-19; 'Final results were compiled ... May 19, "
        "2017'), still linked from the county's homepage. The real file is "
        "'2026 November Precinct Report' on elections_and_voter_regisration."
        "php -- an Electionware Summary Results Report with ONLY a TOTAL "
        "column (no vote-method buckets), 9 precincts, which "
        "electionware_pdf.py now reads (the row is a single 'Total' cell). "
        "Reconciled to the state's 718 / 1,123 / 37, with no split. No xlsx "
        "fetcher was written because there is no 2026 xlsx. 2026-12-01: that "
        "unofficial PDF (11/06, dead since 11/24) is superseded by the "
        "county's OFFICIAL 11/19 precinct report, an image-only scan "
        "transcribed by eye (transcriptions/Forest.csv) -- governor, "
        "Congress 15 and House 65, all with the eday/mail/prov split, each "
        "exact to the state in every method, and every precinct total the "
        "same as the unofficial file's"),
    "Indiana": (
        "the recorded INDIANA-COUNTY-POLLING-PLACES-2026-1.pdf is a "
        "polling-place list, not results. The real files -- Precinct-2.pdf "
        "(70-page Electionware precinct report, 11/10/2026 11:01 AM) and "
        "Summary-2.pdf -- are NOT linked from the county's elections page; "
        "they turned up only in the WordPress media library "
        "(wp-json/wp/v2/media?orderby=date), uploaded 11/10. Reconciles to "
        "the vote, three-way split. The '-2' suffix suggests earlier uploads "
        "were replaced, so the URL may change on an official re-post"),
    "Clearfield": (
        "results now exist: the election page links a 'Precinct Summary' "
        "(DocumentCenter/View/1202, Electionware, 63 precincts, 11/09/2026 "
        "11:36 AM) and an Act 88 'Mail-In/Absentee Results' notice that is "
        "not results. Reconciles to the vote; the geometry from the Esri "
        "layer is unchanged"),
    "Bedford": (
        "FOUND, and the not_yet entry in arcgis_sources.json is the wrong "
        "service: that layer (ElectionResults_dashboard, owner "
        "Bedford_Planning) holds the 2022 election and was last edited in "
        "2023. The county's results page links a different dashboard, "
        "Election_Results (owner ATCS_bedford, 11/3/2026 8:39 PM), reading "
        "'Colorado Export by Portion' (item 78eb292c..., 11/3/2026 10:02 "
        "PM): 40 precincts, Election Day / Mail-In / Provisional, read by "
        "fetch_portion.py. Election Day and Mail-In match the state to the "
        "vote; the state's own county total is 46 higher than its own "
        "splits. The same owner's 'Voting_Precinct' layer (item f32ed1cd...) "
        "holds the 2026 boundaries and has not been fetched"),
    "Fulton": (
        "the recorded '2025-09-09 Election Board Agenda.pdf' is a meeting "
        "agenda; results are at election-results.php -> "
        "elections-enr-2026b.php (13 municipal PDFs + Cumulative Results.pdf "
        "under /files/elections/live-results/2026/General Election/). The "
        "municipal files are the 11/3 election-night print (8:44-10:00 PM); "
        "the county-wide Cumulative file, run 11/10 1:14 PM, equals the "
        "state to the vote. Election Day matches the state exactly in the "
        "municipal files; mail is short 7 Shapiro / 2 Garrity and provisional "
        "is all zeros against the state's 6 / 9. The certified file "
        "('2026b Certified Results.pdf') 404s until the county certifies"),
    "Schuylkill": (
        "the file fetched is the 'Unofficial Final Results -- Precinct "
        "Summary' print of 11/04/2026 11:02 AM, and it reconciles to the "
        "state to the vote on all three candidates and on both the Election "
        "Day and mail splits (20,248 / 26,812 / 873), with 71 write-ins "
        "besides. It prints no 'Total Votes Cast' row, so the parser's own "
        "contest check has nothing to work against and the state is the only "
        "arithmetic holding it. The county posts a new file per print rather "
        "than overwriting one -- zero_file_, update_one_, update_two_, "
        "General_Election_2026_, election_summary_laptop, then this one -- so "
        "an official re-post will land at a NEW filename under 2026/General/ "
        "and will not be picked up by re-fetching this URL. Its links were "
        "missed by the crawl because the CMS emits 'href= \"...\"', with a "
        "space after the equals sign"),
    "Bucks": (
        "the missing vote-method split was chased to the end and is not "
        "there: the ENR offers Precincts_{eid}.csv alongside the PDF "
        "(DownloadReport's 'precinct' report) and its columns are Precinct, "
        "Contest Name, Candidate Name, Votes, Voter Turnout -- the same "
        "totals, no split -- while precinct_detail and contestbyprecinct in "
        "CSV both 404. The county's own GIS organization (Esri org "
        "SP47Tddf7RK32lBU, 534 items) publishes Elections_gdb and Bucks "
        "County Voting Precincts, and both hold only the 304 precinct "
        "polygons and 200 polling places -- no results layer. The split "
        "exists county-wide in summary_{eid}.csv and nowhere below it"),
    "Mifflin": (
        "boundaries FOUND, and the arcgis_sources.json not_yet entry that "
        "said gis.mifflincountypa.gov 'serves only imagery and contours -- "
        "no election folder' was reading the top of a listing, not the "
        "listing: the host is a full ArcGIS Enterprise 12.1 stack and "
        "Hosted/voting_districts holds 26 polygons with MUNICIPALITY and "
        "PRECINCT, beside voting_places and a 'Mifflin County Elections "
        "Map_2026' web map. 26 of 26 join on one spelling rule (the layer "
        "abbreviates Brown Township's Big Valley precinct to 'BV'), which "
        "replaces the state 2020 VTD slice's 77%"),
    "Clarion": (
        "boundaries FOUND while results are still county-wide only. The "
        "county's Esri organization is ClarionCounty (vPnMbqTxbhNgGUqs), not "
        "the clarion.maps.arcgis.com the not_yet entry ruled out, which is "
        "PennWest University; the org id came out of the HTML of "
        "gis-clarioncounty.hub.arcgis.com, linked from the county's own site. "
        "Layer 11 of a service called Map_WFL1 is Voting_Districts, 41 "
        "polygons, found through a web map called 'Election Map'. Keyed on "
        "MUNICIPALI plus WARD because DESIGNATIO repeats. The state's 2020 "
        "VTD slice also has 41, but the two sets differ in two offsetting "
        "places, so the agreement is in the count only"),
}
# The page to watch, where the crawl's results_url is not it. Cameron's is the
# parked cameroncountypa.org (see CORRECT_SITE) and Venango's carries the
# crawler's doubled path segment, so both would send the next pass to the wrong
# place even though the note names the right one.
RESULTS_PAGE = {
    "Cameron": ("https://www.cameroncountypa.com/resident/elections/"
                "unofficial__results.php", "Unofficial Results"),
    "Venango": ("https://www.venangocountypa.gov/departments/voters_elections/"
                "election_results_archive.php", "Election Results Archive"),
}
# A vendor the probe names but nothing here fetches yet: what it would take.
PLANNED = {
    "arcgis": "data is in an Esri feature service behind the web app",
    "pdf": "PDF; check it is the precinct report, not a county summary",
    "xlsx": "spreadsheet, directly parseable",
    "csv": "csv, directly parseable",
    "enhanced_voting": "JSON behind the React page",
    "electionware_pdf_per_precinct": "one Electionware PDF per precinct",
    "sovc_crosstab_pdf": "Dominion SOVC in the rotated cross-tab layout",
    "sovc_crosstab_pdf_grouped": "Dominion SOVC cross-tab, but split across "
                                 "page groups sovc_crosstab_pdf.py does not "
                                 "yet follow",
    "hart_precinct_pdf": "Hart Precinct Summary Report",
    "countysuite": "CountySuite (Teleosoft) ASP.NET pages, one per precinct",
    "arcgis_layer_stale": "Esri feature layer, but not this election",
    "dominion_enr": "Dominion hosted ENR",
    "html": "table rendered in the page, needs a scraper",
    "clarity_stale": "links old Clarity elections only; no 11/3/2026 site found",
    "unknown": "",
}


def have_results():
    """Counties with precinct results in the governor file."""
    path = os.path.join(HERE, "pa_2026_governor_precinct.csv")
    if not os.path.exists(path):
        return set()
    with open(path) as f:
        return {r["county"] for r in csv.DictReader(f)}


def geo_held():
    """County -> (polygon count, joined, precincts) for every file in geo/.

    The join is measured here rather than quoted, by the same code
    `check_geo_join.py` prints, so the inventory cannot drift from it. It is
    all local arithmetic on files already on disk -- no network.
    """
    import re
    import check_geo_join as J
    res = J.results_by_county()
    try:
        with open(os.path.join(HERE, "arcgis_sources.json")) as f:
            src = json.load(f).get("sources", {})
    except Exception:
        src = {}
    out = {}
    d = os.path.join(HERE, "geo")
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not name.endswith("_precincts.geojson"):
            continue
        county = name.split("_precincts")[0]
        try:
            with open(os.path.join(d, name)) as f:
                feats = json.load(f).get("features", [])
        except Exception:
            continue
        labels = [f.get("properties", {}).get("precinct", "") for f in feats]
        names = res.get(county, [])
        subs = [(re.compile(p, re.I), r)
                for p, r in (src.get(county, {}).get("res_sub") or [])]
        # res_sub repairs a results-side spelling, but once `--write` has run
        # the polygon labels carry that same results spelling -- Greene's
        # 'Greenetownship' -- so repairing only the results side would undo the
        # join it exists to make. Apply it to both sides; on a label still in
        # the GIS spelling it matches nothing and changes nothing.
        def fix(n):
            for p, rep in subs:
                n = p.sub(rep, n).strip()
            return n
        clean = [fix(n) for n in names]
        labels = [fix(n) for n in labels]
        pairs, _, _ = J.match(labels, clean)
        out[county] = (len(feats), len(set(pairs.values())), len(set(clean)))
    return out


def read(path, key="county"):
    try:
        with open(path, newline="") as f:
            return {r[key]: r for r in csv.DictReader(f)}
    except FileNotFoundError:
        return {}


def main():
    base = read(OUT)
    sites = read(os.path.join(HERE, "county_sites.csv"))
    probe = read(os.path.join(HERE, "vendor_probe.csv"))
    eids = C.eids()
    philly = "Philadelphia"
    with open(os.path.join(HERE, "pdf_sources.json")) as f:
        ew = json.load(f)
    pdfs, partial = ew["sources"], ew.get("partial", {})
    stale = ew.get("stale", {})
    pdf_notes = {k: v for k, v in ew.get("notes", {}).items()
                 if not k.startswith("_")}
    import fetch_lvt
    lvt = fetch_lvt.SOURCES
    with open(os.path.join(HERE, "arcgis_sources.json")) as f:
        arcgis = json.load(f)
    esri, not_esri = arcgis["sources"], arcgis.get("not_yet", {})
    # Counties whose RESULTS another fetcher owns, so that an Esri entry for
    # them is a boundary source and nothing more. Taken from the governor file
    # rather than hard-coded, so it cannot drift.
    res_counties = have_results()
    RESULTS_ELSEWHERE = {c for c in res_counties
                         if esri.get(c, {}).get("geometry_only")}
    geo = geo_held()
    with open(os.path.join(HERE, "countysuite_sources.json")) as f:
        csuite = json.load(f)["sources"]
    with open(os.path.join(HERE, "enhanced_voting_sources.json")) as f:
        ev = json.load(f)["sources"]
    def _src(name):
        try:
            with open(os.path.join(HERE, name)) as f:
                return json.load(f)["sources"]
        except OSError:
            return {}
    hart = _src("hart_sources.json")
    portion = _src("portion_sources.json")
    ssrs = _src("ssrs_sources.json")
    transcribed = {}
    for jp in glob.glob(os.path.join(HERE, "transcriptions", "*.json")):
        with open(jp) as f:
            m = json.load(f)
        transcribed[m["county"]] = m
    # Which parser actually read each PDF county, as the last fetch recorded.
    try:
        with open(os.path.join(HERE, "snapshots", "state.json")) as f:
            parsers = {k: v.get("parser", "") for k, v in json.load(f).items()}
    except Exception:
        parsers = {}
    PARSER_VENDOR = {"ew": "electionware_pdf", "sovc": "sovc_pdf",
                     "sovcx": "sovc_crosstab_pdf",
                     "sovcxg": "sovc_crosstab_grouped",
                     "dsum": "dominion_summary_pdf"}
    # Counties that post the same report for an election that is not this one.
    # Worth carrying, because the file usually reappears at a similar path.
    waiting = {c: v.split(" -- ")[-1] for c, v in
               ew.get("wrong_election", {}).items()}

    rows = []
    for county, old in sorted(base.items()):
        r = {c: old.get(c, "") for c in COLS}
        s, p = sites.get(county, {}), probe.get(county, {})
        r["site"] = s.get("site", "") or r["site"]
        if county in CORRECT_SITE:            # over whatever the crawl guessed
            r["site"] = CORRECT_SITE[county][0]
        r["elections_url"] = s.get("elections_url", "") or r["elections_url"]

        if county in eids:
            eid = eids[county]
            r.update(vendor="clarity", eid=eid, precinct_level="yes",
                     verified=TODAY,
                     format=FETCHED["clarity"][0],
                     results_url=f"{C.BASE}/{county}/{eid}/",
                     results_label="Clarity election night reporting",
                     note=FETCHED["clarity"][1])
        elif county in pdfs:
            vendor = PARSER_VENDOR.get(parsers.get(county, ""),
                                       "electionware_pdf")
            note = FETCHED[vendor][1]
            if county in partial:
                note += f"; {partial[county]}"
            if county in stale:
                note += f"; {stale[county]}"
            if county in pdf_notes:
                note += f"; {pdf_notes[county]}"
            level = "yes"
            if county in partial:
                level = "partial"
            elif county in stale:
                level = "behind the canvass"
            r.update(vendor=vendor, precinct_level=level,
                     verified=TODAY, format=FETCHED[vendor][0],
                     results_url=pdfs[county],
                     results_label="precinct report (PDF)", note=note)
        elif county == "Montgomery":
            r.update(vendor="montco_opendata", precinct_level="yes",
                     verified=TODAY, format=FETCHED["montco_opendata"][0],
                     results_url="https://gis.montcopa.org/opendata/GE2026/",
                     results_label="GIS open data: results.json",
                     note=FETCHED["montco_opendata"][1]
                     + "; the county's own results page posts a county-wide "
                       "summary only, and the GIS site is on a different "
                       "hostname with no link from the elections pages, which "
                       "is why the crawl never saw it")
        elif county in esri and not (esri[county].get("geometry_only")
                                     and county in RESULTS_ELSEWHERE):
            # A geometry_only entry must not claim the row of a county whose
            # RESULTS come from another fetcher: Philadelphia's own export and
            # Lehigh's Live Voter Turnout export are what those counties
            # publish, and an Esri boundary layer beside them is geometry, not
            # a results vendor. Those counties get the `boundaries` column
            # below and keep their own vendor. Only a county with no results
            # anywhere -- Clearfield -- reads "boundaries only". Monroe
            # was in that list until fetch_monroe.py; it is now a county with
            # results and a boundary layer, like Philadelphia and Lehigh.
            cfg = esri[county]
            geo_only = cfg.get("geometry_only")
            r.update(vendor="arcgis_layer",
                     precinct_level="boundaries only" if geo_only else "yes",
                     verified=TODAY,
                     format=("Esri feature layer, precinct polygons only"
                             if geo_only else FETCHED["arcgis_layer"][0]),
                     results_url=cfg.get("dashboard") or cfg.get("webmap", ""),
                     results_label=("Voting precincts layer" if geo_only
                                    else "2026 General Election Results Dashboard"),
                     note=f"fetch_arcgis.py; {cfg.get('note','')}")
        elif county in csuite:
            r.update(vendor="countysuite", precinct_level="yes",
                     verified=TODAY, format=FETCHED["countysuite"][0],
                     results_url=csuite[county],
                     results_label="CountySuite Elections Results",
                     note=FETCHED["countysuite"][1])
        elif county in ev:
            cfg = ev[county]
            r.update(vendor="enhanced_voting", precinct_level="yes",
                     verified=TODAY, format=FETCHED["enhanced_voting"][0],
                     results_url=cfg.get("public_page", ""),
                     results_label="Enhanced Voting results site",
                     note=FETCHED["enhanced_voting"][1]
                     + "; the API is /results/public/api/elections/"
                     + f"{cfg['jurisdiction']}/{cfg['election']}/data, and "
                       "/data/ballot-item/<id> beside it carries the "
                       "per-precinct breakdown")
        elif county == "Monroe":
            r.update(vendor="monroe_app", precinct_level="yes",
                     verified=TODAY, format=FETCHED["monroe_app"][0],
                     results_url="https://agencies2.monroecountypa.gov/"
                                 "ElectionResults",
                     results_label="Monroe County Election Results",
                     note=FETCHED["monroe_app"][1])
        elif county == "Dauphin":
            r.update(vendor="dauphin_app", precinct_level="yes",
                     verified=TODAY, format=FETCHED["dauphin_app"][0],
                     results_url="https://elections.dauphincounty.gov/?key=42",
                     results_label="2026 General Election Results",
                     note=FETCHED["dauphin_app"][1])
        elif county in hart:
            r.update(vendor="hart", precinct_level="yes", verified=TODAY,
                     format=FETCHED["hart"][0],
                     results_url=hart[county]["page"],
                     results_label="Election Results by Precinct",
                     note=FETCHED["hart"][1])
        elif county in portion:
            cfg = portion[county]
            r.update(vendor="portion", precinct_level="yes", verified=TODAY,
                     format=FETCHED["portion"][0],
                     results_url=cfg["dashboard"],
                     results_label="Election Results dashboard",
                     note=FETCHED["portion"][1] + "; " + cfg.get("note", ""))
        elif county in ssrs:
            cfg = ssrs[county]
            r.update(vendor="ssrs", precinct_level="behind the canvass",
                     verified=TODAY, format=FETCHED["ssrs"][0],
                     results_url=cfg["page"],
                     results_label="Election Night Results",
                     note=FETCHED["ssrs"][1] + "; " + cfg.get("note", ""))
        elif county in lvt:
            # Northampton's export is the election-night one, so the same
            # stale table the PDF counties use applies here.
            note = FETCHED["lvt"][1]
            level = "yes"
            if county in stale:
                note += f"; {stale[county]}"
                level = "behind the canvass"
            if county in pdf_notes:
                note += f"; {pdf_notes[county]}"
            r.update(vendor="lvt", precinct_level=level, verified=TODAY,
                     format=FETCHED["lvt"][0], results_url=lvt[county],
                     results_label="Summary Report Contest by Precinct",
                     note=note)
        elif county == philly:
            r.update(vendor="pa_enr_aspx", precinct_level="yes", verified=TODAY,
                     format=FETCHED["pa_enr_aspx"][0],
                     results_url="https://philadelphiaresults.azurewebsites.us/"
                                 "ResultsExport.aspx",
                     results_label="County Exports -> Philadelphia",
                     note=FETCHED["pa_enr_aspx"][1])
        elif county in transcribed:
            m = transcribed[county]
            checks = " ".join(x for x in (
                ("Checked against " + m["check_against"])
                if m.get("check_against") else "",
                m.get("second_check", ""), m.get("checks", "")) if x)
            r.update(vendor="transcribed", precinct_level="yes (transcribed)",
                     verified=TODAY, format=FETCHED["transcribed"][0],
                     results_url=m.get("source_page") or m.get("source", ""),
                     results_label=m.get(
                         "results_label",
                         "UNOFFICIAL-<Precinct>-Results-General-2026.pdf"),
                     note=FETCHED["transcribed"][1] + "; " + m["what"] + " "
                     + m["how"] + " " + checks)
        elif p:
            vendor = p.get("vendor", "") or "unknown"
            # The probe reads "clarity" off any clarityelections link, and
            # several counties link only their *archive* of old Clarity
            # elections. Without a verified 11/3/2026 EID that is not a source.
            if vendor == "clarity":
                vendor = "clarity_stale"
            r.update(vendor=vendor,
                     results_url=p.get("data_url") or p.get("probed_url", ""),
                     results_label=p.get("data_label", "") or s.get("results_label", ""),
                     precinct_level=("likely" if p.get("precinct_hint") == "yes"
                                     else ""),
                     format=p.get("content_type", ""),
                     note=p.get("note", "") or PLANNED.get(vendor, ""))
            if county in WAITING:
                r["note"] = WAITING[county]
                r["verified"] = TODAY
            if county in waiting:
                r["note"] = ("posts the Electionware precinct report, but "
                             + waiting[county])
                r["verified"] = TODAY
            if county in NOT_PRECINCT:
                r["precinct_level"] = "no"
                r["note"] = NOT_PRECINCT[county]
                r["verified"] = TODAY
            if county in NEEDS_READER:
                v, level, url, label, why = NEEDS_READER[county]
                r.update(vendor=v, precinct_level=level, results_url=url,
                         results_label=label, note=why, verified=TODAY)
        # Whatever branch claimed the county, say so where the crawl had the
        # wrong domain -- that, not a parser, is why it read "0 pdf(s)".
        if county in RESULTS_PAGE:
            r["results_url"], r["results_label"] = RESULTS_PAGE[county]
        if county in CORRECT_SITE:
            r["note"] = (r["note"] + "; " if r["note"] else "") + \
                "the crawl had the wrong domain -- " + CORRECT_SITE[county][1]
        if county in VENDOR_FIX and r["vendor"] in ("", "unknown"):
            r["vendor"], r["format"] = VENDOR_FIX[county]
        if county in EXTRA_NOTE:
            r["note"] = (r["note"] + "; " if r["note"] else "") + \
                EXTRA_NOTE[county]
            r["verified"] = TODAY
        if county in UNREACHED:
            r["note"] = (r["note"] + "; " if r["note"] else "") + \
                "crawl said unreachable: " + UNREACHED[county]
            r["verified"] = TODAY

        # The boundaries column: the other axis of this folder, and a record
        # of the negatives as much as the positives, so that a later pass does
        # not repeat a search that has already failed. Positives carry the
        # measured join against this county's own precinct names
        # (check_geo_join.py re-measures it); negatives carry the reason.
        cfg = esri.get(county, {})
        if county in geo:
            n, joined, prec = geo[county]
            how = cfg.get("vintage") or (
                "county GIS, fetch_arcgis.py" if cfg
                else "shipped with the results")
            join = (f"{joined:,} of {prec:,} precincts" if prec
                    else "no results here yet")
            r["boundaries"] = f"{n:,} polygons; {how}; joins {join}"
            fills = os.path.join(HERE, "geo", f"{county}_cells.geojson")
            if os.path.exists(fills):
                with open(fills) as f:
                    props = [x["properties"] for x in json.load(f)["features"]]
                r["boundaries"] += (f"; {sum(x['precincts'] for x in props)} of "
                                    f"the {prec - joined} unjoined filled by "
                                    f"{len(props)} stand-in cell(s), "
                                    "build_muni_cells.py")
        elif county in not_esri:
            why = not_esri[county]
            rate = why.get("state_vtd_join")
            cells = os.path.join(HERE, "geo", f"{county}_cells.geojson")
            stand = ""
            if os.path.exists(cells):
                with open(cells) as f:
                    props = [x["properties"] for x in json.load(f)["features"]]
                n_of = lambda k: sum(x["precincts"] for x in props
                                     if x["confidence"] == k)
                stand = (f"stand-in cells only ({len(props)} cells: "
                         f"{n_of('exact')} precincts exact, "
                         f"{n_of('provisional')} provisional, "
                         f"{n_of('aggregate')} in larger cells; "
                         "build_muni_cells.py); ")
            r["boundaries"] = ("none -- " + stand +
                               (f"state 2020 VTD layer joins only {rate}; "
                                if rate else "") +
                               "see arcgis_sources.json not_yet")
        else:
            r["boundaries"] = "none -- not searched for yet"
        rows.append(r)

    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)

    import collections
    tally = collections.Counter(r["vendor"] or "unknown" for r in rows)
    fetched = [r["county"] for r in rows if r["vendor"] in FETCHED]
    print(f"{len(rows)} counties -> {os.path.basename(OUT)}")
    print("  fetched now:", ", ".join(fetched))
    print("  vendors:", ", ".join(f"{v} {k}" for k, v in tally.most_common()))


if __name__ == "__main__":
    main()
