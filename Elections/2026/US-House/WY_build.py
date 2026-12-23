#!/usr/bin/env python3
"""Build WY_2026_house_precinct.csv -- Wyoming's single at-large US House seat.

TWO SOURCES, EXCEL PREFERRED
----------------------------
    --source excel   the certified "Microsoft Excel spreadsheets of the official
                     election results" from 2026_Wyoming_General_Results.zip,
                     unpacked to _raw/WY/excel/.  One sheet per county, a
                     contest band row and a header row, integers in cells.
    --source pdf     the 23 unofficial county Precinct-by-Precinct PDFs.  19
                     have a text layer; Converse, Laramie, Lincoln and Park are
                     Type3-font PDFs with no /ToUnicode map and are decoded by
                     WY_t3_decode.py.
    --source auto    (default) Excel if _raw/WY/excel/ holds a usable PbP
                     workbook, otherwise PDF with a loud notice.

Numbers should not come from PDFs when an alternative exists.  Wyoming has no
API, no JSON feed, no Clarity/Scytl subsite and no Enhanced Voting deployment,
so on election night the PDFs were the only source there was; the Excel zip is
the alternative and it arrives with certification (State Canvassing Board, due
Tue Nov 10 2026, W.S. 22-16-118).  Until then the PDF path is in use and the
resulting CSV is provisional.  WY_fetch.py probes for the zip on every run.

The Excel reader was written and tested against the real 2024 equivalent,
`2024_Wyoming_General_Results.zip` -> "2024 County General PbP - OFFICIAL.xlsx",
which is already posted at the same path shape; it is not a guess at a layout.

RECONCILIATION -- REFUSES TO WRITE ON FAILURE
---------------------------------------------
Nothing is written until all of these pass:
  1. per county, the precinct rows sum to that county's own printed/sheet Total
     row, for all 7 columns, all 23 counties;
  2. the 23 county totals sum to the published statewide row, read from
     _raw/WY/statewide_control.json (not hard-coded here -- regenerate it with
     `python3 -I WY_statewide_check.py --write-control`);
  3. every county in the FIPS table is present, exactly once, with no duplicate
     precinct label;
  4. no cell is unpublished.  The 2024 official workbook contains one stray "."
     in an Overvotes cell (Sweetwater 25-2), which would make that column
     unverifiable; such a cell is reported and refuses the write rather than
     being read as zero.
  5. on the Excel path, if the PDF inputs are also present, the Excel numbers
     must reproduce the PDF numbers precinct by precinct.  A difference is
     reported in full and nothing is written -- the certified file does not
     silently replace the unofficial one.

Usage:  python3 -I WY_build.py [--source {auto,excel,pdf}] [--out PATH] [--dry-run]
"""

import argparse
import csv
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "WY")
EXCEL_DIR = os.path.join(RAW, "excel")
CONTEST = "United States Representative"
ZIP_URL = ("https://sos.wyo.gov/Elections/Docs/2026/Results/General/"
           "2026_Wyoming_General_Results.zip")
PBP_URL = ("https://sos.wyo.gov/Elections/Docs/2026/Results/General/"
           "2026_{county}_County_General_PbP.pdf")
# retrieval stamp of the unofficial PDF pull; fixed so the PDF path is
# byte-reproducible
PDF_RETRIEVED = "2026-11-07T22:30:00Z"

# verified against the Census 2020 national_county2020.txt file, not inferred
FIPS = {
    "Albany": "56001", "Big Horn": "56003", "Campbell": "56005",
    "Carbon": "56007", "Converse": "56009", "Crook": "56011",
    "Fremont": "56013", "Goshen": "56015", "Hot Springs": "56017",
    "Johnson": "56019", "Laramie": "56021", "Lincoln": "56023",
    "Natrona": "56025", "Niobrara": "56027", "Park": "56029",
    "Platte": "56031", "Sheridan": "56033", "Sublette": "56035",
    "Sweetwater": "56037", "Teton": "56039", "Uinta": "56041",
    "Washakie": "56043", "Weston": "56045",
}
T3_COUNTIES = ("Converse", "Laramie", "Lincoln", "Park")

