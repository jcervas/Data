#!/usr/bin/env python3
"""Build AK_2026_house_precinct.csv, its _bymode sidecar and AK_pooled_units.csv.

    python3 -I AK_fetch.py 26GENR          # first: pull _raw/AK/
    python3 -I AK_build.py                 # then: build, assert, write

Nothing is written unless every assertion below passes.  All three outputs are
produced from the same in-memory pass, so they cannot drift apart.

INPUTS, all under _raw/AK/ (AK_fetch.py puts them there):
  GA_ENR_Precinct_State_of_Alaska.csv   precinct x contest x candidate, all modes
  hd/HD{1..40,99}.pdf                   Statement of Votes Cast -- the ONLY source of
                                        per-precinct WRITE-IN votes; the CSV has none
  published_round1_us_house.json        control totals parsed off the summary report
                                        by AK_fetch.py (not hard-coded here)
  _xwalk/prec_county_xwalk.csv          precinct -> borough / census area, from an
                                        area-majority spatial join; see _xwalk/README

RANKED-CHOICE VOTING.  Every number here is a ROUND 1 FIRST-CHOICE count.  Both DOE
products are explicitly first-choice only.  Alaska tabulates RCV rounds on the 15th day
after the election (2026-11-18 for 26GENR); certification target 2026-11-25
(AS 15.15.440 review, AS 15.15.450 certification).  No redistributed round total
belongs in `votes`.

PDFs ARE A LAST RESORT, and this is the one place in the collection where one is
load-bearest: GA_ENR_Precinct_State_of_Alaska.csv publishes no write-in row at all, so
the 345 statewide write-in votes exist per-precinct only inside the 41 SOVC PDFs.  The
parse is self-validating -- every Hill and McDermott value read out of a PDF must equal
the CSV value for the same precinct, and the PDF's own "Total Votes" column must equal
the four CSV candidates plus the parsed write-in, for all 523 units.  If Alaska ever
adds a write-in row to the CSV, delete the PDF path.
"""
import csv
import glob
import json
import os
import re
import subprocess
import sys

# `retrieved` comes from _raw/AK/manifest.json (written by AK_fetch.py), so a re-fetch
# re-stamps the file.  (It was a literal "2026-11-07T22:10:00Z" until 2026-11-26.)
SRC_CSV = ("https://www.elections.alaska.gov/enr/26GENR/results/"
           "GA_ENR_Precinct_State_of_Alaska.csv")
SRC_PDF = "https://www.elections.alaska.gov/enr/26GENR/results/HD%s.pdf"
CONTEST_ID = "7"          # U.S. Representative
CONTEST = "U.S. Representative"

PARTY = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "NON": "NPA"}
MODES = [("Election Day", "ELECTION DAY"), ("Absentee", "ABSENTEE"),
         ("Early Voting", "EARLY"), ("Question", "QUESTION"), ("Remote", "REMOTE")]
COLS = ["state", "state_fips", "county", "county_fips", "precinct", "precinct_id",
        "district", "office", "candidate", "party", "party_raw", "votes",
        "source_url", "retrieved"]

# ---------------------------------------------------------------------------
# THE 30 COUNTY-EQUIVALENTS, from Census TIGER/Line 2025, STATEFP=02.
# It is 30, NOT 29: 19 organized boroughs plus 11 census areas, because
# Valdez-Cordova (02261) was split into Chugach (02063) and Copper River (02066)
# effective 2019.  Any crosswalk that still has 29 is pre-2019.
# ---------------------------------------------------------------------------
AK_FIPS = {
    "02013": "Aleutians East", "02016": "Aleutians West", "02020": "Anchorage",
    "02050": "Bethel", "02060": "Bristol Bay", "02063": "Chugach",
    "02066": "Copper River", "02068": "Denali", "02070": "Dillingham",
    "02090": "Fairbanks North Star", "02100": "Haines", "02105": "Hoonah-Angoon",
    "02110": "Juneau", "02122": "Kenai Peninsula", "02130": "Ketchikan Gateway",
    "02150": "Kodiak Island", "02158": "Kusilvak", "02164": "Lake and Peninsula",
    "02170": "Matanuska-Susitna", "02180": "Nome", "02185": "North Slope",
    "02188": "Northwest Arctic", "02195": "Petersburg",
    "02198": "Prince of Wales-Hyder", "02220": "Sitka", "02230": "Skagway",
    "02240": "Southeast Fairbanks", "02275": "Wrangell", "02282": "Yakutat",
    "02290": "Yukon-Koyukuk",
}

