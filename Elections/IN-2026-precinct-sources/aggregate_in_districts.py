#!/usr/bin/env python3
"""Roll Indiana's 2026 precinct votes up to congressional districts.

Indiana's counterfactual is not a map that replaced another one. The Senate
rejected the mid-decade congressional map 31-19 on December 11, 2025, so the
2023 districts stood, and the 2024 and 2026 assignments agree for all 5,076
precincts that carry both -- not one person is in a different district. The
counterfactual is the map that lost: HB 1032, which the House passed and
`build_hb1032_blocks.py` recovers from the bill text. Three maps come out of
the weights file, `new` and `old` being the same enacted districts and
`proposed` being HB 1032.

Which contest to roll up depends on what is being asked.

  Secretary Of State    the right index race for the counterfactual, and the
                        default. It is on every ballot in all 5,121 precincts,
                        so it answers "how would these voters have been
                        divided" without the confounding of nine different
                        House fields.
  U.S. Representative   the validation. Each House race is reported only in
                        the district that voted in it, so rolling it up
                        through the geography and recovering the state's own
                        district totals proves the chain -- results file,
                        precinct geography, block assignment -- is consistent.
                        It says nothing about the proposed map, because the
                        ballots differ district to district.

    ./aggregate_in_districts.py
    ./aggregate_in_districts.py --contest "United States Representative"

Inputs:
  AllOfficeResults.csv                the statewide precinct export
  in_precinct_district_weights.csv    from build_in_weights.py
  geo/precinct_key_crosswalk.csv      to turn a county+precinct into a STFID

Output:
  in_2026_district_results.csv   contest, map, district, dem, rep, other,
                                 total, two_party_dem_share, precincts, pop20

  One run, one contest, named in the file. The House validation is kept beside
  it as in_2026_district_results_ushouse.csv.
"""
import argparse, collections, csv, os, pathlib, sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from join_enr_statewide import resolve_feed_to_stfid  # noqa: E402

WEIGHTS = HERE / "in_precinct_district_weights.csv"
OUT = HERE / "in_2026_district_results.csv"

DEM = "Democratic"
REP = "Republican"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="/tmp/enrdl/AllOfficeResults.csv")
    ap.add_argument("--contest", default="Secretary Of State",
                    help="substring match on the Office column")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    key = resolve_feed_to_stfid(a.csv)
    print(f"precincts resolved to a 2026 STFID: {len(key)}")

    w = collections.defaultdict(lambda: collections.defaultdict(dict))
    pop = {}
    for r in csv.DictReader(open(WEIGHTS, newline="")):
        w[r["precinct_id"]][r["map"]][r["district"]] = float(r["weight"])
        if r["map"] == "old":
            pop[r["precinct_id"]] = pop.get(r["precinct_id"], 0) + int(r["pop20"])

    tally = collections.defaultdict(lambda: collections.Counter())
    seen = collections.defaultdict(set)
    unresolved = collections.Counter()
    for r in csv.DictReader(open(a.csv, newline="", encoding="utf-8-sig")):
        if a.contest.lower() not in r["Office"].lower():
            continue
        stfid = key.get((r["ReportingCountyName"], r["DataEntryJurisdictionName"]))
        if stfid is None:
            unresolved[(r["ReportingCountyName"],
                        r["DataEntryJurisdictionName"])] += 1
            continue
        votes = int(r["TotalVotes"] or 0)
        party = r["PoliticalParty"]
        bucket = "dem" if party == DEM else "rep" if party == REP else "other"
        for era, dists in w.get(stfid, {}).items():
            for cd, weight in dists.items():
                tally[(era, cd)][bucket] += votes * weight
                seen[(era, cd)].add(stfid)

    rows = []
    for (era, cd), c in sorted(tally.items()):
        d, rp, o = c["dem"], c["rep"], c["other"]
        tp = d + rp
        rows.append({"contest": a.contest, "map": era, "district": cd,
                     "dem": round(d), "rep": round(rp), "other": round(o),
                     "total": round(d + rp + o),
                     "two_party_dem_share": f"{d / tp:.6f}" if tp else "",
                     "precincts": len(seen[(era, cd)]),
                     "pop20": sum(pop.get(p, 0) for p in seen[(era, cd)])})
    with open(a.out, "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=["contest", "map", "district",
                                            "dem", "rep",
                                            "other", "total",
                                            "two_party_dem_share",
                                            "precincts", "pop20"])
        wr.writeheader()
        wr.writerows(rows)

    print(f"\nwrote {a.out}")
    LINES = {"old": "2024 enacted", "new": "2026 enacted",
             "proposed": "HB 1032, rejected"}
    for era in ("old", "new", "proposed"):
        sub = [r for r in rows if r["map"] == era]
        if not sub:
            continue
        print(f"\n  {era} map ({LINES[era]})")
        print(f"    {'CD':>4} {'DEM':>10} {'REP':>10} {'D share':>8} "
              f"{'precincts':>10}")
        for r in sub:
            share = (f"{float(r['two_party_dem_share']):.1%}"
                     if r["two_party_dem_share"] else "--")
            print(f"    {r['district']:>4} {r['dem']:>10,} {r['rep']:>10,} "
                  f"{share:>8} {r['precincts']:>10}")
    # ---- how each map divides the same voters.
    #
    # A district's share minus the statewide share is a property of the lines
    # alone: it does not move when the whole state moves. So it says what a map
    # was built to do without needing the election it was built against. A map
    # whose districts all sit near the statewide share hands every seat to
    # whoever wins statewide -- in either direction. The swing column is the
    # uniform statewide shift, in points of two-party share, that would flip
    # each district; the median of those nine is where the delegation turns.
    print()
    for era in ("new", "proposed"):
        sub = [r for r in rows if r["map"] == era]
        if not sub:
            continue
        sd = sum(r["dem"] for r in sub)
        sr = sum(r["rep"] for r in sub)
        state = sd / (sd + sr)
        rseats = sum(1 for r in sub if r["rep"] > r["dem"])
        swings = sorted(50.0 - 100 * float(r["two_party_dem_share"])
                        for r in sub)
        lean = [100 * float(r["two_party_dem_share"]) - 100 * state
                for r in sub]
        print(f"  {LINES[era]:<18}  seats R {rseats} - D {len(sub) - rseats}"
              f"   statewide D {state:.1%}")
        print(f"    lean vs state   : "
              + " ".join(f"{x:+5.1f}" for x in sorted(lean)))
        print(f"    swing to flip   : "
              + " ".join(f"{x:+5.1f}" for x in swings))
        print(f"    delegation turns at a uniform swing of "
              f"{swings[len(swings) // 2]:+.1f} points")

    if unresolved:
        tot = sum(unresolved.values())
        print(f"\n  rows whose precinct did not resolve: {tot} "
              f"across {len(unresolved)} precincts")
        for k, v in unresolved.most_common(5):
            print(f"    {k} ({v} rows)")


if __name__ == "__main__":
    main()
