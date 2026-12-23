#!/usr/bin/env python3
"""Precinct results from Dauphin County's own election app.

`elections.dauphincounty.gov` is software the county appears to have had
written for itself, and it publishes **no downloadable file of any kind** --
no CSV, no PDF, no JSON, no Esri layer. Everything is HTML rendered
server-side, which makes it a scraper's county and not a parser's. Three
views matter, all hanging off `?key=42`, the id of the 11/3/2026 general:

    /?key=42                            lists the eight races
    /?key=42&race={nav}                 one race: county-wide totals by
                                        candidate, with party and a reporting
                                        count
    /PreceinctByBallot?key=42&race={canonical}
                                        that race precinct x candidate x
                                        Machine / Mail-in / Provisional /
                                        Total, each row carrying its own Total

(The misspelling is the county's. `/Races?key=42&race=` is the same table
without the vote-method split, so it is not what this reads.)

**The race parameter has two spellings and each view accepts only one.** The
nav calls the governor's race `GOVERNOR AND LT GOVERNOR`; `PreceinctByBallot`
knows it only as `GOVERNOR AND LIEUTENANT GOVERNOR`, and the nav spelling
there returns **HTTP 200 with an empty results div** rather than an error --
the page renders, the heading renders, and no table appears. Six of the eight
races differ this way (`HD 103` against `REPRESENTATIVE IN THE GENERAL
ASSEMBLY - HD103`, `STATE SEN 34` against `SENATOR IN THE GENERAL ASSEMBLY -
SD34`). The canonical spelling is not derivable from the nav one, and the
reverse substitution fails too: `/?key=42&race=GOVERNOR AND LIEUTENANT
GOVERNOR` is the same silent blank. So each race is opened by its nav name,
and the canonical name is read out of that page's own "Click here for precinct
by ballot" link. That is what makes this 1 + 8 + 8 requests rather than 9.

**Each row checks itself, and then the county checks the county.** Every data
row prints Machine + Mail-in + Provisional and its own Total, which must agree
-- the same free arithmetic `electionware_pdf.py` gets from its TOTAL column --
and the row's bucket columns are read by the position of their own header
labels rather than assumed, so a county reordering them is noticed instead of
silently swapping mail and provisional. Then each candidate's precincts are
summed and held against the county-wide figure on the race page: 632 rows and
32 county totals, none off, and the four governor figures (72,943 / 40,297 /
2,050 / 178) match the state's Dauphin numbers to the vote.

**It publishes no registration and no ballots cast, so there is no turnout
file.** This was checked across the site rather than on the one layout:
`/Machine?key=42` and `/MailIn?key=42` are checklists of which precincts have
reported, with a tick and a name and no numbers; `/Graph?key=42` gives two pie
charts, "158 Total Precincts" and "25391 Ballots Received", both county-wide;
and the word "registered" appears nowhere on any of them. Rather than invent a
denominator, this county writes nothing to `turnout/`.

**`Last update` is the county's own stamp**, printed on every view
("11/10/2026 2:40:27 PM") and normalized to ISO here, so `snapshot` is when
the county produced the numbers rather than when this ran. The app also
carries `<meta http-equiv="refresh" content="60">` and a script that reloads
at 8 PM, which says something about how it is meant to be watched and nothing
about when the data moved; freshness is the sha256 of the pages.

    python3 fetch_dauphin.py
    python3 fetch_dauphin.py --rebuild    # re-read the saved pages, no network
    python3 fetch_dauphin.py --force      # re-write even if unchanged
"""
import glob
import gzip
import hashlib
import html
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
COUNTY = "Dauphin"
BASE = "https://elections.dauphincounty.gov"
KEY = "42"                      # the county's id for the 11/3/2026 general
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
# The county's own column labels, mapped to what build.canon_votetype
# understands. "Machine" is the in-person election-day count.
METHODS = {"machine": "Election Day", "election day": "Election Day",
           "in-person": "Election Day", "mail-in": "Mail", "mail": "Mail",
           "absentee": "Mail", "provisional": "Provisional"}
TOTAL_COL = "total"

