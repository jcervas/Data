#!/usr/bin/env python3
"""Build NH_2026_house_precinct.csv from the NH SoS 2026 general election XLSX files.

Usage:  python3 -I NH_build.py [RAW_DIR] [OUT_CSV]
        defaults: ./_raw/NH  and  ./NH_2026_house_precinct.csv
Inputs come from NH_fetch.py; run that first (it documents the Akamai header
requirement that makes the download possible at all).

WHAT THIS SCRIPT REFUSES TO DO
------------------------------
Nothing is written unless every assertion below holds.  The CSV is built in
memory, checked, and only then moved into place atomically.  A failed
reconciliation leaves the previous good CSV untouched.

  1. RECONCILIATION.  Each workbook carries its own TOTALS row.  Every one of
     the 7 candidate lines (CD1: Shaheen, DiLorenzo, Write-Ins; CD2:
     Goodlander, Williams, Mahrou, Write-Ins) is summed from the town rows and
     compared to that row, read from the raw file -- never against a number
     hard-coded here.  Amended returns will move these; that is the point.
  2. CROSSWALK, DERIVED NOT BAKED.  The town-to-county map is computed from
     the state's own ten per-county Governor workbooks for this same election.
     Governor is statewide, so the ten files partition every reporting unit
     exactly once, in the identical spellings the CD files use.  Asserted:
     320 towns, each appearing in exactly one county file, and bijective with
     the 320 reporting units across the two CD files -- no fuzzy matching, no
     gazetteer, no name normalization.  This is a better method than any
     external crosswalk precisely because the state drew both lists.
  3. COUNTY FIPS, ASSERTED NOT INFERRED.  The ten codes are checked against
     _raw/NH/census_national_county2020.txt rather than inferred from
     alphabetical order (33001 Belknap ... 33019 Sullivan).

CONVENTIONS WORTH NOT "FIXING"
------------------------------
  * `precinct` is kept EXACTLY as the source prints it, per SCHEMA.md's
    provenance rule: "Manchester Ward 3", NOT "Manchester, Ward 3".  The
    names are already unique within their county, so nothing is gained by
    rewriting them and the link back to the published workbook is lost.
  * ONE unit carries a trailing space in the source -- "Thompson & Meserve's "
    (Coos County; the source truncates "Thompson & Meserve's Purchase").  It
    is DELIBERATELY PRESERVED.  validate.py warns about whitespace in
    `precinct` and tells the reader to trim before joining; that warning is
    expected and correct.  Do not edit the data to silence it.  (Whitespace in
    `precinct_id` is a hard error there, rightly -- that one is a join key.
    NH publishes no precinct codes, so precinct_id is "NA" on every row.)
  * 18 reporting units total 0 votes and are KEPT as published rows: the
    unincorporated Coos County grants, purchases and locations (At.& Gil. Ac.
    Gt., Bean's Grant, Bean's Purchase, Chandlers Purchase, Crawford's
    Purchase, Cutt's Grant, Dix's Grant, Erving's Location, Hadley's Purchase,
    Kilkenny, Low & Burbanks Grant, Martin's Location, Odell, Sargent's
    Purchase, Second College Grant, Success, Thompson & Meserve's) plus
    Livermore in Grafton.  These are real places with no population, not parse
    failures.  Dropping them would silently shrink the state's own precinct
    universe.

GEOGRAPHY: town / city ward.  That IS New Hampshire's reporting unit -- the
state does not report below the town, and the larger cities are reported as
wards.  There is no finer layer pending.

MODES: the contest workbooks give one all-modes total per town, so there is no
_bymode sidecar.  No undervote/overvote columns are published either; for
reference 2026-ge-ballots-cast.xlsx put statewide ballots cast at 641,203
against 633,671 US House votes on the 2026-11-07 pull (1.17% blank).
"""
import csv
import os
import sys

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "_raw", "NH")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
    HERE, "NH_2026_house_precinct.csv")

RETRIEVED = "2026-11-07T21:50:00Z"
BASE = ("https://www.sos.nh.gov/sites/g/files/ehbemt561/files/media/"
        "media_document/")

# Expected, and ASSERTED against the Census file below -- not trusted as typed.
COUNTY_FIPS = {
    "Belknap": "33001", "Carroll": "33003", "Cheshire": "33005",
    "Coos": "33007", "Grafton": "33009", "Hillsborough": "33011",
    "Merrimack": "33013", "Rockingham": "33015", "Strafford": "33017",
    "Sullivan": "33019",
}

