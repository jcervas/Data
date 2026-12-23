#!/usr/bin/env python3
"""Read Dominion's "Election Summary Report" filtered to one precinct.

Dominion's precinct-level report is usually the Statement of Votes Cast, which
`sovc_pdf.py` and the two cross-tab readers handle. Armstrong posts something
else: the *Election Summary Report* -- the county-wide summary -- run 62 times
over, once per precinct, each as its own PDF. The precinct is named in the
report's own filter line rather than in a section heading:

    Page: 1 of 2                                        11/9/2026 2:11:52 PM

                               Election Summary Report
                                    General Election
                                   Armstrong County
                                   November 03, 2026
        Summary for: All Contests, Apollo Borough, All Tabulators, All
                                  Counting Groups
                      2026 General Election Unofficial Results
    Elector Group      Counting Group   Voters Cast  Registered Voters Turnout
    ...
    Total              Election Day            343                      38.93%
                       Mail                     47                       5.33%
                       Provisional               0                       0.00%
                       Total                   390                881   44.27%

    GOVERNOR/LIEUTENANT GOVERNOR (Vote for 1)
    DEM,REP,LIB
    Candidate               Party    Election Day   Mail  Provisional   Total
    STACY GARRITY/JASON
                            REP               178     14            0      192
    RICHEY
    JOSH SHAPIRO/AUSTIN
                            DEM               151     32            0      183
    DAVIS
    Total Votes                               342     46            0      388

                                     Election Day   Mail  Provisional   Total
    KATIE MUTH               WRITE-IN           0      0            0        0
    Scatter                  WRITE-IN           0      0            0        0
    Unresolved Write-In                         0      0            0        0

Four things make this harder than it looks.

**A candidate's name wraps around its own numbers.** The ticket is too wide
for the name column, so it is set on two lines with the row's party and vote
counts between them -- "STACY GARRITY/JASON", then the numeric line, then
"RICHEY". Reading the label as the text to the left of the first number gives
"REP" and loses the candidate entirely. Taking the line above would give
"STACY GARRITY/JASON" and silently drop "RICHEY", and a name set on three
lines would lose two of them.

What resolves it without counting lines or guessing: the report is a table, so
a name cell is set vertically centered against its own row. Every unattached
text line is therefore assigned to the *nearest* numeric row, which puts the
line above and the line below onto the same candidate and needs no special
case for a one-line name (there is nothing unattached), a two-line one, or a
three-line one. Ties are reported rather than guessed at.

**The precinct name wraps too**, because it sits inside a sentence. The filter
line is joined until it has its closing "All Tabulators" before the name is
taken out of it, and a file whose filter reads "All Districts" is the
county-wide roll-up rather than a precinct and is refused.

**Write-ins are a second table inside the same contest**, headed by the bucket
row alone with no "Candidate Party" line, and they *are* included in the
contest's "Total Votes" -- Apollo's congress race prints 214 + 175 = 389 for
its two candidates and a total of 390, the difference being one write-in. So
`check()` sums the write-in rows along with the candidates, and a county whose
write-ins were being dropped would show up as every contest short.

**The columns are read, not assumed.** They are Election Day / Mail /
Provisional / Total here, and the header is classified the same way
`electionware_pdf.py` does it so that a county labeling them differently needs
no change.

`check()` holds every contest's parsed rows against the "Total Votes" line the
report prints itself, per vote-method column and not only on the total, so a
column read into the wrong bucket shows up as a mismatch.

Used by `fetch_pdf.py`; `python3 dominion_summary_pdf.py <file.pdf|file.txt>`
dumps what it found for one file.
"""
import os
import re
import sys

import electionware_pdf

WANTS_PDF = False

# The report's own title, and the filter line that names the precinct.
TITLE = re.compile(r"^\s*Election Summary Report\s*$", re.M)
FILTER = re.compile(r"Summary for:\s*(.+)$", re.M)
FILTER_FULL = re.compile(r"Summary for:\s*All Contests,\s*(.+?),\s*"
                         r"All Tabulators", re.S)
# "Page: 1 of 2                                   11/9/2026 2:11:52 PM"
STAMP = re.compile(r"^Page:\s*\d+\s+of\s+\d+\s+"
                   r"(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?\s*"
                   r"(?:AM|PM)?)\s*$", re.M)
