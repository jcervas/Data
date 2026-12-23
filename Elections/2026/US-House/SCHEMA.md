# 2026 US House precinct-level results — output contract

Election day: **November 3, 2026**. This collection began **November 7, 2026**,
four days later. Almost nothing is certified yet, so every file here is
election-night / unofficial unless its status record says otherwise.

## The one file per state

`{ST}_2026_house_precinct.csv` — one row per **precinct x candidate**.
UTF-8, LF, comma-delimited, `"` quoting only where needed, header row required.
`ST` is the two-letter USPS code, uppercase.

| column | type | rule |
| --- | --- | --- |
| `state` | chr | USPS code, uppercase. `NC` |
| `state_fips` | chr | 2 digits, zero-padded. `37` |
| `county` | chr | County (or parish / borough / independent city) name as the **state** prints it, Title Case, no " County" suffix. `Mecklenburg` |
| `county_fips` | chr | 5 digits, zero-padded, full FIPS. `37119` |
| `precinct` | chr | Precinct name exactly as the source prints it. Do **not** normalize, clean, or pad. This is the provenance string. |
| `precinct_id` | chr | Source's own precinct code if it publishes one, else `NA`. |
| `district` | int | Congressional district number. At-large = `1`. |
| `office` | chr | Always `US House` in this pass. |
| `candidate` | chr | `Last, First Middle` where the source allows it; otherwise the source's string verbatim. Be consistent within a state. |
| `party` | chr | Normalized: `DEM` `REP` `LIB` `GRN` `IND` `CON` `WFP` `NPA` `OTH` `WRITEIN` `UNDER` `OVER`. |
| `party_raw` | chr | Source's party string verbatim, `NA` if none. |
| `votes` | int | Total votes, all voting modes summed. No commas, no blanks — use `0`. |
| `source_url` | chr | The exact URL the number came from. **May not resolve later** — see below. |
| `retrieved` | chr | ISO-8601 UTC of retrieval. `2026-11-07T21:30:00Z` |

### `source_url` is a citation, not a durable address

Several states serve their data from paths that rotate. Measured this run:

- **Vermont rotated every path within 70 minutes.** The URL recorded in the CSV
  (`…-f-20261107164314.json`) returned **404** while
  `…-f-20261107175312.json` returned the byte-identical contents.
- **Virginia's report GUID rotated three times in 30 minutes**, and worse, the
  superseded URL kept returning **HTTP 200 with the OLD bytes** rather than
  404ing — so a stale URL can silently serve a stale snapshot.
- **Washington's XLSX `blobName` rotated mid-session, and the superseded URL
  returned HTTP 200 with the old 38,905,394-byte snapshot intact** — no 404, no
  redirect, no content-type change, internal dates unmoved. Sharper still: that
  republish changed the GUID and 49 bytes of the workbook while moving **zero**
  of 26,750 House vote numbers. So a rotated GUID is no evidence of new
  results, and identical numbers are no evidence your URL is current. Only
  re-derivation is safe.

So the durable provenance is the **manifest or API chain** plus the state's own
version/timestamp, recorded in `_status/<ST>.json` and in the fetch script —
not the URL string in the CSV. Where a state's URL is perishable, the status
record says so (`source_url_is_perishable`). A fetch script must re-derive the
path every run and must never read back a URL it recorded earlier.

### Rules that matter

1. **`votes` is the all-modes total.** One row per precinct x candidate. Never
   emit a mode row and a total row for the same pair — that double counts.
2. **Keep undervotes / overvotes** when published, as `party` = `UNDER` / `OVER`
   with `candidate` = `Undervotes` / `Overvotes`. They are how a precinct's
   ballots-cast reconciles, and they are usually dropped forever after
   certification.
3. **Never invent a precinct.** If a state reports some votes only at county
   level (early / absentee / provisional pooled countywide — NC does this for
   ~31% of its vote), emit those rows with `precinct` set to the source's own
   label for them, e.g. `ABSENTEE BY MAIL`, `EARLY VOTING`, and
   `precinct_id` = `NA`. Do **not** allocate them across precincts, and do not
   silently drop them. Record the share in the status file.
4. **Do not model, estimate, or interpolate.** This file is measurements only.
5. **Rows must sum to the state's published district totals.** Verify it. A
   file that does not reconcile is not done.

## Optional sidecar

`{ST}_2026_house_precinct_bymode.csv` — same columns plus `mode`
(`ELECTION DAY` / `EARLY` / `ABSENTEE` / `PROVISIONAL` / `AFFIDAVIT` ...), one
row per precinct x candidate x mode. Write it **only** if the source gives mode
splits for free. Election-night mode detail is perishable; capture it when it
costs nothing. Its `votes` must sum to the main file exactly.

## Status record — required, every state, even a skip

`_status/{ST}.json`:

```json
{
  "state": "NC",
  "status": "collected",
  "precinct_level_available": true,
  "source_name": "NCSBE election-night precinct results",
  "source_url": "https://...",
  "format": "TSV in zip",
  "retrieved": "2026-11-07T21:30:00Z",
  "official": false,
  "n_precincts": 2658,
  "n_counties": 100,
  "n_districts": 14,
  "n_rows": 41230,
  "total_votes": 4512330,
  "validation": "precinct rows sum to SoS published district totals exactly for all 14 CDs",
  "county_level_share": 0.312,
  "expected_precinct_date": null,
  "revisit_after": "2026-11-24",
  "county_site_fallback": false,
  "notes": "..."
}
```

`status` is one of:

- `collected` — a CSV exists and reconciles.
- `partial` — some districts or counties only; say which are missing in `notes`.
- `no_precinct_yet` — state will publish precinct results, but not yet. Set
  `expected_precinct_date` to the statutory canvass/certification date and cite
  the statute or the SoS page that gives it.
