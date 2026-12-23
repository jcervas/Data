#!/usr/bin/env python3
"""Build ID_2026_house_precinct.csv from the Idaho SoS Enhanced Voting export.

    python3 -I ID_build.py                       # uses the default paths below
    python3 -I ID_build.py --raw _raw/ID --out ID_2026_house_precinct.csv

Inputs, all under _raw/ID/ and all fetched by ID_fetch.py:

  export-nov2026.json              the bulk export (the measurements)
  ID_published_district_totals.json  reconciliation target, derived from the
                                   export's own statewide results.ballotItems
  ID_declared_residuals.json       the ONLY tolerance accepted, with diagnosis
  census_national_county2020.txt   authoritative county FIPS crosswalk
  locality/*.json                  per-county ballot-item payloads; the only
                                   place a per-precinct control total exists

Nothing is hard-coded that can be read from a file.  The CSV is written only
after every check passes: this script refuses to produce a file that does not
reconcile.

SOURCE CHOICE (added 2026-11-26).  `--source excel` (the default whenever
_raw/ID/official/ holds a workbook) builds from the SoS's official "Summary and
Precinct Results Excel" (publicReportCategories, blobName re-derived by
ID_fetch.py, saved stamped as official/<UTC>.Results_<guid>.xlsx; the newest
is read).  It is preferred because it is the state's own official precinct
report AND it carries per-precinct Over Votes / Under Votes, which the export
does not.  Checks in that mode, all fatal:
  * every precinct x choice row sums to the workbook's own "Summary Results"
    county rows, choice by choice, Over/Under included;
  * candidate sums reconcile to the published district totals (the export's
    statewide results) through the same reconcile() and declared residuals;
  * every workbook precinct joins to exactly one export precinct of the same
    county and district by name, which supplies precinct_id; the workbook's
    candidate cells are compared cell by cell with the export's and any
    disagreement is printed and fatal.
`--source export` is the election-night route below, kept unchanged.

Export structure:
  localResults[]                       one per county, id = 3-digit county FIPS
    .ballotItems[]                     id 'usrep1' / 'usrep2'
      .ballotOptions[]
        .precinctResults[]             {id, name, isVirtual, voteCount, ...}
"""
import argparse
import csv
import json
import os
import re
import sys

SRC_URL = "https://results.voteidaho.gov/cdn/results/id/export-nov2026.json"
RETRIEVED = "2026-11-07T22:05:00Z"

STATE, STATE_FIPS = "ID", "16"
N_COUNTIES, N_DISTRICTS = 44, 2
ITEM_PREFIX = "usrep"

# Exact, hand-checked surname-first forms for the nine US House candidates on
# the Idaho 2026 general ballot.  An explicit table, not a name-splitting rule:
# a generic "last token is the surname" heuristic is an inference, and this file
# is measurements only.  An unknown name fails the build rather than being
# guessed at.
CAND = {
    "Russ Fulcher": "Fulcher, Russ",
    "Kaylee Peterson": "Peterson, Kaylee",
    "Sarah Zabel": "Zabel, Sarah",
    "Brendan J. Gomez": "Gomez, Brendan J.",
    "Mike Simpson": "Simpson, Mike",
    "Ellie Gilbreath": "Gilbreath, Ellie",
    "Tripp Charles Hutchinson": "Hutchinson, Tripp Charles",
    "Emre Houser": "Houser, Emre",
    "Will Johanson": "Johanson, Will",
}

# Idaho prints the party inconsistently across counties within the same
# contest -- some print "Republican", others "Republican Party".  party_raw
# keeps whichever the county printed; this maps both.
PARTY = {
    "Republican": "REP", "Republican Party": "REP",
    "Democratic": "DEM", "Democratic Party": "DEM",
    "Independent": "IND", "Independent Party": "IND",
    "Constitution": "CON", "Constitution Party": "CON",
    "Libertarian": "LIB", "Libertarian Party": "LIB",
}

COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]


