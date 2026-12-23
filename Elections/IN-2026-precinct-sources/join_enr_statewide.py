#!/usr/bin/env python3
"""Join the state's statewide precinct export to the 2026 precinct geography.

This file exists because the premise of the rest of this directory was wrong.

Indiana DOES publish statewide precinct-level results. They are behind the
"Download Results" link in the blue ribbon on enr.indianavoters.in.gov:

    https://enr.indianavoters.in.gov/site/download/AllOfficeResults.csv
                                              .../AllOfficeResults.xml
                                              .../AllOfficeResults.json
                                              .../AllRefResults.csv     (referendums)

One file, 35 MB, 195,057 rows, every row `DataEntryLevelName = Precinct`,
all 92 counties, 5,123 distinct precincts. The earlier survey here concluded
no such path existed, having reverse-engineered the AngularJS app's
`site/data/JurR_<fips>.json` files -- which really are county-level -- and
never tried the `site/download/` sibling that the navigation advertises in
plain words.

What this script does is measure the join rather than assert it, in tiers, so
the residual is visible:

  exact      normalized name matches outright
  nv         one side carries a no-voter marker the other omits -- '(NV)',
             ' NV', 'NONVOTING'. Same precinct, zero voters
  spacing    'DEERCREEK I' vs 'DEER CREEK I', 'MILLCREEK' vs 'MILL CREEK'
  padding    'BAINBRIDGE 2E' vs 'BAINBRIDGE 02E' -- a digit glued to a letter,
             which the plain zero-pad rule does not reach
  affix      one side adds or drops a trailing unit number: 'LAUREL' vs
             'LAUREL 01', 'BETHLEHEM' vs 'BETHLEHEM 01'
  unmatched  everything left, listed in full

    ./join_enr_statewide.py [--csv AllOfficeResults.csv] [--verbose]
"""
import argparse, collections, csv, os, re, sys, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
CROSSWALK = os.path.join(HERE, "geo", "precinct_key_crosswalk.csv")
INVENTORY = os.path.join(HERE, "in_2026_precinct_sources.csv")

NV = re.compile(r"\(?\s*\b(NV|NONVOTING|NON\s*VOTING)\b\s*\)?", re.I)
# Hancock writes 'G-03 NE' where the geography writes 'G-03 NORTHEAST'.
COMPASS = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST",
           "NE": "NORTHEAST", "NW": "NORTHWEST", "SE": "SOUTHEAST",
           "SW": "SOUTHWEST", "C": "CENTRAL"}
# Jasper spells its precinct numbers: 'Keener One' is the geography's
# 'KEENER 01'. Twenty covers every county that does this.
WORDNUM = {w: i for i, w in enumerate(
    "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE TEN ELEVEN TWELVE "
    "THIRTEEN FOURTEEN FIFTEEN SIXTEEN SEVENTEEN EIGHTEEN NINETEEN "
    "TWENTY".split())}
# 'Clear Creek Twp 1' vs 'CLEAR CREEK 01'; 'Wood 01' vs 'WOOD TWP 01'.
TWP = re.compile(r"\b(TWP|TOWNSHIP|TOWN)\b")
# LaGrange numbers its precincts in Roman on one side only: the feed's
# 'Bloomfield 1' is the geography's 'BLOOMFIELD I'.
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7,
         "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}

# What is left after every general rule is per-county vocabulary, so it is
# written down per county rather than guessed at. Porter abbreviates its
# township prefixes to three letters and the mapping is 13-for-13 and
# unambiguous -- note POR/PTG are PORTER and PORTAGE, which a prefix rule
# would confuse. The rest are one-off spellings, checked by eye against the
# crosswalk. Everything here is a claim about two names meaning one precinct,
# so it belongs in review, not in a regex.
ALIAS = {
    "PORTER": {"BNE": "BOONE", "CEN": "CENTER", "JAC": "JACKSON",
               "LIB": "LIBERTY", "MOR": "MORGAN", "PNE": "PINE",
               "PLE": "PLEASANT", "POR": "PORTER", "PTG": "PORTAGE",
               "UNN": "UNION", "WAS": "WASHINGTON", "WST": "WESTCHESTER"},
    "MADISON": {"STONY": "STONEY"},
    "DUBOIS": {"MADJAS": "MADISON JASPER"},
}

