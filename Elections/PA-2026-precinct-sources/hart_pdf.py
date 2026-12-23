#!/usr/bin/env python3
"""Read Hart Verity's two multi-precinct reports out of a PDF.

Columbia County runs Hart Verity -- not Dominion, as this folder had it until
2026-11-15 -- and in the cycles it has published precinct results at all it
has used one of two Hart reports, both text PDFs, neither of which any other
reader here understands. `fetch_hart.py` reads a third, Union's "Precinct
Summary Report", which comes as one file per precinct and has no vote-method
columns; these two put the whole county in one file.

**Precinct Detail Report** (Columbia, November 2020). One section per
precinct, every contest, split by vote method:

                          Precinct Detail Report
                         COLUMBIA COUNTY, PA                Date: 11/12/2020
                          GENERAL ELECTION             Time: 3:36:11 PM PST
                          NOVEMBER 3, 2020
                                RESULTS                        Page 1/ 3
                             BEAVER TWP
    Registered Voters 620 - Total Ballots 551 : 88.87%
    PRESIDENTIAL ELECTORS
    Vote For 1
    Total Votes 546
                                     Total          ED    A      P     M/O
     JOSEPH R BIDEN KAMALA D           125          64   61      0       0
     HARRIS (DEM)
     ...
     Undervote                           5           5    0      0       0

The page header repeats on every page and the precinct is the line right
above "Registered Voters", so a precinct that runs over a page is followed
without any state. A candidate's name wraps onto a line with no numbers; that
line belongs to the choice above it. The method columns are read off the
column-header line, so a report with or without M/O parses the same way.

**Statement of Votes Cast** (Columbia, June 2020 and April 2024). The same
data turned on its side: precincts are rows, and each contest is a block of
columns -- registration, total votes, then a votes/percent pair per
candidate -- with as many contests side by side as fit the page:

                     PRESIDENT OF THE UNITED STATES        UNITED STATES SENATOR
                     (REPUBLICAN)                          (DEMOCRATIC)
                     Reg.   Total     NIKKI R    DONALD J        Reg.   Total ...
                     Voters Votes     HALEY      TRUMP  Write-in Voters Votes ...
    Jurisdiction Wide
      BEAVER TWP        614    142       8  5.63%   133 93.66%  1 0.70%   614 ...

Two things make it harder than it looks, and both are about the header.
Candidate names wrap over up to three lines *and* can sit a single space from
their neighbor ("STOLLSTEIME EUGENE", "MCCLELLAND Write-in"), so a header
cannot be split on whitespace. And a contest too wide for one page continues
two pages on under a title cut short by the narrower column ("DELEGATE TO THE
/ REPUBLICAN NATIONAL").

The rows, by contrast, are unambiguous without any position at all: every
candidate's vote count is followed by a percentage ("83.05%", or "-" when the
total is zero), and every contest opens with two plain numbers (registration,
total). So a row is cut into contests by that grammar alone, and the cut tells
the header where each candidate's columns end; a header word belongs to the
candidate whose columns contain its first character. The names come from the
data's own geometry rather than from the spacing of the names.

The report prints its own "Total" row under the precincts. That row is not
emitted -- it is not a precinct -- but `check` holds every column against it,
on top of the per-precinct rule that the choices sum to "Total Votes".

**Write-ins.** Hart lists named write-ins as their own rows, marked "(W)",
*and* a "Write-in" row that is the remainder, not the sum: Columbia's 2020
presidential total of 31,280 is the candidates plus 87 "Write-in" plus 22
named. build.py treats a plain "Write-in" row as the aggregate and drops named
ones beside it, which here would lose the 22. So a named row is written as
"Write-in: <name>" and, in a contest that has any, the plain row becomes
"Write-in: (unresolved)"; in a contest with no named rows "Write-in" stays the
aggregate it is. Undervotes and overvotes are checked against nothing and not
emitted, as in the other readers.

Vote methods: ED is election day, A absentee/mail, P provisional. M/O was in
the 2020 Detail Report only, zero in every row, and is not documented in the
file; it is kept under its own label and any non-zero value is a warning,
because build.py would otherwise file it as election day.

    python3 hart_pdf.py <file.pdf|file.txt> [County]
"""
import html
import os
import re
import shutil
import subprocess
import sys