- `county_sites_only` — the state itself never publishes precinct results, so
  the data lives on N county sites. Set `county_site_fallback: true`. **Do not
  start harvesting counties** — that is the next phase. Record the pattern
  (Clarity/Scytl? one vendor? per-county PDFs?) and the county count.
- `no_precinct_ever` — state does not report below county, by law or practice.
- `blocked` — (added November 26, 2026) the state's precinct source exists or
  is expected, but its host now answers scripted requests with a 403, a
  Cloudflare / Imperva / WAF challenge or a CAPTCHA. Recorded, never worked
  around. If an earlier CSV exists it stays, and `notes` says it is stale.

Refresh fields (added November 26, 2026, written by
`_pipeline/status_update.py`, which is the only thing that should write them):
`source_version` (the state's own version id, report number, blob GUID or file
stamp), `source_timestamp` (the state's own "as of" time, ISO-8601 UTC, `null`
if it prints none), `refreshed` (when the record was last rebuilt) and
`history[]` (one entry per refresh, so unofficial → certified stays visible).
`official` is `true` only when the source itself says certified / official.

## Hard-won traps from the October 2026 pass

These cost real time once already. `../../2026-precinct-sources/sources.csv` has
the full record for AL CA FL IN LA NC OH TN TX UT — **read your state's rows
there before you start.**

- **Read the site's navigation, not just its data layer.** Indiana's statewide
  precinct export sat behind a "Download Results" link in the nav ribbon.
  *Four* passes of reverse-engineering the AngularJS data files concluded no
  statewide precinct path existed. It did.
- **A missing results page is not missing results.** Monroe County IN publishes
  an ArcGIS FeatureServer with every precinct x contest x choice; its website
  links to nothing. Three passes recorded it as publishing nothing.
- **A join that matches 100% can still be wrong.** `int(Precinct ID)*10` matched
  all 65 Kosciusko precincts and put 29 of them on the wrong precinct.
- **Joins are not always 1:1.** Reporting units can split a precinct along town
  lines; the parts must be **summed**. A bijective matcher pairs one part, drops
  the rest, and reports a clean join.
- **Some reporting units are not places.** Federal-only overseas ballots,
  "EARLY VOTING", transfer rows. They carry real votes and no geography.
- **Check Content-Type, not HTTP status.** CivicPlus returns `200` + HTML for
  document ids holding nothing. Parked domains, lapsed domains, and *another
  state's* county of the same name all return `200`.
- **An inference that fits the data perfectly is still an inference.** A
  page-number regex ate the last block of every list in the HB 1032 parse; the
  missing blocks were exactly what each district needed for equal population,
  so the bug looked like a resolvable drafting gap. Cap such rules narrowly.
- **Check for a text layer before assuming a scan is unparseable.** Some
  photocopier PDFs carry embedded OCR.
- **The Internet Archive CDX API** tells you what paths a host has served
  before, which separates "never publishes precinct results" from "publishes
  every cycle, hasn't posted this one." A live crawl cannot tell those apart:
  `web.archive.org/cdx/search/cdx?url=<host>/*&filter=urlkey:.*(precinct|result).*`

## Format preference: machine-readable only, and a script for every state

Two standing rules for this collection. They are binding, not advisory.

### 1. Do not take numbers from a PDF unless there is no alternative

Preference order. Go down this list, and stop at the first that exists:

1. A documented bulk export or API — JSON, XML, CSV, TSV, fixed-width.
2. A spreadsheet the state generates — XLSX / XLS, including behind a
   postback.
3. HTML tables the state generates, parsed structurally.
4. **PDF — last resort, and only with a note saying what you ruled out first.**

A PDF is disqualifying for the thing that matters most here: **every state in
this collection needs re-pulling at certification**, several of them twice. A
`fetch.py` against a JSON path re-runs in seconds and diffs cleanly. An OCR or
text-layer scrape of a 309-page canvass book does not, and its failure mode is
silent — a shifted column or a dropped row looks like a real number.

If a PDF is genuinely the only source for a state, say so explicitly in the
status record under `notes`, list the machine-readable paths you checked and
what each returned, and treat the result as provisional until a structured
source appears.

Two PDF findings from this run, for the cases where it is unavoidable:

- **A missing text layer does not mean a missing publication.** Four of
  Wyoming's 23 counties — Laramie among them, 16% of the state — embed **Type3
  fonts with no `/ToUnicode` map** and meaningless glyph names, so
  `pdftotext` returns mojibake and the contest name appears nowhere in the
  extracted text. A text-layer grep records those counties as publishing
  nothing. The tell is a PDF several times larger than its siblings whose text
  extraction is garbage. It is recoverable: hash each glyph's CharProc vector
  program (round coordinates, since the same glyph differs between pages in the
  last digit) and solve hash→character from known plaintext anchored **by
  position** — the `Page N of M` footer across a multi-page document yields all
  ten digits. Accept a decoded table only when it reproduces the document's own
  printed total row, then cross-check against a separately generated summary.
- **Conversely, check for an embedded text layer before assuming a scan is
  unparseable** — one Indiana county's photocopier output carried OCR text,
  while Mississippi's 82 county recapitulation sheets are DCTDecode rasters
  rotated 90° with no text layer at all, i.e. genuinely OCR work.
- **A multi-column PDF will silently poison a full-width parse.** Hawaii's
  precinct report is 2-3 columns, and a `pdftotext -layout` read picked up a
  neighboring contest's blank votes — CD1 came out 15,521 instead of 9,333.
  Slice the column region explicitly.

