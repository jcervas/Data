#!/usr/bin/env python3
"""Re-runnable fetch of the Oklahoma State Election Board's own statewide
precinct-level results export.

    python3 -I OK_fetch.py 20261103 [--raw <dir>]

Default <dir> is ../_raw/OK relative to this file, i.e. BASE/_raw/OK.

WHY THIS SCRIPT EXISTS
----------------------
Nothing about Oklahoma's access path is guessable, and the data behind it moves:
the State Election Board certifies state and federal results on Tuesday
November 10, 2026, so this has to be re-runnable by someone who was not here
when it was reverse-engineered.  Every non-obvious step is commented.

Writes a timestamped snapshot directory (so the 11/10 certified pull diffs
against the election-week pull instead of overwriting it) and then refreshes
stable canonical paths that OK_build.py reads:

    _raw/OK/snapshots/<elecdate>_<UTC stamp>/...   <- immutable snapshot
    _raw/OK/<elecdate>_StateResults.csv            <- canonical, overwritten
    _raw/OK/<elecdate>_CountyResults_csv.zip
    _raw/OK/<elecdate>_PrecinctResults_csv.zip
    _raw/OK/extract/<elecdate>_PrecinctResults.csv
    _raw/OK/extract/<elecdate>_CountyResults.csv
    _raw/OK/census_national_county2020.txt         <- static, cached

Standard library only.
"""

import argparse
import csv
import datetime
import io
import json
import os
import shutil
import sys
import urllib.error
import time
import urllib.request
import zipfile

# ---------------------------------------------------------------------------
# ACCESS FACT 1 -- the user-visible host 403s a default client.
#
# The results app the SEB links to is https://results.okelections.us/OKER/.
# That host answers HTTP 403 to a request with curl's (or urllib's) default
# User-Agent, and it redirects to results.okelections.gov.  So: send a browser
# User-Agent and follow redirects.  urllib follows redirects by default; the UA
# is the part that must be set explicitly or everything below returns 403.
# ---------------------------------------------------------------------------
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# ACCESS FACT 2 -- do not hard-code the API base.  The Angular SPA reads it at
# runtime from this config file; element [1] is the production base
# (currently "https://results.okelections.gov/OKERS/").  The other elements are
# the SEB's dev/staging/prototype bases and must not be used.  Re-reading the
# config means a base change on their side does not silently break this script.
CONFIG_URL = "https://results.okelections.gov/OKER/assets/config.json"
CONFIG_PROD_INDEX = 1

# ACCESS FACT 3 -- the login credential.
#
# The app logs in with its OWN PUBLIC CLIENT CREDENTIAL (not repeated here).  It
# is hard-coded in plain text in the SPA's public JavaScript bundle
# (main.*.bundle.js, as `state.connKey`) and is shipped to every visitor's
# browser; the export buttons in the app's "export" menu use exactly this.  This
# is not a secret being circumvented -- it is the public results site's own data
# layer, used the way the site uses it.
#
# The token it returns expires in 24 hours, so it is re-fetched on every run and
# is deliberately NEVER written to disk or echoed.
#
# This repository is public, so the credential is kept out of it.  It is read
# from .ok_login.json beside this script (ignored by Git):
#     {"Username": "...", "Password": "..."}
LOGIN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          ".ok_login.json")


