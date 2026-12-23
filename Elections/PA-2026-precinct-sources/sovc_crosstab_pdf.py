#!/usr/bin/env python3
"""Read a Dominion "Statement of Votes Cast" printed as a rotated cross-tab.

The third report shape Pennsylvania counties post, and the one that needs
geometry rather than text. `sovc_pdf.py` reads Dominion's "by Geography"
layout, where a precinct's choices are rows and their numbers sit on the same
line as their label. This is the other option in the same Dominion report
designer -- SOVC by *contest* -- and it transposes the table: precincts become
the rows, candidates become the columns, and because a candidate's name does
not fit in a column that holds a four-digit number, the generator prints the
names **rotated ninety degrees**. Carbon posts this one, and so does Jefferson.

`pdftotext -layout` cannot recover it. A rotated name comes out as a stack of
short fragments, interleaved with the fragments of its neighbours, and three
other things in the layout are positional rather than textual:

**The table is split into panels.** A contest wider than the page is cut into
groups of columns, and each group repeats the precinct column beside it. Page
4 of Carbon's file is two panels side by side -- Times Cast / Registered
Voters at x=20, then Shapiro / Garrity at x=399 -- so "Banks Township" appears
twice on one line with different numbers after each.

**A precinct name wraps, and its number does not.** "Franklin Township -
Independent" prints over two lines at y 258.6-276.8, while its 454 sits on
neither of them: at y 264.0-271.5, centred between the two. Clustering a page
into rows by y therefore splits the name away from its own numbers. What makes
it tractable is that poppler groups the wrapped name into one *block*, so the
block's y-extent is the row's band and a cell belongs to whichever band
contains it.

**Numbers are right-aligned and headers are centred.** A column's cells share
an xMax to a tenth of a point; its rotated header sits above, centred on
roughly the same x. The two are matched on nearest centre, which on this
report leaves gaps of 50 points or more between candidates -- not a judgement
call.

So this reads word bounding boxes (`pdftotext -bbox-layout`) instead of laid-out
text. A word is rotated when it is taller than it is wide and more than one
character long, which keeps a single "0" cell -- 4.3pt wide, 7.5pt tall -- out
of the headers.

Nothing is trusted on faith: the report prints a **Total Votes** column beside
the candidates and a **county total row** under them, so every precinct is
checked across its own row and every column against the county's own figure.

What this report does NOT carry is a vote-method split. Its header says "SOVC
for: All Contests, All Districts, All Counting Groups", and the counting groups
are summed rather than broken out, so every row comes back with vote type
"Total" -- the same honest `split=none` that Bucks and Greene get -- and
`build.py` keeps those out of the `_eday/_mail/_prov` columns.

Interface matches `electionware_pdf` and `sovc_pdf`: `parse`, `check`.
`python3 sovc_crosstab_pdf.py <file.pdf> [County]` dumps what it found.
"""
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

# "Governor and Lieutenant Governor (Vote for 1)" -- the contest title, and the
# only horizontal text on a contest's first page that carries a vote-for.
CONTEST = re.compile(r"^(.*?)\s*\(Vote for \d+\)\s*$", re.I)
# A numeric cell: 1,009 / 0 / 54.21% / N/A.
CELL = re.compile(r"^-?[\d,]+(?:\.\d+)?%?$|^N/A$", re.I)
# The column headings that are not candidates. "Times Cast" is the ballot
# count, "Registered Voters" the roll, "Total Votes" the contest's own sum.
NOT_A_CHOICE = re.compile(r"^(Times Cast|Registered Voters|Total Votes"
                          r"|% Turnout|Voters Cast|Precinct)$", re.I)
