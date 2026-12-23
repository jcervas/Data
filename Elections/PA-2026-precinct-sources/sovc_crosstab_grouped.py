#!/usr/bin/env python3
"""The rotated Dominion cross-tab again, but with each precinct split by vote
method -- and with cells withheld for voter privacy.

`sovc_crosstab_pdf.py` reads the layout where one precinct is one row. This is
the same report with "Counting Group" broken out, so a precinct is **four**
rows:

    Barnett Township
                  Election Day     38      72
                       Mail-In      8      10
                   Provisional      0       0
                         Total     46      82

Handing that to the ungrouped reader gives four "precincts" called Election
Day, Mail-In, Provisional and Total, each holding the whole county, which is
why Jefferson was tagged `sovc_crosstab_pdf_grouped` and left out rather than
parsed wrongly. Everything geometric is identical, so the hard parts -- the
rotated headers, the side-by-side panels, matching a cell to its column by
nearest centre -- are imported from that module rather than rewritten. What
is new here is only which label a cell's row belongs to.

**Telling the two kinds of label apart takes no clustering.** The precinct
name sits at its panel's left margin (x0 = 20.0 in the left panel, 399.2 in
the right) and the method labels are right-aligned under it (x1 = 123.9 and
503.1). So a label is a method when its text says so, and a cell's precinct is
then the nearest non-method label above its method label in the same panel.
The county's own group heading repeats the county name and is skipped.

**The withheld cells are recoverable, which is the point of this file.**
Jefferson prints `****` wherever a vote-method cell would expose how a very
small group voted -- "**** - Insufficient Turnout to Protect Voter Privacy",
404 of them across 51 pages. That was recorded here as making the county
unusable. It does not, because **the report withholds the parts and still
prints the Total**:

    Beaver Township   Election Day 31 / 155, Mail-In ****, Provisional 0 / 0,
                      Total 39 / 157

Shapiro's mail figure is 39 - 31 - 0 = 8 and Garrity's is 2. A precinct's
totals are therefore never in doubt, and a withheld part is arithmetic as long
as it is the only one missing for that candidate. Where two or more are
missing the split genuinely cannot be recovered, and those are reported rather
than guessed: the Total row is still emitted so the county reconciles, and the
warning names the precinct.

So the contract is: **totals always exact, splits exact wherever the report
left enough to derive them.**
"""
import os
import re
import sys

import sovc_crosstab_pdf as X

WANTS_PDF = True

# The "Counting Group" sub-rows. "Total" closes a precinct's group and is the
# figure the other three must add up to.
METHOD = re.compile(r"^(Election Day|Mail[\s-]?In|Provisional|Absentee|"
                    r"Early Voting|Vote Center|Total)$", re.I)
# A cell the report withheld.
REDACT = re.compile(r"^\*{2,}$")
# The label the parts are checked against, and the one not emitted as a split.
IS_TOTAL = re.compile(r"^Total$", re.I)
# Dominion prints an empty "Cumulative" group in every contest.
CUM = re.compile(r"^Cumulative(\s*-\s*Total)?$", re.I)
# The method names this folder uses, which build.canon_votetype understands.
AS = {"election day": "Election Day", "mail-in": "Mail", "mailin": "Mail",
      "mail in": "Mail", "provisional": "Provisional",
      "absentee": "Absentee", "early voting": "Early Voting",
      "vote center": "Election Day"}
_TOTALS = {}


def method_of(text):
    key = re.sub(r"\s+", " ", text).strip().lower()
    return AS.get(key, "")