**Filename patterns transfer between elections of the same cycle.** Wyoming's
general-election files were reached by taking the primary pattern that appeared
in search results (`2026_{County}_County_Primary_PbP.pdf`) and swapping
`Primary` → `General`. Prefer **waiting for the state's own structured file** over
scraping a PDF now: for almost every state here the structured file is a known
artifact with a statutory date, already recorded in `_status/<ST>.json`.

This also demotes several phase-two plans recorded earlier in this run. Where a
state's fallback was a PDF harvest — TX's 459 county PDFs, MA's 351 municipal
sites, NY's county canvass books, NJ's Camden district table, AL's photocopier
scans, IN's county clerk files, WI's small-county dumps — the structured
statewide file is now the preferred route even though it lands later. Harvest
PDFs only for a jurisdiction that will never publish anything else.

### 2. Every state with a CSV ships a script that rebuilds it

No state's CSV may be a one-off produced by hand or by an ad-hoc command. Each
needs, in `BASE/`, named for its state:

- `<ST>_fetch.py` — retrieves the raw source(s) into `_raw/<ST>/`, and is
  re-runnable. Where a path carries an election id, a version, or a viewstate
  that changes between pulls, the script **re-reads it** rather than hard-coding
  it. Record any id you did hard-code and why.
- `<ST>_build.py` — parses `_raw/<ST>/` into
  `<ST>_2026_house_precinct.csv`, takes input and output paths as arguments,
  and **asserts its own reconciliation**: it must fail loudly rather than write
  a file whose district sums do not match the published totals. VT, ND and NE
  already do exactly this; copy that shape.

One script may do both jobs if fetching and parsing are trivially coupled, but
say so. The test of this section is that someone can re-run a state at
certification without reading its transcript.

Check these before reverse-engineering anything. Each was expensive to find once
and is free to reuse.

### Enhanced Voting — confirmed GA, UT and RI; worth testing anywhere

An Angular SPA whose bulk export is a single JSON on a CDN. The path comes from
`jurisdiction.mediaExportPath`, reached via the API, **not** guessable from the
page:

```
https://<results host>/results/public/api/jurisdictions/<Jurisdiction>
https://<results host>/results/public/api/elections/<jurisdiction>/<publicElectionId>
https://<results host>/results/public/api/elections/<jurisdiction>/<publicElectionId>/data
https://<results host>/cdn/results/<Jurisdiction>/export-<publicElectionId>.json
```

- GA: `results.sos.ga.gov`, id `11032026GeneralAndSpecialElection`, 48 MB,
  precinct-level with a four-way mode split.
- UT: `electionresults.utah.gov`, id `General11032026`, 518 KB, **no** precinct
  data yet — `includePrecinctResults: false`. The 2024 export at the same path
  is fully populated, so precinct detail is a **post-canvass republish of the
  same URL**, not a new file.
- Structure: `localResults[].ballotItems[].ballotOptions[].precinctResults[]`.
- **`/elections/{j}/{e}` lies.** It reports `contestGroups: []`,
  `ballotsCast: 0` and every mode "not reported" even for a *certified*
  election. Those fields are never populated. Use `/data` or the export.
- **`localResults[].id` means different things per state.** In UT it is already
  the 3-digit county FIPS (`county_fips = "49" + id.zfill(3)`). In GA it is an
  alphabetical index 001-159 and arithmetic on it is wrong for 139 of 159
  counties. Join on county NAME against a Census county file unless you have
  verified otherwise.

**A `null` `mediaExportPath` does NOT mean there is no bulk export (ID).**
Idaho's is null, yet the export sits at the conventional path anyway:

```
https://<results host>/cdn/results/<LOWERCASE shortName>/export-<publicElectionId>.json
```

**Probe that unconditionally before falling back to the API walk.** Case
matters — `/cdn/results/id/export-nov2026.json` works, `/cdn/results/Idaho/...`
404s. **Confirmed twice**: Virginia also has a null `mediaExportPath` and a
27 MB whole-state export sitting at
`/cdn/results/virginia/export-2026-November-General.json`, with the capitalized
slug 404ing. It carries `localResults[]` keyed by 3-digit COUNTYFP with both
locality `groupResults` and `ballotOptions[].precinctResults[]` — i.e. in one
request, everything 145 separate locality calls return, and fresher (20 of
10,471 cells newer). Treat a null `mediaExportPath` as meaning nothing at all. And get the jurisdiction `shortName` from where the root actually
redirects (`results.voteidaho.gov/` → `/results/public/id`, so `id`, not
`Idaho`): `/api/jurisdictions/Idaho` returns an all-null stub with
`elections: []`, which looks like "this state has nothing" and is just the wrong
slug.

**Third place to look: `publicReportCategories` (WA).** When
`mediaExportPath` is null and there is no `export-<id>.json`, the statewide
precinct file may be an **XLSX** named in the election JSON:

```
/results/public/api/elections/<state>/<publicElectionId>/data
   -> election.publicReportCategories[].reports[].blobName
         e.g. "Results_58a871ca-....xlsx"  ("Summary and Precinct Results Excel")
/cdn/results/<jurisdiction.id>/<blobName>     <- 200
/cdn/results/<blobName>                       <- 404   (the id is required)
```

WA's was 38.9 MB, with `Precinct Results` **split across two sheets** because
the row count exceeds Excel's limit — read both or you silently lose half the
state. It carries six Ballot Name rows per precinct x contest: Ballots Cast,
each candidate, Write-in, **Over Votes and Under Votes**.

