#!/usr/bin/env python3
"""Re-runnable fetch of Idaho 2026 precinct-level results into _raw/ID/.

    python3 -I ID_fetch.py nov2026
    python3 -I ID_fetch.py nov2026 --out /path/to/_raw/ID --no-locality

Idaho's Secretary of State publishes election night / canvass results through an
Enhanced Voting deployment at results.voteidaho.gov.  Precinct detail arrives as
a REPUBLISH OF THE SAME CDN URL rather than as a new file (the Utah pattern), so
re-running this script is the whole of the post-canvass re-run.  Idaho Code
section 34-1211 puts the State Board of Canvassers within 21 days of the general
election, i.e. by 2026-11-24.

Standard library only.  All requests are serial.  Nothing is overwritten: every
run writes a timestamped snapshot, and the canonical build input is replaced only
when its content actually changed (and the superseded copy is kept).

TWO ENFORCED FACTS, both of which otherwise read as "Idaho publishes nothing"
-----------------------------------------------------------------------------
1. The jurisdiction's `mediaExportPath` is NULL, yet the bulk export exists at
   the conventional path anyway.  Per the Rhode Island finding a null
   mediaExportPath means "no bulk export, walk the ballot-item API instead";
   here that inference is wrong.  Probe
   /cdn/results/<shortName>/export-<publicElectionId>.json UNCONDITIONALLY.
   CASE MATTERS: /cdn/results/id/export-nov2026.json serves 8.2 MB;
   /cdn/results/Idaho/export-nov2026.json 404s.

2. The jurisdiction shortName is `id`, NOT `Idaho`.  It is taken from where the
   site root redirects (results.voteidaho.gov/ -> /results/public/id).
   /api/jurisdictions/Idaho returns a well-formed all-null stub with
   `elections: []`, which looks exactly like "this state has no elections".

Both facts are asserted, not assumed, so that a platform change breaks the run
loudly instead of producing a silent false negative.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HOST = "https://results.voteidaho.gov"
API = HOST + "/results/public/api"

# The root redirect is the authority for the jurisdiction shortName.
ROOT = HOST + "/"
EXPECTED_SHORTNAME = "id"
# The plausible-but-wrong title-case jurisdiction name; asserted to be a stub.
DECOY_JURISDICTION = "Idaho"

STATE_FIPS = "16"
N_COUNTIES = 44
N_DISTRICTS = 2
HOUSE_ITEM_PREFIX = "usrep"
HOUSE_CONTEST_NAME = "United States Representative District {}"

# Official structured artifacts, by the 2024 precedent.  All four 404 as of
# 2026-11-07.  The XLSX is the preferred artifact under the no-PDF rule and is
# historically the only source carrying what the election night feed drops.
OFFICIAL_PROBES = [
    ("raw_races_general.xlsx",
     "https://archive.sos.idaho.gov/elections/data/results/2026/raw_races_general.xlsx"),
    ("raw_stats_general.xlsx",
     "https://archive.sos.idaho.gov/elections/data/results/2026/raw_stats_general.xlsx"),
    ("2026_general_canvass.pdf",
     "https://archive.sos.idaho.gov/elections/data/results/2026/2026_general_canvass.pdf"),
    ("archive_dashboard",
     "https://archive.voteidaho.gov/results/2026/general/"),
]

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
PAUSE = 1.1  # serial, >= 1 s between requests to the same host (2026-11-26)
PRECINCT_EXCEL = "Summary and Precinct Results Excel"


class Fail(Exception):
    pass


def stamp():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get(url, *, want_json=True, method="GET", allow_redirect=True, timeout=180):
    """Serial fetch.  Returns (status, content_type, bytes_or_None, final_url)."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(
        *([] if allow_redirect else [NoRedirect]))
    req = urllib.request.Request(url, headers=HEADERS, method=method)
    try:
        with opener.open(req, timeout=timeout) as r:
            return (r.status, r.headers.get("Content-Type", ""), r.read(), r.geturl())
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read()
        except Exception:
            pass
        loc = e.headers.get("Location") if e.headers else None
        return (e.code, (e.headers.get("Content-Type", "") if e.headers else ""),
                body, loc or url)
    except Exception as e:                       # DNS, TLS, timeout
        return (0, f"error: {type(e).__name__}: {e}", None, url)
    finally:
        time.sleep(PAUSE)


