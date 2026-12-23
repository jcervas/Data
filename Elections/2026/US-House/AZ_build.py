#!/usr/bin/env python3
"""AZ_build.py -- build AZ_2026_house_precinct.csv from the _raw/AZ snapshot.

OFFLINE.  Reads only what AZ_fetch.py wrote; makes no network calls, so a
given raw snapshot always produces byte-identical CSVs.

    python3 -I AZ_fetch.py --raw-dir "<BASE>/_raw/AZ"
    python3 -I AZ_build.py --raw-dir "<BASE>/_raw/AZ" --out-dir "<BASE>"

Measurements only.  Nothing is modeled, estimated, allocated or interpolated.

REFUSES TO WRITE unless every check below passes.  The CSVs are assembled in
memory, verified, and only then written; a failed run leaves the previous
files untouched and exits non-zero.

Reconciliation, all three axes, against figures read FROM FILES in _raw/AZ
(never hard-coded in this script):
  *  9 district totals            <- AZ_district_totals_published.csv
  * 30 county x district totals   <- AZ_county_district_totals_published.csv
                                     (or derived from the statewide
                                      ev_Arizona_statewide_bi_CD*.json)
  * 49 candidate x district rows  <- AZ_district_totals_published.csv
  * the bymode sidecar must sum to the main file exactly, per district

County FIPS are verified against the Census file in the snapshot, not a
pattern.  TRAP: La Paz is 04012, an EVEN code -- it was split off from Yuma
County in 1983 and took the next free number.  Any "04001-04027 odd"
assumption silently drops La Paz.  Asserted below.

Source shape (see AZ_fetch.py for the three access traps): the statewide
payload is county-level only, but every one of the 15 counties resolves under
the SAME statewide publicElectionId when queried with its own shortName, and
those payloads carry per-precinct breakdowns with a 5-way mode split.
"""

import argparse
import csv
import glob
import json
import os
import re
import sys
from collections import defaultdict

API = 'https://app.enhancedvoting.com/results/public/api'

# county shortName -> (name as the state prints it, 5-digit FIPS)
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
DISTRICTS_EXPECTED = set(range(1, 10))
N_COUNTY_DISTRICT_PAIRS = 30
N_CANDIDATE_ROWS = 49

# Enhanced Voting party abbreviation -> SCHEMA.md normalized party
PARTY_MAP = {
    'REP': 'REP', 'DEM': 'DEM',
    'LBT': 'LIB', 'LIB': 'LIB',
    'GRN': 'GRN',
    'IND': 'IND',
    'NOL': 'OTH', 'NL': 'OTH',          # No Labels
    'NON': 'OTH', 'NONE': 'OTH',        # NONPARTISAN / Other
}

HEADER = ['state', 'state_fips', 'county', 'county_fips', 'precinct',
          'precinct_id', 'district', 'office', 'candidate', 'party',
          'party_raw', 'votes', 'source_url', 'retrieved']

HOUSE_NAME = 'Representative in Congress'
DIST_RE = re.compile(r'District\s+No\.\s*(\d+)')

FAILURES = []


def fail(msg):
    FAILURES.append(msg)
    print(f'  FAIL  {msg}', file=sys.stderr)


def en(node):
    if isinstance(node, list):
        for item in node:
            if isinstance(item, dict) and item.get('languageId') == 'en':
                return item.get('text') or ''
        if node and isinstance(node[0], dict):
            return node[0].get('text') or ''
        return ''
    return node or ''


def house_district(contest_name):
    if HOUSE_NAME not in contest_name:
        return None
    m = DIST_RE.search(contest_name)
    return int(m.group(1)) if m else None


def load(path):
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def classify(opt):
    """(candidate, party, party_raw) for one ballotOption.

    Every write-in option -- including Arizona's OFFICIAL write-in candidates,
    who carry a real party -- maps to party WRITEIN, because the row is a
    write-in tally and not a ballot line.  No information is lost: party_raw
    keeps the source's party string and the candidate name is intact, so a
    downstream user can re-map on (party == 'WRITEIN' and party_raw != 'NA').
    """
    name = en(opt.get('name')).strip()
    party = opt.get('party') or {}
    abbr = party.get('abbreviation')
    raw = en(party.get('name')).strip()
    write_in = (bool(opt.get('isWriteIn') or opt.get('isQualifiedWriteIn'))
                or 'write-in' in name.lower())
    if write_in:
        norm = 'WRITEIN'
    elif abbr and abbr in PARTY_MAP:
        norm = PARTY_MAP[abbr]
    else:
        norm = 'OTH'
    return name, norm, (raw if raw else 'NA')


