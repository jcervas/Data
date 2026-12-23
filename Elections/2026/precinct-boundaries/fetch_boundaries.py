#!/usr/bin/env python3 -I
"""Re-download every official precinct boundary source in this collection.

    python3 -I fetch_boundaries.py                 # every state
    python3 -I fetch_boundaries.py AK IN           # just these
    python3 -I fetch_boundaries.py --no-build      # fetch only, skip the GeoPackage step
    python3 -I fetch_boundaries.py --force         # ignore ETag / Last-Modified / sha256

What it does, per state (SOURCES below is the registry; manifest.csv is
written from it by build_manifest.py):

  file    one URL (or one URL discovered on a landing page). Conditional GET
          with the stored ETag / Last-Modified; a 304, or a 200 whose sha256
          equals the stored one, counts as unchanged and the raw file is left
          alone. A zip stays zipped.
  multi   many files listed on one landing page (Virginia's 133 locality zips).
  arcgis  an ArcGIS FeatureServer / MapServer layer: the layer's ?f=json
          metadata (it carries editingInfo.lastEditDate, the vintage), the
          returnCountOnly total, then f=geojson pages of maxRecordCount rows,
          ordered by the object-id field. The saved feature total must equal
          the server's count or the state fails. If lastEditDate and the count
          are unchanged and every stored page still hashes to its recorded
          sha256, the pages are not re-fetched.

Then ogr2ogr builds <ST>/<ST>_precincts_<vintage>.gpkg from the raw files,
keeping every source attribute and the source CRS.

Rules this script keeps on purpose (do not "simplify" them away):
  * Serial: one request at a time, >= MIN_GAP seconds between requests to the
    same host. Concurrency has produced valid-looking empty data on state hosts.
  * curl, not urllib: some state hosts fingerprint Python's HTTP/TLS stack.
  * TLS verification is never disabled.
  * Status, Content-Type AND the first bytes are checked. A 403, a 429, a
    Cloudflare / Imperva / AWS WAF challenge or a CAPTCHA marks the state
    BLOCKED; it is recorded and never worked around.
  * Downloaded files are untrusted data. This script lives outside the raw
    folders and never executes anything from them; run Python with -I.
"""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys, time
import urllib.parse, zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(ROOT, "_fetch_state.json")
OGR2OGR = "/usr/local/bin/ogr2ogr"
OGRINFO = "/usr/local/bin/ogrinfo"
UA = "Mozilla/5.0 (compatible; precinct-boundaries-fetcher/1.0; research)"
MIN_GAP = 1.2
_last_hit = {}
WARNINGS = []


class Blocked(Exception):
    pass


class FetchError(Exception):
    pass


