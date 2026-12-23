#!/usr/bin/env python3
"""Precinct results from CountySuite Elections, the Teleosoft platform (Greene).

No JavaScript, no file to download, no API -- just server-rendered ASP.NET, one
page per precinct, which is why nothing else here reads it and why it is easy
once you look. Two layouts matter:

    Default.aspx?PageLayout=PRECINCTS&Election={eid}
        links every precinct, giving its id and its name

    Default.aspx?PageLayout=BYPRECINCT&Election={eid}&Precinct={id}
        that precinct's contests, each as a small HTML table

So a county is 1 + N fetches and a table scraper. Greene is 42 precincts.

**How a page is read.** A contest is an `<h1>` followed by an empty `<h2>` and
a `<div id=results_module>`; inside it each candidate is its own
`<table width=85%>`. The candidate's name is split across two tags --
`<h1>Dem Josh</h1><h2>Shapiro<span class=party_name> (Democrat)</span></h2>` --
so the name is the two joined, and the party comes out of the span. The leading
party token is dropped only when the party field corroborates it ("Dem"
against "Democrat"), which leaves a name like "Ind Jodi Borello" alone if a
county ever disagrees with itself.

**Greene publishes no split and no registration.** The page header says
"Unofficial Results with MI/Abs/Prov", meaning mail, absentee and provisional
are *included* in the totals but not broken out, so every row is written as
vote type "all" and the wide file reports Greene's split as "none" -- the same
honest treatment Bucks gets. "Ballots Cast - Total" is a pseudo-contest giving
ballots cast per precinct, which is kept as turnout; there is no registration
figure anywhere on the site, so `registered` and `turnout_pct` are left empty
rather than invented.

**There is no generation timestamp either.** Nothing on the page says when the
numbers were produced, so `snapshot` is the date this ran, and the page's own
status line ("42 of 42 precincts reporting", "Unofficial Results with
MI/Abs/Prov") is recorded in `snapshots/state.json` instead, where it can be
compared run to run.

    python3 fetch_countysuite.py
    python3 fetch_countysuite.py Greene
    python3 fetch_countysuite.py --rebuild    # re-read saved pages, no network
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
SOURCES = os.path.join(HERE, "countysuite_sources.json")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")

# "Ballots Cast - Total" and "- Blank" are rendered as contests but are not
# ones. Total is the precinct's ballots cast; Blank is its undervote count.
BALLOTS_TOTAL = re.compile(r"^Ballots Cast\s*-\s*Total$", re.I)
BALLOTS_ANY = re.compile(r"^Ballots Cast\s*-", re.I)
MODULE = re.compile(r"<h1>([^<]*)</h1>\s*<h2>\s*</h2>\s*"
                    r"<div id=results_module>(.*?)</div>", re.S)
CAND = re.compile(r"<h1>(.*?)</h1>\s*<h2>(.*?)"
                  r"(?:<span class=party_name>\s*\((.*?)\)</span>)?\s*</h2>",
                  re.S)
VOTES = re.compile(r"<td width=15% align=left>\s*([\d,]+)\s*</td>")
PRECINCT_LINK = re.compile(
    r'href="([^"]*PageLayout=BYPRECINCT[^"]*Precinct=(\d+))"[^>]*>([^<]+)<',
    re.I)
STATUS = re.compile(r"<span class=variable_info>(.*?)</span>", re.S)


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


def sources():
    with open(SOURCES) as f:
        return json.load(f)["sources"]


def text(s):
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


def precinct_list(index_page, index_url):
    """The index -> [(id, name, url)], in the order the county lists them."""
    out, seen = [], set()
    for href, pid, name in PRECINCT_LINK.findall(index_page):
        if pid in seen:
            continue
        seen.add(pid)
        out.append((pid, text(name),
                    urllib.parse.urljoin(index_url, html.unescape(href))))
    return out


def drop_party_prefix(name, party):
    """"Dem Josh Shapiro" + "Democrat" -> "Josh Shapiro".

    Only when the party field agrees, so a name whose first word merely looks
    like a party abbreviation survives intact.
    """
    bits = name.split()
    if len(bits) > 1 and party and party.lower().startswith(bits[0].lower()):
        return " ".join(bits[1:])
    return name


def parse_precinct(page, county, fallback_name, stamp):
    """One BYPRECINCT page -> (long rows, ballots cast or None, [warnings])."""
    m = re.search(r"<h3>(.*?)</h3>", page, re.S)
    precinct = text(m.group(1)) if m else fallback_name
    precinct = re.sub(r"\s+Voting Precinct$", "", precinct, flags=re.I).strip()
    precinct = precinct or fallback_name

    rows, cast, warns = [], None, []
    for contest, body in MODULE.findall(page):
        contest = text(contest)
        got = []
        for chunk in re.split(r"<table width=85%", body):
            cm = CAND.search(chunk)
            vs = VOTES.findall(chunk)
            if not cm or not vs:
                continue
            party = text(cm.group(3))
            name = text(f"{text(cm.group(1))} {text(cm.group(2))}")
            if party.lower() == "no party specified":
                party = ""
            got.append((drop_party_prefix(name, party), party,
                        int(vs[-1].replace(",", ""))))
        if not got:
            warns.append(f"{precinct} / {contest}: no candidate rows read")
            continue
        if BALLOTS_ANY.match(contest):
            if BALLOTS_TOTAL.match(contest):
                cast = got[0][2]
            continue
        for name, party, votes in got:
            rows.append({
                "county": county, "precinct": precinct, "contest": contest,
                "contest_key": "", "choice": name, "party": party,
                # The county folds mail, absentee and provisional into these
                # numbers without breaking them out, so there is no split to
                # record and "" becomes "all" downstream.
                "vote_type": "", "votes": votes, "snapshot": stamp})
    if not rows:
        warns.append(f"{precinct}: no contests read at all")
    return rows, cast, warns


def check(rows, cast_by_precinct):
    """Hold each precinct's largest contest against its ballots-cast figure.

    There is no published total to check against, so this checks the one
    relation the data must satisfy: no contest can draw more votes than there
    were ballots. -> (precincts checked, [(what, ballots, votes)]).
    """
    by = {}
    for r in rows:
        by.setdefault((r["precinct"], r["contest"]), 0)
        by[(r["precinct"], r["contest"])] += r["votes"]
    checked, bad = 0, []
    for precinct, cast in sorted(cast_by_precinct.items()):
        if not cast:
            continue
        checked += 1
        for (p, contest), total in by.items():
            if p == precinct and total > cast:
                bad.append((f"{precinct} / {contest}", cast, total))
    return checked, bad


def saved(county):
    d = os.path.join(SNAP, f"{county}_countysuite")
    return sorted(glob.glob(os.path.join(d, "*.html.gz")))


def one(county, index_url, rebuild=False, force=False):
    county_dir = os.path.join(SNAP, f"{county}_countysuite")
    if rebuild:
        paths = saved(county)
        if not paths:
            print(f"{county:<14} no saved pages")
            return None
        # A snapshot holds the whole set in one file, form-feed separated --
        # so it has to be split back apart. Reading it as a single page makes
        # every contest on all 42 pages land under the first page's precinct.
        pages = []
        for q in paths[-1:]:
            with gzip.open(q, "rt", encoding="utf-8") as f:
                for i, page in enumerate(f.read().split("\f")):
                    if page.strip():
                        pages.append((str(i), "", page))
        index = None
        note = "saved"
    else:
        index = get(index_url)
        plist = precinct_list(index, index_url)
        if not plist:
            print(f"{county:<14} index listed no precincts -- layout changed?")
            return None
        pages = []
        for pid, name, url in plist:
            try:
                pages.append((pid, name, get(url)))
            except Exception as exc:
                print(f"{county:<14} {type(exc).__name__} on precinct {pid}")
                return None
        note = "fetched"

    stamp = time.strftime("%Y-%m-%d")
    rows, cast, warns = [], {}, []
    for pid, name, page in pages:
        r, c, w = parse_precinct(page, county, name or f"precinct {pid}", stamp)
        rows += r
        warns += w
        if r:
            cast[r[0]["precinct"]] = c
    checked, bad = check(rows, cast)

    # Change detection over the pages themselves, since the county stamps
    # nothing: same bytes means the same numbers.
    digest = hashlib.sha256(
        "".join(p for _, _, p in pages).encode("utf-8")).hexdigest()[:12]
    if not rebuild:
        os.makedirs(county_dir, exist_ok=True)
        existing = {os.path.basename(p) for p in saved(county)}
        fresh = f"{digest}_pages.html.gz" not in existing
        if fresh or force:
            # One file for the set: 42 pages of 13 KB is small, and keeping
            # them together means a rebuild reads one file per snapshot.
            with gzip.open(os.path.join(county_dir, f"{digest}_pages.html.gz"),
                           "wt", encoding="utf-8") as f:
                f.write("\f".join(p for _, _, p in pages))
        note = "NEW" if fresh else "unchanged"

    status = "; ".join(text(s) for s in STATUS.findall(index)[:3]) if index else ""
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    precincts = len({r["precinct"] for r in rows})
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{county:<14} {note:<9} csuite{precincts:>5} precincts "
          f"{gov:>8,} governor  {checked:>4} ballot checks  {stamp}{flag}")
    if status:
        print(f"   page says: {status}")
    for w in warns[:4]:
        print("    warn", w)
    for k, a, b in bad[:4]:
        print(f"    over ballots {k}: {a} cast but {b} votes")

    turn = [{"county": county, "precinct": p, "registered": "",
             "ballots_cast": c, "turnout_pct": "", "snapshot": stamp}
            for p, c in sorted(cast.items()) if c]
    return note, rows, turn, stamp, warns, bad, checked, status, len(pages)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)

    src = sources()
    if args:
        want = {a.lower() for a in args}
        src = {k: v for k, v in src.items() if k.lower() in want}
        if not src:
            sys.exit(f"not in {os.path.basename(SOURCES)}: {', '.join(args)}")

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}

    done = 0
    for county, index_url in sorted(src.items()):
        got = one(county, index_url, rebuild, force)
        if not got:
            continue
        note, rows, turn, stamp, warns, bad, checked, status, npages = got
        if not rows:
            continue
        build.write_csv(os.path.join(build.LONG, f"countysuite_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"countysuite_{county}.csv"),
                            build.TURN_COLS, turn)
        state[county] = {
            "source": index_url, "parser": "countysuite", "snapshot": stamp,
            "page_status": status, "pages": npages,
            "precincts": len({r["precinct"] for r in rows}),
            "rows": len(rows), "contests_checked": checked,
            "mismatches": len(bad), "warnings": len(warns),
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        done += 1

    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    if done:
        build.main()


if __name__ == "__main__":
    main()
