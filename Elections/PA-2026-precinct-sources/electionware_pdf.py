#!/usr/bin/env python3
"""Read the ES&S Electionware "Summary Results Report" out of a PDF.

A good share of Pennsylvania's counties run ES&S, and the report they post is
the same one every time -- the footer says so outright ("Report generated with
Electionware"). It repeats, once per precinct, a statistics block and then one
block per contest:

    Summary Results Report                              UNOFFICIAL RESULTS
    General Election
    November 3, 2026                                           FRANKLIN COUNTY

    ANTRIM 1
     STATISTICS
                                                         Provisional
                                TOTAL   Election Day Mail Votes
                                                           Votes
    Registered Voters - Total   2,131
                                1,226      1,062      164         0
    Ballots Cast - Total
    ...
    GOVERNOR and LIEUTENANT GOVERNOR
    Vote For 1
                                        Election            Provisional
                                TOTAL   VOTE %   Day   Mail Votes  Votes
    DEM Shapiro / Davis           366   29.85%   258      108        0
    ...
    Write-In Totals                 0    0.00%     0        0        0
        Write-In: Scattered         0    0.00%     0        0        0
    Total Votes Cast            1,224   99.84%  1,060      164       0
      Overvotes                     1    0.08%     1        0        0
      Undervotes                    1    0.08%     1        0        0
      Contest Totals            1,226  100.00%  1,062      164       0

Four things make this harder than it looks, and each is handled below.

**The bucket columns are not the same county to county.** Mercer labels them
Election Day / Absentee / Provisional, Franklin and Juniata Election Day / Mail
Votes / Provisional Votes, Lawrence ELECTION DAY / MAIL VOTE / PROVISIONAL
VOTE, Tioga Election Day / Absentee/Mail-in Ballots / Provisional, and some
print a VOTE % column while others do not. So the header is read rather than
assumed. Each header word is classified -- anything saying "election" or "day"
belongs to the in-person column, "mail" or "absentee" to the mail column,
"provision" to the provisional one -- and the columns are ordered by where
those words sit on the page, not by which line of the wrap they landed on.
Reading order would get Franklin wrong (its "Provisional" is on the line above
its "Mail Votes"); horizontal position gets every one of the five right.

**The statistics block comes out of order.** In Franklin, Juniata and Lawrence
the numbers are extracted *above* their own label -- the row reads "1,226
1,062 164 0" and then "Ballots Cast - Total" on the next line. Mercer and Tioga
put label and numbers on one line. Both are handled by pairing each label with
whichever numeric row is adjacent to it.

**The precinct name repeats on every page.** A precinct's contests spill across
pages, and each page restates the three-line report header and then the
precinct name, so the name is read per page rather than per statistics block.
A page whose fourth line is the statistics marker, or a contest with "Vote For"
under it, is the county-wide section (Tioga leads with one) and is skipped.

**Labels can contain digits.** Juniata has a choice literally named "Write-In:
scattered 1", so the label is taken as the first whitespace-delimited column
and the values are read only from what follows it.

Nothing here is trusted on faith: `check()` holds every contest's parsed
choices against the "Total Votes Cast" line the report prints itself, so a
column read wrong or a choice missed shows up as a mismatch rather than as a
plausible number.

Used by `fetch_pdf.py`; `python3 electionware_pdf.py <file.pdf|file.txt>` dumps
what it found for one file.
"""
import os
import re
import shutil
import subprocess
import sys

# Lines the report puts on every page that are not data.
# Page furniture, which differs by county: "Precinct Summary - 11/10/2026
# 1:58 PM", "Election Summary - ...", Cumberland's "Precinct Report - Result
# Book - ...", the Electionware credit line, a bare page number.
# Lackawanna's footer reads "LACKAWANNA PRECINCT - 11/09/2026 11:33AM  Page 1
# of 326" -- the page number is on the line but not at the start of it, so the
# "Page n of m" arm is matched anywhere rather than anchored. Left unmatched,
# that line parses as a choice with two numbers and 326 warnings follow.
# Venango puts the report's full title before the date -- "Precinct Summary
# No Write-in Names - 12/19/2022  9:23 AM   1 of 88", "Precinct Summary
# Report - w/Write-In Names - 06/05/2023 ... 1 of 943" -- with no "Page"
# before the count, so neither arm above caught it and every page added a
# phantom choice. That, not the title, is what mismatched 882 of 1,086 totals
# on its 2023 primary file (and 88 of 180 on its 2022 general). The second
# arm takes a "... Summary <anything> - <date>" line; it needs the date, so
# the report's own first line ("... Summary Report - w/Write-In Names   OFFICIAL
# RESULTS") still reaches HEADER1. Checked 2026-11-15 against all 277 readable
# PDFs in snapshots/: rows, turnout, stamp and warnings identical for each.
FOOTER = re.compile(r"^\s*(?:(?:Precinct|Election)\s+(?:Summary|Report)\s*-\s*"
                    r"|(?:Precinct|Election)\s+Summary\b[^\n]*?-\s*"
                    r"\d{1,2}/\d{1,2}/\d{2,4}\b"
                    r"|Report generated with)"
                    r"|^.*?Page \d+ of \d+\s*$", re.I)