**The `blobName` GUID rotates, and a stale URL does NOT 404 — it serves the
old bytes with HTTP 200.** VA's rotated three times in 30 minutes
(`f73d78b3` → `320704b1` → `08784e34`) with the published totals identical
throughout, and a second blob rotated while its own `uploadDate` stayed put. The
superseded URL kept returning 200 with the previous payload. So a hard-coded
GUID silently serves a stale snapshot forever, and neither the status code, the
content type, nor the file's own date reveals it. **Re-derive the GUID from the
API chain on every run and never read back a URL you recorded earlier.**

**A report export is not automatically the better source.** VA's statewide CSV
export carries only the precinct layer with **no central-absentee pool at all**
— 8.83% / 317,057 votes short of published district totals, short in all 11
districts, up to −28% in one. It agreed with the API's precinct rows exactly in
10 of 11 CDs, so it is not *wrong*, it is *incomplete*. Compare an export
against published district totals before adopting it, and be clear about which
layers each source contains.

**CRITICAL: the public API redacts small precincts; the Excel export does
not.** In the ballot-item walk, any precinct under roughly 10 ballots returns
`voteCount: null` for **every** option. Treating null as 0 silently drops real
votes and leaves most counties short of their own control total by 1-30. The
Excel publishes those same precincts as real integers and reconciles exactly.
So the API walk is *strictly worse* wherever an Excel report exists — and if
you must use the API, **never coerce null to 0**; carry it as unknown and
expect a residual. This is also why exact reconciliation is the only proof that
an API-walk state lost nothing.

**If neither export exists, walk the ballot-item API (RI).** Then
precinct detail lives only at **locality scope**, reached through that
locality's **own** ballot-item id:

```
GET /results/public/api/elections/<state>/<publicElectionId>/data
      -> ballotItems[]; find the contest; summaryResults = control totals
GET .../data/ballot-item/<statewide item id>
      -> breakdownResults[] one per city/town, each with
         locality.shortName AND parentBallotItemId
GET /results/public/api/elections/<locality shortName>/<publicElectionId>/data/ballot-item/<parentBallotItemId>
      -> breakdownResults[] one per PRECINCT, with voteCount + groupResults[] modes
```

The statewide-scope call returns `precincts: []`, and the statewide item id at
locality scope returns `ballotItemWithBreakdown: null`. Both look like "no
precinct data exists" and are not. The route template is in a lazy JS chunk as
`` `${baseUrl}/elections/${t}/${r}/data` `` plus `/ballot-item/${o}`.

- **`groupReportingStatus` and `ballotsCast` are junk** in these feeds — RI
  reported all three count groups "not reported" and `ballotsCast: 0.0` with
  358,201 votes present. Use per-locality `precinctReportingStatus`.
- Host split to expect: the *informational* site may block scripted clients
  while the *results* host does not (`elections.ri.gov` 403s any UA;
  `electionresults.ri.gov` serves fine).

### ASP.NET + WCF `ResultsAjax.svc` — confirmed MT, OR and NM (same platform)

Three states run the same ENR: an ASP.NET WebForms front end plus a WCF JSON
service. **`county=0` returns every precinct in a race statewide in one call.**

```
MT  https://esersws.mt.gov/ResultsAjax.svc/GetMapData
OR  https://orresultswebservices.azureedge.us/ResultsAjax.svc/GetMapData
NM  https://nmresultswebservice.azurewebsites.us/NMResultsAjax.svc/GetMapData
        ?type=FED&category=PREC&raceID=<rid>&osn=0&county=0&party=0
```

- Find the service root in the contest page's inline JS (`var ServiceRoot = …`)
  and the call shape in **`/Scripts/BuildPrecincts.js`**. That file is the
  signature of this platform — if it exists, this route exists.
- `category=CTY` gives county subtotals (a free second control).
  `GetMapDataArchive&electionID=<eid>` reaches prior/certified elections.
  `?singleWsdl` lists the operations.
- **raceID discovery differs between instances of this same platform.** MT
  exposes `SearchResults.aspx?ID=NNN` links on `ResultsSW.aspx?type=FED&map=CTY`
  (and the same ids prefix its xlsx sheet names). **Oregon has no such link
  anywhere** — grepped across both its 2026 and 2024 FED pages, zero matches.
  There the ids come from the map initializer plus an adjacent hidden-text
  label:
  `CreateMap('FED','300038698','0','') … <span class="hidden-text">for US
  Representative, 3rd District`
  which resolves all six CDs in both years while correctly excluding Senate and
  President. So discover ids from whichever anchor the instance actually has,
  and verify the rule against a prior election before trusting it.
- **`resultsSW.aspx?map=PCT` is a decoy on all three** — it returns bytes
  identical to `map=CTY`; the parameter is silently ignored. Likewise the
  advertised "Statewide and County Exports" are county-level in every format,
  XML included (NM's `resultsCSV.aspx` returns a 1,150-byte statewide file with
  no geography column at all).
- **Prefer the JSON service over the per-county spreadsheets.** MT's export page
  302s to `/ErrorPages/Error.aspx` for **11 of 56 counties** — Beaverhead, Big
  Horn, Carbon, Dawson, Gallatin, Granite, Lincoln, Madison, Ravalli, Rosebud,
  Silver Bow — reproducibly: 15 failures out of 15 attempts with fresh ViewState
  across separate cookie jars, unexplained by district or county size. A
  spreadsheet-only harvest silently loses **204 precincts**, Gallatin and Silver
  Bow included, and the statewide file raises no error to warn you. The JSON
  service serves all 56. Where both exist, use the service and keep the
  spreadsheets as an independent cell-by-cell cross-check — MT compared 1,903
  cells across 45 retrievable counties with zero mismatches.