PAGE = re.compile(r"^Page:\s*\d+\s+of\s+\d+\b")
# A contest heading, after wrapped headings have been joined.
CONTEST = re.compile(r"^(\S.*?)\s*\(Vote for \d+\)\s*$")
# The "(Vote for 1)" suffix breaks across lines two ways, "(Vote" + "for 1)"
# and "(Vote for" + "1)", so an unclosed heading is joined forward.
OPEN_VOTE = re.compile(r"\(Vote(\s+for)?\s*$")
# The list of parties on the ballot for a contest: "DEM,REP,LIB".
PARTY_LINE = re.compile(r"^[A-Z]{2,4}(?:,[A-Z]{2,4})*$")
# The party sits in its own column, so it is separated from the name by the
# gap between columns -- two spaces at least, or it is the whole label because
# the name wrapped away from it. Matching it anywhere at the end of the label
# instead would eat the suffix of "Unresolved Write-In", which is a choice the
# report prints with no party at all.
PARTY = re.compile(r"(?:^|\s{2,})(DEM|REP|LIB|GRN|IND|CST|NOP|NPA|OTH|FWD"
                   r"|KEY|SAM|WRITE-IN)\s*$", re.I)
TOTAL_VOTES = re.compile(r"^Total Votes\b", re.I)
# A whole-number cell. Percentages are matched too so that a stats row is
# never mistaken for a contest row on its count of numbers.
NUM = re.compile(r"(?<![\d,.%])(\d[\d,]*)(?![\d,]*[.%])")
ANYNUM = re.compile(r"\d")
# The turnout row of the statistics block: cast, registered, percent.
TURNOUT = re.compile(r"^\s+Total\s+([\d,]+)\s+([\d,]+)\s+([\d.]+)%\s*$")
# The statistics block's own column header, which ends the region we skip.
STATS = re.compile(r"^\s*Elector Group\s+Counting Group\b")

BUCKET = [("provision", "Provisional"), ("mail", "Mail"),
          ("absentee", "Mail"), ("early", "Early Voting"),
          ("election", "Election Day"), ("day", "Election Day")]


def to_text(path):
    return electionware_pdf.to_text(path)


def bucket_of(word):
    w = word.lower()
    for key, name in BUCKET:
        if key in w:
            return name
    return None


def header_columns(line):
    """A bucket header line -> the column names, left to right.

    -> None when the line is not a bucket header. A header must carry a
    "Total" column and at least one vote-method column; the "Candidate Party"
    prefix is optional, because the write-in table under each contest repeats
    the buckets without it.
    """
    runs = [m.group().strip() for m in re.finditer(r"\S+(?: \S+)*?(?=\s{2,}|$)",
                                                   line.strip())]
    if not runs:
        return None
    names, total = [], False
    for run in runs:
        if run.lower() in ("candidate", "party"):
            continue
        if run.strip().lower() == "total":
            total = True
            continue
        got = bucket_of(run)
        if got is None:
            return None
        names.append(got)
    if not total or not names:
        return None
    return names


def _heading_part(line):
    """Could this line be an earlier line of a contest heading?

    A heading starts at column 0, which rules out everything the table sets
    indented, and it is not one of the structural lines. "60TH LEGISLATIVE"
    carries a number, so a heading cannot be told from a data row by having
    none; it is told apart by having nowhere near a full row of them.
    """
    if not line.strip() or line[:1].isspace():
        return False
    if header_columns(line) is not None or TOTAL_VOTES.match(line.strip()):
        return False
    if PARTY_LINE.match(line.strip()):
        return False
    return len(NUM.findall(line)) < 3