# ---------------------------------------------------------------------------
# CROSSWALK EXCEPTIONS.  Each is asserted, not just applied.
#
# STRADDLES: the 8 precincts the area-majority join splits meaningfully (area share
# below 0.95).  The other 23 precincts under 0.999 are coastline/water differences
# between the DOE precinct layer and TIGER, not real splits.  Format:
#   code: (area-majority fips, area share, resolved fips, why)
# For six of the eight the area majority is also where the people are.  TWO ARE
# DELIBERATELY OVERRIDDEN because the area majority lands on the empty side of the
# borough line; both overrides were resolved by point-in-polygon of the Census
# TIGER 2025 place the precinct is named for, over the same county layer.
# ---------------------------------------------------------------------------
STRADDLES = {
    "03-340": ("02105", 0.508, "02105", "Klukwan: area majority Hoonah-Angoon vs "
               "Haines. KEPT -- counterintuitive but correct, the Klukwan CDP lies "
               "entirely OUTSIDE Haines Borough (verified against TIGER 2025 places)"),
    "36-118": ("02240", 0.528, "02066", "Mentasta: OVERRIDE. Area majority is "
               "Southeast Fairbanks, but the Mentasta Lake place lies 100% in Copper "
               "River -- the area majority is the empty side of the line"),
    "29-545": ("02066", 0.552, "02063", "Valdez No. 3: OVERRIDE. Area majority is "
               "Copper River, but the Valdez place lies 100% in Chugach -- the area "
               "majority is the empty side of the line"),
    "37-730": ("02164", 0.744, "02164", "Levelock: kept, Lake and Peninsula"),
    "01-680": ("02198", 0.884, "02198", "Metlakatla: kept, Prince of Wales-Hyder "
               "(Annette Island)"),
    "37-716": ("02164", 0.906, "02164", "Egegik: kept, Lake and Peninsula"),
    "36-042": ("02290", 0.919, "02290", "Circle: kept, Yukon-Koyukuk"),
    "37-708": ("02164", 0.940, "02164", "Chignik: kept, Lake and Peninsula"),
}
# MANUAL RULE: 18-556 "JBER No.2" post-dates the 2022 DOE precinct GIS layer, which
# carries a single "18-555 JBER" polygon, so it has no geometry to join.  Joint Base
# Elmendorf-Richardson lies wholly inside Anchorage Municipality.
MANUAL = {"18-556": ("02020", "Anchorage",
                     "JBER No.2 post-dates the 2022 DOE precinct layer; JBER is wholly "
                     "inside Anchorage Municipality")}
STRADDLE_CUTOFF = 0.95


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def die(msg):
    raise SystemExit("AK_build FAILED, nothing written: " + msg)


# ------------------------------------------------------------- write-in parse
PAT_A = re.compile(r"([\d,]+)\s+[\d.,]+%\s+([\d,]+)\s+[\d.,]+%\s+([\d,]+)\s+[\d.,]+%"
                   r"\s+([\d,]+)\s*$")
PAT_B = re.compile(r"(\d[\d,]*)\s+(\d[\d,]*)\s+(\d[\d,]*)\s+(\d[\d,]*)\s*$")