from electionware_pdf import to_text

TITLE_DETAIL = re.compile(r"^\s*Precinct Detail Report\s*$")
TITLE_SOVC = re.compile(r"^\s*Statement of Votes Cast\s*$")
DATE = re.compile(r"Date:\s*(\d{1,2}/\d{1,2}/\d{4})")
TIME = re.compile(r"Time:\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP]M)", re.I)
TURNOUT = re.compile(r"Registered Voters\s+([\d,]+)\s*-\s*Total Ballots\s+"
                     r"([\d,]+)\s*:\s*([\d.]+)%", re.I)
VOTE_FOR = re.compile(r"^\s*Vote For\s+\d+\s*$", re.I)
TOTAL_VOTES = re.compile(r"^\s*Total Votes\s+([\d,]+)\s*$", re.I)
COLHDR = re.compile(r"^\s*Total((?:\s+(?:ED|A|P|M/O|[A-Z]{1,3}(?:/[A-Z]{1,3})?))+)"
                    r"\s*$")
NUMS = re.compile(r"^\s(\S.*?)\s{2,}(-?[\d,]+(?:\s+-?[\d,]+)*)\s*$")
TALLY = re.compile(r"^(Undervote|Overvote)s?$", re.I)
PARTY = re.compile(r"^(.*?)\s*\(([A-Za-z]{1,5})\)\s*$")
METHOD = {"ED": "Election Day", "A": "Absentee/Mail", "P": "Provisional",
          "M/O": "M/O (undocumented)"}


def _int(s):
    return int(s.replace(",", ""))


def stamp_of(text):
    head = text[:2000]
    d, t = DATE.search(head), TIME.search(head)
    if not d:
        return ""
    if not t:
        return d.group(1)
    return f"{d.group(1)} {int(t.group(1))}:{t.group(2)} {t.group(3).upper()}"


def kind_of(text):
    for line in text.split("\n")[:12]:
        if TITLE_DETAIL.match(line):
            return "detail"
        if TITLE_SOVC.match(line):
            return "sovc"
    return None


def is_hart(text):
    """Is this one of the two Hart reports read here? Used by fetch_pdf.

    The Detail Report's title is unique. "Statement of Votes Cast" is also
    Dominion's title, so the Hart one is told by its column header -- "Reg."
    over "Voters", which no Dominion layout prints -- and by "Jurisdiction
    Wide" over the precinct rows.
    """
    k = kind_of(text)
    if k == "detail":
        return True
    return (k == "sovc"
            and re.search(r"^\s*Jurisdiction Wide\s*$", text, re.M) is not None
            and re.search(r"^\s*(?:Turnout\s+)?Reg\.\s", text, re.M) is not None)


def choice_label(label):
    """-> (choice, party, named write-in?)."""
    label = re.sub(r"\s+", " ", label).strip()
    # A hyphenated name wrapped at its hyphen ("BRADFORD- / GREY").
    label = re.sub(r"(\w)- (\w)", r"\1-\2", label)
    pm = PARTY.match(label)
    if pm and pm.group(2).upper() == "W":
        return f"Write-in: {pm.group(1).strip()}", "", True
    if pm:
        return pm.group(1).strip(), pm.group(2).upper(), False
    return label, "", False


def resolve_writeins(rows, key):
    """In each contest with named write-ins, rename the remainder row."""
    named = {key(r) for r in rows if r["choice"].startswith("Write-in: ")}
    for r in rows:
        if key(r) in named and re.match(r"^write[\s-]?in$", r["choice"], re.I):
            r["choice"] = "Write-in: (unresolved)"
    return rows


# ---------------------------------------------------------------- detail ---