def jget(url):
    st, ct, body, _ = get(url)
    if st != 200 or body is None:
        raise Fail(f"{url} -> HTTP {st} ({ct})")
    try:
        return json.loads(body)
    except Exception as e:
        raise Fail(f"{url} -> HTTP 200 but not JSON: {e}")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def txt(node):
    """Enhanced Voting localizes most strings as [{languageId, text}]."""
    if node is None:
        return None
    if isinstance(node, str):
        return node
    return "".join(x.get("text") or "" for x in node)


# ---------------------------------------------------------------- fact 2
def resolve_shortname():
    """Take the jurisdiction shortName from the root redirect, then prove that
    the title-case name is the all-null stub it looks like results from."""
    st, ct, _, loc = get(ROOT, want_json=False, allow_redirect=False)
    short = None
    if st in (301, 302, 303, 307, 308) and loc:
        tail = loc.rstrip("/").rsplit("/results/public/", 1)
        if len(tail) == 2 and tail[1] and "/" not in tail[1]:
            short = tail[1]
    if short is None:
        # Some deployments 200 the root and redirect client-side; fall back to
        # following redirects and reading the final URL.
        st2, _, _, final = get(ROOT, want_json=False, allow_redirect=True)
        if "/results/public/" in (final or ""):
            cand = final.rstrip("/").rsplit("/results/public/", 1)[1]
            short = cand.split("/")[0] or None
    if short is None:
        raise Fail(f"could not read a jurisdiction shortName from {ROOT} "
                   f"(status {st}, location {loc!r})")
    if short != EXPECTED_SHORTNAME:
        raise Fail(
            f"ENFORCED FACT 2 BROKEN: root redirect now gives shortName {short!r}, "
            f"expected {EXPECTED_SHORTNAME!r}. Re-derive before trusting any path.")
    if short != short.lower():
        raise Fail(f"shortName {short!r} is not lowercase; the CDN path is "
                   f"case-sensitive and will 404")

    # Prove the decoy is a stub rather than simply assuming it.
    decoy_is_stub = None
    try:
        d = jget(f"{API}/jurisdictions/{DECOY_JURISDICTION}")
        decoy_is_stub = (d.get("shortName") is None
                         and d.get("id") is None
                         and (d.get("elections") or []) == [])
    except Fail:
        decoy_is_stub = "errored"
    if decoy_is_stub is False:
        print(f"  NOTE: /api/jurisdictions/{DECOY_JURISDICTION} is no longer an "
              f"all-null stub. The enforced fact may be stale; shortName {short!r} "
              f"still came from the root redirect, which remains authoritative.")
    return short, decoy_is_stub


# --------------------------------------------------- election, resolved by date
def resolve_election(jur, want_eid):
    """Resolve by DATE, not by id.

    Georgia established that publicElectionIds are assigned by hand and that an
    amended canvass can land as a NEW id on the SAME date.  So: look the
    requested id up, take its date, then re-derive the candidate set from that
    date and shout if a sibling id shares it.
    """
    elections = jur.get("elections") or []
    if not elections:
        raise Fail("jurisdiction record carries elections: [] -- wrong shortName?")
    by_id = {e.get("publicElectionId"): e for e in elections}
    if want_eid not in by_id:
        raise Fail(f"publicElectionId {want_eid!r} not offered. Available: "
                   f"{sorted(k for k in by_id if k)}")
    date = by_id[want_eid].get("electionDate")
    if not date:
        raise Fail(f"election {want_eid!r} carries no electionDate to resolve by")
    siblings = sorted(e["publicElectionId"] for e in elections
                      if e.get("electionDate") == date and e.get("publicElectionId"))
    chosen = want_eid
    if len(siblings) > 1:
        print(f"  !! {len(siblings)} publicElectionIds share electionDate {date}: "
              f"{siblings}")
        print(f"  !! Georgia precedent: an amended canvass can be published as a "
              f"NEW id on the same date. Proceeding with the requested "
              f"{want_eid!r}; inspect the siblings before trusting this run.")
    return chosen, date, siblings