- **The roster trap (OR).** The feed may return the full statewide precinct
  roster for every district **regardless of reporting**, with correct names and
  ids and zero votes. Oregon's 1,318 units are ~80% fictional zeros; compute the
  reporting set first and emit only those counties. The feed's own counters lie
  in both directions (`PrecinctsReporting='0/1318'`, `IsReported=false`, while
  Multnomah carries 356,929 real votes). Verify against a prior **certified**
  election whether the gaps ever fill — in Oregon only 5 of 36 counties ever do.
- **CountyID is never FIPS and rarely FIPS-ordered**: MT uses plain alphabetical
  01-56, so Madison(28) precedes McCone(29) while FIPS has McCone 30055 before
  Madison 30057; OR's is neither (01=Josephine, 26=Multnomah). Join on name.
- Spelling differs **between categories of the same service**: MT's
  `category=PREC` says `Lewis & Clark`, `category=CTY` says `LEWIS AND CLARK`,
  Census says `Lewis and Clark`.
- NM masks small counts as `*`, and **the threshold differs by surface** — its
  XLSX masks `<= 5`, the JSON masks `< 5`, so the JSON reveals five cells the
  spreadsheet hides. Where a never-masked percentage field exists, the count is
  exactly recoverable; see `_status/NM.json`.

### Tally ENR (KNOWiNK) — confirmed AR; `enr.sos.mo.gov` is a named sibling

The vendor Arkansas moved to for 2026 after abandoning Clarity. Publishes a
full precinct bulk export with **no auth and no referer check**:

```
https://<state>.tally-enr.com/appConfig.json
      -> publicResultsBaseUrl, totalResultsBaseUrl, clientStateId
{publicResultsBaseUrl}/results/{clientStateId}/{electionId}/FullDataFile.json
```

AR's was 55.6 MB, 1,315 contests, shaped
`ContestData[].Locations{countyFIPS}.Locations{precinctID}.Choices[]` with
`TotalVotes`, `PartyID` and a three-way vote-type split. **County keys were
already full 5-digit FIPS**, not an index. API paths are in the JS bundle:
`Election/GetElectionList?cid=`, `Election/GetElectionInfo?cid=&electionID=`,
`Client/GetClientConfig?cId=` — all require the client id, and omitting it
makes a live endpoint look dead. The `electionId` is a UUID, so it must be read,
never guessed.

- The prod API `enr-results-api.totalresults.com` returned **IIS 503 on every
  path** during this run; AR recovered the election UUID from Internet Archive
  CDX captures of the ENR host instead.
- `enr-dev-results-api.totalresults.com` answers 200. Its PartyID GUIDs matched
  prod byte for byte, but it **regenerates vote-type GUIDs per election**, so the
  mode dictionary does not transfer. Never take counts from dev; record raw
  vote-type GUIDs with their totals rather than labeling buckets by size.
- Note the whole-host 403: `results.enr.clarityelections.com/AR/` now returns
  nginx 403 on every path while `/CO/` and `/OH/` return 200 on the same host.
  A state-level 403 there means "moved vendors," not "throttled."

### Clarity / Scytl — declining, verify per state

`https://results.enr.clarityelections.com/<ST>/` then
`<ST>/<County>/<eid>/<ver>/reports/detailxml.zip`. A county's `current_ver.txt`
is at `/<ST>/<County>/<eid>/current_ver.txt`, not `/<ST>/<eid>/`. County names
in eid lists use underscores (`Kit_Carson`, `El_Paso`).

**When `detailxml.zip` 404s, try the JSON layer before concluding there is no
precinct data.** On WV's county subsites every `reports/detail*.zip` 404s and
only county-level `summary.zip` works, yet full precinct detail was there at:

```
<ST>/<County>/<eid>/<ver>/json/ALL.json     one element per reporting unit
<ST>/<County>/<eid>/<ver>/json/en/summary.json   contest key -> name / CH / P
<ST>/<County>/<eid>/<ver>/json/vt.json      vote-type (mode) splits
```

In `ALL.json`, `A` = precinct name, `C` = contest keys, `V` = votes aligned
**positionally** to that contest's choices in `summary.json`. The element whose
`A` is `"-1"` is Clarity's county-total aggregate — **exclude it or you double
count**. `vt.json` is empty in WV but may be populated elsewhere.

**This route rescued Colorado from 2 counties to all 64** (3,467 votes to
2,641,858, exact in all 8 CDs), after a first pass had recorded "no precinct
endpoint exists." On the two counties exposing both, `ALL.json` and
`detail.xml` agreed on 60/60 precinct x candidate pairs. So: **never conclude
a Clarity county has no precinct data without probing `ALL.json` by itself.**

**Clarity's 404 page is served with HTTP 200 AND
`Content-Type: application/json`.** Both the status code and the content type
lie. The only reliable test is to sniff the first byte of the body for `{` or
`[` — a 2.6 KB HTML error page otherwise reads as a valid JSON response, and a
reported `Content-Length` can belong to a different request entirely.
**Probe serially.** Colorado's batched curl loop reused connections and crossed
responses, reporting `200 application/json 139865` for a body that was actually
the 404 page. Record a per-county status code and first byte.

Where the election list matters: `/<ST>/elections.json` can return `[]`, so you
cannot enumerate that way — take county eid/ver pairs from the statewide
`json/en/electionsettings.json` under
`settings.electiondetails.participatingcounties`
(format `County|EID|VER|timestamp|N`), or from the Internet Archive CDX index.

**Clarity may be white-labeled onto the state's own domain (IA).**
`electionresults.iowa.gov` is Clarity with no vendor branding, serving
`/IA/<County>/<eid>/<ver>/reports/detailxml.zip` exactly as the vendor host
does. So a state that appears to have built its own ENR may be Clarity — check
for the `/<ST>/<County>/<eid>/<ver>/` path shape before assuming a bespoke app.