def parse_detail(text, county):
    rows, turn, warns, checks = [], [], [], []
    stamp = stamp_of(text)
    precinct, seen_turn = None, set()
    contest, want, methods, pending = None, None, [], []
    choices = []                 # (label, [numbers]) for the open contest

    def close():
        nonlocal contest, choices
        if contest is None:
            return
        got = 0
        for label, nums in choices:
            if TALLY.match(label.strip()):
                continue
            choice, party, _ = choice_label(label)
            got += nums[0]
            if len(nums) != 1 + len(methods):
                warns.append(f"{precinct} / {contest} / {choice}: "
                             f"{len(nums)} numbers for {len(methods)} methods")
                continue
            if sum(nums[1:]) != nums[0]:
                checks.append((f"{precinct} / {contest} / {choice} methods",
                               nums[0], sum(nums[1:])))
            for m, v in zip(methods, nums[1:]):
                if m == "M/O" and v:
                    warns.append(f"{precinct} / {contest} / {choice}: M/O "
                                 f"{v} -- undocumented column, filed as "
                                 f"election day by build.py")
                rows.append({"county": county, "precinct": precinct,
                             "contest": contest, "contest_key": "",
                             "choice": choice, "party": party,
                             "vote_type": METHOD.get(m, m), "votes": v,
                             "snapshot": stamp})
        checks.append((f"{precinct} / {contest}", want, got))
        contest, choices = None, []

    for page in text.split("\f"):
        lines = [l for l in page.split("\n") if l.strip()]
        if not lines or not any(TITLE_DETAIL.match(l) for l in lines[:3]):
            continue
        # The page header runs down to "Registered Voters"; the line above it
        # is the precinct.
        start = None
        for i, l in enumerate(lines[:12]):
            m = TURNOUT.search(l)
            if m:
                start = i + 1
                name = lines[i - 1].strip()
                if name != precinct:
                    close()
                    precinct = name
                if precinct not in seen_turn:
                    seen_turn.add(precinct)
                    turn.append({"county": county, "precinct": precinct,
                                 "registered": _int(m.group(1)),
                                 "ballots_cast": _int(m.group(2)),
                                 "turnout_pct": m.group(3),
                                 "snapshot": stamp})
                break
        if start is None:
            warns.append(f"page without a precinct: {lines[:2]}")
            continue
        for l in lines[start:]:
            if VOTE_FOR.match(l):
                close()
                contest = " ".join(x.strip() for x in pending)
                pending, want = [], None
                continue
            m = TOTAL_VOTES.match(l)
            if m and contest is not None:
                want = _int(m.group(1))
                continue
            m = COLHDR.match(l)
            if m and contest is not None:
                methods = m.group(1).split()
                continue
            m = NUMS.match(l)
            if m and contest is not None and want is not None:
                if pending and choices:          # a wrapped name, above
                    lab, nums = choices[-1]
                    choices[-1] = (lab + " " + " ".join(p.strip()
                                                       for p in pending), nums)
                pending = []
                choices.append((m.group(1),
                                [_int(x) for x in m.group(2).split()]))
                continue
            pending.append(l)
    close()
    rows = resolve_writeins(rows, lambda r: (r["precinct"], r["contest"]))
    return rows, turn, stamp, warns, checks


# ------------------------------------------------------------------ sovc ---

def pick_contest(title, gi, data, known, totals):
    """Which contest is this column block? -> its name, registering it.

    Hart clips a contest's title to two lines, which makes two things
    ambiguous. A wide contest continues on a later page under a title cut
    shorter still ("DELEGATE TO THE / REPUBLICAN NATIONAL" for "...
    CONVENTION 9TH CONGRESSIONAL DISTRICT (REPUBLICAN)"). And in a primary
    the party line can be clipped off altogether, so the Democratic and the
    Republican "REPRESENTATIVE IN CONGRESS 9TH DISTRICT" print identically.
    Both are settled by the numbers rather than the words: every block
    repeats each precinct's Total Votes, so a block belongs to an earlier
    contest whose title it matches (or begins) only if no precinct's total
    disagrees; otherwise it is a contest of its own.
    """
    def agrees(name):
        for pname, (_, groups) in data:
            total = groups[gi][1]
            if total is not None and pname != "Total" \
                    and totals.get((pname, name), total) != total:
                return False
        return True

    for name in reversed(known):
        base = re.sub(r" \(\d+\)$", "", name)
        if (base == title or base.startswith(title + " ")) and agrees(name):
            return name
    name, n = title, 1
    while name in known:
        n += 1
        name = f"{title} ({n})"
    known.append(name)
    return name