def load_login():
    """Return the login body from the local, untracked credential file."""
    try:
        with open(LOGIN_FILE, encoding="utf-8") as fh:
            cred = json.load(fh)
        return {"Username": cred["Username"], "Password": cred["Password"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise FetchError(
            f"cannot read the Oklahoma login from {LOGIN_FILE}: {exc!r} -- "
            f"recreate it from state.connKey in the site's main.*.bundle.js")


# Census county file: the authority for the 40001..40153-odd FIPS codes that
# OK_build.py derives county_fips from.  Static, so it is cached, not re-pulled.
CENSUS_URL = ("https://www2.census.gov/geo/docs/reference/codes2020/"
              "national_county2020.txt")
CENSUS_NAME = "census_national_county2020.txt"

# ---------------------------------------------------------------------------
# GetExtract KIND values, all seen in the SPA bundle's export menu handlers:
#   CSV   / XML     statewide race level   (one row per race x candidate)
#   CLCSV / CLXML   county level, zipped
#   PLCSV / PLXML   PRECINCT level, zipped   <- the one that matters
# PLCSV is the deliverable; CSV and CLCSV are pulled as independent controls
# (OK_build.py reconciles the precinct rows against the race-level extract and
# verifies all 77 county codes against the county-level extract).  They are tiny
# next to PLCSV, so pulling all three is effectively free.
# ---------------------------------------------------------------------------
KINDS = [
    # kind,  expected content-type, expected member basename suffix
    ("PLCSV", "application/zip", "_PrecinctResults.csv"),
    ("CLCSV", "application/zip", "_CountyResults.csv"),
    ("CSV", "application/csv", None),          # not zipped
]

# Sanity floor for the precinct extract.  The 2026-11-07 election-week pull had
# 107,352 data rows across every contest on the statewide ballot.  The certified
# pull should be the same shape; a large change means the export changed and the
# build must be re-checked rather than trusted.
PRECINCT_ROWS_SEEN = 107352
PRECINCT_ROWS_MIN = 90000

PRECINCT_HEADER = [
    "elec_date", "precinct", "entity_description", "race_number",
    "race_description", "race_party", "tot_race_prec", "race_prec_reporting",
    "cand_number", "cand_name", "cand_party", "cand_absmail_votes",
    "cand_early_votes", "cand_elecday_votes", "cand_tot_votes",
    "race_county_owner",
]


class FetchError(RuntimeError):
    pass


def _open(req, timeout=300):
    time.sleep(1.0)                     # serial, >= 1 s between requests
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise FetchError(f"{req.get_method()} {req.full_url} -> HTTP {e.code} "
                         f"{e.reason}") from None
    except urllib.error.URLError as e:
        raise FetchError(f"{req.get_method()} {req.full_url} -> {e.reason}") from None


def get(url, headers=None, timeout=300):
    """GET with the browser UA (see ACCESS FACT 1). Returns (bytes, headers)."""
    h = {"User-Agent": UA, "Accept": "*/*"}
    h.update(headers or {})
    with _open(urllib.request.Request(url, headers=h), timeout) as r:
        return r.read(), r.headers


def put_json(url, payload, timeout=120):
    """PUT a JSON body.  The login endpoint is a PUT, not a POST."""
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body, method="PUT",
        headers={"User-Agent": UA, "Content-Type": "application/json",
                 "Accept": "*/*"})
    with _open(req, timeout) as r:
        return r.read()


def api_base():
    """Read the production API base out of the SPA's own config (FACT 2)."""
    raw, _ = get(CONFIG_URL)
    cfg = json.loads(raw)
    if not isinstance(cfg, list) or len(cfg) <= CONFIG_PROD_INDEX:
        raise FetchError(f"config.json shape changed: {cfg!r}")
    base = cfg[CONFIG_PROD_INDEX].strip()
    # Guard against the dev/staging/localhost entries ever moving into slot [1].
    if not base.startswith("https://results.okelections.gov/"):
        raise FetchError(
            f"config.json[{CONFIG_PROD_INDEX}] is {base!r}, not the production "
            f"results.okelections.gov base -- inspect config.json before trusting it")
    return base if base.endswith("/") else base + "/"


def login(base):
    """Authenticate exactly as the SPA does, and return the bearer JWT.

    Three things here are not guessable and all three are required:

      1. The verb is PUT (not POST) on `enrapi/login/`, trailing slash included.
      2. The body is {"Username": ..., "Password": ...} with the app's public
         client credential (see ACCESS FACT 3 above).
      3. The response is a JSON *string* whose FIRST CHARACTER IS A STATUS FLAG,
         not part of the token: "Y" for authenticated, "N" for failure.  The
         bundle does `state.authToken = response.substring(1)`.  Sending the
         response verbatim as the bearer token fails with 401 -- the leading
         flag character MUST be stripped.

    The remainder is a JWT valid for 24 hours.  It is returned in memory and
    never written to disk, so re-running this script always mints a fresh one.
    """
    raw = put_json(base + "enrapi/login/", load_login())
    token = json.loads(raw)
    if not isinstance(token, str) or not token:
        raise FetchError(f"login returned {token!r}, expected a JSON string")
    flag, jwt = token[0], token[1:]          # <- the substring(1) the app does
    if flag != "Y":
        raise FetchError(f"login flag is {flag!r}, not 'Y' -- authentication "
                         f"failed (the public client credential may have rotated; "
                         f"re-read state.connKey from main.*.bundle.js)")
    if jwt.count(".") != 2:
        raise FetchError("login succeeded but the remainder is not a JWT; the "
                         "response shape may have changed")
    return jwt


def extract(base, jwt, kind, elecdate):
    """GET enrapi/GetExtract/{KIND}/{YYYYMMDD} with the bearer token."""
    url = f"{base}enrapi/GetExtract/{kind}/{elecdate}"
    blob, hdrs = get(url, headers={"Authorization": "Bearer " + jwt})
    ctype = (hdrs.get("Content-Type") or "").split(";")[0].strip().lower()
    disp = hdrs.get("Content-Disposition") or ""
    name = ""
    if "filename=" in disp:
        name = disp.split("filename=", 1)[1].strip().strip('"')
    return url, blob, ctype, name


def check_content(kind, blob, ctype, want_ctype, member_suffix):
    """Verify CONTENT, not just the status code.

    A 200 with an empty or HTML body is the normal failure mode for these
    endpoints between elections, so an empty-but-well-formed response is treated
    as a hard failure here rather than being written out as data.
    """
    if not blob:
        raise FetchError(f"{kind}: empty body (HTTP 200 but zero bytes)")
    if len(blob) < 1024:
        raise FetchError(f"{kind}: body is only {len(blob)} bytes -- too small "
                         f"to be a results extract")
    if blob.lstrip()[:1] == b"<":
        raise FetchError(f"{kind}: body looks like HTML/XML markup, not the "
                         f"expected {want_ctype} payload")
    if ctype != want_ctype:
        raise FetchError(f"{kind}: Content-Type {ctype!r}, expected {want_ctype!r}")

    if member_suffix is None:                      # plain CSV (race level)
        text = blob.decode("utf-8-sig", errors="strict")
        rows = list(csv.reader(io.StringIO(text)))
        if len(rows) < 2:
            raise FetchError(f"{kind}: CSV has no data rows")
        return {"members": None, "rows": len(rows) - 1}

    # Zipped: the zip must actually open, and the member must be a real CSV.
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise FetchError(f"{kind}: response is not a readable zip archive") from None
    bad = zf.testzip()
    if bad:
        raise FetchError(f"{kind}: zip member {bad!r} fails its CRC")
    names = zf.namelist()
    hit = [n for n in names if n.endswith(member_suffix)]
    if not hit:
        raise FetchError(f"{kind}: no member ending {member_suffix!r} in {names}")
    member = hit[0]
    text = zf.read(member).decode("utf-8-sig", errors="strict")
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        raise FetchError(f"{kind}: member {member} has no data rows")
    return {"members": names, "member": member, "rows": len(rows) - 1,
            "header": rows[0], "zip": zf, "text": text}


def check_precinct(info):
    """Extra assertions specific to the precinct extract -- the deliverable."""
    hdr = info["header"][:16]
    if hdr != PRECINCT_HEADER:
        raise FetchError("precinct CSV header changed:\n"
                         f"  got  {hdr}\n  want {PRECINCT_HEADER}")
    n = info["rows"]
    if n < PRECINCT_ROWS_MIN:
        raise FetchError(f"precinct CSV has {n:,} data rows, below the floor of "
                         f"{PRECINCT_ROWS_MIN:,} -- a truncated export, not data")
    if n != PRECINCT_ROWS_SEEN:
        print(f"    note: {n:,} data rows vs {PRECINCT_ROWS_SEEN:,} in the "
              f"2026-11-07 pull (expected to shift at certification; "
              f"re-check OK_build.py's reconciliation)")
    # All five US House races must be present, or this is not a usable pull.
    cds = set()
    for row in csv.reader(io.StringIO(info["text"])):
        if len(row) > 4 and row[4].startswith(
                "FOR UNITED STATES REPRESENTATIVE DISTRICT "):
            cds.add(row[4].rsplit(" ", 1)[1])
    want = {"01", "02", "03", "04", "05"}
    if cds != want:
        raise FetchError(f"US House districts present = {sorted(cds)}, want "
                         f"{sorted(want)}")
    print(f"    all 5 US House district races present")


def write(path, blob):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(blob)
    return path


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("elecdate", help="election date, YYYYMMDD (e.g. 20261103)")
    ap.add_argument("--raw", default=os.path.join(here, "_raw", "OK"),
                    help="raw directory (default BASE/_raw/OK)")
    args = ap.parse_args()

    ed = args.elecdate
    if not (len(ed) == 8 and ed.isdigit()):
        ap.error("elecdate must be 8 digits, YYYYMMDD")

    raw = os.path.abspath(args.raw)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap = os.path.join(raw, "snapshots", f"{ed}_{stamp}")
    os.makedirs(snap, exist_ok=True)

    print(f"OK fetch  election {ed}  snapshot {snap}")
    print(f"  config  {CONFIG_URL}")
    base = api_base()
    print(f"  api base (config[{CONFIG_PROD_INDEX}])  {base}")
    jwt = login(base)                       # fresh 24h token, never persisted
    print(f"  login   PUT {base}enrapi/login/  -> flag 'Y' stripped, JWT ok "
          f"({len(jwt)} chars, not recorded)")

    manifest = {"state": "OK", "elecdate": ed, "retrieved_utc": stamp,
                "api_base": base, "config_url": CONFIG_URL, "files": []}
    canon = []

    # Serial, one endpoint at a time -- this is a small public results service.
    for kind, want_ctype, member_suffix in KINDS:
        url, blob, ctype, name = extract(base, jwt, kind, ed)
        print(f"  {kind:<6} {len(blob):>10,} bytes  {ctype:<18} {name}")
        info = check_content(kind, blob, ctype, want_ctype, member_suffix)
        if kind == "PLCSV":
            check_precinct(info)
        print(f"    content ok: {info['rows']:,} data rows"
              + (f"  member {info['member']}" if info.get("member") else ""))

        fname = name or f"{ed}_{kind}"
        write(os.path.join(snap, fname), blob)
        manifest["files"].append(
            {"kind": kind, "url": url, "filename": fname, "bytes": len(blob),
             "content_type": ctype, "data_rows": info["rows"],
             "zip_members": info.get("members")})

        # Canonical copies at the stable paths OK_build.py reads.
        canon.append((os.path.join(raw, fname), blob))
        if member_suffix is not None:
            canon.append((os.path.join(raw, "extract", info["member"]),
                          info["zip"].read(info["member"])))

    # Census county file: static authority for the FIPS codes. Cached.
    census = os.path.join(raw, CENSUS_NAME)
    if os.path.exists(census) and os.path.getsize(census) > 100000:
        print(f"  census  cached {CENSUS_NAME}")
    else:
        blob, _ = get(CENSUS_URL)
        if b"\nOK|40|001|" not in blob:
            raise FetchError("census county file missing the OK|40|001 row")
        write(census, blob)
        print(f"  census  {len(blob):,} bytes  {CENSUS_NAME}")
    shutil.copy2(census, os.path.join(snap, CENSUS_NAME))

    # Everything verified before anything canonical is replaced.
    for path, blob in canon:
        write(path, blob)
        print(f"  -> {os.path.relpath(path, raw)}")

    with open(os.path.join(snap, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    print(f"\nsnapshot kept at {snap}")
    print(f"next: python3 -I OK_build.py {raw} {here}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FetchError as e:
        print(f"\nFETCH FAILED: {e}", file=sys.stderr)
        sys.exit(1)