In Iowa the per-county EIDs are **derivable**: `stateEID + alphabetical rank`
(state 127077, Adair 127078 … Wright 127176, all 99 live). Validate such a rule
against a prior certified election first, then verify every downloaded
`detail.xml` carries a `<Region>` equal to the county its EID was derived from —
Iowa checked 99/99 that way. Nothing advertised those county sites: every
`/IA/<County>/elections.json` returns `[]`, and the SoS's own "Precinct Results
by County" link points at the *state* page. They were found by reading the
rendered DOM of the state site's reporting tab, where each county tile's href is
its own site.

**Clarity throttles with HTTP 405 and an EMPTY BODY, not 429.** Unhandled, that
reads as "this election id does not exist." SC's second fetch run hit it and
rejected all nine candidate election ids — i.e. it would have concluded South
Carolina publishes nothing, from a live, fully-populated feed. Retry 405 with
backoff and report it as a throttle, never as absence. This is almost certainly
what produced OH's original "Franklin and Cuyahoga returned HTTP errors"
verdict (both are plain 404s) and TX's four "throttled" counties (three of which
turned out genuinely absent on serial re-probe, one — Montague — real).

**"Take the highest election id" is wrong.** SC stages recounts and runoffs as
separate, *higher* ids on the **same date** — 2024: general 122436, recounts
122917, runoffs 122966. A recount staged after certification would silently
switch which election you are reading. Filter candidates by link text, then
verify each against its own `ElectionName` / `ElectionDate` and reject
Recount/Runoff names. (Georgia has the mirror problem: ids are assigned by hand
and an amended canvass can land as a new id on the same date, so resolve by
date *and* check what you got.)

**Store Clarity zips exactly as served.** Inflating the XML took one state's
snapshot from 5.4 MB to 63 MB, which matters on a Drive-synced tree with a
second pull due.

**Do not trust Clarity's `precinctsReported`.** Travis County TX reported 0 of
167 precincts reported while carrying 304,426 votes.

**When cross-checking `ALL.json` against `detail.xml`, exclude the `A == "-1"`
row first.** Comparing it naively reports exactly one bad "precinct" per
contest — 192 cells in SC, which happens to equal the 192 district x county x
candidate reconciliation cells. That coincidence produced a false
"DISAGREEMENT" on the first pass. With it excluded, the two artifacts agreed on
all 8,800 cells.

**A county may republish at a higher version than the state aggregate.** Iowa's
precinct sum ran +401 over the published district totals until the cause was
isolated: the state figure was version 385624 while 17 counties had since
republished higher. Restricting to the 82 counties at or below that version gave
zero mismatches. So when a Clarity state over-reconciles, compare per-county
versions before suspecting the parse — and never adjust the votes.

**Contest-specific suppression is real.** Hood County TX published
`votes="N/A"` for all 31 precincts in its CD 25 contest for both candidates —
while publishing per-precinct undervotes for the same contest, and full precinct
detail for Governor and Senate in the same file. Check the contest you want, not
the file as a whole.
Status this cycle: **GA 403//gone. AL archives only. OH 1 of 88 (Hamilton, EID
127473). CO statewide EID 127407 is county-level only and just 2 of 64 counties
generated precinct detail. TX ~32 counties.** Do not assume a Clarity tier
exists; probe serially and record status codes, because a concurrent probe that
collapses failures into one exception type produces false "unresolved" results
(that is how OH's Franklin and Cuyahoga were wrongly recorded as errors when
both are plain 404s).

### ASP.NET postback exports — confirmed SD and NE (same codebase)

Two states hid their statewide precinct export behind an ASP.NET
`__doPostBack` button that has no URL at all. Nebraska's results site is a
rebranded South Dakota build (it still serves `/Images/SD_State_Seal.png` and
the hashtag `#sdpol`), so if a state's results app looks like either, try this
before concluding anything:

- The advertised `resultsCSV.aspx` / "Results Media" exports are **county or
  district level only**. Worse, NE's server **ignores the `map=` parameter
  entirely** — `map=PREC`, `map=CTY` and `map=DIST` return byte-identical
  district CSVs. An export that looks parameterized may not be.
- The real precinct export is an `<input class="export-button" value="Precinct
  Level">` firing a postback, and in NE it exists **only on the per-race view**,
  not on the exports page. In SD it was one button **per county** on
  `ResultsExport.aspx` (`__EVENTTARGET=ctl00$MainContent$ctl<NN>`, ctl04..ctl134
  step 2), where the page's Statewide Export button is a county-level decoy.
- To replay it: POST to the same page echoing back **every** hidden form field
  (`__VIEWSTATE`, `__VIEWSTATEGENERATOR`, `__EVENTVALIDATION`, plus any
  `ctl00$hid*`) together with `__EVENTTARGET`. A POST carrying only
  `__EVENTTARGET` returns an error page. One viewstate served all 66 SD
  downloads. Plain urllib with a cookie jar is enough; no header tricks needed.
- Check whether the bare host **is** the current election before hunting for an
  election id — `electionresults.sd.gov` with no parameter is the Nov 3 2026
  general, while `eid=773` is the June primary.

### Certified results may land on a DIFFERENT host than election-night ones

Hawaii publishes election night under `elections.hawaii.gov/wp-content/results/
<Year> <Election>/` but its permanent archive is
`files.hawaii.gov/elections/files/results/<Year>/<General|Primary>/` — and the
archive carries the **structured** files, not merely a Statement of Vote: the
2024 General directory serves `media.txt` (3.9 MB) and `summary.txt` alongside
`hi_sov.pdf`, all 200, while the 2026 equivalents are 404 until certification.
A re-pull that checks only the election-night location can end up scraping a
Statement of Vote PDF while a structured file exists elsewhere. Probe both.

