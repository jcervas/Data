#!/usr/bin/env python3
"""AZ_fetch.py -- pull the Arizona 2026 US House precinct feed into _raw/AZ/.

Re-runnable.  Standard library only.  Fetches SERIALLY and verifies CONTENT,
not just HTTP status.  Writes nothing outside the raw directory.

    python3 -I AZ_fetch.py --raw-dir "<BASE>/_raw/AZ"

Then build the CSVs offline from what this wrote:

    python3 -I AZ_build.py --raw-dir "<BASE>/_raw/AZ" --out-dir "<BASE>"

Exit status is 0 only if every check passed.

===========================================================================
THREE TRAPS MEASURED ON 2026-11-07.  Each cost real time once.
===========================================================================

TRAP 1 -- The statewide payload is COUNTY-LEVEL ONLY.
    /api/elections/Arizona/<eid>/data returns "precincts": [] (length 0) and
    its ballot-item breakdownResults are keyed on "locality" (county), NOT
    "precinct".  Read only that and you wrongly conclude Arizona publishes
    nothing below county.  It does: every one of the 15 counties resolves
    under the SAME statewide publicElectionId when queried with its own
    shortName.  That hybrid path is the whole point of this script.
    Checked below by STATEWIDE_IS_COUNTY_LEVEL (reported, not fatal -- if a
    future republish DOES populate it statewide, that is good news).

TRAP 2 -- /elections/{jurisdiction}/{electionId} WITHOUT /data LIES.
    It reports ballotsCast 0.0 and every count group
    "reporting-status-not-reported" even when the data is fully populated.
    Those fields are never filled in.  NEVER read it for results.
    Enforced by _guard_url(): a results URL without the /data segment raises.
    (The one legitimate no-/data call is /jurisdictions/... , which carries
    the election list and is how we resolve the election by date.)

TRAP 3 -- Every Arizona SoS web host is behind a Cloudflare MANAGED
    CHALLENGE: HTTP 403, body "Just a moment...", response header
    "Cf-Mitigated: challenge", set-cookie __cf_bm.  azsos.gov,
    apps.azsos.gov and results.arizona.vote are ALL walled.  This is NOT the
    missing-header problem described in SCHEMA.md: a full browser header set
    (Chrome UA + Accept + Accept-Language + sec-fetch-* + Referer) does NOT
    defeat it, because it requires JavaScript execution.  Do not try.
    app.enhancedvoting.com -- which carries the entire data layer -- has no
    challenge at all and serves plain urllib.  Go straight to the API.
    Enforced by _guard_url(): the walled hosts are refused outright.

===========================================================================
ELECTION RESOLUTION
===========================================================================
The election is resolved BY DATE (2026-11-03), never by a hard-coded id.
Georgia found that Enhanced Voting publicElectionIds are assigned by hand and
that an amended canvass can land as a NEW id on the SAME date -- exactly the
risk here, since Arizona's certified canvass is due 2026-11-23 (county boards
2026-11-19).  If more than one election shares the date this script reports
ALL of them loudly and picks the most recently published, rather than
silently taking the first.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')

API = 'https://app.enhancedvoting.com/results/public/api'
SPA = 'https://app.enhancedvoting.com/results/public/Arizona/elections'
JURISDICTION = 'Arizona'
ELECTION_DATE = '2026-11-03'

# Hosts this script is allowed to touch.  See TRAP 3.
ALLOWED_HOSTS = {
    'app.enhancedvoting.com',       # the entire results data layer
    'elections.maricopa.gov',       # Maricopa precinct .txt (over/undervotes)
    'content.civicplus.com',        # Pima precinct CSV (over/undervotes)
    'www.pima.gov',                 # Pima results page, to find that CSV
    'www2.census.gov',              # county FIPS ground truth
}
# Hosts that are pointless to attempt.  See TRAP 3.
WALLED_HOSTS = {
    'azsos.gov', 'www.azsos.gov', 'apps.azsos.gov', 'results.arizona.vote',
}

# county shortName (from jurisdiction.childLocalities[].shortName)
#   -> (name as the state prints it, 5-digit FIPS)
# FIPS are VERIFIED against the Census national county file, not inferred.
# TRAP: La Paz is 04012, an EVEN code -- it was split off from Yuma County in
# 1983 and took the next free number.  Fourteen of fifteen are odd; La Paz is
# not.  Any "04001-04027 odd" assumption silently drops La Paz.
COUNTIES = [
    ('apache-county-az',     'Apache',     '04001'),
    ('cochise-county-az',    'Cochise',    '04003'),
    ('coconino-county-az',   'Coconino',   '04005'),
    ('gila-county-az',       'Gila',       '04007'),
    ('graham-county-az',     'Graham',     '04009'),
    ('greenlee-county-az',   'Greenlee',   '04011'),
    ('la-paz-county-az',     'La Paz',     '04012'),
    ('maricopa-county-az',   'Maricopa',   '04013'),
    ('mohave-county-az',     'Mohave',     '04015'),
    ('navajo-county-az',     'Navajo',     '04017'),
    ('pima-county-az',       'Pima',       '04019'),
    ('pinal-county-az',      'Pinal',      '04021'),
    ('santa-cruz-county-az', 'Santa Cruz', '04023'),
    ('yavapai-county-az',    'Yavapai',    '04025'),
    ('yuma-county-az',       'Yuma',       '04027'),
]

N_COUNTIES = 15
N_DISTRICTS = 9
DISTRICTS_EXPECTED = set(range(1, 10))

HOUSE_NAME = 'Representative in Congress'
DIST_RE = re.compile(r'District\s+No\.\s*(\d+)')

FAILURES = []
WARNINGS = []


def fail(msg):
    FAILURES.append(msg)
    print(f'  FAIL  {msg}', file=sys.stderr)


def warn(msg):
    WARNINGS.append(msg)
    print(f'  WARN  {msg}')


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def _guard_url(url):
    """Refuse the two URL shapes the traps above say never to request."""
    m = re.match(r'https?://([^/]+)(/.*)?$', url)
    if not m:
        raise ValueError(f'unparseable URL: {url}')
    host, path = m.group(1).lower(), (m.group(2) or '')
    if host in WALLED_HOSTS:
        raise ValueError(
            f'refusing {host}: Cloudflare managed challenge (TRAP 3). '
            'The data lives on app.enhancedvoting.com; do not try to defeat '
            'the challenge.')
    if host not in ALLOWED_HOSTS:
        raise ValueError(f'host not in ALLOWED_HOSTS: {host}')
    # TRAP 2: a RESULTS read must go through /data.  The sibling endpoints
    # below legitimately live outside /data and carry no contest results, so
    # they are exempt; what is refused is the bare /elections/{j}/{e}, whose
    # ballotsCast and count-group fields are never populated.
    siblings = ('/stats', '/vr', '/turnout', '/closeraces', '/localities')
    if '/api/elections/' in path and '/data' not in path \
            and not path.endswith(siblings):
        raise ValueError(
            f'refusing {path}: /elections/{{j}}/{{e}} without /data reports '
            'ballotsCast 0 and all modes "not reported" even when fully '
            'populated (TRAP 2). Use /data, or a sibling endpoint '
            f'({", ".join(siblings)}).')
    return url


class BlockedError(RuntimeError):
    """403 / Cloudflare challenge: stop for that host (never work around)."""


def fetch(url, tries=4, timeout=300, accept='application/json', referer=None):
    """GET with retries.  Returns raw bytes.  Serial by construction."""
    _guard_url(url)
    headers = {'User-Agent': UA, 'Accept': accept,
               'Accept-Language': 'en-US,en;q=0.9'}
    if referer:
        headers['Referer'] = referer
    last = None
    for attempt in range(tries):
        time.sleep(1.1)      # serial, >= 1 s between requests (2026-11-26)
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                code = resp.status
                cfm = resp.headers.get('Cf-Mitigated')
            print(f'    HTTP {code} {len(body):,}B first {body[:1]!r} '
                  f'{url[-70:]}')
            if cfm or b'Just a moment' in body[:2048]:
                raise BlockedError(f'{url}: Cloudflare challenge (HTTP {code})')
            # Content, not status: a 200 with an empty body is a failure.
            if not body.strip():
                raise ValueError('empty body')
            return body
        except BlockedError:
            raise
        except urllib.error.HTTPError as exc:
            # A 403 / challenge is recorded, never retried or worked around.
            if exc.code in (403, 429) or exc.headers.get('Cf-Mitigated'):
                raise BlockedError(f'{url}: HTTP {exc.code} '
                                   f'(Cf-Mitigated={exc.headers.get("Cf-Mitigated")})')
            last = exc
            if attempt < tries - 1:
                time.sleep(2.0 * (attempt + 1))
        except Exception as exc:                        # noqa: BLE001
            last = exc
            if attempt < tries - 1:
                time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f'{url}: {last}')


def fetch_json(url, **kw):
    body = fetch(url, **kw)
    return body, json.loads(body)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def en(node):
    """English text out of Enhanced Voting's language-array fields."""
    if isinstance(node, list):
        for item in node:
            if isinstance(item, dict) and item.get('languageId') == 'en':
                return item.get('text') or ''
        if node and isinstance(node[0], dict):
            return node[0].get('text') or ''
        return ''
    return node or ''