def parse(path, county):
    """-> (long rows, turnout rows, snapshot, [warnings]).

    The same four-value interface as the other readers.
    """
    rows, turn, warns = [], [], []
    stamp = ""
    # (contest, precinct, method) -> {column: raw}. `None` for a withheld cell,
    # kept rather than dropped so the arithmetic below can see it is missing.
    tally, order = {}, []
    totals = {}
    contest = None

    for pageno, page in enumerate(X.pages(path), 1):
        blocks = page["blocks"]
        if not stamp:
            for b in blocks:
                flat = [w[4] for ln in b["lines"] for w in ln]
                if len(flat) >= 2 and X.STAMP.match(flat[0]) \
                        and X.CLOCK.match(flat[1]):
                    stamp = " ".join(flat[:3] if len(flat) > 2
                                     and X.AMPM.match(flat[2]) else flat[:2])
                    break
        for b in blocks:
            flat = [w for ln in b["lines"] for w in ln]
            if any(X.rotated(w) for w in flat):
                continue
            m = X.CONTEST.match(" ".join(w[4] for w in flat))
            if m:
                contest = re.sub(r"\s+", " ", m.group(1)).strip()
        heads = X.columns(blocks)
        if not heads:
            continue

        hdr_bottom = max(b["y1"] for b in blocks if X.is_header(b))
        methods, names, cells = [], [], []
        for b in blocks:
            if X.is_header(b) or b["y0"] <= hdr_bottom:
                continue
            flat = [w for ln in b["lines"] for w in ln]
            text = re.sub(r"\s+", " ", " ".join(w[4] for w in flat)).strip()
            if len(flat) == 1 and (X.CELL.match(flat[0][4])
                                   or REDACT.match(flat[0][4])):
                cells.append((flat[0], b))
            elif not text or X.CONTEST.match(text):
                continue
            elif METHOD.match(text):
                methods.append((text, b))
            elif text.lower() == county.lower() + " county" \
                    or text.lower() == county.lower():
                continue          # the county's own group heading
            else:
                names.append((text, b))
        if not methods:
            continue

        for (x0, y0, x1, y1, raw), b in cells:
            mid_y, mid_x = (y0 + y1) / 2, (x0 + x1) / 2
            best, bestd = None, 1e9
            for centre, name in heads:
                d = abs(centre - mid_x)
                if d < bestd:
                    best, bestd = name, d
            if best is None or bestd > 40:
                warns.append(f"p{pageno} x={mid_x:.0f} '{raw}': no column "
                             f"centre within 40pt")
                continue
            # The method label on this cell's row, to its left and nearest.
            meth, methx, methb = None, -1e9, None
            for text, lb in methods:
                if lb["x1"] >= x0 or lb["x1"] <= methx:
                    continue
                if lb["y0"] - 2 <= mid_y <= lb["y1"] + 2:
                    meth, methx, methb = text, lb["x1"], lb
            if meth is None:
                # The county's closing total is printed as ONE ungrouped line
                # -- "Jefferson County - Total  4,720  10,072" -- with no
                # counting-group sub-rows under it, so it arrives here rather
                # than above. It is the figure every column is checked
                # against, and skipping it silently left the check comparing
                # against Dominion's empty "Cumulative" bucket, which is all
                # zeros and made every contest look wrong.
                for text, nb in names:
                    if nb["x1"] >= x0 or not (nb["y0"] - 2 <= mid_y
                                              <= nb["y1"] + 2):
                        continue
                    if X.TOTAL_ROW.search(text) and not CUM.match(text):
                        totals.setdefault((contest, "Total"), {})[best] = raw
                    break
                continue          # a statistics panel with no counting groups
            # The precinct is the nearest name above it in the same panel.
            prec, precy = None, -1e9
            for text, nb in names:
                if nb["y0"] > methb["y0"] + 2:
                    continue
                if not (methb["x1"] - 240 <= nb["x0"] <= methb["x1"]):
                    continue
                if nb["y0"] > precy:
                    prec, precy = text, nb["y0"]
            if prec is None:
                warns.append(f"p{pageno} y={mid_y:.0f} '{raw}' ({best}): no "
                             f"precinct name above its '{meth}' row")
                continue
            if CUM.match(prec):
                # Dominion's catch-all bucket, zero in every cell. It is not
                # the county total and must not be stored as one.
                continue
            if X.TOTAL_ROW.search(prec):
                totals.setdefault((contest, meth), {})[best] = raw
                continue
            key = (contest, prec, re.sub(r"\s+", " ", meth).strip())
            if key not in tally:
                tally[key] = {}
                order.append(key)
            tally[key][best] = None if REDACT.match(raw) else raw

    def num(s):
        if s is None or s.upper() == "N/A" or s.endswith("%"):
            return None
        return int(s.replace(",", ""))

    # Turnout: the statistics panel carries Registered Voters and Times Cast
    # per counting group; the precinct's figure is its Total row.
    for (contest, prec, meth), got in ((k, tally[k]) for k in order):
        if not IS_TOTAL.match(meth):
            continue
        reg = num(got.get("Registered Voters"))
        cast = num(got.get("Times Cast")) or num(got.get("Voters Cast"))
        if (reg is not None or cast is not None) \
                and not any(t["precinct"] == prec for t in turn):
            turn.append({"county": county, "precinct": prec,
                         "registered": "" if reg is None else reg,
                         "ballots_cast": "" if cast is None else cast,
                         "turnout_pct": "", "snapshot": stamp})

    # Now the votes, one precinct-contest at a time so the parts can be held
    # against the Total and a single withheld part derived from it.
    derived = withheld = 0
    seen = {}
    for (contest, prec, meth) in order:
        if contest is None:
            continue
        seen.setdefault((contest, prec), {})[meth] = tally[(contest, prec, meth)]
    for (contest, prec), groups in seen.items():
        total = groups.get("Total") or {}
        parts = {m: g for m, g in groups.items() if not IS_TOTAL.match(m)}
        columns = {c for g in groups.values() for c in g}
        for col in sorted(columns):
            if X.NOT_A_CHOICE.match(col) or X.TOTAL_COL.match(col):
                continue
            tot = num(total.get(col)) if total.get(col) is not None else None
            known = {m: num(g[col]) for m, g in parts.items()
                     if g.get(col) is not None}
            missing = [m for m, g in parts.items() if g.get(col) is None
                       and col in g]
            if len(missing) == 1 and tot is not None:
                known[missing[0]] = tot - sum(v for v in known.values()
                                              if v is not None)
                derived += 1
                missing = []
            elif missing:
                withheld += len(missing)
                warns.append(f"{prec} / {contest} / {col}: "
                             f"{len(missing)} withheld cell(s) "
                             f"({', '.join(sorted(missing))}) and no way to "
                             f"derive them -- the Total is still exact")
            party = ""
            pm = re.search(r"\((DEM|REP|LIB|GRN|IND|CST|NOP|FWD)\)\s*$", col)
            choice = col
            if pm:
                party, choice = pm.group(1), col[:pm.start()].strip()
            if missing:
                # The split cannot be recovered, so the precinct is carried by
                # its total alone rather than by parts that do not add up.
                if tot is not None:
                    rows.append({"county": county, "precinct": prec,
                                 "contest": contest, "contest_key": "",
                                 "choice": choice, "party": party,
                                 "vote_type": "Total", "votes": tot,
                                 "snapshot": stamp})
                continue
            got = 0
            for m, v in sorted(known.items()):
                if v is None:
                    continue
                got += v
                rows.append({"county": county, "precinct": prec,
                             "contest": contest, "contest_key": "",
                             "choice": choice, "party": party,
                             "vote_type": method_of(m) or m, "votes": v,
                             "snapshot": stamp})
            if tot is not None and got != tot:
                warns.append(f"{prec} / {contest} / {col}: parts sum to {got}, "
                             f"the report's Total says {tot}")
    if derived:
        warns.append(f"[note] {derived} withheld cell(s) recovered by "
                     f"subtraction from the precinct's own Total")
    if withheld:
        warns.append(f"[note] {withheld} withheld cell(s) left unsplit")
    _TOTALS[os.path.abspath(path)] = totals
    return rows, turn, stamp, warns