def parse_writeins(pdf_dir, csv_by, key2name):
    """Per-precinct write-ins from the SOVC PDFs, cross-validated against the CSV.

    Layout facts that cost time once: the US House table runs across TWO pages (page A
    carries Begich + Hafner, page B carries Hill, McDermott, Write-in, Total Votes) and
    in the big rural districts (36, 37, 39) it runs across FOUR -- a second A/B pair for
    the rest of the precincts.  THE CERTIFIED SOVC (11/23/2026) CHANGED LAYOUT: the
    whole table, Begich through Total Votes, is ONE wide page, so the heading page
    itself carries "Hill, Bill".  Both layouts are handled: the right-anchored
    patterns read the last three count/percent pairs (Hill, McDermott, Write-in) plus
    Total Votes in either.  So walk forward from the "U.S. Representative" heading
    to the "Governor / Lieutenant Governor" heading and take every page in between that
    carries "Hill, Bill".  Long precinct names WRAP, putting "No. 1" or "Absentee" on
    its own line, so rows are keyed off the leading NN-NNN code (or the District N /
    HD99 label) and the numeric columns are matched from the RIGHT.
    """
    def I(s):
        return int(s.replace(",", ""))

    out = {}
    for pdf in sorted(glob.glob(os.path.join(pdf_dir, "HD*.pdf"))):
        txt = subprocess.run(["pdftotext", "-layout", pdf, "-"],
                             capture_output=True, text=True).stdout
        pages = re.split(r"Page: \d+ of \d+", txt)
        idx = [i for i, p in enumerate(pages)
               if re.search(r"^\s*" + re.escape(CONTEST) + r"\s*$", p, re.M)]
        if len(idx) != 1:
            die("%s has %d %r headings, expected 1" % (pdf, len(idx), CONTEST))
        stop = next((j for j in range(idx[0] + 1, len(pages))
                     if re.search(r"^\s*Governor / Lieutenant Governor\s*$",
                                  pages[j], re.M)), len(pages))
        # range starts AT the heading page: in the certified one-page layout it is
        # the page carrying Hill; in the election-night two-page layout it is not
        if "Hill, Bill" in pages[idx[0]]:
            # one-page layout: overflow pages (HD36/37/39) repeat NO column header,
            # so take every page up to the next contest; each row is still checked
            # against the CSV's Hill/McDermott and the PDF's own Total Votes below
            cont = pages[idx[0]:stop]
        else:
            cont = [pages[j] for j in range(idx[0], stop) if "Hill, Bill" in pages[j]]
        if not cont:
            die("%s: no US House continuation page carrying 'Hill, Bill'" % pdf)
        for line in "\n".join(cont).split("\n"):
            L = norm(line)
            if not L:
                continue
            m = re.match(r"^(\d{2}-\d{3})\b", L)
            if m:
                key = m.group(1)
            else:
                m2 = re.match(r"^District (\d+)\s*-\s*(Absentee|Early Voting|Question)\b", L)
                if m2:
                    key = "D%s|%s" % (m2.group(1), m2.group(2))
                elif L.startswith("HD99 Fed Overseas"):   # wraps before "Absentee"
                    key = "HD99 Fed Overseas Absentee"
                else:
                    continue
            name = key2name.get(key)
            if name is None:
                die("%s: row %r has no match in the results CSV" % (pdf, L))
            a = PAT_A.search(L) or PAT_B.search(L)
            if not a:
                die("%s: could not read the numeric columns off %r" % (pdf, L))
            hill, mcd, wi, tv = map(I, a.groups())
            ref = csv_by[name]
            if (ref["Hill, Bill"], ref['McDermott, James C. "Jim"']) != (hill, mcd):
                die("%s: %s PDF says Hill=%d McDermott=%d, CSV says %d/%d -- the PDF "
                    "parse is misaligned, do not trust its write-in"
                    % (pdf, name, hill, mcd, ref["Hill, Bill"],
                       ref['McDermott, James C. "Jim"']))
            if sum(ref.values()) + wi != tv:
                die("%s: %s PDF Total Votes=%d but CSV candidates + write-in = %d"
                    % (pdf, name, tv, sum(ref.values()) + wi))
            if name in out and out[name] != wi:
                die("%s: %s appears twice with different write-ins (%d, %d)"
                    % (pdf, name, out[name], wi))
            out[name] = wi
    return out


