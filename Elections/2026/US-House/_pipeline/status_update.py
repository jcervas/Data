#!/usr/bin/env python3
"""Refresh `_status/<ST>.json` from the state's CSV after a fetch + build.

The status record is the durable provenance for a state (SCHEMA.md). This
helper recomputes the numbers that come straight from the CSV, records what the
caller knows about the source (official or not, the state's own version id and
timestamp), and appends one entry to `history` so the unofficial -> certified
sequence stays readable. It never touches vote numbers.

Usage (run from US-House/):

    python3 -I _pipeline/status_update.py NC \
        --official false \
        --source-version "results_pct_20261103.zip, ENR import 11/24/2026 16:05" \
        --source-timestamp 2026-11-24T21:05:00Z \
        --validation "precinct rows sum to SBE district totals exactly, 14/14 CDs" \
        --note "Refreshed after the state canvass."

Fields it computes from `<ST>_2026_house_precinct.csv`:
    n_rows, n_precincts (distinct county_fips x precinct), n_counties,
    n_districts, total_votes (every row, UNDER/OVER included, as before),
    retrieved (the newest `retrieved` in the CSV)

Fields it sets from arguments (omitted arguments keep the existing value):
    official, source_version, source_timestamp, source_url, source_name,
    format, validation, status, county_level_share, expected_precinct_date,
    revisit_after

Always set: refreshed (now, UTC), history[] (+1 entry).

It refuses to write if the CSV fails validate.py, so a status record can never
describe a file that breaks the schema. `--allow-invalid` exists for recording
a failure honestly (status partial, with a note), not for hiding one.
`--no-csv` records a state that has no CSV (blocked, pending) without
inventing counts.
"""
import argparse
import csv
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
STATUS_DIR = os.path.join(BASE, "_status")

sys.path.insert(0, BASE)
import validate  # noqa: E402  (BASE/validate.py)


def utcnow():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tri(v):
    if v is None:
        return None
    v = v.strip().lower()
    if v in ("true", "yes", "1"):
        return True
    if v in ("false", "no", "0"):
        return False
    if v in ("null", "none", "unknown"):
        return None
    raise SystemExit(f"--official must be true/false/null, got {v!r}")


def csv_stats(path):
    n, tot, pre, cty, cds, newest = 0, 0, set(), set(), set(), ""
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            n += 1
            tot += int(r["votes"])
            pre.add((r["county_fips"], r["precinct"]))
            cty.add(r["county_fips"])
            cds.add(int(r["district"]))
            newest = max(newest, r["retrieved"])
    return {
        "n_rows": n,
        "n_precincts": len(pre),
        "n_counties": len(cty),
        "n_districts": len(cds),
        "total_votes": tot,
        "retrieved": newest or None,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("state")
    ap.add_argument("--official")
    ap.add_argument("--source-version")
    ap.add_argument("--source-timestamp")
    ap.add_argument("--source-url")
    ap.add_argument("--source-name")
    ap.add_argument("--format")
    ap.add_argument("--validation")
    ap.add_argument("--status", choices=sorted(validate_statuses()))
    ap.add_argument("--county-level-share", type=float)
    ap.add_argument("--expected-precinct-date")
    ap.add_argument("--revisit-after")
    ap.add_argument("--note", help="appended to notes, dated")
    ap.add_argument("--by", default="manual",
                    help="who refreshed it (manual, pipeline, ...)")
    ap.add_argument("--no-csv", action="store_true")
    ap.add_argument("--allow-invalid", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    st = a.state.upper()
    path = os.path.join(STATUS_DIR, f"{st}.json")
    rec = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
    rec.setdefault("state", st)

    csv_path = os.path.join(BASE, f"{st}_2026_house_precinct.csv")
    stats = None
    if not a.no_csv:
        if not os.path.exists(csv_path):
            raise SystemExit(f"{st}: no {os.path.basename(csv_path)}; use --no-csv")
        _, _, errs, _, _ = validate.check(csv_path)
        if errs and not a.allow_invalid:
            for e in errs[:20]:
                print("  !", e, file=sys.stderr)
            raise SystemExit(f"{st}: CSV fails validate.py ({len(errs)} errors); not recording")
        stats = csv_stats(csv_path)
        rec.update(stats)

    sets = {
        "official": tri(a.official) if a.official is not None else rec.get("official"),
        "source_version": a.source_version,
        "source_timestamp": a.source_timestamp,
        "source_url": a.source_url,
        "source_name": a.source_name,
        "format": a.format,
        "validation": a.validation,
        "status": a.status,
        "county_level_share": a.county_level_share,
        "expected_precinct_date": a.expected_precinct_date,
        "revisit_after": a.revisit_after,
    }
    for k, v in sets.items():
        if v is None:
            continue
        # "--revisit-after null" clears a field; it must not store the word
        rec[k] = None if isinstance(v, str) and v.strip().lower() in ("null", "none") else v
    rec.setdefault("source_version", None)
    rec.setdefault("source_timestamp", None)

    now = utcnow()
    rec["refreshed"] = now
    if a.note:
        prev = rec.get("notes") or ""
        rec["notes"] = (f"[{now[:10]}] {a.note}" + (" | " + prev if prev else ""))
    hist = rec.setdefault("history", [])
    hist.append({
        "refreshed": now,
        "by": a.by,
        "status": rec.get("status"),
        "official": rec.get("official"),
        "source_version": rec.get("source_version"),
        "source_timestamp": rec.get("source_timestamp"),
        "retrieved": rec.get("retrieved"),
        "n_rows": rec.get("n_rows"),
        "total_votes": rec.get("total_votes"),
        **({"note": a.note} if a.note else {}),
    })

    # stable key order: the original contract first, additions after
    order = ["state", "status", "precinct_level_available", "official",
             "source_name", "source_url", "source_version", "source_timestamp",
             "format", "retrieved", "refreshed", "n_precincts", "n_counties",
             "n_districts", "n_rows", "total_votes", "validation",
             "county_level_share", "expected_precinct_date", "revisit_after",
             "county_site_fallback", "notes"]
    out = {k: rec[k] for k in order if k in rec}
    out.update({k: v for k, v in rec.items() if k not in out and k != "history"})
    out["history"] = hist

    text = json.dumps(out, indent=2, ensure_ascii=False) + "\n"
    if a.dry_run:
        print(text)
        return 0
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)
    s = stats or {}
    print(f"{st}: status={out.get('status')} official={out.get('official')} "
          f"rows={s.get('n_rows')} votes={s.get('total_votes')} "
          f"version={out.get('source_version')!r}")
    return 0


def validate_statuses():
    return {"collected", "partial", "no_precinct_yet", "county_sites_only",
            "no_precinct_ever", "blocked"}


if __name__ == "__main__":
    sys.exit(main())