def check(rows, path):
    """Hold each contest against the county's own '- Total' row."""
    totals = _TOTALS.get(os.path.abspath(path), {})
    got, bad = {}, []
    for r in rows:
        got[(r["contest"], r["choice"])] = \
            got.get((r["contest"], r["choice"]), 0) + int(r["votes"])
    n = 0
    for (contest, meth), cols in totals.items():
        if not IS_TOTAL.match(meth or ""):
            continue
        for col, raw in cols.items():
            if X.NOT_A_CHOICE.match(col) or X.TOTAL_COL.match(col):
                continue
            if raw is None or raw.endswith("%"):
                continue
            choice = re.sub(r"\s*\((?:DEM|REP|LIB|GRN|IND|CST|NOP|FWD)\)$",
                            "", col).strip()
            want = int(raw.replace(",", ""))
            mine = got.get((contest, choice), 0)
            n += 1
            if mine != want:
                bad.append((f"{contest} / {choice}", want, mine))
    return n, bad


if __name__ == "__main__":
    rows, turn, stamp, warns = parse(sys.argv[1], sys.argv[2])
    n, bad = check(rows, sys.argv[1])
    print(f"{len(rows):,} rows, {len(turn)} turnout, stamp {stamp}, "
          f"{n} county totals checked, {len(bad)} off")
    for w in warns[:20]:
        print("  ", w)
    for k, a, b in bad[:20]:
        print(f"   mismatch {k}: report {a:,}, summed {b:,}")