# Source prints the party as a lowercase suffix on the column header, e.g.
# "Stefany Shaheen, d".  party_raw keeps that letter verbatim.
CAND = {
    "Stefany Shaheen":    ("Shaheen, Stefany",    "DEM", "d"),
    "Anthony DiLorenzo":  ("DiLorenzo, Anthony",  "REP", "r"),
    "Maggie Goodlander":  ("Goodlander, Maggie",  "DEM", "d"),
    "Lily Tang Williams": ("Williams, Lily Tang", "REP", "r"),
    "Robbie Mahrou":      ("Mahrou, Robbie",      "IND", "i"),
}

N_TOWNS = 320            # statewide reporting units (towns + city wards)
N_CAND_LINES = 7         # 3 in CD1 + 4 in CD2, Write-Ins included

COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]


class Failed(Exception):
    """Raised for any violated invariant; nothing is written."""


def rows_of(path, sheet=0):
    if not os.path.exists(path):
        raise Failed("missing input %s -- run NH_fetch.py first" % path)
    wb = openpyxl.load_workbook(path, data_only=True)
    return [list(r) for r in wb.worksheets[sheet].iter_rows(values_only=True)]


def assert_county_fips():
    """Check the ten FIPS codes against the Census file, don't infer them."""
    p = os.path.join(RAW, "census_national_county2020.txt")
    if not os.path.exists(p):
        raise Failed("missing %s -- NH_fetch.py pulls it; county FIPS must be "
                     "asserted, not inferred from alphabetical order" % p)
    census = {}
    for line in open(p, encoding="utf-8", errors="replace"):
        f = line.rstrip("\n").split("|")
        if len(f) >= 5 and f[0] == "NH":
            census[f[4].replace(" County", "")] = f[1] + f[2]
    if len(census) != 10:
        raise Failed("census file lists %d NH counties, expected 10" % len(census))
    bad = {k: (v, census.get(k)) for k, v in COUNTY_FIPS.items()
           if census.get(k) != v}
    if bad:
        raise Failed("county FIPS disagree with the Census file: %r" % bad)
    print("county FIPS asserted against census_national_county2020.txt: "
          "10/10 agree (%s..%s)" % (COUNTY_FIPS["Belknap"],
                                    COUNTY_FIPS["Sullivan"]))


def build_crosswalk():
    """town -> county, derived from the state's own per-county Governor files."""
    xwalk, where = {}, {}
    for cty in COUNTY_FIPS:
        path = os.path.join(RAW, "2026-ge-governor-%s.xlsx" % cty.lower())
        rs = rows_of(path)
        # row 3 (index 2) is the header; its first cell names the county.
        hdr = (rs[2][0] or "").strip().upper()
        if hdr != cty.upper() + " COUNTY":
            raise Failed("%s header says %r, expected %r"
                         % (os.path.basename(path), hdr, cty.upper() + " COUNTY"))
        n = 0
        for r in rs[3:]:
            name = r[0]
            if name is None:
                continue
            if str(name).strip().upper() == "TOTALS":
                break
            name = str(name)          # verbatim, trailing space and all
            if name in xwalk:
                raise Failed("town %r appears in two county files (%s and %s) "
                             "-- the ten Governor files must partition the "
                             "state exactly once"
                             % (name, where[name], cty))
            xwalk[name], where[name] = cty, cty
            n += 1
        print("  %-13s %3d towns" % (cty, n))
    if len(xwalk) != N_TOWNS:
        raise Failed("crosswalk has %d towns, expected %d"
                     % (len(xwalk), N_TOWNS))
    print("crosswalk: %d towns, each in exactly one county" % len(xwalk))
    return xwalk


def read_contest(cd):
    """Return (reporting units in order, candidate columns, published TOTALS)."""
    fn = "2026-ge-congressional-district-%d.xlsx" % cd
    rs = rows_of(os.path.join(RAW, fn))
    hdr = rs[2]
    if "NOVEMBER 03, 2026" not in str(hdr[0]).upper():
        raise Failed("%s header row says %r, expected the Nov 3 2026 general"
                     % (fn, hdr[0]))
    if "Congressional District %d" % cd not in str(rs[1][0] or "") + str(rs[1][1] or ""):
        raise Failed("%s does not identify itself as Congressional District %d"
                     % (fn, cd))
    cols = []                                   # (col idx, candidate, party, raw)
    for j, h in enumerate(hdr[1:], start=1):
        if h is None or not str(h).strip():
            continue                            # blank spacer columns, total 0
        h = str(h).strip()
        if h.lower().startswith("write"):
            cols.append((j, "Write-Ins", "WRITEIN", "NA"))
            continue
        nm, _, pr = h.rpartition(",")
        nm, pr = nm.strip(), pr.strip().lower()
        if nm not in CAND:
            raise Failed("%s: unknown candidate header %r -- a new candidate "
                         "or a renamed column; add it to CAND deliberately, "
                         "do not guess the party" % (fn, h))
        cand, party, praw = CAND[nm]
        if praw != pr:
            raise Failed("%s: %r now carries party %r, was %r"
                         % (fn, nm, pr, praw))
        cols.append((j, cand, party, praw))

    units, published = [], None
    for r in rs[3:]:
        name = r[0]
        if name is None:
            continue
        if str(name).strip().upper() == "TOTALS":
            published = {c[1]: int(r[c[0]] or 0) for c in cols}
            break
        units.append((str(name), r))            # name verbatim
    if published is None:
        raise Failed("%s has no TOTALS row -- nothing to reconcile against" % fn)
    return units, cols, published, BASE + fn


