#!/usr/bin/env python3
"""Re-pull North Carolina's precinct-level US House sources into _raw/NC/.

Run:  python3 -I NC_fetch.py [YYYY-MM-DD]        # default 2026-11-03

Four sources, fetched SERIALLY (see "Why serial" below), into a new timestamped
snapshot directory _raw/NC/pull_<UTC stamp>/ so that the county-canvass
(2026-11-13) and state-canvass (2026-11-24) pulls can be diffed against what we
already have rather than overwriting it:

  results_pct_<YYYYMMDD>.zip   NCSBE election-night precinct file. One zip for
  + .txt                       the whole state, TSV, 15 columns. The numbers.
  enr_results_0.txt            NCSBE ENR data layer, statewide contest-level
                               JSON. The PUBLISHED DISTRICT TOTALS that
                               NC_build.py reconciles against. Independent file
                               from the precinct TSV, which is the point.
  enr_county.txt               Same data layer: carries the volatile "imported
                               <date> <time>" stamp and the statewide
                               precincts-reporting count. Snapshotted so a
                               later pull can be dated without guessing.
  national_county2020.txt      Census county FIPS + proper-cased county names.
                               NC county FIPS happen to be 2*n-1 in
                               alphabetical order; do NOT exploit that, other
                               states punish it. Join on name.

and PROBES for the one file that is still missing:

  results_precinct_sort/STATEWIDE_PRECINCT_SORT.txt
                               The post-canvass file that reassigns every early
                               / absentee / provisional ballot to the voter's
                               HOME precinct. It is the file that retires NC's
                               county-level residue (27.80% of the US House
                               vote on the 2026-11-07 pull). Absent for 2026 as
                               of that pull; the 2024 analogue was not dated
                               until 2024-12-03, about a week after that
                               cycle's state canvass. This script re-probes the
                               S3 prefix every run and says plainly whether it
                               has appeared, because the script noticing is
                               worth more than a note in a status file.

Statutory dates for this election (N.C.G.S. 163-182.5(b) and (c)): county
canvass 11:00 AM on the tenth day after the election, 2026-11-13; State Board
canvass 11:00 AM on the Tuesday three weeks after election day, 2026-11-24.

Then:  python3 -I NC_build.py <snapshot>/results_pct_<YYYYMMDD>.txt \\
                              <snapshot>/national_county2020.txt \\
                              <snapshot>/enr_results_0.txt  <outdir>
(the final line this script prints is that command, filled in).

--------------------------------------------------------------------------
Access quirks, each one enforced below rather than left as a comment:

 1. NUL (0x00) IS THE SOURCE'S EMPTY-FIELD MARKER, not corruption. An absent
    "Choice Party" -- every write-in row -- is published as a single NUL byte.
    Most line-oriented tools treat NUL as end-of-string, so a naive split
    TRUNCATES the record mid-row: 6,245 of 141,837 lines in the 2026 file came
    back with 7 or 8 fields instead of 15. verify_pct() strips NUL from the
    bytes and then asserts that EVERY data row has exactly 15 fields, so a
    regression here fails the fetch instead of silently shortening the file.
 2. The file is CRLF, not LF. Splitting on "\\n" alone leaves a trailing "\\r"
    glued to the last column ("Real Precinct"), which quietly breaks
    `== "Y"` -- the authoritative pooling flag. Split on "\\r\\n".
 3. er.ncsbe.gov is cached. Its own page appends ?v=<minute> to every data
    request; this script does the same, or a canvass-day pull can return the
    election-night body.
 4. enr_results_0.txt is JSON served as text/plain and may carry a UTF-8 BOM.
    Decode utf-8-sig.
 5. S3 serves a 200 with an XML error document for some malformed requests, and
    a 200 with a zero-length body is a real possibility on a partial publish.
    Every fetch here checks the first body byte and a row/record count, and
    treats empty-but-well-formed as FAILURE.
 6. The S3 bucket listing is paginated (IsTruncated / NextContinuationToken).
    The precinct-sort probe follows the pages; a single max-keys=1000 request
    happens to suffice today and will not forever.

Why serial: this run lost data in three states to parallelism, all silently.
CT returned header-only CSVs for 337 of 774 parallel requests, about 42% of its
vote. CO's batched curl crossed responses between files. NJ's and OH's parallel
probes produced false negatives. There are five requests here and the whole
thing takes a few seconds. Do not "optimize" this into a thread pool.
"""
import datetime
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "_raw", "NC")

