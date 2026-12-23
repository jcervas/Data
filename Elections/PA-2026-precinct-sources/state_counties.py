#!/usr/bin/env python3
"""The state's own county-level governor totals -- the thing every county here
is checked against.

A county is only believed once its precincts sum to what the Department of
State publishes for that county, so that figure is needed constantly and was
being looked up by hand. One undocumented call returns all 67 counties at
once, with each candidate split by vote method:

    /api/ElectionReturn/GetCountyBreak?officeId=3&districtId=1&electionid=117

officeId 3 is governor, districtId 1 is statewide, electionid 117 is the
November 3, 2026 general. The response is JSON *inside* a JSON string, and the
counties arrive as a list of one-key objects rather than one object, so it
takes a little unwrapping; `load()` hides that.

Two things make this worth caching rather than fetching per use. The canvass
moves -- counties keep reporting for weeks, so "reconciles" is a statement
about a moment and the moment has to be recorded with it. And the splits are
here too, so a county can be checked on election-day/mail/provisional
separately, which catches a county whose total is right because two errors
cancel.

    python3 state_counties.py              # refresh the cache, print the state
    python3 state_counties.py --check      # reconcile every county we hold
    python3 state_counties.py Greene Butler

TLS: this host serves a valid Entrust certificate cross-signed to a Sectigo
root that is missing from some trust stores, so the system store alone fails
with "self signed certificate in certificate chain". certifi has the root;
verification is never switched off.
"""
import argparse
import json
import os
import ssl
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "snapshots", "state_counties.json")
API = ("https://www.electionreturns.pa.gov/api/ElectionReturn/GetCountyBreak"
       "?officeId=3&districtId=1&methodName=GetCountyBreak"
       "&electionid=117&electiontype=G&isactive=1")
CAND = {"JOSH SHAPIRO": "shapiro", "STACY GARRITY": "garrity",
        "KEN KRAWCHUK": "krawchuk"}


def context():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def fetch():
    """-> {COUNTY UPPERCASE: {candidate: {total, eday, mail, prov}}}.

    Keyed uppercase as the API gives it, because title-casing it is wrong for
    McKean -- "MCKEAN".title() is "Mckean", which silently matched nothing and
    reported the county as having no state figure at all.
    """
    req = urllib.request.Request(API, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90, context=context()) as r:
        raw = r.read()
    d = json.loads(raw)
    while isinstance(d, str):          # the payload is a JSON string of JSON
        d = json.loads(d)

    out = {}
    for block in d["Election"]["Statewide"]:
        for county, rows in block.items():
            got = {}
            for r in rows:
                key = CAND.get(r["CandidateName"].strip())
                if not key:
                    continue
                got[key] = {
                    "total": int(r["Votes"] or 0),
                    "eday": int(r["ElectionDayVotes"] or 0),
                    "mail": int(r["MailInVotes"] or 0),
                    "prov": int(r["ProvisionalVotes"] or 0),
                }
            if got:
                out[county.upper()] = got
    return out


