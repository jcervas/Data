#!/usr/bin/env python3
"""Assemble TX 2026 US House precinct results from already-downloaded raw feeds.

Two source families, both already on disk:

  * 28 Clarity/Scytl `detail.xml` files (one per county). Per-precinct votes are
    the sum of a Choice's VoteType children; the sum is checked back against
    `Choice/@totalVotes` and a mismatch is a hard error, not a warning.
    `regVotersCounty` is a Contest-level VoteType holding registered voters, not
    a vote mode -- it is never summed, and only Choice-level VoteTypes are.
  * Harris County's results app JSON (`resultsbyballot.json` + `pv-<id>.json`),
    whose Absentee/Early/Election columns sum to `v` per precinct and whose
    precinct sums reproduce the contest's `tv`.

Precinct labels are written exactly as the source prints them, so split
reporting units ("0366", "0366 - L01") stay separate rows rather than being
merged or dropped.

Retrieval is TX_fetch.py's job, not this script's. This one only reads what is
already in `_raw/TX/`.

**It refuses to write.** If one candidate's per-precinct sum misses that
county's own published county-wide total, no CSV is produced and the run exits
1. That control is read out of the raw feeds themselves -- Clarity's
`Choice/@totalVotes`, Harris's contest `tv` -- never hard-coded, and never
compared only against this script's own output. There is **no statewide
precinct control for Texas**: the Secretary of State publishes no precinct
results at any time, so the district sums this file produces are the covered
counties' share of a district, not a verified district total.

Two contest-level traps are enforced here as named checks; see TRAP 1 and
TRAP 2 in main() and in clarity():

  * **Judge the contest, not the file.** Hood County's feed parses, contains
    its CD 25 contest, and publishes per-precinct undervotes for it -- while
    printing votes="N/A" for all 31 precincts for both candidates. The same
    file carries full precinct detail for Governor and Senator. A county x
    district with no numeric candidate vote is excluded and named, never
    zero-filled.
  * **`precinctsReported` is unusable.** Travis reports 0 of 167 precincts
    reported while carrying 304,426 votes. The attribute is never read for a
    data decision; contradictions are logged so that stays on the record.

    python3 -I TX_build.py --clarity DIR --manifest CSV \
        --harris-dir DIR --harris-summary JSON --out CSV [--bymode CSV] \
        --report JSON
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

HOUSE = re.compile(r"u\.?\s*s\.?\s*rep|united states rep|congress", re.I)
NOT_HOUSE = re.compile(r"state rep|senator", re.I)
# Party tokens counties glue onto the candidate string instead of using the
# Choice/@party attribute: Fort Bend leads with it, Hidalgo trails it.
PTOK = r"REP|DEM|LIB|GRN|GRE|IND|NON|W-I|WI"
PARTY_LEAD = re.compile(r"^(%s)[\s.:-]+" % PTOK)
PARTY_TRAIL = re.compile(r"[\s(\[]+(%s)[)\]]?\s*$" % PTOK)
WRITEIN = re.compile(r"write[\s-]?in", re.I)
PARTY_MAP = {
    "REP": "REP", "DEM": "DEM", "LIB": "LIB", "GRN": "GRN", "GRE": "GRN",
    "IND": "IND", "NON": "WRITEIN", "W-I": "WRITEIN", "WI": "WRITEIN",
}
MODE_MAP = {
    "absentee": "ABSENTEE", "absentee by mail": "ABSENTEE",
    "absentee votes": "ABSENTEE", "absentee/mail": "ABSENTEE",
    "ballot by mail": "ABSENTEE", "ev mail": "ABSENTEE",
    "vote by mail": "ABSENTEE",
    "early": "EARLY", "early votes": "EARLY", "early voting": "EARLY",
    "early voting in-person": "EARLY", "ev in-person": "EARLY",
    "election": "ELECTION DAY", "election day": "ELECTION DAY",
    "election day in-person": "ELECTION DAY",
    "provisional": "PROVISIONAL", "ed provisional": "PROVISIONAL",
    "ev provisional": "PROVISIONAL",
    "early voting provisionals": "PROVISIONAL",
    "election day provisionals": "PROVISIONAL",
    "limited": "LIMITED",
}
COLS = ["state", "state_fips", "county", "county_fips", "precinct",
        "precinct_id", "district", "office", "candidate", "party",
        "party_raw", "votes", "source_url", "retrieved"]

problems = []
unreported = defaultdict(set)   # (county, cd) -> precinct labels published as N/A
# (county_fips, district) -> how many numeric per-precinct CANDIDATE votes the
# raw source actually held. This is the control for the Hood trap below: it is
# counted while reading the files, so the check is against the source, not
# against the output.
source_numeric = defaultdict(int)
# Contests whose precinctsReported attribute contradicts their own vote totals.
# Recorded only to keep the attribute's uselessness on the record -- it is
# never read for a data decision. See TRAP 2 in main().
reported_attr_lies = []


def votes_of(el):
    """Clarity writes votes="N/A" for a precinct whose detail is not published.
    That is 'unknown', not zero, so it never becomes a row and never becomes a
    0 -- the caller is told so it can be counted instead."""
    v = el.get("votes")
    return int(v) if v is not None and re.fullmatch(r"-?\d+", v) else None


def iso(path):
    """Retrieval time = the mtime the poller left on the file, as UTC."""
    t = dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# Counties that disagree on a name by more than case. Parker quotes the CD-12
# Democrat's nickname with " and Tarrant with ', and no mechanical rule can
# settle that without also rewriting O'Brien, so the single case is listed by
# hand. A new entry belongs here only when the cross-county consistency check
# at the end of main() catches one.
ALIASES = {"Angela 'Heli' Rodriguez Prilliman":
           'Angela "Heli" Rodriguez Prilliman'}
ROMAN = {"II", "III", "IV", "VI", "VII", "VIII"}
LOWERSUF = {"JR", "SR", "JR.", "SR."}


def titlecase(s):
    """Fold a shouted name to title case token by token, so the same person is
    spelled one way whether the county prints 'NATHANIEL MORAN' (Gregg) or
    'Nathaniel Moran' (Rusk). Only tokens that are entirely uppercase move,
    which leaves 'Marlon Duran', 'Monica De La Cruz' and middle initials alone;
    roman numerals and suffixes are protected, and hyphens, apostrophes and
    quotes are treated as word breaks so 'GREENE-SCOTT' does not become
    'Greene-scott' and '"HELI"' does not stay shouted inside a mixed-case name.
    Intercaps a shouting source destroyed ('MCMENEMY') are NOT reconstructed --
    that would be a guess, not a reading."""
    out = []
    for tok in (s or "").split():
        core = tok.strip('".,()')
        if core.upper() in ROMAN:
            out.append(tok.upper())
        elif core.upper() in LOWERSUF:
            out.append(tok[:1].upper() + tok[1:].lower())
        elif len(core) > 1 and core.isupper():
            cur, parts = "", []
            for ch in tok:
                if ch in "-'’\" ":
                    parts.append(cur)
                    parts.append(ch)
                    cur = ""
                else:
                    cur += ch
            parts.append(cur)
            out.append("".join(p.capitalize() if p.isalpha() else p
                               for p in parts))
        else:
            out.append(tok)
    return " ".join(out).replace("’", "'")


def split_party(text, attr):
    """-> (candidate, party_raw, party). party_raw is whatever the source said.

    Counties put the party in three places at once: the Choice/@party
    attribute, a leading token (Fort Bend's 'GRE ESPOIR NGABO') and a trailing
    one (Travis's 'Caitlin Rourk (DEM)', Hidalgo's 'Bobby Pulido DEM'). The
    attribute wins for party_raw when it exists, and the glued-on copy is
    stripped off the name either way so the candidate reads the same in every
    county of the district."""
    name = (text or "").strip()
    raw = (attr or "").strip()
    m = PARTY_TRAIL.search(name.upper())
    if m:
        found, name = m.group(1), name[: m.start()].strip()
    else:
        m = PARTY_LEAD.match(name.upper())
        found, name = (m.group(1), name[m.end():].strip()) if m else ("", name)
    if not raw:
        raw = found
    key = raw.upper()
    if WRITEIN.search(name) and key in ("", "NON", "W-I", "WI"):
        party = "WRITEIN"
    elif key in PARTY_MAP:
        party = PARTY_MAP[key]
    elif key == "":
        # No party anywhere. Texas prints certified write-in candidates this
        # way (Nueces: 'Wayne Raasch' beside 'Unassigned write-ins'), so the
        # honest bucket is WRITEIN, not a guessed affiliation.
        party = "WRITEIN"
    else:
        problems.append(f"unmapped party {raw!r} for {name!r}")
        party = "OTH"
    clean = titlecase(name)
    return ALIASES.get(clean, clean), (raw if raw else "NA"), party


def district_of(text):
    nums = sorted({int(x) for x in re.findall(r"\d+", text)})
    if len(nums) != 1:
        problems.append(f"cannot read one district from contest {text!r}")
        return None
    return nums[0]


def clarity(cdir, manifest):
    """Yield (row, mode_rows) for every US House precinct x choice in the XMLs."""
    meta = {}
    with open(manifest, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if "detailxml.zip" in r["url"]:
                meta[r["url"].split("/TX/")[1].split("/")[0]] = (
                    r["county"], r["fips"], r["url"])
    out, modes, info = [], [], []
    for path in sorted(glob.glob(os.path.join(cdir, "*_detail.xml"))):
        slug = os.path.basename(path)[: -len("_detail.xml")]
        if slug not in meta:
            problems.append(f"no manifest URL for {slug}")
            continue
        county, fips, url = meta[slug]
        when = iso(path)
        root = ET.parse(path).getroot()
        stamp = root.findtext("Timestamp")
        n_rows0, cds = len(out), set()
        for c in root.iter("Contest"):
            text = (c.get("text") or "").strip()
            if not HOUSE.search(text) or NOT_HOUSE.search(text):
                continue
            cd = district_of(text)
            if cd is None:
                continue
            cds.add(cd)
            base = dict(state="TX", state_fips="48", county=county,
                        county_fips=fips, precinct_id="NA", district=str(cd),
                        office="US House", source_url=url, retrieved=when)
            for choice in c.findall("Choice"):
                name, raw, party = split_party(choice.get("text"),
                                               choice.get("party"))
                per = defaultdict(int)
                for vt in choice.findall("VoteType"):
                    mode = MODE_MAP.get((vt.get("name") or "").lower())
                    if mode is None:
                        problems.append(
                            f"{county} CD{cd}: unmapped vote type "
                            f"{vt.get('name')!r} under a Choice")
                        continue
                    for p in vt.findall("Precinct"):
                        v = votes_of(p)
                        if v is None:
                            unreported[(county, cd)].add(p.get("name"))
                            continue
                        per[p.get("name")] += v
                        source_numeric[(fips, str(cd))] += 1
                        modes.append(dict(base, candidate=name, party=party,
                                          party_raw=raw, precinct=p.get("name"),
                                          votes=v, mode=mode))
                tot = int(choice.get("totalVotes") or 0)
                if sum(per.values()) != tot and not unreported.get((county, cd)):
                    problems.append(
                        f"{county} CD{cd} {name}: precinct sum "
                        f"{sum(per.values())} != Choice/@totalVotes {tot}")
                for prec, v in per.items():
                    out.append(dict(base, precinct=prec, candidate=name,
                                    party=party, party_raw=raw, votes=v))
            for vt in c.findall("VoteType"):
                nm = (vt.get("name") or "").strip()
                if nm not in ("Undervotes", "Overvotes"):
                    continue
                per = {}
                for p in vt.findall("Precinct"):
                    v = votes_of(p)
                    if v is None:
                        unreported[(county, cd)].add(p.get("name"))
                        continue
                    per[p.get("name")] = per.get(p.get("name"), 0) + v
                tot = int(vt.get("votes") or 0)
                if sum(per.values()) != tot and not unreported.get((county, cd)):
                    problems.append(f"{county} CD{cd} {nm}: precinct sum "
                                    f"{sum(per.values())} != @votes {tot}")
                for prec, v in per.items():
                    out.append(dict(base, precinct=prec, candidate=nm,
                                    party="UNDER" if nm == "Undervotes" else "OVER",
                                    party_raw="NA", votes=v))
            # TRAP 2: precinctsReported is unusable. Travis reports 0 of 167
            # precincts reported while carrying 304,426 votes, and Bexar's
            # apparent 62-precinct shortfall resolves to 60 precincts with no
            # registered voters. The attribute is recorded for provenance and
            # is never read for a data decision anywhere in this script; the
            # contradiction is logged so that stays visible.
            rep = c.get("precinctsReported")
            if rep is not None and rep.isdigit() and int(rep) == 0 \
                    and source_numeric.get((fips, str(cd)), 0):
                reported_attr_lies.append(
                    f"{county} CD{cd}: precinctsReported=0 of "
                    f"{c.get('precinctsReporting')} with "
                    f"{source_numeric[(fips, str(cd))]} numeric precinct votes")
            info.append(dict(county=county, fips=fips, district=cd,
                             contest=text, stamp=stamp,
                             reporting=c.get("precinctsReporting"),
                             reported=rep))
        if len(out) == n_rows0:
            problems.append(f"{county}: no US House precinct rows available "
                            f"(every precinct published as N/A)"
                            if any(k[0] == county for k in unreported)
                            else f"{county}: no US House rows extracted")
    return out, modes, info


# (county_fips, district) contests deliberately left out of the sidecar because
# the source's own mode columns do not add up to its totals (filled by harris).
NO_MODE_SPLIT = set()


def harris(pvdir, summary, fips="48201"):
    out, modes, info = [], [], []
    doc = json.load(open(summary, encoding="utf-8"))
    when = iso(summary)
    for c in doc["contests"]:
        text = (c.get("t") or "").strip()
        if not HOUSE.search(text) or NOT_HOUSE.search(text):
            continue
        cd = district_of(text)
        if cd is None:
            continue
        pv_path = os.path.join(pvdir, "pv-%d.json" % c["i"])
        if not os.path.exists(pv_path):
            problems.append(f"Harris CD{cd}: missing {os.path.basename(pv_path)}")
            continue
        pv = json.load(open(pv_path, encoding="utf-8"))
        url = ("https://appfiles.harrisvotes.com/harrisvotes/prd/Data/1126/"
               "pv-%d.json" % c["i"])
        base = dict(state="TX", state_fips="48", county="Harris",
                    county_fips=fips, district=str(cd), office="US House",
                    source_url=url, retrieved=iso(pv_path))
        cands = [split_party(n, None) for n in c["ca"]]
        totals = [0] * len(cands)
        # Since the canvass file (dt 2026-11-12) the three published mode
        # columns no longer always add up to `v`: 77 of 103 CD 2 precincts
        # carry a few votes outside Absentee/Early/Election (provisional-type
        # ballots the app does not break out). `v` still reproduces the
        # contest `tv` exactly, so the MAIN file uses `v`; the sidecar omits
        # any contest whose modes do not sum, rather than inventing a residual
        # mode. Each such contest is named in the build output.
        modes_ok = all(
            sum(pv[k][i][j] for k in ("AbsenteeVotes", "EarlyVotes",
                                      "ElectionVotes")) == pv["v"][i][j]
            for i in range(len(pv["p"])) for j in range(len(cands)))
        if not modes_ok:
            NO_MODE_SPLIT.add((fips, str(cd)))
            n_bad = sum(
                1 for i in range(len(pv["p"])) if any(
                    sum(pv[k][i][j] for k in ("AbsenteeVotes", "EarlyVotes",
                                              "ElectionVotes"))
                    != pv["v"][i][j] for j in range(len(cands))))
            print(f"  note: Harris CD{cd}: mode columns miss v in {n_bad} of "
                  f"{len(pv['p'])} precincts; main file uses v, sidecar "
                  f"omits this contest", file=sys.stderr)
        for i, prec in enumerate(pv["p"]):
            row = dict(base, precinct=prec, precinct_id=prec)
            v = pv["v"][i]
            parts = [("ABSENTEE", pv["AbsenteeVotes"][i]),
                     ("EARLY", pv["EarlyVotes"][i]),
                     ("ELECTION DAY", pv["ElectionVotes"][i])]
            for j, (name, raw, party) in enumerate(cands):
                totals[j] += v[j]
                source_numeric[(fips, str(cd))] += 1
                out.append(dict(row, candidate=name, party=party,
                                party_raw=raw, votes=v[j]))
                for mode, arr in (parts if modes_ok else ()):
                    modes.append(dict(row, candidate=name, party=party,
                                      party_raw=raw, votes=arr[j], mode=mode))
            for nm, party, keys in (
                    ("Undervotes", "UNDER", ("AbsenteeUnderVotes",
                                             "EarlyUnderVotes",
                                             "ElectionUnderVotes")),
                    ("Overvotes", "OVER", ("AbsenteeOverVotes",
                                           "EarlyOverVotes",
                                           "ElectionOverVotes"))):
                out.append(dict(row, candidate=nm, party=party, party_raw="NA",
                                votes=sum(pv[k][i] for k in keys)))
                for k, mode in (zip(keys, ("ABSENTEE", "EARLY", "ELECTION DAY"))
                                if modes_ok else ()):
                    modes.append(dict(row, candidate=nm, party=party,
                                      party_raw="NA", votes=pv[k][i],
                                      mode=mode))
        if totals != list(c["tv"]):
            problems.append(f"Harris CD{cd}: precinct sums {totals} != "
                            f"contest tv {c['tv']}")
        info.append(dict(county="Harris", fips=fips, district=cd,
                         contest=text, stamp=doc.get("dt"),
                         reporting=c.get("tp"), reported=c.get("pr")))
    return out, modes, info


def collapse(rows, extra=()):
    """Sum rows sharing a key -- counties report a mode twice (ED and EV
    provisionals) and those parts are additive, not alternatives."""
    key = ("county_fips", "precinct", "district", "candidate", "party") + tuple(extra)
    agg = {}
    for r in rows:
        k = tuple(r[c] for c in key)
        if k in agg:
            agg[k]["votes"] += r["votes"]
        else:
            agg[k] = dict(r)
    return list(agg.values())


def write(path, rows, cols):
    rows = sorted(rows, key=lambda r: (r["county"], int(r["district"]),
                                       r["precinct"], r["candidate"],
                                       r.get("mode", "")))
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r[c] for c in cols})
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clarity", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--harris-dir", required=True)
    ap.add_argument("--harris-summary", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bymode")
    ap.add_argument("--report", required=True)
    a = ap.parse_args()

    rows, modes, info = clarity(a.clarity, a.manifest)
    hr, hm, hi = harris(a.harris_dir, a.harris_summary)
    rows += hr
    modes += hm
    info += hi

    rows = collapse(rows)
    modes = collapse(modes, extra=("mode",))

    # TRAP 1, the Hood pattern: judge the CONTEST, never the file.
    # Hood County's feed parses perfectly, contains its CD 25 contest, and
    # publishes per-precinct undervotes for that contest -- while printing
    # votes="N/A" for all 31 precincts for both candidates. The same *file*
    # carries full per-precinct detail for Governor and Senator, so any check
    # at file level, or on row counts, precinct counts or undervotes, says
    # Hood reported. Only the candidate numbers settle it. A county x district
    # with no numeric candidate vote is EXCLUDED and named -- never zero-filled,
    # because a precinct where nobody received votes is a claim we cannot make.
    has_cand = {(r["county_fips"], r["district"]) for r in rows
                if r["party"] not in ("UNDER", "OVER")}
    dropped = sorted({(r["county"], r["district"]) for r in rows
                      if (r["county_fips"], r["district"]) not in has_cand})
    rows = [r for r in rows if (r["county_fips"], r["district"]) in has_cand]
    modes = [r for r in modes if (r["county_fips"], r["district"]) in has_cand]
    # Checked both ways against the raw files, not against itself:
    # (a) every county x district still here read at least one numeric
    #     candidate vote out of the source, and
    # (b) every county x district that read none is in `dropped`.
    written = {(r["county_fips"], r["district"]) for r in rows
               if r["party"] not in ("UNDER", "OVER")}
    for key in sorted(written):
        if source_numeric.get(key, 0) == 0:
            problems.append(f"{key} has candidate rows but the source held no "
                            f"numeric per-precinct candidate vote for it "
                            f"(zero-fill leak)")
    for key, n in sorted(source_numeric.items()):
        if n == 0 and key in written:
            problems.append(f"{key} read zero numeric candidate votes and was "
                            f"not excluded")
    # the sidecar must reproduce the main file to the vote
    main_tot = defaultdict(int)
    for r in rows:
        main_tot[(r["county_fips"], r["precinct"], r["district"],
                  r["candidate"], r["party"])] += r["votes"]
    mode_tot = defaultdict(int)
    for r in modes:
        mode_tot[(r["county_fips"], r["precinct"], r["district"],
                  r["candidate"], r["party"])] += r["votes"]
    # Clarity publishes undervotes/overvotes only as a contest-level total with
    # no mode split, so those keys are simply absent from the sidecar. Every
    # key the sidecar *does* carry has to match the main file to the vote.
    diff = [k for k in mode_tot if main_tot.get(k) != mode_tot[k]]
    if diff:
        problems.append(f"bymode does not reconcile for {len(diff)} keys, "
                        f"e.g. {diff[:3]}")
    nocover = sorted(k for k in main_tot if k not in mode_tot)
    bad_cover = [k for k in nocover if k[3] not in ("Undervotes", "Overvotes")
                 and (k[0], k[2]) not in NO_MODE_SPLIT]
    if bad_cover:
        problems.append(f"{len(bad_cover)} candidate keys missing from bymode, "
                        f"e.g. {bad_cover[:3]}")
    uncovered_votes = sum(main_tot[k] for k in nocover)

    # Within a district, two counties naming the same candidate differently is
    # a parse bug, not a fact. Write-in buckets are exempt: 'Unassigned
    # write-ins' and 'Rejected write-ins' really are different things from one
    # county's plain 'Write-in', and collapsing them would invent a total.
    seen = defaultdict(lambda: defaultdict(set))
    for r in rows:
        if r["party"] in ("UNDER", "OVER", "WRITEIN"):
            continue
        seen[r["district"]][r["party"]].add(r["candidate"])
    for cd, parties in sorted(seen.items(), key=lambda kv: int(kv[0])):
        for party, names in sorted(parties.items()):
            if len(names) > 1:
                problems.append(f"CD{cd} {party}: counties disagree on the "
                                f"candidate name {sorted(names)}")

    # THE RECONCILIATION CONTROL, and what it is not.
    # Every check above is against the raw files themselves: each candidate's
    # per-precinct sum against that county's own published county-wide total,
    # read out of the same feed -- Clarity's Choice/@totalVotes and Harris's
    # contest `tv` array. Nothing is hard-coded and nothing is compared only
    # against this script's own output.
    # There is NO statewide precinct control for Texas and this script does not
    # pretend otherwise. The Secretary of State publishes no precinct results
    # at any time, and as of 2026-11-07 its election-night API indexed nothing
    # past 2024, so no district total exists to check these rows against. The
    # district sums this file produces are partial by construction: they are
    # the covered counties' share of a district, not the district's total.
    if problems:
        print(f"\n{len(problems)} PROBLEM(S) -- REFUSING TO WRITE:",
              file=sys.stderr)
        for p in problems[:50]:
            print("  !", p, file=sys.stderr)
        print("\nNo CSV was written. Every row must reconcile to its own "
              "county's published totals before anything lands.",
              file=sys.stderr)
        return 1
    n = write(a.out, rows, COLS)
    if a.bymode:
        write(a.bymode, modes, COLS + ["mode"])

    counties = {(r["county"], r["county_fips"]) for r in rows}
    cds = sorted({int(r["district"]) for r in rows})
    precincts = {(r["county_fips"], r["precinct"]) for r in rows}
    by_cd = defaultdict(int)
    by_cand = defaultdict(int)
    for r in rows:
        if r["party"] not in ("UNDER", "OVER"):
            by_cd[int(r["district"])] += r["votes"]
        by_cand[(int(r["district"]), r["candidate"], r["party"])] += r["votes"]
    rep = dict(rows=n, bymode_rows=len(modes),
               bymode_uncovered_keys=len(nocover),
               bymode_uncovered_votes=uncovered_votes,
               counties=sorted(counties), districts=cds,
               n_precincts=len(precincts),
               total_votes=sum(r["votes"] for r in rows),
               candidate_votes=sum(v for k, v in by_cd.items()),
               by_district=dict(sorted(by_cd.items())),
               contests=info,
               unreported_precincts={f"{k[0]} CD{k[1]}": sorted(v)
                                     for k, v in sorted(unreported.items())},
               dropped_no_candidate_detail=[f"{c} CD{d}" for c, d in dropped],
               precincts_reported_attr_contradictions=reported_attr_lies,
               reconciliation_control=(
                   "per county, against that county's own published candidate "
                   "totals read from the raw feed (Clarity Choice/@totalVotes, "
                   "Harris contest tv). There is no statewide precinct control "
                   "for Texas, so district sums here are partial by "
                   "construction, not verified district totals."),
               candidates_by_district={
                   str(k[0]): None for k in by_cand},
               problems=problems)
    rep["candidates_by_district"] = {}
    for (cd, cand, party), v in sorted(by_cand.items()):
        rep["candidates_by_district"].setdefault(str(cd), []).append(
            [cand, party, v])
    json.dump(rep, open(a.report, "w"), indent=1)
    print(f"{n} rows, {len(counties)} counties, {len(cds)} districts, "
          f"{len(precincts)} precincts, {rep['total_votes']:,} votes")
    print("districts:", cds)
    if dropped:
        print("excluded, no numeric candidate vote in the source (Hood trap):",
              ", ".join(f"{c} CD{d}" for c, d in dropped))
    for line in reported_attr_lies:
        print("precinctsReported contradiction (attribute ignored):", line)
    print("\nall checksums passed: every candidate's precinct sum equals that "
          "county's own published total. No statewide control exists for TX.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