PCT = re.compile(r"^(?:\d+(?:\.\d+)?%|-)$")
NUM = re.compile(r"^[\d,]+$")
WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" '
                  r'yMax="([\d.]+)">([^<]*)</word>')
SLOP = 3.0           # points: how far a word may sit left of its column edge


def words_of(pdf_path):
    """PDF -> [[(x0, y0, x1, y1, text)] per page], from `pdftotext -bbox`.

    The Statement of Votes Cast is read from word boxes rather than from
    `pdftotext -layout`, because the laid-out text does not keep a header
    line's columns registered with the data's: on Columbia's 2020 primary
    the layout put "Paul J Fedder (W)" five characters inside Heidelbaugh's
    percent column, and on its 2024 primary no single character-column rule
    named every candidate right. In the PDF itself the geometry is exact --
    on the attorney general page every candidate column is 66 points wide and
    every name starts 2 points right of the previous candidate's percent.
    """
    exe = shutil.which("pdftotext")
    if not exe:
        sys.exit("need pdftotext (brew install poppler) to read a PDF")
    out = subprocess.run([exe, "-bbox", "-enc", "UTF-8", pdf_path, "-"],
                         capture_output=True, timeout=600)
    pages = []
    for chunk in out.stdout.decode("utf-8", "replace").split("<page ")[1:]:
        pages.append([(float(a), float(b), float(c), float(d), html.unescape(w))
                      for a, b, c, d, w in WORD.findall(chunk)])
    return pages


def lines_of(words):
    """Word boxes -> [(y, [words left to right])], top to bottom."""
    rows = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        if rows and abs(rows[-1][0] - w[1]) <= 2.0:
            rows[-1][1].append(w)
        else:
            rows.append((w[1], [w]))
    return [(y, sorted(ws)) for y, ws in rows]


def _val(tok):
    return None if tok == "-" else _int(tok)


def row_groups(cells, starts, turnout_width):
    """A data line's number boxes -> (turnout boxes, [groups]) or None.

    Boxes are dealt to contests by where they start: every cell of a contest
    lies right of its "Reg." header. Within a contest the cells are
    registration, total, then a (votes, percent) pair per candidate. A
    precinct outside a contest's district prints "-" in every cell -- the
    2020 primary has Senate and House contests half the county does not vote
    in -- and such a group comes back with total None.
    A group is (reg, total, [(votes, pct, right edge of the pct)]).
    """
    bounds = list(starts) + [1e9]
    head = [c for c in cells if c[0] < bounds[0] - SLOP] if starts else cells
    if len(head) != turnout_width:
        return None
    groups = []
    for gi in range(len(starts)):
        cell = [c for c in cells
                if bounds[gi] - SLOP <= c[0] < bounds[gi + 1] - SLOP]
        if len(cell) < 2 or len(cell) % 2:
            return None
        if not all(NUM.match(c[4]) or c[4] == "-" for c in cell[:2]):
            return None
        cands = [(None, None, cell[1][2])]          # the Total column's edge
        for v, pc in zip(cell[2::2], cell[3::2]):
            if not (NUM.match(v[4]) or v[4] == "-") or not PCT.match(pc[4]):
                return None
            cands.append((_val(v[4]), pc[4], pc[2]))
        groups.append((_val(cell[0][4]), _val(cell[1][4]), cands))
    return head, groups


