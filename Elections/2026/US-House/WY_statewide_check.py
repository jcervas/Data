#!/usr/bin/env python3
"""Decode the Wyoming SoS statewide summary PDF and record the published
United States Representative row as the reconciliation control.

    _raw/WY/2026_General_Statewide_Candidates_Summary.pdf
        -> _raw/WY/statewide_control.json      (read by WY_build.py)

WHY THIS IS NOT A PLAIN READ
----------------------------
The statewide summary has the same Type3 / no-/ToUnicode problem as four of the
county PDFs, and unlike them it carries no digit-bearing text anchor of its own
(no "Page N of M" footer in the right font), so its glyph->digit map cannot be
solved from the file alone.  It is solved instead by fitting its 23 county rows
to the 23 county totals already measured from the county PbP PDFs.

That makes the two halves of this script do different jobs:

  * the 23 county rows are a CONSISTENCY CHECK -- 512 digit characters must fit
    one 11-glyph permutation with no conflict, which they cannot do if any
    county total is wrong;
  * the Total row is never used in the fit, so decoding it with that same map
    and finding it equal to the sum of the counties is a genuine confirmation.

It is therefore not an independent read of the statewide number, and
statewide_control.json says so in its `independent` field.  Once the certified
Excel zip lands, the summaries workbook inside it supersedes this entirely.

Usage:  python3 -I WY_statewide_check.py [--write-control]
"""

import argparse
import collections
import json
import os
import sys
from datetime import datetime, timezone

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from WY_t3_decode import font_info, page_glyphs      # noqa: E402
from WY_build import read_pdf_counties, COLUMNS, CONTEST, FIPS, RAW  # noqa: E402
from pypdf import PdfReader                          # noqa: E402

PDF_NAME = "2026_General_Statewide_Candidates_Summary.pdf"
PDF = os.path.join(RAW, PDF_NAME)
URL = ("https://sos.wyo.gov/Elections/Docs/2026/Results/General/" + PDF_NAME)
CONTROL = os.path.join(RAW, "statewide_control.json")
ORDER = sorted(FIPS)                        # alphabetical == the PDF's row order
NCOL = len(COLUMNS)
BAND_LEN = len(CONTEST)                     # 28 glyphs identifies the US House page


def lines_of(glyphs):
    """Group glyphs into printed lines.  The pages are rotated, so a line is a
    run of glyphs sharing an x and ordered by y."""
    g = []
    for t in sorted(glyphs, key=lambda t: t[0]):
        if g and t[0] - g[-1][0][0] <= 0.6:
            g[-1].append(t)
        else:
            g.append([t])
    return [sorted(q, key=lambda t: t[1]) for q in g]


