#!/usr/bin/env python3
"""Assemble `in_2026_precinct_sources.csv` -- one row per Indiana county --
from the three things already measured, plus a seed of hand-verified rows.

Inputs, all produced by the other scripts here:
  geo/county_precinct_counts.csv    precinct counts, from the 2026 state layer
  enr_county_turnout_2026.csv       RV / ballots / absentee, from the state feed
  county_election_offices.csv       office name, address, phone, from the feed

Counties are ranked by registered voters, as in the Texas inventory, so the two
can be read the same way. The rank is computed only over counties that have
filed turnout -- 26 had filed nothing two days after the election, Marion and
Lake among them -- and those rows carry rank 0 and `reports_turnout=no` rather
than a fabricated position.

`verification` means the same thing it does in the Texas file: `verified` = the
artifact was fetched, `verified-pattern` = the equivalent file was fetched for a
prior election and the 2026 path exists, `partial` = page identified but not the
report, `not verified` = unresolved.

    ./build_tracker.py [--out in_2026_precinct_sources.csv]
"""
import argparse, csv, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CENSUS = ("https://www2.census.gov/geo/docs/reference/codes2020/"
          "national_county2020.txt")

COLUMNS = ["fips", "fips3", "county", "rank_by_rv", "registered_voters",
           "ballots_cast", "absentee_pct", "reports_turnout", "precincts",
           "platform", "results_url", "precinct_data_url", "format_notes",
           "verification", "office_phone"]

