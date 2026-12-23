#!/usr/bin/env python3
"""Precinct results from the counties that post them as a PDF.

Two reports cover every one of these counties, and the file says which it is,
so this script sniffs rather than being told:

    electionware_pdf.py       ES&S "Summary Results Report"
    sovc_pdf.py               Dominion "Statement of Votes Cast", by Geography
    sovc_crosstab_pdf.py      the same report as a rotated cross-tab, which is
                              positional rather than textual, so it is handed
                              the PDF and not the laid-out text
    sovc_crosstab_grouped.py  that cross-tab again, with each precinct broken
                              out by counting group
    dominion_summary_pdf.py   Dominion "Election Summary Report", run once per
                              precinct and posted as one PDF each
    hart_pdf.py               Hart Verity "Precinct Detail Report" and its
                              "Statement of Votes Cast" cross-tab (Columbia);
                              the cross-tab is read from word boxes, so it too
                              is handed the PDF

`pdf_sources.json` is the list, so adding a county is one line there --
provided its PDF really is the precinct report and not the county summary,
which is the usual trap (Columbia, Lycoming, Montgomery and Tioga all post a
county-wide summary under a name that reads like a precinct file; Tioga's
happens to carry the precinct sections after it, the others do not).

Armstrong was the trap in the other direction and is worth the warning: its
page offers `totals.pdf` first, which really is only the county roll-up, and
the 62 per-precinct files are linked below it one municipality at a time.
Reading the file that the page leads with, and concluding from it that the
county publishes nothing below the county line, kept Armstrong out of this
folder for nine days. Read the links, not the headline file.

A PDF has no version counter the way Clarity does, so a run downloads the file
and compares its sha256 with the last one kept. Nothing changed means nothing
new is written. Every file that *is* new is kept gzipped under `snapshots/`,
because counties overwrite in place and the election-night sequence exists
later only if it was saved at the time.

Usage:
    python3 fetch_pdf.py                 # all of them
    python3 fetch_pdf.py Mercer Tioga    # just these
    python3 fetch_pdf.py --rebuild       # re-parse saved snapshots, no network
    python3 fetch_pdf.py --force         # re-download and re-snapshot
    python3 fetch_pdf.py --keep          # also keep the extracted text
"""
import datetime
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

import build
import dominion_summary_pdf
import electionware_pdf
import hart_pdf
import sovc_crosstab_grouped
import sovc_crosstab_pdf
import sovc_pdf

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
SOURCES = os.path.join(HERE, "pdf_sources.json")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")


def parser_for(text):
    """Which report is this? The file says so in its own first line.

    Every parser exposes the same `parse` and `check`, so the rest of this
    script does not care which one it got -- only whether it wants the PDF
    rather than the laid-out text (`WANTS_PDF`, which the cross-tab one sets
    because its report is positional).

    Dominion prints its Statement of Votes Cast two ways and both say so in
    the same words, so they are told apart one level down: the "by Geography"
    layout `sovc_pdf.py` reads declares its columns in a "Choice  Votes  Vote
    %" line, and the rotated cross-tab has no such line because its columns
    are candidates printed sideways.
    """
    # Dominion titles its county-wide summary "Election Summary Report" and
    # Armstrong posts that report filtered to a single precinct, once per
    # precinct. It is recognised by the filter line naming one -- the same
    # title over "All Districts" is the roll-up and is refused, which is what
    # keeps this from accepting the county summary that ES&S counties post
    # under a near-identical name (Venango's "Election Summary Report -
    # w/Write-in Names" has no such line).
    if re.search(r"Election Summary Report", text) \
            and dominion_summary_pdf.precinct_of(text):
        return dominion_summary_pdf
    if re.search(r"Summary Results Report", text):
        return electionware_pdf
    # Hart before Dominion: both title a report "Statement of Votes Cast".
    # Hart's has a "Reg." / "Voters" column header and "Jurisdiction Wide"
    # over its rows, which no Dominion layout prints; its "Precinct Detail
    # Report" title is Hart's alone. The county-wide "Election Detail
    # Report" Columbia usually posts instead is neither, and is refused.
    if hart_pdf.is_hart(text):
        return hart_pdf
    if re.search(r"Statement of Votes Cast", text) \
            or re.search(r"^\s*Choice\s+Votes\s+Vote\s*%", text, re.M):
        if re.search(r"^\s*Choice\s+Votes", text, re.M):
            return sovc_pdf
        # The cross-tab comes in two shapes. Dominion can break each precinct
        # out by counting group, which turns one row into four -- Election
        # Day, Mail-In, Provisional, Total -- indented under the precinct's
        # name. The ungrouped reader takes those four labels for precinct
        # names and returns the whole county four times over, so the two are
        # told apart before either is called. Carbon's file has none of these
        # lines and Jefferson's has 828, which is not a close call.
        if len(re.findall(r"^\s+(?:Election Day|Mail-?In|Provisional)\s+"
                          r"[\d,*]", text, re.M)) > 10:
            return sovc_crosstab_grouped
        return sovc_crosstab_pdf
    return None


