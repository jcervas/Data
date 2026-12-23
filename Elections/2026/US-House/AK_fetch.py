#!/usr/bin/env python3
"""Fetch Alaska Division of Elections results artifacts into _raw/AK/, re-runnably.

    python3 -I AK_fetch.py                 # 26GENR, the 2026 general
    python3 -I AK_fetch.py 26GENR
    python3 -I AK_fetch.py 26GENR --raw /some/other/_raw/AK
    python3 -I AK_fetch.py 26GENR --no-cvr # skip the 30 MB CVR

Each run writes a timestamped snapshot under _raw/AK/snapshots/<CODE>/<UTC>/ with a
manifest (size, sha256, Last-Modified) and then publishes the files to the flat
canonical paths that AK_build.py reads.  Nothing is overwritten in place, so the
2026-11-18 (RCV tabulation) and 2026-11-25 (certification) pulls diff against this one.

Re-run after 2026-11-18 for the RCV round reports and after 2026-11-25 for certified
numbers.  Alaska republishes the SAME URLs in place, so a diff of two snapshots is the
only way to see what moved.  The pooled (by-house-district) absentee share was 27.3% of
the candidate vote at this snapshot and rises with every later count.


=====================================================================================
THREE ACCESS FACTS.  Each one alone makes Alaska look like it published nothing.
=====================================================================================

(1) THE PATH IS /enr/<CODE>/results/  --  NOT /enr<yy>/.
    Search engines indexed https://www.elections.alaska.gov/enr26/results/HD1.pdf etc.
    during the August 2026 primary.  That whole directory now 404s.  The live path is
    /enr/26GENR/results/.  Nothing links to it except the hrefs on
    https://www.elections.alaska.gov/election-results/, which is the ONLY index of the
    file names; there is no directory listing and no API.  If you are re-deriving the
    file set for a future election, scrape the hrefs off that page (with the TLS and
    WAF caveats below), do not guess.  Also note the page's "Summary (csv)" link is
    this same precinct CSV -- there is no separate summary CSV, and
    ElectionSummaryReportRPT.csv / GA_ENR_State_of_Alaska.csv both 404.

(2) THE HOST HAS SERVED AN INCOMPLETE TLS CHAIN.
    On 2026-11-07 it did not send the intermediate certificate, so anything that
    validates properly failed: WebFetch died with "unable to verify the first
    certificate", and plain `curl` returned exit 60 / HTTP 000.  (On 2026-11-26 the
    CloudFront edge sent the full GlobalSign chain and a verified handshake worked
    with no help; the edge may differ between pulls.)
    TLS VERIFICATION IS NEVER DISABLED HERE (changed 2026-11-26; an earlier version
    fell back to an unverified SSLContext, i.e. `curl -k`, and that is forbidden).
    Instead, on a verification failure fetch() completes the chain properly
    (see complete_chain): it reads the leaf certificate, takes the issuer URL from its
    Authority Information Access "CA Issuers" field, downloads that intermediate,
    verifies the intermediate against the SYSTEM roots with `openssl verify` (no
    partial-chain trust), and retries with a CA bundle of system roots plus that one
    intermediate, verification fully on.  If any step fails, the run dies loudly.
    A TLS failure here is NOT a dead host -- but it is never worked around unverified.

(3) EVERY .html PATH IS BEHIND AN AWS WAF CAPTCHA THAT ANSWERS HTTP 405.
    https://www.elections.alaska.gov/enr/<CODE>/index.html and friends return 405 with
    a 2,299-byte AWS WAF "Human Verification" challenge page, not a result.  A 405 from
    this host means CAPTCHA, not "method not allowed".  /results/26GENR/ returns 403
    (autoindex off).  The data files under /enr/<CODE>/results/ serve clean 200s with
    correct Content-Type.  So: go straight to the data paths.  Do not try to defeat the
    CAPTCHA -- this script refuses to request any .htm/.html path at all (see
    assert_data_path) and treats a 405, or an HTML Content-Type on a data URL, as a
    hard failure with this explanation attached.

One more, for the next pass: the per-precinct WRITE-IN column exists ONLY in the 41
Statement-of-Votes-Cast PDFs (HD1-HD40, HD99).  GA_ENR_Precinct_State_of_Alaska.csv
has no write-in row at all.  That is why the HD PDFs are fetched here and parsed by
AK_build.py -- the one place a PDF is load-bearing in this collection.
"""
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HOST = "https://www.elections.alaska.gov"
INDEX_PAGE = HOST + "/election-results/"          # the only list of file names
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": INDEX_PAGE,
}
HD_PAGES = [str(n) for n in range(1, 41)] + ["99"]
PAUSE = 1.0                                        # fetch serially, >= 1 s apart