def house_district(contest_name):
    """District number for a US House contest, else None."""
    if HOUSE_NAME not in contest_name:
        return None
    m = DIST_RE.search(contest_name)
    return int(m.group(1)) if m else None


def save(raw_dir, name, blob):
    path = os.path.join(raw_dir, name)
    with open(path, 'wb') as fh:
        fh.write(blob)
    return {'file': name, 'bytes': len(blob),
            'sha256': hashlib.sha256(blob).hexdigest()}


# --------------------------------------------------------------------------
# step 1 -- resolve the election BY DATE
# --------------------------------------------------------------------------

def resolve_election(raw_dir, want_date, manifest):
    """Resolve publicElectionId from the jurisdiction record, by DATE.

    /jurisdictions/... is the one legitimate call without /data: it carries
    the election list and no results.
    """
    url = f'{API}/jurisdictions/{JURISDICTION}'
    blob, juris = fetch_json(url)
    manifest['files'].append(save(raw_dir, 'ev_Arizona_jurisdiction.json', blob))

    elections = juris.get('elections') or []
    matches = [e for e in elections if e.get('electionDate') == want_date]
    print(f'  elections on {want_date}: {len(matches)} '
          f'(of {len(elections)} published)')
    if not matches:
        fail(f'no election dated {want_date} at {url}; '
             f'dates present: {sorted({e.get("electionDate") for e in elections})}')
        return None, juris

    if len(matches) > 1:
        # Georgia's lesson: an amended canvass can land as a NEW id on the
        # SAME date.  Report every one rather than silently taking the first.
        warn(f'{len(matches)} elections share {want_date} -- an amended '
             f'canvass may have been published as a new id. ids: '
             f'{[e.get("publicElectionId") for e in matches]}')

    # pick the most recently published, probing /data for each candidate
    best, best_key = None, None
    for cand in matches:
        eid = cand.get('publicElectionId')
        try:
            _, probe = fetch_json(f'{API}/elections/{JURISDICTION}/{eid}/data')
        except Exception as exc:                        # noqa: BLE001
            warn(f'candidate election {eid} did not resolve: {exc}')
            continue
        el = probe.get('election') or {}
        key = (el.get('publishDate') or '', el.get('asOf') or '',
               el.get('lastUpdated') or '')
        print(f'    candidate {eid}: publishDate={el.get("publishDate")} '
              f'asOf={el.get("asOf")} official={el.get("isOfficialResults")}')
        if best_key is None or key > best_key:
            best, best_key = eid, key
    if best is None:
        fail(f'no election dated {want_date} resolved through /data')
        return None, juris

    manifest['election_candidates'] = [
        {'publicElectionId': e.get('publicElectionId'),
         'electionDate': e.get('electionDate'),
         'name': en(e.get('name'))} for e in matches]
    manifest['publicElectionId'] = best
    print(f'  resolved publicElectionId = {best}')
    return best, juris