def parse_sovc(pdf_path, county):
    rows, turn, warns, checks = [], [], [], []
    pages = words_of(pdf_path)
    stamp = stamp_of(" ".join(w[4] for w in pages[0])) if pages else ""
    totals = {}          # (precinct, contest) -> reported Total Votes
    sums = {}            # (precinct, contest) -> sum of choices read
    column_total = {}    # (contest, choice) -> the report's own Total row
    column_sum = {}      # (contest, choice) -> sum over precincts
    known = []           # contest names in order of first appearance
    seen_turn = set()

    for pno, words in enumerate(pages, 1):
        lines = lines_of(words)
        text = [" ".join(w[4] for w in ws) for _, ws in lines]
        if not any(TITLE_SOVC.match(t) for t in text[:3]):
            continue
        try:
            top = next(i for i, t in enumerate(text)
                       if re.match(r"^(RESULTS|Results)$", t)) + 1
            vot = next(i for i in range(top, len(lines))
                       if lines[i][1][0][4] == "Voters")
        except StopIteration:
            warns.append(f"p{pno}: no Reg./Voters header")
            continue
        regws = lines[vot - 1][1]
        starts = [w[0] for w in regws if w[4] == "Reg."]
        has_turnout = any(w[4] == "Ballots" for w in regws)
        turnout_width = 0
        if has_turnout:
            turnout_width = 4 if any(w[4] == "Blank"
                                     for w in lines[vot][1]) else 3
            tstart, starts = starts[0], starts[1:]
        left = (tstart if has_turnout else starts[0]) if (starts or has_turnout) \
            else 1e9

        # Data lines: a name left of the first column, numbers right of it.
        data = []
        for _, ws in lines[vot + 1:]:
            name = " ".join(w[4] for w in ws if w[2] <= left - SLOP)
            cells = [w for w in ws if w[0] >= left - SLOP]
            if not name or name == "Jurisdiction Wide" or not cells:
                continue
            got = row_groups(cells, starts, turnout_width)
            if got is None:
                warns.append(f"p{pno}: row does not parse: {name}")
                continue
            data.append((name, got))
        if not data:
            continue

        if has_turnout:
            for name, (head, _) in data:
                if name != "Total" and name not in seen_turn:
                    seen_turn.add(name)
                    turn.append({"county": county, "precinct": name,
                                 "registered": _int(head[0][4]),
                                 "ballots_cast": _int(head[1][4]),
                                 "turnout_pct": head[2][4].rstrip("%"),
                                 "snapshot": stamp})
        if not starts:
            continue

        ncand = [len(g[2]) for g in data[0][1][1]]
        if any([len(g[2]) for g in d[1][1]] != ncand for d in data):
            warns.append(f"p{pno}: rows disagree on candidate count; skipped")
            continue
        edges = [[max(d[1][1][gi][2][ci][2] for d in data)
                  for ci in range(ncand[gi])] for gi in range(len(ncand))]

        # Above the Reg. line: title lines first (a word starts at a column's
        # left edge), then name lines (which never do).
        lefts = starts + ([tstart] if has_turnout else [])
        title_ws, name_ws = [], list(regws) + list(lines[vot][1])
        names_started = False
        for _, ws in lines[top:vot - 1]:
            at_edge = any(abs(w[0] - e) <= SLOP for w in ws for e in lefts)
            if at_edge and not names_started:
                title_ws += ws
            else:
                names_started = True
                name_ws += ws

        bounds = starts + [1e9]
        for gi, gstart in enumerate(starts):
            title = " ".join(w[4] for w in sorted(title_ws, key=lambda w:
                                                  (round(w[1]), w[0]))
                             if gstart - SLOP <= w[0] < bounds[gi + 1] - SLOP)
            contest = pick_contest(title, gi, data, known, totals)
            labelled = []
            for ci in range(1, ncand[gi]):
                lo, hi = edges[gi][ci - 1], edges[gi][ci]
                ws = sorted((w for w in name_ws if lo < w[0] <= hi),
                            key=lambda w: (round(w[1]), w[0]))
                labelled.append(choice_label(" ".join(w[4] for w in ws)))
            for name, (_, groups) in data:
                reg, total, cands = groups[gi]
                if total is None:              # precinct outside the district
                    continue
                key = (name, contest)
                is_total = name == "Total"
                if not is_total:
                    if key in totals and totals[key] != total:
                        warns.append(f"{name} / {contest}: Total Votes "
                                     f"{totals[key]} then {total}")
                    totals[key] = total
                for (choice, party, _), (votes, _, _) in zip(labelled,
                                                             cands[1:]):
                    votes = votes or 0
                    if is_total:
                        column_total[(contest, choice)] = votes
                        continue
                    sums[key] = sums.get(key, 0) + votes
                    column_sum[(contest, choice)] = \
                        column_sum.get((contest, choice), 0) + votes
                    rows.append({"county": county, "precinct": name,
                                 "contest": contest, "contest_key": "",
                                 "choice": choice, "party": party,
                                 "vote_type": "", "votes": votes,
                                 "snapshot": stamp})

    for key, want in totals.items():
        checks.append((f"{key[0]} / {key[1]}", want, sums.get(key, 0)))
    for key, want in column_total.items():
        checks.append((f"Total row / {key[0]} / {key[1]}", want,
                       column_sum.get(key, 0)))
    for key in column_sum:
        if key not in column_total:
            warns.append(f"no Total row for {key[0]} / {key[1]}")
    rows = resolve_writeins(rows, lambda r: (r["precinct"], r["contest"]))
    return rows, turn, stamp, warns, checks