# Whole-name equivalences that no token rule reaches. Each is one precinct
# written two ways, confirmed by eye against the crosswalk; the vote totals
# are given so the cost of getting one wrong is on the record.
PHRASE = {
    "FULTON":   {"LIBERTY": "LIBERTY13"},                       # 536 votes
    "ORANGE":   {"FRENCH LICK EAST WEST BADEN": "FLE WEST BADEN",   # 323
                 "FRENCH LICK WEST WEST BADEN": "FLW WESTBADEN"},   # 69
    "RANDOLPH": {"WINCHESTER 01 AND 02": "WINCHESTER 01 02"},   # merged pair
    "GRANT":    {"AIRPORT 01": "AIRPORT 01 MILL TWP NV"},       # 0 votes
}


def base(s):
    """Uppercase, strip accents and punctuation, collapse whitespace."""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.upper().replace(".", " ").replace("#", " ").replace("_", " ")
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm(s):
    """Base form with standalone one- and two-digit numbers zero-padded."""
    return re.sub(r"\b(\d{1,2})\b", lambda m: m.group(1).zfill(2), base(s))


def strip_nv(s):
    return re.sub(r"\s+", " ", NV.sub(" ", s)).strip()


def pad_glued(s):
    """'BAINBRIDGE 2E' -> 'BAINBRIDGE 02E'. A digit glued to a letter is not a
    standalone number, so the ordinary zero-pad never touches it."""
    return re.sub(r"\b(\d)([A-Z]{1,2})\b", lambda m: m.group(1).zfill(2) + m.group(2), s)


def despace(s):
    return s.replace(" ", "")


def compass(s):
    toks = s.split()
    return " ".join(COMPASS.get(t, t) for t in toks) if len(toks) > 1 else s


def words_to_digits(s):
    toks = [str(WORDNUM[t]).zfill(2) if t in WORDNUM else t for t in s.split()]
    return " ".join(toks)


def drop_twp(s):
    return re.sub(r"\s+", " ", TWP.sub(" ", s)).strip()


def roman(s):
    toks = [str(ROMAN[t]).zfill(2) if t in ROMAN else t for t in s.split()]
    return " ".join(toks)


def alias(county, s):
    phrase = PHRASE.get(county, {})
    if s in phrase:
        return phrase[s]
    table = ALIAS.get(county)
    if not table:
        return s
    toks = [table.get(t, t) for t in s.split()]
    return " ".join(toks)


def drop_unit(s):
    """Trailing '01'-style unit number removed, for the counties that add one
    on only one side of the join."""
    return re.sub(r"\s+0*\d{1,3}$", "", s).strip()