# the 2026 at-large US House field, in the order every county prints it.
# keyed by the party letter the source puts in parentheses.
CAND_BY_PARTY = {
    "R": ("Gray, Chuck", "REP", ("Chuck", "Gray")),
    "D": ("Kinney, Lisa", "DEM", ("Lisa", "Kinney")),
    "L": ("Johnson, Shawn", "LIB", ("Shawn", "Johnson")),
    "C": ("Haggit, Jeffrey", "CON", ("Jeffrey", "Haggit")),
}
NONCAND = {
    "Write-Ins": ("Write-Ins", "WRITEIN", "NA"),
    "Overvotes": ("Overvotes", "OVER", "NA"),
    "Undervotes": ("Undervotes", "UNDER", "NA"),
}
# (candidate, party, party_raw) for the 7 columns, in source order
COLUMNS = [
    ("Gray, Chuck", "REP", "R"),
    ("Kinney, Lisa", "DEM", "D"),
    ("Johnson, Shawn", "LIB", "L"),
    ("Haggit, Jeffrey", "CON", "C"),
    ("Write-Ins", "WRITEIN", "NA"),
    ("Overvotes", "OVER", "NA"),
    ("Undervotes", "UNDER", "NA"),
]
NCOL = len(COLUMNS)

HDR_FIRST = ["Chuck", "Lisa", "Shawn", "Jeffrey"]
HDR_LAST = ["Gray (R)", "Kinney (D)", "Johnson (L)", "Haggit (C)"]
HDR_NONCAND = ["Write-Ins", "Overvotes", "Undervotes"]
PDF_NUM = re.compile(r"[0-9]{1,3}(,[0-9]{3})*$")
PRECINCT = re.compile(r"[0-9]+-[0-9]+")
SKIP_LABEL = re.compile(r"Precincts Continue|on Next Page|^Page \d+ of \d+$")
OUT_COLS = ["state", "state_fips", "county", "county_fips", "precinct",
            "precinct_id", "district", "office", "candidate", "party",
            "party_raw", "votes", "source_url", "retrieved"]


class Refuse(SystemExit):
    """Raised instead of writing a file that does not reconcile."""


def ws(v):
    return "" if v is None else re.sub(r"\s+", " ", str(v)).strip()


# --------------------------------------------------------------- PDF source
def parse_pdf_text(county, text):
    """Parse the US House table from one county's `pdftotext -layout` output."""
    rows, total, pages = [], None, 0
    for page in text.split("\f"):
        lines = page.split("\n")
        ui = [i for i, l in enumerate(lines) if l.strip() == "UNOFFICIAL RESULTS"]
        if not ui:
            continue
        ui = ui[0]
        title = next((l.strip() for l in lines[ui + 1:] if l.strip()), None)
        if title != CONTEST:
            continue
        pages += 1
        hi = next(i for i, l in enumerate(lines)
                  if i > ui and l.strip().startswith("Precinct"))
        head_lines = lines[ui + 1:hi + 1]
        head = " ".join(head_lines)
        for tok in HDR_FIRST + HDR_LAST + HDR_NONCAND:
            if tok not in head:
                raise Refuse(f"{county}: column header {tok!r} missing")

        # The header is printed on three stacked lines -- first names, then
        # Write-Ins/Overvotes/Undervotes, then "Precinct" + surnames -- so order
        # has to be checked by horizontal offset within each line, not by
        # position in the concatenation.
        def offset(tok):
            for l in head_lines:
                if tok in l:
                    return l.index(tok)
            raise Refuse(f"{county}: column header {tok!r} missing")

        for group in (HDR_LAST, HDR_FIRST, HDR_NONCAND):
            offs = [offset(t) for t in group]
            if offs != sorted(offs):
                raise Refuse(f"{county}: header columns {group} are not printed "
                             f"left to right (offsets {offs})")
        if offset("Haggit (C)") >= offset("Write-Ins"):
            raise Refuse(f"{county}: Write-Ins is not printed to the right of "
                         f"the last candidate column")
        for l in lines[hi + 1:]:
            s = l.strip()
            if not s or SKIP_LABEL.search(s):
                continue
            toks = s.split()
            k = next((j for j, t in enumerate(toks) if PDF_NUM.fullmatch(t)), None)
            if k is None:
                raise Refuse(f"{county}: unparsed line {s!r}")
            label, vals = " ".join(toks[:k]), toks[k:]
            if not all(PDF_NUM.fullmatch(v) for v in vals):
                raise Refuse(f"{county}: non-numeric cell in {s!r}")
            v = [int(x.replace(",", "")) for x in vals]
            if len(v) != NCOL:
                raise Refuse(f"{county}: {len(v)} columns in {s!r}")
            if label == "Total":
                if total is not None:
                    raise Refuse(f"{county}: second Total row")
                total = v
            elif PRECINCT.fullmatch(label):
                rows.append((label, v))
            else:
                raise Refuse(f"{county}: unexpected row label {label!r}")
    if not pages or total is None:
        raise Refuse(f"{county}: no US House table found in the PDF text")
    return rows, total