# ---------------------------------------------------------------- fact 1
def fetch_export(short, eid, outdir, manifest):
    """Probe the conventional CDN export path unconditionally."""
    good = f"{HOST}/cdn/results/{short}/export-{eid}.json"
    decoy = f"{HOST}/cdn/results/{short.capitalize()}/export-{eid}.json"

    st, ct, body, _ = get(good, want_json=False)
    manifest["requests"].append({"url": good, "status": st, "content_type": ct,
                                 "bytes": len(body or b"")})
    if st != 200 or not body:
        raise Fail(
            f"ENFORCED FACT 1: the conventional export path returned HTTP {st}.\n"
            f"  {good}\n"
            f"  mediaExportPath is null on this deployment, so this path is the "
            f"only bulk export there is. If it is truly gone, fall back to the "
            f"per-locality ballot-item walk (see fetch_locality below), which "
            f"also carries full precinct detail.")
    # Content-Type, not status: the CDN serves application/octet-stream.
    try:
        exp = json.loads(body)
    except Exception as e:
        raise Fail(f"{good} returned HTTP 200 / {ct} but not JSON: {e}")

    # Case sensitivity is part of fact 1; record it rather than asserting a 404
    # (a future CDN alias making it work is not a failure).
    st2, ct2, _, _ = get(decoy, want_json=False, timeout=60)
    manifest["requests"].append({"url": decoy, "status": st2, "content_type": ct2,
                                 "note": "title-case decoy; expected 404"})
    if st2 == 200:
        print(f"  NOTE: the title-case path {decoy} now also serves. It 404'd in "
              f"the November 2026 pass; the lowercase path is still canonical.")
    else:
        print(f"  case-sensitivity confirmed: title-case path -> HTTP {st2}")
    return exp, body, good


# ------------------------------------------------------- content verification
def verify_export(exp):
    """Verify CONTENT, not status.

    Utah's same-platform export is well-formed, 200, and useless:
    includePrecinctResults is false and every precinctResults array is empty.
    An empty-but-well-formed response is a FAILURE, not a result.
    """
    report = {}
    ipr = exp.get("includePrecinctResults")
    report["includePrecinctResults"] = ipr
    if ipr is False:
        raise Fail(
            "includePrecinctResults is FALSE -- this is the Utah failure mode: a "
            "well-formed 200 with every precinctResults array empty. Precinct "
            "detail is a post-canvass republish of this same URL; re-run after "
            "the State Board of Canvassers meets (Idaho Code 34-1211, by "
            "2026-11-24).")
    if ipr is None:
        print("  includePrecinctResults: key absent (Idaho's export omits it; "
              "Utah's carries it as false). Verifying the arrays directly.")

    local = exp.get("localResults") or []
    if len(local) != N_COUNTIES:
        raise Fail(f"expected {N_COUNTIES} localResults (Idaho counties), "
                   f"got {len(local)}")

    districts, units, votes, empty = set(), set(), 0, []
    for loc in local:
        for item in loc.get("ballotItems") or []:
            iid = item.get("id") or ""
            if not iid.startswith(HOUSE_ITEM_PREFIX):
                continue
            d = iid[len(HOUSE_ITEM_PREFIX):]
            if not d.isdigit():
                continue
            districts.add(int(d))
            for opt in item.get("ballotOptions") or []:
                prs = opt.get("precinctResults")
                if not prs:
                    empty.append((loc.get("name"), iid, opt.get("name")))
                    continue
                for p in prs:
                    units.add((loc.get("id"), iid, p.get("id"), p.get("name")))
                    votes += p.get("voteCount") or 0
    if empty:
        raise Fail(
            f"{len(empty)} US House ballotOptions have an EMPTY precinctResults "
            f"array (e.g. {empty[:3]}). Empty-but-well-formed is a failure.")
    if not units:
        raise Fail("no precinct reporting units found at all")
    if votes <= 0:
        raise Fail(f"precinct-scope vote total is {votes}")
    if districts != set(range(1, N_DISTRICTS + 1)):
        raise Fail(f"expected districts {set(range(1, N_DISTRICTS+1))}, "
                   f"got {sorted(districts)}")

    report.update({
        "n_localResults": len(local),
        "n_precinct_units": len(units),
        "n_districts": len(districts),
        "precinct_scope_votes": votes,
        "empty_precinct_arrays": 0,
    })
    print(f"  content verified: {len(local)} counties, {len(units)} precinct "
          f"units, {votes:,} votes at precinct scope, districts "
          f"{sorted(districts)}")
    return report