# ---------------------------------------------------------------- registry
# vintage: literal "YYYY-MM-DD" or a rule: "last_modified" (HTTP header of the
# raw file), "lastEditDate" (ArcGIS editingInfo), "filename:<regex>" (date in
# the discovered file name). vintage_meaning says what that date is.
SOURCES = {
    "AK": dict(kind="file", publisher="Alaska Division of Elections",
               source_name="Alaska election precincts (2023 Final)",
               page="https://www.elections.alaska.gov/",
               url="https://www.elections.alaska.gov/doc/maps/AK_Election_Precincts_2023Final.zip",
               vintage="last_modified",
               vintage_meaning="HTTP Last-Modified of the zip; the file name says it is the 2023 final precinct set"),
    "IN": dict(kind="arcgis", publisher="IndianaMap / Indiana Geographic Information Office (compiled from Indiana General Assembly + Election Division data)",
               source_name="Voting District Boundaries 2026",
               page="https://gisdata.in.gov/server/rest/services/Hosted/Voting_District_Boundaries_2026/FeatureServer",
               url="https://gisdata.in.gov/server/rest/services/Hosted/Voting_District_Boundaries_2026/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate (last edit to the hosted layer)"),
    "LA": dict(kind="file", publisher="Louisiana Legislature, House and Senate redistricting (redist.legis.la.gov)",
               source_name="Louisiana precinct shapefiles",
               page="https://redist.legis.la.gov/default_ShapeFiles2020",
               discover=dict(regex=r'href="(\./2026_Files/[^"]*Precinct Shapefiles \((\d\d-\d\d-\d{4})\)\.zip)"', pick="latest_date"),
               vintage="filename:(\\d\\d-\\d\\d-\\d{4})",
               vintage_meaning="date in the Legislature's file name (precinct geography as of that date)"),
    "MN": dict(kind="arcgis", publisher="Minnesota Secretary of State (hosted by MnGeo)",
               source_name="SoS voting districts (bdry_votingdistricts)",
               page="https://enterprise.gisdata.mn.gov/aghost/rest/services/us_mn_state_sos/bdry_votingdistricts/FeatureServer",
               url="https://enterprise.gisdata.mn.gov/aghost/rest/services/us_mn_state_sos/bdry_votingdistricts/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="the layer has no editingInfo; this is the ModDate in the layer's ArcGIS item metadata (/metadata)"),
    "NC": dict(kind="file", publisher="North Carolina State Board of Elections",
               source_name="SBE precinct shapefile",
               page="https://s3.amazonaws.com/dl.ncsbe.gov/index.html?prefix=ShapeFiles/Precinct/",
               url="https://s3.amazonaws.com/dl.ncsbe.gov/ShapeFiles/Precinct/SBE_PRECINCTS_20260824.zip",
               vintage="2026-08-24", vintage_meaning="date stamped in the SBE file name (precinct set as of 8/24/2026)"),
    "WA": dict(kind="file", publisher="Washington Secretary of State, Elections Division",
               source_name="Statewide precincts, 2026 General",
               page="https://www.sos.wa.gov/elections/data-research/election-data-and-maps/reports-data-and-statistics/precinct-shapefiles",
               url="https://www.sos.wa.gov/sites/default/files/2026-10/Statewide_Precincts_2026General_0.zip",
               vintage="last_modified", vintage_meaning="HTTP Last-Modified of the zip; the file is labeled for the 2026 General"),
    "AR": dict(kind="arcgis", publisher="Arkansas GIS Office",
               source_name="Election Precincts (Polygon) Feature Service",
               page="https://gis.arkansas.gov/product/election-precincts/",
               url="https://gis.arkansas.gov/arcgis/rest/services/FEATURESERVICES/Boundaries/FeatureServer/11",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate"),
    "DE": dict(kind="arcgis", publisher="Delaware FirstMap (Office of State Planning Coordination / Department of Elections boundaries)",
               source_name="DE Political Boundaries: Election Districts",
               page="https://enterprise.firstmap.delaware.gov/arcgis/rest/services/Boundaries/DE_Political_Boundaries/FeatureServer",
               url="https://enterprise.firstmap.delaware.gov/arcgis/rest/services/Boundaries/DE_Political_Boundaries/FeatureServer/0",
               vintage="2023-11", vintage_meaning="the service description's stated vintage (November 2023 political boundaries); the layer has no editingInfo"),
    "KY": dict(kind="arcgis", publisher="Kentucky State Board of Elections with the Kentucky Division of Geographic Information",
               source_name="Voting Precinct Boundaries in Kentucky (Ky_SBE_VTD_Boundaries_WM)",
               page="https://services3.arcgis.com/ghsX9CKghMvyYjBU/arcgis/rest/services/Ky_SBE_VTD_Boundaries_WM/FeatureServer",
               url="https://services3.arcgis.com/ghsX9CKghMvyYjBU/arcgis/rest/services/Ky_SBE_VTD_Boundaries_WM/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate. Replaces the kygisserver Ky_Districts_Identify MapServer, which serves attributes with null geometry (checked 12/1/2026); same 3,194 precincts and fields"),
    "HI": dict(kind="arcgis", publisher="Hawaii State Office of Elections (served by the Hawaii Statewide GIS Program)",
               source_name="Election Precincts - 2024",
               page="https://geodata.hawaii.gov/arcgis/rest/services/AdminBnd/MapServer",
               url="https://geodata.hawaii.gov/arcgis/rest/services/AdminBnd/MapServer/13",
               vintage="2024-05", vintage_meaning="layer description: 'Voting Precincts in Hawaii for 2024 elections. Source: State Office of Elections, May, 2024'; no editingInfo. 2024 lines, not 2026"),
    "MA": dict(kind="file", publisher="MassGIS (Bureau of Geographic Information), from Secretary of the Commonwealth precinct data",
               source_name="MassGIS 2022 Wards and Precincts",
               page="https://www.mass.gov/info-details/massgis-data-2022-wards-and-precincts",
               url="https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov/shapefiles/state/wardsprecincts2022_poly.zip",
               vintage="last_modified", vintage_meaning="HTTP Last-Modified of the zip; the layer is the 2022 ward and precinct set drawn after the 2021 redistricting"),
    "MD": dict(kind="arcgis", publisher="Maryland State Board of Elections, aggregated by the Maryland Department of Planning",
               source_name="Maryland Precincts 2026",
               page="https://mdgeodata.md.gov/imap/rest/services/Boundaries/MD_ElectionBoundaries/FeatureServer",
               url="https://mdgeodata.md.gov/imap/rest/services/Boundaries/MD_ElectionBoundaries/FeatureServer/2",
               vintage="max:DATE_AGGREGATED", vintage_meaning="latest DATE_AGGREGATED value in the layer (when MDP last aggregated a county's precincts); no editingInfo"),
    "MI": dict(kind="arcgis", publisher="Michigan Department of State, Bureau of Elections (ArcGIS Online)",
               source_name="2026 Voting Precincts",
               page="https://services3.arcgis.com/dxRQUfTDNtfqZ301/arcgis/rest/services/VotingPrecinct/FeatureServer",
               url="https://services3.arcgis.com/dxRQUfTDNtfqZ301/arcgis/rest/services/VotingPrecinct/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate"),
    "MT": dict(kind="file", publisher="Montana State Library, Montana Spatial Data Infrastructure",
               source_name="Montana Voting Precincts (shapefile)",
               page="https://ftpgeoinfo.msl.mt.gov/data/Spatial/MSDI/AdministrativeBoundaries/",
               url="https://ftpgeoinfo.msl.mt.gov/data/Spatial/MSDI/AdministrativeBoundaries/MontanaVotingPrecincts_shp.zip",
               vintage="last_modified", vintage_meaning="HTTP Last-Modified of the zip"),
    "ND": dict(kind="arcgis", publisher="North Dakota GIS Hub / Secretary of State",
               source_name="NDGISHUB Voter Precincts (2026 precinct parts)",
               page="https://services1.arcgis.com/GOcSXpzwBHyk2nog/arcgis/rest/services/NDGISHUB_Voter_Precincts/FeatureServer",
               url="https://services1.arcgis.com/GOcSXpzwBHyk2nog/arcgis/rest/services/NDGISHUB_Voter_Precincts/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate"),
    "SC": dict(kind="file", publisher="South Carolina Revenue and Fiscal Affairs Office",
               source_name="2025 precincts (statewide)",
               page="https://rfa.sc.gov/resources/mapping/jurisdictional-maps/sc-voting-precincts",
               url="https://rfa.sc.gov/media/10668", name="2025Precincts.zip",
               vintage="max:EffectiveD", vintage_meaning="latest EffectiveD in the layer (effective date of the newest precinct act it reflects); the shapefile members are dated 8/25/2025 and the zip was posted under /2025-12/"),
    "UT": dict(kind="arcgis", publisher="Utah Lieutenant Governor, Office of Elections (VISTA ballot areas)",
               source_name="VistaBallotAreas",
               page="https://services1.arcgis.com/99lidPhWCzftIe9K/ArcGIS/rest/services/VistaBallotAreas/FeatureServer",
               url="https://services1.arcgis.com/99lidPhWCzftIe9K/ArcGIS/rest/services/VistaBallotAreas/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate"),
    "VA": dict(kind="multi", publisher="Virginia Department of Elections",
               source_name="Precinct shapefiles by locality (133 zips)",
               page="https://www.elections.virginia.gov/casting-a-ballot/redistricting/gis/",
               discover=dict(regex=r'href="(/media/redistricting/gis/-zip-files/[^"]+\.zip)"', expect=133),
               vintage="max_last_modified", vintage_meaning="latest HTTP Last-Modified among the 133 locality zips (file names carry 2026 stamps where a locality was updated)"),
    "WI": dict(kind="arcgis", publisher="Wisconsin Legislative Technology Services Bureau (LTSB)",
               source_name="WI Municipal Wards, July 2026",
               page="https://services1.arcgis.com/FDsAtKBk8Hy4cAH0/arcgis/rest/services/WI_Municipal_Wards_July/FeatureServer",
               url="https://services1.arcgis.com/FDsAtKBk8Hy4cAH0/arcgis/rest/services/WI_Municipal_Wards_July/FeatureServer/0",
               vintage="lastEditDate", vintage_meaning="ArcGIS editingInfo.lastEditDate (the July 2026 ward collection)"),
    "CA": dict(kind="file", publisher="Statewide Database (UC Berkeley Law), California's redistricting database",
               source_name="Statewide mprec (merged precincts), June 2026 primary, v01",
               page="https://statewidedatabase.org/election.html",
               url="https://statewidedatabase.org/pub/data/P26/state/mprec_state_p26_v01_shp.zip",
               vintage="2026-06-02", vintage_meaning="PRIMARY vintage: precincts consolidated for the June 2, 2026 primary (not the November general); file Last-Modified recorded separately"),
    "TX": dict(kind="ckan", publisher="Texas Legislative Council (Capitol Data Portal)",
               source_name="Precincts26P (2026 primary election precincts)",
               page="https://data.capitol.texas.gov/dataset/precincts",
               api="https://data.capitol.texas.gov/api/3/action/package_show?id=precincts",
               resource_name="Precincts26P.zip",
               vintage="2026-03-03", vintage_meaning="PRIMARY vintage: precincts used for the March 3, 2026 primary; TLC posted the file 7/15/2026"),
}
ORDER = ["AK", "IN", "LA", "MN", "NC", "WA", "AR", "DE", "KY", "MD", "MI", "MT",
         "ND", "SC", "UT", "VA", "WI", "CA", "TX", "HI", "MA"]


# ---------------------------------------------------------------- http
def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _throttle(url):
    host = urllib.parse.urlsplit(url).hostname
    gap = time.time() - _last_hit.get(host, 0)
    if gap < MIN_GAP:
        time.sleep(MIN_GAP - gap)
    _last_hit[host] = time.time()


CHALLENGE = re.compile(rb"(cf-chl|challenge-platform/h/|Just a moment|Attention Required|"
                       rb"_Incapsula_Resource|Incapsula incident|captcha|awswaf|Request unsuccessful)", re.I)


def get(url, dest, expect, headers=None, compressed=False, timeout=3600):
    """One GET with curl. Returns dict(status, ctype, size, headers, url).

    expect: 'zip' | 'json' | 'html' -- what the first bytes must look like.
    Raises Blocked for refusals / challenges, FetchError for anything else odd.
    """
    _throttle(url)
    hdr_path = dest + ".hdr"
    cmd = ["curl", "-sS", "-L", "--max-redirs", "5", "-A", UA,
           "--connect-timeout", "30", "--max-time", str(timeout),
           "-o", dest, "-D", hdr_path,
           "-w", "%{http_code}\t%{content_type}\t%{size_download}\t%{url_effective}"]
    if compressed:
        cmd.append("--compressed")
    for k, v in (headers or {}).items():
        cmd += ["-H", f"{k}: {v}"]
    cmd.append(url)
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        for f in (dest, hdr_path):
            if os.path.exists(f):
                os.remove(f)
        raise FetchError(f"curl exit {p.returncode} for {url}: {p.stderr.strip()[:300]}")
    status, ctype, size, eff = p.stdout.split("\t")
    status = int(status)
    # headers of the LAST response in a redirect chain
    raw = open(hdr_path, encoding="latin-1").read()
    os.remove(hdr_path)
    blocks = [b for b in re.split(r"\r?\n\r?\n", raw) if b.strip()]
    hdrs = {}
    for line in (blocks[-1].splitlines()[1:] if blocks else []):
        if ":" in line:
            k, v = line.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    info = dict(status=status, ctype=ctype, size=int(size), headers=hdrs, url=eff)
    print(f"    GET {status} {ctype or '-'} {size}B {url}", flush=True)
    if status == 304:
        if os.path.exists(dest):
            os.remove(dest)
        return info
    head = b""
    if os.path.exists(dest):
        with open(dest, "rb") as fh:
            head = fh.read(4096)
    if status in (401, 403, 405, 429) or "cf-mitigated" in hdrs or \
            (status >= 400 and CHALLENGE.search(head)):
        raise Blocked(f"HTTP {status} {hdrs.get('server', '')} cf-mitigated={hdrs.get('cf-mitigated')} at {url}")
    if status != 200:
        raise FetchError(f"HTTP {status} at {url}")
    if expect not in ("html", "xml") and CHALLENGE.search(head) and not head.startswith(b"PK"):
        raise Blocked(f"challenge page served with 200 at {url}")
    if expect == "zip" and not head.startswith(b"PK\x03\x04"):
        raise FetchError(f"expected a zip, got {ctype} starting {head[:40]!r} at {url}")
    if expect == "json" and not head.lstrip()[:1] in (b"{", b"["):
        raise FetchError(f"expected JSON, got {ctype} starting {head[:40]!r} at {url}")
    if expect in ("html", "xml") and b"<" not in head:
        raise FetchError(f"expected HTML, got {ctype} at {url}")
    return info


def get_json(url, dest):
    info = get(url, dest, "json", compressed=True)
    with open(dest, encoding="utf-8") as fh:
        d = json.load(fh)
    if isinstance(d, dict) and "error" in d:
        raise FetchError(f"ArcGIS error at {url}: {d['error']}")
    return d, info


# ---------------------------------------------------------------- fetchers
def fetch_file(st, url, raw_dir, prev, force, name=None):
    """Conditional GET of one file into raw_dir. Returns the file record."""
    name = name or os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(url).path))
    if not os.path.splitext(name)[1]:
        name += ".zip"
    final = os.path.join(raw_dir, name)
    old = (prev or {}).get(name)
    headers = {}
    if old and os.path.exists(final) and not force:
        if old.get("etag"):
            headers["If-None-Match"] = old["etag"]
        if old.get("last_modified"):
            headers["If-Modified-Since"] = old["last_modified"]
    tmp = final + ".part"
    info = get(url, tmp, "zip", headers=headers)
    if info["status"] == 304:
        rec = dict(old)
        rec["checked"] = now_utc()
        rec["changed"] = False
        return name, rec
    digest = sha256(tmp)
    if old and os.path.exists(final) and old.get("sha256") == digest and not force:
        os.remove(tmp)
        changed = False
        retrieved = old["retrieved"]
    else:
        os.replace(tmp, final)
        changed = True
        retrieved = now_utc()
    with zipfile.ZipFile(final) as z:   # integrity check only; nothing is extracted here
        bad = z.testzip()
        if bad:
            raise FetchError(f"corrupt member {bad} in {final}")
    rec = dict(url=url, final_url=info["url"], etag=info["headers"].get("etag"),
               last_modified=info["headers"].get("last-modified"),
               content_type=info["ctype"], size=os.path.getsize(final), sha256=digest,
               retrieved=retrieved, checked=now_utc(), changed=changed)
    return name, rec