TOTAL_COL = re.compile(r"^Total Votes$", re.I)
# Rows that are a geography group heading or a total rather than a precinct.
# "CARBON COUNTY" and "Carbon County" open the group; "... - Total" closes it;
# "Cumulative" is the generator's empty catch-all bucket.
TOTAL_ROW = re.compile(r"-\s*Total$", re.I)
CUMULATIVE = re.compile(r"^Cumulative$", re.I)
STAMP = re.compile(r"^(\d{1,2}/\d{1,2}/\d{4})$")
CLOCK = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)$")
AMPM = re.compile(r"^[AP]M$", re.I)
# A write-in column: Dominion prints each resolved name as its own column
# headed "Qualified Write In <name>", and they are kept as named write-ins
# rather than folded, the way the Electionware report's sub-rows are.
WRITEIN = re.compile(r"^(?:Qualified |Unqualified )?Write[\s-]?In\b", re.I)


# parse() is handed a path rather than laid-out text, which is the one way
# this parser differs from the other two, so fetch_pdf.py asks before calling.
WANTS_PDF = True
# The county's own total rows, per file, so check() needs no second read.
_TOTALS = {}


def pages(path):
    """-> [{'w','h','stamp','blocks': [ {'x0','y0','x1','y1','lines'} ]}].

    `lines` is a list of lists of (x0, y0, x1, y1, text). The block grouping
    is poppler's, and it is the one thing holding a wrapped precinct name
    together, so it is kept rather than flattened.
    """
    if not path.lower().endswith(".pdf"):
        sys.exit("sovc_crosstab_pdf reads word boxes, so it needs the PDF")
    out = subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8",
                          path, "-"], capture_output=True, timeout=900)
    if out.returncode != 0 or not out.stdout.strip():
        sys.exit("pdftotext -bbox-layout failed (need poppler)")
    xml = re.sub(rb"<!DOCTYPE[^>]*>", b"", out.stdout)
    xml = xml.replace(b' xmlns="http://www.w3.org/1999/xhtml"', b"")
    root = ET.fromstring(xml)
    got = []
    for page in root.iter("page"):
        blocks = []
        for block in page.iter("block"):
            lines = []
            for line in block.iter("line"):
                ws = [(float(w.get("xMin")), float(w.get("yMin")),
                       float(w.get("xMax")), float(w.get("yMax")),
                       (w.text or "").strip())
                      for w in line.iter("word")]
                ws = [w for w in ws if w[4]]
                if ws:
                    lines.append(ws)
            if not lines:
                continue
            flat = [w for ln in lines for w in ln]
            blocks.append({"x0": min(w[0] for w in flat),
                           "y0": min(w[1] for w in flat),
                           "x1": max(w[2] for w in flat),
                           "y1": max(w[3] for w in flat),
                           "lines": lines})
        got.append({"w": float(page.get("width")),
                    "h": float(page.get("height")), "blocks": blocks})
    return got


def rotated(word):
    """A header word, printed sideways: taller than wide, and not one digit."""
    x0, y0, x1, y1, text = word
    return len(text) > 1 and (y1 - y0) > 1.3 * (x1 - x0)


def is_header(block):
    """A block of rotated column headings rather than a row of the table.

    Not "every word is rotated": a two-letter word is about as tall as it is
    wide whichever way it is printed, so the "In" of "Qualified Write In Katie
    Muth" fails the ratio test and would disqualify its whole block -- which
    is exactly what dropped five write-in columns and left 864 cells with no
    column to belong to. One rotated word is enough to place a block, and what
    rules a block out is holding a bare number, which no heading does and
    every data cell is.
    """
    flat = [w for ln in block["lines"] for w in ln]
    return (any(rotated(w) for w in flat)
            and not any(CELL.match(w[4]) for w in flat))