def read_pdf_counties(verbose=True):
    """{county: (rows, total)} from the 23 county PbP PDFs."""
    t3path = os.path.join(RAW, "t3_decoded.json")
    if not os.path.exists(t3path):
        raise Refuse(f"missing {t3path}\n  regenerate with: python3 -I "
                     f"WY_t3_decode.py _raw/WY/pbp {t3path}")
    t3 = json.load(open(t3path, encoding="utf-8"))
    for c in T3_COUNTIES:
        if c not in t3:
            raise Refuse(f"{t3path} has no entry for {c}")
    out = {}
    for name in sorted(FIPS):
        if name in t3:
            rows = [(lab, list(v)) for lab, v in t3[name]["rows"]]
            total = list(t3[name]["total"])
            how = "type3-decoded"
        else:
            fn = os.path.join(RAW, "txt", name.replace(" ", "_") + ".txt")
            if not os.path.exists(fn):
                raise Refuse(f"missing {fn}\n  regenerate with: pdftotext "
                             f"-layout _raw/WY/pbp/{name.replace(' ', '_')}.pdf {fn}")
            rows, total = parse_pdf_text(name, open(fn, encoding="utf-8").read())
            how = "text-layer"
        out[name] = (rows, total, how)
    if verbose:
        n3 = sum(1 for c in out if out[c][2] == "type3-decoded")
        print(f"  PDF source: {len(out)} counties "
              f"({len(out) - n3} text-layer, {n3} Type3-decoded)")
    return out


# ------------------------------------------------------------- Excel source
def find_excel():
    """The 'County ... PbP' workbook in _raw/WY/excel/, if present."""
    if not os.path.isdir(EXCEL_DIR):
        return None
    cands = [p for p in sorted(glob.glob(os.path.join(EXCEL_DIR, "*.xls*")))
             if "PbP" in os.path.basename(p)
             and "TBC" not in os.path.basename(p).upper()]
    return cands[0] if cands else None


# Excel auto-converted some precinct labels to DATES when the workbook was typed
# ("1-1" -> 2022-01-01).  The 2026 certified workbook has them in Carbon,
# Converse and Crook, each cell carrying a display format of mm\-dd or m\-d.
# The label as the source prints it is the cell rendered in ITS OWN format
# ("01-01" or "1-1"), which is also what the county PDFs print.  Any other date
# format refuses the build rather than guessing.  (Added 2026-11-26.)
DATE_LABEL_FORMATS = {"mm\\-dd": "%02d-%02d", "m\\-d": "%d-%d"}


def excel_label(cell):
    v = cell.value
    if hasattr(v, "year") and hasattr(v, "month"):
        fmt = getattr(cell, "number_format", None)
        if fmt not in DATE_LABEL_FORMATS:
            raise Refuse(f"precinct label stored as a date {v!r} with display "
                         f"format {fmt!r}; only {sorted(DATE_LABEL_FORMATS)} "
                         f"are understood")
        return DATE_LABEL_FORMATS[fmt] % (v.month, v.day)
    return v