def published_totals(exp):
    """The statewide ballotItems are the published district totals: the
    reconciliation target ID_build.py reads back from disk."""
    out = {}
    for item in (exp.get("results") or {}).get("ballotItems") or []:
        iid = item.get("id") or ""
        if not iid.startswith(HOUSE_ITEM_PREFIX):
            continue
        d = iid[len(HOUSE_ITEM_PREFIX):]
        if not d.isdigit():
            continue
        cands = [{"name": o["name"], "party": o["politicalParty"],
                  "votes": o["voteCount"]} for o in item["ballotOptions"]]
        out[str(int(d))] = {
            "contest_id": iid,
            "contest_name": txt(item.get("name")),
            "candidates": cands,
            "total": sum(c["votes"] for c in cands),
        }
    if len(out) != N_DISTRICTS:
        raise Fail(f"expected {N_DISTRICTS} statewide US House contests, "
                   f"got {sorted(out)}")
    return out


# ------------------------------------------------- second scope: locality walk
def fetch_locality(short, eid, jur, outdir, manifest):
    """Walk the per-locality ballot-item API for every county's US House contest.

    This is the Rhode Island route.  It is the independent second scope, and it
    is the ONLY place the source publishes a per-precinct control total
    (breakdownResults[].voteTotal), which is what settles the null-semantics
    question: on Enhanced Voting, Washington found voteCount null means REDACTED
    for precincts under ~10 ballots, while on Tally ENR Missouri found null
    means ZERO.  Both readings reconcile at district level while being wrong per
    precinct, so the question has to be answered against each precinct's own
    published total.  ID_build.py does that from these files.
    """
    locdir = os.path.join(outdir, "locality")
    # Never overwrite an earlier walk (fixed 2026-11-26: before this, a re-run
    # rewrote locality/*.json in place). The previous walk is moved aside
    # whole, so ID_build.py always reads one consistent walk from locality/.
    if os.path.isdir(locdir) and os.listdir(locdir):
        kept = os.path.join(outdir, "snapshots", eid,
                            f"locality.superseded.{stamp()}")
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        shutil.move(locdir, kept)
        print(f"  previous locality walk moved to {os.path.relpath(kept, outdir)}")
    os.makedirs(locdir, exist_ok=True)
    kids = jur.get("childLocalities") or []
    if len(kids) != N_COUNTIES:
        raise Fail(f"expected {N_COUNTIES} childLocalities, got {len(kids)}")

    written, n_items = [], 0
    for i, kid in enumerate(kids, 1):
        csn = kid.get("shortName")
        cname = txt(kid.get("name"))
        if not csn:
            raise Fail(f"childLocality {cname!r} has no shortName")
        data = jget(f"{API}/elections/{csn}/{eid}/data")
        house = []
        for item in data.get("ballotItems") or []:
            nm = txt(item.get("name")) or ""
            if any(nm == HOUSE_CONTEST_NAME.format(d)
                   for d in range(1, N_DISTRICTS + 1)):
                house.append((item["id"], nm))
        if not house:
            raise Fail(f"{cname} ({csn}) lists no US House contest")
        for item_id, nm in house:
            bi = jget(f"{API}/elections/{csn}/{eid}/data/ballot-item/{item_id}")
            b = bi.get("ballotItemWithBreakdown")
            if not b or not (b.get("breakdownResults") or []):
                raise Fail(f"{cname} / {nm}: ballotItemWithBreakdown has no "
                           f"breakdownResults (empty-but-well-formed)")
            path = os.path.join(locdir, f"{csn}.{nm.split()[-1]}.json")
            payload = json.dumps(bi, separators=(",", ":")).encode()
            with open(path, "wb") as fh:
                fh.write(payload)
            written.append(os.path.relpath(path, outdir))
            n_items += 1
        print(f"  [{i:2d}/{len(kids)}] {cname:<22} "
              f"{len(house)} US House contest(s)")
    manifest["locality"] = {"n_counties": len(kids), "n_contests": n_items,
                            "dir": "locality"}
    print(f"  locality walk: {n_items} contests across {len(kids)} counties")
    return written