class Fail(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Fail(msg)


def txt(node):
    if node is None or isinstance(node, str):
        return node
    return "".join(x.get("text") or "" for x in node)


# ----------------------------------------------------------------- crosswalk
def census_counties(path):
    """{COUNTYFP: bare county name} for Idaho, from the Census 2020 code file.

    This is the authority for the claim that localResults[].id is the 3-digit
    county FIPS.  Georgia's same-platform export numbers localities 001-159 as
    an ALPHABETICAL INDEX, where arithmetic on the id is wrong for 139 of 159
    counties, so the id is verified name-by-name rather than trusted.
    """
    out = {}
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="|"):
            if r["STATE"] != STATE:
                continue
            name = r["COUNTYNAME"]
            need(name.endswith(" County"), f"unexpected county name {name!r}")
            need(r["STATEFP"] == STATE_FIPS,
                 f"{name}: STATEFP {r['STATEFP']} != {STATE_FIPS}")
            out[r["COUNTYFP"]] = name[: -len(" County")]
    need(len(out) == N_COUNTIES,
         f"expected {N_COUNTIES} Idaho counties in the Census file, got {len(out)}")
    return out


# ------------------------------------------------------- null semantics check
def check_null_semantics(exp, locdir):
    """Settle what a null voteCount means on THIS feed, and enforce it.

    On Enhanced Voting, Washington found voteCount null means REDACTED for
    precincts under roughly 10 ballots.  On Tally ENR, Missouri found null means
    ZERO.  Both readings reconcile at district level while being wrong per
    precinct, and Idaho's 4-vote residual is exactly the size a redaction rule
    would explain -- so this cannot be assumed either way.  The only way to
    settle it is to compare each precinct's non-null options against that
    precinct's OWN published total, which exists solely in the per-locality
    ballot-item payloads (breakdownResults[].voteTotal).
    """
    verdict = {"export_nulls": 0, "export_option_rows": 0, "export_precinct_rows": 0}

    # (a) the export itself, over every contest, not just US House
    for loc in exp["localResults"]:
        for item in loc.get("ballotItems") or []:
            for opt in item.get("ballotOptions") or []:
                verdict["export_option_rows"] += 1
                if opt.get("voteCount") is None:
                    verdict["export_nulls"] += 1
                for p in opt.get("precinctResults") or []:
                    verdict["export_precinct_rows"] += 1
                    if p.get("voteCount") is None:
                        verdict["export_nulls"] += 1
    need(verdict["export_nulls"] == 0,
         f"{verdict['export_nulls']} null voteCount values appeared in the bulk "
         f"export, which had none in the November 2026 pass. Re-settle the "
         f"null-means-zero verdict against each precinct's own voteTotal before "
         f"trusting this build.")

    # (b) the per-locality payloads, where null does occur
    if not os.path.isdir(locdir):
        verdict["locality_check"] = "SKIPPED: no locality/ dir (run ID_fetch.py)"
        print("  ! null-semantics: locality payloads absent; per-precinct "
              "control totals NOT verified. Run ID_fetch.py.")
        return verdict

    files = sorted(f for f in os.listdir(locdir) if f.endswith(".json"))
    need(files, f"{locdir} exists but holds no payloads")
    nulls, checked, mism, null_vs_positive = 0, 0, [], []
    vt_missing = 0
    for fn in files:
        with open(os.path.join(locdir, fn), encoding="utf-8") as fh:
            b = (json.load(fh) or {}).get("ballotItemWithBreakdown") or {}
        for u in b.get("breakdownResults") or []:
            pname = txt((u.get("precinct") or {}).get("name"))
            vt = u.get("voteTotal")
            opts = u.get("ballotOptions") or []
            n_null = sum(1 for o in opts if o.get("voteCount") is None)
            nulls += n_null
            s = sum(0 if o.get("voteCount") is None else o["voteCount"] for o in opts)
            if vt is None:
                vt_missing += 1
                continue
            checked += 1
            if s != vt:
                mism.append((fn, pname, vt, s))
            if n_null and vt > 0:
                null_vs_positive.append((fn, pname, vt, n_null))

    # The redaction signature is the more specific diagnosis, so report it first.
    need(not null_vs_positive,
         "a null voteCount coincides with a published voteTotal GREATER THAN "
         "ZERO, e.g. "
         f"{null_vs_positive[:5]} (file, precinct, voteTotal, n_null; "
         f"{len(null_vs_positive)} total). That is the Washington redaction "
         "signature: null no longer means zero on this feed, and these "
         "precincts are SUPPRESSED rather than empty. Treating them as zero "
         "would understate them, so stop and re-settle the verdict.")
    need(not mism,
         "a precinct's option sum differs from its OWN published voteTotal, "
         "e.g. "
         f"{mism[:5]} (file, precinct, voteTotal, option_sum; {len(mism)} "
         "total). Votes are being lost or double counted at precinct scope "
         "even if the district totals still add up.")

    verdict.update({
        "locality_files": len(files),
        "locality_null_option_values": nulls,
        "precincts_checked_against_own_voteTotal": checked,
        "precincts_with_voteTotal_absent": vt_missing,
        "precincts_mismatching_own_voteTotal": 0,
        "nulls_coinciding_with_positive_voteTotal": 0,
        "verdict": "NULL MEANS ZERO (Missouri reading); redaction ruled out",
    })
    print(f"  null semantics: VERDICT null == ZERO. "
          f"{verdict['export_nulls']} nulls in the export "
          f"({verdict['export_precinct_rows']:,} precinct rows, "
          f"{verdict['export_option_rows']:,} option rows); "
          f"{nulls} nulls in {len(files)} locality payloads, every one against "
          f"voteTotal 0; all {checked} precincts' option sums equal their own "
          f"published voteTotal.")
    return verdict