# --------------------------------------------------------------------------
# published reconciliation targets -- read from FILES, never hard-coded
# --------------------------------------------------------------------------

def read_published(raw_dir):
    """District totals and candidate totals from AZ_district_totals_published.csv."""
    path = os.path.join(raw_dir, 'AZ_district_totals_published.csv')
    if not os.path.exists(path):
        fail(f'missing {path} -- run AZ_fetch.py first')
        return {}, {}
    totals, cands = {}, {}
    with open(path, encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            dist = int(row['district'])
            totals[dist] = int(row['district_total'])
            cands[(dist, row['candidate'])] = int(row['votes'])
    return totals, cands


def read_published_county_district(raw_dir):
    """County x district totals: the explicit CSV, else the statewide JSONs.

    Both are files written by AZ_fetch.py into the raw snapshot; neither is a
    figure typed into this script.
    """
    path = os.path.join(raw_dir, 'AZ_county_district_totals_published.csv')
    if os.path.exists(path):
        out = {}
        with open(path, encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                out[(int(row['district']), row['county'])] = int(row['votes'])
        return out, 'AZ_county_district_totals_published.csv'

    out = {}
    files = sorted(glob.glob(os.path.join(
        raw_dir, 'ev_Arizona_statewide_bi_CD*.json')))
    if not files:
        fail('no county x district target: neither '
             'AZ_county_district_totals_published.csv nor '
             'ev_Arizona_statewide_bi_CD*.json is in the snapshot')
        return out, None
    for path in files:
        item = (load(path).get('ballotItemWithBreakdown')) or {}
        dist = house_district(en(item.get('name')))
        if dist is None:
            continue
        for br in item.get('breakdownResults') or []:
            loc = br.get('locality') or {}
            nm = en(loc.get('name')).replace(' County', '').strip()
            if nm:
                out[(dist, nm)] = br.get('voteTotal')
    return out, 'ev_Arizona_statewide_bi_CD*.json'


def verify_fips(raw_dir):
    """Verify the 15 FIPS against the Census file in the snapshot."""
    path = os.path.join(raw_dir, 'AZ_census_national_county2020.txt')
    ours = {name: fips for _, name, fips in COUNTIES}

    if not os.path.exists(path):
        fail(f'missing {path} -- county FIPS cannot be verified; '
             'run AZ_fetch.py first')
    else:
        with open(path, encoding='utf-8', errors='replace') as fh:
            census = {}
            for line in fh.read().splitlines()[1:]:
                parts = line.split('|')
                if len(parts) >= 5 and parts[0] == 'AZ':
                    census[parts[4].replace(' County', '').strip()] = \
                        parts[1] + parts[2]
        if census != ours:
            fail(f'county FIPS disagree with the Census file. '
                 f'census: {sorted(census.items())} ours: {sorted(ours.items())}')
        else:
            print(f'  county FIPS verified against Census for all '
                  f'{len(ours)} counties')

    # The specific trap, asserted rather than trusted.
    if ours.get('La Paz') != '04012':
        fail(f'La Paz FIPS is {ours.get("La Paz")}, expected 04012 (EVEN)')
    if int(ours['La Paz'][2:]) % 2 != 0:
        fail('La Paz FIPS must be even (04012); an odd-only assumption '
             'drops the county entirely')
    odd = [f for f in ours.values() if int(f[2:]) % 2 == 1]
    if len(odd) != N_COUNTIES - 1:
        fail(f'expected exactly 14 odd county codes and 1 even (La Paz 04012); '
             f'got {len(odd)} odd of {len(ours)}')
    else:
        print('  La Paz 04012 confirmed EVEN; the other 14 are odd')


def read_retrieved(raw_dir, override=None):
    """The retrieval timestamp stamped into the CSV's `retrieved` column.

    Taken from the snapshot so the build is deterministic: the same raw
    directory always yields the same CSV bytes.
    """
    if override:
        return override
    path = os.path.join(raw_dir, 'AZ_retrieved.txt')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as fh:
            val = fh.read().strip()
        if val:
            return val
    for name, key in (('AZ_fetch_manifest.json', 'retrieved'),
                      ('AZ_reconciliation.json', 'retrieved')):
        path = os.path.join(raw_dir, name)
        if os.path.exists(path):
            val = load(path).get(key)
            if val:
                return val
    fail('no retrieval timestamp in the snapshot (AZ_retrieved.txt, '
         'AZ_fetch_manifest.json or AZ_reconciliation.json) -- '
         'run AZ_fetch.py first')
    return None


# --------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------

def build(raw_dir, eid, retrieved):
    rows, mode_rows, modes = [], [], set()
    county_meta = {}

    for short, cname, cfips in COUNTIES:
        c_data = os.path.join(raw_dir, f'ev_{short}_data.json')
        if not os.path.exists(c_data):
            fail(f'missing {c_data}')
            continue
        data = load(c_data)
        el = data.get('election') or {}
        county_meta[cname] = {
            'shortName': short,
            'asOf': el.get('asOf'),
            'isOfficialResults': el.get('isOfficialResults'),
            'precinctsReporting': el.get('precinctsReporting'),
            'n_precincts_in_roster': len(data.get('precincts') or []),
            'ballotsCast': el.get('ballotsCast'),
            'showOverUnderVotes': el.get('showOverUnderVotes'),
            'districts': [],
        }

        bi_files = sorted(glob.glob(os.path.join(
            raw_dir, f'ev_{short}_bi_CD*.json')))
        if not bi_files:
            fail(f'{short}: no ev_{short}_bi_CD*.json in the snapshot')
            continue

        for path in bi_files:
            item = (load(path).get('ballotItemWithBreakdown')) or {}
            dist = house_district(en(item.get('name')))
            if dist is None:
                fail(f'{os.path.basename(path)}: not a US House contest '
                     f'({en(item.get("name"))!r})')
                continue
            brs = item.get('breakdownResults') or []
            if not brs:
                fail(f'{short} CD{dist}: breakdownResults is empty')
                continue
            # The source_url is reconstructed exactly as AZ_fetch.py requested
            # it, so the CSV still points at the live endpoint.
            bi_url = (f'{API}/elections/{short}/{eid}/data/ballot-item/'
                      f'{item["id"]}')
            county_meta[cname]['districts'].append({
                'district': dist,
                'county_contest_total': item.get('voteTotal'),
                'n_precinct_breakdowns': len(brs),
                'underVoteCount': item.get('underVoteCount'),
                'overVoteCount': item.get('overVoteCount'),
            })

            for br in brs:
                pre = br.get('precinct')
                if not pre:
                    # Never invent a precinct; never silently drop a row.
                    fail(f'{short} CD{dist}: a breakdown has no precinct key')
                    continue
                pname = en(pre.get('name'))          # verbatim, not normalized
                pid = pre.get('id') or 'NA'
                for opt in br.get('ballotOptions') or []:
                    cand, party, praw = classify(opt)
                    votes = opt.get('voteCount')
                    rows.append(['AZ', '04', cname, cfips, pname, pid, dist,
                                 'US House', cand, party, praw,
                                 0 if votes is None else int(votes),
                                 bi_url, retrieved])
                    for grp in opt.get('groupResults') or []:
                        gname = en(grp.get('groupName')).strip()
                        modes.add(gname)
                        gvotes = grp.get('voteCount')
                        mode_rows.append(
                            ['AZ', '04', cname, cfips, pname, pid, dist,
                             'US House', cand, party, praw,
                             0 if gvotes is None else int(gvotes),
                             bi_url, retrieved, gname])

    return rows, mode_rows, sorted(modes), county_meta


def reconcile(rows, mode_rows, pub_totals, pub_cands, pub_cd, cd_source):
    """All three axes.  Returns the report; appends to FAILURES on mismatch."""
    by_d = defaultdict(int)
    by_dc = defaultdict(int)
    by_dcand = defaultdict(int)
    for r in rows:
        by_d[r[6]] += r[11]
        by_dc[(r[6], r[2])] += r[11]
        by_dcand[(r[6], r[8])] += r[11]
    by_mode_d = defaultdict(int)
    for r in mode_rows:
        by_mode_d[r[6]] += r[11]

    # --- axis 1: district totals ---
    if set(by_d) != DISTRICTS_EXPECTED:
        fail(f'districts in rows {sorted(by_d)} != {sorted(DISTRICTS_EXPECTED)}')
    if set(pub_totals) != DISTRICTS_EXPECTED:
        fail(f'published districts {sorted(pub_totals)} != '
             f'{sorted(DISTRICTS_EXPECTED)}')
    print('\n  district  published   precinct-sum  diff    bymode-sum  diff')
    for dist in sorted(DISTRICTS_EXPECTED):
        pub = pub_totals.get(dist)
        got = by_d.get(dist, 0)
        gmd = by_mode_d.get(dist, 0)
        flag = '' if (pub == got and gmd == got) else '   <-- MISMATCH'
        print(f'    CD{dist:<2}  {str(pub):>9}  {got:>13}  {got - (pub or 0):>5}'
              f'  {gmd:>11}  {gmd - got:>5}{flag}')
        if pub != got:
            fail(f'CD{dist}: precinct sum {got} != published {pub}')
        if gmd != got:
            fail(f'CD{dist}: bymode sum {gmd} != main sum {got}')

    # --- axis 2: county x district ---
    if len(pub_cd) != N_COUNTY_DISTRICT_PAIRS:
        fail(f'published county x district pairs {len(pub_cd)} != '
             f'{N_COUNTY_DISTRICT_PAIRS} (source: {cd_source})')
    if len(by_dc) != N_COUNTY_DISTRICT_PAIRS:
        fail(f'county x district pairs in rows {len(by_dc)} != '
             f'{N_COUNTY_DISTRICT_PAIRS}')
    cd_bad = []
    for key, pub in sorted(pub_cd.items()):
        got = by_dc.get(key)
        if got != pub:
            cd_bad.append({'district': key[0], 'county': key[1],
                           'published': pub, 'precinct_sum': got})
            fail(f'CD{key[0]} {key[1]}: precinct sum {got} != published {pub}')
    print(f'  county x district pairs: {len(pub_cd)} checked '
          f'(source {cd_source}), {len(cd_bad)} mismatched')

    # --- axis 3: candidate x district ---
    if len(pub_cands) != N_CANDIDATE_ROWS:
        fail(f'published candidate x district rows {len(pub_cands)} != '
             f'{N_CANDIDATE_ROWS}')
    cand_bad = []
    for key, pub in sorted(pub_cands.items()):
        got = by_dcand.get(key)
        if got != pub:
            cand_bad.append({'district': key[0], 'candidate': key[1],
                             'published': pub, 'precinct_sum': got})
            fail(f'CD{key[0]} {key[1]!r}: precinct sum {got} != published {pub}')
    print(f'  candidate x district pairs: {len(pub_cands)} checked, '
          f'{len(cand_bad)} mismatched')

    # unexpected county x district pairs present in rows but not published
    extra = sorted(set(by_dc) - set(pub_cd))
    if extra:
        fail(f'county x district pairs in rows but not published: {extra}')

    return {
        'district_totals_published': {str(k): v for k, v in sorted(pub_totals.items())},
        'district_totals_from_precinct_rows': {str(k): v for k, v in sorted(by_d.items())},
        'district_totals_from_bymode_rows': {str(k): v for k, v in sorted(by_mode_d.items())},
        'county_district_source': cd_source,
        'n_county_district_pairs_checked': len(pub_cd),
        'county_district_mismatches': cd_bad,
        'n_candidate_pairs_checked': len(pub_cands),
        'candidate_mismatches': cand_bad,
    }


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(
        description='Build AZ_2026_house_precinct.csv from the _raw/AZ snapshot.')
    ap.add_argument('--raw-dir', default=os.path.join(here, '_raw', 'AZ'))
    ap.add_argument('--out-dir', default=here)
    ap.add_argument('--election-id', default=None,
                    help='publicElectionId for the source_url column '
                         '(default: read from AZ_fetch_manifest.json)')
    ap.add_argument('--retrieved', default=None,
                    help='override the retrieved timestamp')
    # Positional fallback so the original "AZ_build.py BASE RAWDIR" call works.
    ap.add_argument('legacy', nargs='*', help=argparse.SUPPRESS)
    ap.add_argument('--latest', action='store_true',
                    help='read the newest dated pull under _raw/AZ '
                         '(AZ_fetch.py --new-dir)')
    args = ap.parse_args()
    if args.latest:
        base = os.path.join(here, '_raw', 'AZ')
        ds = sorted(d for d in os.listdir(base)
                    if re.match(r'^\d{4}-\d{2}-\d{2}', d) and os.path.exists(
                        os.path.join(base, d, 'AZ_fetch_manifest.json')))
        if not ds:
            sys.exit('--latest: no dated pull under _raw/AZ')
        args.raw_dir = os.path.join(base, ds[-1])

    out_dir, raw_dir = args.out_dir, args.raw_dir
    if len(args.legacy) == 2:
        out_dir, raw_dir = args.legacy
    out_dir, raw_dir = os.path.abspath(out_dir), os.path.abspath(raw_dir)

    print(f'AZ_build.py  raw={raw_dir}')

    eid = args.election_id
    if not eid:
        man = os.path.join(raw_dir, 'AZ_fetch_manifest.json')
        if os.path.exists(man):
            eid = load(man).get('publicElectionId')
    if not eid:
        eid = '110326GeneralElection'
        print(f'  WARN  no manifest; assuming publicElectionId {eid} '
              'for the source_url column')
    print(f'  publicElectionId = {eid}')

    retrieved = read_retrieved(raw_dir, args.retrieved)
    print(f'  retrieved = {retrieved}')

    print('\n[1/4] county FIPS')
    verify_fips(raw_dir)

    print('\n[2/4] published reconciliation targets')
    pub_totals, pub_cands = read_published(raw_dir)
    pub_cd, cd_source = read_published_county_district(raw_dir)
    print(f'  {len(pub_totals)} district totals, {len(pub_cands)} candidate '
          f'rows, {len(pub_cd)} county x district rows')

    print('\n[3/4] building from the snapshot')
    rows, mode_rows, modes, county_meta = build(raw_dir, eid, retrieved)
    n_prec = len({(r[3], r[4]) for r in rows})
    print(f'  {len(rows)} rows, {len(mode_rows)} bymode rows, '
          f'{n_prec} precincts, {len(county_meta)} counties')
    print(f'  modes: {modes}')
    if len(county_meta) != N_COUNTIES:
        fail(f'{len(county_meta)} counties built, expected {N_COUNTIES}')
    if not rows:
        fail('no rows built')

    print('\n[4/4] reconciling')
    report = reconcile(rows, mode_rows, pub_totals, pub_cands, pub_cd,
                       cd_source)

    # ---- refuse to write unless everything passed ----
    if FAILURES:
        print(f'\nREFUSING TO WRITE -- {len(FAILURES)} check(s) failed:',
              file=sys.stderr)
        for msg in FAILURES:
            print('  -', msg, file=sys.stderr)
        print('Existing CSVs left untouched.', file=sys.stderr)
        return 1

    main_csv = os.path.join(out_dir, 'AZ_2026_house_precinct.csv')
    with open(main_csv, 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh, lineterminator='\n')
        wr.writerow(HEADER)
        wr.writerows(rows)

    mode_csv = os.path.join(out_dir, 'AZ_2026_house_precinct_bymode.csv')
    with open(mode_csv, 'w', newline='', encoding='utf-8') as fh:
        wr = csv.writer(fh, lineterminator='\n')
        wr.writerow(HEADER + ['mode'])
        wr.writerows(mode_rows)

    report.update({
        'script': 'AZ_build.py',
        'retrieved': retrieved,
        'publicElectionId': eid,
        'n_rows_main': len(rows),
        'n_rows_bymode': len(mode_rows),
        'distinct_precincts': n_prec,
        'modes_seen': modes,
        'total_votes': sum(r[11] for r in rows),
        'county_meta': county_meta,
        'reconciles': True,
    })
    with open(os.path.join(raw_dir, 'AZ_reconciliation.json'), 'w',
              encoding='utf-8') as fh:
        json.dump(report, fh, indent=2)

    print(f'\nwrote {main_csv}')
    print(f'wrote {mode_csv}')
    print(f'total votes {report["total_votes"]:,}')
    print('RECONCILES: True')
    return 0


if __name__ == '__main__':
    sys.exit(main())