def join_headings(lines):
    """Join a contest heading that wrapped, keeping the line count the same.

    The nearest-row rule below measures in line positions, so a line removed
    here would move every name fragment after it. The joined text is gathered
    onto the line that carries the "(Vote for n)" and the others are blanked
    rather than dropped.

    A heading wraps in both directions and both happen in the same county.
    Armstrong's 63rd district breaks after "(Vote for", leaving the heading
    open, while its 60th breaks before the parenthesis entirely:

        REPRESENTATIVE IN THE GENERAL ASSEMBLY 63TH DISTRICT (Vote for
        1)
        REPRESENTATIVE IN THE GENERAL ASSEMBLY 60TH LEGISLATIVE
        DISTRICT (Vote for 1)

    Joining forward alone reads the second as a contest named "DISTRICT", and
    the two state house races in the county then collapse into one.
    """
    out = list(lines)
    for i, line in enumerate(out[:-1]):
        if OPEN_VOTE.search(line) and out[i + 1].strip():
            out[i] = line.rstrip() + " " + out[i + 1].strip()
            out[i + 1] = ""
    for i, line in enumerate(out):
        if not CONTEST.match(line):
            continue
        j, pre = i - 1, []
        while j >= 0 and _heading_part(out[j]):
            pre.insert(0, out[j].strip())
            out[j] = ""
            j -= 1
        if pre:
            out[i] = " ".join(pre) + " " + line.strip()
    return out


def precinct_of(text):
    """The precinct the report was filtered to, or None for the roll-up."""
    m = FILTER.search(text)
    if not m:
        return None
    # The filter sentence wraps; join forward until it is complete.
    lines = text[m.start():].split("\n")
    buf = ""
    for line in lines[:6]:
        buf += " " + line.strip()
        if "All Tabulators" in buf:
            break
    full = FILTER_FULL.search(re.sub(r"\s+", " ", buf))
    if not full:
        return None
    name = full.group(1).strip()
    if re.fullmatch(r"All Districts?", name, re.I):
        return None           # the county-wide roll-up, not a precinct
    return name


def parse(text, county):
    """-> (rows, turnout rows, stamp, warnings) for one precinct's report."""
    rows, turn, warns = [], [], []
    stamp_m = STAMP.search(text)
    stamp = stamp_m.group(1).strip() if stamp_m else ""
    precinct = precinct_of(text)
    if precinct is None:
        warns.append("no precinct in the 'Summary for' line -- roll-up?")
        return rows, turn, stamp, warns

    lines = join_headings(text.replace("\f", "\n").split("\n"))

    # Turnout, from the last statistics row that carries a percentage.
    started = False
    for i, line in enumerate(lines):
        if STATS.match(line):
            started = True
            continue
        if started:
            if CONTEST.match(line):
                break
            m = TURNOUT.match(line)
            if m:
                turn = [{"county": county, "precinct": precinct,
                         "registered": m.group(2).replace(",", ""),
                         "ballots_cast": m.group(1).replace(",", ""),
                         "turnout_pct": m.group(3),
                         "snapshot": stamp}]

    # Walk the contests. Within one contest a numeric row is a choice (or the
    # "Total Votes" tally) and every other line of text is a fragment of some
    # candidate's wrapped name, attached afterwards to the nearest row.
    contest, cols = None, None
    blocks = []            # [(contest, [(idx, label, party, cells)], [frags])]
    cur, frags = [], []
    for i, line in enumerate(lines):
        if PAGE.match(line) or not line.strip():
            continue
        m = CONTEST.match(line)
        if m:
            if contest:
                blocks.append((contest, cur, frags))
            contest, cols, cur, frags = m.group(1).strip(), None, [], []
            continue
        if contest is None:
            continue
        got = header_columns(line)
        if got is not None:
            if cols is not None and got != cols:
                warns.append(f"{precinct} / {contest}: columns changed "
                             f"{cols} -> {got}")
            cols = got
            continue
        if cols is None:
            continue           # the "DEM,REP,LIB" line, or the title's wrap
        nums = list(NUM.finditer(line))
        if len(nums) != len(cols) + 1:
            if ANYNUM.search(line):
                warns.append(f"{precinct} / {contest}: "
                             f"{len(nums)} numbers, expected {len(cols) + 1}"
                             f" -- {line.strip()[:48]!r}")
            elif not PARTY_LINE.match(line.strip()):
                frags.append((i, line.strip()))
            continue
        label = line[:nums[0].start()].strip()
        party = ""
        pm = PARTY.search(label)
        if pm:
            party = pm.group(1).upper()
            label = label[:pm.start()].strip()
        cells = [int(m.group(1).replace(",", "")) for m in nums]
        cur.append((i, label, party, cells))
    if contest:
        blocks.append((contest, cur, frags))

    for contest, got, frags in blocks:
        # Attach each loose line to the nearest numeric row. A name set on one
        # line leaves nothing loose; two or three lines attach to the row they
        # straddle, which is their own.
        names = {idx: [] for idx, _, _, _ in got}
        # The "Total Votes" tally is a row of numbers but never a name, and it
        # sits directly under the last candidate -- whose own name wraps onto
        # the line between them. Leaving it in the running would make that
        # line equidistant between the two every time.
        targets = [r for r in got if not TOTAL_VOTES.match(r[1])]
        for idx, textline in frags:
            if not targets:
                warns.append(f"{precinct} / {contest}: loose text "
                             f"{textline[:40]!r} with no row to attach to")
                continue
            best = min(targets, key=lambda r: (abs(r[0] - idx), r[0]))
            tied = [r for r in targets if abs(r[0] - idx) == abs(best[0] - idx)]
            if len(tied) > 1:
                warns.append(f"{precinct} / {contest}: {textline[:36]!r} is "
                             f"equidistant between two rows")
            names[best[0]].append((idx, textline))
        for idx, label, party, cells in got:
            parts = sorted(names[idx] + ([(idx, label)] if label else []))
            choice = " ".join(t for _, t in parts).strip()
            if TOTAL_VOTES.match(choice):
                continue
            if not choice:
                warns.append(f"{precinct} / {contest}: a row with "
                             f"{cells} has no candidate name")
                continue
            # The report prints a Total beside the buckets, so each row
            # carries its own check that no column was missed or doubled.
            if cells[-1] != sum(cells[:-1]):
                warns.append(f"{precinct} / {contest} / {choice}: TOTAL "
                             f"{cells[-1]} != {' + '.join(map(str, cells[:-1]))}")
            rows += [{"county": county, "precinct": precinct,
                      "contest": contest, "contest_key": "",
                      "choice": choice,
                      "party": "" if party == "WRITE-IN" else party,
                      "vote_type": name, "votes": v, "snapshot": stamp}
                     for name, v in zip(cols, cells[:-1])]
    return rows, turn, stamp, warns


