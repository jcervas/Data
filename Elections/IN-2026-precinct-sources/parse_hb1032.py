#!/usr/bin/env python3
"""The map Indiana did not adopt, read out of the bill that would have adopted it.

HB 1032 of the 2025 special session would have redrawn Indiana's congressional
districts for 2026. The House passed it; the Senate voted it down 31-19 on
December 11, 2025. There is no shapefile for it -- the Legislative Services
Agency published PDF maps and the bill text, and nothing in GIS form. But the
bill text is better than a shapefile, because the bill IS the map: SECTION 7
adds IC 3-3-7, which defines each of the nine districts as an exact set of
census geography.

Each district is given as up to four nested lists per county:

    COUNTIES:                     whole counties
    <X> County TOWNSHIPS:         whole townships of a split county
    <X> County PRECINCTS:         whole precincts of a split township
    <X> County CENSUS BLOCKS:     individual 2020 census blocks

The levels are exclusive and ordered by specificity, which is how a legal
description avoids ambiguity: a county named whole appears nowhere else, and a
block named individually overrides the precinct it sits in. `build_hb1032_blocks.py`
relies on that ordering.

Only seven counties are split: Delaware, Elkhart, Greene, LaPorte, Marion,
Porter, Tippecanoe.

The bill text is a PDF, and the PDF wraps list items mid-item --
"PRECINCT 53" arrives as "PRECINCT" then "53" -- so every list is joined into
one buffer before it is split on commas. Page numbers and the running footer
are dropped.

Which printing to read: the House-passed version (HB1032.02.COMH) and the
Senate committee print (HB1032.03.COMS, styled EH 1032) carry a byte-identical
Chapter 7, so the map the Senate rejected is the map the House passed. This
script reads either and says which.

iga.in.gov serves its bill PDFs through a client-side route, so the direct URL
returns the app shell rather than a document; the billtexts mirror serves the
same files. --fetch uses it.

Output: hb1032_plan.json
  {"source": ..., "districts": {"01": {"counties": [...],
                                       "townships": [["LAPORTE", "CASS"], ...],
                                       "precincts": [["PORTER", "CENTER 18"], ...],
                                       "blocks": ["181270506053001", ...]}, ...}}
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "hb1032_plan.json"

MIRROR = ("https://billtexts.s3.amazonaws.com/_data/in/"
          "https-iga-in-gov-pdf-documents-124-2026-house-bills-HB1032-"
          "{}-pdf.pdf")
PRINTINGS = {"intr": "HB1032-01-INTR",      # December 1, as filed
             "comh": "HB1032-02-COMH",      # December 2, as the House passed it
             "coms": "HB1032-03-COMS"}      # December 9, EH 1032, Senate print

ORDINALS = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh",
            "Eighth", "Ninth"]

SEC = re.compile(r"^Sec\. (\d+)\. The (\w+) Congressional District consists")
LABEL = re.compile(r"^(?:(.+?) County )?"
                   r"(COUNTIES|TOWNSHIPS|PRECINCTS|CENSUS BLOCKS):$")
# The running footer and the page number. The page-number rule is
# deliberately capped at three digits: a list item that lands alone on a
# line -- which the last block of every list does -- is a bare 15-digit
# GEOID, and a looser rule silently eats it.
FOOTER = re.compile(r"LS 6390/DI 144|^\s*\d{1,3}\s*$|^\s*$")
BLOCK = re.compile(r"^18\d{13}$")


def plain(txt):
    """The bill text with line numbers, footers and page numbers removed."""
    out = []
    for line in txt.splitlines():
        line = re.sub(r"^ *\d+ +", "", line).rstrip()
        if FOOTER.search(line):
            continue
        out.append(re.sub(r"\s+", " ", line).strip())
    return out


def chapter7(lines):
    """Just the new chapter, from its heading to the next SECTION."""
    start = next(i for i, l in enumerate(lines)
                 if l.startswith("Chapter 7. Congressional Districts"))
    end = next(i for i, l in enumerate(lines[start:], start)
               if l.startswith("SECTION 8."))
    return lines[start:end]


def parse(lines):
    """Chapter 7's lines -> {district: {counties, townships, precincts, blocks}}.

    A list runs from its label to the next label or section heading, so the
    body is gathered first and only then split -- that is what makes the
    mid-item line wrapping harmless.
    """
    districts, cur, pending = {}, None, None

    def flush():
        if not pending:
            return
        county, kind, body = pending
        items = [x.strip() for x in " ".join(body).split(",") if x.strip()]
        d = districts[cur]
        if kind == "COUNTIES":
            for it in items:
                name = re.sub(r"\s+County$", "", it).upper()
                d["counties"].append(name)
        elif kind == "TOWNSHIPS":
            for it in items:
                d["townships"].append([county, re.sub(r"\s+Township$", "",
                                                      it).upper()])
        elif kind == "PRECINCTS":
            for it in items:
                d["precincts"].append([county, it.upper()])
        else:
            for it in items:
                if not BLOCK.match(it):
                    sys.exit(f"district {cur}: not a block GEOID: {it!r}")
                d["blocks"].append(it)

    for line in lines:
        m = SEC.match(line)
        if m:
            flush()
            pending = None
            n, word = m.groups()
            if ORDINALS[int(n) - 1] != word:
                sys.exit(f"Sec. {n} says {word}, expected {ORDINALS[int(n)-1]}")
            cur = f"{int(n):02d}"
            districts[cur] = {"counties": [], "townships": [], "precincts": [],
                              "blocks": []}
            continue
        m = LABEL.match(line)
        if m:
            flush()
            county, kind = m.groups()
            if (kind == "COUNTIES") != (county is None):
                sys.exit(f"unexpected label: {line!r}")
            pending = (county.upper() if county else None, kind, [])
            continue
        if pending is not None and cur is not None:
            pending[2].append(line)
    flush()
    return districts


def check(districts):
    """What the bill itself guarantees, verified rather than assumed."""
    if sorted(districts) != [f"{i:02d}" for i in range(1, 10)]:
        sys.exit(f"expected nine districts, got {sorted(districts)}")
    for level in ("counties", "blocks"):
        seen = {}
        for cd, d in districts.items():
            for it in d[level]:
                if it in seen:
                    sys.exit(f"{level[:-1]} {it} in both CD-{seen[it]} "
                             f"and CD-{cd}")
                seen[it] = cd
    for level in ("townships", "precincts"):
        seen = {}
        for cd, d in districts.items():
            for county, it in d[level]:
                key = (county, it)
                if key in seen:
                    sys.exit(f"{level[:-1]} {key} in both CD-{seen[key]} "
                             f"and CD-{cd}")
                seen[key] = cd
    whole = {c for d in districts.values() for c in d["counties"]}
    split = {c for d in districts.values()
             for lvl in ("townships", "precincts")
             for c, _ in d[lvl]}
    overlap = whole & split
    if overlap:
        sys.exit(f"counties named both whole and split: {sorted(overlap)}")
    return whole, split


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", help="a bill printing already on disk")
    ap.add_argument("--fetch", choices=sorted(PRINTINGS), default="coms",
                    help="printing to download instead (default coms)")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    if a.pdf:
        pdf = pathlib.Path(a.pdf)
        source = str(pdf)
    else:
        pdf = pathlib.Path(a.out).with_name(f"hb1032.{a.fetch}.pdf")
        source = MIRROR.format(PRINTINGS[a.fetch])
        if not pdf.exists():
            print(f"fetching {source}", flush=True)
            subprocess.run(["curl", "-sS", "-f", "-o", str(pdf), source],
                           check=True)
    txt = subprocess.run(["pdftotext", "-layout", str(pdf), "-"],
                         capture_output=True, text=True, check=True).stdout
    lines = plain(txt)
    districts = parse(chapter7(lines))
    whole, split = check(districts)

    print(f"source: {source}")
    print(f"whole counties named: {len(whole)}")
    print(f"split counties      : {len(split)} {sorted(split)}")
    print(f"{'CD':>4} {'counties':>9} {'townships':>10} {'precincts':>10} "
          f"{'blocks':>8}")
    for cd in sorted(districts):
        d = districts[cd]
        print(f"{cd:>4} {len(d['counties']):>9} {len(d['townships']):>10} "
              f"{len(d['precincts']):>10} {len(d['blocks']):>8}")
    tot = {k: sum(len(d[k]) for d in districts.values())
           for k in ("counties", "townships", "precincts", "blocks")}
    print(f"{'all':>4} {tot['counties']:>9} {tot['townships']:>10} "
          f"{tot['precincts']:>10} {tot['blocks']:>8}")
    if tot["counties"] + len(split) != 92:
        sys.exit(f"counties named {tot['counties']} + split {len(split)} "
                 f"!= 92")
    print("every Indiana county accounted for exactly once")

    pathlib.Path(a.out).write_text(json.dumps(
        {"source": source, "districts": districts}, indent=1) + "\n")
    print(f"\nwrote {a.out}")


if __name__ == "__main__":
    main()