def read_excel_sheet(county, ws_obj):
    rows_raw = [[excel_label(r[0])] + [c.value for c in r[1:]] if r else []
                for r in ws_obj.iter_rows()]
    hi = next((i for i, r in enumerate(rows_raw[:15]) if ws(r[0]) == "Precinct"), None)
    if hi is None:
        raise Refuse(f"{county}: no header row with 'Precinct' in column A")
    band, hdr = rows_raw[hi - 1], rows_raw[hi]
    starts = [j for j in range(len(band)) if ws(band[j])]
    if not starts:
        raise Refuse(f"{county}: no contest band labels above the header row")
    k = next((i for i, j in enumerate(starts) if ws(band[j]) == CONTEST), None)
    if k is None:
        raise Refuse(f"{county}: contest {CONTEST!r} not in the band; saw "
                     f"{[ws(band[j]) for j in starts][:10]}")
    c0 = starts[k]
    c1 = starts[k + 1] if k + 1 < len(starts) else len(hdr)
    cols = list(range(c0, c1))
    labels = [ws(hdr[j]) for j in cols]
    if len(labels) != NCOL:
        raise Refuse(f"{county}: US House block has {len(labels)} columns, "
                     f"expected {NCOL}: {labels}")
    # pin the field: party letter and both name tokens must match
    for lab, (cand, party, praw) in zip(labels, COLUMNS):
        if praw == "NA":
            if lab != cand:
                raise Refuse(f"{county}: expected column {cand!r}, got {lab!r}")
            continue
        m = re.fullmatch(r"(.+?)\s*\(([A-Z]+)\)", lab)
        if not m:
            raise Refuse(f"{county}: cannot parse candidate column {lab!r}")
        name, letter = ws(m.group(1)), m.group(2)
        if letter != praw:
            raise Refuse(f"{county}: column {lab!r} has party ({letter}), "
                         f"expected ({praw})")
        want = CAND_BY_PARTY[praw][2]
        if tuple(name.split()) != want:
            raise Refuse(f"{county}: column {lab!r} names {name!r}, expected "
                         f"{' '.join(want)} -- the certified workbook spells a "
                         f"candidate differently; check before trusting it")
    rows, total, unpublished = [], None, []
    for r in rows_raw[hi + 1:]:
        lab = ws(r[0])
        if not lab or SKIP_LABEL.search(lab):
            continue
        vals = []
        for j in cols:
            v = r[j] if j < len(r) else None
            s = ws(v)
            if s == "" or s in (".", "-", "N/A"):
                vals.append(None)
                unpublished.append((lab, labels[cols.index(j)], s or "blank"))
                continue
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            if isinstance(v, str):
                s2 = s.replace(",", "")
                if not re.fullmatch(r"\d+", s2):
                    raise Refuse(f"{county} {lab}: non-numeric cell {v!r}")
                v = int(s2)
            if not isinstance(v, int) or isinstance(v, bool):
                raise Refuse(f"{county} {lab}: cell {v!r} is not an integer")
            vals.append(v)
        if lab.lower() == "total":
            if total is not None:
                raise Refuse(f"{county}: second Total row")
            total = vals
        elif PRECINCT.fullmatch(lab):
            rows.append((lab, vals))
        else:
            raise Refuse(f"{county}: unexpected row label {lab!r}")
    if total is None:
        raise Refuse(f"{county}: no Total row in the sheet")
    return rows, total, unpublished


def read_excel_counties(path, verbose=True):
    try:
        import openpyxl
    except ImportError:
        raise Refuse("openpyxl is needed for the Excel path: pip install openpyxl")
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    sheets = {ws(n): n for n in wb.sheetnames}
    out, unpub = {}, []
    for name in sorted(FIPS):
        if name not in sheets:
            raise Refuse(f"workbook has no sheet for {name!r}; sheets: "
                         f"{sorted(sheets)}")
        rows, total, u = read_excel_sheet(name, wb[sheets[name]])
        unpub += [(name,) + t for t in u]
        out[name] = (rows, total, "excel")
    extra = [s for s in sheets if s not in FIPS]
    if verbose:
        print(f"  Excel source: {os.path.basename(path)} -- "
              f"{len(out)} county sheets" + (f", ignoring {extra}" if extra else ""))
    return out, unpub


