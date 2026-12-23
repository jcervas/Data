#!/usr/bin/env python3
"""Precinct results from Monroe County's own election-results app.

Monroe was filed in this folder as a county that publishes nothing below the
county line. That was wrong, and the reason is worth recording: the only
results link on monroecountypa.gov/departments/elections is an Act 88
mail-ballot notice, and the actual application lives on a different hostname
that nothing on the elections page points at --

    https://agencies2.monroecountypa.gov/ElectionResults

-- which is the same shape of mistake as Montgomery, whose results are on
gis.montcopa.org. A county's elections page is not the only place a county
publishes results.

**The app is server-rendered ASP.NET with no JavaScript and no API.** One page
per contest, each carrying the whole county:

    /ElectionResults                      the current election, linking each
                                          contest with its election id
    /ElectionResults/Contest?ct={title}&id={eid}
                                          one contest: county summary on top,
                                          then every precinct

So the county is 1 + N fetches, N being 7 contests for 11/3/2026. The election
id is read off the index's own links rather than written down here, because
`?id=10` is this general and the odd ids are primaries -- a constant would go
stale at the next election.

**Each contest page is a single table that changes shape halfway down.** The
rows, in order: a `<th>` holding the contest title; "Vote for not more than
N"; "Precincts Returned 55/55"; one row per candidate with name, votes and
percent, the name carrying its party in parentheses ("JOSH SHAPIRO
(DEMOCRATIC)"); a "Total" row; then a second `<th>` reading "View Results by
District Districts" followed by the candidates' names *without* their parties;
and finally one row per precinct, its name then one number per candidate in
that header's order. Nothing is labelled, so the parse is positional, which is
exactly why it is checked three ways below.

**`?handler=Excel` is advertised and does not work.** The page's form posts to
it and it answers with the HTML page again, so the table is the only export
there is; this is not a case where a spreadsheet was missed.

**No vote-method split and no registration.** The precinct rows are totals
only -- the split exists nowhere on the site -- so every row is written as
vote type "all" and the wide file reports Monroe's split as `none`, the same
honest treatment Bucks and Greene get. There is no ballots-cast or registered
figure per precinct either (the summary's "Total" is the contest total, not
ballots cast), so no turnout file is written rather than inventing one.

**Nothing is trusted on faith.** Three checks run on every contest, and all
three come from the page's own numbers:

  * each candidate's precinct column is summed and held against that
    candidate's figure in the county summary above it -- this is the check
    that would catch a positional parse reading the columns out of order;
  * the candidate names in the district header are held against the summary's
    names with the party stripped, so a county that reorders one half without
    the other is caught rather than silently mis-joined;
  * the precinct count is held against the page's own "Precincts Returned
    55/55", and the summary's candidates are summed against its "Total" row.

For 11/3/2026 that is 30 candidate totals across 7 contests, and the governor
figures then reconcile to the state's published Monroe totals to the vote:
37,246 / 22,869 / 1,004.

**There is no generation timestamp anywhere on the site**, so `snapshot` is the
date this ran -- the same treatment Greene gets -- and the page's own status
line is recorded in `snapshots/state.json`, where it can be compared run to
run.

    python3 fetch_monroe.py
    python3 fetch_monroe.py --rebuild    # re-read the saved pages, no network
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
COUNTY = "Monroe"
BASE = "https://agencies2.monroecountypa.gov/ElectionResults"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")

RETURNED = re.compile(r"Precincts\s+Returned\s+(\d+)\s*/\s*(\d+)", re.I)
PARTY = re.compile(r"^(.*?)\s*\(([^)]+)\)\s*$")
NUMBER = re.compile(r"^-?[\d,]+$")
BY_DISTRICT = re.compile(r"View\s+Results\s+by\s+District", re.I)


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
        "User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout, context=context()) as r:
        return r.read().decode("utf-8", "replace")


def text(s):
    """Tag soup -> one line of readable text."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def table_rows(page):
    """The first table on the page as [(is_header, [cell, ...]), ...]."""
    tables = re.findall(r"<table.*?</table>", page, re.S)
    if not tables:
        return []
    out = []
    for tr in re.findall(r"<tr.*?</tr>", tables[0], re.S):
        cells = [text(c) for c in re.findall(r"<t[hd].*?</t[hd]>", tr, re.S)]
        out.append(("<th" in tr, cells))
    return out


def contests(index_page):
    """Index -> [(title, absolute url)], plus the election id they all carry.

    The id is taken from the links rather than assumed, and a page that
    suddenly offers two different ids is refused instead of merged -- that
    would mean the index is showing more than one election at once.
    """
    found, eids = [], set()
    for href in dict.fromkeys(
            re.findall(r'href="(/ElectionResults/Contest\?[^"]+)"', index_page)):
        url = urllib.parse.urljoin(BASE + "/", html.unescape(href))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        title = (q.get("ct") or [""])[0]
        eid = (q.get("id") or [""])[0]
        if not title:
            continue
        eids.add(eid)
        found.append((title, url))
    if len(eids) > 1:
        raise ValueError("index links more than one election id: %s"
                         % ", ".join(sorted(eids)))
    return sorted(found), (eids.pop() if eids else "")


