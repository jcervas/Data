#!/usr/bin/env python3
"""Precinct results from a county that publishes them as an Esri feature layer.

The best source in this folder, and the one that nearly got away. Berks runs an
ArcGIS dashboard, and behind it sits a hosted feature service with a results
table that already has the columns every other fetcher here has to reconstruct
from a PDF:

    contest | candidate_name | party_code | precinct_name | precinct_code
            | votes | votes_in | mail_in_vote

plus a polygon layer in the same service carrying the precinct boundaries *and*
the turnout (registered voters, ballots cast, election day, early, mail). One
service, queryable, 2,216 rows for the whole county. No parsing at all.

**Finding it is the hard part, not reading it.** The county website returns 403
to scripted clients, so the crawler never reached the page that links the
dashboard. The dashboard's own config names only web maps, and those web maps
are not publicly readable (403 on `/data`). What does work is searching the
county's ArcGIS organization for its public feature services, which is how
this one turned up:

    {portal}/sharing/rest/search?q=owner:{owner} type:"Feature Service"

So `arcgis_sources.json` holds the **item id** of the feature service, not its
URL: the URL carries a hash that changes when the county republishes the layer
for a new election, while the item id survives it. The URL is looked up at run
time.

Which layer is which is also worked out at run time, by looking at the fields
rather than trusting a layer number -- `FIELDS` below lists the names seen in
the wild for each role.

Two things to know about the data:

**The split is two-way, not three.** Berks reports in-person and mail and has
no provisional column, so `*_prov` is zero for Berks in the wide file. That is
the county's own reporting, not a gap here: the candidate totals reconcile to
the state's published Berks totals to the vote.

**The county's own `votes` column under-counts write-ins.** On 37 rows -- all
of them write-in rows -- `votes` reads 0 while `mail_in_vote` is 1, 2 or 3, so
the county's write-in total comes to 136 while its own buckets add to 150. This
fetcher writes the buckets, which are internally consistent and make each
candidate's total their sum; for the three named candidates the two agree
exactly, so the choice only moves write-ins.

Usage:
    python3 fetch_arcgis.py              # all of them
    python3 fetch_arcgis.py Berks        # just this one
    python3 fetch_arcgis.py --force      # re-download even if unchanged
    python3 fetch_arcgis.py --no-geo     # skip the boundary download
"""
import gzip
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request

import build

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP = os.path.join(HERE, "snapshots")
GEO = os.path.join(HERE, "geo")
SOURCES = os.path.join(HERE, "arcgis_sources.json")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
PAGE = 2000

# Field names seen in the wild for each role. First match wins, so put the
# specific before the generic.
FIELDS = {
    "precinct": ["precinct_name", "PRECINCT_NAME", "PrecinctName", "precinct",
                 "Precinct", "NAME"],
    "code": ["precinct_code", "PRECINCT_CODE", "jurisdictionname", "PREC_ID"],
    "contest": ["contest_title", "contest", "CONTEST", "RaceName", "race"],
    "candidate": ["candidate_name", "candidate", "CandidateName", "choice"],
    "party": ["party_code", "party", "PartyCode", "PARTY"],
    "votes": ["votes", "numvotes", "total_votes", "CandidateVotes"],
}
# A vote-method column, and what to call it in the long file. build.py maps
# these onto eday / mail / prov.
BUCKETS = [("votes_in", "In-Person"), ("electionday_vote", "Election Day"),
           ("election_day", "Election Day"), ("mail_in_vote", "Mail"),
           ("mail_vote", "Mail"), ("absentee_vote", "Absentee"),
           ("early_vote", "Early"), ("provisional_vote", "Provisional"),
           ("provisional", "Provisional")]
# Turnout columns on the polygon layer.
TURNOUT = {"registered": ["regvoters", "registered_voters", "REGVOTERS"],
           "ballots_cast": ["ballotscast", "ballots_cast", "BALLOTSCAST"]}


_CTX = {}
AIA = re.compile(rb"http://[A-Za-z0-9./_-]+\.(?:crt|cer|der)")