# Blair titles the same report "Precinct Summary Results Report" and Somerset
# puts "Precinct Breakdown" beside the title, so the prefix is optional.
# Venango titles it "Precinct Summary Report - w/Write-In Names" -- the word
# "Results" is absent, so it is optional too. That widening was once refused
# on the strength of a measurement (882 of 1,086 contest totals mismatched)
# that was real but misread: it was taken on Venango's 2023 *primary* file,
# and the mismatches came from its footer (see FOOTER), not its title. With
# both fixes its precinct reports give 44 precincts and not one total off:
# 180 checked (2022 general), 1,086 (2023 primary), 639 (2023 general), 929
# (2024 primary), 356 (2024 general, titled "Summary Results Report"). What the widening must NOT start accepting is the
# county-wide file Venango posts under the sibling name "Election Summary
# Report - w/Write-in Names", and it does not: that title starts on "Election"
# rather than on an optional "Precinct", so it still fails to match.
HEADER1 = re.compile(r"^\s*(?:Precinct\s+)?Summary (?:Results )?Report", re.I)
STATS = re.compile(r"^\s*(STATISTICS|Statistics)\b")
VOTE_FOR = re.compile(r"^\s*Vote For\b", re.I)
# "Precinct Summary - 11/10/2026 1:58 PM", Cumberland's "Precinct Report -
# Result Book - ...", and Lackawanna's "LACKAWANNA PRECINCT - 11/09/2026
# 11:33AM", where the word before the dash is the only one of the three.
STAMP = re.compile(r"(?:(?:Precinct|Election)\s+(?:Summary|Report)|Precinct)"
                   r"[^\n]*?-\s*"
                   r"(\d{1,2}/\d{1,2}/\d{4}"
                   r"\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM)?)", re.I)
# A numeric cell: 1,226 / 29.85% / 57.53% / 0.
NUM = re.compile(r"-?[\d,]*\d(?:\.\d+)?%?")
PARTY = re.compile(r"^(DEM|REP|LIB|GRN|IND|CST|NOP|NPA|OTH|FWD|KEY|SAM)\s+",
                   re.I)
# Rows inside a contest block that are tallies, not choices.
TALLY = re.compile(r"^\s*(Total Votes( Cast)?|Contest Totals|Overvotes"
                   r"|Undervotes|Times Cast|Precincts? (Reporting|Complete"
                   r"|Partially Reported)|Number of Precincts)\s*$", re.I)
TOTAL_VOTES = re.compile(r"^Total Votes( Cast)?$", re.I)
# A write-in name listed under "Write-In Totals" rather than beside it.
SUB_WRITEIN = re.compile(r"^\s*(Write-In:|Not Assigned)", re.I)
# Statistics rows worth keeping.
REGISTERED = re.compile(r"^Registered Voters\b", re.I)
BALLOTS = re.compile(r"^Ballots Cast - Total\b", re.I)
TURNOUT = re.compile(r"^Voter Turnout\b", re.I)

# What a header word says its column is. Everything else in a header -- TOTAL,
# VOTE, %, Votes, Ballots, and the fragments the wrap leaves behind ("al", "L",
# "AL VOTE") -- names no bucket of its own and is ignored.
# Matched on a prefix, because the wrap can break a label mid-word: Lebanon
# prints "ELECTIO / N DAY", "MAIL / IN/ABSE / NTEE" and "PROVISI / ONAL".
#
# Venango's 2026 report adds a fifth column, "Undated Ballots": mail ballots
# whose outer envelope carries no handwritten date, counted in their own
# column. They are mail votes, so the column is named "Mail (undated)" and
# build.py's canon_votetype folds it into mail by its name. It is checked
# first because "Undated" must not fall through to any other bucket.
BUCKET_WORD = [("undated", re.compile(r"^undated", re.I)),
               ("eday", re.compile(r"electio|^day$|^ed$", re.I)),
               ("mail", re.compile(r"mail|absent", re.I)),
               ("prov", re.compile(r"provisi", re.I))]
BUCKET_NAME = {"eday": "Election Day", "mail": "Mail", "prov": "Provisional",
               "undated": "Mail (undated)"}


