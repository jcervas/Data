#!/usr/bin/env python3
"""Precinct results from Enhanced Voting, the JSON API behind its React page
(Lancaster).

The cleanest kind of source in this folder: no parsing, no file to download, no
HTML. Two endpoints under `/results/public/api/elections/{jurisdiction}/
{election}` do the whole county --

    /data                    the election: its 14 ballot items with county-wide
                             summaryResults, its 241 precincts, its turnout
    /data/ballot-item/{id}   the same, plus `breakdownResults` -- one entry per
                             precinct, each candidate split into Election Day /
                             Mail / Provisional

-- so a county is 1 + (ballot items) requests. Lancaster is 15 of them for 241
precincts, 14 contests and 216,492 governor votes.

Nothing in here is Lancaster-specific. Enhanced Voting runs other
jurisdictions on the same two endpoints, so a county is two strings in
`enhanced_voting_sources.json` -- the slug in its URL and its election's public
id -- and the ballot items, the precincts and the vote-method group names are
all read off the API rather than configured.

**`groupResults` are not in a fixed order.** In Lancaster's first precinct
Shapiro's three groups arrive Election Day, Mail, Provisional and Garrity's
arrive Provisional, Election Day, Mail -- in the same precinct, in the same
contest. A reader that takes them positionally gets a county whose mail and
provisional columns are swapped per candidate, which no total would catch
because a sum is a sum. They are matched on `groupName` here, and a group name
this does not recognize is reported rather than guessed at.

**Two write-in buckets, and they are disjoint.** The contest lists both
`Write-In` (isWriteIn -- the unresolved bucket, 0 everywhere in Lancaster) and
`SCATTERED` (isQualifiedWriteIn, 236 votes), and they add to the contest total
rather than one containing the other: 111,637 + 101,640 + 2,979 + 0 + 236 is
the published 216,492. So neither may be dropped for the other -- which is the
Erie write-in trap running the other way, where an aggregate row *does* contain
the named ones. An option with no votes at all in a precinct is not written,
which keeps the empty `Write-In` row out of `long/` and so stops `build.py`
reading it as the aggregate and discarding SCATTERED with it. If a county ever
reports votes in both at once this prints a warning, because the wide file
would then undercount that county's write-ins.

**Zeros are written, empty ballot options are not.** The county reports all
three vote methods for every precinct, so a method that is zero there is
written as a zero: that is what tells a reader its provisional column is empty
rather than missing, and it is why Lancaster's `split` reads `eday/mail/prov`
in all 241 precincts and not `eday/mail` in the ones where no provisional
ballot was cast. A ballot option with no votes at all in a precinct is what
gets dropped -- which is also what keeps the empty `Write-In` bucket above out
of the file.

**What it checks itself against.** Every ballot item carries the county-wide
`summaryResults` alongside the per-precinct breakdown, with the same three-way
split, so the precincts are summed and held against it twice over: each
candidate's total, and each candidate's eday/mail/prov. 70 cells for Lancaster's
governor race and 1,030 across the ballot, none off. The contest's own
`voteTotal` and `breakdownResultCount` are checked too.

Lancaster then reconciles to the state's published splits in all nine cells and
is **+3 on the state's total column, because that column disagrees with the
state's own splits** -- the state's Shapiro total is 2 below its own eday + mail
+ prov and its Garrity total 1 below. The county's API matches the state's
splits exactly. That is the state's arithmetic, not a gap here.

    python3 fetch_enhanced_voting.py
    python3 fetch_enhanced_voting.py Lancaster
    python3 fetch_enhanced_voting.py --rebuild   # re-read the saved snapshot
    python3 fetch_enhanced_voting.py --force     # re-write even if unchanged
"""
import glob
import gzip
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
SOURCES = os.path.join(HERE, "enhanced_voting_sources.json")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
# Every Enhanced Voting site this has been seen on serves the API off the same
# host as the public page, under /results/public/api/.
API = ("https://electionresults.{host}/results/public/api/elections/"
       "{jurisdiction}/{election}/data")
# The group names Enhanced Voting uses for the three vote methods, mapped to
# the labels build.canon_votetype understands. Matched on the name, never on
# position: the groups come back in a different order per candidate.
GROUPS = {"election day voting": "Election Day", "election day": "Election Day",
          "mail voting": "Mail", "mail": "Mail", "mail-in": "Mail",
          "absentee": "Mail", "absentee voting": "Mail",
          "provisional voting": "Provisional", "provisional": "Provisional"}


def context():
    ctx = ssl.create_default_context()
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx


def get(url, timeout=180):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=context()) as r:
        return r.read()


def sources():
    with open(SOURCES) as f:
        return json.load(f)["sources"]


def api_base(cfg):
    """The /data endpoint for one jurisdiction.

    `host` is given outright where a county's results host is not simply
    electionresults.<something>; otherwise it is taken off the public page URL,
    which is the thing a human has in hand when adding a county.
    """
    host = cfg.get("host")
    if not host:
        page = cfg.get("public_page", "")
        host = page.split("//", 1)[-1].split("/", 1)[0]
        host = host.split("electionresults.", 1)[-1]
    return API.format(host=host, jurisdiction=cfg["jurisdiction"],
                      election=cfg["election"])