# --------------------------------------------------------------------- build
def main():
    global RETRIEVED
    here = os.path.dirname(os.path.abspath(__file__))
    raw = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "_raw", "AK")
    out = sys.argv[2] if len(sys.argv) > 2 else here

    man = json.load(open(os.path.join(raw, "manifest.json")))
    m = re.match(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$", man["retrieved_utc"])
    if not m:
        die("manifest.json retrieved_utc %r is not YYYYMMDDTHHMMSSZ" % man["retrieved_utc"])
    RETRIEVED = "%s-%s-%sT%s:%s:%sZ" % m.groups()

    # ---- crosswalk ------------------------------------------------------
    area = {}
    with open(os.path.join(raw, "_xwalk", "prec_county_xwalk.csv"),
              newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            code = re.match(r"^(\d{2}-\d{3})", r["Precinct_Name"]).group(1)
            area[code] = (r["county_fips"], r["county"], float(r["share"]))
    if len(area) != 401:
        die("crosswalk has %d precincts, expected the 401 in the DOE precinct layer"
            % len(area))

    # the straddle set must be exactly the 8 we vetted
    low = {c for c, v in area.items() if v[2] < STRADDLE_CUTOFF}
    if low != set(STRADDLES):
        die("precincts under %.2f area share are %s, but the vetted straddle set is %s "
            "-- the geography changed, re-vet before building"
            % (STRADDLE_CUTOFF, sorted(low), sorted(STRADDLES)))
    xw = {}
    for code, (fips, cty, share) in area.items():
        xw[code] = (fips, cty)
    for code, (exp_fips, exp_share, use_fips, why) in STRADDLES.items():
        got_fips, _, got_share = area[code]
        if got_fips != exp_fips or abs(got_share - exp_share) > 0.005:
            die("straddle %s: crosswalk says %s @ %.3f, expected %s @ %.3f (%s)"
                % (code, got_fips, got_share, exp_fips, exp_share, why))
        xw[code] = (use_fips, AK_FIPS[use_fips])
    overrides = {c for c, v in STRADDLES.items() if v[0] != v[2]}
    if overrides != {"29-545", "36-118"}:
        die("expected exactly the Valdez No. 3 and Mentasta overrides, got %s"
            % sorted(overrides))
    for code, (fips, cty, why) in MANUAL.items():
        if code in area:
            die("%s now HAS geometry in the crosswalk -- drop the manual rule (%s)"
                % (code, why))
        xw[code] = (fips, cty)
    bad = {f for f, _ in xw.values()} - set(AK_FIPS)
    if bad:
        die("crosswalk uses FIPS outside the TIGER 2025 Alaska set: %s" % sorted(bad))

    # ---- results --------------------------------------------------------
    with open(os.path.join(raw, "GA_ENR_Precinct_State_of_Alaska.csv"),
              newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.DictReader(fh) if r["Contest_Id"] == CONTEST_ID]
    if not rows or rows[0]["Contest_title"] != CONTEST:
        die("Contest_Id %s is not %r in this CSV -- the id changed" % (CONTEST_ID, CONTEST))

    csv_by, key2name = {}, {}
    for r in rows:
        n = norm(r["Precinct_name"])
        csv_by.setdefault(n, {})[r["candidate_name"]] = int(r["total_votes"])
        m = re.match(r"^(\d{2}-\d{3})\b", n)
        if m:
            key2name[m.group(1)] = n
        else:
            m2 = re.match(r"^District (\d+)\s*-\s*(Absentee|Early Voting|Question)$", n)
            key2name["D%s|%s" % (m2.group(1), m2.group(2)) if m2 else n] = n

    writein = parse_writeins(os.path.join(raw, "hd"), csv_by, key2name)
    if set(writein) != set(csv_by):
        die("write-in parse covered %d of %d reporting units; missing %s"
            % (len(writein), len(csv_by), sorted(set(csv_by) - set(writein))[:10]))
    os.makedirs(os.path.join(raw, "_xwalk"), exist_ok=True)
    with open(os.path.join(raw, "_xwalk", "writein.json"), "w") as fh:
        json.dump(writein, fh, indent=0, sort_keys=True)

    # ---- pooled by-house-district units ---------------------------------
    # These have NO borough.  SCHEMA.md requires a 5-digit county_fips on every row, so
    # each gets the borough holding the plurality of its house district's REGISTERED
    # VOTERS (a measurement from this same CSV).  28 of 40 districts lie wholly inside
    # one borough, so there the assignment is a geographic fact; 12 do not, and there it
    # is arbitrary within the district's borough set.  AK_pooled_units.csv marks every
    # one of them, and _status/AK.json says to null these before borough aggregation.
    reg = {norm(r["Precinct_name"]): int(r["Reg_voters"]) for r in rows}
    dist_reg, state_reg = {}, {}
    for name, rv in reg.items():
        m = re.match(r"^(\d{2})-(\d{3})", name)
        if not m:
            continue
        d = int(m.group(1))
        key = xw[m.group(1) + "-" + m.group(2)]
        dist_reg.setdefault(d, {})
        dist_reg[d][key] = dist_reg[d].get(key, 0) + rv
        state_reg[key] = state_reg.get(key, 0) + rv
    if sorted(dist_reg) != list(range(1, 41)):
        die("expected house districts 1-40, got %s" % sorted(dist_reg))
    dist_plur = {d: max(c.items(), key=lambda kv: kv[1])[0] for d, c in dist_reg.items()}
    state_plur = max(state_reg.items(), key=lambda kv: kv[1])[0]
    single = {d for d, c in dist_reg.items() if len(c) == 1}
    multi = sorted(set(range(1, 41)) - single)
    if multi != [1, 2, 3, 5, 9, 29, 30, 36, 37, 38, 39, 40]:
        die("the multi-borough house districts changed: %s" % multi)

    def place(name):
        """-> (county_fips, county, precinct_id, hd, pooled_kind)"""
        m = re.match(r"^(\d{2})-(\d{3})", name)
        if m:
            code = m.group(1) + "-" + m.group(2)
            f, c = xw[code]
            return f, c, code, str(int(m.group(1))), None
        m = re.match(r"^District (\d+)\s*-\s*(.+)$", name)
        if m:
            f, c = dist_plur[int(m.group(1))]
            return f, c, "NA", m.group(1), m.group(2).strip()
        if name.startswith("HD99"):
            f, c = state_plur
            return f, c, "NA", "99", "Fed Overseas Absentee"
        die("unplaceable reporting unit %r" % name)

    # ---- rows -----------------------------------------------------------
    main_rows, mode_rows, pooled_rows = [], [], []
    seen = set()
    for r in rows:
        name = norm(r["Precinct_name"])
        fips, cty, pid, hd, kind = place(name)
        base = dict(state="AK", state_fips="02", county=cty, county_fips=fips,
                    precinct=name, precinct_id=pid, district="1", office="US House",
                    source_url=SRC_CSV, retrieved=RETRIEVED)
        praw = r["Party_Code"] or "NA"
        if r["Party_Code"] not in PARTY:
            die("unmapped source party %r for %r" % (r["Party_Code"], r["candidate_name"]))
        main_rows.append(dict(base, candidate=r["candidate_name"],
                              party=PARTY[r["Party_Code"]], party_raw=praw,
                              votes=r["total_votes"]))
        for col, lab in MODES:
            mode_rows.append(dict(base, candidate=r["candidate_name"],
                                  party=PARTY[r["Party_Code"]], party_raw=praw,
                                  votes=r["%s_votes" % col], mode=lab))
        if name in seen:
            continue
        seen.add(name)
        main_rows.append(dict(base, candidate="Write-in", party="WRITEIN",
                              party_raw="NA", votes=str(writein[name]),
                              source_url=SRC_PDF % hd))
        for lab, cand2, party in (("under_votes", "Undervotes", "UNDER"),
                                  ("over_votes", "Overvotes", "OVER")):
            main_rows.append(dict(base, candidate=cand2, party=party, party_raw="NA",
                                  votes=r["total_%s" % lab]))
            for col, ml in MODES:
                mode_rows.append(dict(base, candidate=cand2, party=party,
                                      party_raw="NA", votes=r["%s_%s" % (col, lab)],
                                      mode=ml))
        if pid == "NA":
            d = int(hd)
            comp = dist_reg.get(d, {})
            tot_rv = sum(comp.values())
            pooled_rows.append(dict(
                precinct=name, house_district=hd, pooled_kind=kind,
                county_fips=fips, county=cty,
                fips_is_placeholder="TRUE",
                borough_unambiguous="TRUE" if d in single else "FALSE",
                n_boroughs_in_district=len(comp) if comp else 0,
                plurality_reg_voter_share=(
                    round(max(comp.values()) / tot_rv, 4) if tot_rv else ""),
                boroughs_in_district=";".join(
                    "%s=%d" % (k[0], v) for k, v in
                    sorted(comp.items(), key=lambda kv: -kv[1])),
                votes_round1=sum(csv_by[name].values()) + writein[name],
            ))

    # ---- assertions: reconcile or refuse to write ------------------------
    ctrl = json.load(open(os.path.join(raw, "published_round1_us_house.json")))
    if ctrl.get("round") != 1:
        die("control file is not round 1: %r" % ctrl.get("round"))
    got = {}
    for r in main_rows:
        if r["party"] not in ("UNDER", "OVER"):
            got[r["candidate"]] = got.get(r["candidate"], 0) + int(r["votes"])
    if got != ctrl["candidates"]:
        die("does not reconcile to %s.\n  built     %s\n  published %s"
            % (os.path.basename(ctrl["source"]), sorted(got.items()),
               sorted(ctrl["candidates"].items())))
    if sum(got.values()) != ctrl["total_votes"]:
        die("candidate total %d != published Total Votes %d"
            % (sum(got.values()), ctrl["total_votes"]))
    if sum(writein.values()) != ctrl["candidates"].get("Write-in"):
        die("SOVC PDF write-ins sum to %d, published write-in is %s"
            % (sum(writein.values()), ctrl["candidates"].get("Write-in")))
    fips_used = {r["county_fips"] for r in main_rows}
    if fips_used != set(AK_FIPS):
        die("file covers %d county-equivalents, expected all 30 from TIGER 2025 "
            "(missing %s, extra %s)" % (len(fips_used), sorted(set(AK_FIPS) - fips_used),
                                        sorted(fips_used - set(AK_FIPS))))
    for r in main_rows:
        if r["county"] != AK_FIPS[r["county_fips"]]:
            die("county name %r does not match FIPS %s (%s)"
                % (r["county"], r["county_fips"], AK_FIPS[r["county_fips"]]))
        if r["precinct_id"] != r["precinct_id"].strip():
            die("precinct_id %r has whitespace; it is a join key" % r["precinct_id"])
    if len(pooled_rows) != 121:
        die("expected 121 pooled units (40 districts x 3 + HD99), got %d"
            % len(pooled_rows))
    if sum(1 for p in pooled_rows if p["borough_unambiguous"] == "FALSE") != 37:
        die("expected 37 pooled units in multi-borough districts (12 x 3 + HD99)")
    bm = {}
    for r in mode_rows:
        bm[(r["precinct"], r["candidate"])] = bm.get(
            (r["precinct"], r["candidate"]), 0) + int(r["votes"])
    for r in main_rows:
        k = (r["precinct"], r["candidate"])
        if r["candidate"] == "Write-in":
            if k in bm:
                die("write-in leaked into the by-mode sidecar; the Division publishes "
                    "no mode split for write-ins")
            continue
        if bm.get(k) != int(r["votes"]):
            die("by-mode sidecar does not sum to the main file for %s" % (k,))

    # ---- write ----------------------------------------------------------
    def dump(path, cols, data):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, cols, lineterminator="\n")
            w.writeheader()
            w.writerows(data)

    dump(os.path.join(out, "AK_2026_house_precinct.csv"), COLS, main_rows)
    dump(os.path.join(out, "AK_2026_house_precinct_bymode.csv"), COLS + ["mode"],
         mode_rows)
    dump(os.path.join(out, "AK_pooled_units.csv"),
         ["precinct", "house_district", "pooled_kind", "county_fips", "county",
          "fips_is_placeholder", "borough_unambiguous", "n_boroughs_in_district",
          "plurality_reg_voter_share", "boroughs_in_district", "votes_round1"],
         sorted(pooled_rows, key=lambda p: (int(p["house_district"]), p["pooled_kind"])))

    cand = sum(got.values())
    pooled = sum(p["votes_round1"] for p in pooled_rows)
    amb = sum(p["votes_round1"] for p in pooled_rows
              if p["borough_unambiguous"] == "FALSE")
    print("reconciles to %s (%s, %s)"
          % (os.path.basename(ctrl["source"]), ctrl["report_generated"],
             "OFFICIAL" if ctrl["official"] else "unofficial"))
    for k, v in sorted(ctrl["candidates"].items(), key=lambda kv: -kv[1]):
        print("  %-30s %8d  ok" % (k, v))
    print("main %d rows / %d votes   bymode %d rows / %d votes (write-ins excluded)"
          % (len(main_rows), sum(int(r["votes"]) for r in main_rows), len(mode_rows),
             sum(int(r["votes"]) for r in mode_rows)))
    print("pooled %d units, %d votes = %.2f%% of the candidate vote; %d votes "
          "(%.2f%%) sit in the 12 multi-borough districts + HD99"
          % (len(pooled_rows), pooled, 100 * pooled / cand, amb, 100 * amb / cand))
    print("AK_pooled_units.csv written: county_fips on all %d is a placeholder"
          % len(pooled_rows))


if __name__ == "__main__":
    main()