# -------------------------------------------------- official artifact probing
def probe_official(outdir, manifest):
    print("\nProbing official 2026 artifacts (archive.sos.idaho.gov / "
          "archive.voteidaho.gov):")
    rows = []
    offdir = os.path.join(outdir, "official")
    for label, url in OFFICIAL_PROBES:
        st, ct, body, _ = get(url, want_json=False, timeout=120)
        n = len(body or b"")
        # Check Content-Type, not status: a 200 + text/html for an .xlsx path is
        # a CMS error page, not a spreadsheet.
        html = "html" in (ct or "").lower()
        ok = (st == 200 and n > 0 and not (url.endswith(".xlsx") and html)
              and not (url.endswith(".pdf") and html))
        rows.append({"label": label, "url": url, "status": st,
                     "content_type": ct, "bytes": n, "usable": ok})
        mark = "AVAILABLE" if ok else ("200+HTML (error page)" if st == 200 and html
                                       else f"HTTP {st}")
        print(f"  {label:<26} {mark:<22} {n:>9,} bytes")
        if ok and not url.endswith("/"):
            os.makedirs(offdir, exist_ok=True)
            dest = os.path.join(offdir, f"{stamp()}.{os.path.basename(url)}")
            with open(dest, "wb") as fh:
                fh.write(body)
            rows[-1]["saved"] = os.path.relpath(dest, outdir)
            print(f"    -> saved {os.path.relpath(dest, outdir)}")
        time.sleep(PAUSE)
    manifest["official_probes"] = rows
    usable = [r for r in rows if r["usable"]]
    if usable:
        print("  *** Official artifacts are now live. The XLSX is the preferred "
              "structured artifact under the no-PDF rule and historically "
              "carries what the election night feed drops. Reconcile it against "
              "ID_2026_house_precinct.csv before replacing anything.")
    else:
        print("  none available yet (all four 404'd on 2026-11-07 as well)")
    return rows


# ------------------------------------- the official precinct workbook (11/23)
def fetch_precinct_excel(data, outdir, manifest):
    """Download the "Summary and Precinct Results Excel" report.

    Its blobName carries a GUID that ROTATES, and a superseded GUID keeps
    serving the old bytes with HTTP 200 (SCHEMA.md, WA/VA), so it is re-read
    from this run's /data payload every time and never from an earlier run.
    URL shape: /cdn/results/<jurisdiction.id>/<blobName> (the id is required).
    Saved stamped under official/ so nothing is overwritten; ID_build.py
    --source excel reads the newest one.
    """
    el = data.get("election") or {}
    jid = (data.get("jurisdiction") or {}).get("id")
    reps = [r for c in (el.get("publicReportCategories") or [])
            for r in (c.get("reports") or [])
            if (r.get("reportName") or "") == PRECINCT_EXCEL]
    if not reps:
        print(f"  no {PRECINCT_EXCEL!r} report listed in /data")
        manifest["precinct_excel"] = None
        return None
    if len(reps) > 1:
        raise Fail(f"{len(reps)} reports named {PRECINCT_EXCEL!r}: "
                   f"{[r.get('blobName') for r in reps]}")
    blob = reps[0]["blobName"]
    url = f"{HOST}/cdn/results/{jid}/" + urllib.parse.quote(blob)
    st, ct, body, _ = get(url, want_json=False, timeout=300)
    n = len(body or b"")
    first = (body or b"")[:2]
    print(f"  {blob}: HTTP {st}, {n:,} bytes, {ct}, first bytes {first!r}")
    if st != 200 or first != b"PK":
        raise Fail(f"{url} -> HTTP {st}, first bytes {first!r}: not an xlsx")
    offdir = os.path.join(outdir, "official")
    os.makedirs(offdir, exist_ok=True)
    dest = os.path.join(offdir, f"{stamp()}.{blob}")
    with open(dest, "wb") as fh:
        fh.write(body)
    manifest["precinct_excel"] = {
        "report_name": PRECINCT_EXCEL, "blob_name": blob, "url": url,
        "saved": os.path.relpath(dest, outdir), "sha256": sha(body),
        "bytes": n, "isOfficialResults": el.get("isOfficialResults"),
        "asOf": el.get("asOf"), "publishVersionId": el.get("publishVersionId")}
    print(f"    -> saved {os.path.relpath(dest, outdir)}")
    return dest