def check(rows, text):
    """Hold each contest's parsed rows against its own "Total Votes" line.

    Checked per vote-method column rather than only on the total, so a column
    read into the wrong bucket is caught. -> (checked, [(key, report, parsed)]).
    """
    lines = join_headings(text.replace("\f", "\n").split("\n"))
    precinct = precinct_of(text)
    want, contest, cols = {}, None, None
    for line in lines:
        m = CONTEST.match(line)
        if m:
            contest, cols = m.group(1).strip(), None
            continue
        got = header_columns(line)
        if got is not None:
            cols = got
            continue
        if contest and cols and TOTAL_VOTES.match(line.strip()):
            nums = list(NUM.finditer(line))
            if len(nums) == len(cols) + 1:
                for name, m2 in zip(cols, nums):
                    want[(contest, name)] = int(m2.group(1).replace(",", ""))

    bad = []
    for (contest, name), total in sorted(want.items()):
        parsed = sum(int(r["votes"]) for r in rows
                     if r["contest"] == contest and r["vote_type"] == name)
        if parsed != total:
            bad.append((f"{precinct} / {contest} / {name}", total, parsed))
    return len(want), bad


def main():
    path = sys.argv[1]
    text = to_text(path) if path.lower().endswith(".pdf") else open(path).read()
    rows, turn, stamp, warns = parse(text, "?")
    n, bad = check(rows, text)
    print(f"{os.path.basename(path)}  stamp {stamp}  "
          f"{len({r['precinct'] for r in rows})} precinct  "
          f"{len(rows)} rows  {n} totals checked  {len(bad)} off")
    for t in turn:
        print(f"  turnout: {t['ballots_cast']} of {t['registered']} "
              f"({t['turnout_pct']}%)")
    for r in rows:
        print(f"  {r['contest'][:38]:<38} {r['choice'][:30]:<30} "
              f"{r['party']:<4} {r['vote_type']:<13} {r['votes']:>7}")
    for w in warns:
        print("  warn", w)
    for k, a, b in bad:
        print(f"  mismatch {k}: report {a}, parsed {b}")


if __name__ == "__main__":
    main()
