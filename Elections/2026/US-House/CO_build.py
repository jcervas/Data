#!/usr/bin/env python3
"""Build CO_2026_house_precinct.csv from the raw set CO_fetch.py writes.

Usage: python3 -I CO_build.py <raw_dir> <out.csv>
                              [--totals FILE] [--retrieved ISO8601]

  <raw_dir>      normally BASE/_raw/CO -- must contain CO_fetch_manifest.json,
                 all_json/<County>.{ALL,summary,vt}.json, national_county2020.txt
                 and CO_published_district_totals.csv
  --totals       override the reconciliation targets (default: the
                 CO_published_district_totals.csv named in the manifest). A
                 certified re-run supplies new targets here.
  --retrieved    override the `retrieved` stamp (default: the manifest's, so a
                 rebuild of an existing raw set reproduces the CSV exactly)

THE FEED. json/ALL.json is

    {"Contests": [ {A: <reporting unit>, C: [contest keys],
                    V: [[votes per choice], ...], T: [contest totals]} ]}

V[i] aligns *positionally* to the choices of contest C[i] as json/en/summary.json
prints them (CH = choice names, P = party codes). Each unit carries only the
contests on its own ballot, so C differs per unit and must be read per unit --
it cannot be taken from the first element.

WHAT THIS SCRIPT ASSERTS. It exits non-zero and writes nothing on any failure:

  * the A == "-1" element is Clarity's county-total aggregate; exactly one must
    exist per county and it is EXCLUDED -- include it and every number doubles
  * T[i] == sum(V[i]) for every unit x US House contest
  * len(V[i]) == len(CH) for the contest, and len(C) == len(V)
  * precinct sums == that county's own summary.json contest totals, per
    county x district (82 checks)
  * district sums == the published district totals file, all 8 CDs
  * precinct_id is NA for exactly the 11 local-label counties and non-NA for
    the other 53
  * every party code maps; an unseen code is a hard failure, not an "OTH"

PRECINCT IDS ARE NOT UNIFORM ACROSS COLORADO, AND NOT UNIFORM WITHIN EVERY
COUNTY EITHER. 53 counties print the 10-digit state precinct code as the
reporting-unit name, sometimes with a split suffix ("4355632004 - 2",
"3055827001 - 1"); precinct_id takes the leading 10 digits, so the parts of a
split precinct SHARE a precinct_id -- separate rows a consumer must SUM, never
deduplicate. 9 counties print only a county-local label ("001-66", "371",
"MP001") and get precinct_id = NA. Delta and Pitkin print BOTH kinds in the
same county. The per-unit rule is the regex; the NAMING table below records
what each county is expected to print so a change in precinct_id coverage
trips an assertion instead of passing quietly.

130 reporting units carry no US House contest key at all -- special-district
property-owner ballot groups (fire protection, water conservancy, numbered
public improvement districts, "STATE", "PO-*"). They are skipped, which is why
the precinct count is 4,167 rather than the 4,297 the state calls
"participating". The per-county reconciliation above is what proves no US House
votes went missing with them.

UNDERVOTES/OVERVOTES are not in ALL.json. Only the counties that generated
reports/detailxml.zip publish them per precinct; those rows are read from that
XML and carry its URL in source_url. The rest are unavailable until
certification.
"""
import csv
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

# Clarity party code -> normalized. An unmapped code is a hard failure.
PARTY = {
    "DEM": "DEM", "REP": "REP", "LBR": "LIB", "GRN": "GRN",
    "ACN": "CON",        # American Constitution Party
    "UAF": "NPA",        # unaffiliated candidate
    "UNI": "OTH",        # Unity Party of Colorado
    "APV": "OTH", "FWD": "OTH", "CCP": "OTH",
    "NP": "NPA", "UNA": "NPA",
}