def context(url):
    """A verifying SSL context for this host, intermediate and all.

    Some county GIS servers serve a perfectly good certificate without the
    intermediate that signs it -- Clearfield's `arcgis.clearfieldco.org` is a
    real Sectigo OV certificate issued to "Clearfield County Government" whose
    chain stops one link short, so the default store cannot complete it. The
    certificate names its own issuer's download URL in its Authority
    Information Access extension, so the missing link is fetched from there
    and verification continues to a public root as normal.

    Verification is never switched off. If the intermediate does not complete
    the chain, the error stands.
    """
    host = urllib.parse.urlsplit(url).hostname or ""
    if host in _CTX:
        return _CTX[host]
    default = ssl.create_default_context()
    try:
        with urllib.request.urlopen(urllib.request.Request(
                f"https://{host}/", headers={"User-Agent": UA}),
                timeout=30, context=default):
            pass
        _CTX[host] = default
        return default
    except urllib.error.HTTPError:
        _CTX[host] = default            # TLS was fine; the page just 404'd
        return default
    except Exception as exc:
        if "CERTIFICATE_VERIFY_FAILED" not in str(exc):
            _CTX[host] = default
            return default

    ctx = ssl.create_default_context()
    try:                                # this Python's default store can be
        import certifi                  # older than the CA roots in use
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    # Walk the AIA chain upwards: each certificate names where to download the
    # one that signed it, so follow that until a self-signed root or a repeat.
    seen, der = set(), ssl.PEM_cert_to_DER_cert(
        ssl.get_server_certificate((host, 443)))
    added = 0
    for _ in range(4):
        uris = [u.decode() for u in AIA.findall(der)]
        nxt = None
        for uri in uris:
            if uri in seen:
                continue
            seen.add(uri)
            try:
                blob = urllib.request.urlopen(uri, timeout=30).read()
            except Exception:
                continue
            raw = blob if blob[:1] == b"\x30" else \
                ssl.PEM_cert_to_DER_cert(blob.decode())
            ctx.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(raw))
            added += 1
            nxt = raw
            break
        if nxt is None:
            break
        der = nxt
    if not added:
        raise RuntimeError(f"{host}: chain incomplete and no AIA issuer to "
                           f"complete it with")
    _CTX[host] = ctx
    return ctx


def get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout,
                                context=context(url)) as r:
        return r.read()


def api(url, **params):
    params.setdefault("f", "json")
    body = get(f"{url}?{urllib.parse.urlencode(params)}")
    out = json.loads(body)
    if isinstance(out, dict) and "error" in out:
        raise RuntimeError(f"{url}: {out['error'].get('message')}")
    return out


MCD = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/"
       "Places_CouSub_ConCity_SubMCD/MapServer/1")
# Census LSADC -> the word a Pennsylvania county writes in a precinct name.
LSADC = {"21": "BOROUGH", "25": "CITY", "43": "TOWN", "44": "TOWNSHIP",
         "47": "VILLAGE"}


def municipalities(fips):
    """A county's municipalities from the Census -> [(name, type, rings)].

    `fips` is state+county, "42019" for Butler.
    """
    out = []
    d = api(MCD + "/query", where=f"STATE='{fips[:2]}' AND COUNTY='{fips[2:]}'",
            outFields="BASENAME,LSADC", outSR="4326", returnGeometry="true")
    for f in d.get("features", []):
        a = f["attributes"]
        out.append((a["BASENAME"].upper(), LSADC.get(a["LSADC"], ""),
                    f.get("geometry", {}).get("rings", [])))
    return out


def inside(x, y, rings):
    """Even-odd point-in-polygon over an Esri ring set.

    XOR across every ring rather than treating the first as the outer one, so
    a township with a borough carved out of it -- the common shape here --
    answers correctly for a point in the hole.
    """
    hit = False
    for ring in rings:
        for i in range(len(ring) - 1):
            x1, y1 = ring[i][0], ring[i][1]
            x2, y2 = ring[i + 1][0], ring[i + 1][1]
            if (y1 > y) != (y2 > y) and y2 != y1:
                if x < x1 + (y - y1) / (y2 - y1) * (x2 - x1):
                    hit = not hit
    return hit


