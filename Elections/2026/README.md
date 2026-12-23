# 2026 general election: precinct results and boundaries

Election day was November 3, 2026. This folder holds US House results at the
precinct level (or by town where that is the state's unit), the current
official precinct boundaries, and a scheduled pipeline that picks up the
states still to come. Last full refresh: **November 26, 2026**.

```
2026/
  US-House/                 results: one CSV per state, plus scripts and records
    SCHEMA.md               the output contract and the traps (read it first)
    <ST>_2026_house_precinct.csv      one row per precinct x candidate
    <ST>_2026_house_precinct_bymode.csv   mode splits, where free (optional)
    <ST>_fetch.py, <ST>_build.py      re-pull and rebuild one state
    _status/<ST>.json       per-state provenance: official?, source version,
                            source timestamp, refresh history (all 50 states)
    _raw/<ST>/              sources exactly as served, in dated snapshots
    _coverage.csv           one-row-per-state summary (python3 -I coverage.py)
    _pipeline/              the pending-source registry and the scheduled checker
  precinct-boundaries/      official precinct layers for 19 states, manifest, joins
```

## What is here

**Results: 37 states, 58.4 million votes, all passing `validate.py`.** Each
CSV reconciles to the state's own published totals (the builds refuse to
write otherwise).

| | States |
|---|---|
| Certified / official source (17) | AK, AR, AZ, DE, GA, HI, ID, LA, MA, ND, NM, RI, SC, VT, WY; partial: UT, WA (state flag set; certifies 12/3) |
| Complete, still unofficial (16) | AL, CO, CT, IA, IN, KY, ME, MN, MT, NC, NE, NH, OK, SD, VA, WV |
| Partial coverage (6) | MO (28 of 116 authorities), NJ (14 of 21 counties; Middlesex withheld by its privacy masking), OR (4 of 36 counties), TX (28 county feeds; the state publishes no precinct file), UT (2 of 29 counties structured; the rest PDF only), WA (King County shows zeros at precinct level) |
| Towns, not precincts | CT, ME, MA (ward/precinct), NH, VT; the schema allows the town as the unit |
| Round 1 only (ranked choice) | AK, ME CD2 |

New since the November 7-9 snapshots: AL, MA, ME and UT. Votes the state
reports only countywide (absentee, early, provisional pools) are kept as their
own labeled rows and never spread across precincts; each status record gives
the share (AK 45.6%, LA 36.2%, NC 27.8%).

**Not yet posted, or blocked (13):** CA, FL, IL, KS, MD, PA and TN post a
statewide precinct file after certification (December to mid-2027). MI, MS,
NV, OH and WI answer scripted requests with Cloudflare or Imperva challenges,
so they are recorded as blocked and checked once a week, never worked
around. NY publishes county-level only. `_status/<ST>.json` holds each one's
expected file, date and statute.

**Boundaries: 19 states** (AK, AR, CA, DE, IN, KY, LA, MD, MI, MN, MT, NC, ND,
SC, TX, UT, VA, WA, WI) as served plus one GeoPackage each.
`precinct-boundaries/manifest.csv` gives the source, vintage and retrieval
date. CA and TX are primary-vintage (June and March 2026), and DE's layer is
from 2023. Joins to the results are checked for 14 states: AK, IN, LA, MN, MT,
NC, ND, VA, KY and WA place 99-100% of reporting units; DE, SC and TX are
97-99.7%; AR is 89% (name matching only). Rows flagged REVIEW in
`precinct-boundaries/joins/` need a human look. See
`precinct-boundaries/README.md`.

## Pending: what the pipeline is waiting for

`US-House/_pipeline/sources/<ST>.json` is one registry entry per state: what
the collection holds now, what it is waiting for (`posted` or `certified`),
the earliest date to look, how to detect it, and the commands that rebuild the
state. `python3 -I _pipeline/check_and_fetch.py --list` prints them all;
`python3 -I coverage.py` prints the same with each state's official flag and
refresh date. The format is in `_pipeline/REGISTRY.md`.

The next dates: CT, SD and the weekly blocked-host checks on 11/27; CO, MT, NE
and OR on 11/30; IA, ME, NH and WI on 12/1; KS and OH on 12/2; MD, TX and WA
on 12/3; IL, NJ and WV on 12/4; VA on 12/7; AL and MO on 12/8; CA on 12/15; FL
on 1/15/2027 (disabled; see below).