# --------------------------------------------------------------------------
# step 2 -- statewide payload (reconciliation target) + TRAP 1 check
# --------------------------------------------------------------------------

def fetch_statewide(raw_dir, eid, manifest):
    url = f'{API}/elections/{JURISDICTION}/{eid}/data'
    blob, data = fetch_json(url)
    manifest['files'].append(save(raw_dir, 'ev_Arizona_statewide_data.json', blob))

    el = data.get('election') or {}
    manifest['statewide'] = {
        'url': url,
        'asOf': el.get('asOf'),
        'lastUpdated': el.get('lastUpdated'),
        'publishDate': el.get('publishDate'),
        'isOfficialResults': el.get('isOfficialResults'),
        'includePrecinctResults': el.get('includePrecinctResults'),
        'showOverUnderVotes': el.get('showOverUnderVotes'),
        'totalVoters': el.get('totalVoters'),
        'ballotsCast': el.get('ballotsCast'),
        'statewide_precinct_array_len': len(data.get('precincts') or []),
        'n_childLocalities': len((data.get('jurisdiction') or {})
                                 .get('childLocalities') or []),
    }

    # TRAP 1 -- report, do not fail.  Empty here is the EXPECTED state.
    n_pre = len(data.get('precincts') or [])
    if n_pre == 0:
        print('  TRAP 1 confirmed: statewide "precincts" is empty -- the '
              'statewide payload is county-level only. Per-county paths '
              'below are where precinct data lives.')
    else:
        warn(f'statewide payload now carries {n_pre} precincts (it carried 0 '
             'on 2026-11-07). Good news, but AZ_build.py still reads the '
             'per-county paths -- consider whether it should prefer this.')

    n_kids = manifest['statewide']['n_childLocalities']
    if n_kids != N_COUNTIES:
        fail(f'jurisdiction.childLocalities has {n_kids} entries, expected '
             f'{N_COUNTIES}')

    # statewide House contests -- the published district totals
    house = {}
    for item in data.get('ballotItems') or []:
        dist = house_district(en(item.get('name')))
        if dist is not None:
            house[dist] = item
    got = set(house)
    if got != DISTRICTS_EXPECTED:
        fail(f'statewide House districts {sorted(got)} != '
             f'{sorted(DISTRICTS_EXPECTED)}')
    if any((house[d].get('voteTotal') or 0) <= 0 for d in house):
        fail('a statewide House district reports a non-positive voteTotal '
             '(empty-but-well-formed response)')

    # per-county (locality) breakdowns -- second reconciliation axis
    county_district = {}
    for dist in sorted(house):
        item = house[dist]
        bi_url = f'{url}/ballot-item/{item["id"]}'
        blob, payload = fetch_json(bi_url)
        manifest['files'].append(
            save(raw_dir, f'ev_Arizona_statewide_bi_CD{dist:02d}.json', blob))
        bi = payload.get('ballotItemWithBreakdown') or {}
        brs = bi.get('breakdownResults') or []
        if not brs:
            fail(f'statewide CD{dist}: breakdownResults is empty')
        for br in brs:
            loc = br.get('locality') or {}
            nm = en(loc.get('name')).replace(' County', '').strip()
            if nm:
                county_district[(dist, nm)] = br.get('voteTotal')
        time.sleep(0.2)

    return data, house, county_district