def split_cells(line, thr=10.0):
    out, cur = [], [line[0]]
    for i in range(1, len(line)):
        if line[i][1] - line[i - 1][1] > thr:
            out.append(cur)
            cur = [line[i]]
        else:
            cur.append(line[i])
    out.append(cur)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write-control", action="store_true",
                    help=f"write {os.path.basename(CONTROL)}")
    args = ap.parse_args()

    if not os.path.exists(PDF):
        raise SystemExit(f"missing {PDF}\n  run: python3 -I WY_fetch.py")

    # county x column totals, measured from the county PbP PDFs themselves
    counties = read_pdf_counties(verbose=False)
    tot = {c: list(counties[c][1]) for c in ORDER}

    reader = PdfReader(PDF)
    fi = font_info(reader)
    pages = [lines_of(page_glyphs(p, fi)) for p in reader.pages]
    house = [i for i, L in enumerate(pages) if len(L) > 34 and len(L[3]) == BAND_LEN]
    if len(house) != 1:
        raise SystemExit(f"expected exactly one page whose contest line is "
                         f"{BAND_LEN} glyphs ({CONTEST!r}); got pages {house}")
    L = pages[house[0]]

    # fit the glyph->digit map on the 23 county rows
    m, nchar = {}, 0
    for line, county in zip(L[9:9 + len(ORDER)], ORDER):
        gl = [t[4] for t in line]
        nums = [f"{v:,}" for v in tot[county]]
        namelen = len(gl) - sum(len(s) for s in nums)
        if namelen not in (len(county), len(county.replace(" ", ""))):
            raise SystemExit(f"{county}: row has {len(gl)} glyphs, which leaves "
                             f"{namelen} for the name -- its totals do not fit")
        pos = namelen
        for s in nums:
            for ch in s:
                if m.get(gl[pos], ch) != ch:
                    raise SystemExit(
                        f"glyph conflict at {county}: {m[gl[pos]]!r} vs {ch!r} "
                        f"-- a county total disagrees with the statewide summary")
                m[gl[pos]] = ch
                pos += 1
                nchar += 1
        if pos != len(gl):
            raise SystemExit(f"{county}: {len(gl) - pos} glyphs left over")
    if not set(m.values()) <= set("0123456789,"):
        raise SystemExit(f"fit produced non-digits: {sorted(set(m.values()))}")
    print(f"fitted {len(m)} glyphs over {len(ORDER)} county rows "
          f"({nchar} digit characters), no conflict")

    # the Total row was never part of the fit
    total_line = L[9 + len(ORDER) + 1]
    cells = split_cells(total_line)
    if len(cells) != NCOL:
        raise SystemExit(f"Total row split into {len(cells)} cells, expected {NCOL}")
    missing = [t[4] for c in cells for t in c if t[4] not in m]
    if missing:
        raise SystemExit(f"{len(missing)} glyph(s) in the Total row were not in "
                         f"the fitted map -- cannot decode it")
    pub = [int("".join(m[t[4]] for t in c).replace(",", "")) for c in cells]
    mine = [sum(tot[c][i] for c in ORDER) for i in range(NCOL)]

    names = [c[0] for c in COLUMNS]
    print(f"{'column':<18}{'statewide summary':>20}{'sum of 23 counties':>22}")
    for n, a, b in zip(names, pub, mine):
        print(f"{n:<18}{a:>20,}{b:>22,}{'' if a == b else '   <-- DIFFERS'}")
    ok = pub == mine
    print("RECONCILES EXACTLY" if ok else "*** DOES NOT RECONCILE ***")
    if not ok:
        return 1

    payload = {
        "contest": CONTEST,
        "columns": names,
        "votes": pub,
        "source_name": "Wyoming SoS 2026 General Statewide Candidates Summary",
        "source_file": PDF_NAME,
        "source_url": URL,
        "official": False,
        "independent": False,
        "derivation": (
            "The PDF uses Type3 fonts with no /ToUnicode map and has no "
            "digit-bearing text anchor of its own, so the glyph->digit map was "
            "fitted by matching its 23 county rows to the 23 county totals "
            f"measured from the county PbP PDFs ({nchar} digit characters, one "
            "consistent 11-glyph permutation, no conflict). The Total row "
            "recorded in `votes` was decoded with that map and was NOT part of "
            "the fit, so it confirms the county figures rather than merely "
            "restating them. It is a consistency control, not an independent "
            "read; superseded by the summaries workbook in "
            "2026_Wyoming_General_Results.zip once certified."),
        "recorded": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if args.write_control:
        if os.path.exists(CONTROL):
            old = json.load(open(CONTROL, encoding="utf-8"))
            if old.get("votes") != pub:
                print(f"\nNOTE: {os.path.basename(CONTROL)} held "
                      f"{old.get('votes')}, now {pub} -- overwriting")
        with open(CONTROL, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=1)
        print(f"wrote {CONTROL}")
    elif not os.path.exists(CONTROL):
        print(f"\n{os.path.basename(CONTROL)} does not exist; "
              f"re-run with --write-control")
    else:
        old = json.load(open(CONTROL, encoding="utf-8"))
        same = old.get("votes") == pub
        print(f"{os.path.basename(CONTROL)}: "
              f"{'matches' if same else 'DIFFERS from'} this decode")
        if not same:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