def header_name(block):
    """A rotated block -> the candidate name, read in print order.

    The name is rotated ninety degrees counter-clockwise, so one printed line
    runs up the page (later words have the smaller y) and successive wrapped
    lines march to the right. Reading it the other way round turns "Stacy
    Garrity/Jason Richey (REP)" into "(REP) Richey Garrity/Jason Stacy", which
    is not a name any county wrote.
    """
    parts = []
    for line in sorted(block["lines"], key=lambda ln: min(w[0] for w in ln)):
        parts += [w[4] for w in sorted(line, key=lambda w: -w[3])]
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def columns(page_blocks):
    """-> ([(centre, name)], [label_origin]) for one page.

    Candidate columns come from the rotated header blocks; the panels' label
    columns come from where the precinct names start. Both are x positions,
    because on this report neither is recoverable from the text.
    """
    heads = []
    for b in page_blocks:
        if is_header(b):
            name = header_name(b)
            if name:
                heads.append(((b["x0"] + b["x1"]) / 2, name))
    return sorted(heads)


def parse(path, county):
    """-> (long rows, turnout rows, snapshot, [warnings]).

    The same four-value interface as `electionware_pdf.parse` and
    `sovc_pdf.parse`, except that what it takes is the PDF's path: the report
    is positional, so there is no laid-out text to hand it. `WANTS_PDF` says
    so, and `fetch_pdf.py` reads it.
    """
    rows, turn, warns = [], [], []
    stamp = ""
    # Per precinct: {column name: value}, accumulated across panels and pages.
    tally, order = {}, []
    totals = {}            # the county's own "- Total" row, per column
    contest = None
    seen_contests = []

    for pageno, page in enumerate(pages(path), 1):
        blocks = page["blocks"]
        if not stamp:
            for b in blocks:
                flat = [w[4] for ln in b["lines"] for w in ln]
                if len(flat) >= 2 and STAMP.match(flat[0]) \
                        and CLOCK.match(flat[1]):
                    stamp = " ".join(flat[:3] if len(flat) > 2
                                     and AMPM.match(flat[2]) else flat[:2])
                    break
        # A contest title is horizontal, alone in its block, with a vote-for.
        for b in blocks:
            flat = [w for ln in b["lines"] for w in ln]
            if any(rotated(w) for w in flat):
                continue
            m = CONTEST.match(" ".join(w[4] for w in flat))
            if m:
                contest = re.sub(r"\s+", " ", m.group(1)).strip()
                if contest not in seen_contests:
                    seen_contests.append(contest)
        heads = columns(blocks)
        if not heads:
            continue

        # Label blocks: horizontal, all-text, in the table body (below the
        # rotated headers). Their x0 values are the panels' label origins.
        hdr_bottom = max(b["y1"] for b in blocks if is_header(b))
        labels, cells = [], []
        for b in blocks:
            if is_header(b):
                continue
            flat = [w for ln in b["lines"] for w in ln]
            text = re.sub(r"\s+", " ", " ".join(w[4] for w in flat)).strip()
            if b["y0"] <= hdr_bottom:
                continue
            if all(CELL.match(w[4]) for w in flat) and len(flat) == 1:
                cells.append((flat[0], b))
            elif text and not CONTEST.match(text):
                labels.append((text, b))
        if not labels:
            continue
        # Panels need no discovery. Columns never share an x between panels,
        # because panels sit side by side, so the nearest header centre is
        # unambiguous on its own. And a cell's row is the nearest label block
        # to its LEFT whose own y-extent contains it -- which is the panel
        # rule without having to find the panels, and is what keeps a wrapped
        # name attached to a number printed between its two lines.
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
            row, rowx = None, -1e9
            for text, lb in labels:
                if lb["x1"] >= x0 or lb["x1"] <= rowx:
                    continue
                if lb["y0"] - 2 <= mid_y <= lb["y1"] + 2:
                    row, rowx = text, lb["x1"]
            if row is None:
                warns.append(f"p{pageno} y={mid_y:.0f} x={mid_x:.0f} '{raw}' "
                             f"({best}): no label block to its left on that row")
                continue
            key = (contest, row)
            if TOTAL_ROW.search(row) or CUMULATIVE.match(row):
                totals.setdefault(key, {})[best] = raw
                continue
            if key not in tally:
                tally[key] = {}
                order.append(key)
            tally[key][best] = raw

    def num(s):
        if s is None or s.upper() == "N/A":
            return None
        if s.endswith("%"):
            return None
        return int(s.replace(",", ""))

    # Statistics belong to the turnout file, not to a contest.
    for (contest, precinct), got in zip(order, (tally[k] for k in order)):
        reg = num(got.get("Registered Voters"))
        cast = num(got.get("Times Cast")) or num(got.get("Voters Cast"))
        if reg is not None or cast is not None:
            if not any(t["precinct"] == precinct for t in turn):
                turn.append({"county": county, "precinct": precinct,
                             "registered": "" if reg is None else reg,
                             "ballots_cast": "" if cast is None else cast,
                             "turnout_pct": "", "snapshot": stamp})
        if contest is None:
            continue
        printed = num(got.get("Total Votes"))
        summed = 0
        for name, raw in sorted(got.items()):
            if NOT_A_CHOICE.match(name):
                continue
            v = num(raw)
            if v is None:
                continue
            summed += v
            party = ""
            pm = re.search(r"\((DEM|REP|LIB|GRN|IND|CST|NOP|FWD)\)\s*$", name)
            choice = name
            if pm:
                party, choice = pm.group(1), name[:pm.start()].strip()
            rows.append({"county": county, "precinct": precinct,
                         "contest": contest, "contest_key": "",
                         "choice": choice, "party": party,
                         "vote_type": "Total", "votes": v, "snapshot": stamp})
        if printed is not None and printed != summed:
            warns.append(f"{precinct} / {contest}: Total Votes {printed} != "
                         f"{summed} summed across the candidate columns")
    _TOTALS[os.path.abspath(path)] = totals
    return rows, turn, stamp, warns