def muni_namer(fips):
    """-> f(name, lat, lon) putting the municipality's type into the name.

    The Department of State's statewide voting-district layer is the only
    precinct geography Pennsylvania publishes, and it has no municipal field
    at all: LSADC is "V2" on every row, that being the code for a voting
    district. So a borough and the township wrapped around it arrive as two
    polygons with one name --

        Forest   TIONESTA Voting District   116.5 km2
        Forest   TIONESTA Voting District     3.6 km2

    -- and a join on the name alone can only refuse both, because a key that
    picks out two precincts is ambiguous. Nothing in the layer says which is
    which. The type therefore comes from the Census county-subdivision layer,
    by asking which municipality contains the voting district's own published
    interior point (INTPTLAT/INTPTLON, which TIGER guarantees falls inside the
    polygon). That is an authority answering the question rather than a guess
    from relative area, and it is what takes Forest from 7 of 9 to 9 of 9,
    Tioga from 35 of 41 to all 41, and Potter from 27 of 32 to all 32.

    The type is inserted where the municipality's name ends, not appended to
    the string. Luzerne is why: "WILKES-BARRE WARD 01" is a voting district in
    Wilkes-Barre city and *also* one in Wilkes-Barre township, two different
    municipalities, so the ward has to follow the type -- "WILKES-BARRE CITY
    WARD 01". Appending would give "WILKES-BARRE WARD 01 CITY", which matches
    nothing and names a place that does not exist.

    A polygon whose interior point lands in no municipality, or in more than
    one, is left exactly as it was: better unjoined than labeled wrongly.

    A name that already carries its own type keeps it rather than getting a
    second one. Armstrong is where that shows: Parker is a *city*, the Census
    subdivision is named "Parker", and the voting districts are "PARKER CITY
    WARD 01" and "WARD 02" -- so inserting the type at the end of the
    municipality's name gives "PARKER CITY CITY WARD 01". The type is already
    there, directly after the name, which is exactly where this would put it.
    """
    munis = municipalities(fips)

    def name(raw, lat, lon):
        hits = [(n, t) for n, t, rings in munis if inside(lon, lat, rings)]
        if len(hits) != 1 or not hits[0][1]:
            return raw
        muni, kind = hits[0]
        if raw == muni:
            return f"{muni} {kind}"
        if raw.startswith(muni + " "):
            rest = raw[len(muni):].strip()
            if rest.split()[:1] == [kind]:
                return raw            # already typed, and typed here
            return f"{muni} {kind} {rest}"
        return raw

    return name


def service_url(portal, item):
    """Item id -> the feature service's current URL.

    The id is what goes in the source table: a service URL carries a hash that
    changes when the county republishes, the id does not.
    """
    meta = api(f"{portal}/sharing/rest/content/items/{item}")
    if not meta.get("url"):
        raise RuntimeError(f"item {item} is a {meta.get('type')}, not a service")
    return meta["url"], meta.get("title", "")


def pick(names, roles):
    """The first field in `names` that plays this role, or None."""
    lower = {n.lower(): n for n in names}
    for want in roles:
        if want.lower() in lower:
            return lower[want.lower()]
    return None


def layers(svc):
    """Every layer and table in the service, with its field names."""
    out = []
    info = api(svc)
    for lyr in info.get("layers", []) + info.get("tables", []):
        detail = api(f"{svc}/{lyr['id']}")
        out.append({"id": lyr["id"], "name": detail.get("name", ""),
                    "geometry": detail.get("geometryType"),
                    "max": detail.get("maxRecordCount") or PAGE,
                    "fields": [f["name"] for f in detail.get("fields", [])]})
    return out


def find_results(lyrs):
    """The layer holding one row per precinct, contest and candidate."""
    for l in lyrs:
        roles = {k: pick(l["fields"], v) for k, v in FIELDS.items()}
        if roles["contest"] and roles["candidate"] and roles["votes"] and (
                roles["precinct"] or roles["code"]):
            return l, roles
    return None, None


def find_geography(lyrs, keys):
    """A polygon layer whose key column matches the precincts we already have."""
    best = None
    for l in lyrs:
        if l["geometry"] != "esriGeometryPolygon":
            continue
        for field in l["fields"]:
            vals = set()
            try:
                rows = api(f"{l['_svc']}/{l['id']}/query", where="1=1",
                           outFields=field, returnGeometry="false",
                           resultRecordCount=PAGE)
            except Exception:
                continue
            vals = {str(f["attributes"].get(field)).strip()
                    for f in rows.get("features", [])}
            hit = len(vals & keys)
            if hit and (best is None or hit > best[2]):
                best = (l, field, hit)
    return best


