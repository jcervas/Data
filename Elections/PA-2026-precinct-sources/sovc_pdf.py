#!/usr/bin/env python3
"""Read a Dominion "Statement of Votes Cast" out of a PDF.

The other report Pennsylvania counties post. Where Electionware wraps its
headers into a puzzle, this one is flat: fixed columns, declared once per page,
and a label and its numbers always on the same line. The geography comes first
and the contests hang under it:

    Statement of Votes Cast by Geography                      Page: 1 of 24
      WAYNE COUNTY, NOVEMBER 3, 2026 GENERAL ELECTION, Nov 03, 2026  2026-11-09
      All Precincts, All Districts, All Counter Groups, ... All Boxes  11:24:05
      Total Ballots Cast: 21708, Registered Voters: 36885, Turnout: 58.85%
                        35 precincts reported out of 35 total
      Choice                      Votes     Vote %      ED       MI      PR
    Precinct BERLIN TOWNSHIP #1
       GOVERNOR AND LIEUTENANT GOVERNOR (Vote for 1)
       571 ballots (0 over voted ballots, 0 overvotes, 3 undervotes),
           938 registered voters, turnout 60.87%
           JOSH SHAPIRO                190     33.45%     130      58       2
           STACY GARRITY               365     64.26%     324      40       1
           KEN KRAWCHUK                 11      1.94%      10       1       0
           Write-in                      2      0.35%       2       0       0
           Total                       568    100.00%     466      99       3
           Overvotes                     0
           Undervotes                    3

Two things to be careful about.

**Not every geography is a precinct.** After its 35 precincts, Wayne's report
adds an "All Precincts" section carrying the county totals -- same contests,
same shape, numbers fifty times larger. Taking it for a precinct would double
the county. Only a geography introduced as "Precinct <name>" is one.

**A page break lands mid-contest.** Waymart Borough's governor block is cut
between its "Write-in" row and its "Total", with six lines of page furniture
in between, so the furniture is dropped and the contest carries on rather than
being restarted.

The same generator writes a county-wide "Unofficial Results" version of this
report, which several counties post *instead* of the per-precinct one
(Lycoming's is one). That file parses to a single "All Precincts" geography and
so yields nothing here, which is the right answer.

Every contest is checked against the "Total" row the report prints itself, and
every row's Votes column against the sum of its buckets.

Interface matches `electionware_pdf`: `to_text`, `parse`, `check`.
`python3 sovc_pdf.py <file.pdf> [County]` dumps what it found.
"""
import os
import re
import sys

from electionware_pdf import to_text, runs

# Page furniture. Each of these lines ends in the page number, the run date,
# the run time, or is one of the report's fixed "summary for" lines -- none of
# which a data row ever does.
FURNITURE = re.compile(
    r"^\s*(?:.*Page:\s*\d+\s*of\s*\d+"            # title + page number
    r"|.*\d{4}-\d{2}-\d{2}\s*$"                   # county/election + run date
    r"|.*\d{1,2}:\d{2}:\d{2}\s*$"                 # county name + run time
    r"|.*,\s*All Districts,"                      # "All Precincts, All ..."
    r"|.*Total Ballots Cast:"
    r"|.*precincts reported out of"
    r"|Choice\s+Votes\b.*)$", re.I)
# Wayne prints "Choice Votes Vote % ED MI PR"; Perry drops the Vote % column,
# so it is optional here and header_buckets reads whatever columns remain.
HEADER = re.compile(r"^\s*Choice\s+Votes(?:\s+Vote\s*%)?(?:\s|$)", re.I)
PRECINCT = re.compile(r"^\s*Precinct\s+(\S.*?)\s*$")
# Any other geography heading: "All Precincts", "District 1", a counting group.
GEOGRAPHY = re.compile(r"^\S")
CONTEST = re.compile(r"^\s*(.+?)\s*\(Vote for \d+\)")
BALLOTS = re.compile(r"^\s*([\d,]+)\s+ballots\b.*?([\d,]+)\s+registered voters"
                     r"(?:.*?turnout\s+([\d.]+)%)?", re.I)
STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})\s*$", re.M)
TIME = re.compile(r"^\s*.*?(\d{1,2}:\d{2}:\d{2})\s*$", re.M)
NUM = re.compile(r"-?[\d,]*\d(?:\.\d+)?%?")
TALLY = re.compile(r"^(Total(\s+Votes)?|Overvotes|Undervotes|Unresolved"
                   r"\s+Write-In|Times Cast|Contest Totals)$", re.I)
TOTAL_ROW = re.compile(r"^Total(\s+Votes)?$", re.I)
# ED / MI / PR, or the words, depending on the county's column setup.
BUCKET_WORD = [("eday", re.compile(r"^(ed|election\s*day|in[-\s]?person)$", re.I)),
               ("mail", re.compile(r"^(mi|mail|mail[-\s]?in|absentee"
                                   r"|ab|vbm)$", re.I)),
               ("prov", re.compile(r"^(pr|prov|provisional)$", re.I))]
BUCKET_NAME = {"eday": "Election Day", "mail": "Mail", "prov": "Provisional"}