# ----------------------------------------------------------------- snapshotting
def place(body, outdir, canonical_name, eid, manifest, is_build_input=False):
    """Snapshot, never overwrite.  Replace the canonical build input only when
    the content actually changed, keeping the superseded copy.

    Only the bulk export feeds ID_build.py; the live /data payload carries
    timestamps and turnout that churn every few minutes, so a change there is
    expected and does not stale the CSV.
    """
    snapdir = os.path.join(outdir, "snapshots", eid)
    os.makedirs(snapdir, exist_ok=True)
    digest = sha(body)
    snap = os.path.join(snapdir, f"{canonical_name[:-5]}.{stamp()}.json")
    with open(snap, "wb") as fh:
        fh.write(body)

    canon = os.path.join(outdir, canonical_name)
    changed, prior = None, None
    if os.path.exists(canon):
        with open(canon, "rb") as fh:
            prior = sha(fh.read())
        changed = prior != digest
        if changed:
            kept = os.path.join(snapdir, f"{canonical_name[:-5]}.superseded."
                                         f"{prior[:12]}.json")
            shutil.copy2(canon, kept)
            shutil.copy2(snap, canon)
            print(f"  CONTENT CHANGED since the last run.\n"
                  f"    was sha256 {prior}\n"
                  f"    now sha256 {digest}\n"
                  f"    previous canonical kept at "
                  f"{os.path.relpath(kept, outdir)}")
            if is_build_input:
                print("    *** re-run ID_build.py -- the CSV is now stale ***")
            else:
                print("    (not a build input: the live /data payload carries "
                      "timestamps and turnout that churn; the CSV is unaffected)")
        else:
            print(f"  unchanged since the last run (sha256 {digest[:16]}...); "
                  f"canonical left byte-identical")
    else:
        shutil.copy2(snap, canon)
        print(f"  created canonical {canonical_name} (sha256 {digest[:16]}...)")

    manifest["artifacts"].append({
        "canonical": canonical_name, "snapshot": os.path.relpath(snap, outdir),
        "sha256": digest, "bytes": len(body),
        "changed_since_last_run": changed, "prior_sha256": prior,
    })
    return changed