def fetch_all(svc, lyr, fields):
    """Every row of a layer, paged past the service's own record cap."""
    rows, offset = [], 0
    step = min(lyr["max"], PAGE)
    while True:
        page = api(f"{svc}/{lyr['id']}/query", where="1=1",
                   outFields=",".join(fields), returnGeometry="false",
                   orderByFields="OBJECTID", resultOffset=offset,
                   resultRecordCount=step)
        got = page.get("features", [])
        rows += [f["attributes"] for f in got]
        if len(got) < step and not page.get("exceededTransferLimit"):
            break
        if not got:
            break
        offset += len(got)
    return rows


def version(svc, lyr):
    """The layer's own change signal, so a quiet poll downloads nothing.

    `last_edited_date` is maintained by ArcGIS when the county edits the layer,
    which makes max(last_edited_date) the equivalent of Clarity's
    `current_ver.txt`.
    """
    if "last_edited_date" not in [f.lower() for f in lyr["fields"]]:
        return None
    stats = [{"statisticType": "max", "onStatisticField": "last_edited_date",
              "outStatisticFieldName": "latest"}]
    out = api(f"{svc}/{lyr['id']}/query", where="1=1",
              outStatistics=json.dumps(stats))
    feats = out.get("features") or []
    return feats[0]["attributes"].get("latest") if feats else None


def to_rows(raw, roles, county, stamp):
    """Service rows -> the long schema, one row per vote-method bucket.

    Also returns the county's own code -> name map. The results table carries
    both ("0101" and "Reading 1-1") while the polygon layer is keyed on the
    code alone, so without the map the geometry and the turnout could not be
    labelled with the names the results use, and nothing would join.
    """
    rows, warns, buckets, names = [], [], None, {}
    for a in raw:
        if buckets is None:
            buckets = [(f, label) for f, label in BUCKETS if f in a]
        precinct = (a.get(roles["precinct"]) or a.get(roles["code"]) or "")
        contest = (a.get(roles["contest"]) or "").strip()
        choice = (a.get(roles["candidate"]) or "").strip()
        if not contest or not choice:
            continue
        if roles["code"] and roles["precinct"]:
            names[str(a.get(roles["code"]) or "").strip()] = \
                str(a.get(roles["precinct"]) or "").strip()
        total = int(a.get(roles["votes"]) or 0)
        party = (a.get(roles["party"]) or "").strip() if roles["party"] else ""
        if buckets:
            got = sum(int(a.get(f) or 0) for f, _ in buckets)
            if got != total:
                warns.append(f"{precinct} / {contest} / {choice}: "
                             f"buckets {got} != {roles['votes']} {total}")
            for field, label in buckets:
                rows.append({"county": county, "precinct": str(precinct).strip(),
                             "contest": contest, "contest_key": "",
                             "choice": choice, "party": party,
                             "vote_type": label,
                             "votes": int(a.get(field) or 0),
                             "snapshot": stamp})
        else:
            rows.append({"county": county, "precinct": str(precinct).strip(),
                         "contest": contest, "contest_key": "",
                         "choice": choice, "party": party,
                         "vote_type": "Total", "votes": total,
                         "snapshot": stamp})
    return rows, warns, names