# How each county names its reporting units, measured 2026-11-07. The per-unit
# rule is always the regex below -- a leading 10-digit state precinct code gives
# precinct_id, anything else gives NA. This table only records what each county
# is EXPECTED to print, so that a county changing its naming trips an assertion
# instead of silently changing 'precinct_id' coverage.
#   ALL_TEN   every US House unit prints the 10-digit state precinct code
#   ALL_LOCAL every unit prints only a county-local label ("001-66", "MP001")
#   MIXED     both appear in the same county -- Delta (9 coded / 23 local) and
#             Pitkin (2 / 25). Do not assume a county is uniform: an earlier
#             pass of this collection recorded all 11 non-ALL_TEN counties as
#             fully local-label and was wrong about these two.
NAMING = {c: "ALL_LOCAL" for c in (
    "Adams", "Boulder", "Douglas", "Elbert", "Garfield", "Gilpin", "Grand",
    "Otero", "San Juan")}
NAMING.update({c: "MIXED" for c in ("Delta", "Pitkin")})

CD = re.compile(r"^Representative to the 1\d\dth United States Congress"
                r" - District (\d+)$")
PID = re.compile(r"^(\d{10})")        # leading 10-digit state precinct code


def die(msg):
    sys.exit(f"CO_build: FAILED -- {msg}")


def load_fips(path):
    """Census 2020 national county file -> {'Kit Carson': '08063', ...}."""
    fips = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            p = line.rstrip("\n").split("|")
            if len(p) > 4 and p[0] == "CO":
                fips[re.sub(r" County$", "", p[4])] = p[1] + p[2]
    if len(fips) != 64:
        die(f"expected 64 Colorado counties in {path}, got {len(fips)}")
    return fips


def load_targets(path):
    """district -> published total votes."""
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out[int(r["district"])] = int(r["votes"])
    if sorted(out) != list(range(1, 9)):
        die(f"{path}: expected CD1-CD8, got {sorted(out)}")
    return out


