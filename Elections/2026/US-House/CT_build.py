#!/usr/bin/env python3
"""Build CT_2026_house_precinct.csv from the CT SOTS ENR (EMS) Report-tab export.

Usage (from US-House/):

    python3 -I CT_build.py [--raw _raw/CT/<stamp>] [--out CT_2026_house_precinct.csv]

--raw defaults to the snapshot named in _raw/CT/latest.txt (written by
CT_fetch.py).  The snapshot's manifest.json supplies `retrieved` and the data
version; the 2026-11-07/09 pull at the root of _raw/CT has no manifest, so pass
--retrieved for it.

Base: the statewide export (all 169 towns x all 774 polling places x Congressional
1-5), which identifies the polling place by NAME only.  For the groups where
two or more polling places in one town share a name, the per-polling-place
exports are used instead, so each voting district keeps its own number and id.
Polling places whose full source label is identical are summed (schema rule);
in every such case one member is an empty stale unit.

Reconciliation is asserted BEFORE anything is written: district totals and
every candidate line against stateVotes_Electiondata.json, and every town x CD
cell against townVotes_Electiondata.json, all from the same data version.  Any
difference exits non-zero and leaves the existing CSV untouched.

collision_groups() is imported by CT_fetch.py (it decides which polling places
need their own request), so keep this file import-safe.
"""
import argparse, csv, json, os, sys, collections, re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_URL = "https://ctemspublic.tgstg.net/Default.aspx"
HOUSE = "Representative in Congress "
REPORT = "CT_2026_report_pollingplace.csv"


def house_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r["Office Name"].startswith(HOUSE):
                yield r


def resolve_names(RAW):
    """Map each CT ENR polling place id to the place name the Report-tab export prints."""
    lk = json.load(open(os.path.join(RAW, "Lookupdata.json"), encoding="utf-8"))
    tn = lk["townIds"]; pp = lk["pollingplaceIds"]
    pt = {str(p): t for t, ids in lk["townPollingPlaces"].items() for p in ids}
    exp = collections.defaultdict(set)
    for r in house_rows(os.path.join(RAW, REPORT)):
        exp[r["Town Name"]].add(r["Local District"])
    name = {}; leftover_pp = collections.defaultdict(list)
    for pid, tid in pt.items():
        town = tn[tid]; rest = pp[pid][len(town) + 1:]
        c = [n for n in exp[town] if rest.endswith(n) and (len(rest) == len(n) or rest[-len(n) - 1] == "-")]
        if c: name[pid] = max(c, key=len)
        else: leftover_pp[town].append(pid)
    # export names nothing matched, resolved only when it is 1:1 by elimination
    assigned = collections.defaultdict(set)
    for pid, n in name.items(): assigned[tn[pt[pid]]].add(n)
    forced = {}
    for town, pids in leftover_pp.items():
        free = sorted(exp[town] - assigned[town])
        if len(free) == 1 and len(pids) == 1:
            name[pids[0]] = free[0]; forced[pids[0]] = (pp[pids[0]], free[0])
        elif free:
            raise SystemExit(f"cannot resolve {town}: free={free} pps={[pp[p] for p in pids]}")
        else:
            for p in pids:                      # no US House rows at all in the export
                s = pp[p][len(town) + 1:]
                while re.match(r"^\d+-", s): s = s.split("-", 1)[1]
                name[p] = s
    claimed = collections.defaultdict(set)
    for pid, n in name.items(): claimed[tn[pt[pid]]].add(n)
    for town, ns in exp.items():
        miss = ns - claimed[town]
        if miss: raise SystemExit(f"unclaimed export names in {town}: {miss}")
    groups = collections.defaultdict(list)
    for pid, n in name.items(): groups[(tn[pt[pid]], n)].append(pid)
    return lk, pt, pp, tn, name, {k: sorted(v, key=int) for k, v in groups.items()}, forced


def collision_groups(RAW):
    """(town, export name) -> [polling place ids] for names shared within a town."""
    _, pt, _, _, _, groups, _ = resolve_names(RAW)
    return {k: v for k, v in groups.items() if len(v) > 1}, pt


def bulk_counter(RAW):
    c = collections.Counter()
    for r in house_rows(os.path.join(RAW, REPORT)):
        c[(r["Town Name"], r["Local District"], r["Candidate Name"], r["Party Name"])] += int(r["Vote Totals"])
    return c