# Hand-verified rows. Everything else starts empty on purpose: an unverified
# guess in a source inventory is worse than a blank, because the blank is
# honest about needing a lookup.
SEED = {
    "Marion": dict(
        platform="county-hosted (indy.gov workflow page)",
        results_url="https://www.indy.gov/workflow/election-results",
        precinct_data_url="",
        format_notes=("page states certified precinct results download opens "
                      "after noon 11/16/2026: 'Certified 2026 General Election "
                      "Results by Precinct'; unofficial posted 11/4"),
        verification="partial"),
    "St. Joseph": dict(
        platform="county-hosted (sjcindiana.gov)",
        results_url="https://www.sjcindiana.gov/2392/Election-Results",
        precinct_data_url="",
        format_notes=("standing filename pattern OfficialResultsByPrecinct_"
                      "Election_Summary; 2026 primary by precinct already posted"),
        verification="partial"),
    "Tippecanoe": dict(
        platform="county-hosted (tippecanoe.in.gov)",
        results_url="https://www.tippecanoe.in.gov/451/Election-Results",
        precinct_data_url="",
        format_notes=("2026 primary posted as summary + precinct PDFs; general "
                      "not yet posted. Vote-center county -- returns may be by "
                      "center, not by home precinct"),
        verification="partial"),
    # The next three refuse scripted clients outright (403 to curl and to the
    # crawler, with or without full browser headers), so they were resolved in
    # a real browser instead. Same situation as the two Cloudflare counties in
    # the Texas inventory.
    "Allen": dict(
        platform="county-hosted (CivicEngage, allencounty.in.gov)",
        results_url="https://www.allencounty.in.gov/1241/2026-Results",
        precinct_data_url=("https://www.allencounty.in.gov/DocumentCenter/View/"
                           "15334/2026-General-Unofficial-Election-Night-Results-PDF"),
        format_notes=("2026 General Unofficial Election Night Results (PDF) is "
                      "up; the precinct-by-precinct file follows at certification "
                      "-- cf. '2018 General Precinct by Precinct Results' at "
                      "/documentcenter/view/9403. Vote-center county. Host 403s "
                      "scripted clients; needs a browser fetch"),
        verification="verified-pattern"),
    "Vanderburgh": dict(
        platform="county-hosted (eGov, evansvillegov.org/county -- consolidated "
                 "with Evansville; the co.vanderburgh name has lapsed)",
        results_url=("https://www.evansvillegov.org/county/topic/index.php"
                     "?topicid=1209&structureid=329"),
        precinct_data_url=("https://www.evansvillegov.org/egov/documents/"
                           "1778764383_58888.pdf"),
        format_notes=("'Election Result Reports' carries an official precinct "
                      "report for every election back to 2018, 2026 primary "
                      "included; the 2026 general report lands in the same list"),
        verification="verified-pattern"),
    "Delaware": dict(
        platform="county-hosted (co.delaware.in.us)",
        results_url="", precinct_data_url="",
        format_notes="host 403s every scripted client; needs a browser fetch",
        verification="not verified"),
    "Elkhart": dict(
        platform="county-hosted (elkhartcounty.com)",
        results_url="", precinct_data_url="",
        format_notes="host 403s every scripted client; needs a browser fetch",
        verification="not verified"),
    "LaPorte": dict(
        platform="county-hosted (laportecounty.in.gov)",
        results_url="", precinct_data_url="",
        format_notes=("homepage redirects to login_up.php -- site is behind an "
                      "auth gate; needs a browser fetch"),
        verification="not verified"),

    # --- Second pass, November 5, 2026 -----------------------------------
    # EMS (the vendor nearly every Indiana county runs) emits two reports
    # whose headers differ by one word: "Election Summary Report" is
    # countywide, "Precinct Summary Report" is per-precinct. Both carry
    # "<County> County, Indiana / 2026 General Election / IN<CCC>G26", so a
    # crawler keying on the election name grabs the wrong one about half the
    # time. Every row below records which one the county has actually posted.
    "Delaware": dict(
        platform="county election-night site (delawarecountyelectionday.com)",
        results_url="https://www.delawarecountyelectionday.com/",
        precinct_data_url=("https://www.delawarecountyelectionday.com/"
                           "Delaware_PrecSumm_<NN>.htm"),
        format_notes=("LIVE 2026 general, per precinct. Classic EMS web export: "
                      "a frameset whose menu.htm lists one Delaware_PrecSumm_<NN>"
                      ".htm per precinct plus Delaware_ElecSumm_All.htm. Checked "
                      "PrecSumm_01 = '01-PRECINCT 01', 482 ballots of 1418 "
                      "registered, E/A/W split, party-tagged. Numbers are real "
                      "precinct codes and are NOT contiguous (01-04, 06-15, "
                      "18-20, 22-23, 25-29, 33-36, 38-67...), so enumerate the "
                      "menu rather than counting up. co.delaware.in.us 403s "
                      "scripted clients and redirects to delawarecounty.in.gov; "
                      "the election-night host serves fine in a browser"),
        verification="verified"),
    "Jasper": dict(
        platform="county-hosted (jaspercountyin.gov)",
        results_url=("https://www.jaspercountyin.gov/government/forms/"
                     "department-documents/county-clerk/voting-elections/"
                     "election-results/2026"),
        precinct_data_url=("https://www.jaspercountyin.gov/government/forms/"
                           "department-documents/county-clerk/voting-elections/"
                           "election-results/2026/988-2026-general-election-"
                           "precinct-by-precinct-report/file"),
        format_notes=("LIVE 2026 general, per precinct. EMS Precinct Summary "
                      "Report, INJASG26, 92 pages, 29 of 29 precincts reported. "
                      "This is the county the precinct join was validated on: "
                      "all 29 match the crosswalk on normalized name"),
        verification="verified"),
    "Noble": dict(
        platform="state-hosted county site (in.gov/counties/noble)",
        results_url="https://www.in.gov/counties/noble/election-info/",
        precinct_data_url=("https://www.in.gov/counties/noble/election-info/"
                           "historical-election-info/2026-general-election-by-"
                           "precinct/"),
        format_notes=("LIVE 2026 general, per precinct. EMS Precinct Summary "
                      "Report rendered inline as HTML rather than linked as a "
                      "PDF, INNOBG26, 29 of 29 precincts. The first crawl "
                      "rejected Noble on its precinct MAP pdf; the results page "
                      "is a separate branch of the same menu"),
        verification="verified"),
    "Huntington": dict(
        platform="city-hosted live results app (huntington.in.us)",
        results_url="https://www.huntington.in.us/election_results/2026General/",
        precinct_data_url="https://www.huntington.in.us/election_results/2026General/",
        format_notes=("LIVE 2026 general, per precinct. Not an EMS export but a "
                      "self-refreshing web app with an 'Individual Precinct "
                      "Results' section listing 36 named precincts (Clear Creek "
                      "1 ... Wayne). Vote-center county -- 6 centers -- yet it "
                      "still reports by precinct. Hosted by the CITY of "
                      "Huntington, which is why no county-domain convention "
                      "finds it; reachable from the county document center"),
        verification="verified"),
    "LaPorte": dict(
        platform="county-hosted (laporteco.in.gov)",
        results_url="https://laporteco.in.gov/residents/election-results/",
        precinct_data_url=("https://laporteco.in.gov/Elections/ElectionResults/"
                           "2024General/Laporte_PrecSumm_<NN>-<NAME>.htm"
                           " (2024 pattern; 2026 directory not up yet)"),
        format_notes=("2026 general posted so far is the countywide ELECTION "
                      "Summary only (INLAPG26, 92 precincts, 0 reported at "
                      "print), not the precinct report. The per-precinct files "
                      "exist for 2024 under /Elections/ElectionResults/"
                      "2024General/ and 2024GeneralU/, same EMS web export as "
                      "Delaware, so the 2026 path is predictable. Note the host "
                      "is laporteco.in.gov -- laportecounty.in.gov is a "
                      "different site behind login_up.php, which is what "
                      "stalled the first crawl"),
        verification="verified-pattern"),
    "Elkhart": dict(
        platform="clerk subdomain (clerk.elkhartcounty.com)",
        results_url="https://clerk.elkhartcounty.com/en/",
        precinct_data_url=("https://clerk.elkhartcounty.com/documents/13690/"
                           "2026-official-primary-results.pdf"),
        format_notes=("2026 OFFICIAL PRIMARY results are posted under "
                      "/documents/<id>/<slug>.pdf; the general follows at the "
                      "same path. Largest unresolved county until now -- the "
                      "crawler never saw it because the clerk is on its own "
                      "subdomain and both elkhartcounty.com and "
                      "clerk.elkhartcounty.com 403 every scripted client, "
                      "document paths included. Browser fetch required. "
                      "Vote-center county"),
        verification="verified-pattern"),
    "Hendricks": dict(
        platform="county-hosted (eGov, co.hendricks.in.us)",
        results_url=("https://www.co.hendricks.in.us/egov/apps/document/"
                     "center.egov?view=item&id=13101"),
        precinct_data_url="",
        format_notes=("countywide only so far: EMS ELECTION Summary Report, "
                      "INHENG26, 8 pages, 105 of 105 precincts reported but no "
                      "per-precinct breakdown. Worse, it is a SCAN (Toshiba "
                      "e-STUDIO, no text layer), so whatever Hendricks posts "
                      "will need OCR. Append &dt=f to the eGov item URL to get "
                      "the file instead of the viewer"),
        verification="partial"),
    "Marshall": dict(
        platform="county-hosted (eGov, co.marshall.in.us)",
        results_url=("https://www.co.marshall.in.us/egov/apps/document/"
                     "center.egov?view=item&id=1755"),
        precinct_data_url="",
        format_notes=("countywide only so far: EMS ELECTION Summary Report, "
                      "INMARG26, 7 pages, 29 of 29 precincts reported, no "
                      "per-precinct breakdown. Also a Toshiba scan with no text "
                      "layer. id=1754 is the early-voting companion"),
        verification="partial"),
    # Four small counties that posted the 2026 PRIMARY by precinct. That is the
    # same report the general produces, from the same machine, so the general
    # is expected at a matching path -- but it is a prediction, not a sighting.
    "Wabash": dict(
        platform="state-hosted county site (in.gov/counties/wabash)",
        results_url="https://www.in.gov/counties/wabash/departments/",
        precinct_data_url=("https://www.in.gov/counties/wabash/files/"
                           "legal-notices/2026-Primary-Precinct-Summary-Report.pdf"),
        format_notes="2026 primary Precinct Summary Report posted, INWABP26, 26 precincts",
        verification="verified-pattern"),
    "Clay": dict(
        platform="state-hosted county site (in.gov/counties/clay)",
        results_url="https://www.in.gov/counties/clay/county-offices/county-clerk/",
        precinct_data_url=("https://www.in.gov/counties/clay/files/"
                           "2026PRIPrecinctSummaryReportAFTERProv.pdf"),
        format_notes=("2026 primary Precinct Summary Report posted, INCLAP26, "
                      "23 precincts; filename marks it as the post-provisional run"),
        verification="verified-pattern"),
    "Blackford": dict(
        platform="county-hosted (CivicPlus, blackfordcounty.com)",
        results_url="https://www.blackfordcounty.com/DocumentCenter/",
        precinct_data_url=("https://www.blackfordcounty.com/DocumentCenter/View/"
                           "370/2026-Primary-Election-Precinct-Summary"),
        format_notes="2026 primary Precinct Summary Report posted, INBLAP26, 12 precincts",
        verification="verified-pattern"),
    "Fountain": dict(
        platform="county-hosted (CivicPlus, in-fountaincounty.civicplus.com)",
        results_url="https://in-fountaincounty.civicplus.com/1221/Elections",
        precinct_data_url=("https://in-fountaincounty.civicplus.com/DocumentCenter/"
                           "View/315/Final-Precinct-Results-2026-Primary-Election-PDF"),
        format_notes=("2026 primary Precinct Results Report posted, 22 of 22 "
                      "precincts; a different vendor's layout from the EMS one "
                      "-- columns are Absentee / Early / Election Day / Total"),
        verification="verified-pattern"),

    # --- Third pass, November 6, 2026 ------------------------------------
    # This pass was mostly about hostnames rather than about elections. The
    # counties left over were not the counties that publish nothing; they were
    # the counties whose obvious hostname is wrong, and `resolve_hosts.py`
    # exists to say which of several plausible hosts is real. Three ways it is
    # wrong, all of which answer HTTP 200: the name is PARKED (kosciuskocounty
    # .com and hancockcounty.org both serve 114 bytes redirecting to /lander,
    # while the counties are at kosciusko.in.gov and on datapitstop), the name
    # is LAPSED (wellscounty.us redirects off-domain; the county is at
    # wellscounty.org), or the county is on a shared platform under a name
    # nobody would guess. Thirty-five of the thirty-six got a live host.
    "Warrick": dict(
        platform="county-hosted (Duda, warrickcounty.gov) + Google Drive",
        results_url="https://www.warrickcounty.gov/2026-midterm-election-results",
        precinct_data_url=("https://drive.google.com/drive/folders/"
                           "1rrZObpzUTZnpfyEp-cByP5lnfNOnHLVc"),
        format_notes=("LIVE 2026 general, per precinct. One PDF per precinct in "
                      "a public Drive folder, each named for the precinct it "
                      "reports -- Anderson.pdf, Boon 03.pdf, Ohio 19.pdf. All "
                      "53 filenames match a 2026 geography precinct exactly on "
                      "the normalized name, bijectively, with nothing left over "
                      "on either side; the join key is the filename itself. "
                      "Checked Anderson.pdf: 'Precinct Summary Report / "
                      "INWARG26', precinct 0101-ANDERSON, 388 ballots of 905 "
                      "registered, E/A/W split. Drive's own folder page is "
                      "virtualized and stops at 50 rows, which silently hides "
                      "Owen, Pigeon and Skelton; list it through "
                      "drive.google.com/embeddedfolderview?id=<folder> instead, "
                      "which returns all 53 as plain HTML. Fetch a file with "
                      "drive.google.com/uc?export=download&id=<id>, whose "
                      "Content-Disposition carries the precinct name. The "
                      "countywide file linked beside the folder is an ELECTION "
                      "Summary Report -- the other half of the usual trap"),
        verification="verified"),
    "Kosciusko": dict(
        platform="county-hosted (eGov, kosciusko.in.gov)",
        results_url=("https://www.kosciusko.in.gov/egov/apps/document/"
                     "center.egov?view=all"),
        precinct_data_url=("https://www.kosciusko.in.gov/egov/apps/document/"
                           "center.egov?view=item&id=4300"),
        format_notes=("LIVE 2026 general, per precinct. 'Precinct Summary "
                      "Report / INKOSG26', 242 pages, real text layer, 65 of 65 "
                      "precincts reported. Sitting next to it as id=4299 is "
                      "'2026 General Election Summary Results', the countywide "
                      "report -- the labels differ by one word, so take 4300. "
                      "validate_join.py places all 65 printed precincts (64 "
                      "exact, 1 after dropping a city suffix: 'Plain 05 City Of "
                      "Warsaw' -> 'PLAIN 05'). The geography has 69: three are "
                      "marked (NV), no registered voters, which the EMS omits "
                      "rather than printing zeros, and PRAIRIE 02 - WARSAW is a "
                      "genuine unexplained gap. int(Precinct ID)*10 would "
                      "'match' all 65 codes and put 29 of them on the wrong "
                      "precinct. Found via the eGov document center's "
                      "`center.egov?view=all`, which lists every document a "
                      "county holds and is the fastest way into an eGov site"),
        verification="verified"),
    "Wells": dict(
        platform="county-hosted (WordPress, wellscounty.org)",
        results_url="https://wellscounty.org/",
        precinct_data_url=("https://wellscounty.org/wp-content/uploads/2026/11/"
                           "Precinct-Summary-Report-2.pdf"),
        format_notes=("LIVE 2026 general, per precinct, but SCANNED. 'Precinct "
                      "Summary Report / Wells County, Indiana / 2026 General "
                      "Election / INWELG26', 78 pages, 22 of 22 precincts, "
                      "timestamped 11/3/2026 8:20 PM -- read off a rendered "
                      "page, because the file is a RICOH MP C3004 scan with no "
                      "text layer and pdftotext returns 78 bytes. The right "
                      "report, in the wrong format: needs OCR before the join "
                      "can be validated. Note the host -- the conventional "
                      "wellscounty.us is a lapsed name that now redirects "
                      "off-domain to a gambling site"),
        verification="verified"),
    "Gibson": dict(
        platform="county-hosted (WordPress, gibsoncounty-in.gov)",
        results_url="https://gibsoncounty-in.gov/clerk/electionresults/",
        precinct_data_url=("https://gibsoncounty-in.gov/wp-content/uploads/"
                           "<yyyy>/<mm>/2026-General-Election-Official-"
                           "Precinct-Results.pdf"),
        format_notes=("2026 general not posted yet; the precinct habit is as "
                      "well established as it gets. The clerk keeps every "
                      "election back to 2018 as a canvass / cumulative / "
                      "PRECINCT trio, and the precinct leg is present for 2018, "
                      "2019, 2020, 2022, 2023 and 2024 general and primary "
                      "alike. 2026 primary is up as canvass and cumulative, so "
                      "the general's precinct file should follow the "
                      "'<year>-General-Election-Official-Precinct-Results.pdf' "
                      "name. Mind the hyphen in the hostname"),
        verification="verified-pattern"),
    "Starke": dict(
        platform="county-hosted (WordPress, starke.in.gov)",
        results_url="https://starke.in.gov/homepage/departments/election/election-results/",
        precinct_data_url=("https://starke.in.gov/wp-content/uploads/2026/11/"
                           "2026-General-Election-<Precinct>.pdf"),
        format_notes=("2026 general not posted yet. Starke splits results the "
                      "way Warrick does -- one PDF per precinct, named for the "
                      "precinct -- and the 2026 PRIMARY set is up in full under "
                      "/wp-content/uploads/2026/05/ as "
                      "'2026-Primary-Election-<Precinct>.pdf' (Wayne 04, "
                      "Railroad, North Bend, Oregon 03 ...) plus a separate "
                      "'2026-Primary-Election-Summary-Report.pdf'. So the "
                      "general should land as 2026-General-Election-<Precinct>"
                      ".pdf; probed, not there yet. 21 precincts. The county is "
                      "at starke.in.gov, which no hostname convention predicts"),
        verification="verified-pattern"),
    "Daviess": dict(
        platform="county-hosted (CivicPlus, daviess.org)",
        results_url="https://daviess.org/185/Election-Results",
        precinct_data_url=("https://daviess.org/DocumentCenter/View/2826/"
                           "2026-Primary-Precinct-Summary-Report"),
        format_notes=("2026 PRIMARY precinct report confirmed at that URL; the "
                      "general is not up yet and CivicPlus gives the new file a "
                      "fresh numeric id, so it has to be read off the Election "
                      "Results page rather than guessed. Do not probe "
                      "DocumentCenter ids by status code: CivicPlus answers 200 "
                      "with an HTML page for ids that hold nothing, so a sweep "
                      "of /DocumentCenter/View/<n> reports dozens of hits that "
                      "are all the same error page. Check Content-Type"),
        verification="verified-pattern"),
    "Tipton": dict(
        platform="county-hosted (eGov, tiptongov.com)",
        results_url="https://www.tiptongov.com/",
        precinct_data_url="",
        format_notes=("LIVE 2026 general but COUNTYWIDE ONLY. The homepage link "
                      "'Election Results - Summary Report' (egov document "
                      "id=3387) serves a 5-page 'ELECTION Summary Report / "
                      "INTIPG26' showing 15 of 15 precincts reported and no "
                      "per-precinct breakdown -- and it is a PFU ScanSnap scan "
                      "with no text layer, so it was read off a rendered page. "
                      "No precinct file published as of November 6"),
        verification="partial"),
    "Switzerland": dict(
        platform="state-hosted county site (in.gov/counties/switzerland)",
        results_url="https://www.in.gov/counties/switzerland/",
        precinct_data_url=("https://www.in.gov/counties/switzerland/files/"
                           "Precinct%20Results-11-4-2026%2009-56-39%20AM.xlsx"),
        format_notes=("LIVE 2026 general, per precinct, and the only XLSX so "
                      "far -- a `Count_PrecinctResults` export, 17 sheets, one "
                      "per reporting unit plus a document map, 420 KB. Note "
                      "the literal spaces in the filename. The important part "
                      "is that it reports BELOW the state's resolution: 15 "
                      "reporting units over 12 precincts, because three "
                      "precincts are split along a town line -- "
                      "'JEFFERSON 1 - VEVAY' and 'JEFFERSON 1 - OUTSIDE' are "
                      "both the state's JEFFERSON 01, likewise JEFFERSON 02, "
                      "and 'POSEY 1 - PATRIOT' / 'POSEY 1 - OUTSIDE' are both "
                      "POSEY 01. The halves must be SUMMED. A bijective "
                      "matcher pairs one half and drops the other, which loses "
                      "votes silently; validate_join.py now groups candidates "
                      "before resolving them and prints the folds"),
        verification="verified"),

    # Two negative findings, recorded so the next pass does not re-spend the
    # time. Both counties were reached in a real browser, not just crawled.
    # --- Fifth pass, November 6, 2026 ------------------------------------
    # This pass found the in.gov Solr index behind every county subsite's
    # search box -- https://explore.in.gov/solr/locals/select, profile
    # 'locals', q.op=AND, df=content, fq=type:application -- which searches the
    # extracted TEXT of 43,300 indexed documents across all of them at once.
    # It is the best discovery tool in the survey and it cannot find this
    # election: the newest document in the index is dated October 28, 2026,
    # six days before the election. So use it to learn WHERE a county puts
    # things, never to conclude that a county has posted nothing.
    #
    # What it was good for: in.gov hosts a county's CLERK as a separate
    # subsite under a slug no convention predicts. Clark's results live at
    # /counties/clarkcountyclerkofcourts/, Gibson's at /counties/
    # gibsoncountyclerk/, Jennings at /counties/jennings-courts/. The full list
    # of county subsites is on https://www.in.gov/counties/ and there are only
    # twenty of them.
    "Clark": dict(
        platform="state-hosted clerk subsite (in.gov/counties/clarkcountyclerkofcourts)",
        results_url=("https://www.in.gov/counties/clarkcountyclerkofcourts/"
                     "voting-and-elections/election-results/"),
        precinct_data_url="",
        format_notes=("2026 general not posted as of November 6, but the "
                      "precinct habit is unmistakable: Clark splits every "
                      "election into per-precinct-RANGE PDFs and the full set "
                      "is up for the 2026 primary ('Bethlehem-to-Carr', "
                      "'Charlestown-1-to-Charlestown-8', 'Jeff-1-to-Jeff-10' "
                      "... 'Union-to-Wood'), for the 2024 general and for the "
                      "2022 general, each alongside a separate "
                      "Official-Summary. 74 precincts, the largest county "
                      "still outstanding. Two traps. The host: the county site "
                      "is clarkcounty.in.gov and has no results on it, while "
                      "the clerk is a SEPARATE in.gov subsite at "
                      "/counties/clarkcountyclerkofcourts/ -- no hostname "
                      "convention reaches that, and three passes missed it. "
                      "The URLs: files are dotCMS assets at /dA/<random "
                      "hash>/<name>.pdf, so the 2026 general's path cannot be "
                      "guessed from the 2024 one and has to be read off the "
                      "page"),
        verification="verified-pattern"),

    # --- Fourth pass, November 6, 2026 -----------------------------------
    "Monroe": dict(
        platform="ArcGIS Experience + Dashboards (moco-gis.maps.arcgis.com)",
        results_url=("https://experience.arcgis.com/experience/"
                     "db5841d5240d448aa546c52c5ad54e6d"),
        precinct_data_url=("https://services1.arcgis.com/nYfGJ9xFTKW6VPqW/"
                           "arcgis/rest/services/Join_Features_to_MonroeCounty"
                           "GeneralElection2026_Precincts_inner_view/"
                           "FeatureServer/0"),
        format_notes=("LIVE 2026 general, per precinct, and the best artifact "
                      "in the state -- a queryable ArcGIS FeatureServer, 5,460 "
                      "rows of precinct x contest x choice, with votes split "
                      "into Absentee / Early / Election Day and each of those "
                      "carrying its own overvotes, undervotes and invalid "
                      "votes, plus the precinct polygon. No parsing, no OCR. "
                      "An earlier pass recorded Monroe as 'nothing posted', "
                      "which was WRONG: the county publishes nothing on its "
                      "own website and everything on a GIS dashboard, so every "
                      "crawl of in.gov/counties/monroe correctly found no "
                      "results page. Trail: the Experience item's "
                      "/sharing/rest/content/items/<id>/data names two "
                      "dashboards, both reading web map "
                      "f2edcaed3767449db2668663de949707, whose operational "
                      "layer is the FeatureServer above. 103 reporting units "
                      "over 83 precincts: eight are split ('Bean Blossom 1 - "
                      "Co' / '- Town' / '- TS' are all BEAN BLOSSOM 01, and "
                      "Richland 1 comes in five parts) and must be SUMMED, and "
                      "'Bloom Federal 20' is not a place at all -- 0 "
                      "registered voters, 241 real ballots, the federal-races-"
                      "only ballot for overseas and military voters. Do not "
                      "fold it into Bloomington 20"),
        verification="verified"),
    "Hancock": dict(
        platform="county-hosted (CivicPlus, hancockin.gov)",
        results_url="https://hancockin.gov/209/Election-Results",
        precinct_data_url="https://hancockin.gov/DocumentCenter/View/3533/precinct",
        format_notes=("LIVE 2026 general, per precinct. '2026 Midterm General "
                      "Precinct Level Results (UNOFFICIAL)', 10 pages, real "
                      "text layer -- and NOT the EMS layout: the header is "
                      "'Summary Results Report / General Election / November "
                      "3, 2026', a different vendor, with each precinct's code "
                      "alone on a line above a Statistics block. Posted beside "
                      "id=3532, the countywide summary, so the pair trap "
                      "applies here too. Joins 47/47 on name once compass "
                      "points are spelled out -- the report writes 'G-03 NE', "
                      "'G-04 C', 'M-01 SE' where the geography writes "
                      "NORTHEAST, CENTRAL, SOUTHEAST. The geography's other "
                      "three precincts are NV-01/02/03, marked (NV), no "
                      "registered voters. Host note: hancockcounty.org is a "
                      "parked domain and the county is at hancockin.gov, which "
                      "no convention predicts"),
        verification="verified"),
    "Fayette": dict(
        platform="county-hosted (WordPress, co.fayette.in.us)",
        results_url="https://co.fayette.in.us/",
        precinct_data_url="",
        format_notes=("LIVE 2026 general but COUNTYWIDE ONLY: "
                      "'General-Election-Results-2026.pdf' is an ELECTION "
                      "Summary Report, INFAYG26, 28 of 28 precincts reported, "
                      "5 pages. Worth noting against the other scans -- this "
                      "one is a RICOH MP C4504ex scan that DOES carry a text "
                      "layer, 23 KB of it, because the copier ran OCR on the "
                      "way out. So 'scanned' and 'unparseable' are not the "
                      "same thing; check for text before reaching for OCR"),
        verification="partial"),
    "Vermillion": dict(
        platform="county-hosted (WordPress, vermilliongov.us)",
        results_url="https://www.vermilliongov.us/?p=25",
        precinct_data_url="",
        format_notes=("LIVE 2026 general but COUNTYWIDE ONLY: "
                      "2026/11/2026-Final-Results2.pdf is an ELECTION Summary "
                      "Report, INVERG26, 17 of 17 precincts, 6 pages, a "
                      "PaperStream ClickScan scan with no text layer. The "
                      "election page keeps results back to 2008 and has never "
                      "posted a precinct breakdown, so do not expect one. Two "
                      "host traps: the county is at vermilliongov.us (no 'county' "
                      "in the name), and Vermilion County ILLINOIS is "
                      "vercounty.org -- spelled with one L, which makes it "
                      "easy to mistake for a typo rather than another state. "
                      "The county is also moving to vote centers"),
        verification="partial"),
    "Pulaski": dict(
        platform="county-hosted (WordPress, pulaskionline.org)",
        results_url="https://pulaskionline.org/2026election/",
        precinct_data_url=("https://pulaskionline.org/wp-content/uploads/"
                           "2026/05/2026-Primary-Final0001.pdf"),
        format_notes=("2026 general not posted as of November 6; the 2026 "
                      "PRIMARY final results are up at that path and the "
                      "general should follow the same /wp-content/uploads/"
                      "2026/11/ convention. The host is the trap: "
                      "pulaskicounty.org is Pulaski County VIRGINIA, "
                      "pulaskigov.com is Pulaski County KENTUCKY, and an "
                      "earlier crawl of this county returned "
                      "elections.virginia.gov. Indiana's is pulaskionline.org"),
        verification="verified-pattern"),
    "Jennings": dict(
        platform="state-hosted courts subsite (in.gov/counties/jennings-courts)",
        results_url="",
        precinct_data_url="",
        format_notes=("CHECKED, NOTHING POSTED as of November 6. Host "
                      "correction: jenningscounty-in.gov is the county, but "
                      "the clerk material is on the in.gov subsite "
                      "/counties/jennings-courts/ -- another of the twenty "
                      "county subsites whose slug no convention predicts "
                      "(compare clarkcountyclerkofcourts, gibsoncountyclerk, "
                      "madison-courts). Neither carries a 2026 general "
                      "results link"),
        verification="not verified"),
    # --- Seventh pass, November 6, 2026 ----------------------------------
    # The statutory finding, which is worth more than any county row here.
    #
    # IC 3-12-4-10(a), the contents of the certified statement the circuit
    # court clerk prepares for the county canvass:
    #
    #   "The statement prepared under section 9 of this chapter must contain:
    #    (1) the name of each candidate; (2) the elected offices; (3) the
    #    total number of votes received by each candidate; (4) THE TOTAL
    #    NUMBER OF VOTES RECEIVED BY EACH CANDIDATE AND CAST FOR AND AGAINST
    #    EACH PUBLIC QUESTION IN EACH PRECINCT; and (5) the total number of
    #    votes cast at the election."
    #
    # So precinct-level results are not a thing some Indiana counties happen
    # to publish. Every county must PRODUCE them for the canvass, vote-center
    # counties included -- which matters because roughly two-thirds of the
    # state now runs vote centers, and Bartholomew's election-night reporting
    # by vote center reads like evidence that its precinct data does not
    # exist. It does exist, or will by the canvass; what Bartholomew has made
    # is a publishing choice.
    #
    # That changes what the remaining counties are. They are not a discovery
    # problem to be crawled at. After noon November 16 every one of them holds
    # a precinct-level statement by law, obtainable from the clerk for no more
    # than $0.25 per page (IC 3-12-4-10(b)) -- so the last mile here is a
    # records request, not a better crawler.
    #
    # Source: Justia's mirror of the 2025 Indiana Code, read in a browser
    # because iga.in.gov serves its statutes through a JavaScript app and
    # Justia and FindLaw both block scripted clients. Last amended
    # P.L.98-2004, so the provision is long-standing. Worth re-reading on
    # iga.in.gov before relying on it in print.

    # --- Sixth pass, November 6, 2026 ------------------------------------
    # The archive pass. `mine_wayback.py` asks the Internet Archive what a
    # county site has ever served, which answers a question a live crawl
    # cannot: not "what is up now" but "what does this county's results path
    # look like when it posts one". It separates a county that has never
    # published precinct results from one that publishes them every cycle and
    # has not got to this one yet -- the first is a dead end, the second is a
    # URL to re-check after the November 16 canvass. Six of twenty counties
    # had a usable pattern in the archive.
    "Bartholomew": dict(
        platform="county-hosted (bartholomew.in.gov)",
        results_url="https://bartholomew.in.gov/clerk.html#current-election-information",
        precinct_data_url="",
        format_notes=("LIVE 2026 general but COUNTYWIDE ONLY, and a CORRECTION "
                      "to this file's earlier entry, which said nothing was "
                      "posted. That was read off the homepage; the results are "
                      "on clerk.html, behind a tab, as an EMS HTML export "
                      "inlined into the page rather than a linked document -- "
                      "invisible to a link-following crawler and to a glance "
                      "at the homepage. Headed '** UNOFFICIAL RESULTS **'. "
                      "What it reports is the structural problem, not a "
                      "publishing delay: Bartholomew runs VOTE CENTERS and "
                      "reports by vote center, listing all 15 as 'Reported' "
                      "(Flintwood Wesleyan Church, St. Johns Masonic Lodge, "
                      "Atterbury-Bakalar Air Museum ...), beside one countywide "
                      "ElectionSummary. There is no precinct breakdown and "
                      "there may never be one. Huntington proves a vote-center "
                      "county CAN report by precinct, so this is worth asking "
                      "the clerk rather than assuming either way. Host note: "
                      "bartholomewcounty.org is Bartholomew County GEORGIA"),
        verification="partial"),
    "Morgan": dict(
        platform="county-hosted (WordPress, morgancounty.in.gov)",
        results_url="https://morgancounty.in.gov/",
        precinct_data_url=("https://morgancounty.in.gov/wp-content/uploads/"
                           "2026/<mm>/G26-Precinct-Summary-FINAL.pdf"),
        format_notes=("2026 general not posted as of November 6. The archive "
                      "holds 'wp-content/uploads/2020/12/G20-Precinct-Summary-"
                      "FINAL.pdf', so the county does publish a precinct "
                      "summary and names it for the election -- G26 should "
                      "land the same way. Probed 2026/11 and 2026/12, both "
                      "404. The December path in the 2020 case is worth "
                      "noting: Morgan posted its FINAL more than a month "
                      "after the election. The WordPress REST API is switched "
                      "off here, so the uploads table cannot be listed"),
        verification="verified-pattern"),
    "Knox": dict(
        platform="county-hosted (WordPress, knoxcounty.in.gov)",
        results_url="https://knoxcounty.in.gov/county-departments/voter-registration",
        precinct_data_url=("https://knoxcounty.in.gov/wp-content/uploads/"
                           "2018/05/precinct-summary-report-november-16-2022.pdf"),
        format_notes=("2026 general not posted as of November 6; the URL above "
                      "is the 2022 file, kept as the pattern. Two things it "
                      "tells you. The report is a 'precinct summary report', "
                      "the right half of the EMS pair. And it is dated "
                      "NOVEMBER 16 -- the statutory canvass deadline -- so "
                      "Knox posts after the canvass rather than on election "
                      "night, and re-checking before noon November 16 is "
                      "wasted effort. Note the upload directory is 2018/05 "
                      "regardless of the election, so the date in the path "
                      "means nothing"),
        verification="verified-pattern"),
    "Franklin": dict(
        platform="county-hosted (WordPress, franklincounty.in.gov)",
        results_url="https://www.franklincounty.in.gov/",
        precinct_data_url=("https://www.franklincounty.in.gov/wp-content/"
                           "uploads/2024/12/2024-Results-for-upload.pdf"),
        format_notes=("2026 general not posted as of November 6; the URL above "
                      "is the 2024 file, kept as the pattern. Franklin has "
                      "published precinct results since at least 2006 "
                      "('election/2006PRIMARYPRECINCT.pdf', later "
                      "'Unofficial-Results-all-precincts-reporting.pdf'), but "
                      "the naming changes every cycle, so the 2026 file has to "
                      "be found rather than guessed. The 2024 one went up in "
                      "December"),
        verification="verified-pattern"),
    "Brown": dict(
        platform="county-hosted (DotNetNuke, browncounty-in.gov)",
        results_url="https://browncounty-in.gov/clerk",
        precinct_data_url=("https://browncounty-in.gov/Portals/0/forms/clerk/"
                           "2018%20General%20Official%20Results%20by%20"
                           "Precincts.pdf"),
        format_notes=("2026 general not posted as of November 6. The strongest "
                      "archived pattern of any remaining county: Brown keeps "
                      "'Portals/0/forms/clerk/<year> <Primary|General> "
                      "Official Results by Precincts.pdf' for 2008, 2010, "
                      "2012, 2014, 2016 and 2018, with literal spaces in the "
                      "filename. A DotNetNuke Portals path, which no other "
                      "Indiana county in this survey uses. Only 10 precincts"),
        verification="verified-pattern"),
    "Orange": dict(
        platform="datapitstop shell only -- no county website",
        results_url="",
        precinct_data_url="",
        format_notes=("CHECKED, NO WEBSITE AT ALL. Orange is the one county "
                      "with no web presence beyond the datapitstop directory: "
                      "orangecounty.in.gov redirects to gov.orangecounty59.us, "
                      "and clerk.orangecounty59.us is a 6 KB contact card -- "
                      "address, phone, and a login link to "
                      "clerk--orange--in.datapitstop.us. No documents, no "
                      "results, nothing to crawl. 22 precincts that will have "
                      "to come from the clerk directly or from the Election "
                      "Division after certification. An earlier pass scored "
                      "this county's 'General Summary' as a results page; it "
                      "is an Analog/Report Magic WEB-SERVER LOG report. Also "
                      "note paolichamber.com, the county seat's chamber of "
                      "commerce, is now a lapsed domain redirecting to a "
                      "gambling site, the same way wellscounty.us does"),
        verification="not verified"),
    "LaGrange": dict(
        platform="county-hosted (eGov, lagrangecounty.org)",
        results_url=("https://www.lagrangecounty.org/egov/apps/document/"
                     "center.egov?view=all"),
        precinct_data_url="",
        format_notes=("LIVE 2026 general but COUNTYWIDE ONLY. The document "
                      "center lists TWO entries both labeled 'November 3rd 2026 "
                      "Election Results', ids 2284 and 2285 -- which looks like "
                      "the summary/precinct pair every other county posts, and "
                      "is not: both ids return byte-identical 321,149-byte "
                      "files. It is a 7-page 'ELECTION Summary Report / "
                      "INLAGG26', 16 of 16 precincts reported, scanned with no "
                      "text layer. No precinct file published as of November 6"),
        verification="partial"),
}