# ------------------------------------------------------------- interface ---

# fetch_pdf.py hands a positional parser the PDF itself rather than its text.
WANTS_PDF = True


def _parse(src, county):
    """`src` is a PDF path (as fetch_pdf passes it) or laid-out text."""
    is_pdf = os.path.isfile(src) and src.lower().endswith(".pdf") \
        if len(src) < 4096 and "\n" not in src else False
    text = to_text(src) if is_pdf else src
    k = kind_of(text)
    if k == "detail":
        return parse_detail(text, county)
    if k == "sovc":
        if not is_pdf:
            return [], [], stamp_of(text), ["a Hart Statement of Votes Cast "
                                            "is read from the PDF's word "
                                            "boxes; pass the PDF"], []
        return parse_sovc(src, county)
    return [], [], "", ["not a Hart Precinct Detail Report or Statement of "
                        "Votes Cast"], []


def parse(src, county):
    """-> (long rows, turnout rows, snapshot, [warnings]), as the others."""
    rows, turn, stamp, warns, _ = _parse(src, county)
    return rows, turn, stamp, warns


def check(rows, src):
    """-> (number of totals checked, [(what, report, parsed)] that differ)."""
    *_, checks = _parse(src, "")
    bad = [(k, a, b) for k, a, b in checks if a != b]
    return len(checks), bad


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: hart_pdf.py <file.pdf> [County]")
    path = sys.argv[1]
    county = sys.argv[2] if len(sys.argv) > 2 else \
        os.path.basename(path).split(".")[0].title()
    rows, turn, stamp, warns = parse(path, county)
    n, bad = check(rows, path)
    precincts = sorted({r["precinct"] for r in rows})
    gov = sum(r["votes"] for r in rows
              if re.search(r"governor", r["contest"], re.I))
    kind = kind_of(to_text(path)) if path.lower().endswith(".pdf") else "?"
    print(f"{county}: {kind}, {len(precincts)} precincts, {len(rows):,} rows, "
          f"{len(turn)} turnout rows, {gov:,} governor votes, snapshot {stamp}")
    print(f"  totals checked {n}, mismatched {len(bad)}, warnings {len(warns)}")
    for w in warns[:8]:
        print("  warn", w)
    for k, a, b in bad[:8]:
        print(f"  mismatch {k}: report {a}, parsed {b}")


if __name__ == "__main__":
    main()