# ------------------------------------------------------------- verification
def load_control():
    p = os.path.join(RAW, "statewide_control.json")
    if not os.path.exists(p):
        raise Refuse(f"missing {p}\n  regenerate with: python3 -I "
                     f"WY_statewide_check.py --write-control")
    ctl = json.load(open(p, encoding="utf-8"))
    for key in ("contest", "columns", "votes", "source_url"):
        if key not in ctl:
            raise Refuse(f"{p} has no {key!r}")
    if ctl["contest"] != CONTEST:
        raise Refuse(f"{p} is for {ctl['contest']!r}, not {CONTEST!r}")
    if len(ctl["votes"]) != NCOL:
        raise Refuse(f"{p} has {len(ctl['votes'])} columns, expected {NCOL}")
    if [c for c in ctl["columns"]] != [c[0] for c in COLUMNS]:
        raise Refuse(f"{p} column order {ctl['columns']} != {[c[0] for c in COLUMNS]}")
    return ctl


def load_control_excel():
    """Certified control: 'Statewide Candidates' sheet of the summaries workbook.

    Added 2026-11-26.  Reads the United States Representative block (band row,
    then a header row whose labels must name the same candidates and parties as
    COLUMNS), one row per county and a Total row.  Returns the same shape as
    load_control() plus `county_votes`, so verify() can check every county too.
    """
    import openpyxl
    cands = [p for p in sorted(glob.glob(os.path.join(EXCEL_DIR, "*.xls*")))
             if "Summar" in os.path.basename(p)]
    if len(cands) != 1:
        raise Refuse(f"expected one summaries workbook in {EXCEL_DIR}, got {cands}")
    wb = openpyxl.load_workbook(cands[0], data_only=True, read_only=True)
    if "Statewide Candidates" not in wb.sheetnames:
        raise Refuse(f"{cands[0]}: no 'Statewide Candidates' sheet: {wb.sheetnames}")
    rows = list(wb["Statewide Candidates"].iter_rows(values_only=True))
    bi = next((i for i, r in enumerate(rows[:15])
               if any(ws(c) == CONTEST for c in r)), None)
    if bi is None:
        raise Refuse(f"{cands[0]}: no {CONTEST!r} band")
    band, hdr = rows[bi], rows[bi + 1]
    starts = [j for j in range(len(band)) if ws(band[j])]
    k = next(i for i, j in enumerate(starts) if ws(band[j]) == CONTEST)
    cols = list(range(starts[k], starts[k + 1] if k + 1 < len(starts) else len(hdr)))
    labels = [ws(hdr[j]) for j in cols]
    if len(labels) != NCOL:
        raise Refuse(f"summaries: US House block has {len(labels)} columns: {labels}")
    for lab, (cand, party, praw) in zip(labels, COLUMNS):
        if praw == "NA":
            if lab != cand:
                raise Refuse(f"summaries: expected column {cand!r}, got {lab!r}")
            continue
        m = re.fullmatch(r"(.+?)\s*\(([A-Z]+)\)", lab)
        if not m or m.group(2) != praw or \
                tuple(ws(m.group(1)).split()) != CAND_BY_PARTY[praw][2]:
            raise Refuse(f"summaries: column {lab!r} is not {cand} ({praw})")
    county_votes, total = {}, None
    for r in rows[bi + 2:]:
        lab = ws(r[0])
        if not lab:
            continue
        vals = [r[j] for j in cols]
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
            raise Refuse(f"summaries: {lab} has a non-integer cell {vals}")
        if lab.lower() == "total":
            total = vals
            break
        county_votes[lab] = vals
    if total is None:
        raise Refuse("summaries: no Total row under the US House block")
    if set(county_votes) != set(FIPS):
        raise Refuse(f"summaries: county rows {sorted(county_votes)} != FIPS set")
    if [sum(v[i] for v in county_votes.values()) for i in range(NCOL)] != total:
        raise Refuse("summaries: county rows do not sum to the sheet's own Total")
    return {"contest": CONTEST, "columns": [c[0] for c in COLUMNS], "votes": total,
            "county_votes": county_votes,
            "source_url": ZIP_URL + " -> " + os.path.basename(cands[0])}