def check(rows, path):
    """Hold each contest's columns against the county's own total row.

    The report closes every contest with a "<geography> - Total" line, which
    is arithmetic the county printed and not an assumption made here. A
    contest with no such line is simply not checked.
    """
    import collections
    totals = _TOTALS.get(os.path.abspath(path), {})
    got = collections.defaultdict(int)
    for r in rows:
        got[(r["contest"], f'{r["party"]} {r["choice"]}'.strip())] += r["votes"]
    want, bad = {}, []
    for (contest, row), cols in totals.items():
        if not TOTAL_ROW.search(row) or "COUNTY" not in row.upper():
            continue
        for name, raw in cols.items():
            if NOT_A_CHOICE.match(name) or raw.upper() == "N/A" \
                    or raw.endswith("%"):
                continue
            pm = re.search(r"\((DEM|REP|LIB|GRN|IND|CST|NOP|FWD)\)\s*$", name)
            key = (contest, f"{pm.group(1)} {name[:pm.start()].strip()}"
                   if pm else name)
            want[key] = int(raw.replace(",", ""))
    for k in sorted(want):
        if want[k] != got.get(k, 0):
            bad.append((k, want[k], got.get(k, 0)))
    return len(want), bad


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: sovc_crosstab_pdf.py <file.pdf> [County]")
    path = sys.argv[1]
    county = sys.argv[2] if len(sys.argv) > 2 else \
        os.path.basename(path).split(".")[0].title()
    rows, turn, stamp, warns = parse(path, county)
    n, bad = check(rows, path)
    precincts = sorted({r["precinct"] for r in rows})
    gov = sum(r["votes"] for r in rows
              if re.search(r"governor", r["contest"], re.I))
    print(f"{county}: {len(precincts)} precincts, {len(rows):,} rows, "
          f"{gov:,} governor votes, snapshot {stamp}")
    print(f"  contest totals checked {n}, mismatched {len(bad)}, "
          f"warnings {len(warns)}, turnout rows {len(turn)}")
    for w in warns[:10]:
        print("  warn", w)
    for k, a, b in bad[:10]:
        print(f"  mismatch {k}: report {a}, parsed {b}")


if __name__ == "__main__":
    main()
