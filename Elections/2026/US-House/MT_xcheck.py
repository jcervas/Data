#!/usr/bin/env python3
"""Cross-check the per-county xlsx exports against the JSON service rows."""
import collections, glob, json, os, sys
import openpyxl
raw = sys.argv[1]
api = collections.defaultdict(dict)
for rid in ('450000000004067', '450000000004068'):
    for r in json.load(open(os.path.join(raw, f'GetMapData_PREC_{rid}.json')))['d']:
        api[(r['CountyName'], str(r['PrecinctName']).strip())][r['calcCandidate']] = int(r['calcCandidateVotes'])
tot_c = tot_p = tot_cells = mism = 0
for path in sorted(glob.glob(os.path.join(raw, '*_Results.xlsx'))):
    b = os.path.basename(path)
    if b in ('Statewide_Results.xlsx', 'Legislative_Results.xlsx'):
        continue
    cname = b[:-len('_Results.xlsx')].replace('_', ' ')
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets = [s for s in wb.sheetnames if s[:5] in ('04067', '04068')]
    if not sheets:
        print(f'  {cname}: NO US REP SHEET'); wb.close(); continue
    tot_c += 1
    for sn in sheets:
        rows = [list(r) for r in wb[sn].iter_rows(values_only=True)]
        cands = [c.split('\n')[0] for c in rows[6][2:] if c]
        for r in rows[7:]:
            if r[1] is None: continue
            p = str(r[1]).strip()
            if p.upper() == 'TOTALS':
                for j, c in enumerate(cands):
                    s = sum(api[k].get(c, 0) for k in api if k[0] == cname and c in api[k])
                    if s != (r[2+j] or 0):
                        print(f'  {cname} TOTALS {c}: xlsx {r[2+j]} vs api-sum {s}'); mism += 1
                continue
            tot_p += 1
            got = api.get((cname, p))
            if got is None:
                print(f'  {cname}: xlsx precinct {p!r} not in API'); mism += 1; continue
            for j, c in enumerate(cands):
                tot_cells += 1
                if got.get(c) != (r[2+j] or 0):
                    print(f'  {cname} {p!r} {c}: xlsx {r[2+j]} vs api {got.get(c)}'); mism += 1
    wb.close()
print(f'counties={tot_c} xlsx_precinct_rows={tot_p} cells={tot_cells} mismatches={mism}')