def write_geojson(county, svc, layer_id, field, label=lambda v: str(v or "").strip(),
                  where="1=1"):
    """One layer's polygons, reprojected to EPSG:4326, keyed on `field`.

    `where` is for a layer that holds more than one county -- the state's own
    statewide voting-district layer is one service for all 67, sliced by its
    county code.

    `field` may be a list, for a layer that keeps the precinct's name in more
    than one column: Dauphin's holds the municipality in MCD_NAME and the ward
    and precinct in NAME2, and neither alone identifies a precinct. `label` is
    then handed the whole properties dict instead of one value.
    """
    many = not isinstance(field, str)
    out = ",".join(field) if many else field
    gj = json.loads(get(f"{svc}/{layer_id}/query?" + urllib.parse.urlencode(
        {"where": where, "outFields": out, "outSR": "4326", "f": "geojson"})))
    feats = [{"type": "Feature",
              "properties": {"precinct": label(f["properties"] if many
                                               else f["properties"].get(field))},
              "geometry": f["geometry"]}
             for f in gj.get("features", [])]
    os.makedirs(GEO, exist_ok=True)
    with open(os.path.join(GEO, f"{county}_precincts.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    return feats


def geometry_only(county, cfg):
    """A county's precinct boundaries, taken on their own.

    Usually a county that publishes boundaries and no results, which is worth
    having by itself: boundaries are hard to come by, and when the results
    turn up the geometry is already here to join to. It is also the way to add
    boundaries for a county whose results another fetcher already owns --
    Montgomery's results come from its GIS open-data file and its polygons
    from this layer.

    `name_strip` is a regex removed from the end of each polygon's name, for a
    layer that names the *portions* of a split precinct where the results name
    only the precinct. Montgomery's layer has 431 polygons for 428 precincts
    because three precincts are divided between two districts and it spells
    that out -- "Horsham 4-1 1st Congressional" and "Horsham 4-1 4th
    Congressional" against the results' plain "Horsham 4-1". Stripping the
    qualifier makes both portions join, and a precinct keeping two polygons is
    the truth about it rather than a flaw.

    `name_sub` is the general form of the same idea: a list of [regex,
    replacement] pairs applied in order to each polygon's name, for a layer
    that spells the same precinct a different way from the county's own results
    file. Philadelphia's divisions layer carries "0101" where the results say
    "01-01"; Clinton's layer numbers the two Pine Creek districts 1 and 2 where
    the results use I and II; Lehigh writes "Washington Eastern" for the
    results' "Washington East". None of those is a disagreement about which
    ground the polygon covers, only about how to write its name, and writing
    the county's own spelling is what lets the geometry join.

    `muni_label` is the county's state+county FIPS ("42053"), and labels each
    polygon with the municipality its interior point falls in, so that a
    borough and the township around it stop sharing one name. See muni_namer
    for what that fixes and why the Census has to be asked. It runs before
    `name_strip` and `name_sub`, so a county's own repairs are written against
    the labeled name.

    `where` slices a layer that holds more than one county. `res_sub` is not
    used here at all: it belongs to `check_geo_join.py`, which strips it from
    the *results* names before comparing them.
    """
    svc = cfg["service"]
    lyr = api(f"{svc}/{cfg['layer']}")
    names = [f["name"] for f in lyr.get("fields", [])]
    want = cfg.get("name_fields") or FIELDS["precinct"]
    if cfg.get("name_concat"):
        # Every one of these columns, in order, joined by a space: a layer
        # that splits the precinct's name across fields (Dauphin).
        field = [f for f in want if f in names]
    else:
        field = pick(names, want) or names[0]
    strip = cfg.get("name_strip")
    pat = re.compile(strip, re.I) if strip else None
    subs = [(re.compile(p, re.I), r) for p, r in (cfg.get("name_sub") or [])]

    # `muni_label` is the county's state+county FIPS, and turns on the Census
    # municipality lookup described in muni_namer. It needs the polygon's
    # interior point as well as its name, so two more fields are requested and
    # the label is handed the whole properties dict.
    namer = muni_namer(cfg["muni_label"]) if cfg.get("muni_label") else None
    base = field if isinstance(field, str) else (field[0] if field else "")
    if namer:
        field = [base, "INTPTLAT", "INTPTLON"]

    def label(v):
        if namer and isinstance(v, dict):
            out = str(v.get(base) or "").strip()
            try:
                out = namer(out, float(v["INTPTLAT"]), float(v["INTPTLON"]))
            except (TypeError, ValueError, KeyError):
                pass          # no interior point: leave the name alone
            v = out
        elif isinstance(v, dict):
            v = " ".join(str(v.get(f) or "").strip() for f in field)
        out = str(v or "").strip()
        if pat:
            out = pat.sub("", out).strip()
        for p, r in subs:
            out = p.sub(r, out).strip()
        return re.sub(r"\s+", " ", out)

    feats = write_geojson(county, svc, cfg["layer"], field, label,
                          cfg.get("where", "1=1"))
    shown = len({f["properties"]["precinct"] for f in feats})
    extra = (f" -> {shown} precincts" if shown != len(feats) else "")
    print(f"{county:<14} geo only  esri {len(feats):>5} polygons{extra} keyed "
          f"on '{field}'  ({lyr.get('name')})")
    return None


def one(county, cfg, force=False, want_geo=True):
    if cfg.get("geometry_only"):
        return geometry_only(county, cfg)
    if cfg.get("service"):
        svc, title = cfg["service"], county
    else:
        svc, title = service_url(cfg["portal"], cfg["item"])
    lyrs = layers(svc)
    for l in lyrs:
        l["_svc"] = svc
    res, roles = find_results(lyrs)
    if res is None:
        print(f"{county:<14} no layer in {title} looks like results")
        return None

    ver = version(svc, res)
    stamp = (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ver / 1000))
             if ver else time.strftime("%Y-%m-%dT%H:%M:%S"))
    key = os.path.join(SNAP, f"{county}_{ver or 'nover'}_arcgis.json.gz")
    if os.path.exists(key) and not force:
        note = "unchanged"
        with gzip.open(key, "rt") as f:
            raw = json.load(f)
    else:
        note = "NEW"
        want = [v for v in roles.values() if v] + \
               [f for f, _ in BUCKETS] + ["OBJECTID", "last_edited_date"]
        want = [f for f in dict.fromkeys(want) if f in res["fields"]]
        raw = fetch_all(svc, res, want)
        os.makedirs(SNAP, exist_ok=True)
        with gzip.open(key, "wt") as f:
            json.dump(raw, f)

    rows, warns, names = to_rows(raw, roles, county, stamp)
    precincts = {r["precinct"] for r in rows}
    gov = sum(r["votes"] for r in rows if build.GOV.search(r["contest"]))
    kinds = sorted({r["vote_type"] for r in rows})
    flag = f"  !! {len(warns)} warn" if warns else ""
    print(f"{county:<14} {note:<9} esri {len(precincts):>5} precincts "
          f"{gov:>8,} governor  {len(raw):>5} rows  [{'/'.join(kinds)}]  "
          f"{stamp}{flag}")
    for w in warns[:3]:
        print("    warn", w)
    if warns:
        print(f"    ({len(warns)} rows; see the module docstring -- Berks's "
              f"own 'votes' column under-counts write-ins)")

    turn = []
    keys = precincts | set(names)
    geo = find_geography(lyrs, keys) if want_geo else None

    def label(v):
        v = str(v or "").strip()
        return names.get(v, v)

    if geo:
        lyr, field, hits = geo
        reg = pick(lyr["fields"], TURNOUT["registered"])
        cast = pick(lyr["fields"], TURNOUT["ballots_cast"])
        want = [f for f in (field, reg, cast) if f]
        for a in fetch_all(svc, lyr, want):
            turn.append({"county": county,
                         "precinct": label(a.get(field)),
                         "registered": a.get(reg, "") if reg else "",
                         "ballots_cast": a.get(cast, "") if cast else "",
                         "turnout_pct": "", "snapshot": stamp})
        try:
            feats = write_geojson(county, svc, lyr["id"], field, label)
            print(f"{'':<14} geo       {len(feats):>5} polygons keyed on "
                  f"'{field}', {hits} matched to a precinct")
        except Exception as exc:
            print(f"{'':<14} geo       {type(exc).__name__}: {exc}")

    return rows, turn, stamp, svc, warns, ver