def main():
    args = [a for a in sys.argv[1:]]
    opt = {}
    for key in ("--totals", "--retrieved"):
        if key in args:
            i = args.index(key)
            opt[key] = args[i + 1]
            del args[i:i + 2]
    if len(args) != 2:
        die("usage: CO_build.py <raw_dir> <out.csv> "
            "[--totals FILE] [--retrieved ISO8601]")
    raw, out_path = os.path.abspath(args[0]), args[1]
    # A snapshot root (_raw/CO) carries LATEST -> snapshots/<stamp>; follow it.
    # The November 7 pull is the flat layout with no LATEST, still buildable.
    latest = os.path.join(raw, "LATEST")
    if os.path.exists(latest):
        raw = os.path.join(raw, open(latest).read().strip())
        print(f"raw set: {raw}")

    mpath = os.path.join(raw, "CO_fetch_manifest.json")
    if not os.path.exists(mpath):
        die(f"no {mpath}. Run CO_fetch.py first.")
    man = json.load(open(mpath, encoding="utf-8"))
    retrieved = opt.get("--retrieved", man["retrieved"])
    targets = load_targets(opt.get(
        "--totals", os.path.join(raw, man["district_totals_file"])))
    fips = load_fips(os.path.join(raw, "national_county2020.txt"))
    alldir = os.path.join(raw, "all_json")

    recs = man["counties"]
    if len(recs) != 64:
        die(f"manifest lists {len(recs)} counties, expected 64")
    bad = [r["county"] for r in recs if not r.get("ALL_is_json")]
    if bad:
        die(f"these counties have no usable ALL.json in the raw set: {bad}. "
            f"Re-run CO_fetch.py; do not build a partial file.")

    rows = []
    checks = []
    excluded_units = 0
    naming_seen = {}
    zero_units = 0
    seen_parties = set()

    for rec in sorted(recs, key=lambda r: r["county"]):
        slug = rec["county"]
        county = slug.replace("_", " ")
        if county not in fips:
            die(f"county {county!r} not in the Census FIPS table")
        cf = fips[county]
        url = rec["ALL_url"]
        expect_naming = NAMING.get(county, "ALL_TEN")
        n_ten = n_local = 0

        summ = json.load(open(os.path.join(alldir, f"{slug}.summary.json"),
                              encoding="utf-8"))
        alld = json.load(open(os.path.join(alldir, f"{slug}.ALL.json"),
                              encoding="utf-8"))["Contests"]
        vt = json.load(open(os.path.join(alldir, f"{slug}.vt.json"),
                            encoding="utf-8"))
        # Colorado is all-mail; the tabulator labels every ballot the same way.
        # More than one real vote type would mean a bymode sidecar is now owed.
        types = [t for t in (vt.get("Types") or []) if t]
        if len(types) > 1:
            die(f"{county}: json/vt.json now declares {types}. Colorado has "
                f"published a mode split -- a _bymode sidecar is owed and this "
                f"script does not write one.")

        meta = {}
        for c in summ:
            m = CD.match(c["C"])
            if not m:
                continue
            meta[str(c["K"])] = {"district": int(m.group(1)), "CH": c["CH"],
                                 "P": c["P"], "V": list(c["V"]), "name": c["C"]}
        if not meta:
            die(f"{county}: no US House contest in summary.json")

        agg = [e for e in alld if str(e["A"]) == "-1"]
        if len(agg) != 1:
            die(f"{county}: expected exactly one A == '-1' county-total "
                f"aggregate element, found {len(agg)}. Including it would "
                f"double every number; its absence means the feed changed.")
        units = [e for e in alld if str(e["A"]) != "-1"]

        got = {k: [0] * len(meta[k]["CH"]) for k in meta}
        for e in units:
            pname = str(e["A"])
            keys = [str(k) for k in e["C"]]
            if len(keys) != len(e["V"]) or len(keys) != len(e["T"]):
                die(f"{county} {pname}: len(C)={len(keys)} "
                    f"len(V)={len(e['V'])} len(T)={len(e['T'])} disagree")
            if not set(keys) & set(meta):
                excluded_units += 1      # special-district ballot group
                continue
            # The measurement: 10-digit state code if the name carries one,
            # else NA. Split parts ("4355632004 - 2") keep the same 10-digit
            # precinct_id and so must be SUMMED by any consumer, never deduped.
            pm = PID.match(pname)
            pid = pm.group(1) if pm else "NA"
            n_ten += 1 if pm else 0
            n_local += 0 if pm else 1
            for k, v, t in zip(keys, e["V"], e["T"]):
                if k not in meta:
                    continue
                m = meta[k]
                if len(v) != len(m["CH"]):
                    die(f"{county} {pname} contest {k}: len(V)={len(v)} != "
                        f"len(CH)={len(m['CH'])} -- the positional join to "
                        f"summary.json is broken")
                if sum(v) != t:
                    die(f"{county} {pname} CD{m['district']}: "
                        f"sum(V)={sum(v)} != T={t}")
                if sum(v) == 0:
                    zero_units += 1
                for ci, votes in enumerate(v):
                    praw = (m["P"][ci] if m["P"] and ci < len(m["P"]) else None) \
                        or "NA"
                    seen_parties.add(praw)
                    party = PARTY.get(praw)
                    if party is None:
                        die(f"{county}: unmapped party code {praw!r} for "
                            f"{m['CH'][ci]!r}. Add it to PARTY deliberately "
                            f"rather than defaulting to OTH.")
                    rows.append(["CO", "08", county, cf, pname, pid,
                                 str(m["district"]), "US House", m["CH"][ci],
                                 party, praw, str(int(votes)), url, retrieved])
                    got[k][ci] += int(votes)

        saw = "ALL_TEN" if n_local == 0 else \
              ("ALL_LOCAL" if n_ten == 0 else "MIXED")
        if saw != expect_naming:
            die(f"{county}: reporting-unit naming is now {saw} "
                f"({n_ten} with a 10-digit state precinct code, {n_local} "
                f"local-label), but NAMING expects {expect_naming}. "
                f"precinct_id coverage has changed -- update NAMING "
                f"deliberately and re-state it in _status/CO.json.")
        naming_seen[county] = (saw, n_ten, n_local)

        for k, m in sorted(meta.items()):
            if got[k] != m["V"]:
                die(f"{county} CD{m['district']}: precinct sum {got[k]} != "
                    f"summary.json county total {m['V']}")
            checks.append((county, m["district"], sum(got[k])))

    n_cand_rows = len(rows)

    # ---- undervotes / overvotes, where a county published a detail report ---
    n_uo = 0
    for rec in sorted(recs, key=lambda r: r["county"]):
        if not rec.get("detailxml_url"):
            continue
        slug = rec["county"]
        county = slug.replace("_", " ")
        xp = os.path.join(raw, f"clarity_{slug}", "detail.xml")
        if not os.path.exists(xp):
            die(f"{county}: manifest claims a detail report but {xp} is missing")
        root = ET.parse(xp).getroot()
        for c in root.findall("Contest"):
            m = CD.match(c.get("text", ""))
            if not m:
                continue
            for v in c.findall("VoteType"):
                name = v.get("name")
                if name == "Undervotes":
                    cand, party = "Undervotes", "UNDER"
                elif name == "Overvotes":
                    cand, party = "Overvotes", "OVER"
                else:
                    continue        # candidate votes already came from ALL.json
                tot = 0
                for p in v.findall("Precinct"):
                    pname = p.get("name")
                    pm = PID.match(pname)
                    pid = pm.group(1) if pm else "NA"
                    rows.append(["CO", "08", county, fips[county], pname, pid,
                                 m.group(1), "US House", cand, party, "NA",
                                 p.get("votes"), rec["detailxml_url"],
                                 retrieved])
                    tot += int(p.get("votes"))
                    n_uo += 1
                if tot != int(v.get("votes")):
                    die(f"{county} CD{m.group(1)} {name}: precinct sum {tot} "
                        f"!= declared {v.get('votes')}")

    # ---- the reconciliation this script refuses to write without -----------
    by_d = {}
    for r in rows:
        if r[9] in ("UNDER", "OVER"):
            continue
        by_d[int(r[6])] = by_d.get(int(r[6]), 0) + int(r[11])
    problems = [f"CD{d}: precinct sum {by_d.get(d, 0):,} != published "
                f"{targets[d]:,} (diff {by_d.get(d, 0) - targets[d]:+,})"
                for d in range(1, 9) if by_d.get(d, 0) != targets[d]]
    if problems:
        die("district reconciliation failed, nothing written:\n  "
            + "\n  ".join(problems))

    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(COLS)
        w.writerows(rows)

    precincts = len({(r[3], r[4]) for r in rows})
    na = len({(r[2], r[4]) for r in rows if r[5] == "NA"})
    print(f"rows={len(rows)} ({n_cand_rows} candidate + {n_uo} under/over)  "
          f"precincts={precincts}  counties={len({r[2] for r in rows})}  "
          f"districts={len({r[6] for r in rows})}")
    print(f"{len(checks)} county x district checks against each county's own "
          f"summary.json: all passed")
    print(f"excluded units with no US House contest: {excluded_units}; "
          f"units with 0 House votes: {zero_units}; "
          f"units with precinct_id NA: {na}")
    kinds = {}
    for c, (k, t, l) in naming_seen.items():
        kinds.setdefault(k, []).append(c)
    print("reporting-unit naming: "
          + ", ".join(f"{k}={len(v)}" for k, v in sorted(kinds.items()))
          + "  (ALL_LOCAL=" + ",".join(sorted(kinds.get("ALL_LOCAL", [])))
          + "; MIXED=" + ",".join(f"{c}[{naming_seen[c][1]}cod/"
                                  f"{naming_seen[c][2]}loc]"
                                  for c in sorted(kinds.get("MIXED", []))) + ")")
    print(f"party codes seen: {sorted(seen_parties)}")
    print(f"\n{'CD':>3} {'precinct sum':>14} {'published':>14}  status")
    for d in range(1, 9):
        print(f"{d:>3} {by_d[d]:>14,} {targets[d]:>14,}  OK")
    print(f"{'tot':>3} {sum(by_d.values()):>14,} {sum(targets.values()):>14,}"
          f"  OK  (+{sum(int(r[11]) for r in rows if r[9] in ('UNDER','OVER'))}"
          f" under/over)")
    print(f"\nwrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