def en(field):
    """An Enhanced Voting localized string -> its English text.

    Every name on the API is a list of {languageId, text}. English is taken
    where it is offered and the first entry otherwise, so a bilingual
    jurisdiction does not come back empty.
    """
    if isinstance(field, str):
        return field.strip()
    if not field:
        return ""
    for item in field:
        if (item.get("languageId") or "").lower().startswith("en"):
            return (item.get("text") or "").strip()
    return (field[0].get("text") or "").strip()


def vote_type(group_name, warns, where):
    label = GROUPS.get(group_name.strip().lower())
    if label:
        return label
    # Not one of the names seen before. canon_votetype's own rules are a
    # reasonable guess, but a guess is worth saying out loud -- a group this
    # does not know could be anything, including a second mail bucket.
    warns.append(f"{where}: unrecognized vote-method group {group_name!r} -- "
                 f"passed through for build.canon_votetype to classify")
    return group_name


def to_rows(index, items, county):
    """The index and the per-ballot-item breakdowns -> long rows + turnout.

    One ballot option in one precinct becomes one row per vote method, zeros
    included -- the county reports all three methods for every precinct, and
    writing the zero is what tells a reader that its provisional column is
    empty rather than absent. What is dropped instead is a ballot option with
    no votes at all in that precinct, which matters for more than file size
    here: Lancaster's empty `Write-In` bucket would otherwise look to build.py
    like the aggregate write-in row that contains the named ones, and
    SCATTERED's 236 votes would be dropped against it.
    """
    stamp = (index.get("election", {}).get("asOf")
             or index.get("election", {}).get("lastUpdated") or "")
    rows, warns = [], []
    both_writein = []
    for item in items.values():
        contest = en(item.get("name"))
        for brk in item.get("breakdownResults") or []:
            precinct = en((brk.get("precinct") or {}).get("name"))
            if not precinct:
                warns.append(f"{contest}: a breakdown entry carries no "
                             f"precinct name")
                continue
            pos = neg = 0
            for opt in brk.get("ballotOptions") or []:
                choice = en(opt.get("name"))
                party = (opt.get("party") or {}).get("abbreviation") or ""
                total = int(opt.get("voteCount") or 0)
                groups = opt.get("groupResults") or []
                part = 0
                for g in groups:
                    votes = int(g.get("voteCount") or 0)
                    part += votes
                    if not total:
                        continue
                    rows.append({
                        "county": county, "precinct": precinct,
                        "contest": contest, "contest_key": "",
                        "choice": choice, "party": party.strip(),
                        "vote_type": vote_type(
                            en(g.get("groupName")), warns,
                            f"{precinct} / {contest} / {choice}"),
                        "votes": votes, "snapshot": stamp})
                if groups and part != total:
                    warns.append(f"{precinct} / {contest} / {choice}: "
                                 f"voteCount {total} != groupResults {part}")
                if not groups and total:
                    warns.append(f"{precinct} / {contest} / {choice}: "
                                 f"{total} votes and no groupResults -- no "
                                 f"vote-method split for this row")
                if opt.get("isWriteIn") and not opt.get("isQualifiedWriteIn"):
                    neg += total
                elif opt.get("isQualifiedWriteIn"):
                    pos += total
            if pos and neg:
                both_writein.append(f"{precinct} / {contest}")
    if both_writein:
        warns.append(
            f"{len(both_writein)} precinct-contests report votes in BOTH the "
            f"unresolved 'Write-In' bucket and a named write-in "
            f"({both_writein[0]} first). Both are written, and build.py will "
            f"then read the unresolved one as the aggregate and drop the named "
            f"ones -- the wide file undercounts this county's write-ins until "
            f"build.py learns the difference")

    turn = []
    for t in index.get("voterTurnout") or []:
        precinct = en(t.get("precinctName"))
        reg = int(t.get("voterRegistration") or 0)
        cast = int(t.get("ballotsCast") or 0)
        if not precinct or not (reg or cast):
            continue
        turn.append({
            "county": county, "precinct": precinct, "registered": reg,
            "ballots_cast": cast,
            "turnout_pct": f"{cast / reg * 100:.2f}" if reg else "",
            "snapshot": stamp})
    return rows, turn, stamp, warns