def discover(src, scratch):
    page = os.path.join(scratch, "page.html")
    get(src["page"], page, "html")
    html = open(page, encoding="utf-8", errors="replace").read()
    os.remove(page)
    rx = re.compile(src["discover"]["regex"])
    hits = rx.findall(html)
    if not hits:
        raise FetchError(f"no link matching {rx.pattern} on {src['page']}")
    if src["discover"].get("pick") == "latest_date":
        def key(h):
            m, d, y = h[1].split("-")
            return (y, m, d)
        hits = sorted(set(hits), key=key)
        return [urllib.parse.urljoin(src["page"], urllib.parse.quote(hits[-1][0], safe="/:.()-_"))]
    links = sorted(set(h if isinstance(h, str) else h[0] for h in hits))
    exp = src["discover"].get("expect")
    if exp and len(links) != exp:
        raise FetchError(f"expected {exp} links on {src['page']}, found {len(links)}")
    return [urllib.parse.urljoin(src["page"], l) for l in links]


def fetch_ckan(src, raw_dir, prev, force, scratch):
    meta, _ = get_json(src["api"], os.path.join(scratch, "ckan.json"))
    os.remove(os.path.join(scratch, "ckan.json"))
    res = [r for r in meta["result"]["resources"] if r.get("name") == src["resource_name"]]
    if len(res) != 1:
        raise FetchError(f"resource {src['resource_name']} not found exactly once")
    newer = sorted(r["name"] for r in meta["result"]["resources"]
                   if re.match(r"Precincts26[^P]", r.get("name") or ""))
    if newer:
        print(f"    NOTE: newer 2026 precinct resource(s) on the portal: {newer}")
    r = res[0]
    name, rec = fetch_file("TX", r["url"], raw_dir, prev, force, name=src["resource_name"])
    rec["ckan_last_modified"] = r.get("last_modified") or r.get("created")
    rec["ckan_newer_resources"] = newer
    return name, rec