def census_counties():
    req = urllib.request.Request(CENSUS, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        lines = r.read().decode("utf-8", "replace").splitlines()
    out = []
    for ln in lines:
        p = ln.split("|")
        if len(p) > 4 and p[0] == "IN":
            out.append((p[1] + p[2], p[2], p[4].replace(" County", "")))
    return sorted(out)


def read_csv(path, key):
    if not os.path.exists(path):
        print(f"missing {path}", file=sys.stderr)
        return {}
    with open(path, newline="") as f:
        return {r[key]: r for r in csv.DictReader(f)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE,
                                                  "in_2026_precinct_sources.csv"))
    a = ap.parse_args()

    counties = census_counties()
    pre = read_csv(os.path.join(HERE, "geo", "county_precinct_counts.csv"),
                   "county_fips3")
    turn = read_csv(os.path.join(HERE, "enr_county_turnout_2026.csv"), "county")
    off = read_csv(os.path.join(HERE, "county_election_offices.csv"), "county")

    # Rank only the counties that actually filed, so rank means something.
    filed = sorted(((r["county"], int(r["registered_voters"] or 0))
                    for r in turn.values() if r.get("reports_turnout") == "yes"),
                   key=lambda x: -x[1])
    rank = {name: i + 1 for i, (name, _) in enumerate(filed)}

    rows = []
    for f5, f3, name in counties:
        t = turn.get(name, {})
        seed = SEED.get(name, {})
        rows.append({
            "fips": f5, "fips3": f3, "county": name,
            "rank_by_rv": rank.get(name, 0),
            "registered_voters": t.get("registered_voters", ""),
            "ballots_cast": t.get("ballots_cast", ""),
            "absentee_pct": t.get("absentee_pct", ""),
            "reports_turnout": t.get("reports_turnout", ""),
            "precincts": (pre.get(f3) or {}).get("precincts", ""),
            "platform": seed.get("platform", ""),
            "results_url": seed.get("results_url", ""),
            "precinct_data_url": seed.get("precinct_data_url", ""),
            "format_notes": seed.get("format_notes", ""),
            "verification": seed.get("verification", "not verified"),
            "office_phone": (off.get(name) or {}).get("phone", "")})

    # Biggest first where known, then alphabetical for the unranked tail.
    rows.sort(key=lambda r: (r["rank_by_rv"] or 10**6, r["county"]))
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)

    tot_pre = sum(int(r["precincts"] or 0) for r in rows)
    missing_pre = [r["county"] for r in rows if not r["precincts"]]
    print(f"wrote {a.out} ({len(rows)} counties, {tot_pre} precincts)")
    if missing_pre:
        print(f"  no precinct count for: {', '.join(missing_pre)}")
    print(f"  {sum(1 for r in rows if r['results_url'])} with a results_url, "
          f"{sum(1 for r in rows if r['reports_turnout'] == 'no')} not yet "
          f"reporting to the state feed")


if __name__ == "__main__":
    main()