def sources():
    """county -> one URL, or a list of them.

    Most counties post a single report covering every precinct. Clinton posts
    one PDF per precinct, so its entry is a list and `one()` reads the lot as
    a single county. The two shapes are otherwise the same to this script.
    """
    with open(SOURCES) as f:
        return json.load(f)["sources"]


def urls_for(entry):
    return [entry] if isinstance(entry, str) else list(entry)


def _curl(url):
    """Last resort: hand the fetch to curl.

    Clinton's host is behind a WAF that rejects `urllib` on the TLS handshake
    rather than on anything in the request -- the identical header set that
    curl gets a 200 with gets a 403 from urllib, header order and all, so
    there is nothing to add to the request to fix it. curl ships with macOS
    and the project already depends on an outside binary for `pdftotext`, so
    this shells out rather than giving the county up. Only reached after
    urllib has failed.
    """
    out = subprocess.run(
        ["curl", "-sSL", "--compressed", "--max-time", "180",
         "-A", UA,
         "-H", "Accept-Language: en-US,en;q=0.9",
         "-H", "Accept-Encoding: gzip, deflate, br",
         "-o", "-", url],
        capture_output=True, timeout=240)
    if out.returncode != 0 or not out.stdout.startswith(b"%PDF"):
        raise OSError(f"curl fallback failed for {url}")
    return out.stdout