def load(refresh=False):
    """The cache, fetching it first if asked or if there is none."""
    if not refresh and os.path.exists(CACHE):
        with open(CACHE) as f:
            return json.load(f)
    data = {"fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "counties": fetch()}
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    return data


def totals(data):
    """county -> the three-candidate sum the state shows."""
    return {c: sum(v["total"] for v in cand.values())
            for c, cand in data["counties"].items()}


def ours():
    """county -> {candidate/split: votes} from the wide governor file."""
    import csv
    path = os.path.join(HERE, "pa_2026_governor_precinct.csv")
    if not os.path.exists(path):
        return {}
    out = {}
    for r in csv.DictReader(open(path)):
        d = out.setdefault(r["county"], {"precincts": 0})
        d["precincts"] += 1
        for k in ("shapiro", "garrity", "krawchuk"):
            d[k] = d.get(k, 0) + int(r[k] or 0)
            for s in ("eday", "mail", "prov"):
                d[f"{k}_{s}"] = d.get(f"{k}_{s}", 0) + int(r[f"{k}_{s}"] or 0)
    return out


def check(data, only=None):
    """Hold every county we hold against the state. -> list of lines."""
    st, mine = data["counties"], ours()
    lines, exact, off = [], 0, []
    for county in sorted(mine):
        if only and county not in only:
            continue
        s = st.get(county.upper())
        if not s:
            lines.append(f"{county:<14} no state figure")
            continue
        ours_tot = sum(mine[county][k] for k in CAND.values())
        state_tot = sum(v["total"] for v in s.values())
        d = ours_tot - state_tot
        # A county that publishes no split prints zeros in the split columns;
        # comparing those to the state would report a false mismatch, so the
        # split check only runs where we actually have one.
        has_split = any(mine[county].get(f"{k}_{x}")
                        for k in CAND.values() for x in ("eday", "mail", "prov"))
        bits = []
        if has_split:
            for x in ("eday", "mail", "prov"):
                dx = (sum(mine[county][f"{k}_{x}"] for k in CAND.values())
                      - sum(v[x] for v in s.values()))
                if dx:
                    bits.append(f"{x} {dx:+,}")
        # The state's own published total does not always equal the sum of its
        # own vote-method columns -- Lancaster's Votes field is 3 below its
        # eday+mail+prov, Bedford's is 46 above. Where every split cell of
        # ours matches the state's and only the totals differ, the
        # disagreement is inside the state's figures, not between ours and
        # theirs, and reporting it as our mismatch sends someone hunting for
        # three votes that are not missing.
        state_parts = sum(v["eday"] + v["mail"] + v["prov"] for v in s.values())
        state_internal = state_parts - state_tot
        if has_split and not bits and d != 0 and d == state_internal:
            exact += 1
            lines.append(f"ok* {county:<14}{mine[county]['precincts']:>5} prec  "
                         f"ours {ours_tot:>9,}  state {state_tot:>9,}  "
                         f"{d:+,}   [every split matches; the state's own "
                         f"total is {state_internal:+,} against its own "
                         f"splits]")
            continue
        mark = "ok  " if d == 0 and not bits else "OFF "
        if d == 0 and not bits:
            exact += 1
        else:
            off.append(county)
        lines.append(f"{mark}{county:<14}{mine[county]['precincts']:>5} prec  "
                     f"ours {ours_tot:>9,}  state {state_tot:>9,}  "
                     f"{d:+,}" + (f"   [{', '.join(bits)}]" if bits else ""))
    lines.append(f"\n{exact} of {exact + len(off)} reconcile"
                 + (" (ok* = matches the state's splits exactly, where the"
                    " state's own total disagrees with them)" if any(
                        l.startswith("ok*") for l in lines) else "")
                 + (f"; off: {', '.join(off)}" if off else ""))
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("counties", nargs="*")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-refresh", action="store_true")
    args = ap.parse_args()

    data = load(refresh=not args.no_refresh)
    st = data["counties"]
    print(f"state figures fetched {data['fetched']}  ({len(st)} counties, "
          f"{sum(totals(data).values()):,} governor votes statewide)")

    if args.check:
        for line in check(data, set(args.counties) or None):
            print(line)
        return

    want = args.counties or sorted(st)
    for county in want:
        s = st.get(county.upper())
        if not s:
            print(f"{county}: not a county the state lists")
            continue
        tot = sum(v["total"] for v in s.values())
        print(f"\n{county}  {tot:,}")
        for k in ("shapiro", "garrity", "krawchuk"):
            v = s[k]
            print(f"  {k:<10}{v['total']:>9,}   eday {v['eday']:>8,}  "
                  f"mail {v['mail']:>8,}  prov {v['prov']:>6,}")


if __name__ == "__main__":
    sys.exit(main())