def main():
    ap = argparse.ArgumentParser(
        description="Fetch Idaho 2026 precinct results into _raw/ID/.")
    ap.add_argument("public_election_id", nargs="?", default="nov2026",
                    help="Enhanced Voting publicElectionId (default: nov2026). "
                         "Resolved to its electionDate, and siblings sharing "
                         "that date are reported.")
    ap.add_argument("--out", default=None,
                    help="output dir (default: <script dir>/_raw/ID)")
    ap.add_argument("--no-locality", action="store_true",
                    help="skip the per-county ballot-item walk (~89 serial "
                         "requests). The null-semantics check in ID_build.py "
                         "needs those files.")
    ap.add_argument("--no-official", action="store_true",
                    help="skip probing the archive.sos.idaho.gov artifacts")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    outdir = args.out or os.path.join(here, "_raw", "ID")
    os.makedirs(outdir, exist_ok=True)
    eid_arg = args.public_election_id

    manifest = {"state": "ID", "fetched": iso(), "host": HOST,
                "requested_public_election_id": eid_arg,
                "requests": [], "artifacts": []}

    print(f"Idaho 2026 precinct results -> {outdir}")
    print(f"run at {manifest['fetched']}\n")

    print("1. jurisdiction shortName (from the root redirect, enforced fact 2)")
    short, decoy = resolve_shortname()
    print(f"  shortName = {short!r}  (decoy /jurisdictions/{DECOY_JURISDICTION} "
          f"all-null stub: {decoy})")
    manifest["jurisdiction_short_name"] = short
    manifest["decoy_jurisdiction_is_null_stub"] = decoy

    print("\n2. jurisdiction record")
    jur = jget(f"{API}/jurisdictions/{short}")
    mep = jur.get("mediaExportPath")
    manifest["media_export_path"] = mep
    if mep is None:
        print("  mediaExportPath = null  <- enforced fact 1: this does NOT mean "
              "there is no bulk export")
    else:
        print(f"  mediaExportPath = {mep!r} (now populated; the conventional "
              f"path is still probed below)")
    body = json.dumps(jur, separators=(",", ":")).encode()
    place(body, outdir, "jurisdiction-id.json", eid_arg, manifest)

    print("\n3. election, resolved by DATE not id")
    eid, date, siblings = resolve_election(jur, eid_arg)
    print(f"  {eid!r} -> electionDate {date}; ids on that date: {siblings}")
    manifest.update({"public_election_id": eid, "election_date": date,
                     "sibling_ids_same_date": siblings})

    print("\n4. statewide /data (control totals)")
    data = jget(f"{API}/elections/{short}/{eid}/data")
    place(json.dumps(data, separators=(",", ":")).encode(), outdir,
          f"api_elections_{short}_{eid}_data.json", eid, manifest)

    el = data.get("election") or {}
    manifest["isOfficialResults"] = el.get("isOfficialResults")
    manifest["asOf"] = el.get("asOf")
    manifest["publishVersionId"] = el.get("publishVersionId")
    print(f"  isOfficialResults={el.get('isOfficialResults')} asOf={el.get('asOf')} "
          f"publishVersionId={el.get('publishVersionId')}")

    print("\n4b. official precinct workbook (blobName re-read from /data)")
    fetch_precinct_excel(data, outdir, manifest)

    print("\n5. bulk export (conventional CDN path, probed unconditionally)")
    exp, raw, export_url = fetch_export(short, eid, outdir, manifest)
    manifest["export_url"] = export_url
    manifest["export_created_at"] = exp.get("createdAt")
    print(f"  createdAt {exp.get('createdAt')}  electionName "
          f"{exp.get('electionName')!r}")

    print("\n6. content verification (not status)")
    manifest["verification"] = verify_export(exp)

    print("\n7. snapshot")
    changed = place(raw, outdir, f"export-{eid}.json", eid, manifest,
                    is_build_input=True)

    print("\n8. published district totals (ID_build.py reads this back)")
    pt = published_totals(exp)
    tot_doc = {
        "_comment": "Published statewide US House district totals, derived from "
                    "the bulk export's own statewide `results.ballotItems`. "
                    "Regenerated by ID_fetch.py; ID_build.py reconciles the "
                    "precinct rows against this file rather than hard-coded "
                    "numbers.",
        "source": export_url,
        "export_created_at": exp.get("createdAt"),
        "election_name": exp.get("electionName"),
        "election_date": exp.get("electionDate"),
        "public_election_id": eid,
        "retrieved": manifest["fetched"],
        "districts": pt,
    }
    tp = os.path.join(outdir, "ID_published_district_totals.json")
    with open(tp, "w", encoding="utf-8") as fh:
        json.dump(tot_doc, fh, indent=2)
        fh.write("\n")
    for d in sorted(pt, key=int):
        print(f"  CD {d}: {pt[d]['total']:,} votes, "
              f"{len(pt[d]['candidates'])} candidates")

    if args.no_locality:
        print("\n9. locality walk SKIPPED (--no-locality); ID_build.py's "
              "null-semantics check needs those files")
    else:
        print("\n9. per-locality ballot-item walk (second scope; carries each "
              "precinct's own voteTotal)")
        fetch_locality(short, eid, jur, outdir, manifest)

    if not args.no_official:
        probe_official(outdir, manifest)
    else:
        print("\nofficial artifact probe SKIPPED (--no-official)")

    mp = os.path.join(outdir, "ID_fetch_manifest.json")
    with open(mp, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")

    print(f"\nmanifest -> {os.path.relpath(mp, outdir)}")
    if changed:
        print("export content CHANGED: re-run ID_build.py and re-validate.")
    else:
        print("export content unchanged: the existing CSV is still current.")
    print("done.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print(f"\nFETCH FAILED: {e}", file=sys.stderr)
        sys.exit(2)