def write_published_targets(raw_dir, house, county_district, manifest):
    """Write the reconciliation targets AZ_build.py reads (never hard-coded)."""
    rows = []
    for dist in sorted(house):
        item = house[dist]
        as_of = (item.get('reportingStatus') or {}).get('asOf')
        for opt in (item.get('summaryResults') or {}).get('ballotOptions') or []:
            party = opt.get('party') or {}
            rows.append([dist, 'US House', en(opt.get('name')).strip(),
                         party.get('abbreviation') or 'NA',
                         opt.get('voteCount') or 0,
                         item.get('voteTotal'), as_of])
    path = os.path.join(raw_dir, 'AZ_district_totals_published.csv')
    with open(path, 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh, lineterminator='\n')
        wr.writerow(['district', 'office', 'candidate', 'party_abbr', 'votes',
                     'district_total', 'as_of'])
        wr.writerows(sorted(rows, key=lambda r: (r[0], -r[4])))
    print(f'  wrote AZ_district_totals_published.csv '
          f'({len(rows)} candidate x district rows)')

    path2 = os.path.join(raw_dir, 'AZ_county_district_totals_published.csv')
    with open(path2, 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh, lineterminator='\n')
        wr.writerow(['district', 'county', 'votes'])
        for (dist, cname), votes in sorted(county_district.items()):
            wr.writerow([dist, cname, votes])
    print(f'  wrote AZ_county_district_totals_published.csv '
          f'({len(county_district)} county x district rows)')
    manifest['n_published_candidate_rows'] = len(rows)
    manifest['n_published_county_district_rows'] = len(county_district)


# --------------------------------------------------------------------------
# step 3 -- the per-county precinct walk (the whole point)
# --------------------------------------------------------------------------

def fetch_counties(raw_dir, eid, manifest):
    """For each of the 15 counties, re-read its OWN ballotItemIds, then pull
    each House ballot item's per-precinct breakdown.

    County ballotItemIds are NOT the statewide ones and are NOT derivable --
    they must be read from each county's /data payload on every run.
    """
    resolved, districts_seen = [], set()

    for short, cname, cfips in COUNTIES:
        c_url = f'{API}/elections/{short}/{eid}/data'
        try:
            blob, data = fetch_json(c_url)
        except Exception as exc:                        # noqa: BLE001
            fail(f'{short}: /data did not resolve: {exc}')
            continue
        manifest['files'].append(save(raw_dir, f'ev_{short}_data.json', blob))

        el = data.get('election') or {}
        roster = data.get('precincts') or []
        # Re-read ballotItemIds EVERY run.  Never cache, never derive.
        house = {}
        for item in data.get('ballotItems') or []:
            dist = house_district(en(item.get('name')))
            if dist is not None:
                house[dist] = item['id']

        if not roster:
            fail(f'{short}: precinct roster is empty (empty-but-well-formed)')
        if not house:
            fail(f'{short}: no US House ballot items found')

        rec = {
            'shortName': short, 'county': cname, 'county_fips': cfips,
            'data_url': c_url,
            'asOf': el.get('asOf'), 'lastUpdated': el.get('lastUpdated'),
            'isOfficialResults': el.get('isOfficialResults'),
            'precinctsReporting': el.get('precinctsReporting'),
            'showOverUnderVotes': el.get('showOverUnderVotes'),
            'ballotsCast': el.get('ballotsCast'),
            'n_precincts_in_roster': len(roster),
            'ballot_item_ids': {str(d): i for d, i in sorted(house.items())},
            'districts': [],
        }

        for dist in sorted(house):
            bi_url = f'{c_url}/ballot-item/{house[dist]}'
            try:
                blob, payload = fetch_json(bi_url)
            except Exception as exc:                    # noqa: BLE001
                fail(f'{short} CD{dist}: ballot-item did not resolve: {exc}')
                continue
            manifest['files'].append(
                save(raw_dir, f'ev_{short}_bi_CD{dist:02d}.json', blob))

            bi = payload.get('ballotItemWithBreakdown') or {}
            brs = bi.get('breakdownResults') or []
            if not brs:
                fail(f'{short} CD{dist}: breakdownResults is empty '
                     '(empty-but-well-formed response)')
                continue
            # every breakdown must be keyed on precinct, not locality
            no_precinct = [b for b in brs if not (b.get('precinct') or {})]
            if no_precinct:
                fail(f'{short} CD{dist}: {len(no_precinct)} of {len(brs)} '
                     'breakdowns have no "precinct" key -- the per-county '
                     'path has gone county-level; structure changed')
                continue
            total = bi.get('voteTotal') or 0
            psum = sum(b.get('voteTotal') or 0 for b in brs)
            if psum != total:
                fail(f'{short} CD{dist}: precinct voteTotal sum {psum} != '
                     f'contest voteTotal {total} (votes pooled outside '
                     'precincts?)')
            modes = sorted({en(g.get('groupName')).strip()
                            for b in brs
                            for o in (b.get('ballotOptions') or [])
                            for g in (o.get('groupResults') or [])})
            rec['districts'].append({
                'district': dist, 'ballot_item_id': house[dist],
                'ballot_item_url': bi_url,
                'contest_total': total, 'precinct_sum': psum,
                'n_precinct_breakdowns': len(brs), 'modes': modes,
                'underVoteCount': bi.get('underVoteCount'),
                'overVoteCount': bi.get('overVoteCount'),
            })
            districts_seen.add(dist)
            time.sleep(0.2)

        print(f'  {short:24s} prec={len(roster):>4} '
              f'CDs={sorted(house)} official={el.get("isOfficialResults")}')
        resolved.append(rec)
        time.sleep(0.2)

    # ---- content assertions ----
    if len(resolved) != N_COUNTIES:
        fail(f'only {len(resolved)} of {N_COUNTIES} counties resolved')
    if districts_seen != DISTRICTS_EXPECTED:
        fail(f'districts seen across counties {sorted(districts_seen)} != '
             f'{sorted(DISTRICTS_EXPECTED)}')
    manifest['counties'] = resolved
    manifest['districts_seen'] = sorted(districts_seen)
    manifest['n_county_district_pairs'] = sum(len(r['districts'])
                                              for r in resolved)
    return resolved