RACE_LINK = re.compile(rf'href="(/\?key={KEY}&amp;race=[^"]+)"', re.I)
PBB_LINK = re.compile(rf'href="(/PreceinctByBallot\?key={KEY}&amp;race=[^"]+)"',
                      re.I)
STAMP = re.compile(r"Last update:\s*([^<]+?)\s*<")
REPORTING = re.compile(r"Precincts Reporting\s*-\s*<strong>\s*([\d,]+)\s*"
                       r"<span> of </span>\s*([\d,]+)")
TITLE = re.compile(r'<span class="color-lightgrey font-weight-bolder">\s*'
                   r'(.*?)\s*<', re.S)
# One candidate line on a race page: the name (with its party in a span) and
# the county-wide vote figure in the right-aligned div beside it.
SUMMARY_ROW = re.compile(r'<div class="col-xs-8">\s*<strong>(.*?)</strong>\s*'
                         r'</div>\s*<div class="col-md-12" '
                         r'style="text-align:right;margin-top:-10px;">\s*'
                         r'([\d,]+)', re.S)
PARTY = re.compile(r'class="(?:color-white )?party">\s*([^<]*?)\s*<')
# A precinct heading on the PreceinctByBallot page, followed by its own table.
PRECINCT = re.compile(r'<tr class="font-weight-bolder">\s*'
                      r'<td class="padding uppercase"[^>]*>(.*?)</td>', re.S)
INNER_TABLE = re.compile(r'<table class="table border-leftnone.*?</table>',
                         re.S)
TR = re.compile(r"<tr>(.*?)</tr>", re.S)
TD = re.compile(r"<td[^>]*>(.*?)</td>", re.S)