COUNTY_FIPS = {"Fairfield": "09001", "Hartford": "09003", "Litchfield": "09005",
               "Middlesex": "09007", "New Haven": "09009", "New London": "09011",
               "Tolland": "09013", "Windham": "09015"}
PARTY = {"Democratic Party": "DEM", "Republican Party": "REP", "Independent Party": "IND",
         "Working Families Party": "WFP", "Green Party": "GRN", "Write In": "WRITEIN",
         "Libertarian Party": "LIB", "Conservative Party": "CON"}
COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id", "district",
        "office", "candidate", "party", "party_raw", "votes", "source_url", "retrieved"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw")
    ap.add_argument("--out", default=os.path.join(HERE, "CT_2026_house_precinct.csv"))
    ap.add_argument("--retrieved")
    a = ap.parse_args()
    RAW = a.raw
    if RAW is None:
        root = os.path.join(HERE, "_raw", "CT")
        RAW = os.path.join(root, open(os.path.join(root, "latest.txt")).read().strip())
    man = {}
    if os.path.exists(os.path.join(RAW, "manifest.json")):
        man = json.load(open(os.path.join(RAW, "manifest.json"), encoding="utf-8"))
    RETRIEVED = a.retrieved or man.get("retrieved")
    if not RETRIEVED:
        raise SystemExit("no manifest.json in the snapshot; pass --retrieved")
    print(f"snapshot {RAW}  data version {man.get('version')}  retrieved {RETRIEVED}")

    lk, pp_town, pp_label, town_name, pp_name, groups, forced = resolve_names(RAW)
    state_votes = json.load(open(os.path.join(RAW, "stateVotes_Electiondata.json"), encoding="utf-8"))
    town_votes = json.load(open(os.path.join(RAW, "townVotes_Electiondata.json"), encoding="utf-8"))
    town_county = {r["TownID"]: lk["counties"][r["CountyID"]] for r in lk["countyTowns"]}

    cand_fmt = {}
    for cid, c in lk["candidateIds"].items():
        pn = lk["partyIds"].get(c["P"], {}).get("NM", "")
        rest = " ".join(x for x in [c["FN"], c["MN"]] if x).strip()
        cand_fmt.setdefault((c["NM"], pn), (c["LN"] + ", " + rest).strip().rstrip(","))

    singles = {k: v[0] for k, v in groups.items() if len(v) == 1}
    multis = {k: v for k, v in groups.items() if len(v) > 1}

    acc = collections.Counter()
    def add(ppid, r):
        pn = r["Party Name"]
        key = (r["Candidate Name"], pn)
        if key not in cand_fmt:
            raise SystemExit(f"unmapped candidate {key}")
        if pn not in PARTY:
            raise SystemExit(f"unmapped party {pn!r}")
        acc[(ppid, int(r["Office Name"].rsplit(" ", 1)[1]), cand_fmt[key], PARTY[pn], pn)] += int(r["Vote Totals"])

    n_bulk = n_pp = 0
    for r in house_rows(os.path.join(RAW, REPORT)):
        k = (r["Town Name"], r["Local District"])
        if k in singles:
            add(singles[k], r); n_bulk += 1
        elif k not in multis:
            raise SystemExit(f"unknown polling place in bulk export: {k}")

    bulk = bulk_counter(RAW)
    for k, pids in multis.items():
        gs = collections.Counter()
        for ppid in pids:
            p = os.path.join(RAW, "pollingplace", ppid + ".csv")
            if not os.path.exists(p):
                raise SystemExit(f"missing per-polling-place file {ppid} {pp_label[ppid]}")
            for r in house_rows(p):
                if (r["Town Name"], pp_name[ppid]) != k:
                    raise SystemExit(f"label drift {ppid}")
                add(ppid, r); n_pp += 1
                gs[(r["Town Name"], r["Local District"], r["Candidate Name"], r["Party Name"])] += int(r["Vote Totals"])
        want = collections.Counter({x: v for x, v in bulk.items() if x[0] == k[0] and x[1] == k[1]})
        if +gs != +want:
            raise SystemExit(f"collision group {k} per-polling-place sum != statewide export")

    rows, ids = collections.OrderedDict(), collections.defaultdict(set)
    for (ppid, d, cand, party, praw), v in acc.items():
        c = town_county[pp_town[ppid]]
        lab = pp_label[ppid]
        rows[(c, lab, d, cand, party, praw)] = rows.get((c, lab, d, cand, party, praw), 0) + v
        ids[(c, lab)].add(int(ppid))

    out = [{"state": "CT", "state_fips": "09", "county": c, "county_fips": COUNTY_FIPS[c],
            "precinct": lab, "precinct_id": "+".join(str(i) for i in sorted(ids[(c, lab)])),
            "district": d, "office": "US House", "candidate": cand, "party": p,
            "party_raw": praw, "votes": v, "source_url": SRC_URL, "retrieved": RETRIEVED}
           for (c, lab, d, cand, p, praw), v in rows.items()]

    seen = set()
    for r in out:
        k = (r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"])
        if k in seen: raise SystemExit(f"duplicate row {k}")
        seen.add(k)

    # ---- reconciliation, asserted before writing ----
    OFF = {}
    for e in lk["officeList"]:
        for oid, o in e.items():
            m = re.fullmatch(r"Representative in Congress (\d)", o["NM"])
            if m: OFF[oid] = int(m.group(1))
    if sorted(OFF.values()) != [1, 2, 3, 4, 5]:
        raise SystemExit(f"US House office ids not found as expected: {OFF}")
    pub, pcand = collections.Counter(), {}
    for oid, d in OFF.items():
        for e in state_votes[oid]:
            for cid, v in e.items():
                pub[d] += int(v["V"])
                c = lk["candidateIds"][cid]; pn = lk["partyIds"][c["P"]]["NM"]
                pcand[(d, cand_fmt[(c["NM"], pn)], pn)] = int(v["V"])
    mine, mcand = collections.Counter(), collections.Counter()
    for r in out:
        mine[r["district"]] += r["votes"]
        mcand[(r["district"], r["candidate"], r["party_raw"])] += r["votes"]

    nprec = len({(r["county_fips"], r["precinct"]) for r in out})
    print(f"rows={len(out)}  precincts={nprec}  counties={len({r['county_fips'] for r in out})}  "
          f"districts={len({r['district'] for r in out})}  total_votes={sum(mine.values())}")
    print(f"source rows: bulk={n_bulk}  per-polling-place={n_pp}  (collision groups={len(multis)})")
    print("district    published      csv_sum   diff")
    ok = True
    for d in sorted(pub):
        diff = mine[d] - pub[d]; ok &= diff == 0
        print(f"  CD{d}      {pub[d]:>9}    {mine[d]:>9}  {diff:>5}")
    print(f"  TOTAL    {sum(pub.values()):>9}    {sum(mine.values()):>9}  {sum(mine.values())-sum(pub.values()):>5}")
    bad = [k for k in set(pcand) | set(mcand) if pcand.get(k, 0) != mcand.get(k, 0)]
    print(f"per candidate-line ({len(pcand)} lines):", "all match" if not bad else bad)
    bt = collections.Counter()
    for r in out:
        bt[(pp_town[r["precinct_id"].split("+")[0]], r["district"])] += r["votes"]
    tb = []
    ncell = 0
    for tid, offs in town_votes.items():
        for oid, d in OFF.items():
            if oid in offs:
                ncell += 1
                p = sum(int(v["V"]) for e in offs[oid] for v in e.values())
                if p != bt[(tid, d)]: tb.append((town_name[tid], d, p, bt[(tid, d)]))
    print(f"town x CD cells vs SOTS town JSON ({ncell}):", "all match" if not tb else tb)
    if not ok or bad or tb:
        raise SystemExit("*** RECONCILIATION FAILED -- CSV NOT WRITTEN ***")
    print("ALL 5 CDs RECONCILE EXACTLY")

    out.sort(key=lambda r: (r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"]))
    tmp = a.out + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader(); w.writerows(out)
    os.replace(tmp, a.out)
    covered = {i for k in ids for i in ids[k]}
    print(f"polling places with US House rows: {len(covered)} of {len(pp_label)}")
    tot = collections.Counter()
    for r in out: tot[(r["county_fips"], r["precinct"])] += r["votes"]
    print(f"precincts with all-zero US House votes: {sum(1 for v in tot.values() if v == 0)}")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