# --------------------------------------------------------------------------
# step 4 -- /stats, snapshotted (A.R.S. 16-551(D) outstanding ballots)
# --------------------------------------------------------------------------

def fetch_stats(raw_dir, eid, manifest, stamp):
    """Capture the ballot-progress statistics and APPEND to a run log.

    Arizona counties must report ballots still being processed under
    A.R.S. 16-551(D).  This is what lets us say the count is INCOMPLETE
    rather than merely unofficial.  Snapshotted per run, never overwritten,
    so completion can be tracked and isOfficialResults flipping is visible.
    """
    url = f'{API}/elections/{JURISDICTION}/{eid}/stats'
    try:
        blob, stats = fetch_json(url)
    except Exception as exc:                            # noqa: BLE001
        fail(f'/stats did not resolve: {exc}')
        return None
    manifest['files'].append(save(raw_dir, 'ev_Arizona_stats.json', blob))

    snap_dir = os.path.join(raw_dir, 'snapshots')
    os.makedirs(snap_dir, exist_ok=True)
    save(snap_dir, f'AZ_stats_{stamp}.json', blob)

    # also snapshot voter registration, which moves with cures
    try:
        vr_blob, _ = fetch_json(f'{API}/elections/{JURISDICTION}/{eid}/vr')
        manifest['files'].append(save(raw_dir, 'ev_Arizona_vr.json', vr_blob))
    except Exception as exc:                            # noqa: BLE001
        warn(f'/vr did not resolve: {exc}')

    progress = {}
    for stat in stats.get('data') or []:
        for group in stat.get('groups') or []:
            gname = en(group.get('name')).strip()
            progress[gname] = {
                en(ch.get('name')).replace(' County', '').strip():
                ch.get('value')
                for ch in (group.get('children') or [])}
    with open(os.path.join(raw_dir, 'AZ_ballot_progress.json'), 'w',
              encoding='utf-8') as fh:
        json.dump(progress, fh, indent=2)

    def tot(key):
        vals = (progress.get(key) or {}).values()
        return sum(v for v in vals if v is not None)

    tabulated = tot('Ballots Already Tabulated')
    early_left = tot('Estimated early ballots left to process')
    prov_left = tot('Estimated provisional ballots left to process')
    ready = tot('Estimated ballots ready for tabulation')
    outstanding = early_left + prov_left + ready
    manifest['ballot_progress'] = {
        'tabulated': tabulated, 'early_left': early_left,
        'provisional_left': prov_left, 'ready_for_tabulation': ready,
        'estimated_outstanding': outstanding,
        'outstanding_share_of_tabulated': (
            round(outstanding / tabulated, 5) if tabulated else None),
        'groups_present': sorted(progress),
    }
    print(f'  tabulated={tabulated:,}  est. outstanding={outstanding:,} '
          f'(early {early_left:,} + provisional {prov_left:,} + ready {ready:,})')

    # append-only run log: one row per run, so completion is trackable
    log = os.path.join(raw_dir, 'AZ_progress_log.csv')
    new = not os.path.exists(log)
    counties = manifest.get('counties') or []
    all_official = (bool(counties)
                    and all(c['isOfficialResults'] for c in counties)
                    and bool((manifest.get('statewide') or {})
                             .get('isOfficialResults')))
    with open(log, 'a', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh, lineterminator='\n')
        if new:
            wr.writerow(['run_utc', 'publicElectionId', 'statewide_asOf',
                         'statewide_isOfficialResults',
                         'all_counties_official', 'tabulated',
                         'est_early_left', 'est_provisional_left',
                         'est_ready', 'est_outstanding',
                         'n_counties_resolved', 'n_county_district_pairs'])
        wr.writerow([stamp, manifest.get('publicElectionId'),
                     (manifest.get('statewide') or {}).get('asOf'),
                     (manifest.get('statewide') or {}).get('isOfficialResults'),
                     all_official, tabulated, early_left, prov_left, ready,
                     outstanding, len(counties),
                     manifest.get('n_county_district_pairs')])
    print(f'  appended a row to AZ_progress_log.csv '
          f'(all_counties_official={all_official})')
    return progress


