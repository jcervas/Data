#!/usr/bin/env python3
"""Build MO_2026_house_precinct.csv from the Tally ENR (KNOWiNK) exports.

    python3 -I MO_build.py [snapshot_dir] [out_csv]
      defaults: _raw/MO/<the snapshot named in _raw/MO/LATEST>, MO_2026_house_precinct.csv

COVERAGE WARNING -- PARTIAL BY CONSTRUCTION. Missouri has no free statewide
precinct source (the SoS sells its precinct file). This file holds the 28
election authorities that take part in the SoS's Tally ENR pilot, read from
two exports MO_fetch.py saves side by side:

  FullDataFile_mo.json   the statewide pilot (client "mo", "This is a pilot
                         displaying participating counties"), all 8 CDs,
                         precinct Locations for every participating authority.
  FullDataFile_stl.json  St. Louis County's own client ("stl"), CDs 1 and 2.

St. Louis County (29189) is taken from the stl export, every other authority
from the mo export. Measured 2026-11-26: the stl export is IsOfficial=true
(lastUpdated 11/18) while the pilot still carries St. Louis County at its
election-night figures (147,672 / 239,993 = the Nov 7 numbers), so the county's
own certified file is strictly newer. Each row's source_url names its export.

Checks (all hard failures; nothing is written unless every one passes):
  A. absent/null TotalVotes semantics, re-proven every run: in every precinct
     that publishes its own TotalVotes the present choices sum to it exactly
     (zero residual), and every absent/null choice's vote-type split is 0, so
     absent/null == 0. A residual anywhere stops the build.
  B. every choice's TotalVotes == the sum of its vote-type entries.
  C. every authority x choice subtotal in each export == the sum of that
     authority's precinct rows (per ChoiceID).
  D. every contest x choice total in each export == the sum of all its
     precinct rows (the mo pilot is checked including its stale St. Louis
     rows, so the pilot is proven internally exact before any row is dropped).
  E. emitted rows per district x candidate == mo contest total - mo St. Louis
     County subtotal + stl contest total.
  F. (county_fips, precinct, district, candidate, party) is unique.

Pooled units (ABSENTEE, CENTRAL POLL, Federal, Provisional ...) are emitted
under the source's own label with precinct_id as printed; never allocated.

Geography: Tally keys are 5-digit FIPS except "29002" = "Kansas City" (the
Kansas City Board of Elections, the Jackson County part of Kansas City). That
pseudo-key is not a county: county stays "Kansas City" as the state prints
it and county_fips is 29095 (Jackson), per _raw/MO/MO_election_authorities_116.csv.
Their precinct names and ids are disjoint (checked).

The Nov 7 SoS county-by-candidate table (_raw/MO/MO_2026_house_county_by_
candidate_unofficial.csv) is printed as a drift report only: it is election
night, and enr.sos.mo.gov now blocks scripted clients (not worked around).
"""
import collections
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "MO")
STATE_FIPS = "29"
STL_FIPS = "29189"
PSEUDO_FIPS = {"29002": "29095"}      # Kansas City Board of Elections -> Jackson

# Source string -> SCHEMA "Last, First Middle". Explicit, not a parser: suffixes
# ("Paul Berry III", "Emanuel Cleaver, II") and nicknames break any rule. The
# stl export prints the same names upper case; matched case-insensitively.
CANDIDATES = {
    "Paul Berry III": "Berry, Paul III",
    "Wesley Bell": "Bell, Wesley",
    "Tom Schmitz": "Schmitz, Tom",
    "Ann Wagner": "Wagner, Ann",
    "Fred Wellman": "Wellman, Fred",
    "Brandon Coulter Daugherty": "Daugherty, Brandon Coulter",
    "Bob Onder": "Onder, Bob",
    "Bethany E Mann": "Mann, Bethany E",
    "Jim Higgins": "Higgins, Jim",
    "Mark Alford": "Alford, Mark",
    "Jordan Herrera": "Herrera, Jordan",
    "Thomas Holbrook": "Holbrook, Thomas",
    "Rick Brattin": "Brattin, Rick",
    "Emanuel Cleaver, II": "Cleaver, Emanuel II",
    "Randall (Randy) Langkraehr": "Langkraehr, Randall (Randy)",
    "Chris Stigall": "Stigall, Chris",
    "Josh Smead": "Smead, Josh",
    "Andy Maidment": "Maidment, Andy",
    "Eric W. Burlison": "Burlison, Eric W.",
    "Missi Hesketh": "Hesketh, Missi",
    "Kevin Craig": "Craig, Kevin",
    "Jason T. Smith": "Smith, Jason T.",
    "Chris Reichard": "Reichard, Chris",
    "Rebecca Sharpe Lombard": "Lombard, Rebecca Sharpe",
    "Write-in": "Write-in",
}
CAND_UC = {k.upper(): v for k, v in CANDIDATES.items()}
PARTY = {"Republican": "REP", "Democratic": "DEM", "Libertarian": "LIB",
         "Green": "GRN", "Constitution": "CON", "No Party": "WRITEIN"}

COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]


class Failed(Exception):
    pass


def house_contests(d):
    out = {}
    for c in d["ContestData"]:
        n = c["ContestName"].upper().replace(" ", "")
        if "REPRESENTATIVE" in n and n.startswith("U.S."):
            m = re.search(r"DISTRICT(\d+)$", n)
            if not m:
                raise Failed(f"US House contest without a district: {c['ContestName']!r}")
            cd = int(m.group(1))
            if cd in out:
                raise Failed(f"two contests for CD {cd}")
            out[cd] = c
    return out


def tv(ch):
    v = ch.get("TotalVotes")
    return 0 if v is None else int(v)


def check_export(label, contests, log):
    """Checks A-D on one export. Returns nothing; raises Failed."""
    absent = resid_checked = zero_prec = 0
    for cd, c in sorted(contests.items()):
        cont = collections.Counter()
        for cf, L in (c.get("Locations") or {}).items():
            sub = L.get("Locations") or {}
            if not sub:
                raise Failed(f"{label} CD{cd} {cf}: no precinct Locations")
            auth = collections.Counter()
            for pid, P in sub.items():
                chs = P.get("Choices") or []
                present = [ch for ch in chs if ch.get("TotalVotes") is not None]
                for ch in chs:
                    modes = ch.get("Votes") or []
                    msum = sum(int(m.get("Votes") or 0) for m in modes)
                    if ch.get("TotalVotes") is None:
                        absent += 1
                        if msum != 0:
                            raise Failed(f"{label} CD{cd} {cf}/{pid}: absent TotalVotes but "
                                         f"vote-type split sums to {msum} (REDACTED, not zero)")
                    elif modes and msum != tv(ch):
                        raise Failed(f"{label} CD{cd} {cf}/{pid} {ch['Name']}: TotalVotes "
                                     f"{tv(ch)} != vote-type sum {msum}")
                    auth[ch["ChoiceID"]] += tv(ch)
                if P.get("TotalVotes") is not None:
                    resid_checked += 1
                    s = sum(tv(ch) for ch in present)
                    if s != int(P["TotalVotes"]):
                        raise Failed(f"{label} CD{cd} {cf}/{pid}: choices sum {s} != precinct "
                                     f"TotalVotes {P['TotalVotes']} (residual -> absent is NOT zero)")
                elif present and any(tv(ch) for ch in present):
                    raise Failed(f"{label} CD{cd} {cf}/{pid}: no precinct total but votes present")
                else:
                    zero_prec += 1
            want = {ch["ChoiceID"]: tv(ch) for ch in (L.get("Choices") or [])}
            if want != {k: auth.get(k, 0) for k in want} or set(auth) - set(want):
                raise Failed(f"{label} CD{cd} {cf} ({L.get('LocationName')}): authority subtotal "
                             f"{want} != precinct sums {dict(auth)}")
            cont.update(auth)
        want = {ch["ChoiceID"]: tv(ch) for ch in c["Choices"]}
        if want != {k: cont.get(k, 0) for k in want} or set(cont) - set(want):
            raise Failed(f"{label} CD{cd}: contest totals {want} != precinct sums {dict(cont)}")
    log.append(f"  {label}: A absent/null TotalVotes {absent} (all with a zero split); "
               f"{resid_checked} precinct totals with zero residual; {zero_prec} wholly-zero precincts "
               f"-> absent == 0. B/C/D: vote-type sums, authority subtotals and contest totals exact.")