def main():
    force = "--force" in sys.argv
    want_geo = "--no-geo" not in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    with open(SOURCES) as f:
        src = json.load(f)["sources"]
    if args:
        src = {k: v for k, v in src.items()
               if k.lower() in {a.lower() for a in args}}
    os.makedirs(build.LONG, exist_ok=True)
    os.makedirs(build.TURN, exist_ok=True)

    state_path = os.path.join(SNAP, "state.json")
    try:
        with open(state_path) as f:
            state = json.load(f)
    except Exception:
        state = {}

    done = 0
    for county, cfg in sorted(src.items()):
        try:
            got = one(county, cfg, force, want_geo)
        except Exception as exc:
            print(f"{county:<14} {type(exc).__name__}: {exc}")
            continue
        if not got:
            continue
        rows, turn, stamp, svc, warns, ver = got
        if not rows:
            continue
        build.write_csv(os.path.join(build.LONG, f"arcgis_{county}.csv"),
                        build.LONG_COLS, rows)
        if turn:
            build.write_csv(os.path.join(build.TURN, f"arcgis_{county}.csv"),
                            build.TURN_COLS, turn)
        state[county] = {
            "source": svc, "item": cfg["item"], "snapshot": stamp,
            "layer_version": ver,
            "precincts": len({r["precinct"] for r in rows}),
            "rows": len(rows), "warnings": len(warns),
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        done += 1

    with open(state_path, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    if done:
        build.main()


if __name__ == "__main__":
    main()