## How it runs

A LaunchAgent, `~/Library/LaunchAgents/com.jcervas.precinct-pipeline.plist`,
runs `~/bin/precinct-pipeline-run.py` at 5:40, 11:40, 17:40 and 23:40.
Firings missed while the laptop sleeps run once on wake. The runner calls
`US-House/_pipeline/check_and_fetch.py`, which for each due state:

1. probes the source with one or two requests (3 s apart, serial, TLS
   verified; a 403 or challenge page is logged as blocked and never retried
   around);
2. if it finds a newer or now-certified file, runs that state's own
   `<ST>_fetch.py` and `<ST>_build.py`;
3. if both succeed and the CSV validates, rewrites `_status/<ST>.json`
   through `_pipeline/status_update.py` (official flag, source version and
   timestamp, one more `history` entry). A failed rebuild keeps the old CSV.

Each state is probed at most once a day (blocked hosts once a week), and
never before its `check_after` date. Anything a person must act on is
appended to `US-House/_pipeline/ATTENTION.md` and raised as a desktop
notification: a state that posts but has no build script yet (CA, IL, KS, MD,
OH, PA, TN, WI), a rebuild that fails, or a new block.

A rebuild that failed is not retried until the source's fingerprint changes
(`--force` overrides). First real scheduled run: November 26, 2026, 5:40 pm.
It probed IN, KY and NC (the only states due), and attempted NC's rebuild. The
build refused, correctly (district sums 1-17 votes off the certified totals),
so it kept the old CSV and flagged it in ATTENTION.md. Exit 0.

Logs: `US-House/_pipeline/logs/run-<date>.log` (every probe and step),
`~/Library/Logs/precinct-pipeline.log` (one line per run). Per-state probe
memory is in `_pipeline/state/`.

**Why python, not a shell script:** under launchd, Apple binaries started from
bash are refused reads inside this Google Drive folder. That is why the maps
precinct job has logged "not a git repo" every hour since November 6. A
LaunchAgent that launches anaconda's python3 directly can read and write here,
and so can everything python starts. This was measured on November 26 with a
throwaway agent.

## Running things by hand

From `US-House/`:

```bash
python3 -I _pipeline/check_and_fetch.py              # what the schedule does
python3 -I _pipeline/check_and_fetch.py --probe-only # look, rebuild nothing
python3 -I _pipeline/check_and_fetch.py --force WY   # one state, now
python3 -I validate.py                               # every CSV against SCHEMA.md
python3 -I coverage.py                               # summary table + _coverage.csv
```

To rebuild one state yourself, run the `run` steps from its registry entry
(for example `python3 -I WY_fetch.py`, then `python3 -I WY_build.py`). Then
record it with
`python3 -I _pipeline/status_update.py WY --official true --source-version ...`.
To stop the schedule:
`launchctl bootout gui/$(id -u)/com.jcervas.precinct-pipeline`.

## Open decisions

- **FL**: dos.fl.gov refused the web tool but answered a plain curl. Its
  registry entry is `enabled: false` until you decide; set it to `true` to
  start the weekly check.
- **KY**: certified precinct CSVs are up for 117 of 120 counties. They merge
  split precincts and drop under/overvotes, so the build will not switch to
  them unless you say so.
- **NC**: the precinct file was not republished after the state canvass and
  differs from the certified totals by 1-17 votes in 8 districts. The CSV is
  the November 14 file until the post-canvass precinct-sort file posts and a
  parser is written.
- **OK**: the fetch logs in to the results app with the public client
  password embedded in the site's own JavaScript.
- **WA and Salt Lake County**: precincts the state blanks for privacy (under
  10 ballots) are left out, not zeroed. The pre-certification file in
  `_raw/WA/` still has real numbers for 86 of them.
- **NJ Middlesex**: dropped because 5 of its 649 units are now masked. The
  stale November 7 rows (242,315 votes) could be restored.
- **Official flags**: AL, ME, MN and OK match certified totals but their
  files carry no certified label, so `official` is false.
- **MO**: the complete statewide precinct file is sold by the SoS, not
  published.
- **PA**: `../PA-2026-precinct-sources/` builds 63 of 67 counties, House
  included. A `PA_build.py` reading it would add Pennsylvania as a partial
  state.