def to_text(path):
    """PDF -> layout-preserving text.

    `pdftotext -layout` (poppler) is what this parser is written against: it
    keeps the column positions, which is the only thing holding the wrapped
    header together. pypdf's layout mode is close enough to fall back on.
    """
    if path.lower().endswith(".txt"):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    exe = shutil.which("pdftotext")
    if exe:
        out = subprocess.run([exe, "-layout", "-enc", "UTF-8", path, "-"],
                             capture_output=True, timeout=600)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8", "replace")
    try:
        import pypdf
    except ImportError:
        sys.exit("need pdftotext (brew install poppler) or pypdf to read a PDF")
    rdr = pypdf.PdfReader(path)
    return "\f".join(p.extract_text(extraction_mode="layout")
                     for p in rdr.pages)


def runs(line):
    """Columns of a layout line: (start, end, text), split on 2+ spaces."""
    return [(m.start(), m.end(), m.group().strip())
            for m in re.finditer(r"\S(?:\S| (?! ))*", line)]


def split_label(line):
    """('DEM Shapiro / Davis', ['366','29.85%','258','108','0']).

    The label is the first column, taken whole, because a choice can have a
    digit in its name ("Write-In: scattered 1"). Values are read from what
    follows it, so two cells that ran together still come out as two numbers.
    """
    cols = runs(line)
    if not cols:
        return None, []
    if re.search(r"[A-Za-z]", cols[0][2]):
        return cols[0][2], NUM.findall(line[cols[0][1]:])
    return None, NUM.findall(line)


def header_buckets(lines):
    """Wrapped header lines -> the bucket columns, left to right on the page.

    Every word is placed at its own absolute column, including words inside a
    run that a single space held together ("Election Absentee Provision"), and
    each bucket is put where the middle of its words is. That ordering is the
    physical column order, which is what a data row's values are in.
    """
    seen = {}
    for line in lines:
        for start, _, text in runs(line):
            for word in text.split(" "):
                at = start + text.index(word)
                for key, pat in BUCKET_WORD:
                    if pat.search(word):
                        seen.setdefault(key, []).append(at + len(word) / 2)
                        break
    order = sorted(seen, key=lambda k: sum(seen[k]) / len(seen[k]))
    return [BUCKET_NAME[k] for k in order]


def parse(text, county):
    """-> (long rows, turnout rows, snapshot, [warnings])."""
    rows, turn, warns = [], [], []
    m = STAMP.search(text)
    stamp = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""

    for pageno, page in enumerate(text.split("\f"), 1):
        body = [l for l in page.split("\n")
                if l.strip() and not FOOTER.match(l)]
        if not body or not HEADER1.match(body[0]):
            continue                       # not a report page
        body = body[3:]                    # title, election name, date+county
        if not body:
            continue
        # The page's 4th line is the precinct, unless this is the county-wide
        # section -- which opens on its statistics, or straight on a contest.
        if STATS.match(body[0]) or (len(body) > 1 and VOTE_FOR.match(body[1])):
            continue
        precinct = body[0].strip()

        contest, cols, mode, hdr, prev, pending = None, [], None, [], "", None
        wrapped = []          # rows whose choice name may continue on the next line
        lines = body[1:]
        for i, line in enumerate(lines):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if STATS.match(line):
                contest, mode, hdr, pending = "STATISTICS", "hdr", [], None
                cut = line.lower().index("statistics") + len("statistics")
                if line[cut:].strip():
                    hdr.append(" " * cut + line[cut:])
                continue
            if VOTE_FOR.match(line):
                contest, mode, hdr, pending = prev.strip(), "hdr", [], None
                continue

            label, vals = split_label(line)
            if mode == "hdr":
                if not vals:               # still inside the wrapped header
                    hdr.append(line)
                    continue
                cols, mode = header_buckets(hdr), "rows"
            # A line of text with no numbers is either the next contest's
            # name or the rest of a choice's name. A contest name always has
            # "Vote For" under it, which settles it. The contest name has to
            # be remembered whatever the mode, because a page can open on one,
            # straight under the precinct it continues.
            if label is not None and not vals:
                if wrapped and not VOTE_FOR.match(nxt):
                    for r in wrapped:        # "Write-In: JEFFREY" + "SCHOTT"
                        r["choice"] = f'{r["choice"]} {label}'.strip()
                    wrapped = []
                else:
                    prev = line
                continue
            if mode != "rows" or contest is None:
                continue
            if label is None:              # numbers printed above their label
                pending = vals
                continue
            prev = line

            if contest == "STATISTICS":
                v, pending = vals or pending or [], None
                if REGISTERED.match(label):
                    turn.append({"county": county, "precinct": precinct,
                                 "registered": v[0].replace(",", "") if v else "",
                                 "ballots_cast": "", "turnout_pct": "",
                                 "snapshot": stamp})
                elif turn and turn[-1]["precinct"] == precinct:
                    if BALLOTS.match(label):
                        turn[-1]["ballots_cast"] = \
                            v[0].replace(",", "") if v else ""
                    elif TURNOUT.match(label):
                        turn[-1]["turnout_pct"] = v[0].rstrip("%") if v else ""
                continue

            pending = None
            if TALLY.match(label):
                continue
            nums = [x for x in vals if "%" not in x]
            if len(nums) != len(cols) + 1:
                warns.append(f"p{pageno} {precinct} / {contest} / {label}: "
                             f"{len(nums)} values, expected {len(cols) + 1}")
                continue
            # The report prints a TOTAL beside the buckets, so every row
            # carries a check that no bucket column was missed or read twice.
            # It says nothing about their order, a sum being a sum -- that
            # comes from the header positions and was confirmed against the
            # state's own vote-method split. It matters most for the counties
            # (Cumberland, Huntingdon) whose report omits "Total Votes Cast"
            # and so leaves `check()` nothing to work with.
            cells = [int(x.replace(",", "") or 0) for x in nums]
            # Forest prints only a TOTAL column, no vote-method buckets at
            # all: the row is then a single "Total" cell (the same vote type
            # Bucks and Greene use for "no split"), and there is no bucket
            # sum to hold it against.
            if not cols:
                use, cells = ["Total"], [0] + cells
                bucketless = True
            else:
                use, bucketless = cols, False
            if not bucketless and cells[0] != sum(cells[1:]):
                warns.append(f"p{pageno} {precinct} / {contest} / {label}: "
                             f"TOTAL {cells[0]} != {' + '.join(map(str, cells[1:]))}")
            party, choice = "", label
            pm = PARTY.match(label)
            if pm and not SUB_WRITEIN.match(label):
                party, choice = pm.group(1).upper(), label[pm.end():].strip()
            fresh = [{"county": county, "precinct": precinct,
                      "contest": contest, "contest_key": "",
                      "choice": choice, "party": party, "vote_type": name,
                      "votes": raw,
                      "snapshot": stamp}
                     for name, raw in zip(use, cells[1:])]
            rows += fresh
            wrapped = fresh if SUB_WRITEIN.match(label) else []
    return rows, turn, stamp, warns