def download(url, tries=4):
    """Fetch, retrying once or twice on a transport error.

    Mifflin's host sits behind a load balancer where some nodes serve an
    incomplete certificate chain, so verification fails about half the time
    and succeeds on a retry. (Blair's host is a different problem -- it needs
    an interpreter using the system trust store; see `flaky_tls` in
    pdf_sources.json.) A county missed anyway comes back on the next poll, so
    this gives up quietly rather than making noise.

    `Accept-Language` is sent because a couple of these hosts 403 a request
    without it, and it costs nothing for the rest.
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/pdf,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    })
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            # A 403 here is a WAF decision about the client, not a blip:
            # retrying urllib will fail the same way every time, so go
            # straight to curl instead of sleeping through four attempts.
            if exc.code in (401, 403, 406):
                return _curl(url)
            if attempt == tries:
                return _curl(url)
            time.sleep(2 * attempt)
        except Exception:
            if attempt == tries:
                return _curl(url)          # raises if that fails too
            time.sleep(2 * attempt)


def saved(county):
    paths = sorted(glob.glob(os.path.join(SNAP, f"{county}_*_precincts.pdf.gz")),
                   key=os.path.getmtime)
    return paths[-1] if paths else None


def saved_many(county):
    """The kept files of a multi-file county, in the order they were fetched."""
    d = os.path.join(SNAP, county)
    return sorted(glob.glob(os.path.join(d, "*.pdf.gz")))


def blobs(county, urls, rebuild, force):
    """-> (note, [pdf bytes]) for a county, however many files it posts.

    A one-file county keeps its snapshot where it always has. A county that
    posts one PDF per precinct keeps them in `snapshots/{county}/`, one file
    per URL named by its own digest, so --rebuild can read the set back and a
    county that re-posts a single precinct only writes that one again.
    """
    single = len(urls) == 1
    if rebuild:
        paths = [saved(county)] if single else saved_many(county)
        paths = [q for q in paths if q]
        if not paths:
            print(f"{county:<14} no saved snapshot")
            return None, []
        out = []
        for q in paths:
            with gzip.open(q, "rb") as f:
                out.append(f.read())
        return "saved", out

    out, fresh_any = [], False
    for i, url in enumerate(urls):
        try:
            blob = download(url)
        except Exception as exc:
            print(f"{county:<14} {type(exc).__name__} on download"
                  f"{'' if single else f' ({i + 1} of {len(urls)})'}")
            return None, []
        if not blob.startswith(b"%PDF"):
            print(f"{county:<14} not a PDF ({len(blob):,} bytes) -- url moved?")
            return None, []
        digest = hashlib.sha256(blob).hexdigest()[:12]
        if single:
            path = os.path.join(SNAP, f"{county}_{digest}_precincts.pdf.gz")
        else:
            os.makedirs(os.path.join(SNAP, county), exist_ok=True)
            path = os.path.join(SNAP, county, f"{i:03d}_{digest}.pdf.gz")
        fresh = not os.path.exists(path)
        fresh_any = fresh_any or fresh
        if fresh or force:
            with gzip.open(path, "wb") as f:
                f.write(blob)
        out.append(blob)
    return ("NEW" if fresh_any else "unchanged"), out


def to_text(blob):
    fd, raw = tempfile.mkstemp(suffix=".pdf")      # pdftotext wants a file
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        return electionware_pdf.to_text(raw)
    finally:
        os.unlink(raw)


def when(stamp):
    """An Electionware stamp -> a datetime, for comparing two files.

    Unparseable sorts earliest, so a file whose stamp could not be read never
    beats one whose stamp could.
    """
    for fmt in ("%m/%d/%Y %I:%M%p", "%m/%d/%Y %I:%M %p", "%m/%d/%Y %H:%M"):
        try:
            return datetime.datetime.strptime((stamp or "").strip(), fmt)
        except ValueError:
            pass
    return datetime.datetime.min


def newest_per_precinct(parsed):
    """[(stamp, rows, turnout)] -> the same, with each precinct kept once.

    A county posting one PDF per precinct can leave a stale file in place, or
    link the wrong document under a precinct's name, and both happen. Butler
    does both at once: its "Butler Twp 1" link serves a document whose own
    header says BUTLER CITY 1, left over from election night, while the file
    correctly named Butler City 1 carries that precinct re-counted after the
    computation board. There is no Butler Twp 1 precinct at all -- it was
    split into 1-1 and 1-2 -- so the link is simply wrong, and summing the
    files as posted counts Butler City 1 twice.

    The rule that resolves it without a hand-kept exclusion list: believe each
    file's own header rather than the link that served it, and where two files
    claim the same precinct, keep the one generated later. A county that fixes
    a link, re-posts a precinct, or splits one needs no change here.

    -> (rows, turnout rows, [(precinct, kept stamp, dropped stamp)]).
    """
    # Collect every file's claim on a precinct first and choose afterwards, so
    # the dropped file is reported whichever order the two were read in.
    claims = {}
    for stamp, rows, turn in parsed:
        for precinct in {r["precinct"] for r in rows}:
            claims.setdefault(precinct, []).append((
                stamp,
                [r for r in rows if r["precinct"] == precinct],
                [t for t in turn if t["precinct"] == precinct]))
    rows, turn, dropped = [], [], []
    for precinct, got in sorted(claims.items()):
        got.sort(key=lambda c: when(c[0]))
        stamp, keep_rows, keep_turn = got[-1]
        rows += keep_rows
        turn += keep_turn
        for other, _, _ in got[:-1]:
            dropped.append((precinct, stamp, other))
    return rows, turn, dropped


def one(county, entry, rebuild=False, force=False, keep=False):
    """-> (note, rows, turnout, snapshot, warnings, mismatches, n, parser)."""
    urls = urls_for(entry)
    note, got = blobs(county, urls, rebuild, force)
    if not got:
        return None

    texts = [to_text(b) for b in got]
    if keep:
        with open(os.path.join(SNAP, f"{county}_layout.txt"), "w") as f:
            f.write("\f".join(texts))

    P = parser_for(texts[0])
    if P is None:
        print(f"{county:<14} not a report either parser knows")
        return None

    parsed, warns, bad, checked = [], [], [], 0
    # A positional parser is handed the PDF itself; the others get the text.
    if getattr(P, "WANTS_PDF", False):
        sources_in = []
        tmpdir = tempfile.mkdtemp(prefix=f"{county}_")
        for i, blob in enumerate(got):
            path = os.path.join(tmpdir, f"{i}.pdf")
            with open(path, "wb") as f:
                f.write(blob)
            sources_in.append(path)
    else:
        sources_in, tmpdir = texts, None
    try:
        for src in sources_in:
            r, t, st, w = P.parse(src, county)
            n, b = P.check(r, src)
            parsed.append((st, r, t))
            warns += w
            bad += b
            checked += n
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)

    if len(urls) > 1:
        rows, turn, dropped = newest_per_precinct(parsed)
        for precinct, kept, old_stamp in dropped:
            warns.append(f"{precinct}: two files, kept {kept} over "
                         f"{old_stamp}")
        stamps = sorted({st for st, _, _ in parsed})
        stamp = stamps[-1] if stamps else ""
        if len(stamps) > 1:
            stamp = f"{stamps[0]} .. {stamps[-1]}"
    else:
        rows = [r for _, rs, _ in parsed for r in rs]
        turn = [t for _, _, ts in parsed for t in ts]
        stamp = parsed[0][0] if parsed else ""
    precincts = len({r["precinct"] for r in rows})

    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    flag = "" if not (bad or warns) else f"  !! {len(bad)} off, {len(warns)} warn"
    kind = {electionware_pdf: "ew", sovc_pdf: "sovc",
            sovc_crosstab_pdf: "sovcx",
            sovc_crosstab_grouped: "sovcxg",
            dominion_summary_pdf: "dsum", hart_pdf: "hart"}.get(P, "?")
    many = "" if len(urls) == 1 else f" [{len(texts)} files]"
    print(f"{county:<14} {note:<9} {kind:<5}{precincts:>5} precincts "
          f"{gov:>8,} governor  {checked:>4} totals ok  {stamp}{many}{flag}")
    for w in warns[:3]:
        print("    warn", w)
    for k, a, b in bad[:3]:
        print(f"    mismatch {k}: report {a}, parsed {b}")
    return note, rows, turn, stamp, warns, bad, checked, kind


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rebuild = "--rebuild" in sys.argv
    force = "--force" in sys.argv
    keep = "--keep" in sys.argv
    os.makedirs(SNAP, exist_ok=True)
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)

    src = sources()
    if args:
        want = {a.lower(): a for a in args}
        src = {k: v for k, v in src.items() if k.lower() in want}
        missing = set(want) - {k.lower() for k in src}
        if missing:
            sys.exit(f"not in {os.path.basename(SOURCES)}: "
                     f"{', '.join(sorted(missing))}")

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}

    done = 0
    for county, url in sorted(src.items()):
        got = one(county, url, rebuild, force, keep)
        if not got:
            continue
        note, rows, turn, stamp, warns, bad, checked, kind = got
        if not rows:
            continue
        # One file per county, so running this for a single county cannot drop
        # the others out of the merge.
        build.write_csv(os.path.join(build.LONG, f"pdf_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"pdf_{county}.csv"),
                            build.TURN_COLS, turn)
        state[county] = {
            "source": url, "parser": kind, "snapshot": stamp,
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