S3 = "https://s3.amazonaws.com/dl.ncsbe.gov"
ENR = "https://er.ncsbe.gov/enr"
CENSUS = ("https://www2.census.gov/geo/docs/reference/codes2020/"
          "national_county2020.txt")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

PCT_HDR = ["County", "Election Date", "Precinct", "Contest Group ID",
           "Contest Type", "Contest Name", "Choice", "Choice Party",
           "Vote For", "Election Day", "Early Voting", "Absentee by Mail",
           "Provisional", "Total Votes", "Real Precinct"]
USH = re.compile(r"^US HOUSE OF REPRESENTATIVES DISTRICT (\d+)$")
USH_ENR = re.compile(r"^US HOUSE OF REPRESENTATIVES DISTRICT (\d+) "
                     r"\(VOTE FOR 1\)$")


class Fail(SystemExit):
    pass


def get(url, what):
    """One serial GET. Returns (body, headers). Raises on an empty body."""
    time.sleep(1.0)                     # serial, >= 1 s between requests
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    print(f"  GET {url}")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            body, hdrs, code = r.read(), dict(r.headers), r.status
    except urllib.error.HTTPError as e:
        raise Fail(f"{what}: HTTP {e.code} for {url}\n"
                   f"  If this is 403/404 on the ENRS prefix, the election "
                   f"date folder is wrong or the file is not published yet.")
    except urllib.error.URLError as e:
        raise Fail(f"{what}: {e.reason} for {url}")
    # Quirk 5: a 200 is not evidence of content.
    if not body:
        raise Fail(f"{what}: HTTP {code} but ZERO-LENGTH body for {url}. "
                   f"Treating empty-but-well-formed as failure.")
    print(f"      {code}  {len(body):,} bytes  "
          f"{hdrs.get('Content-Type','?')}  "
          f"last-modified={hdrs.get('Last-Modified','?')}  first={body[:1]!r}")
    return body, hdrs