def resolve(csv_path):
    """Match every (county, precinct) in the feed to a crosswalk row.

    Returns (matched, tiers, unmatched, geo_left, no_county, geo_total) where
    `matched` maps (ReportingCountyName, DataEntryJurisdictionName) exactly as
    the feed spells them to the crosswalk row they resolve to. Everything that
    reports on the join, and everything that consumes it, goes through here so
    the eleven tiers exist in one place only.
    """
    inv = list(csv.DictReader(open(INVENTORY, newline="")))
    # Match county names case-insensitively; the feed writes "Dekalb" and
    # "St. Joseph" where the inventory writes "DeKalb" and "St. Joseph".
    by_f3 = {r["fips3"]: r["county"] for r in inv}
    geo = collections.defaultdict(dict)
    for r in csv.DictReader(open(CROSSWALK, newline="")):
        county = by_f3.get(r["p26_stfid"][2:5])
        if county:
            geo[base(county)][norm(r["p26"])] = r

    feed = collections.defaultdict(dict)
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            feed[base(r["ReportingCountyName"])][r["DataEntryJurisdictionName"]] \
                = r["ReportingCountyName"]

    matched = {}
    tiers = collections.Counter()
    unmatched, geo_left, no_county = [], [], []
    for county, spellings in sorted(feed.items()):
        names = set(spellings)
        g = geo.get(county)
        if g is None:
            no_county.append(county)
            continue
        left = dict(g)
        pending = []
        for n in sorted(names):
            k = norm(n)
            if k in left:
                matched[(spellings[n], n)] = left.pop(k)
                tiers["exact"] += 1
            else:
                pending.append(n)
        for label, fn in TIERS(county):
            if not pending:
                break
            idx = collections.defaultdict(list)
            for k in left:
                idx[fn(k)].append(k)
            still = []
            for n in pending:
                cand = [c for c in idx.get(fn(norm(n)), []) if c in left]
                if len(cand) == 1:
                    matched[(spellings[n], n)] = left.pop(cand[0])
                    tiers[label] += 1
                else:
                    still.append(n)
            pending = still
        for n in pending:
            unmatched.append((county, n))
        for k in left:
            geo_left.append((county, k))
    return (matched, tiers, unmatched, geo_left, no_county,
            sum(len(v) for v in geo.values()))


def TIERS(county):
    """The ordered fallbacks, each with its own index over what is left, so a
    looser rule can never steal a row a stricter one would have taken."""
    return (("nv", lambda x: norm(strip_nv(x))),
            ("compass", lambda x: compass(norm(x))),
            ("numword", lambda x: words_to_digits(norm(x))),
            ("township", lambda x: drop_twp(norm(x))),
            ("padding", lambda x: pad_glued(norm(x))),
            ("spacing", lambda x: despace(norm(x))),
            ("combined", lambda x: despace(drop_twp(compass(
                words_to_digits(pad_glued(norm(strip_nv(x)))))))),
            ("roman", lambda x: roman(norm(x))),
            ("alias", lambda x: alias(county, norm(x))),
            ("alias+", lambda x: despace(drop_twp(compass(
                roman(words_to_digits(pad_glued(
                    alias(county, norm(strip_nv(x)))))))))),
            ("affix", lambda x: drop_unit(norm(x))))


def resolve_feed_to_stfid(csv_path):
    """(county, precinct) as the feed spells them -> 2026 STFID."""
    matched, *_ = resolve(csv_path)
    return {k: v["p26_stfid"] for k, v in matched.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="/tmp/enrdl/AllOfficeResults.csv")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()

    matched, tiers, unmatched, geo_left, no_county, geo_total = resolve(a.csv)

    total = sum(tiers.values()) + len(unmatched)
    print(f"statewide precinct join, {a.csv}")
    print(f"  feed precincts        : {total}")
    print(f"  geography precincts   : {geo_total}")
    for t in ("exact", "nv", "compass", "numword", "township", "padding",
              "spacing", "combined", "roman", "alias", "alias+", "affix"):
        if tiers[t]:
            print(f"  matched, {t:<8}     : {tiers[t]}")
    placed = sum(tiers.values())
    print(f"  MATCHED TOTAL         : {placed} / {total}"
          f"  ({placed / total:.2%})")
    print(f"  unmatched in feed     : {len(unmatched)}")
    print(f"  unmatched in geography: {len(geo_left)}")
    if no_county:
        print(f"  counties not keyed    : {no_county}")
    if a.verbose:
        for c, n in unmatched[:60]:
            print(f"    feed-only  {c:14s} {n!r}")
        for c, n in geo_left[:60]:
            print(f"    geo-only   {c:14s} {n!r}")
    return 0 if not unmatched and not geo_left else 1


if __name__ == "__main__":
    sys.exit(main())