def context():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html,*/*",
        "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout, context=context()) as r:
        return r.read().decode("utf-8", "replace")


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
                  ).strip()


def stamp_of(page):
    """"11/10/2026 2:40:27 PM" -> "2026-11-10T14:40:27".

    Left as the county printed it if it ever prints something else, because a
    stamp that cannot be parsed is still better provenance than today's date.
    """
    m = STAMP.search(page)
    if not m:
        return ""
    raw = re.sub(r"\s+", " ", m.group(1)).strip()
    for fmt in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p", "%m/%d/%Y"):
        try:
            return time.strftime("%Y-%m-%dT%H:%M:%S",
                                 time.strptime(raw, fmt))
        except ValueError:
            continue
    return raw


def race_links(index):
    """The nav's race links, in the order the county lists them."""
    out, seen = [], set()
    for href in RACE_LINK.findall(index):
        href = html.unescape(href)
        if href in seen:
            continue
        seen.add(href)
        nav = urllib.parse.unquote(
            urllib.parse.urlparse(href).query.split("race=", 1)[-1])
        out.append((nav, urllib.parse.urljoin(BASE, href)))
    return out


def canonical(race_page):
    """A race page -> (canonical race name, its PreceinctByBallot URL).

    The canonical spelling only exists in the page's own link; see the module
    docstring. Returns (None, None) where the page carries no such link, which
    is how a race that has no by-ballot view announces itself.
    """
    m = PBB_LINK.search(race_page)
    if not m:
        return None, None
    href = html.unescape(m.group(1))
    name = urllib.parse.unquote(
        urllib.parse.urlparse(href).query.split("race=", 1)[-1])
    return name, urllib.parse.urljoin(BASE, href)


def summary(race_page):
    """A race page -> ({candidate: votes}, {candidate: party}, reporting).

    These are the county's own county-wide totals, which is what the precinct
    rows get checked against.
    """
    votes, parties = {}, {}
    for blob, figure in SUMMARY_ROW.findall(race_page):
        pm = PARTY.search(blob)
        party = pm.group(1) if pm else ""
        name = text(blob)
        if party:
            # The name is printed as "<party> . <NAME>"; drop the party token
            # and the separator the page puts between them.
            name = re.sub(rf"^{re.escape(text(party))}\s*\.?\s*", "", name)
        name = name.lstrip(". ").strip()
        if not name:
            continue
        votes[name] = int(figure.replace(",", ""))
        parties[name] = text(party)
    rep = REPORTING.search(re.sub(r"\n\s*", " ", race_page))
    reporting = (int(rep.group(1).replace(",", "")),
                 int(rep.group(2).replace(",", ""))) if rep else None
    return votes, parties, reporting


def parse_by_ballot(page, county, contest, parties, stamp):
    """One PreceinctByBallot page -> (long rows, [row-check failures], n rows).

    The bucket columns are located by their own header labels rather than by
    position, so a county that reorders them, renames one or adds a fourth is
    noticed rather than silently mixed up. Every row's own Total is held
    against the sum of its buckets.
    """
    body = page[page.find("col-lg-9"):] or page
    pieces = PRECINCT.split(body)
    rows, bad, n = [], [], 0
    for i in range(1, len(pieces), 2):
        precinct = text(pieces[i])
        inner = INNER_TABLE.search(pieces[i + 1])
        if not precinct:
            continue
        if not inner:
            bad.append((f"{contest} / {precinct}", "no table", ""))
            continue
        trs = TR.findall(inner.group(0))
        header = [text(c).lower() for c in TD.findall(trs[0])] if trs else []
        if TOTAL_COL not in header:
            bad.append((f"{contest} / {precinct}",
                        f"header {header} has no Total column", ""))
            continue
        for tr in trs[1:]:
            cells = [text(c) for c in TD.findall(tr)]
            if len(cells) != len(header) or not cells[0]:
                continue
            choice = cells[0]
            try:
                nums = {header[j]: int(cells[j].replace(",", ""))
                        for j in range(1, len(header)) if header[j]}
            except ValueError:
                bad.append((f"{contest} / {precinct} / {choice}",
                            "non-numeric cell", " | ".join(cells)))
                continue
            total = nums.pop(TOTAL_COL)
            n += 1
            if sum(nums.values()) != total:
                bad.append((f"{contest} / {precinct} / {choice}",
                            total, " + ".join(f"{k} {v}"
                                              for k, v in nums.items())))
            for label, votes in nums.items():
                rows.append({
                    "county": county, "precinct": precinct,
                    "contest": contest, "contest_key": "", "choice": choice,
                    "party": parties.get(choice, ""),
                    "vote_type": METHODS.get(label, label), "votes": votes,
                    "snapshot": stamp})
    return rows, bad, n


def check(rows, county_totals):
    """Hold each candidate's precincts against the race page's own total.

    -> (candidates checked, [(what, published, summed)]).
    """
    got = {}
    for r in rows:
        got[(r["contest"], r["choice"])] = \
            got.get((r["contest"], r["choice"]), 0) + r["votes"]
    checked, bad = 0, []
    for (contest, choice), want in sorted(county_totals.items()):
        checked += 1
        mine = got.get((contest, choice), 0)
        if mine != want:
            bad.append((f"{contest} / {choice}", want, mine))
    return checked, bad


def saved():
    paths = sorted(glob.glob(os.path.join(SNAP, f"{COUNTY}_*_app.json.gz")),
                   key=os.path.getmtime)
    return paths[-1] if paths else None


def fetch_pages():
    """-> {"index": html, "races": [{nav, contest, race_page, pbb_page}]}."""
    index = get(f"{BASE}/?key={KEY}")
    links = race_links(index)
    if not links:
        raise RuntimeError("the index listed no races -- layout changed?")
    races = []
    for nav, url in links:
        race_page = get(url)
        contest, pbb_url = canonical(race_page)
        if not contest:
            print(f"{COUNTY:<14} {nav!r}: no 'precinct by ballot' link on its "
                  f"race page -- skipped")
            continue
        races.append({"nav": nav, "contest": contest,
                      "race_page": race_page, "pbb_page": get(pbb_url),
                      "pbb_url": pbb_url})
    return {"index": index, "races": races}


def to_rows(doc):
    """The saved pages -> long rows, checks and warnings."""
    stamp = stamp_of(doc["index"]) or ""
    rows, row_bad, warns = [], [], []
    county_totals, rowcount, reporting = {}, 0, {}
    for race in doc["races"]:
        contest = race["contest"]
        stamp = stamp_of(race["pbb_page"]) or stamp
        votes, parties, rep = summary(race["race_page"])
        if not votes:
            warns.append(f"{contest}: its race page lists no candidate "
                         f"totals, so nothing checks this contest")
        for name, v in votes.items():
            county_totals[(contest, name)] = v
        if rep:
            reporting[contest] = rep
        r, bad, n = parse_by_ballot(race["pbb_page"], COUNTY, contest,
                                   parties, stamp)
        if not r:
            warns.append(f"{contest}: its PreceinctByBallot page produced no "
                         f"rows -- the race name may not be the one that view "
                         f"accepts (it answers 200 with an empty div)")
        rows += r
        row_bad += bad
        rowcount += n
    # The county prints how many precincts have reported in person; a contest
    # that is countywide should show that many precincts here.
    for contest, (done, total) in reporting.items():
        seen = len({r["precinct"] for r in rows if r["contest"] == contest})
        if seen and total and seen < done:
            warns.append(f"{contest}: {done} of {total} precincts reporting "
                         f"but only {seen} parsed")
    for r in rows:
        if r["vote_type"] not in ("Election Day", "Mail", "Provisional"):
            warns.append(f"unmapped vote-method column {r['vote_type']!r} -- "
                         f"passed through for build.canon_votetype")
            break
    return rows, stamp, county_totals, row_bad, rowcount, warns, reporting


def main():
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)

    if rebuild:
        path = saved()
        if not path:
            sys.exit("no saved snapshot to rebuild from")
        with gzip.open(path, "rt", encoding="utf-8") as f:
            doc = json.load(f)
        note = "saved"
    else:
        try:
            doc = fetch_pages()
        except Exception as exc:
            sys.exit(f"{COUNTY}: {type(exc).__name__} on fetch -- {exc}")
        # The app stamps itself, but the stamp is on a page that also carries a
        # 60-second meta refresh, so freshness is decided on the bytes.
        blob = (doc["index"] + "".join(r["race_page"] + r["pbb_page"]
                                       for r in doc["races"])).encode("utf-8")
        digest = hashlib.sha256(blob).hexdigest()[:12]
        path = os.path.join(SNAP, f"{COUNTY}_{digest}_app.json.gz")
        fresh = not os.path.exists(path)
        if fresh or force:
            with gzip.open(path, "wt", encoding="utf-8") as f:
                json.dump(doc, f)
        note = "NEW" if fresh else "unchanged"

    rows, stamp, county_totals, row_bad, rowcount, warns, reporting = \
        to_rows(doc)
    checked, bad = check(rows, county_totals)

    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    precincts = len({r["precinct"] for r in rows})
    flag = "" if not (bad or row_bad or warns) else \
        f"  !! {len(bad)} off, {len(row_bad)} row(s), {len(warns)} warn"
    print(f"{COUNTY:<14} {note:<9} app   {precincts:>5} precincts "
          f"{gov:>8,} governor  {checked:>4} totals ok  {stamp}{flag}")
    print(f"   {len(doc['races'])} races, {len(rows):,} rows from {rowcount:,} "
          f"table rows, each row's own Total checked; no turnout published")
    for w in warns[:5]:
        print("    warn", w)
    for k, a, b in row_bad[:5]:
        print(f"    row total {k}: says {a}, buckets are {b}")
    for k, a, b in bad[:5]:
        print(f"    mismatch {k}: county says {a:,}, precincts sum to {b:,}")

    if not rows:
        sys.exit("no rows parsed")
    build.write_csv(os.path.join(build.LONG, f"dauphin_{COUNTY}.csv"),
                    build.LONG_COLS, rows)

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}
    state[COUNTY] = {
        "source": f"{BASE}/?key={KEY}", "parser": "dauphin_app",
        "snapshot": stamp, "races": len(doc["races"]),
        "precincts": precincts, "rows": len(rows),
        "table_rows_checked": rowcount,
        "contests_checked": checked,
        "mismatches": len(bad) + len(row_bad), "warnings": len(warns),
        "reporting": {c: f"{a} of {b}" for c, (a, b) in reporting.items()},
        "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    build.main()


if __name__ == "__main__":
    main()