def parse_contest(page, county, stamp):
    """One contest page -> (rows, checks_run, mismatches, warnings, status).

    The table is read in three phases because it has three shapes: the county
    summary, the district header that names the columns, and the precinct
    rows. Reading it as one shape is what produces a plausible, wrong answer.
    """
    rows = table_rows(page)
    if not rows:
        return [], 0, [], ["no table on the page"], ""
    contest = rows[0][1][0] if rows[0][1] else ""
    status = ""
    summary, header, precincts = [], None, []
    total_row = None
    for is_header, cells in rows[1:]:
        if not cells:
            continue
        if not status:
            m = RETURNED.search(" ".join(cells))
            if m:
                status = "%s/%s" % (m.group(1), m.group(2))
                continue
        if header is None:
            if is_header and BY_DISTRICT.search(" ".join(cells)):
                header = cells[1:]
                continue
            # Summary rows are name / votes / percent; the last is "Total".
            if len(cells) >= 2 and NUMBER.match(cells[1]):
                if cells[0].strip().lower() == "total":
                    total_row = int(cells[1].replace(",", ""))
                else:
                    summary.append((cells[0], int(cells[1].replace(",", ""))))
            continue
        if len(cells) == len(header) + 1 and all(
                NUMBER.match(c) for c in cells[1:]):
            precincts.append((cells[0], [int(c.replace(",", ""))
                                         for c in cells[1:]]))

    warns = []
    if header is None:
        return [], 0, [], ["%s: no 'View Results by District' header" % contest], status
    if len(header) != len(summary):
        warns.append("%s: %d candidates in the summary but %d columns by "
                     "district" % (contest, len(summary), len(header)))
        return [], 0, [], warns, status

    # The district header repeats the candidates without their parties, so it
    # is an independent statement of the column order. Hold the two together.
    names, parties = [], []
    for (raw, _), label in zip(summary, header):
        m = PARTY.match(raw)
        name = (m.group(1) if m else raw).strip()
        parties.append(m.group(2).strip() if m else "")
        names.append(name)
        if label.strip().lower() != name.lower():
            warns.append("%s: summary says %r where the district header says "
                         "%r" % (contest, name, label))

    out = []
    for precinct, counts in precincts:
        for name, party, votes in zip(names, parties, counts):
            out.append({"county": county, "precinct": precinct,
                        "contest": contest, "contest_key": "",
                        "choice": name, "party": party,
                        # Totals only: there is no split on the site, so these
                        # are kept out of the eday/mail/prov columns.
                        "vote_type": "all", "votes": votes,
                        "snapshot": stamp})

    # Check 1, the one that matters: every column against the summary.
    bad = []
    for i, (name, (_, want)) in enumerate(zip(names, summary)):
        got = sum(counts[i] for _, counts in precincts)
        if got != want:
            bad.append(((contest, name), want, got))
    checked = len(names)

    # Check 2: the page's own precinct count, and its own Total row.
    if status:
        expected = int(status.split("/")[1])
        if len(precincts) != expected:
            warns.append("%s: %d precinct rows read, page says %s"
                         % (contest, len(precincts), status))
    if total_row is not None:
        s = sum(v for _, v in summary)
        if s != total_row:
            warns.append("%s: summary candidates sum to %d, its Total row "
                         "says %d" % (contest, s, total_row))
    return out, checked, bad, warns, status


def saved():
    return sorted(glob.glob(os.path.join(SNAP, f"{COUNTY}_app", "*.html.gz")))


def one(rebuild=False, force=False):
    county_dir = os.path.join(SNAP, f"{COUNTY}_app")
    if rebuild:
        paths = saved()
        if not paths:
            print(f"{COUNTY:<14} no saved pages")
            return None
        with gzip.open(paths[-1], "rt", encoding="utf-8") as f:
            pages = [p for p in f.read().split("\f") if p.strip()]
        note, eid = "saved", ""
    else:
        index = get(BASE)
        links, eid = contests(index)
        if not links:
            print(f"{COUNTY:<14} index listed no contests -- layout changed?")
            return None
        pages = []
        for title, url in links:
            try:
                pages.append(get(url))
            except Exception as exc:
                print(f"{COUNTY:<14} {type(exc).__name__} on {title}")
                return None
        blob = "\f".join(pages).encode("utf-8")
        digest = hashlib.sha256(blob).hexdigest()[:12]
        path = os.path.join(county_dir, f"{digest}.html.gz")
        note = "unchanged" if os.path.exists(path) else "NEW"
        if note == "NEW" or force:
            os.makedirs(county_dir, exist_ok=True)
            with gzip.open(path, "wb") as f:
                f.write(blob)

    stamp = time.strftime("%Y-%m-%d")
    rows, warns, bad, checked, status = [], [], [], 0, ""
    for page in pages:
        r, c, b, w, s = parse_contest(page, COUNTY, stamp)
        rows += r
        warns += w
        bad += b
        checked += c
        status = status or s

    precincts = {r["precinct"] for r in rows}
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{COUNTY:<14} {note:<9} app  {len(precincts):>5} precincts "
          f"{gov:>8,} governor  {checked:>4} candidate totals ok  "
          f"{status}{flag}")
    for w in warns[:3]:
        print("    warn", w)
    for k, a, b2 in bad[:3]:
        print(f"    mismatch {k}: summary {a}, precincts {b2}")
    return note, rows, stamp, warns, bad, checked, status, len(pages), eid


def main():
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)

    got = one(rebuild, force)
    if not got:
        return
    note, rows, stamp, warns, bad, checked, status, npages, eid = got
    if not rows:
        return
    build.write_csv(os.path.join(build.LONG, f"monroe_{COUNTY}.csv"),
                    build.LONG_COLS, rows)

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}
    state[COUNTY] = {
        "source": BASE, "parser": "monroe_app", "election_id": eid,
        "snapshot": stamp, "page_status": status, "pages": npages,
        "precincts": len({r["precinct"] for r in rows}), "rows": len(rows),
        "candidate_totals_checked": checked, "mismatches": len(bad),
        "warnings": len(warns),
        "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    build.main()


if __name__ == "__main__":
    main()