def cachebust(url):
    """Quirk 3: er.ncsbe.gov's own page does exactly this."""
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}v={int(time.time() // 60)}"


def strip_nul(blob):
    """Quirk 1. Returns (clean_bytes, how_many_NULs_were_there)."""
    n = blob.count(b"\x00")
    return blob.replace(b"\x00", b""), n


def verify_pct(zblob, date_c):
    """Unzip, strip NUL, and prove the record structure. Returns (name, txt)."""
    if zblob[:2] != b"PK":
        raise Fail(f"results_pct: body does not start with 'PK' "
                   f"(got {zblob[:16]!r}) -- not a zip. S3 can serve a 200 "
                   f"with an XML error document.")
    zf = zipfile.ZipFile(io.BytesIO(zblob))
    names = zf.namelist()
    want = f"results_pct_{date_c}.txt"
    if names != [want]:
        raise Fail(f"results_pct: expected exactly ['{want}'] in the zip, "
                   f"got {names}")
    raw = zf.read(want)

    clean, nuls = strip_nul(raw)
    # Quirk 1, made visible. Any C-string-based tool -- awk, cut, grep, a
    # naive scanner -- stops at the first NUL, so simulate that: cut each
    # line at its first NUL and count how many then come up short. This
    # number is the size of the bug we are defending against, printed every
    # run so a regression in either direction is visible.
    raw_lines = [ln for ln in raw.split(b"\r\n") if ln]
    naive_short = sum(
        1 for ln in raw_lines
        if len(ln.split(b"\x00")[0].split(b"\t")) != len(PCT_HDR))
    print(f"      NUL bytes stripped: {nuls:,}  (a C-string read would "
          f"truncate {naive_short:,} of {len(raw_lines):,} lines mid-record)")

    text = clean.decode("utf-8")
    lines = text.split("\r\n")          # Quirk 2
    if "\r\n" not in text:
        raise Fail("results_pct: no CRLF found. Line endings changed; "
                   "re-check the split in NC_build.py before trusting "
                   "'Real Precinct'.")
    if lines[0].split("\t") != PCT_HDR:
        raise Fail(f"results_pct: header changed.\n  got  "
                   f"{lines[0].split(chr(9))}\n  want {PCT_HDR}")

    rows = [ln for ln in lines[1:] if ln]
    bad = [i for i, ln in enumerate(rows, start=2)
           if len(ln.split("\t")) != len(PCT_HDR)]
    if bad:
        raise Fail(f"results_pct: {len(bad)} rows do not have "
                   f"{len(PCT_HDR)} fields even after NUL stripping, "
                   f"first at line {bad[0]}. Do not use this file.")
    if len(rows) < 50_000:
        raise Fail(f"results_pct: only {len(rows)} data rows. The 2026 "
                   f"election-night file had 141,837. Partial publish?")

    cds, real, pooled, prec = set(), 0, 0, set()
    for ln in rows:
        f = ln.split("\t")
        m = USH.match(f[5])
        if not m:
            continue
        cds.add(int(m.group(1)))
        # Quirk: 'Real Precinct' is the AUTHORITATIVE pooling flag. A
        # precinct-NAME regex undercounts NC badly -- 6.72% against a true
        # 27.80% -- because counties abbreviate early-voting sites as EVWD,
        # EV BOE, MA EV, ABSEN, PROVI, TRANS, SPARE. Never re-derive it.
        if f[14].strip() == "Y":
            real += int(f[13])
            prec.add((f[0], f[2]))
        else:
            pooled += int(f[13])
    if len(cds) != 14:
        raise Fail(f"results_pct: found US House districts {sorted(cds)}, "
                   f"expected all 14. NC has 14 CDs for this cycle.")
    tot = real + pooled
    if tot == 0:
        raise Fail("results_pct: 14 US House contests present but ZERO votes. "
                   "Empty-but-well-formed; treating as failure.")
    print(f"      {len(rows):,} data rows, {len(cds)} CDs, "
          f"{len(prec):,} real precincts, {tot:,} US House votes")
    print(f"      Real Precinct = N pooling share: {pooled/tot:.4f} "
          f"({pooled:,} of {tot:,})")
    # Return the zip member VERBATIM, NULs and all. A snapshot must hold the
    # bytes the source served or it cannot be diffed against the source
    # later; NC_build.py strips NUL itself at parse time.
    return want, raw


def verify_enr_results(blob):
    """Statewide contest JSON -> {cd: published total}."""
    s = blob.decode("utf-8-sig")            # Quirk 4
    if s.lstrip()[:1] != "[":
        raise Fail(f"enr_results_0: body does not start with '[' "
                   f"(got {s[:80]!r}). Not the JSON array; the ENR data path "
                   f"or the date folder changed.")
    arr = json.loads(s)
    if not arr:
        raise Fail("enr_results_0: well-formed but EMPTY JSON array.")
    pub = {}
    for e in arr:
        m = USH_ENR.match(e.get("cnm", ""))
        if m:
            pub[int(m.group(1))] = pub.get(int(m.group(1)), 0) + int(e["vct"])
    if len(pub) != 14:
        raise Fail(f"enr_results_0: {len(pub)} US House district totals "
                   f"({sorted(pub)}), expected 14. Contest naming changed?")
    if sum(pub.values()) == 0:
        raise Fail("enr_results_0: 14 districts present, all zero votes.")
    print(f"      {len(arr):,} contest-choice records, 14 CD totals, "
          f"{sum(pub.values()):,} US House votes published")
    return pub


def verify_enr_county(blob):
    s = blob.decode("utf-8-sig")
    if s.lstrip()[:1] != "[":
        raise Fail(f"enr_county: expected a JSON array, got {s[:80]!r}")
    arr = json.loads(s)
    state = [c for c in arr if c.get("cid") == "0"]
    if not state:
        raise Fail("enr_county: no cid=0 STATE record; cannot date this pull.")
    st = state[0]
    if len(arr) != 101:
        print(f"      ! {len(arr)} county records, expected 101 "
              f"(100 counties + STATE)")
    print(f"      precincts reporting {st.get('prt')}/{st.get('ptl')} "
          f"({st.get('ppt')}), ballots {st.get('bct')}")
    print(f"      NCSBE stamp: imported {st.get('imp')!r}, "
          f"submitted {st.get('sub')!r}")
    return st


def verify_census(blob):
    s = blob.decode("utf-8-sig")
    nc = [l for l in s.splitlines() if l.startswith("NC|")]
    if len(nc) != 100:
        raise Fail(f"census: {len(nc)} NC county rows, expected 100.")
    names = [l.split("|")[4] for l in nc]
    if not all(n.endswith(" County") for n in names):
        raise Fail("census: an NC row does not end in ' County'; the column "
                   "layout changed.")
    if "McDowell County" not in names:
        raise Fail("census: 'McDowell County' missing -- the proper-casing "
                   "this file provides is the whole reason we fetch it "
                   "(naive title-casing gives 'Mcdowell').")
    print(f"      100 NC counties, cased (e.g. McDowell, New Hanover)")
    return len(nc)


def s3_keys(prefix):
    """Quirk 6: the listing is paginated."""
    keys, token = [], None
    while True:
        url = (f"{S3}/?list-type=2&prefix={urllib.parse.quote(prefix)}"
               f"&max-keys=1000")
        if token:
            url += f"&continuation-token={urllib.parse.quote(token)}"
        body, _ = get(url, "s3 listing")
        xml = body.decode("utf-8", "replace")
        keys += re.findall(r"<Key>(.*?)</Key>", xml)
        if "<IsTruncated>true</IsTruncated>" not in xml:
            return keys
        m = re.search(r"<NextContinuationToken>(.*?)</", xml)
        if not m:
            return keys
        token = m.group(1)


def probe_precinct_sort(date_u, snap):
    """Has the post-canvass precinct-sort file appeared yet? Report plainly."""
    print("\n[probe] results_precinct_sort/ -- the file that would retire "
          "NC's county-level residue")
    keys = s3_keys(f"ENRS/{date_u}/")
    sort_keys = [k for k in keys if "results_precinct_sort/" in k]
    with open(os.path.join(snap, "s3_listing.txt"), "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(keys) + "\n")

    if not sort_keys:
        print(f"      NOT YET. {len(keys)} keys under ENRS/{date_u}/ and no "
              f"results_precinct_sort/ among them.")
        print(f"      In 2024 the equivalent file was not dated until "
              f"2024-12-03, about a week after that cycle's state canvass. "
              f"Re-run this script after 2026-11-24.")
        print(f"      Until it exists, 27.80% of NC's US House vote stays "
              f"pooled at county level and must NOT be allocated.")
        return {"present": False, "keys_seen": len(keys), "files": []}

    print(f"      APPEARED -- {len(sort_keys)} precinct-sort file(s) now "
          f"listed. This supersedes the election-night pooling.")
    for k in sorted(sort_keys)[:5]:
        print(f"        {k}")
    statewide = [k for k in sort_keys if k.endswith("STATEWIDE_PRECINCT_SORT.txt")]
    if not statewide:
        print(f"      ! No STATEWIDE_PRECINCT_SORT.txt yet -- only per-county "
              f"files. NCSBE publishes both; wait for STATEWIDE or "
              f"concatenate the {len(sort_keys)} county files.")
        return {"present": True, "statewide": False,
                "keys_seen": len(keys), "files": sorted(sort_keys)}

    body, hdrs = get(f"{S3}/{statewide[0]}", "STATEWIDE_PRECINCT_SORT")
    clean, nuls = strip_nul(body)           # Quirk 1 applies here too: the
    # 2024 precinct-sort file used NUL as its empty-field marker as well.
    nl = clean.count(b"\n")
    if nl < 1000:
        raise Fail(f"STATEWIDE_PRECINCT_SORT: only {nl} lines; "
                   f"empty-but-well-formed, treating as failure.")
    out = os.path.join(snap, "STATEWIDE_PRECINCT_SORT.txt")
    with open(out, "wb") as fh:
        fh.write(body)
    print(f"      wrote {out}  ({len(body):,} bytes, {nl:,} lines, "
          f"{nuls:,} NULs)")
    print(f"      NEXT STEP: NC_build.py parses the election-night pct file. "
          f"It does NOT read this one. Reparse NC from this file to drop the "
          f"county-level residue to ~0, then re-reconcile.")
    return {"present": True, "statewide": True, "keys_seen": len(keys),
            "files": sorted(sort_keys), "bytes": len(body), "lines": nl,
            "last_modified": hdrs.get("Last-Modified")}


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else "2026-11-03"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise Fail(f"usage: python3 -I NC_fetch.py [YYYY-MM-DD]  "
                   f"(got {date!r})")
    y, m, d = date.split("-")
    date_u, date_c = f"{y}_{m}_{d}", f"{y}{m}{d}"   # 2026_11_03 / 20261103

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")
    snap = os.path.join(RAW, f"pull_{stamp}")
    os.makedirs(snap, exist_ok=True)
    print(f"NC fetch -- election {date}, snapshot {snap}")
    print("(serial by design; see the module docstring)\n")

    man = {"election_date": date, "pulled": stamp, "snapshot": snap,
           "files": {}}

    def save(name, blob, url, hdrs):
        p = os.path.join(snap, name)
        with open(p, "wb") as fh:
            fh.write(blob)
        man["files"][name] = {
            "url": url, "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "last_modified": hdrs.get("Last-Modified"),
            "content_type": hdrs.get("Content-Type"),
        }
        print(f"      wrote {p}")

    # ---- 1. the precinct file -------------------------------------------
    print("[1/4] NCSBE election-night precinct results")
    u = f"{S3}/ENRS/{date_u}/results_pct_{date_c}.zip"
    zblob, zh = get(u, "results_pct")
    save(f"results_pct_{date_c}.zip", zblob, u, zh)
    txt_name, txt = verify_pct(zblob, date_c)
    # Unzipped verbatim (NULs intact) so the snapshot is the source's own
    # bytes. NC_build.py reads this file and strips NUL at parse time.
    save(txt_name, txt, u + " (zip member, verbatim)", {})

    # ---- 2. the published district totals -------------------------------
    print("\n[2/4] NCSBE ENR statewide contest totals (reconciliation target)")
    u = cachebust(f"{ENR}/{date_c}/data/results_0.txt")
    blob, h = get(u, "enr_results_0")
    pub = verify_enr_results(blob)
    save("enr_results_0.txt", blob, u, h)

    # ---- 3. the pull's own date stamp -----------------------------------
    print("\n[3/4] NCSBE ENR county.txt (import stamp, precincts reporting)")
    u = cachebust(f"{ENR}/{date_c}/data/county.txt")
    blob, h = get(u, "enr_county")
    st = verify_enr_county(blob)
    save("enr_county.txt", blob, u, h)
    man["ncsbe_imported"] = st.get("imp")
    man["precincts_reporting"] = f"{st.get('prt')}/{st.get('ptl')}"

    # ---- 4. county FIPS --------------------------------------------------
    print("\n[4/4] Census county FIPS + proper-cased county names")
    blob, h = get(CENSUS, "census")
    verify_census(blob)
    save("national_county2020.txt", blob, CENSUS, h)

    # ---- the probe -------------------------------------------------------
    man["precinct_sort"] = probe_precinct_sort(date_u, snap)

    # ---- assert the expected file set BEFORE declaring success ----------
    need = [f"results_pct_{date_c}.zip", txt_name, "enr_results_0.txt",
            "enr_county.txt", "national_county2020.txt"]
    missing = [n for n in need
               if not os.path.exists(os.path.join(snap, n))
               or os.path.getsize(os.path.join(snap, n)) == 0]
    if missing:
        raise Fail(f"snapshot incomplete: {missing}")

    man["published_district_totals"] = {str(k): v for k, v in sorted(pub.items())}
    with open(os.path.join(snap, "manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(man, fh, indent=2, sort_keys=True)
        fh.write("\n")

    print(f"\nOK -- {len(need)} files verified in {snap}")
    print(f"ENR published US House total: {sum(pub.values()):,}")
    print(f"precinct-sort file present:   {man['precinct_sort']['present']}")
    print("\nDiff this pull against the previous one with:")
    print(f"  diff -r {os.path.dirname(snap)}/pull_<earlier> {snap}")
    print("\nRebuild the CSV from this snapshot with:")
    print(f"  python3 -I {os.path.join(HERE, 'NC_build.py')} \\\n"
          f"      {os.path.join(snap, txt_name)} \\\n"
          f"      {os.path.join(snap, 'national_county2020.txt')} \\\n"
          f"      {os.path.join(snap, 'enr_results_0.txt')} \\\n"
          f"      <outdir>")
    return 0


def _run():
    """Wrap main() so a failed pull does not leave an empty snapshot dir."""
    before = set(os.listdir(RAW)) if os.path.isdir(RAW) else set()
    try:
        return main()
    finally:
        if os.path.isdir(RAW):
            for n in set(os.listdir(RAW)) - before:
                p = os.path.join(RAW, n)
                if (n.startswith("pull_") and os.path.isdir(p)
                        and not os.listdir(p)):
                    os.rmdir(p)
                    print(f"(removed empty snapshot {p})", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(_run())