def fetch_arcgis(st, src, raw_dir, prev, force):
    url = src["url"]
    os.makedirs(raw_dir, exist_ok=True)
    tmpdir = raw_dir + ".tmp"
    if os.path.exists(tmpdir):
        shutil.rmtree(tmpdir)
    os.makedirs(tmpdir)
    meta, minfo = get_json(url + "?f=json", os.path.join(tmpdir, "layer_metadata.json"))
    cnt, _ = get_json(url + "/query?where=1%3D1&returnCountOnly=true&f=json",
                      os.path.join(tmpdir, "count.json"))
    total = int(cnt["count"])
    page = int(meta.get("maxRecordCount") or 1000)
    oid = meta.get("objectIdField") or next(
        (f["name"] for f in meta.get("fields", []) if f.get("type") == "esriFieldTypeOID"), "OBJECTID")
    led = (meta.get("editingInfo") or {}).get("lastEditDate")
    old = prev or {}
    oldmeta = old.get("_layer", {})
    pages_ok = old and all(
        os.path.exists(os.path.join(raw_dir, n)) and sha256(os.path.join(raw_dir, n)) == r["sha256"]
        for n, r in old.items() if n.startswith("page_"))
    if (not force and led and oldmeta.get("lastEditDate") == led and
            oldmeta.get("count") == total and pages_ok):
        shutil.rmtree(tmpdir)
        print(f"    unchanged: lastEditDate {led}, {total} features")
        for r in old.values():
            r["checked"] = now_utc()
            r["changed"] = False
        return old
    supports_paging = (meta.get("advancedQueryCapabilities") or {}).get("supportsPagination", True)
    if not supports_paging:
        raise FetchError(f"{url} does not support resultOffset paging")
    saved, offset, i = 0, 0, 0
    files = {}
    while offset < total:
        q = urllib.parse.urlencode(dict(where="1=1", outFields="*", f="geojson",
                                        orderByFields=f"{oid} ASC",
                                        resultOffset=offset, resultRecordCount=page))
        name = f"page_{i:04d}.geojson"
        dest = os.path.join(tmpdir, name)
        # A 5xx on a page is retried (serially, with backoff), then the page
        # size is halved: some servers time out building a big GeoJSON page.
        for attempt in range(4):
            try:
                d, info = get_json(f"{url}/query?{q}", dest)
                break
            except FetchError as e:
                if not re.search(r"HTTP 5\d\d|curl exit 28", str(e)) or attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
                if attempt >= 1 and page > 100:
                    page //= 2
                    print(f"    page size reduced to {page}")
                q = urllib.parse.urlencode(dict(where="1=1", outFields="*", f="geojson",
                                                orderByFields=f"{oid} ASC",
                                                resultOffset=offset, resultRecordCount=page))
        n = len(d.get("features", []))
        if n == 0:
            raise FetchError(f"empty page at offset {offset} of {total}")
        saved += n
        files[name] = dict(url=f"{url}/query?{q}", content_type=info["ctype"],
                           size=os.path.getsize(dest), sha256=sha256(dest),
                           retrieved=now_utc(), n_features=n)
        offset += n
        i += 1
    if saved != total:
        raise FetchError(f"saved {saved} features but returnCountOnly says {total}")
    # verify unique object ids across pages
    ids = set()
    for name in files:
        with open(os.path.join(tmpdir, name), encoding="utf-8") as fh:
            for ft in json.load(fh)["features"]:
                ids.add(ft.get("id", (ft.get("properties") or {}).get(oid)))
    if len(ids) != total:
        raise FetchError(f"{len(ids)} distinct object ids for {total} features (paging overlap)")
    moddate = None
    if meta.get("hasMetadata"):
        # The item's ISO/FGDC metadata; its ModDate is the only date some
        # layers carry when editingInfo is absent (MN).
        mx = os.path.join(tmpdir, "layer_metadata.xml")
        try:
            get(url + "/metadata", mx, "xml")
            m = re.search(r"<ModDate>(\d{8})</ModDate>", open(mx, encoding="utf-8", errors="replace").read())
            moddate = m.group(1) if m else None
            files["layer_metadata.xml"] = dict(url=url + "/metadata", content_type="text/xml",
                                               size=os.path.getsize(mx), sha256=sha256(mx), retrieved=now_utc())
        except FetchError as e:
            print(f"    (no item metadata: {e})")
            if os.path.exists(mx):
                os.remove(mx)
    for name in ("layer_metadata.json", "count.json"):
        p = os.path.join(tmpdir, name)
        files[name] = dict(url=url + ("?f=json" if name.startswith("layer") else "/query?where=1%3D1&returnCountOnly=true&f=json"),
                           content_type="application/json", size=os.path.getsize(p),
                           sha256=sha256(p), retrieved=now_utc())
    changed = sorted(n for n in files if (old.get(n) or {}).get("sha256") != files[n]["sha256"])
    for n in files:
        files[n]["changed"] = n in changed
        files[n]["checked"] = now_utc()
    # swap in: remove stale pages, move new files
    for n in os.listdir(raw_dir):
        if n.startswith("page_") or n in ("layer_metadata.json", "count.json", "layer_metadata.xml"):
            os.remove(os.path.join(raw_dir, n))
    for n in os.listdir(tmpdir):
        os.replace(os.path.join(tmpdir, n), os.path.join(raw_dir, n))
    os.rmdir(tmpdir)
    files["_layer"] = dict(lastEditDate=led, metadataModDate=moddate, count=total, maxRecordCount=page, objectIdField=oid,
                           wkid=((meta.get("extent") or {}).get("spatialReference") or {}).get("latestWkid")
                           or ((meta.get("extent") or {}).get("spatialReference") or {}).get("wkid"))
    print(f"    saved {saved} = count {total} in {i} pages; changed files: {len(changed)}")
    return files