def check(rows, items):
    """Hold the precinct rows against each item's own county-wide summary.

    Every ballot item publishes `summaryResults` with the same three-way split
    as the breakdown, so each candidate is checked four ways -- total, election
    day, mail, provisional -- and the contest's own `voteTotal` and
    `breakdownResultCount` on top of that.

    -> (cells checked, [(what, published, summed)]).
    """
    got, split = {}, {}
    for r in rows:
        key = (r["contest"], r["choice"])
        got[key] = got.get(key, 0) + r["votes"]
        split[(key, build.canon_votetype(r["vote_type"]))] = \
            split.get((key, build.canon_votetype(r["vote_type"])), 0) \
            + r["votes"]
    seen_precincts = {}
    for r in rows:
        seen_precincts.setdefault(r["contest"], set()).add(r["precinct"])

    checked, bad = 0, []
    for item in items.values():
        contest = en(item.get("name"))
        for opt in (item.get("summaryResults") or {}).get("ballotOptions") or []:
            name = en(opt.get("name"))
            key = (contest, name)
            want = int(opt.get("voteCount") or 0)
            checked += 1
            if got.get(key, 0) != want:
                bad.append((f"{contest} / {name}", want, got.get(key, 0)))
            for g in opt.get("groupResults") or []:
                label = build.canon_votetype(
                    GROUPS.get(en(g.get("groupName")).strip().lower()
                               ) or en(g.get("groupName")))
                w = int(g.get("voteCount") or 0)
                checked += 1
                if split.get((key, label), 0) != w:
                    bad.append((f"{contest} / {name} / {label}", w,
                                split.get((key, label), 0)))
        want = item.get("voteTotal")
        if want is not None:
            checked += 1
            mine = sum(v for (c, _), v in got.items() if c == contest)
            if mine != int(want):
                bad.append((f"{contest} / contest total", int(want), mine))
        want = item.get("breakdownResultCount")
        if want is not None:
            checked += 1
            mine = len(seen_precincts.get(contest, ()))
            if mine != int(want):
                bad.append((f"{contest} / precincts", int(want), mine))
    return checked, bad


def saved(county):
    return sorted(glob.glob(os.path.join(SNAP, f"{county}_*_enhanced.json.gz")),
                  key=os.path.getmtime)


def one(county, cfg, rebuild=False, force=False):
    base = api_base(cfg)
    if rebuild:
        paths = saved(county)
        if not paths:
            print(f"{county:<14} no saved snapshot to rebuild from")
            return None
        with gzip.open(paths[-1], "rt", encoding="utf-8") as f:
            doc = json.load(f)
        index, items, note = doc["index"], doc["items"], "saved"
    else:
        try:
            raw = [get(base)]
            index = json.loads(raw[0])
            items = {}
            for item in index.get("ballotItems") or []:
                body = get(f"{base}/ballot-item/{item['id']}")
                raw.append(body)
                doc = json.loads(body)
                full = doc.get("ballotItemWithBreakdown")
                if not full:
                    print(f"{county:<14} ballot item {item['id']} returned no "
                          f"breakdown")
                    return None
                items[item["id"]] = full
        except Exception as exc:
            print(f"{county:<14} {type(exc).__name__} on fetch -- {exc}")
            return None
        if not items:
            print(f"{county:<14} the election lists no ballot items")
            return None
        # The API stamps the election (`asOf`), but that moves on every publish
        # whether or not a number did, so freshness is the bytes.
        digest = hashlib.sha256(b"".join(raw)).hexdigest()[:12]
        path = os.path.join(SNAP, f"{county}_{digest}_enhanced.json.gz")
        fresh = not os.path.exists(path)
        if fresh or force:
            os.makedirs(SNAP, exist_ok=True)
            with gzip.open(path, "wt", encoding="utf-8") as f:
                json.dump({"index": index, "items": items}, f)
        note = "NEW" if fresh else "unchanged"

    rows, turn, stamp, warns = to_rows(index, items, county)
    checked, bad = check(rows, items)

    el = index.get("election", {})
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    precincts = len({r["precinct"] for r in rows})
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    print(f"{county:<14} {note:<9} ev    {precincts:>5} precincts "
          f"{gov:>8,} governor  {checked:>4} cells ok  {stamp}{flag}")
    print(f"   {len(items)} ballot items, {len(rows):,} rows, "
          f"{len(turn)} precincts with turnout, "
          f"official={el.get('isOfficialResults')}, "
          f"version {el.get('publishVersionId')}")
    for w in warns[:5]:
        print("    warn", w)
    for k, a, b in bad[:5]:
        print(f"    mismatch {k}: api says {a:,}, precincts sum to {b:,}")
    return (note, rows, turn, stamp, warns, bad, checked, base,
            len(items), el)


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
    for county, cfg in sorted(src.items()):
        got = one(county, cfg, rebuild, force)
        if not got:
            continue
        (note, rows, turn, stamp, warns, bad, checked, base, nitems,
         el) = got
        if not rows:
            print(f"{county:<14} no rows parsed -- not written")
            continue
        build.write_csv(
            os.path.join(build.LONG, f"enhanced_voting_{county}.csv"),
            build.LONG_COLS, rows)
        if turn:
            build.write_csv(
                os.path.join(build.TURN, f"enhanced_voting_{county}.csv"),
                build.TURN_COLS, turn)
        state[county] = {
            "source": base, "parser": "enhanced_voting", "snapshot": stamp,
            "ballot_items": nitems,
            "publish_version": el.get("publishVersionId", ""),
            "official": bool(el.get("isOfficialResults")),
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