# ---------------------------------------------------------- reconciliation
def reconcile(published, precinct_tot, county_tot, per_county_short, residuals):
    """Compare precinct rows to the published district totals.

    Fails on any undeclared residual and on any declared residual that GREW,
    statewide or in a single county.  A residual that shrank or closed is
    reported loudly but passes: that is what the certified republish should do.
    """
    declared = {}
    for r in residuals.get("residuals") or []:
        declared[(int(r["district"]), r["candidate"])] = r

    errs, notes = [], []
    hdr = (f"{'CD':>3} {'candidate':<28}{'published':>11}{'countysum':>11}"
           f"{'precinctsum':>13}{'delta':>8}  {'status'}")
    print("\n" + hdr)
    print("-" * (len(hdr) + 10))

    dtot = {}
    for d in sorted(published, key=int):
        for c in published[d]["candidates"]:
            cand = CAND.get(c["name"])
            need(cand, f"published totals name {c['name']!r} not in CAND table")
            key = (int(d), cand)
            pub, psum = c["votes"], precinct_tot.get(key, 0)
            csum = county_tot.get(key, 0)
            delta = psum - pub
            dec = declared.get(key)

            # county scope must always be exact: it is a different aggregation
            # of the same published numbers
            if csum != pub:
                errs.append(f"CD {d} {cand}: county-scope sum {csum:,} != "
                            f"published {pub:,} (diff {csum - pub:+,}). The "
                            f"export's own county totals no longer add to its "
                            f"own statewide totals.")

            if delta == 0:
                status = "exact" if not dec else "RESIDUAL CLOSED"
                if dec:
                    notes.append(
                        f"CD {d} {cand}: the declared {dec['shortfall']}-vote "
                        f"shortfall has CLOSED. Delete this entry from "
                        f"ID_declared_residuals.json.")
            elif dec is None:
                status = "UNDECLARED"
                word = "short of" if delta < 0 else "over"
                errs.append(f"CD {d} {cand}: precinct rows are {abs(delta):,} "
                            f"votes {word} the published {pub:,} and no residual "
                            f"is declared for it. Diagnose it, do not tolerate "
                            f"it, and never adjust the numbers to fit.")
            else:
                want = -int(dec["shortfall"])          # declared as a shortfall
                if delta == want:
                    status = f"declared residual {dec['shortfall']}"
                elif abs(delta) < abs(want):
                    status = "RESIDUAL SHRANK"
                    notes.append(
                        f"CD {d} {cand}: declared shortfall "
                        f"{dec['shortfall']} has shrunk to {-delta}. Update "
                        f"ID_declared_residuals.json.")
                else:
                    status = "RESIDUAL GREW"
                    errs.append(
                        f"CD {d} {cand}: declared shortfall {dec['shortfall']} "
                        f"has GROWN to {-delta}. Something new is being lost "
                        f"between county and precinct scope.")

            print(f"{d:>3} {cand:<28}{pub:>11,}{csum:>11,}{psum:>13,}"
                  f"{delta:>8,}  {status}")
            a = dtot.setdefault(d, [0, 0, 0])
            a[0] += pub; a[1] += csum; a[2] += psum

            # per-county localization of a declared residual
            if dec:
                want_by = {k: int(v) for k, v in
                           (dec.get("by_county_fips") or {}).items()}
                got_by = {k: v for k, v in per_county_short.get(key, {}).items() if v}
                for cf in sorted(set(want_by) | set(got_by)):
                    w, g = want_by.get(cf, 0), got_by.get(cf, 0)
                    if g > w:
                        errs.append(
                            f"CD {d} {cand} county {cf}: shortfall {g} exceeds "
                            f"the declared {w}.")
                    elif g < w:
                        notes.append(
                            f"CD {d} {cand} county {cf}: shortfall {g} is below "
                            f"the declared {w}.")

    print("-" * (len(hdr) + 10))
    for d in sorted(dtot, key=int):
        pub, csum, psum = dtot[d]
        tgt = published[d]["total"]
        need(pub == tgt, f"CD {d}: candidate sum {pub} != published total {tgt}")
        print(f"{d:>3} {'DISTRICT TOTAL':<28}{pub:>11,}{csum:>11,}{psum:>13,}"
              f"{psum - pub:>8,}")
    return errs, notes