WAF = ("HTTP 405 from elections.alaska.gov is the AWS WAF CAPTCHA page, not a "
       "method error. Only .html paths are gated; data files under "
       "/enr/<CODE>/results/ serve 200. Do not try to solve the CAPTCHA.")


# ---------------------------------------------------------------- transport
def assert_data_path(url):
    """Refuse to touch a WAF-gated page.  See access fact (3)."""
    path = url.split("?", 1)[0]
    if re.search(r"\.(html?|php|asp)$", path, re.I) or path.endswith("/"):
        raise SystemExit("REFUSING %s -- .html/directory paths on this host are "
                         "behind the AWS WAF CAPTCHA. %s" % (url, WAF))


_CTX = [None]                 # None = default verified context; else AIA-completed
_SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_raw", "AK", "_tls")


def _system_roots():
    """Path of the system CA bundle Python's ssl module trusts by default."""
    p = ssl.get_default_verify_paths()
    for f in (p.cafile, p.openssl_cafile, "/etc/ssl/cert.pem"):
        if f and os.path.isfile(f):
            return f
    raise SystemExit("no system CA bundle found -- cannot verify TLS, refusing to go on")


def _verified_ctx(cafile=None):
    ctx = ssl.create_default_context(cafile=cafile)
    # demand a chain to a root in the store: an intermediate in the bundle must not
    # be accepted as a trust anchor on its own (Python 3.13 sets this by default)
    if hasattr(ssl, "VERIFY_X509_PARTIAL_CHAIN"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    return ctx


def complete_chain(url):
    """ACCESS FACT (2): build a verified context that completes a missing chain.

    Reads the server's leaf certificate (reading it trusts nothing), takes the
    intermediate's URL from the leaf's AIA "CA Issuers" field, downloads it, proves
    it chains to a SYSTEM root with `openssl verify` (no -partial_chain), and returns
    a context whose CA bundle is the system roots plus that intermediate.  Every
    failure is fatal.  Verification is never turned off.
    """
    if not shutil.which("openssl"):
        raise SystemExit("TLS chain incomplete and the openssl CLI is missing, so the "
                         "AIA intermediate cannot be checked. Refusing to go on.")
    host = urllib.parse.urlsplit(url).hostname
    os.makedirs(_SCRATCH, exist_ok=True)
    leaf_pem = ssl.get_server_certificate((host, 443))
    leaf = os.path.join(_SCRATCH, "leaf.pem")
    open(leaf, "w").write(leaf_pem)
    aia = subprocess.run(["openssl", "x509", "-in", leaf, "-noout", "-text"],
                         capture_output=True, text=True).stdout
    m = re.search(r"CA Issuers - URI:(\S+)", aia)
    if not m:
        raise SystemExit("leaf certificate for %s has no AIA CA Issuers URL; cannot "
                         "complete the chain. Refusing to go on unverified." % host)
    ica_url = m.group(1)
    req = urllib.request.Request(ica_url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:   # AIA is plain http by design;
        der = r.read()                                   # its signature is checked below
    pem = der.decode("ascii") if der.startswith(b"-----BEGIN") else ssl.DER_cert_to_PEM_cert(der)
    ica = os.path.join(_SCRATCH, "intermediate.pem")
    open(ica, "w").write(pem)
    roots = _system_roots()
    v = subprocess.run(["openssl", "verify", "-CAfile", roots, ica],
                       capture_output=True, text=True)
    if v.returncode != 0 or ": OK" not in v.stdout:
        raise SystemExit("AIA intermediate %s does NOT verify against the system roots "
                         "(%s): %s. Refusing to go on." % (ica_url, roots,
                                                          (v.stdout + v.stderr).strip()))
    v2 = subprocess.run(["openssl", "verify", "-CAfile", roots, "-untrusted", ica, leaf],
                        capture_output=True, text=True)
    if v2.returncode != 0:
        raise SystemExit("leaf for %s does not verify via the AIA intermediate: %s"
                         % (host, (v2.stdout + v2.stderr).strip()))
    bundle = os.path.join(_SCRATCH, "ca_bundle.pem")
    with open(bundle, "w") as fh:
        fh.write(open(roots).read().rstrip("\n") + "\n" + pem)
    sys.stderr.write("  TLS chain incomplete; completed it from AIA %s (verified against "
                     "%s). Verification stays ON.\n" % (ica_url, roots))
    return _verified_ctx(bundle)


def fetch(url):
    """-> (bytes, headers).  Handles the broken TLS chain explicitly, verified.

    NOTE urllib wraps the TLS failure: you get urllib.error.URLError whose .reason is
    the ssl.SSLCertVerificationError, so `except ssl.SSLCertVerificationError` never
    fires and the run dies looking like an unreachable host.  That is exactly the trap
    access fact (2) warns about, so unwrap .reason here.  HTTPError must be caught
    first -- it subclasses URLError.
    """
    assert_data_path(url)
    req = urllib.request.Request(url, headers=HEADERS)

    def go(ctx):
        with urllib.request.urlopen(req, timeout=180, context=ctx) as r:
            return r.read(), dict(r.headers), r.status

    for attempt in (1, 2):
        try:
            body, hdrs, code = go(_CTX[0] or _verified_ctx())
            break
        except urllib.error.HTTPError as e:
            if e.code == 405:
                raise SystemExit("405 on %s -- %s" % (url, WAF))
            if e.code == 403:
                raise SystemExit("403 on %s -- autoindex is off on this host; request a "
                                 "file, not a directory." % url)
            if e.code == 404:
                raise SystemExit("404 on %s -- check the election code and remember the "
                                 "path is /enr/<CODE>/results/, not /enr<yy>/." % url)
            raise
        except urllib.error.URLError as e:
            if not isinstance(e.reason, ssl.SSLCertVerificationError):
                raise SystemExit("%s unreachable: %s" % (url, e.reason))
            if attempt == 2 or _CTX[0] is not None:
                raise SystemExit("TLS verification failed for %s even with the AIA-"
                                 "completed chain: %s. Refusing to go on unverified."
                                 % (url, e.reason.verify_message))
            # ACCESS FACT (2): incomplete chain -- complete it, never skip it.
            sys.stderr.write("  TLS verification failed (%s); completing the chain from "
                             "the leaf's AIA field.\n" % e.reason.verify_message)
            _CTX[0] = complete_chain(url)
    if code != 200:
        raise SystemExit("HTTP %s on %s%s" % (code, url, "  " + WAF if code == 405 else ""))
    ctype = (hdrs.get("Content-Type") or "").lower()
    if "html" in ctype:
        raise SystemExit("%s returned Content-Type %r -- that is the WAF challenge or "
                         "the site 404 page, not data. %s" % (url, ctype, WAF))
    if not body:
        raise SystemExit("%s returned 200 with an empty body" % url)
    return body, hdrs


# ---------------------------------------------------------------- verifiers
# Content, not status.  An empty-but-well-formed response is a failure.
MODE_GROUPS = ["Election Day", "Absentee", "Early Voting", "Question", "Remote"]
CONTEST = "U.S. Representative"


def verify_precinct_csv(body):
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
    if not rows:
        raise SystemExit("precinct CSV parsed to 0 rows")
    f = rows[0].keys()
    need = ["Precinct_name", "Pct_Id", "Reg_voters", "Contest_Id", "Contest_title",
            "candidate_name", "Party_Code", "total_ballots", "total_votes",
            "total_under_votes", "total_over_votes"]
    missing = [c for c in need if c not in f]
    if missing:
        raise SystemExit("precinct CSV missing columns %s" % missing)
    # the five-way mode split is the thing that makes this file worth having
    for g in MODE_GROUPS:
        for suf in ("ballots", "votes", "under_votes", "over_votes"):
            col = "%s_%s" % (g, suf)
            if col not in f:
                raise SystemExit("precinct CSV lost the mode split: no %r column" % col)
    house = [r for r in rows if r["Contest_title"] == CONTEST]
    if not house:
        raise SystemExit("precinct CSV has no %r contest" % CONTEST)
    precincts = {re.sub(r"\s+", " ", r["Precinct_name"]).strip() for r in house}
    cands = {r["candidate_name"] for r in house}
    votes = sum(int(r["total_votes"]) for r in house)
    if len(precincts) < 500:
        raise SystemExit("only %d %s reporting units -- expected ~523 (401+ polling "
                         "precincts plus 121 by-district pooled units)"
                         % (len(precincts), CONTEST))
    if len(cands) != 4:
        raise SystemExit("expected 4 named US House candidates, got %d: %s"
                         % (len(cands), sorted(cands)))
    if len(house) != len(precincts) * len(cands):
        raise SystemExit("US House rows %d != %d precincts x %d candidates"
                         % (len(house), len(precincts), len(cands)))
    if votes <= 0:
        raise SystemExit("US House rows carry 0 votes -- well-formed but empty")
    bad = [r["Precinct_name"] for r in house
           if sum(int(r["%s_votes" % g]) for g in MODE_GROUPS) != int(r["total_votes"])]
    if bad:
        raise SystemExit("%d rows where the mode split does not sum to total_votes, "
                         "e.g. %s" % (len(bad), bad[:3]))
    return {"rows": len(rows), "us_house_rows": len(house),
            "us_house_units": len(precincts), "us_house_votes": votes,
            "candidates": sorted(cands)}


def verify_pdf(body, want_text=None, min_bytes=20000):
    if not body.startswith(b"%PDF"):
        raise SystemExit("not a PDF (starts %r)" % body[:8])
    if len(body) < min_bytes:
        raise SystemExit("PDF is only %d bytes -- suspiciously empty" % len(body))
    if want_text and shutil.which("pdftotext"):
        txt = pdftext_bytes(body)
        for t in want_text:
            if t not in txt:
                raise SystemExit("PDF has no %r -- wrong report?" % t)
    return {"text_layer_checked": bool(want_text)}


def verify_cvr(body):
    if len(body) < 1_000_000:
        raise SystemExit("CVR zip is only %d bytes" % len(body))
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        names = z.namelist()
        if z.testzip() is not None:
            raise SystemExit("CVR zip has a corrupt member: %s" % z.testzip())
    exports = [n for n in names if re.match(r"CvrExport(_\d+)?\.json$", n)]
    manifests = [n for n in names if n.endswith("Manifest.json")]
    if not exports:
        raise SystemExit("CVR zip has no CvrExport*.json: %s" % names[:10])
    if not manifests:
        raise SystemExit("CVR zip has no *Manifest.json: %s" % names[:10])
    return {"members": len(names), "cvr_exports": sorted(exports),
            "manifests": sorted(manifests)}


# ------------------------------------------------- published control totals
def pdftext_bytes(body):
    if not shutil.which("pdftotext"):
        raise SystemExit("pdftotext (poppler) is required to read the summary report")
    p = subprocess.run(["pdftotext", "-layout", "-", "-"], input=body,
                       capture_output=True)
    return p.stdout.decode("utf-8", "replace")


CAND_LINE = re.compile(r"^(?P<name>\S.*?)\s{2,}(?:(?P<party>[A-Z][A-Z/]{1,8})\s+)?"
                       r"(?P<votes>[\d,]+)\s+[\d.]+%\s*$")


def published_round1(body, election):
    """Pull the US House first-round control totals out of the summary report.

    AK_build.py asserts against this file instead of a hard-coded number, so the
    control moves with each re-fetch.  Both DOE products are ROUND 1 ONLY: the report
    itself says "The Summary Report only shows first choice results from Round 1".
    """
    txt = pdftext_bytes(body)
    gen = re.search(r"(\d{1,2}/\d{1,2}/\d{4} \d{1,2}:\d{2}:\d{2} [AP]M)", txt)
    official = "UNOFFICIAL RESULTS" not in txt
    m = re.search(r"^\s*" + re.escape(CONTEST) + r"\s*$", txt, re.M)
    if not m:
        raise SystemExit("summary report has no %r section" % CONTEST)
    block = txt[m.end():]
    end = re.search(r"^\s*Total Votes\s+([\d,]+)\s*$", block, re.M)
    if not end:
        raise SystemExit("no 'Total Votes' line after %r" % CONTEST)
    cands, parties = {}, {}
    started = False
    for line in block[:end.start()].split("\n"):
        if re.match(r"^\s*Candidate\s+Party\s+Total\s*$", line):
            started = True
            continue
        if not started:
            continue
        mm = CAND_LINE.match(line.rstrip())
        if mm:
            cands[mm.group("name").strip()] = int(mm.group("votes").replace(",", ""))
            parties[mm.group("name").strip()] = mm.group("party") or "NA"
    if len(cands) < 2:
        raise SystemExit("parsed only %d candidates out of the summary report" % len(cands))
    total = int(end.group(1).replace(",", ""))
    if sum(cands.values()) != total:
        raise SystemExit("summary report self-inconsistent: candidates sum to %d, "
                         "'Total Votes' says %d" % (sum(cands.values()), total))
    pr = re.search(r"^\s*" + re.escape(CONTEST) + r"\s*$\s*Precincts Reported: "
                   r"(\d+) of (\d+)", txt, re.M)
    tc = re.search(r"Times Cast\s+([\d,]+)\s*/\s*([\d,]+)", block)
    return {
        "election": election,
        "contest": CONTEST,
        "round": 1,
        "round_note": ("first-choice / round 1 only; Alaska's RCV tabulation runs on "
                       "the 15th day after election day (2026-11-18 for 26GENR)"),
        "source": HOST + "/enr/%s/results/ElectionSummaryReportRPT.pdf" % election,
        "report_generated": gen.group(1) if gen else None,
        "official": official,
        "precincts_reported": [int(pr.group(1)), int(pr.group(2))] if pr else None,
        "times_cast": int(tc.group(1).replace(",", "")) if tc else None,
        "registered_voters": int(tc.group(2).replace(",", "")) if tc else None,
        "candidates": cands,
        "parties": parties,
        "total_votes": total,
    }


# ---------------------------------------------------------------------- run
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("election", nargs="?", default="26GENR",
                    help="DOE election code, e.g. 26GENR (default), 26PRIM, 24GENR")
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--raw", default=os.path.join(here, "_raw", "AK"))
    ap.add_argument("--no-cvr", action="store_true",
                    help="skip CVR_Export.zip (~30 MB); not recommended, it is the "
                         "perishable artifact")
    a = ap.parse_args()

    base = "%s/enr/%s/results/" % (HOST, a.election)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(a.raw, "snapshots", a.election, stamp)
    os.makedirs(os.path.join(snap, "hd"), exist_ok=True)
    os.makedirs(os.path.join(a.raw, "hd"), exist_ok=True)
    print("election  %s" % a.election)
    print("base      %s" % base)
    print("snapshot  %s" % snap)

    plan = [("GA_ENR_Precinct_State_of_Alaska.csv", "csv")]
    plan += [("HD%s.pdf" % n, "hd") for n in HD_PAGES]
    plan += [("ElectionSummaryReportRPT.pdf", "summary")]
    if not a.no_cvr:
        plan.append(("CVR_Export.zip", "cvr"))

    manifest = {"election": a.election, "base_url": base, "retrieved_utc": stamp,
                "index_page": INDEX_PAGE, "files": {}}
    bodies = {}
    for name, kind in plan:                        # serial, on purpose
        url = base + name
        body, hdrs = fetch(url)
        if kind == "csv":
            extra = verify_precinct_csv(body)
        elif kind == "summary":
            extra = verify_pdf(body, want_text=["Election Summary Report", CONTEST],
                               min_bytes=50000)
        elif kind == "hd":
            extra = verify_pdf(body, min_bytes=5000)
        else:
            extra = verify_cvr(body)
        rel = ("hd/" + name) if kind == "hd" else name
        with open(os.path.join(snap, rel), "wb") as fh:
            fh.write(body)
        manifest["files"][rel] = dict(
            url=url, bytes=len(body),
            sha256=hashlib.sha256(body).hexdigest(),
            last_modified=hdrs.get("Last-Modified"),
            content_type=hdrs.get("Content-Type"), **extra)
        bodies[kind] = body
        if kind != "hd":
            print("  %-42s %10d B  %s" % (name, len(body), hdrs.get("Last-Modified")))
        time.sleep(PAUSE)
    print("  %-42s %10s" % ("hd/HD*.pdf (%d files)" % len(HD_PAGES), "ok"))

    # control totals, derived from the fetched report rather than hard-coded
    ctrl = published_round1(bodies["summary"], a.election)
    with open(os.path.join(snap, "published_round1_us_house.json"), "w") as fh:
        json.dump(ctrl, fh, indent=2)
    manifest["published_round1_us_house"] = ctrl
    with open(os.path.join(snap, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2)

    # publish to the flat canonical paths AK_build.py reads (snapshot keeps the history)
    for rel in list(manifest["files"]) + ["published_round1_us_house.json",
                                          "manifest.json"]:
        dst = os.path.join(a.raw, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(snap, rel), dst)

    print("\npublished round 1 (%s, %s):"
          % (ctrl["report_generated"], "OFFICIAL" if ctrl["official"] else "unofficial"))
    for k, v in sorted(ctrl["candidates"].items(), key=lambda kv: -kv[1]):
        print("  %-30s %8d  %s" % (k, v, ctrl["parties"][k]))
    print("  %-30s %8d" % ("TOTAL", ctrl["total_votes"]))
    if ctrl["precincts_reported"]:
        print("  precincts reported %d of %d" % tuple(ctrl["precincts_reported"]))

    if not a.no_cvr:
        c = manifest["files"]["CVR_Export.zip"]
        print("\nCVR_Export.zip  %d bytes  Last-Modified %s\n  sha256 %s\n"
              "  %d members, %d CvrExport parts, %d manifests"
              % (c["bytes"], c["last_modified"], c["sha256"], c["members"],
                 len(c["cvr_exports"]), len(c["manifests"])))
        print("  Dominion-style JSON. Machine-scanned ballots only (no hand counts) "
              "and it does not record the names written in.")

    prev = sorted(os.listdir(os.path.join(a.raw, "snapshots", a.election)))
    print("\n%d snapshot(s) for %s: %s" % (len(prev), a.election, ", ".join(prev)))
    print("next: python3 -I AK_build.py '%s' '%s'" % (a.raw, here))


if __name__ == "__main__":
    main()