def header_buckets(line):
    """'Choice Votes Vote % ED MI PR' -> ['Election Day','Mail','Provisional'].

    Anything the map does not recognize is kept under its own name rather than
    guessed at, so an unexpected column shows up in the output instead of
    being silently folded into one of these three.
    """
    cols = [t for _, _, t in runs(line)][1:]      # drop "Choice"
    out = []
    for text in cols:
        if re.fullmatch(r"Votes|Vote\s*%|%|Total", text, re.I):
            continue
        for key, pat in BUCKET_WORD:
            if pat.match(text):
                out.append(BUCKET_NAME[key])
                break
        else:
            out.append(text)
    return out


def parse(text, county):
    """-> (long rows, turnout rows, snapshot, [warnings])."""
    rows, turn, warns = [], [], []
    m = STAMP.search(text)
    stamp = m.group(1) if m else ""
    t = TIME.search(text)
    if m and t:
        stamp = f"{stamp} {t.group(1)}"

    cols, precinct, contest, seen_turnout = [], None, None, set()
    for lineno, line in enumerate(text.replace("\f", "\n").split("\n"), 1):
        if not line.strip():
            continue
        if HEADER.match(line):
            cols = header_buckets(line)
            continue
        if FURNITURE.match(line):
            continue

        m = PRECINCT.match(line)
        if m:
            precinct, contest = m.group(1), None
            continue
        if GEOGRAPHY.match(line):
            # A geography that is not a precinct: "All Precincts" and friends
            # carry the same contests with county-wide numbers.
            precinct, contest = None, None
            continue
        if precinct is None:
            continue

        m = CONTEST.match(line)
        if m:
            contest = m.group(1).strip()
            continue
        m = BALLOTS.match(line)
        if m and precinct not in seen_turnout:
            seen_turnout.add(precinct)
            turn.append({"county": county, "precinct": precinct,
                         "registered": m.group(2).replace(",", ""),
                         "ballots_cast": m.group(1).replace(",", ""),
                         "turnout_pct": m.group(3) or "", "snapshot": stamp})
            continue
        if m or contest is None:
            continue

        cells = runs(line)
        if not cells or not re.search(r"[A-Za-z]", cells[0][2]):
            continue
        label = cells[0][2]
        vals = [x for x in NUM.findall(line[cells[0][1]:]) if "%" not in x]
        if TALLY.match(label) or not vals:
            continue
        if len(vals) != len(cols) + 1:
            warns.append(f"L{lineno} {precinct} / {contest} / {label}: "
                         f"{len(vals)} values, expected {len(cols) + 1}")
            continue
        nums = [int(x.replace(",", "") or 0) for x in vals]
        if nums[0] != sum(nums[1:]):
            warns.append(f"L{lineno} {precinct} / {contest} / {label}: "
                         f"Votes {nums[0]} != {' + '.join(map(str, nums[1:]))}")
        for name, v in zip(cols, nums[1:]):
            rows.append({"county": county, "precinct": precinct,
                         "contest": contest, "contest_key": "",
                         "choice": label, "party": "", "vote_type": name,
                         "votes": v, "snapshot": stamp})
    return rows, turn, stamp, warns


def check(rows, text):
    """Hold each contest against the "Total" row the report prints itself."""
    want = {}
    precinct = contest = None
    for line in text.replace("\f", "\n").split("\n"):
        if not line.strip() or HEADER.match(line) or FURNITURE.match(line):
            continue
        m = PRECINCT.match(line)
        if m:
            precinct, contest = m.group(1), None
            continue
        if GEOGRAPHY.match(line):
            precinct, contest = None, None
            continue
        if precinct is None:
            continue
        m = CONTEST.match(line)
        if m:
            contest = m.group(1).strip()
            continue
        cells = runs(line)
        if not cells or not contest or BALLOTS.match(line):
            continue
        if TOTAL_ROW.match(cells[0][2]):
            vals = [x for x in NUM.findall(line[cells[0][1]:]) if "%" not in x]
            if vals:
                want[(precinct, contest)] = int(vals[0].replace(",", ""))

    got = {}
    for r in rows:
        k = (r["precinct"], r["contest"])
        got[k] = got.get(k, 0) + r["votes"]
    bad = [(k, want[k], got.get(k, 0)) for k in sorted(want)
           if want[k] != got.get(k, 0)]
    return len(want), bad


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: sovc_pdf.py <file.pdf|file.txt> [County]")
    path = sys.argv[1]
    county = sys.argv[2] if len(sys.argv) > 2 else \
        os.path.basename(path).split(".")[0].title()
    text = to_text(path)
    rows, turn, stamp, warns = parse(text, county)
    n, bad = check(rows, text)
    gov = sum(r["votes"] for r in rows
              if re.search(r"governor", r["contest"], re.I))
    print(f"{county}: {len({r['precinct'] for r in rows})} precincts, "
          f"{len(rows):,} rows, {gov:,} governor votes, snapshot {stamp}")
    print(f"  contest totals checked {n}, mismatched {len(bad)}, "
          f"warnings {len(warns)}")
    for w in warns[:8]:
        print("  warn", w)
    for k, a, b in bad[:8]:
        print(f"  mismatch {k}: report {a}, parsed {b}")


if __name__ == "__main__":
    main()