def verify(counties, unpublished, ctl):
    """All of it, or nothing gets written."""
    problems = []
    if set(counties) != set(FIPS):
        problems.append(f"county set mismatch: missing {sorted(set(FIPS) - set(counties))}, "
                        f"extra {sorted(set(counties) - set(FIPS))}")
    for county, (rows, total, _) in sorted(counties.items()):
        labs = [l for l, _ in rows]
        dupe = sorted({l for l in labs if labs.count(l) > 1})
        if dupe:
            problems.append(f"{county}: duplicate precinct label(s) {dupe}")
        if any(v is None for v in total):
            problems.append(f"{county}: Total row has an unpublished cell")
            continue
        s = [sum((r[1][i] or 0) for r in rows) for i in range(NCOL)]
        if s != list(total):
            problems.append(f"{county}: precinct rows {s} != printed Total "
                            f"{list(total)}")
    for county, prec, col, mark in unpublished:
        problems.append(f"{county} {prec}: column {col!r} is unpublished "
                        f"({mark!r}) -- that column cannot be reconciled and "
                        f"SCHEMA forbids a blank votes cell")
    for county, want in sorted(ctl.get("county_votes", {}).items()):
        if county in counties and list(counties[county][1]) != list(want):
            problems.append(f"{county}: PbP Total {list(counties[county][1])} != "
                            f"summaries workbook {list(want)}")
    if not problems:
        grand = [sum(counties[c][1][i] for c in counties) for i in range(NCOL)]
        if grand != list(ctl["votes"]):
            problems.append(
                "statewide: county totals " + str(grand) + " != published "
                + str(list(ctl["votes"])) + f"\n    control: {ctl['source_url']}")
    return problems


def cross_check(excel, pdfs):
    """Excel must reproduce the PDF numbers where both exist."""
    diffs = []
    for county in sorted(set(excel) & set(pdfs)):
        e = {l: [v or 0 for v in vals] for l, vals in excel[county][0]}
        p = {l: list(vals) for l, vals in pdfs[county][0]}
        for lab in sorted(set(e) | set(p)):
            if lab not in e:
                diffs.append(f"{county} {lab}: in PDF, absent from Excel")
            elif lab not in p:
                diffs.append(f"{county} {lab}: in Excel, absent from PDF")
            elif e[lab] != p[lab]:
                for i, (a, b) in enumerate(zip(e[lab], p[lab])):
                    if a != b:
                        diffs.append(f"{county} {lab} {COLUMNS[i][0]}: "
                                     f"excel={a} pdf={b}")
    return diffs