# --------------------------------------------------------------------------
# step 5 -- the undervote / overvote gap
# --------------------------------------------------------------------------

def fetch_overunder(raw_dir, manifest, want_maricopa=True, want_pima=True):
    """Fetch the two county files that DO carry over/undervotes per precinct.

    The Enhanced Voting feed has showOverUnderVotes false for the state and
    all 15 counties, and underVoteCount/overVoteCount null on every ballot
    item and every precinct breakdown -- so no UNDER/OVER rows can be emitted
    under SCHEMA.md rule 2 from the API alone.  That is the one real gap in
    AZ_2026_house_precinct.csv.  These two files close most of it by vote
    share (Maricopa ~61% of the state, Pima ~16%).

    Both are discovered by SCRAPING the results page, never hard-coded:
    Maricopa's asset UUID and filename are timestamped and change on every
    refresh, and Pima's asset is a bare UUID.
    """
    report = {}

    # ---- Maricopa: tab-delimited .txt, Overvotes/Undervotes per mode ----
    if want_maricopa:
        page = 'https://elections.maricopa.gov/results-and-data/election-results.html'
        try:
            html = fetch(page, accept='text/html,*/*').decode('utf-8', 'replace')
            # NOTE: elections.maricopa.gov ROOT and recorder.maricopa.gov are
            # Cloudflare-challenged; this deep results URL is not.
            hits = re.findall(
                r'(/asset/jcr:[0-9a-f-]+/[^"\'>]*ByPrecinct[^"\'>]*\.txt)',
                html, re.I)
            if not hits:
                report['maricopa'] = {'ok': False,
                                      'why': 'no ByPrecinct .txt link on page',
                                      'page': page}
                warn('Maricopa: no ByPrecinct .txt link found on the results page')
            else:
                url = 'https://elections.maricopa.gov' + hits[0]
                blob = fetch(url, accept='text/plain,*/*', referer=page)
                meta = save(raw_dir, 'AZ_maricopa_precinct_export.txt', blob)
                head = blob[:4096].decode('utf-8', 'replace').split('\n')[0]
                cols = head.split('\t')
                has_ou = ('Overvotes' in cols and 'Undervotes' in cols)
                n_house = len(re.findall(rb'\bUS Rep Dist CD-\d+\b', blob))
                ok = has_ou and n_house > 0
                report['maricopa'] = {
                    'ok': ok, 'url': url, 'page': page,
                    'bytes': meta['bytes'], 'sha256': meta['sha256'],
                    'has_overvotes_undervotes': has_ou,
                    'n_us_house_rows': n_house,
                    'saved_as': 'AZ_maricopa_precinct_export.txt',
                    'note': 'tab-delimited; Overvotes/Undervotes plus '
                            'per-mode Overvotes_*/Undervotes_* columns; '
                            'House contests are named "US Rep Dist CD-<n>"',
                }
                print(f'  Maricopa over/under file: {meta["bytes"]:,} bytes, '
                      f'over/undervote cols={has_ou}, House rows={n_house}')
                if not ok:
                    warn('Maricopa file fetched but did not verify '
                         '(over/undervote columns or House rows missing)')
        except Exception as exc:                        # noqa: BLE001
            report['maricopa'] = {'ok': False, 'why': str(exc), 'page': page}
            warn(f'Maricopa over/under fetch failed: {exc}')

    # ---- Pima: CSV mislabeled "Summary Results", actually the precinct export
    if want_pima:
        page = 'https://www.pima.gov/2865/Election-Results'
        try:
            html = fetch(page, accept='text/html,*/*').decode('utf-8', 'replace')
            url = None
            for m in re.finditer(
                    r'<a[^>]+href="([^"]*content\.civicplus\.com/api/assets/[^"]+)"'
                    r'[^>]*>(.*?)</a>', html, re.S | re.I):
                label = re.sub(r'<[^>]+>', '', m.group(2))
                label = re.sub(r'\s+', ' ', label).strip()
                # The 2026 General item is LABELLED "Summary Results (CSV)"
                # but is really the full precinct export.  Match the label,
                # then verify the content.
                if re.search(r'2026\s+General', label, re.I) and \
                        re.search(r'\(CSV\)', label, re.I):
                    url = m.group(1)
                    break
            if not url:
                report['pima'] = {'ok': False,
                                  'why': 'no "2026 General ... (CSV)" asset link',
                                  'page': page}
                warn('Pima: no 2026 General CSV asset link found')
            else:
                blob = fetch(url, accept='text/csv,*/*', referer=page)
                meta = save(raw_dir, 'AZ_pima_precinct_export.csv', blob)
                text = blob.decode('utf-8-sig', 'replace')
                rdr = list(csv.reader(text.splitlines()))
                hdr = rdr[0] if rdr else []
                cands = rdr[2] if len(rdr) > 2 else []
                has_prec = any('PRECINCT NAME' in c.upper() for c in hdr)
                has_house = any(HOUSE_NAME.lower() in c.lower() for c in hdr)
                has_ou = (any('OVER VOTES' in c.upper() for c in cands)
                          and any('UNDER VOTES' in c.upper() for c in cands))
                ok = has_prec and has_house and has_ou
                report['pima'] = {
                    'ok': ok, 'url': url, 'page': page,
                    'bytes': meta['bytes'], 'sha256': meta['sha256'],
                    'has_precinct_name': has_prec,
                    'has_us_house_columns': has_house,
                    'has_over_under_votes': has_ou,
                    'n_rows': len(rdr),
                    'saved_as': 'AZ_pima_precinct_export.csv',
                    'note': 'labelled "Summary Results (CSV)" on the page but '
                            'is the full AZ SoS precinct EXPORT: row 1 contest '
                            'names, row 3 candidates, OVER VOTES / UNDER VOTES '
                            'columns per contest; three unlabelled rows per '
                            'precinct whose mode order is NOT documented',
                }
                print(f'  Pima over/under file: {meta["bytes"]:,} bytes, '
                      f'{len(rdr)} rows, over/undervotes={has_ou}')
                if not ok:
                    warn('Pima file fetched but did not verify')
        except Exception as exc:                        # noqa: BLE001
            report['pima'] = {'ok': False, 'why': str(exc), 'page': page}
            warn(f'Pima over/under fetch failed: {exc}')

    manifest['over_under_sources'] = report
    manifest['over_under_gap'] = (
        'The Enhanced Voting feed publishes NO undervotes/overvotes '
        '(showOverUnderVotes false statewide and in all 15 counties; '
        'underVoteCount/overVoteCount null everywhere), so '
        'AZ_2026_house_precinct.csv carries no UNDER/OVER rows. Maricopa and '
        'Pima are fetched here because they do publish them per precinct. '
        'The certified county canvass PDFs also report them.')
    return report


