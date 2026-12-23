#!/usr/bin/env python3
"""Compile _status/*.json into _coverage.csv — the phase-two worklist.

One row per state. Sorted so the states needing action come first:
collected states last, everything still owed sorted by when it is expected.

Usage:  python3 -I coverage.py            # writes _coverage.csv, prints a table
        python3 -I coverage.py --due      # only what is not yet collected
"""
import csv
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

COLS = [
    "state", "status", "precinct_level_available", "n_precincts", "n_counties",
    "n_districts", "n_rows", "total_votes", "county_level_share", "official",
    "source_version", "source_timestamp", "refreshed",
    "pipeline_want", "pipeline_check_after", "pipeline_access",
    "expected_precinct_date", "revisit_after", "county_site_fallback",
    "has_fetch_script", "has_build_script", "has_csv", "has_bymode",
    "source_name", "format", "source_url",
]

# how urgent each status is for phase two
ORDER = {
    "collected": 4,
    "partial": 0,
    "no_precinct_yet": 1,
    "county_sites_only": 2,
    "no_precinct_ever": 3,
    "blocked": 1,
}


def main():
    due_only = "--due" in sys.argv
    rows = []
    for f in sorted(glob.glob(os.path.join(HERE, "_status", "*.json"))):
        st = os.path.basename(f)[:-5]
        try:
            d = json.load(open(f))
        except Exception as e:
            print(f"!! unparseable {st}.json: {e}")
            continue
        csvp = os.path.join(HERE, f"{st}_2026_house_precinct.csv")
        row = {c: "" for c in COLS}
        row.update({
            "state": st,
            "status": d.get("status", "?"),
            "has_csv": os.path.exists(csvp),
            "has_bymode": os.path.exists(
                os.path.join(HERE, f"{st}_2026_house_precinct_bymode.csv")),
            "has_fetch_script": os.path.exists(
                os.path.join(HERE, f"{st}_fetch.py")),
            "has_build_script": os.path.exists(
                os.path.join(HERE, f"{st}_build.py")),
        })
        for k in ("precinct_level_available", "n_precincts", "n_counties",
                  "n_districts", "n_rows", "total_votes", "county_level_share",
                  "official", "source_version", "source_timestamp", "refreshed",
                  "expected_precinct_date", "revisit_after",
                  "county_site_fallback", "source_name", "format",
                  "source_url"):
            v = d.get(k)
            row[k] = "" if v is None else v
        reg = os.path.join(HERE, "_pipeline", "sources", f"{st}.json")
        if os.path.exists(reg):
            e = json.load(open(reg))
            row["pipeline_want"] = e.get("want") or ""
            row["pipeline_check_after"] = e.get("check_after") or ""
            row["pipeline_access"] = ("disabled" if e.get("enabled") is False
                                      else e.get("access", "ok"))
        rows.append(row)

    rows.sort(key=lambda r: (ORDER.get(r["status"], 9),
                             str(r["expected_precinct_date"] or "zzz"),
                             r["state"]))

    out = os.path.join(HERE, "_coverage.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)

    shown = [r for r in rows
             if not due_only or r["status"] != "collected"]
    print(f"{'ST':<4}{'status':<18}{'prec':>7}{'cty':>5}{'cd':>4}"
          f"{'votes':>12}  {'official':<9}{'refreshed':<11}{'waiting for':<22} scripts")
    print("-" * 104)
    for r in shown:
        sc = ("F" if r["has_fetch_script"] else "-") + \
             ("B" if r["has_build_script"] else "-")
        votes = r["total_votes"]
        votes = f"{int(votes):,}" if str(votes).isdigit() else ""
        print(f"{r['state']:<4}{r['status']:<18}{str(r['n_precincts']):>7}"
              f"{str(r['n_counties']):>5}{str(r['n_districts']):>4}"
              f"{votes:>12}  {str(r['official']):<9}{str(r['refreshed'])[:10]:<11}"
              f"{(str(r['pipeline_want'] or '-') + ' ' + str(r['pipeline_check_after'] or '')).strip()[:21]:<22} {sc}")

    by = {}
    for r in rows:
        by[r["status"]] = by.get(r["status"], 0) + 1
    tot = sum(int(r["total_votes"]) for r in rows
              if str(r["total_votes"]).isdigit())
    print(f"\n{len(rows)} states: " +
          ", ".join(f"{k} {v}" for k, v in sorted(by.items())))
    print(f"precinct-level votes collected: {tot:,}")
    miss = [r["state"] for r in rows
            if r["has_csv"] and not (r["has_fetch_script"]
                                     and r["has_build_script"])]
    if miss:
        print(f"CSV without a full fetch+build pair: {', '.join(miss)}")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