def main():
    if len(sys.argv) > 1:
        snap = sys.argv[1]
    else:
        snap = os.path.join(RAW, open(os.path.join(RAW, "LATEST")).read().strip())
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "MO_2026_house_precinct.csv")
    meta = json.load(open(os.path.join(snap, "_meta.json")))
    retrieved = meta["retrieved"]
    mo = json.load(open(os.path.join(snap, "FullDataFile_mo.json"), encoding="utf-8"))
    stl = json.load(open(os.path.join(snap, "FullDataFile_stl.json"), encoding="utf-8"))
    parties = {}
    for cl in ("mo", "stl"):
        info = json.load(open(os.path.join(snap, f"ElectionInfo_{cl}.json")))["response"]
        for k, v in info["parties"].items():
            if parties.setdefault(k, v["partyName"]) != v["partyName"]:
                raise SystemExit(f"PartyID {k} named differently by mo and stl")
    auth = {}
    with open(os.path.join(RAW, "MO_election_authorities_116.csv"), newline="") as fh:
        for r in csv.DictReader(fh):
            auth[r["enr_jurisdiction"]] = r["county_fips"]
    url_mo = meta["clients"]["mo"]["url"]
    url_stl = meta["clients"]["stl"]["url"]
    print(f"snapshot {snap}")
    for cl in ("mo", "stl"):
        m = meta["clients"][cl]
        print(f"  {cl}: {m['election_id']} IsOfficial={m['IsOfficial_export']} lastUpdated={m['lastUpdated_api']}")

    log, rows = [], []
    try:
        hm, hs = house_contests(mo), house_contests(stl)
        if sorted(hm) != list(range(1, 9)):
            raise Failed(f"mo pilot House contests {sorted(hm)}, expected 1-8")
        if sorted(hs) != [1, 2]:
            raise Failed(f"stl House contests {sorted(hs)}, expected 1-2")
        check_export("mo", hm, log)
        check_export("stl", hs, log)

        expect = collections.Counter()
        for cd, c in hm.items():
            for ch in c["Choices"]:
                expect[(cd, ch["Name"].upper())] += tv(ch)
            s = (c["Locations"].get(STL_FIPS) or {}).get("Choices") or []
            for ch in s:
                expect[(cd, ch["Name"].upper())] -= tv(ch)
        for cd, c in hs.items():
            for ch in c["Choices"]:
                expect[(cd, ch["Name"].upper())] += tv(ch)

        def emit(cd, cf, L, url, label):
            cname = (L.get("LocationName") or "").strip()
            fips = PSEUDO_FIPS.get(cf, cf)
            if not re.fullmatch(r"29\d{3}", fips):
                raise Failed(f"{label} key {cf!r} is not a Missouri FIPS")
            if auth.get(cname) != fips:
                raise Failed(f"{label} authority {cname!r} ({cf}) does not map to {fips} in "
                             f"MO_election_authorities_116.csv (has {auth.get(cname)})")
            for pid, P in L["Locations"].items():
                pname = (P.get("LocationName") or "").strip()
                if not pname:
                    raise Failed(f"{label} {cf}/{pid}: empty precinct name")
                for ch in P.get("Choices") or []:
                    cand = CAND_UC.get(ch["Name"].strip().upper())
                    if cand is None:
                        raise Failed(f"unmapped candidate {ch['Name']!r} (CD{cd}); add it by hand")
                    praw = parties.get(ch.get("PartyID"))
                    if praw not in PARTY:
                        raise Failed(f"unmapped party {praw!r} for {ch['Name']!r}")
                    party = PARTY[praw]
                    if (party == "WRITEIN") != (cand == "Write-in"):
                        raise Failed(f"party/candidate disagreement: {ch['Name']!r} {praw!r}")
                    rows.append({"state": "MO", "state_fips": STATE_FIPS, "county": cname,
                                 "county_fips": fips, "precinct": pname, "precinct_id": str(pid),
                                 "district": cd, "office": "US House", "candidate": cand,
                                 "party": party, "party_raw": praw, "votes": tv(ch),
                                 "source_url": url, "retrieved": retrieved,
                                 "_src": ch["Name"].upper()})

        for cd, c in sorted(hm.items()):
            for cf, L in c["Locations"].items():
                if cf != STL_FIPS:
                    emit(cd, cf, L, url_mo, "mo")
        for cd, c in sorted(hs.items()):
            for cf, L in c["Locations"].items():
                if cf != STL_FIPS:
                    raise Failed(f"stl export carries a non-St. Louis County key {cf}")
                emit(cd, cf, L, url_stl, "stl")

        got = collections.Counter()
        for r in rows:
            got[(r["district"], r["_src"])] += r["votes"]
        if +got != +expect or any(got[k] != expect[k] for k in expect):
            bad = {k: (got.get(k), expect.get(k)) for k in set(got) | set(expect) if got.get(k, 0) != expect.get(k, 0)}
            raise Failed(f"E. district x candidate mismatch: {bad}")
        log.append(f"  E. emitted rows equal mo contest totals - mo St. Louis County + stl contest totals "
                   f"in all {len(expect)} district x candidate cells")
        keys = collections.Counter((r["county_fips"], r["precinct"], r["district"], r["candidate"], r["party"])
                                   for r in rows)
        dup = [k for k, v in keys.items() if v > 1]
        if dup:
            raise Failed(f"F. duplicate keys: {dup[:5]}")
        log.append(f"  F. {len(keys)} unique (county_fips, precinct, district, candidate, party) keys")
    except Failed as e:
        print("\n".join(log))
        sys.exit(f"BUILD REFUSED -- nothing written: {e}")

    print("\n".join(log))
    for cd in range(1, 9):
        s = sum(r["votes"] for r in rows if r["district"] == cd)
        a = sorted({r["county"] for r in rows if r["district"] == cd})
        print(f"  CD{cd}: {s:>8,} votes, {len(a)} authorities: {', '.join(a)}")

    # drift report only (not a gate): Nov 7 SoS election-night county table
    p = os.path.join(RAW, "MO_2026_house_county_by_candidate_unofficial.csv")
    if os.path.exists(p):
        sos = collections.Counter()
        sos_all = collections.Counter()
        names = {r["county"] for r in rows}
        for r in csv.DictReader(open(p, newline="")):
            sos_all[int(r["district"])] += int(r["votes"])
            if r["jurisdiction"] in names:
                sos[(int(r["district"]), r["jurisdiction"])] += int(r["votes"])
        now = collections.Counter()
        for r in rows:
            now[(r["district"], r["county"])] += r["votes"]
        print(f"\n  drift vs Nov 7 SoS election-night table (information only): "
              f"covered authorities {sum(now.values()):,} now vs {sum(sos.values()):,} on Nov 7; "
              f"Nov 7 statewide House total {sum(sos_all.values()):,}")
        complete = [cd for cd in range(1, 9)
                    if {j for (d, j) in sos if d == cd} == {r['county'] for r in rows if r['district'] == cd}
                    and sum(1 for r in csv.DictReader(open(p, newline="")) if int(r['district']) == cd and r['jurisdiction'] not in names) == 0]
        print(f"  districts whose every Nov 7 jurisdiction is in this file: {complete}")

    rows.sort(key=lambda r: (r["county_fips"], r["county"], r["district"], r["precinct_id"], r["candidate"]))
    for r in rows:
        del r["_src"]
    with open(out + ".part", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(out + ".part", out)
    print(f"\nwrote {out}: {len(rows)} rows, "
          f"{len({(r['county_fips'], r['county'], r['precinct']) for r in rows})} precincts, "
          f"{len({r['county'] for r in rows})} authorities, {sum(r['votes'] for r in rows):,} votes")


if __name__ == "__main__":
    main()