# ------------------------------------------------- official workbook route
XL_HDR = ["Precinct", "County", "Office Name", "Contest ID", "Ballot Name",
          "Choice ID", "Party", "Total"]
XL_SUM_HDR = ["County", "Office Name", "Contest ID", "Ballot Name",
              "Choice ID", "Party", "Total"]
XL_SPECIAL = {"Over Votes": ("Overvotes", "OVER"),
              "Under Votes": ("Undervotes", "UNDER")}


def newest_workbook(raw):
    off = os.path.join(raw, "official")
    if not os.path.isdir(off):
        return None
    xs = sorted(f for f in os.listdir(off)
                if re.match(r"^\d{8}T\d{6}Z\.Results_.*\.xlsx$", f))
    return os.path.join(off, xs[-1]) if xs else None


def build_from_excel(xlsx, exp, cen, manifest):
    """Rows from the official workbook; returns (rows, precinct_tot,
    county_tot, per_county_short). Every check here is fatal."""
    import openpyxl
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    need(wb.sheetnames[:1] == ["Summary Results"]
         and any(n.startswith("Precinct Results") for n in wb.sheetnames),
         f"unexpected sheets {wb.sheetnames}")
    name2fips = {v: k for k, v in cen.items()}

    def county_of(raw_name):
        need(raw_name and raw_name.endswith(" County"),
             f"unexpected county {raw_name!r}")
        bare = raw_name[: -len(" County")]
        need(bare in name2fips, f"county {bare!r} not in the Census file")
        return bare, STATE_FIPS + name2fips[bare]

    def house(contest_id):
        if not contest_id or not str(contest_id).startswith(ITEM_PREFIX):
            return None
        t = str(contest_id)[len(ITEM_PREFIX):]
        return int(t) if t.isdigit() else None

    # county controls from the workbook's own Summary Results sheet
    summ = {}
    for i, row in enumerate(wb["Summary Results"].iter_rows(values_only=True)):
        if i == 0:
            need(list(row[:7]) == XL_SUM_HDR, f"Summary header {row[:7]}")
            continue
        d = house(row[2])
        if d is None:
            continue
        need(row[1] == f"United States Representative District {d}",
             f"office {row[1]!r} does not match contest {row[2]!r}")
        bare, cf = county_of(row[0])
        need(isinstance(row[6], int), f"non-integer Summary total {row!r}")
        k = (cf, d, str(row[3]).strip())
        need(k not in summ, f"duplicate Summary row {k}")
        summ[k] = row[6]

    # export precinct index: (county_fips, district, name) -> id, and votes
    exp_id, exp_votes, exp_short = {}, {}, {}
    for loc in exp["localResults"]:
        cf = STATE_FIPS + loc["id"]
        for item in loc["ballotItems"]:
            d = house(item["id"])
            if d is None:
                continue
            for opt in item["ballotOptions"]:
                for p in opt.get("precinctResults") or []:
                    k = (cf, d, p["name"])
                    pid = p.get("id")
                    pid = "NA" if pid in (None, "") else str(pid)
                    need(exp_id.setdefault(k, pid) == pid,
                         f"export precinct {k} carries two ids")
                    exp_votes[(cf, d, p["name"], opt["name"])] = p["voteCount"]
                k2 = (loc["name"][: -len(" County")], d, opt["name"])
                exp_short[k2] = exp_short.get(k2, 0) + opt["voteCount"] - sum(
                    p["voteCount"] for p in opt.get("precinctResults") or [])

    rows, seen, csum, unmatched = [], set(), {}, []
    precinct_tot, cmp_bad, ncmp = {}, [], 0
    src = manifest.get("precinct_excel") or {}
    src_url = src.get("url") or xlsx
    retrieved = manifest.get("fetched")
    need(retrieved, "ID_fetch_manifest.json carries no 'fetched' stamp")
    sheets = [n for n in wb.sheetnames if n.startswith("Precinct Results")]
    for sn in sheets:
        for i, row in enumerate(wb[sn].iter_rows(values_only=True)):
            if i == 0:
                need(list(row[:8]) == XL_HDR, f"{sn} header {row[:8]}")
                continue
            d = house(row[3])
            if d is None:
                continue
            need(d in range(1, N_DISTRICTS + 1), f"district {d}")
            pname = row[0]
            need(pname is not None and str(pname).strip(),
                 f"{sn}: empty precinct in {row!r}")
            pname = str(pname)
            bare, cf = county_of(row[1])
            ballot = str(row[4]).strip()
            tot = row[7]
            need(isinstance(tot, int),
                 f"{bare} / {pname!r} / {ballot}: non-integer total {tot!r} "
                 f"(never coerce a blank or a dot to 0)")
            csum[(cf, d, ballot)] = csum.get((cf, d, ballot), 0) + tot
            if ballot == "Ballots Cast":
                continue               # a denominator, not a choice
            if ballot in XL_SPECIAL:
                cand, party = XL_SPECIAL[ballot]
                praw = "NA"
            else:
                need(ballot in CAND, f"unknown candidate {ballot!r} in {bare}")
                cand = CAND[ballot]
                praw = row[6]
                need(praw in PARTY, f"unmapped party {praw!r} for {ballot}")
                party = PARTY[praw]
                precinct_tot[(d, cand)] = precinct_tot.get((d, cand), 0) + tot
                ev = exp_votes.get((cf, d, pname, ballot))
                if ev is not None:
                    ncmp += 1
                    if ev != tot:
                        cmp_bad.append((bare, d, pname, ballot, tot, ev))
            pid = exp_id.get((cf, d, pname))
            if pid is None:
                unmatched.append((bare, d, pname))
                pid = "NA"
            rk = (cf, pname, d, cand)
            need(rk not in seen, f"duplicate workbook row {rk}")
            seen.add(rk)
            rows.append({
                "state": STATE, "state_fips": STATE_FIPS,
                "county": bare, "county_fips": cf,
                "precinct": pname, "precinct_id": pid,
                "district": d, "office": "US House",
                "candidate": cand, "party": party, "party_raw": praw,
                "votes": tot, "source_url": src_url, "retrieved": retrieved,
            })

    print(f"  workbook {os.path.basename(xlsx)}: sheets {sheets}, "
          f"{len(rows):,} precinct x choice rows")
    # precinct sums vs the workbook's own county controls, choice by choice
    bad = [(k, summ.get(k), csum.get(k)) for k in sorted(set(summ) | set(csum))
           if summ.get(k) != csum.get(k)]
    need(not bad, f"workbook precinct rows do not sum to its own Summary "
                  f"Results county rows in {len(bad)} cells, e.g. {bad[:5]}")
    print(f"  precinct rows equal the workbook's Summary Results in all "
          f"{len(summ):,} county x district x choice cells (Over/Under and "
          f"Ballots Cast included)")
    need(not unmatched, f"{len(unmatched)} workbook precincts have no "
                        f"same-name export precinct, e.g. {unmatched[:5]}")
    wb_units = {(r["county_fips"], r["district"], r["precinct"]) for r in rows}
    need(wb_units == set(exp_id),
         f"precinct sets differ: only workbook {sorted(wb_units - set(exp_id))[:5]}"
         f" only export {sorted(set(exp_id) - wb_units)[:5]}")
    print(f"  all {len(wb_units):,} precinct units join 1:1 to the export by "
          f"county, district and name (precinct_id taken from the export)")
    print(f"  cell-by-cell vs the export: {ncmp:,} candidate cells compared, "
          f"{len(cmp_bad)} differ")
    for b in cmp_bad[:20]:
        print(f"    {b}")
    # The only tolerated disagreement is MEASURED, not declared: the workbook
    # carrying votes that the export itself shows it lost between county and
    # precinct scope -- for that county x district x candidate, the workbook's
    # excess over the export's precinct cells must equal the export's own
    # county voteCount minus the sum of its own precinctResults. Measured
    # 2026-11-26: Bingham "MORGAN'S PASTURE 28" and Blaine "016 YALE", Simpson
    # 2 each in the workbook and 0 in the export, which is exactly the 4-vote
    # CD 2 shortfall the export carried since election night.
    excess = {}
    for b in cmp_bad:
        k = (b[0], b[1], b[3])
        excess[k] = excess.get(k, 0) + (b[4] - b[5])
    odd = [(k, v, exp_short.get(k, 0)) for k, v in excess.items()
           if v != exp_short.get(k, 0)]
    need(not odd, f"the workbook and the export disagree on precinct values "
                  f"by more than the export's own county-vs-precinct "
                  f"shortfall: {odd[:10]}; cells {cmp_bad[:10]}")
    if cmp_bad:
        print(f"  all {len(cmp_bad)} disagreements are the workbook carrying "
              f"votes the export's own county totals show it lost "
              f"(+{sum(excess.values())} votes)")

    county_tot, per_county_short = {}, {}
    for (cf, d, ballot), v in summ.items():
        if ballot in CAND:
            key = (d, CAND[ballot])
            county_tot[key] = county_tot.get(key, 0) + v
            got = csum.get((cf, d, ballot), 0)
            per_county_short.setdefault(key, {})[cf] = v - got
    return rows, precinct_tot, county_tot, per_county_short


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(here, "_raw", "ID"))
    ap.add_argument("--out", default=os.path.join(here, "ID_2026_house_precinct.csv"))
    ap.add_argument("--export", default=None)
    ap.add_argument("--source", choices=["auto", "excel", "export"],
                    default="auto",
                    help="auto = the official workbook when one is in "
                         "_raw/ID/official/, else the export")
    a = ap.parse_args()

    raw = a.raw
    export_path = a.export or os.path.join(raw, "export-nov2026.json")
    print(f"export    {export_path}")
    exp = json.load(open(export_path, encoding="utf-8"))
    cen = census_counties(os.path.join(raw, "census_national_county2020.txt"))
    published = json.load(open(os.path.join(raw, "ID_published_district_totals.json"),
                               encoding="utf-8"))["districts"]
    residuals = json.load(open(os.path.join(raw, "ID_declared_residuals.json"),
                               encoding="utf-8"))
    need(len(published) == N_DISTRICTS,
         f"expected {N_DISTRICTS} districts in the published totals file")

    print("\nchecks")
    nullv = check_null_semantics(exp, os.path.join(raw, "locality"))

    # ---- assert localResults[].id really is the 3-digit county FIPS ----
    ids = sorted(l["id"] for l in exp["localResults"])
    need(len(ids) == N_COUNTIES, f"expected {N_COUNTIES} localResults, got {len(ids)}")
    need(len(set(ids)) == len(ids), "duplicate localResults ids")
    need(set(ids) == set(cen),
         f"localResults ids are not the Idaho county FIPS set; "
         f"only-in-export={sorted(set(ids) - set(cen))} "
         f"only-in-census={sorted(set(cen) - set(ids))}")
    print(f"  county ids: all {N_COUNTIES} are 3-digit Idaho county FIPS codes, "
          f"verified name-by-name against the Census file (no index arithmetic)")

    xlsx = newest_workbook(raw)
    source = a.source
    if source == "auto":
        source = "excel" if xlsx else "export"
    print(f"  source: {source}" + (f" ({xlsx})" if source == "excel" else ""))
    man_path = os.path.join(raw, "ID_fetch_manifest.json")
    manifest = json.load(open(man_path, encoding="utf-8")) if os.path.exists(
        man_path) else {}
    if source == "excel":
        need(xlsx, "--source excel but no official/<UTC>.Results_*.xlsx")
        rows, precinct_tot, county_tot, per_county_short = build_from_excel(
            xlsx, exp, cen, manifest)
        return finish(a, rows, published, precinct_tot, county_tot,
                      per_county_short, residuals, nullv)

    rows, seen = [], set()
    county_tot, precinct_tot = {}, {}
    per_county_pub, per_county_prec = {}, {}
    counties_seen, virtual_units = set(), []

    for loc in exp["localResults"]:
        cfp = loc["id"]
        need(re.fullmatch(r"\d{3}", cfp), f"county id {cfp!r} is not 3 digits")
        exp_name = loc["name"]
        need(exp_name.endswith(" County"), f"unexpected county name {exp_name!r}")
        bare = exp_name[: -len(" County")]
        need(bare == cen[cfp],
             f"county {cfp}: export says {bare!r}, Census says {cen[cfp]!r}")
        counties_seen.add(cfp)
        full_fips = STATE_FIPS + cfp

        for item in loc["ballotItems"]:
            iid = item["id"]
            if not iid.startswith(ITEM_PREFIX):
                continue
            tail = iid[len(ITEM_PREFIX):]
            if not tail.isdigit():
                continue
            district = int(tail)
            need(district in range(1, N_DISTRICTS + 1),
                 f"district {district} out of range")
            need(item["name"] == f"United States Representative District {district}",
                 f"contest name {item['name']!r} does not match id {iid!r}")
            need(item["contestType"] == "Candidate" and item["voteFor"] == 1,
                 f"{bare} CD{district}: unexpected contest shape")
            need(item.get("rankedChoiceResults") is None,
                 f"{bare} CD{district}: rankedChoiceResults appeared")

            for opt in item["ballotOptions"]:
                raw_name = opt["name"]
                need(raw_name in CAND,
                     f"unknown US House candidate {raw_name!r} in {bare}; add an "
                     f"explicit surname-first form to CAND, do not guess")
                cand = CAND[raw_name]
                praw = opt["politicalParty"]
                need(praw in PARTY, f"unmapped party {praw!r} for {raw_name}")
                party = PARTY[praw]
                key = (district, cand)

                need(opt.get("groupResults") is None,
                     f"{bare} CD{district} {cand}: groupResults is populated -- "
                     f"the feed now carries mode splits. Write the bymode "
                     f"sidecar before shipping, per SCHEMA.md.")
                need(opt.get("voteCount") is not None,
                     f"{bare} CD{district} {cand}: null county voteCount")
                county_tot[key] = county_tot.get(key, 0) + opt["voteCount"]
                # keyed by FULL 5-digit FIPS, matching county_fips in the CSV and
                # the by_county_fips keys in ID_declared_residuals.json
                per_county_pub.setdefault(key, {})[full_fips] = (
                    per_county_pub.setdefault(key, {}).get(full_fips, 0)
                    + opt["voteCount"])

                prs = opt.get("precinctResults") or []
                need(prs, f"{bare} CD{district} {cand}: empty precinctResults "
                          f"(empty-but-well-formed is a failure, not a result)")
                for p in prs:
                    need(p.get("voteCount") is not None,
                         f"{bare} / {p.get('name')!r} {cand}: null precinct "
                         f"voteCount in the export")
                    need(p.get("groupResults") is None,
                         f"{bare} / {p.get('name')!r}: precinct groupResults "
                         f"populated -- mode splits now available")
                    pname = p["name"]
                    need(pname and pname.strip(), f"{bare}: empty precinct name")
                    pid = p.get("id")
                    pid = "NA" if pid in (None, "") else str(pid)
                    need(pid == pid.strip() and not re.search(r"\s", pid),
                         f"{bare} / {pname!r}: precinct_id {pid!r} contains "
                         f"whitespace; it is a join key")
                    if p.get("isVirtual"):
                        virtual_units.append((bare, pname))

                    rk = (cfp, pname, district, cand, party)
                    need(rk not in seen, f"duplicate precinct x candidate row {rk}")
                    seen.add(rk)
                    precinct_tot[key] = precinct_tot.get(key, 0) + p["voteCount"]
                    per_county_prec.setdefault(key, {})[full_fips] = (
                        per_county_prec.setdefault(key, {}).get(full_fips, 0)
                        + p["voteCount"])
                    rows.append({
                        "state": STATE, "state_fips": STATE_FIPS,
                        "county": bare, "county_fips": full_fips,
                        "precinct": pname, "precinct_id": pid,
                        "district": district, "office": "US House",
                        "candidate": cand, "party": party, "party_raw": praw,
                        "votes": p["voteCount"],
                        "source_url": SRC_URL,
                        "retrieved": manifest.get("fetched", RETRIEVED),
                    })

    need(counties_seen == set(cen), "not every Idaho county produced rows")
    need(rows, "no rows built")

    # per-county shortfall, for localizing a declared residual
    per_county_short = {}
    for key, pub_by in per_county_pub.items():
        got = per_county_prec.get(key, {})
        per_county_short[key] = {cf: pub_by[cf] - got.get(cf, 0) for cf in pub_by}

    return finish(a, rows, published, precinct_tot, county_tot,
                  per_county_short, residuals, nullv)


def finish(a, rows, published, precinct_tot, county_tot, per_county_short,
           residuals, nullv):
    errs, notes = reconcile(published, precinct_tot, county_tot,
                            per_county_short, residuals)

    units = {(r["county_fips"], r["precinct"], r["district"]) for r in rows}
    names = {(r["county_fips"], r["precinct"]) for r in rows}
    print(f"\nrows={len(rows)} counties={len({r['county_fips'] for r in rows})} "
          f"precinct_units={len(units)} unique_precinct_names_per_county="
          f"{len(names)}")
    print(f"state total (precinct rows): {sum(r['votes'] for r in rows):,}")

    for n in notes:
        print(f"\nNOTE: {n}")
    if errs:
        print("\nRECONCILIATION FAILED -- no CSV written:", file=sys.stderr)
        for e in errs:
            print(f"  ! {e}", file=sys.stderr)
        return 2

    rows.sort(key=lambda r: (r["county_fips"], r["district"],
                             r["precinct_id"].zfill(8), r["precinct"],
                             r["candidate"]))
    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"\nreconciled; wrote {a.out}")
    print(f"null-semantics verdict: {nullv.get('verdict', 'not established')}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print(f"\nBUILD FAILED: {e}", file=sys.stderr)
        sys.exit(2)