def check(rows, text):
    """Per precinct and contest, do the parsed choices add up to the report's
    own "Total Votes Cast"? -> (contests checked, [(key, stated, parsed)]).

    The report does the arithmetic itself, so the parse can be held against the
    county's figure instead of against a guess. Write-in names listed *under*
    "Write-In Totals" are left out of the sum, since the total already has them.
    """
    want = {}
    for page in text.split("\f"):
        lines = [l for l in page.split("\n")
                 if l.strip() and not FOOTER.match(l)]
        if not lines or not HEADER1.match(lines[0]):
            continue
        lines = lines[3:]
        if not lines or STATS.match(lines[0]) or (
                len(lines) > 1 and VOTE_FOR.match(lines[1])):
            continue
        precinct, contest, prev = lines[0].strip(), None, ""
        for line in lines[1:]:
            if STATS.match(line):
                contest = None
                continue
            if VOTE_FOR.match(line):
                contest = prev.strip()
                continue
            label, vals = split_label(line)
            if label:
                prev = line
            if label and contest and TOTAL_VOTES.match(label):
                nums = [x for x in vals if "%" not in x]
                if nums:
                    want[(precinct, contest)] = int(nums[0].replace(",", ""))

    got = {}
    for r in rows:
        if SUB_WRITEIN.match(r["choice"]):
            continue
        k = (r["precinct"], r["contest"])
        got[k] = got.get(k, 0) + r["votes"]
    bad = [(k, want[k], got.get(k, 0)) for k in sorted(want)
           if want[k] != got.get(k, 0)]
    return len(want), bad


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: electionware_pdf.py <file.pdf|file.txt> [County]")
    path = sys.argv[1]
    county = sys.argv[2] if len(sys.argv) > 2 else \
        os.path.basename(path).split(".")[0].title()
    text = to_text(path)
    rows, turn, stamp, warns = parse(text, county)
    n, bad = check(rows, text)
    precincts = sorted({r["precinct"] for r in rows})
    gov = sum(r["votes"] for r in rows
              if re.search(r"governor", r["contest"], re.I))
    print(f"{county}: {len(precincts)} precincts, {len(rows):,} rows, "
          f"{gov:,} governor votes, snapshot {stamp}")
    print(f"  contest totals checked {n}, mismatched {len(bad)}, "
          f"warnings {len(warns)}")
    for w in warns[:8]:
        print("  warn", w)
    for k, a, b in bad[:8]:
        print(f"  mismatch {k}: report {a}, parsed {b}")


if __name__ == "__main__":
    main()