# --------------------------------------------------------------------------
# step 6 -- county FIPS ground truth
# --------------------------------------------------------------------------

def verify_fips(raw_dir, manifest):
    """Verify the 15 county FIPS against the Census file, not a pattern."""
    cache = os.path.join(raw_dir, 'AZ_census_national_county2020.txt')
    url = ('https://www2.census.gov/geo/docs/reference/codes2020/'
           'national_county2020.txt')
    blob = None
    if os.path.exists(cache):
        with open(cache, 'rb') as fh:
            blob = fh.read()
    if not blob:
        try:
            blob = fetch(url, accept='text/plain,*/*')
            save(raw_dir, 'AZ_census_national_county2020.txt', blob)
        except Exception as exc:                        # noqa: BLE001
            warn(f'could not fetch Census county file ({exc}); '
                 'FIPS not independently verified this run')
            manifest['fips_verified'] = False
            return

    census = {}
    for line in blob.decode('utf-8', 'replace').splitlines()[1:]:
        parts = line.split('|')
        if len(parts) >= 5 and parts[0] == 'AZ':
            census[parts[4].replace(' County', '').strip()] = parts[1] + parts[2]

    ours = {name: fips for _, name, fips in COUNTIES}
    if census != ours:
        only_census = {k: v for k, v in census.items() if ours.get(k) != v}
        only_ours = {k: v for k, v in ours.items() if census.get(k) != v}
        fail(f'county FIPS disagree with the Census file. '
             f'census-side: {only_census} ours-side: {only_ours}')
        manifest['fips_verified'] = False
        return

    # The specific trap, asserted rather than commented.
    if ours.get('La Paz') != '04012':
        fail(f'La Paz FIPS is {ours.get("La Paz")}, expected 04012')
    odd = [f for f in ours.values() if int(f[2:]) % 2 == 1]
    if len(odd) != N_COUNTIES - 1:
        fail(f'expected exactly 14 odd county codes and 1 even (La Paz 04012); '
             f'got {len(odd)} odd of {len(ours)}')
    print(f'  county FIPS verified against Census for all {len(ours)} '
          'counties (La Paz 04012 is EVEN; 14 of 15 are odd)')
    manifest['fips_verified'] = True
    manifest['county_fips'] = ours


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(
        description='Fetch the Arizona 2026 US House precinct feed into _raw/AZ/.')
    ap.add_argument('--raw-dir', default=os.path.join(here, '_raw', 'AZ'),
                    help='raw output directory (default: <script dir>/_raw/AZ)')
    ap.add_argument('--election-date', default=ELECTION_DATE,
                    help='resolve the election by this date (YYYY-MM-DD)')
    ap.add_argument('--no-maricopa', action='store_true',
                    help='skip Maricopa over/undervote .txt (it is ~35 MB)')
    ap.add_argument('--no-pima', action='store_true',
                    help='skip Pima over/undervote CSV')
    ap.add_argument('--no-overunder', action='store_true',
                    help='skip both county over/undervote files')
    ap.add_argument('--new-dir', action='store_true',
                    help='write into a fresh _raw/AZ/<YYYY-MM-DDTHHMMSSZ>/ so '
                         'no earlier snapshot is overwritten')
    args = ap.parse_args()
    if args.new_dir:
        args.raw_dir = os.path.join(here, '_raw', 'AZ', time.strftime(
            '%Y-%m-%dT%H%M%SZ', time.gmtime()))
        os.makedirs(args.raw_dir, exist_ok=False)

    raw_dir = os.path.abspath(args.raw_dir)
    os.makedirs(raw_dir, exist_ok=True)
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    retrieved = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())

    manifest = {
        'script': 'AZ_fetch.py',
        'state': 'AZ',
        'run_utc': stamp,
        'retrieved': retrieved,
        'api_base': API,
        'spa': f'{SPA}/<publicElectionId>',
        'jurisdiction': JURISDICTION,
        'election_date_requested': args.election_date,
        'files': [],
    }

    print(f'AZ_fetch.py  run {stamp}')
    print(f'raw dir: {raw_dir}')

    print('\n[1/6] resolving the election by date')
    eid, _ = resolve_election(raw_dir, args.election_date, manifest)
    if eid is None:
        _finish(raw_dir, manifest, stamp, retrieved)
        return 1

    print('\n[2/6] statewide payload (reconciliation target)')
    _, house, county_district = fetch_statewide(raw_dir, eid, manifest)
    write_published_targets(raw_dir, house, county_district, manifest)

    print(f'\n[3/6] per-county precinct walk ({N_COUNTIES} counties, serial)')
    fetch_counties(raw_dir, eid, manifest)

    print('\n[4/6] ballot progress / stats (A.R.S. 16-551(D)), snapshotted')
    fetch_stats(raw_dir, eid, manifest, stamp)

    print('\n[5/6] undervote / overvote sources')
    if args.no_overunder:
        print('  skipped (--no-overunder)')
        manifest['over_under_sources'] = {'skipped': True}
    else:
        fetch_overunder(raw_dir, manifest,
                        want_maricopa=not args.no_maricopa,
                        want_pima=not args.no_pima)

    print('\n[6/6] county FIPS ground truth')
    verify_fips(raw_dir, manifest)

    return _finish(raw_dir, manifest, stamp, retrieved)


