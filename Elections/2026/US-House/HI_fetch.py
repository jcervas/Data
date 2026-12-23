#!/usr/bin/env python3
"""Re-pull Hawaii's statewide precinct results into _raw/HI/.

The Hawaii Office of Elections publishes static files per election under
`/wp-content/results/<Year>%20<Election>/`. There is no API, no SPA and no
data layer to reverse-engineer -- the machine-readable feed is linked straight
off the nav page at https://elections.hawaii.gov/election-results/.

Files pulled, in preference order (SCHEMA.md "machine-readable only"):

  media.txt    TAB-delimited statewide PRECINCT detail, every contest.
               THE primary source. 16 columns, 3 header lines.
  summary.txt  TAB-delimited statewide contest totals. Carries the published
               control figures (candidate totals AND Mail/In-Person Blank and
               Over vote columns) that HI_build.py reconciles against.
  precinct.pdf 806-page statewide precinct detail. Fetched because it is the
               ONLY source for PER-PRECINCT blank (under) and over votes --
               media.txt has no such column (Candidate_Type is 'C' on all
               25,766 rows). A PDF is last resort per SCHEMA.md; it is used
               here only for the two columns the structured files omit.
  coh/com/cok/cch.pdf  The four county summary reports (Hawaii, Maui, Kauai,
               City & County of Honolulu). HI_build.py parses these to ASSERT
               its precinct-to-county mapping; see that script.

Snapshots, not overwrites: every changed pull is also copied to
_raw/HI/snapshots/<stem>.<UTC stamp><ext> and recorded in
_raw/HI/HI_fetch_manifest.json, so the certified pull can be diffed against
this election-night one.

DIFF ON CONTENT, NOT ON THE HEADER. On 2026-11-07 media.txt's Last-Modified
advanced to 22:09:30 GMT while the bytes were byte-identical to the 22:04Z
copy (md5 c14cb4e27ef259bd138a318905ed6340). The header moves on its own; the
md5 is the only honest change signal.

Run:  python3 -I HI_fetch.py                 # defaults to "2026 General"
      python3 -I HI_fetch.py "2026 General"
      python3 -I HI_fetch.py "2028 General"  # next cycle, same path shape
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "HI")
SNAP = os.path.join(RAW, "snapshots")
MANIFEST = os.path.join(RAW, "HI_fetch_manifest.json")

HOST = "https://elections.hawaii.gov"
INDEX = f"{HOST}/election-results/"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": INDEX,
}

# Downloaded every run. (name, required-by-the-build, expected content type)
WANT = [
    ("media.txt", True, "text/plain"),
    ("summary.txt", True, "text/plain"),
    ("precinct.pdf", True, "application/pdf"),
    ("coh.pdf", True, "application/pdf"),
    ("com.pdf", True, "application/pdf"),
    ("cok.pdf", True, "application/pdf"),
    ("cch.pdf", True, "application/pdf"),
    ("histatewide.pdf", False, "application/pdf"),
]

# Baselines from the 2026 general election-night pull (REPORT 4, printed
# 11/04/2026 21:44:42 HST). Reported, never enforced: the certified republish
# may legitimately differ. A WILD swing is what you are looking for.
BASE_ROWS = 25766
BASE_COLS = 16
BASE_HEADER_LINES = 3


def results_dir(election):
    """'2026 General' -> the /wp-content/results/<Year>%20<Election>/ base.

    Derived, not hard-coded: the directory is literally the election label,
    percent-encoded. Verified for 2026 General; the same shape serves prior
    cycles (/wp-content/results/2024%20General/media.txt).
    """
    label = " ".join(election.split())
    if not re.fullmatch(r"\d{4} \w+( \w+)*", label):
        sys.exit(f"election label {election!r} is not '<Year> <Election>'")
    return f"{HOST}/wp-content/results/{urllib.parse.quote(label)}/"


class CI(dict):
    """Case-insensitive header lookup. The host is inconsistent about header
    case between HTTP/1.1 and HTTP/2 and a plain dict() of the message loses
    HTTPMessage's case-insensitivity -- which silently reported
    Last-Modified: None for media.txt on the first run of this script.
    """

    def get(self, key, default=None):
        low = key.lower()
        for k, v in self.items():
            if k.lower() == low:
                return v
        return default


def get(url, method="GET"):
    """Serial, plain stdlib, >= 1 s between requests. Returns (status, headers, body)."""
    time.sleep(1.0)
    req = urllib.request.Request(url, headers=HEADERS, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, CI(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, CI(e.headers or {}), e.read() or b""


def check_media(body):
    """Content check, not a status check. Returns (ok, detail dict).

    An empty-but-well-formed response is a FAILURE: CivicPlus-style hosts and
    CDNs happily return 200 + a valid-looking header block with no rows.
    """
    text = body.decode("utf-8-sig", errors="replace")
    lines = text.split("\n")
    head = [ln for ln in lines[:BASE_HEADER_LINES]]
    detail = {
        "first_bytes": body[:40].decode("utf-8", errors="replace"),
        "header_lines": head[:BASE_HEADER_LINES],
    }
    if not head or not head[0].startswith(("Column1", "#")):
        return False, dict(detail, why="first line is not a header line")
    if "Precinct_Name" not in text[:600]:
        return False, dict(detail, why="no Precinct_Name header -- not the precinct feed")
    import csv as _csv
    rows = [r for r in _csv.reader(lines, delimiter="\t")
            if r and not r[0].startswith(("Column1", "#")) and any(c.strip() for c in r)]
    ncols = sorted({len(r) for r in rows})
    detail["data_rows"] = len(rows)
    detail["col_counts"] = ncols
    detail["baseline_rows"] = BASE_ROWS
    if not rows:
        return False, dict(detail, why="well-formed header but ZERO data rows")
    if len(rows) < 1000:
        return False, dict(detail, why=f"only {len(rows)} data rows -- truncated")
    if ncols != [BASE_COLS]:
        return False, dict(detail, why=f"column counts {ncols}, expected [{BASE_COLS}]")
    house = [r for r in rows if "U.S. Representative" in r[7]]
    detail["us_house_rows"] = len(house)
    if not house:
        return False, dict(detail, why="no 'U.S. Representative' rows present")
    return True, detail


def check_summary(body):
    text = body.decode("utf-8-sig", errors="replace")
    detail = {"first_bytes": body[:40].decode("utf-8", errors="replace")}
    if "Contest Title" not in text[:600]:
        return False, dict(detail, why="no 'Contest Title' header")
    if "U.S. Representative, Dist I" not in text:
        return False, dict(detail, why="no US House contest in summary")
    if "Mail Blank Votes" not in text[:600]:
        return False, dict(detail, why="no blank/over control columns")
    return True, detail


def check_pdf(body):
    if not body.startswith(b"%PDF-"):
        return False, {"why": "not a PDF (check Content-Type, not status)",
                       "first_bytes": body[:16].decode("latin-1")}
    if len(body) < 4096:
        return False, {"why": f"PDF is only {len(body)} bytes"}
    return True, {"bytes": len(body)}


def archive_dir(election):
    """The permanent archive, which is NOT the live results directory.

    Certified results do not stay under elections.hawaii.gov/wp-content; they
    land at files.hawaii.gov/elections/files/results/<Year>/<Election>/ and
    that archive carries the STRUCTURED files too, not only the Statement of
    Vote -- 2024/General/ serves hi_sov.pdf (15.8 MB), media.txt (3.9 MB) and
    summary.txt. So the certified re-pull has two candidate homes and should
    prefer whichever structured file is newer, never the PDF.
    """
    year, _, rest = election.partition(" ")
    return (f"https://files.hawaii.gov/elections/files/results/"
            f"{year}/{rest.strip().title()}/")


def certification_probe(base, election):
    """Report, every run, whether anything certified has appeared yet.

    As of 2026-11-07 the nav page links sov.pdf out of
    /wp-content/results/Placeholders/, i.e. the real Statement of Vote has
    NOT been posted. The file name varies by cycle -- hi_sov.pdf in 2020,
    2024 and the 2026 primary, sov.pdf in 2016 and 2022 -- so probe both, in
    both locations.
    """
    arch = archive_dir(election)
    out = {"archive_dir": arch, "probes": [], "linked_on_nav_page": None}
    targets = [base + "sov.pdf", base + "hi_sov.pdf",
               arch + "hi_sov.pdf", arch + "sov.pdf",
               arch + "media.txt", arch + "summary.txt"]
    for url in targets:                                    # serial
        st, hd, body = get(url)
        out["probes"].append({
            "url": url, "status": st,
            "content_type": (hd.get("Content-Type") or "").split(";")[0],
            "last_modified": hd.get("Last-Modified"),
            "bytes": len(body),
            "looks_real": st == 200 and (body.startswith(b"%PDF-")
                                         or b"Contest" in body[:600]
                                         or b"Precinct_Name" in body[:600]),
        })
    st, hd, body = get(INDEX)
    if st == 200:
        html = body.decode("utf-8", errors="replace")
        hits = sorted({m for m in re.findall(r'href="([^"]*sov[^"]*\.pdf)"',
                                             html, re.I)})
        out["linked_on_nav_page"] = [h for h in hits if election.split()[0] in h
                                     or "Placeholder" in h]
        out["placeholder_still_linked"] = any("Placeholder" in h for h in hits)
    else:
        out["linked_on_nav_page"] = f"nav page returned {st}"
    return out


def main():
    election = sys.argv[1] if len(sys.argv) > 1 else "2026 General"
    base = results_dir(election)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(SNAP, exist_ok=True)

    prior = {}
    if os.path.exists(MANIFEST):
        try:
            hist = json.load(open(MANIFEST))
            for pull in hist.get("pulls", []):
                for f in pull.get("files", []):
                    if f.get("md5"):
                        prior[f["name"]] = f["md5"]
        except Exception as e:
            print(f"! could not read prior manifest ({e}); treating all as new")

    record = {"retrieved": iso, "election": election, "base_url": base, "files": []}
    failures = []

    print(f"HI fetch  election={election!r}")
    print(f"          base={base}\n")

    for name, required, want_ct in WANT:                 # serial, one at a time
        url = base + name
        st, hd, body = get(url)
        ct = (hd.get("Content-Type") or "").split(";")[0].strip()
        md5 = hashlib.md5(body).hexdigest()
        ent = {
            "name": name, "url": url, "status": st, "content_type": ct,
            "last_modified": hd.get("Last-Modified"), "bytes": len(body),
            "md5": md5, "required": required,
        }
        if st != 200:
            ent["ok"] = False
            ent["why"] = f"HTTP {st}"
        elif ct != want_ct:
            # Check Content-Type, not status: parked/placeholder paths serve
            # 200 + text/html for a document id holding nothing.
            ent["ok"] = False
            ent["why"] = f"Content-Type {ct!r}, expected {want_ct!r}"
        else:
            if name == "media.txt":
                ok, detail = check_media(body)
            elif name == "summary.txt":
                ok, detail = check_summary(body)
            else:
                ok, detail = check_pdf(body)
            ent["ok"] = ok
            ent.update(detail)

        if ent["ok"]:
            dest = os.path.join(RAW, name)
            tmp = dest + ".part"
            with open(tmp, "wb") as fh:
                fh.write(body)
            os.replace(tmp, dest)
            # Diff on CONTENT. Last-Modified moves while bytes do not.
            was = prior.get(name)
            if was is None:
                ent["change"] = "new"
            elif was == md5:
                ent["change"] = "unchanged"
            else:
                ent["change"] = f"CHANGED (was {was})"
            if ent["change"] != "unchanged":
                stem, ext = os.path.splitext(name)
                shutil.copy2(dest, os.path.join(SNAP, f"{stem}.{stamp}{ext}"))
                ent["snapshot"] = f"snapshots/{stem}.{stamp}{ext}"
        else:
            if required:
                failures.append(f"{name}: {ent.get('why')}")

        record["files"].append(ent)
        mark = "ok " if ent["ok"] else "FAIL"
        extra = ent.get("change", ent.get("why", ""))
        rows = f" rows={ent['data_rows']}" if "data_rows" in ent else ""
        print(f"  [{mark}] {name:<16} {st} {ct:<24} {ent['bytes']:>9,}B "
              f"md5={md5[:8]} lm={ent.get('last_modified')}{rows}  {extra}")
        if "why" in ent:
            print(f"         why: {ent['why']}")

    if any(f["name"] == "media.txt" and f["ok"] for f in record["files"]):
        m = next(f for f in record["files"] if f["name"] == "media.txt")
        if m.get("data_rows") != BASE_ROWS:
            print(f"\n  note: media.txt has {m['data_rows']:,} contest-choice rows; "
                  f"the 2026 election-night baseline was {BASE_ROWS:,}. Not an "
                  f"error -- a certified republish may differ. Check the diff.")

    print("\n  certification probe (Statement of Vote + permanent archive):")
    sov = certification_probe(base, election)
    record["certification_probe"] = sov
    for p in sov["probes"]:
        tail = p["url"].split("/results/", 1)[-1]
        print(f"    [{'REAL' if p['looks_real'] else '-   '}] {tail:<34} "
              f"{p['status']} {p['content_type']:<18} {p['bytes']:>10,}B "
              f"lm={p['last_modified']}")
    print(f"    sov links on nav page: {sov['linked_on_nav_page']}")
    if sov.get("placeholder_still_linked"):
        print("    -> still the /Placeholders/ copy: NOT YET CERTIFIED.")
    if any(p["looks_real"] for p in sov["probes"]):
        print("    -> something certified has appeared. PREFER the archive's "
              "media.txt/summary.txt over the Statement of Vote PDF, re-run "
              "HI_build.py against it, then update _status/HI.json "
              "(official: true).")

    hist = {"pulls": []}
    if os.path.exists(MANIFEST):
        try:
            hist = json.load(open(MANIFEST))
        except Exception:
            hist = {"pulls": []}
    hist.setdefault("pulls", []).append(record)
    with open(MANIFEST, "w", encoding="utf-8") as fh:
        json.dump(hist, fh, indent=2)
    print(f"\n  manifest: {MANIFEST} ({len(hist['pulls'])} pull(s) recorded)")

    if failures:
        sys.exit("FETCH FAILED:\n  " + "\n  ".join(failures))
    print(f"\n  all required files present in {RAW}")
    print("  next: python3 -I HI_build.py _raw/HI HI_2026_house_precinct.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