# -------------------------------------------------------------------- main
def excel_retrieved():
    best = None
    for m in sorted(glob.glob(os.path.join(RAW, "snapshots", "*", "manifest.json"))):
        try:
            man = json.load(open(m, encoding="utf-8"))
        except Exception:                                     # noqa: BLE001
            continue
        art = man.get("artifacts", {}).get(os.path.basename(ZIP_URL), {})
        if art.get("present"):
            best = man.get("fetched")
    if best and re.fullmatch(r"\d{8}T\d{6}Z", best):
        return (f"{best[0:4]}-{best[4:6]}-{best[6:8]}T"
                f"{best[9:11]}:{best[11:13]}:{best[13:15]}Z")
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", choices=("auto", "excel", "pdf"), default="auto")
    ap.add_argument("--out", default=os.path.join(HERE, "WY_2026_house_precinct.csv"))
    ap.add_argument("--dry-run", action="store_true",
                    help="verify and report, write nothing")
    ap.add_argument("--no-cross-check", action="store_true",
                    help="skip the Excel-vs-PDF comparison (not recommended)")
    args = ap.parse_args()

    xl = find_excel()
    source = args.source
    if source == "auto":
        if xl:
            source = "excel"
            print(f"source: EXCEL (certified) -- {os.path.basename(xl)}")
        else:
            source = "pdf"
            print("=" * 72)
            print("NOTICE: falling back to the PDF path.")
            print("  No certified Excel workbook in _raw/WY/excel/.")
            print(f"  {ZIP_URL}")
            print("  404s until the State Canvassing Board certifies, due "
                  "2026-11-10 (W.S. 22-16-118).")
            print("  Wyoming publishes no API, JSON, Clarity or Enhanced Voting")
            print("  source, so the PDFs are the only election-night source and")
            print("  this CSV is PROVISIONAL. Run `python3 -I WY_fetch.py` to")
            print("  check, then re-run this script to prefer the Excel.")
            print("=" * 72)
    elif source == "excel" and not xl:
        raise Refuse("--source excel but no PbP workbook in _raw/WY/excel/\n"
                     f"  expected the contents of {ZIP_URL}\n"
                     "  run: python3 -I WY_fetch.py")

    unpublished, pdfs = [], None
    if source == "excel":
        counties, unpublished = read_excel_counties(xl)
        retrieved, src_url = excel_retrieved(), ZIP_URL
    else:
        counties = read_pdf_counties()
        retrieved, src_url = PDF_RETRIEVED, None

    # the certified PbP workbook reconciles against the certified summaries
    # workbook; the PDF path against the (unofficial) statewide-summary decode
    ctl = load_control_excel() if source == "excel" else load_control()
    problems = verify(counties, unpublished, ctl)

    if source == "excel" and not args.no_cross_check:
        try:
            pdfs = read_pdf_counties(verbose=False)
        except SystemExit as e:
            print(f"  cross-check skipped: PDF inputs unavailable ({e})")
        if pdfs:
            diffs = cross_check(counties, pdfs)
            if diffs:
                print("\n" + "=" * 72)
                print("EXCEL AND PDF DISAGREE -- nothing written.")
                print("The certified Excel is AUTHORITATIVE over the unofficial")
                print("PDFs; the existing CSV is PDF-derived. Review these, then")
                print("re-run with --no-cross-check to adopt the Excel.")
                print("=" * 72)
                for d in diffs[:60]:
                    print("  " + d)
                if len(diffs) > 60:
                    print(f"  ... {len(diffs) - 60} more")
                problems.append(f"{len(diffs)} Excel/PDF differences")
            else:
                print(f"  cross-check: Excel reproduces the PDF numbers exactly "
                      f"({sum(len(r[0]) for r in pdfs.values())} precincts)")

    if problems:
        print("\nREFUSING TO WRITE -- reconciliation failed:")
        for p in problems:
            print("  ! " + p)
        return 1

    rows_out = []
    for name in sorted(FIPS):
        rows, _, _ = counties[name]
        url = src_url or PBP_URL.format(county=name.replace(" ", "_"))
        for label, vals in rows:
            for (cand, party, praw), votes in zip(COLUMNS, vals):
                rows_out.append(["WY", "56", name, FIPS[name], label, "NA", 1,
                                 "US House", cand, party, praw, int(votes),
                                 url, retrieved])

    grand = [sum(counties[c][1][i] for c in counties) for i in range(NCOL)]
    nprec = sum(len(counties[c][0]) for c in counties)
    print(f"\nsource={source}  counties={len(counties)}  precincts={nprec}  "
          f"rows={len(rows_out)}")
    for (cand, party, _), t in zip(COLUMNS, grand):
        print(f"  {cand:<16} {party:<8} {t:>7,}")
    print(f"  {'ALL COLUMNS':<16} {'':<8} {sum(grand):>7,}")
    print(f"reconciles: 23/23 county Total rows"
          + (", 23/23 county rows of the summaries workbook" if ctl.get("county_votes") else "")
          + f", and the statewide row from {os.path.basename(ctl['source_url'])}")

    if args.dry_run:
        print("--dry-run: nothing written")
        return 0
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(OUT_COLS)
        w.writerows(rows_out)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