Filenames also drift between cycles — that SOV is `hi_sov.pdf` in 2020, 2024 and
the 2026 primary but `sov.pdf` in 2016 and 2022, so probe both spellings.

Related: a republished text feed may not say whether it is *certified*. Hawaii
stamps the report number (`REPORT 4`) only inside the PDFs, never in the text
feed, so `official: true` cannot be set from the structured file alone.

### The obvious host may be parked on a PRIOR election

`results.sos.nd.gov` still serves the **2024** general as its current election
(eid 333, "last updated 4/21/2026"), and its export and archive pages expose
nothing for 2026. Crawling that host alone concludes North Dakota published
nothing. The 2026 results are on a different hostname entirely
(`resultsnd.sos.nd.gov`, a React SPA linked only from the SoS CMS page). Before
recording a negative, confirm which election the host you are on actually
believes is current, and look for a newer results hostname.

Resolution chain that worked there, worth copying: SPA index → hashed JS bundle
→ `/appConfig.json` (gives `clientId` and API base) → a template literal in the
bundle's own download handler, which produced
`/results/<clientId>/<electionId>/FullDataFile.json`. Note every endpoint on
that API 400s without the `cId=<clientId>` query parameter — a missing-parameter
400 reads like a dead endpoint.

### `null` means opposite things on different platforms — prove which

This is the most dangerous ambiguity found in this run, because both readings
can reconcile at the district level while being wrong at the precinct level.

- **Enhanced Voting (WA): `null` = REDACTED.** Precincts under ~10 ballots
  return `voteCount: null` for every option. Coercing them to 0 **loses real
  votes** and leaves counties 1-30 short of their own controls.
- **But that rule is NOT universal across Enhanced Voting.** Idaho, same
  platform, publishes small precincts at their true values — Shoshone `Avery` 7,
  Bingham `ATOMIC CITY 26` 8, Lewis `008 Slickpoo` 10 — so a sub-10 suppression
  rule would have hidden three of them and did not. Idaho's bulk export has zero
  nulls across 62,776 precinct rows, and the 10 nulls in its locality payloads
  each sit against a published per-precinct `voteTotal` of **0**, never a
  suppressed positive. So the behavior is per-deployment: test it, never infer
  it from the platform. Virginia likewise has zero nulls in 10,471 cells.
- **Tally ENR (MO): `null` = ZERO.** 180 choice rows carried
  `TotalVotes: null`; in every mixed precinct the integers summed exactly to the
  precinct's own published total, proving the nulls are zeros. Treating them as
  missing would have **reconciled on totals while silently dropping 180
  observations**.

- **Tally ENR (AR): the key is OMITTED entirely, and absent = ZERO.** Not even a
  null. Proven three ways: all 538 choice entries missing `TotalVotes` have a
  VoteType breakdown summing to exactly 0; for all 2,686 precincts publishing
  their own total, the choices that DO carry a value sum to it **with zero
  residual**, leaving no room for a withheld number; and the remaining 83
  precincts omit their own total too, with every choice absent — wholly-zero
  precincts published that way.

- **Wyoming (official XLSX): a literal `"."` means NOT PUBLISHED.** The 2024
  *official* workbook carries one — Sweetwater 25-2 Overvotes. Reading it as
  zero invents a measurement; WY's build names the precinct and column and
  refuses. Expect this in the certified 2026 workbook too.