def main():
    assert_county_fips()
    xwalk = build_crosswalk()

    out, summed, published_all, cd_units = [], {}, {}, {}
    for cd in (1, 2):
        units, cols, published, url = read_contest(cd)
        tot = {c[1]: 0 for c in cols}
        for name, r in units:
            cty = xwalk.get(name)
            if cty is None:
                raise Failed("CD%d reporting unit %r is in no county file -- "
                             "the crosswalk is not covering the contest files"
                             % (cd, name))
            for j, cand, party, praw in cols:
                v = r[j]
                v = 0 if v is None else int(v)
                tot[cand] += v
                out.append({
                    "state": "NH", "state_fips": "33", "county": cty,
                    "county_fips": COUNTY_FIPS[cty],
                    "precinct": name,            # VERBATIM. see module docstring
                    "precinct_id": "NA",         # NH publishes no codes
                    "district": str(cd), "office": "US House",
                    "candidate": cand, "party": party, "party_raw": praw,
                    "votes": str(v), "source_url": url,
                    "retrieved": RETRIEVED,
                })
        cd_units[cd] = [n for n, _ in units]
        summed[cd], published_all[cd] = tot, published

    # --- bijection: the crosswalk and the two contest files describe the same
    #     320 reporting units, with nothing left over on either side.
    contest_units = cd_units[1] + cd_units[2]
    dup = {n for n in contest_units if contest_units.count(n) > 1}
    if dup:
        raise Failed("reporting unit in both CDs: %r (NH does not split towns "
                     "between congressional districts)" % sorted(dup))
    if len(contest_units) != N_TOWNS:
        raise Failed("contest files list %d reporting units (CD1 %d + CD2 %d), "
                     "expected %d" % (len(contest_units), len(cd_units[1]),
                                      len(cd_units[2]), N_TOWNS))
    orphan = sorted(set(xwalk) - set(contest_units))
    if orphan:
        raise Failed("in a county file but in neither CD file: %r" % orphan)
    print("bijection: %d crosswalk towns == %d contest reporting units "
          "(CD1 %d + CD2 %d), none shared, none orphaned"
          % (len(xwalk), len(contest_units), len(cd_units[1]), len(cd_units[2])))

    # --- reconciliation against each workbook's own TOTALS row
    lines, bad = 0, []
    for cd in (1, 2):
        for cand in summed[cd]:
            lines += 1
            got, want = summed[cd][cand], published_all[cd][cand]
            flag = "OK" if got == want else "MISMATCH"
            if got != want:
                bad.append("CD%d %s: summed %d vs published %d (off by %+d)"
                           % (cd, cand, got, want, got - want))
            print("  CD%d %-22s summed=%-8d published=%-8d %s"
                  % (cd, cand, got, want, flag))
    if lines != N_CAND_LINES:
        raise Failed("reconciled %d candidate lines, expected %d -- a "
                     "candidate column appeared or vanished" % (lines, N_CAND_LINES))
    if bad:
        raise Failed("reconciliation failed, refusing to write:\n  "
                     + "\n  ".join(bad))
    print("reconciled: all %d candidate lines match the published TOTALS rows"
          % lines)

    zero = sum(1 for n in contest_units
               if not any(int(r["votes"]) for r in out if r["precinct"] == n))
    print("zero-vote reporting units kept as published: %d" % zero)

    # --- only now does anything hit disk
    tmp = OUT + ".part"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    os.replace(tmp, OUT)
    print("wrote %d rows, %d total votes -> %s"
          % (len(out), sum(int(r["votes"]) for r in out), OUT))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failed as e:
        print("\nFAILED: %s" % e, file=sys.stderr)
        print("Nothing was written; the existing CSV is untouched.",
              file=sys.stderr)
        sys.exit(1)