# ---------------------------------------------------------------- build
def ogr_layers(path):
    p = subprocess.run([OGRINFO, "-ro", "-so", "-json", path], capture_output=True, text=True)
    if p.returncode != 0:
        raise FetchError(f"ogrinfo failed on {path}: {p.stderr[:300]}")
    return json.loads(p.stdout)


def zip_vector_paths(zpath):
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
    shps = [n for n in names if n.lower().endswith(".shp") and "__macosx" not in n.lower()]
    gdbs = sorted({n.split(".gdb/")[0] + ".gdb" for n in names if ".gdb/" in n.lower()})
    return shps, gdbs


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if p.returncode != 0:
        raise FetchError(f"{' '.join(cmd[:6])} ... failed: {p.stderr.strip()[:800]}")
    if p.stderr.strip():
        warn = [l for l in p.stderr.splitlines() if l.strip()]
        WARNINGS.extend(warn)
        print(f"    ogr warnings: {len(warn)}; first: ...{warn[0][-220:]}")
    return p


def vintage_of(st, src, recs):
    v = src["vintage"]
    files = {n: r for n, r in recs.items() if not n.startswith("_")}
    if v == "last_modified":
        lm = next(iter(files.values()))["last_modified"]
        return datetime.datetime.strptime(lm, "%a, %d %b %Y %H:%M:%S GMT").strftime("%Y-%m-%d")
    if v == "max_last_modified":
        return max(datetime.datetime.strptime(r["last_modified"], "%a, %d %b %Y %H:%M:%S GMT")
                   for r in files.values()).strftime("%Y-%m-%d")
    if v == "lastEditDate":
        t = recs["_layer"].get("lastEditDate")
        if t:
            return datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
        md = recs["_layer"].get("metadataModDate")
        if md:
            return f"{md[:4]}-{md[4:6]}-{md[6:]}"
        raise FetchError("layer has neither editingInfo.lastEditDate nor a metadata ModDate; set a literal vintage")
    if v.startswith("filename:"):
        m = re.search(v.split(":", 1)[1], next(iter(files)))
        mm, dd, yy = m.group(1).split("-")
        return f"{yy}-{mm}-{dd}"
    if v.startswith("max:"):
        return None  # resolved after the build from the attribute
    return v