- **Arizona's state feed omits over/undervotes entirely** (`showOverUnderVotes:
  false`), which is a fourth case: not null, not absent, not a dot — the field
  does not exist. Do not emit UNDER/OVER rows you cannot measure.

So never assume. **The decisive test is the residual**: compare the sum of a
precinct's present values against that precinct's own published total. Zero
residual means absent/null is zero. A shortfall equal to the missing entries
means redaction. Record which you concluded and the check you ran, and re-run
the check on every build so a vendor change cannot silently turn withheld
numbers into zeros — AR's build does exactly that and refuses if a residual ever
appears.

Where a report export exists alongside the API, the export usually publishes the
real integers and settles it (WA), but confirm the export is not simply missing
a whole layer first — VA's was 8.83% short because it carried no
central-absentee pool at all.

### A feed's own status counters are the least reliable field in it

Six independent instances this run. **Never make a data decision from a
reporting counter — count the rows instead.**

| source | claims | truth |
| --- | --- | --- |
| Clarity, Travis County TX | `precinctsReported` 0 of 167 | 304,426 votes present |
| Oregon, statewide | `PrecinctsReporting` `'0/1318'`, `IsReported` false on every row | Multnomah carries 356,929 real votes |
| NM, certified 2024 archive | `TotalPrecincts` 610 / 263 / 176 | 773 / 656 / 747 actually present |
| RI, Enhanced Voting | all three count groups "not reported", `ballotsCast: 0.0` | 358,201 votes present |
| WA, Enhanced Voting | `hasPrecinctStatus` false, `precinctsReporting` null for every county | full precinct data present |
| HI, `summary.txt` | "Counted Precincts 112 of 223", VSC `Reporting` 0 everywhere | every precinct's mail split reported |

Where a counter *does* agree, it is worth asserting as a cross-check (ND's
`TotalPrecincts == PrecinctsReporting` holds, and MT's matches its row count) —
but demote it to a warning rather than a gate, because the same field is junk in
the archive instance of the very same application.

### Never join positionally across two artifacts from the same state

**South Dakota's Statewide Export orders its two candidates in the opposite
order from its per-county exports.** Both are generated by the same office for
the same contest. A reader that trusts column position silently swaps the
parties — and because the totals still agree, nothing looks wrong.

Related positional hazards measured this run: Clarity's `ALL.json` aligns `V`
to `summary.json`'s choice list **by position**, so the two must be read
together and never cached independently; Wisconsin's workbooks put candidate
names on row 10 of regular sheets but row 11 of a special-election sheet, so a
hard-coded header row eats the first data row of every other sheet; and
Michigan's county and precinct files assign Congress **different** office codes
(8 vs 6), so applying one file's codebook to the other silently returns Attorney
General. Join on names or ids, locate headers dynamically, and cross-check the
office you think you selected.

### Never swallow a parse error — it becomes a confident wrong answer

WA's `/stats` timestamps carry inconsistent fractional precision — seven digits
on most entries (`.8866667+00:00`), as few as two on others (`.18+00:00`) — and
`fromisoformat` rejects both before Python 3.11. A first pass caught the
`ValueError` and moved on, which made it report **0 stale estimates when 17 of
39 were days old**. The outstanding-ballot sum it produced was therefore a floor
presented as an estimate.

The same shape appears throughout this run: a swallowed exception, a null
coerced to zero, an empty-but-well-formed body treated as data, a 403 read as
absence. In every case the pipeline kept running and produced a number that
looked fine. Prefer failing loudly; where you must tolerate, count and report
what you tolerated.

### Fetch serially — concurrency produces valid-looking empty data

Three states lost data to parallelism this run, and in every case the damage was
silent rather than an error:

- **CT's ENR report generator is not concurrency-safe.** Eight parallel sessions
  returned **header-only CSVs for 337 of 774** per-polling-place requests —
  dropping ~42% of the statewide vote while looking like clean, well-formed
  output. One statewide request is reliable; per-unit requests must be serial
  and each verified non-empty.
- **CO's batched curl loop reused connections and crossed responses**, logging
  `200 application/json 139865` for a body that was actually a 404 page.
- **NJ's and OH's parallel probes collapsed every failure into one exception
  type**, producing false "unresolved"/"no data" verdicts for counties that were
  fine (OH's Franklin and Cuyahoga; six NJ counties).

So: fetch serially, log a per-request status code **and** a content check (first
byte, or row count), and treat an empty-but-well-formed response as a failure
rather than as zero. Assert the expected number of units before writing.

### Access

Several state hosts reject scripted clients. **A 403 is often a header problem,
not an absence** — and sometimes not a header problem at all.

NH's `sos.nh.gov` (Akamai) was measured step by step, and the result matters
beyond New Hampshire:

```
WebFetch                                            -> 403
curl, no headers                                    -> 403
curl -A '<Chrome UA>'                               -> 403   UA alone is NOT enough
curl + UA + upgrade-insecure-requests               -> 403
curl + UA + accept + accept-language
       + sec-fetch-site/-mode/-user/-dest           -> 200   the discriminator
urllib.request with that SAME header set            -> 403   <-- the lesson
```

The `sec-fetch-*` quartet flips it, **but urllib is still refused with identical
headers, because Python's HTTP/TLS stack is fingerprinted too.** So a header set
that works in curl may be unreachable from `urllib`, and the fix is to shell out
to curl rather than to keep adding headers. Say so in the script, or someone
will "simplify" it back.

Other measured cases: `sos.tn.gov` 403s WebFetch but serves curl with a browser
UA. `enr.indianavoters.in.gov` 403s urllib's default UA; curl works.
`electionresults.iowa.gov` is fine but gzips — send
`Accept-Encoding: identity`. `elections.ri.gov` 403s every UA while the sibling
`electionresults.ri.gov` serves fine, so try the results host separately from
the informational one.

**A TLS failure can masquerade as an unreachable host.** Alaska's results host
serves an **incomplete certificate chain**. `urllib` wraps the failure in
`urllib.error.URLError` whose `.reason` is the `SSLCertVerificationError`, so a
plain `except ssl.SSLCertVerificationError` never fires and the run dies with a
traceback that reads exactly like a dead host. Unwrap `.reason`, say so loudly,
and if you proceed unverified (as `curl -k` does), hash every payload — the
transport is no longer authenticating anything.

**Some challenges are not solvable with headers at all, and must not be
attacked.** `ent.sos.ks.gov` (Cloudflare "under attack"), `elections.ny.gov`
(Cloudflare managed challenge), `azsos.gov` / `results.arizona.vote`
(`Cf-Mitigated: challenge`) and `mvic.sos.state.mi.us` all need JS execution — a
real browser, not a header set. Alaska's `.html` paths sit behind an AWS WAF
CAPTCHA that answers **HTTP 405** while its data files serve clean 200s, so go
straight to the data paths. Where a layer genuinely needs a browser, script what
you can, print the manual procedure, and record the exception; harvesting a
site's bot-protection cookies to script around it is out of bounds.

### Build the county crosswalk from the state's own files

NH's town-to-county map came from the state's **own** per-county Governor
workbooks for the same election — identical spellings, an exact bijection, no
fuzzy matching. Prefer that over any external gazetteer when the state
publishes the same geography twice.

## Reading it in R

```r
library(data.table)
files <- list.files(".", pattern = "_2026_house_precinct\\.csv$", full.names = TRUE)
house <- rbindlist(lapply(files, fread, colClasses = list(
  character = c("state_fips", "county_fips", "precinct_id")
)), use.names = TRUE)
```

`county_fips`, `state_fips` and `precinct_id` must stay character or leading
zeros are lost.