def _finish(raw_dir, manifest, stamp, retrieved):
    manifest['failures'] = FAILURES
    manifest['warnings'] = WARNINGS
    manifest['ok'] = not FAILURES

    with open(os.path.join(raw_dir, 'AZ_fetch_manifest.json'), 'w',
              encoding='utf-8') as fh:
        json.dump(manifest, fh, indent=2)
    snap_dir = os.path.join(raw_dir, 'snapshots')
    os.makedirs(snap_dir, exist_ok=True)
    with open(os.path.join(snap_dir, f'AZ_fetch_manifest_{stamp}.json'), 'w',
              encoding='utf-8') as fh:
        json.dump(manifest, fh, indent=2)
    # AZ_build.py stamps this into the CSV's `retrieved` column, so the build
    # stays deterministic for a given raw snapshot.
    with open(os.path.join(raw_dir, 'AZ_retrieved.txt'), 'w',
              encoding='utf-8') as fh:
        fh.write(retrieved + '\n')

    print(f'\nfiles written: {len(manifest["files"])}')
    print(f'warnings: {len(WARNINGS)}   failures: {len(FAILURES)}')
    if FAILURES:
        print('\nFAILED:')
        for f in FAILURES:
            print('  -', f)
        return 1
    print('\nOK -- now run AZ_build.py against this raw directory.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