def build_gpkg(st, src, recs):
    sdir = os.path.join(ROOT, st)
    raw = os.path.join(sdir, "raw")
    layer = f"{st}_precincts"
    tmp = os.path.join(sdir, f".{st}_build.gpkg")
    del WARNINGS[:]
    if os.path.exists(tmp):
        os.remove(tmp)
    files = sorted(n for n in recs if not n.startswith("_"))
    build = {}
    if src["kind"] == "arcgis":
        # Merge the pages into one FeatureCollection first (outside raw/), so the
        # GeoJSON driver infers each field's type from ALL features; appending
        # page by page let page 1 fix a real-valued field as integer.
        pages = [n for n in files if n.startswith("page_")]
        scratch = os.path.join(ROOT, "_scratch")
        os.makedirs(scratch, exist_ok=True)
        merged = os.path.join(scratch, f"{st}_merged.geojson")
        feats = []
        for n in pages:
            with open(os.path.join(raw, n), encoding="utf-8") as fh:
                feats.extend(json.load(fh)["features"])
        with open(merged, "w", encoding="utf-8") as fh:
            json.dump({"type": "FeatureCollection", "features": feats}, fh)
        del feats
        run([OGR2OGR, "-f", "GPKG", tmp, merged, "-nln", layer, "-nlt", "PROMOTE_TO_MULTI"])
        os.remove(merged)
        build["inputs"] = f"{len(pages)} GeoJSON pages merged (served in EPSG:4326 by the ArcGIS f=geojson endpoint)"
    elif src["kind"] == "multi":
        srs_seen = {}
        first = True
        for n in files:
            zp = os.path.join(raw, n)
            shps, gdbs = zip_vector_paths(zp)
            if len(shps) != 1:
                raise FetchError(f"{n}: expected one .shp, found {shps}")
            vpath = f"/vsizip/{zp}/{shps[0]}"
            info = ogr_layers(vpath)
            lyr = info["layers"][0]
            wkt = (lyr["geometryFields"][0].get("coordinateSystem") or {}).get("projjson", {})
            name = wkt.get("name", "unknown")
            srs_seen.setdefault(name, []).append(n)
            locality = re.sub(r"(_\d{8})?\.zip$", "", n)
            sql = f"SELECT *, '{locality}' AS locality, '{n}' AS source_zip FROM \"{lyr['name']}\""
            cmd = [OGR2OGR, "-f", "GPKG", tmp, vpath, "-nln", layer, "-nlt", "PROMOTE_TO_MULTI",
                   "-dialect", "OGRSQL", "-sql", sql]
            if not first:
                cmd[1:1] = ["-append", "-update"]
                cmd += ["-addfields"]
            if build.get("target_srs"):
                cmd += ["-t_srs", build["target_srs"]]
            run(cmd)
            if first:
                build["target_srs"] = "EPSG:" + str(
                    (ogr_layers(tmp)["layers"][0]["geometryFields"][0].get("coordinateSystem") or {})
                    .get("projjson", {}).get("id", {}).get("code", ""))
                if build["target_srs"] == "EPSG:":
                    build["target_srs"] = vpath   # fall back to the first file's own SRS
                first = False
        build["inputs"] = f"{len(files)} locality shapefiles; source CRSs: " + "; ".join(
            f"{k}: {len(v)}" for k, v in srs_seen.items())
        build["srs_variants"] = {k: len(v) for k, v in srs_seen.items()}
    else:
        zp = os.path.join(raw, files[0])
        shps, gdbs = zip_vector_paths(zp)
        if gdbs:
            vpath = f"/vsizip/{zp}/{gdbs[0]}"
        elif len(shps) == 1:
            vpath = f"/vsizip/{zp}/{shps[0]}"
        else:
            raise FetchError(f"{files[0]}: shapefiles {shps}, gdbs {gdbs}; choose one in the registry")
        build["inputs"] = vpath.split("/vsizip/")[1].replace(ROOT + "/", "")
        run([OGR2OGR, "-f", "GPKG", tmp, vpath, "-nln", layer, "-nlt", "PROMOTE_TO_MULTI"])
    info = ogr_layers(tmp)["layers"][0]
    cs = info["geometryFields"][0].get("coordinateSystem") or {}
    pj = cs.get("projjson", {})
    crs = f"{pj.get('id', {}).get('authority', '')}:{pj.get('id', {}).get('code', '')} {pj.get('name', '')}".strip()
    if crs.startswith(":"):
        crs = pj.get("name", "unknown (no authority code)")
    vintage = vintage_of(st, src, recs)
    if vintage is None:
        field = src["vintage"].split(":", 1)[1]
        p = run([OGRINFO, "-ro", "-q", tmp, "-sql", f"SELECT MAX({field}) AS v FROM {layer}"])
        m = re.search(r"v \([^)]*\) = (\S+)", p.stdout)
        val = m.group(1) if m else ""
        if val.isdigit() and len(val) >= 11:      # ArcGIS GeoJSON writes dates as epoch ms
            val = datetime.datetime.fromtimestamp(int(val) / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
        if re.fullmatch(r"\d{8}", val):
            val = f"{val[:4]}-{val[4:6]}-{val[6:]}"
        vintage = val.replace("/", "-")[:10] if val else "unknown"
    out = os.path.join(sdir, f"{st}_precincts_{vintage}.gpkg")
    for n in os.listdir(sdir):
        if re.match(rf"{st}_precincts_.*\.gpkg$", n) and n != os.path.basename(out):
            os.remove(os.path.join(sdir, n))
    os.replace(tmp, out)
    build.update(gpkg=os.path.relpath(out, ROOT), layer=layer, crs=crs,
                 n_features=info.get("featureCount"), vintage=vintage,
                 fields=[f["name"] for f in info.get("fields", [])],
                 geometry=info["geometryFields"][0].get("type"), built=now_utc(),
                 ogr_warnings=sorted(set(re.sub(r"/vsizip/\S+", "<zip>", w) for w in WARNINGS))[:20])
    print(f"    built {build['gpkg']}: {build['n_features']} features, {crs}")
    return build


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("states", nargs="*")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--build-only", action="store_true")
    a = ap.parse_args()
    states = [s.upper() for s in a.states] or ORDER
    state = json.load(open(STATE_FILE)) if os.path.exists(STATE_FILE) else {}
    for st in states:
        src = SOURCES[st]
        print(f"== {st}: {src['source_name']}", flush=True)
        sdir = os.path.join(ROOT, st)
        raw = os.path.join(sdir, "raw")
        os.makedirs(raw, exist_ok=True)
        scratch = os.path.join(ROOT, "_scratch")
        os.makedirs(scratch, exist_ok=True)
        entry = state.get(st, {})
        prev = entry.get("files", {})
        try:
            if a.build_only:
                files = prev
            elif src["kind"] == "arcgis":
                files = fetch_arcgis(st, src, raw, prev, a.force)
            elif src["kind"] == "ckan":
                name, rec = fetch_ckan(src, raw, prev, a.force, scratch)
                files = {name: rec}
            else:
                urls = discover(src, scratch) if "discover" in src else [src["url"]]
                files = {}
                for u in urls:
                    name, rec = fetch_file(st, u, raw, prev, a.force, name=src.get("name"))
                    files[name] = rec
                stale = set(n for n in prev if not n.startswith("_")) - set(files)
                for n in stale:
                    p = os.path.join(raw, n)
                    if os.path.exists(p):
                        os.remove(p)
                    print(f"    removed superseded raw file {n}")
            entry.update(status="ok", files=files, error=None)
            changed = a.build_only or any(r.get("changed") for n, r in files.items() if not n.startswith("_"))
            gp = (entry.get("build") or {}).get("gpkg")
            if not a.no_build and (changed or a.force or not gp or not os.path.exists(os.path.join(ROOT, gp))):
                entry["build"] = build_gpkg(st, src, files)
            elif not a.no_build:
                print("    raw unchanged; GeoPackage kept")
        except Blocked as e:
            print(f"    BLOCKED: {e}")
            entry.update(status="blocked", error=str(e), attempted=now_utc())
        except Exception as e:   # noqa: record and move on to the next state, loudly
            print(f"    FAILED: {type(e).__name__}: {e}")
            entry.update(status="failed", error=f"{type(e).__name__}: {e}", attempted=now_utc())
        state[st] = entry
        with open(STATE_FILE + ".tmp", "w") as fh:
            json.dump(state, fh, indent=1, sort_keys=True)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)
    shutil.rmtree(os.path.join(ROOT, "_scratch"), ignore_errors=True)
    bad = [s for s in states if state[s]["status"] != "ok"]
    print("done;", "problems: " + ", ".join(f"{s}={state[s]['status']}" for s in bad) if bad else "all ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
