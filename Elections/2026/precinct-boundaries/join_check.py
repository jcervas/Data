#!/usr/bin/env python3 -I
"""Check how the 2026 US House precinct results join to the boundary layers.

    python3 -I join_check.py            # every state with both a GeoPackage and a results CSV
    python3 -I join_check.py IN NC      # just these

For each state: the distinct reporting units of
../US-House/<ST>_2026_house_precinct.csv, keyed (county_fips, precinct,
precinct_id), are matched to features of <ST>/<ST>_precincts_*.gpkg by a
per-state rule (RULES below; Indiana's and North Carolina's come from
../../2026-precinct-sources/sources.csv). Rules are tiers tried in order; a
unit takes the first tier that places it.

Reported both ways: results units placed / place-units, and features hit /
features. Units that are not places (absentee, early, provisional, transfer,
federal-only, questioned, district-wide pools) are excluded from the
denominator and counted. Joins need not be 1:1: several units onto one
feature (split precinct reported in parts) and one unit onto several features
(a precinct drawn as several polygons or parts) are both legal and counted.

Each matched pair also gets a name-agreement check (shared name tokens, with
digits compared by value) where the two sides both carry a name, because an
id join can match 100% and still be wrong.

Writes joins/<ST>_join.csv and joins/summary.json. Reads the results CSVs
only; never writes under US-House.
"""
import sys
sys.dont_write_bytecode = True   # importing the IN join script must not drop a __pycache__ there
import collections, csv, glob, hashlib, importlib.util, json, os, re, subprocess, sys
import unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.normpath(os.path.join(ROOT, "..", "US-House"))
IN_JOIN = os.path.normpath(os.path.join(ROOT, "..", "..", "IN-2026-precinct-sources", "join_enr_statewide.py"))
OGR2OGR = "/usr/local/bin/ogr2ogr"
OUT = os.path.join(ROOT, "joins")
# state -> feature's 5-digit county FIPS, to count features only in counties the results cover
FCOUNTY = {
    "IN": lambda f: "18" + f["county"].zfill(3), "LA": lambda f: "22" + f["COUNTYFP20"],
    "MN": lambda f: "27" + f["countyfips"], "WA": lambda f: f["County"],
    "AR": lambda f: "05" + f["county_fips"], "KY": lambda f: f["StCoFIPS_str"],
    "MT": lambda f: "30" + (f["COUNTYFP20"] or ""), "ND": lambda f: str(f["CountyID"]),
    "SC": lambda f: "45" + (f["FIPS"] or "").zfill(3),
    "VA": lambda f: "51" + (f.get("LocalityFI") or f.get("LocFIPS") or "").zfill(3),
    "TX": lambda f: "48" + (f["CNTY"] or "").zfill(3),
    "NC": lambda f: f["county_nam"],
    "GA": lambda f: f["FIPS"] or "",
    "HI": lambda f: {"HAWAII": "15001", "HONOLULU": "15003", "KALAWAO": "15005", "KAUAI": "15007",
                     "MAUI": "15009"}.get((f["county"] or "").upper(), ""),
}

NONPLACE = re.compile(
    r"\b(ABSENTEE|ABS|EARLY VOT\w*|EARLY VOTE|PROVISIONAL\w*|PROVISIOAL|PROV|FAILSAFE|ONE ?STOP|TRANSFER|CURBSIDE|"
    r"FEDERAL ONLY|FED ONLY|FED\d+|FED OVERSEAS|OVERSEAS|UOCAVA|MAILED|MAIL[- ]IN|BY MAIL|QUESTION(ED)?|EMERGENCY|"
    r"CENTRAL COUNT|DISTRICT[- ]WIDE|COUNTYWIDE)\b|^\W*SAMPLE(\W+SAMPLE)?\W*$", re.I)
# Deliberately NOT bare 'EARLY' (SC has a precinct 'Early Branch') or bare
# 'FEDERAL' (MN has 'Federal Dam'); 'SAMPLE' only as the whole label (WA's
# zero-vote 'Sample' rows), since Culpeper VA has a real '602 - PEARL SAMPLE'.


# ---------------------------------------------------------------- helpers
def base(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).upper()
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s):
    """Name tokens with numbers compared by value; generic words dropped."""
    drop = {"PRECINCT", "PCT", "PREC", "P", "NO", "THE", "OF", "TWP", "TOWNSHIP", "CITY",
            "WARD", "W", "DISTRICT", "DIST", "ELECTION", "VOTING", "VTD", "AND", "ED"}
    out = set()
    for t in re.findall(r"[A-Z]+|\d+", base(s)):
        if t.isdigit():
            out.add(str(int(t)))
        elif t not in drop and len(t) > 1:
            out.add(t)
    return out


def strip0(s):
    s = str(s or "").strip()
    return s.lstrip("0") or ("0" if s else "")


def read_features(st):
    g = glob.glob(os.path.join(ROOT, st, f"{st}_precincts_*.gpkg"))
    if len(g) != 1:
        return None, None
    p = subprocess.run([OGR2OGR, "-f", "CSV", "/vsistdout/", g[0], "-dialect", "SQLite",
                        "-sql", f"SELECT fid AS _fid, * FROM {st}_precincts"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[:500])
    rows = list(csv.DictReader(p.stdout.splitlines()))
    for r in rows:
        r.pop("GEOMETRY", None)
        r.pop("geom", None)
    return os.path.basename(g[0]), rows


def read_units(st):
    path = os.path.join(RESULTS, f"{st}_2026_house_precinct.csv")
    if not os.path.exists(path):
        return None, None
    h = hashlib.sha256(open(path, "rb").read()).hexdigest()
    units = collections.OrderedDict()
    with open(path, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            k = (r["county_fips"], r["precinct"], r["precinct_id"])
            u = units.setdefault(k, dict(county_fips=k[0], county=r["county"], precinct=k[1],
                                         precinct_id=k[2], votes=0, districts=set()))
            u["votes"] += int(r["votes"] or 0)
            u["districts"].add(r["district"])
    return dict(path=path, sha256=h, rows=None), list(units.values())


# ---------------------------------------------------------------- engine
def match(units, feats, tiers, fid_of, fname, uname=lambda u: u["precinct"]):
    """tiers: [(label, unit_key(u) -> hashable|None, feat_key(f) -> hashable|None)]."""
    res = {}
    pending = [u for u in units if not u.get("excluded")]
    def ok(k):   # a key with an empty part never matches (else every None pairs with every None)
        return k is not None and (not isinstance(k, tuple) or all(x not in (None, "") for x in k))
    for tier in tiers:
        label, uk, fk = tier[:3]
        unique = len(tier) > 3 and tier[3] == "unique"   # accept only a single-feature hit
        idx = collections.defaultdict(list)
        for f in feats:
            k = fk(f)
            if ok(k):
                idx[k].append(f)
        still = []
        for u in pending:
            k = uk(u)
            hit = idx.get(k) if ok(k) else None
            if hit and unique and len(hit) > 1:
                hit = None
            if hit:
                res[id(u)] = (label, hit)
            else:
                still.append(u)
        pending = still
    return res


def fuzzy(units, feats, res, ucounty, fcounty, unorm, fnorm, fid_of, thr=0.85, label=None):
    """Last tier: within a county, pair a still-unplaced unit with a still-unhit
    feature when their normalized names are each other's unique best match
    with difflib ratio >= thr. Every such pair is labeled for review."""
    import difflib
    hit = set()
    for _, fs in res.values():
        hit.update(fid_of(f) for f in fs)
    fu = collections.defaultdict(list)
    for f in feats:
        if fid_of(f) not in hit and fnorm(f):
            fu[fcounty(f)].append(f)
    uu = collections.defaultdict(list)
    for u in units:
        if not u.get("excluded") and id(u) not in res and unorm(u):
            uu[ucounty(u)].append(u)
    label = label or f"fuzzy name (difflib >= {thr}, mutual best, within county) REVIEW"
    for c, us in uu.items():
        fs = fu.get(c, [])
        if not fs:
            continue
        sc = {(id(u), fid_of(f)): difflib.SequenceMatcher(None, unorm(u), fnorm(f)).ratio() for u in us for f in fs}
        for u in us:
            best = sorted(((sc[(id(u), fid_of(f))], fid_of(f), f) for f in fs), key=lambda t: -t[0])
            if not best or best[0][0] < thr or (len(best) > 1 and best[1][0] == best[0][0]):
                continue
            f = best[0][2]
            # mutual: no other unit scores higher on this feature
            if max(sc[(id(v), fid_of(f))] for v in us) > best[0][0]:
                continue
            res[id(u)] = (label, [f])
    return res


def county_cover(st, units, feats, per_feat, fid_of):
    fc = FCOUNTY.get(st)
    if not fc:
        return {}
    cs = set(u["county_fips"] for u in units)
    names = set(base(u["county"]) for u in units)
    inside = [f for f in feats if fc(f) in cs or base(fc(f)) in names]
    return dict(result_counties=len(cs), features_in_result_counties=len(inside),
                features_matched_in_result_counties=sum(1 for f in inside if per_feat[fid_of(f)]))


def report(st, units, feats, res, fid_of, fname, rule_text, uname=lambda u: u["precinct"]):
    os.makedirs(OUT, exist_ok=True)
    per_feat = collections.Counter()
    for label, hit in res.values():
        for f in hit:
            per_feat[fid_of(f)] += 1
    place = [u for u in units if not u.get("excluded")]
    excl = [u for u in units if u.get("excluded")]
    matched = [u for u in place if id(u) in res]
    unmatched = [u for u in place if id(u) not in res]
    feat_hit = sum(1 for f in feats if per_feat[fid_of(f)])
    tiers = collections.Counter(res[id(u)][0] for u in matched)
    card = collections.Counter()
    agree = [0, 0]
    rows = []
    for u in units:
        unit = f"{u['county_fips']}|{u['precinct']}|{u['precinct_id']}"
        if u.get("excluded"):
            rows.append(dict(unit=unit, county=u["county"], precinct=u["precinct"], precinct_id=u["precinct_id"],
                             votes=u["votes"], matched_feature_id="", feature_name="", method="excluded: " + u["excluded"],
                             cardinality="", name_tokens_shared=""))
            continue
        if id(u) not in res:
            rows.append(dict(unit=unit, county=u["county"], precinct=u["precinct"], precinct_id=u["precinct_id"],
                             votes=u["votes"], matched_feature_id="", feature_name="", method="unmatched",
                             cardinality="", name_tokens_shared=""))
            continue
        label, hit = res[id(u)]
        many = max(per_feat[fid_of(f)] for f in hit)
        c = ("1:1" if len(hit) == 1 and many == 1 else
             "1:N" if len(hit) > 1 and many == 1 else
             "N:1" if len(hit) == 1 else "N:N")
        card[c] += 1
        fn = " / ".join(sorted(set(fname(f) for f in hit)))
        # A label that is only the code says nothing about the name: no check.
        cn = u.get("check_name", uname(u))
        ut = tokens(cn) if cn.strip().upper() != (u["precinct_id"] or "").strip().upper() else set()
        ft = tokens(fn)
        shared = ""
        if ut and ft:
            shared = "yes" if ut & ft else "no"
            agree[0] += shared == "yes"
            agree[1] += 1
        rows.append(dict(unit=unit, county=u["county"], precinct=u["precinct"], precinct_id=u["precinct_id"],
                         votes=u["votes"], matched_feature_id=";".join(fid_of(f) for f in hit), feature_name=fn,
                         method=label, cardinality=c, name_tokens_shared=shared))
    for f in feats:
        if not per_feat[fid_of(f)]:
            rows.append(dict(unit="", county="", precinct="", precinct_id="", votes="",
                             matched_feature_id=fid_of(f), feature_name=fname(f),
                             method="feature_unmatched", cardinality="", name_tokens_shared=""))
    with open(os.path.join(OUT, f"{st}_join.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    tv = sum(u["votes"] for u in units) or 1
    s = dict(state=st, rule=rule_text,
             units_total=len(units), units_excluded_nonplace=len(excl),
             votes_excluded_share=round(sum(u["votes"] for u in excl) / tv, 4),
             units_place=len(place), units_matched=len(matched),
             votes_matched_share=round(sum(u["votes"] for u in matched) / tv, 4),
             features_total=len(feats), features_matched=feat_hit,
             tiers=dict(tiers), cardinality=dict(card),
             **(county_cover(st, units, feats, per_feat, fid_of)),
             name_check=f"{agree[0]}/{agree[1]} matched pairs share a name token" if agree[1] else "no names on one side",
             unmatched_units_sample=[f"{u['county']}: {u['precinct']} ({u['precinct_id']})" for u in unmatched[:12]],
             unmatched_features_sample=[fname(f) for f in feats if not per_feat[fid_of(f)]][:12],
             excluded_sample=sorted(set(u["precinct"] for u in excl))[:10],
             spot_check=[f"{u['county']}: {u['precinct']} -> {' / '.join(fname(f) for f in res[id(u)][1])}"
                         for u in matched[:: max(1, len(matched) // 6)][:6]],
             disagree_sample=[r["precinct"] + " -> " + r["feature_name"] for r in rows if r["name_tokens_shared"] == "no"][:8])
    return s


# ---------------------------------------------------------------- per-state rules
# Each rule returns (tiers | res, fid_of, fname, rule_text[, post]) where
# post(res) runs after the tiers (used for the reviewed fuzzy tier).
def exclude(units, rx=NONPLACE, extra=None):
    for u in units:
        m = rx.search(u["precinct"])
        if m or (extra and extra(u)):
            u["excluded"] = "not a place: " + (m.group(0) if m else "rule")


def fips3(u):
    return u["county_fips"][2:]


def num(s):
    return str(int(s)) if s and s.isdigit() else None


def nm_generic(s):
    """Name normalized for within-county name joins."""
    t = base(s)
    t = re.sub(r"\bWD\b", "WARD", t)
    t = re.sub(r"\bTWP\b|\bTOWNSHIP\b", "TWP", t)
    t = re.sub(r"\b(PRECINCT|PREC|PCT|NO)\b", " ", t)
    t = re.sub(r"\bSAINT\b", "ST", t)
    t = re.sub(r"\bMOUNT\b", "MT", t)
    t = re.sub(r"\b0+(\d)", r"\1", t)
    return t.replace(" ", "")


def strip_lead_num(s):
    """'020 Boston' / '01 - Albion' -> 'Boston' / 'Albion'."""
    return re.sub(r"^\s*\d+\s*(-\s*)?(?=[A-Za-z])", "", s or "")


def rule_AK(units, feats):
    # Units without a precinct code are the HD-level absentee / early /
    # questioned / overseas pools: not places.
    exclude(units, extra=lambda u: u["precinct_id"] == "NA")
    code = lambda s: (re.match(r"\s*(\d{2}-\d{3})", s or "") or [None, None])[1]
    for u in units:
        u["check_name"] = re.sub(r"^\s*\d{2}-\d{3}\s*", "", u["precinct"])
    tiers = [("precinct_id = leading NN-NNN of Precinct_N", lambda u: code(u["precinct_id"]),
              lambda f: code(f["Precinct_N"]))]
    return tiers, lambda f: f["Precinct_N"][:6], lambda f: re.sub(r"^\s*\d{2}-\d{3}\s*", "", f["Precinct_N"]), \
        "results precinct_id (HD-precinct code, e.g. 17-520) = leading code of Precinct_N; statewide key (codes are unique statewide)"


def rule_IN(units, feats):
    spec = importlib.util.spec_from_file_location("in_join", IN_JOIN)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    exclude(units)
    # Bijective, county by county, exactly the tiers of join_enr_statewide.py
    res = {}
    by_c = collections.defaultdict(list)
    for f in feats:
        by_c["18" + f["county"].zfill(3)].append(f)
    by_u = collections.defaultdict(list)
    for u in units:
        if not u.get("excluded"):
            by_u[u["county_fips"]].append(u)
    for cf, us in by_u.items():
        cname = m.base(us[0]["county"])
        left = {}
        for f in by_c.get(cf, []):
            left.setdefault(m.norm(f["p26"]), f)
        pending = []
        for u in us:
            k = m.norm(u["precinct"])
            if k in left:
                res[id(u)] = ("exact", [left.pop(k)])
            else:
                pending.append(u)
        for label, fn in m.TIERS(cname):
            if not pending:
                break
            idx = collections.defaultdict(list)
            for k in left:
                idx[fn(k)].append(k)
            still = []
            for u in pending:
                cand = [c for c in idx.get(fn(m.norm(u["precinct"])), []) if c in left]
                if len(cand) == 1:
                    res[id(u)] = (label, [left.pop(cand[0])])
                else:
                    still.append(u)
            pending = still
    return res, lambda f: f["p26_stfid"], lambda f: f["p26"], \
        "sources.csv IN rule: normalized precinct NAME within county -> p26 (the tiers of IN-2026-precinct-sources/join_enr_statewide.py, bijective)"


def dz(s):
    """Leading zeros off every digit run: 'C04' -> 'C4', '045B' -> '45B'."""
    return re.sub(r"(?<!\d)0+(?=\d)", "", s)


def la_unit(u):
    """Results 'WW/PPP' -> (ward, precinct). Ward 00 with a 'W-P' precinct
    ('00/1-1' Sabine, '00/01-01' Caddo) is a ward-style label written the
    other way round."""
    m = re.match(r"^\s*(\d+)\s*/\s*(.+?)\s*$", u["precinct"])
    if not m:
        return None, None
    w, p = int(m.group(1)), m.group(2).upper()
    m2 = re.match(r"^(\d+)\s*-\s*(\d+[A-Z]?)$", p)
    if w == 0 and m2:
        w, p = int(m2.group(1)), m2.group(2)
    return w, p


def la_feat(f):
    v = (f.get("VTD") or "").strip().upper().replace(" ", "")
    m = re.match(r"^(\d+)-(\w+)$", v)
    return (int(m.group(1)), dz(m.group(2))) if m else (0, dz(v.replace("-", "")))


SPLIT = re.compile(r"(?<=[0-9A-Z])\s*(-\s*\d+|\s+[A-Z]{1,2})$")


def rule_LA(units, feats):
    exclude(units)
    cf = lambda f: f["COUNTYFP20"]
    def k_ward(u, fold=False):
        w, p = la_unit(u)
        if p is None:
            return None
        p = SPLIT.sub("", p) if fold else p
        return (fips3(u), w, dz(p.replace(" ", "")))
    def k_noward(u, fold=False):
        w, p = la_unit(u)
        if p is None:
            return None
        p = SPLIT.sub("", p) if fold else p
        return (fips3(u), dz(re.sub(r"[^A-Z0-9]", "", p)))
    def k_jeff(u, fold=False):
        # Jefferson: 'H001' / 'K013A' -> feature '1-H' / '13-KA' (letters = municipality)
        w, p = la_unit(u)
        m = re.match(r"^([A-Z]+)0*(\d+)([A-Z]?)$", (p or "").replace(" ", ""))
        if not m or w != 0:
            return None
        return (fips3(u), int(m.group(2)), m.group(1) + ("" if fold else m.group(3)))
    f_ward = lambda f: (cf(f),) + la_feat(f)
    f_noward = lambda f: (cf(f), la_feat(f)[1]) if la_feat(f)[0] == 0 else None
    tiers = [("parish + ward + precinct = COUNTYFP20 + VTD 'W-P'", k_ward, f_ward),
             ("parish + Jefferson letter-prefix precinct = VTD 'N-LL'", k_jeff, f_ward),
             ("parish + precinct (no-ward layer: ward ignored, separators dropped) = VTD", k_noward, f_noward),
             ("split part folded onto its precinct ('002 A', '04 -1', 'C04 AK' -> base) REVIEW",
              lambda u: k_ward(u, True), f_ward),
             ("split part folded, no-ward layer REVIEW", lambda u: k_noward(u, True), f_noward),
             ("Jefferson split letter folded (K006A -> 6-K) REVIEW", lambda u: k_jeff(u, True), f_ward)]
    return tiers, lambda f: f["GEOID20"], lambda f: f["VTD"], \
        ("parish FIPS + results 'WW/PPP' = COUNTYFP20 + VTD, digit runs compared by value: ward-precinct "
         "parishes as 'W-P'; Jefferson's letter-prefixed codes as 'N-LL'; no-ward parishes on the precinct "
         "alone; then split parts ('A'/'B', '-1'/'-2', 'AK'/'LZ' suffixes) folded onto their precinct")


def rule_MN(units, feats):
    exclude(units)
    def uk(u):
        m = re.match(r"^(\d+)-(\d{4})$", u["precinct_id"])
        return (strip0(m.group(1)), m.group(2)) if m else None
    return [("precinct_id CC-PPPP = countycode + pctcode", uk,
             lambda f: (strip0(f["countycode"]), f["pctcode"]))], \
        lambda f: f["vtdid"], lambda f: f["pctname"], \
        "results precinct_id 'CC-PPPP' (SoS county code - precinct code) = countycode + pctcode (vtdid)"


def rule_DE(units, feats):
    exclude(units)
    return [("precinct_id RD-ED = RDED", lambda u: u["precinct_id"], lambda f: f["RDED"])], \
        lambda f: f["RDED"], lambda f: "Election District " + f["RDED"], \
        "results precinct_id 'RD-ED' = RDED (representative district - election district)"


def rule_KY(units, feats):
    exclude(units)
    code = lambda s: (re.match(r"^\s*([A-Z]\d{3}[A-Z]?)\b", (s or "").upper()) or [None, None])[1]
    for u in units:
        u["check_name"] = re.sub(r"^\s*[A-Z]\d{3}[A-Z]?\s*-?\s*", "", u["precinct"], flags=re.I)
    tiers = [("county + precinct code = CoFIPS_str + PrecinctCode",
              lambda u: (fips3(u), code(u["precinct_id"]) or code(u["precinct"])),
              lambda f: (f["CoFIPS_str"], (f["PrecinctCode"] or "").upper())),
             ("county + code with split-letter suffix dropped (A114A -> A114) REVIEW",
              lambda u: (fips3(u), (code(u["precinct_id"]) or code(u["precinct"]) or "")[:4] or None),
              lambda f: (f["CoFIPS_str"], (f["PrecinctCode"] or "").upper()))]
    return tiers, lambda f: f["PrecinctID"], lambda f: f["PrecinctName"], \
        "county FIPS + the precinct code leading precinct_id (A102; Fayette writes 'A101-ALEXANDRIA') = CoFIPS_str + PrecinctCode; then split-letter suffixes folded onto the base precinct"


def rule_WA(units, feats):
    exclude(units)
    lead = lambda s: (re.match(r"^\D{0,6}?(\d+)", s or "") or [None, None])[1]
    trail = lambda s: (re.search(r"(\d+)\s*$", s or "") or [None, None])[1]
    dropnum = lambda s: base(re.sub(r"[-#_]?\s*\d+(\.\d+)?\s*$", "", s or "")) or None
    c = lambda u: u["county_fips"]
    tiers = [
        ("name = PrecinctNa", lambda u: (c(u), base(u["precinct"])), lambda f: (f["County"], base(f["PrecinctNa"]))),
        ("leading number = PrecinctNu", lambda u: (c(u), num(lead(u["precinct"]))), lambda f: (f["County"], num(f["PrecinctNu"]))),
        ("trailing number = PrecinctNu", lambda u: (c(u), num(trail(u["precinct"]))), lambda f: (f["County"], num(f["PrecinctNu"]))),
        ("name minus number = PrecinctNa minus number (single hit only)", lambda u: (c(u), dropnum(u["precinct"])),
         lambda f: (f["County"], dropnum(f["PrecinctNa"])), "unique"),
    ]
    return tiers, lambda f: f["St_Code"], lambda f: f"{f['PrecinctNu']} {f['PrecinctNa']}", \
        "within county: precinct name = PrecinctNa, else the label's leading or trailing number = PrecinctNu (by value; '1001.01'-style parts fold onto 1001), else names with numbers dropped"


def name_rule(units, feats, cf_u, cf_f, fields, fid_of, fname, text, thr=0.85):
    """Shared tiers for states joined on precinct NAME within county."""
    exclude(units)
    tiers = []
    for fld in fields:
        tiers.append((f"county + name = {fld}", lambda u: (cf_u(u), base(u["precinct"])),
                      (lambda fld: lambda f: (cf_f(f), base(f[fld])))(fld)))
    for fld in fields:
        tiers.append((f"county + normalized name = {fld}", lambda u: (cf_u(u), nm_generic(u["precinct"])),
                      (lambda fld: lambda f: (cf_f(f), nm_generic(f[fld])))(fld)))
    for fld in fields:
        tiers.append((f"county + normalized name, leading number dropped = {fld}",
                      lambda u: (cf_u(u), nm_generic(strip_lead_num(u["precinct"]))),
                      (lambda fld: lambda f: (cf_f(f), nm_generic(strip_lead_num(f[fld]))))(fld)))
    post = lambda res: fuzzy(units, feats, res, cf_u, cf_f,
                             lambda u: nm_generic(strip_lead_num(u["precinct"])),
                             lambda f: nm_generic(strip_lead_num(f[fields[0]])), fid_of, thr)
    return tiers, fid_of, fname, text + f"; last, a fuzzy tier (difflib >= {thr}, mutual unique best within county, flagged REVIEW)", post


def rule_AR(units, feats):
    tiers, fid_of, fname, text, post = name_rule(units, feats, fips3, lambda f: f["county_fips"], ("precinct", "precinct_code_1"),
                     lambda f: f["globalid"], lambda f: f["precinct"],
                     "within county: precinct name = precinct / precinct_code_1 (normalized: case, punctuation, 'Precinct', 'No.', Wd/Ward, spaces, leading zeros, a leading 'NN -' number). The results' precinct_id is a Tally internal id, not used")
    cf = lambda f: f["county_fips"]
    lead = lambda s: (re.match(r"^\s*0*(\d+)\b", s or "") or [None, None])[1]
    TAG = re.compile(r"(\s+|/)(S?T?R|LG|SD|HD|C)\d+\b|\.\d+\s*$", re.I)
    untag = lambda s: nm_generic(strip_lead_num(TAG.sub(" ", s or "")))
    noward = lambda s: nm_generic(re.sub(r"\bWARD\b", " ", base(strip_lead_num(s))))
    tiers += [("county + leading code = all-digit precinct name (Lonoke '010 MAGNESS TWP' = '010')",
               lambda u: (fips3(u), lead(u["precinct"])),
               lambda f: (cf(f), lead(f["precinct"])) if re.fullmatch(r"\s*\d+\s*", f["precinct"] or "") else None, "unique"),
              ("county + name with district tags dropped ('Aurelle SR97', '0101/LG44', '10F131.1') REVIEW",
               lambda u: (fips3(u), untag(u["precinct"])), lambda f: (cf(f), untag(f["precinct"])), "unique"),
              ("county + name with the word WARD dropped ('DEWITT WARD 1' = 'DeWitt 1')",
               lambda u: (fips3(u), noward(u["precinct"])), lambda f: (cf(f), noward(f["precinct"])), "unique")]
    return tiers, fid_of, fname, text + "; then leading codes, district tags (SR97, LG44, .1) and the word Ward dropped", post


def rule_MT(units, feats):
    tiers, fid_of, fname, text, post = name_rule(
        units, feats, fips3, lambda f: f["COUNTYFP20"] or "", ("NAME", "SOSPRECINC", "PrecinctNa"),
        lambda f: f["GEOID20"] or f["ID_UK"], lambda f: f["NAME"],
        "within county: precinct name = NAME / SOSPRECINC / PrecinctNa (then normalized). The results' precinct_id is the SoS feed's internal id, not used")
    # Powell writes 'PCT 01' where the layer writes 'PRECINCT #1.80' (number.HD)
    pnum = lambda s: (re.match(r"^\s*(?:PCT|PRECINCT|PREC|P)\s*#?\s*0*(\d+)(?:\.\d+)?\s*$", (s or "").upper()) or [None, None])[1]
    tiers.append(("county + bare precinct number (PCT 01 = PRECINCT #1.80)", lambda u: (fips3(u), pnum(u["precinct"])),
                  lambda f: (f["COUNTYFP20"], pnum(f["NAME"]))))
    return tiers, fid_of, fname, text + "; bare precinct numbers matched by value", post


def rule_ND(units, feats):
    exclude(units)
    return [("precinct = Precinct (all its parts)", lambda u: u["precinct"].strip(), lambda f: (f["Precinct"] or "").strip())], \
        lambda f: f["PPartID"], lambda f: f["Precinct"], \
        "results precinct (6-digit code, e.g. 080701) = Precinct; the layer is precinct PARTS (splits by city, school, ward ...), so one unit maps to all its parts (1:N)"


def rule_SC(units, feats):
    return name_rule(units, feats, fips3, lambda f: (f["FIPS"] or "").zfill(3), ("PName", "Name"),
                     lambda f: (f["FIPS"] or "").zfill(3) + "-" + f["PCode"], lambda f: f["PName"],
                     "within county: precinct name = PName / Name (normalized). Clarity results carry no precinct code")


def rule_VA(units, feats):
    exclude(units)
    loc = lambda f: (f.get("LocalityFI") or f.get("LocFIPS") or "").zfill(3)
    code = lambda v: str(int(v)) if v and v.strip().isdigit() else None
    for u in units:
        u["check_name"] = re.sub(r"^\s*\d+\s*-\s*", "", u["precinct"])
    nmu = lambda u: nm_generic(u["check_name"])
    nmf = lambda f: nm_generic(f["PrecinctNa"])
    pid = lambda u: code(u["precinct_id"]) or code((re.match(r"^\s*(\d+)", u["precinct"]) or [None, None])[1])
    # Code AND name first; then name alone (unique), because some localities
    # renumbered (Prince William's 215 SAUNDERS vs layer 215 Rosa Parks); code
    # alone last, flagged for review.
    tiers = [("locality + precinct code + name = LocalityFI + PrecinctFI + PrecinctNa",
              lambda u: (fips3(u), pid(u), nmu(u)), lambda f: (loc(f), code(f["PrecinctFI"]), nmf(f))),
             ("locality + name = PrecinctNa (unique)", lambda u: (fips3(u), nmu(u)),
              lambda f: (loc(f), nmf(f)), "unique"),
             ("locality + precinct code only, names differ REVIEW",
              lambda u: (fips3(u), pid(u)), lambda f: (loc(f), code(f["PrecinctFI"])))]
    return tiers, lambda f: f"{loc(f)}-{f['PrecinctFI']}", lambda f: f["PrecinctNa"], \
        "locality FIPS + precinct code (results precinct_id, by value) AND name = LocalityFI/LocFIPS + PrecinctFI + PrecinctNa; then name alone; then code alone (flagged REVIEW: renamed or renumbered precincts)"


def rule_TX(units, feats):
    exclude(units)
    cf = lambda f: (f["CNTY"] or "").zfill(3)
    # separators kept as '-' so Nueces '1 - 02' (precinct 1, part 02) never reads as precinct 102
    canon = lambda s: dz(re.sub(r"[^A-Z0-9]+", "-", (s or "").upper()).strip("-"))
    lead = lambda s: (re.match(r"^\s*0*(\d+)", s or "") or [None, None])[1]
    trail = lambda s: (re.search(r"\b0*(\d+)\s*$", s or "") or [None, None])[1]
    fnum = lambda f: str(int(f["PREC"])) if (f["PREC"] or "").isdigit() else None
    tiers = [("county + precinct label = PREC (digit runs by value)", lambda u: (fips3(u), canon(u["precinct"])),
              lambda f: (cf(f), canon(f["PREC"]))),
             ("county + leading precinct number = PREC; split/ballot-style parts ('1005 - F99', '4640-01', '137 - BS1') fold N:1",
              lambda u: (fips3(u), lead(u["precinct"])), lambda f: (cf(f), fnum(f))),
             ("county + trailing number = PREC ('Bald Prairie 4' = 0004) REVIEW",
              lambda u: (fips3(u), trail(u["precinct"])), lambda f: (cf(f), fnum(f)))]
    return tiers, lambda f: f["PCTKEY"], lambda f: f["PREC"], \
        "county FIPS (layer CNTY is the FIPS code) + precinct label = PREC by value; then the label's leading number (split and ballot-style parts fold onto the precinct); then a trailing number. Layer is the MARCH 2026 PRIMARY precinct set"


def rule_NC(units, feats):
    # NC gives every real precinct a code; the code-less units are the county
    # pools (one-stop early-voting sites 'EV ...', absentee, provisional,
    # transfer, curbside 'CV', 'SPARE'), which carry votes but no geography.
    exclude(units, extra=lambda u: u["precinct_id"] == "NA" or u["precinct"].strip().upper() == "CV")
    tiers = [("county name + precinct code = county_nam + prec_id (sources.csv NC rule <COUNTY>-:-<Precinct>)",
              lambda u: (base(u["county"]), (u["precinct_id"] if u["precinct_id"] != "NA" else u["precinct"]).strip().upper()),
              lambda f: (base(f["county_nam"]), (f["prec_id"] or "").strip().upper())),
             ("county name + precinct code, leading zeros ignored",
              lambda u: (base(u["county"]), dz((u["precinct_id"] if u["precinct_id"] != "NA" else u["precinct"]).strip().upper())),
              lambda f: (base(f["county_nam"]), dz((f["prec_id"] or "").strip().upper())), "unique")]
    return tiers, lambda f: f"{f['county_nam']}-:-{f['prec_id']}", lambda f: f["enr_desc"], \
        "sources.csv NC rule <COUNTY>-:-<Precinct>: county name + results precinct code = county_nam + prec_id; then leading zeros ignored (single hit only)"


GA_ABBR = [(r"\bMS\b", "MIDDLE SCHOOL"), (r"\bES\b", "ELEMENTARY SCHOOL"), (r"\bHS\b", "HIGH SCHOOL"),
           (r"\bBC\b", "BAPTIST CHURCH"), (r"\bUMC\b", "UNITED METHODIST CHURCH"), (r"\bCO\b", "COUNTY"),
           (r"\bGOVT\b", "GOVERNMENT"), (r"\bCOMM\b", "COMMUNITY"), (r"\bCTR\b", "CENTER"),
           (r"\bN\b", "NORTH"), (r"\bS\b", "SOUTH"), (r"\bE\b", "EAST"), (r"\bW\b", "WEST")]
# words too common in Georgia's polling-place labels to say two names are one place
GA_STOP = {"CHURCH", "BAPTIST", "METHODIST", "UNITED", "SCHOOL", "MIDDLE", "ELEMENTARY", "HIGH", "CENTER",
           "COMMUNITY", "COUNTY", "FIRE", "STATION", "NORTH", "SOUTH", "EAST", "WEST", "PRECINCT", "CITY",
           "HALL", "LIBRARY", "PARK", "ROAD", "BUILDING", "FIRST", "SENIOR", "CITIZENS", "ANNEX", "CIVIC",
           "RECREATION", "DEPARTMENT", "OFFICE", "ELECTIONS", "VOLUNTEER", "MOUNT", "SAINT", "GROVE", "CREEK"}


def ga_name(s):
    t = base(strip_lead_num(s or ""))
    for a, b in GA_ABBR:
        t = re.sub(a, b, t)
    return t


def ga_words(s):
    return {w for w in re.findall(r"[A-Z]{4,}", ga_name(s)) if w not in GA_STOP}


def rule_GA(units, feats):
    # The layer is the Reapportionment Office's 2024 compilation (the 2026 one
    # is posted only after the cycle), so a precinct a county split, merged or
    # recoded since then is left unplaced rather than forced onto a 2024 shape.
    # Order matters: some counties renumbered (Paulding dropped 0016C
    # Yorkville and moved 0017C-0021B down one; Burke's 16 is the layer's 14),
    # so after code AND name agree, a name match comes before a code match,
    # and a code alone may take only a shape no name has claimed.
    exclude(units)
    cf = lambda f: (f["FIPS"] or "")[2:]
    fid = lambda f: f["DISTRICT"]
    code = lambda s: dz(re.sub(r"[^A-Z0-9]", "", (s or "").upper())) or None
    for u in units:
        u["check_name"] = u["precinct"]
    nmu = lambda u: nm_generic(ga_name(u["precinct"]))
    nmf = lambda f: nm_generic(ga_name(f["PRECINCT_N"]))
    tiers = [("county + precinct code + name = FIPS + PRECINCT_I + PRECINCT_N",
              lambda u: (fips3(u), code(u["precinct_id"]), nmu(u)), lambda f: (cf(f), code(f["PRECINCT_I"]), nmf(f))),
             ("county + name = PRECINCT_N (unique; codes differ: renumbered)", lambda u: (fips3(u), nmu(u)),
              lambda f: (cf(f), nmf(f)), "unique")]

    def post(res):
        taken = {fid(f) for _, fs in res.values() for f in fs}
        idx = collections.defaultdict(list)
        for f in feats:
            if fid(f) not in taken and code(f["PRECINCT_I"]):
                idx[(cf(f), code(f["PRECINCT_I"]))].append(f)
        # A code alone is refused when the unit's name shares a distinctive
        # word with an orphan: an unclaimed 2024 shape whose code no 2026
        # unit carries (Burke's 2026 '1 Sardis Original' vs the layer's
        # '9 SARDIS', a code Burke no longer uses).
        codes26 = {(fips3(u), code(u["precinct_id"])) for u in units}
        orphan_w = collections.defaultdict(list)
        for f in feats:
            if fid(f) not in taken and (cf(f), code(f["PRECINCT_I"])) not in codes26:
                orphan_w[cf(f)].append((fid(f), ga_words(f["PRECINCT_N"])))
        refused = 0
        for u in units:
            if u.get("excluded") or id(u) in res:
                continue
            hit = idx.get((fips3(u), code(u["precinct_id"])))
            if hit and len(hit) == 1:
                uw, fw = ga_words(u["precinct"]), ga_words(hit[0]["PRECINCT_N"])
                if not (uw & fw) and any(uw & w for k, w in orphan_w[cf(hit[0])]):
                    refused += 1
                    continue
                res[id(u)] = ("county + precinct code, names differ (polling-place labels) REVIEW", hit)
                taken.add(fid(hit[0]))
        return fuzzy(units, feats, res, fips3, cf, nmu, nmf, fid, 0.85)
    return tiers, fid, lambda f: f["PRECINCT_N"], \
        ("county FIPS + precinct code (results precinct_id; case, punctuation, leading zeros ignored) AND name = FIPS + PRECINCT_I + PRECINCT_N; "
         "then name alone (unique: renumbered precincts); then code alone onto a shape no name claimed (REVIEW); last a fuzzy name tier. "
         "Layer is the 2024 general's precincts"), post

# ---------------------------------------------------------------- main

def rule_HI(units, feats):
    exclude(units)
    return [("precinct_id DD-PP = dp", lambda u: u["precinct_id"].strip(), lambda f: (f["dp"] or "").strip())], \
        lambda f: f["dp"], lambda f: "District-precinct " + f["dp"], \
        "results precinct_id 'DD-PP' (house district - precinct) = dp; the layer is the Office of Elections' 2024 precinct set"


# Massachusetts results write the town as the Secretary's short form
# ("N. Adams", "Manchester-by-the-Sea"); the layer's TOWN is upper case and
# spelled out. Normalize both sides to letters only after expanding the
# compass abbreviations.
MA_TOWN_ABBR = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST", "MT": "MOUNT"}


def ma_town(s):
    s = (s or "").upper().replace("-BY-THE-SEA", "")
    s = re.sub(r"\b(N|S|E|W|MT)\.?(?=\s)", lambda m: MA_TOWN_ABBR[m.group(1)], s)
    return re.sub(r"[^A-Z]", "", s)


def ma_unit(u):
    m = re.match(r"^\s*(.+?),\s*(?:Ward\s+(\w+)\s+)?Precinct\s+(\w+)\s*$", u["precinct"], re.I)
    return (ma_town(m.group(1)), (m.group(2) or "-").upper().lstrip("0") or "-", m.group(3).upper().lstrip("0")) if m else None


def ma_feat(f):
    w = (f["WARD"] or "").strip().upper().lstrip("0") or "-"
    return (ma_town(f["TOWN"]), w, (f["PRECINCT"] or "").strip().upper().lstrip("0"))


def rule_MA(units, feats):
    exclude(units)
    # Some towns number wards and precincts together ("Ward 1 Precinct 1" in the
    # results, precinct "1-A" or ward-less "Precinct 1" in the layer), and a
    # precinct split by a district line reports as 5A where the layer has 5.
    def no_ward(k):
        return (k[0], k[2]) if k else None
    def fold(k):
        if not k:
            return None
        m = re.match(r"^(\d+)[A-Z]$", k[2])
        return (k[0], k[1], m.group(1)) if m else None
    def lfold(k):   # lettered precinct split by a district line: A1, AN, BE -> A, B
        if not k:
            return None
        m = re.match(r"^([A-Z])[A-Z0-9]$", k[2])
        return (k[0], k[1], m.group(1)) if m else None
    def ward_dash(f):   # layer PRECINCT '1-A' with no WARD = results Ward 1 Precinct A
        m = re.match(r"^(\d+)-([A-Z0-9]+)$", (f["PRECINCT"] or "").strip().upper())
        return (ma_town(f["TOWN"]), m.group(1), m.group(2)) if m else None
    tiers = [("town + ward + precinct = TOWN + WARD + PRECINCT", ma_unit, ma_feat),
             ("town + ward + precinct = TOWN + PRECINCT 'W-P'", ma_unit, ward_dash),
             ("town + precinct, ward ignored (unique)", lambda u: no_ward(ma_unit(u)), lambda f: no_ward(ma_feat(f)), "unique"),
             ("town + ward + precinct with split letter dropped (5A -> 5) REVIEW", lambda u: fold(ma_unit(u)), ma_feat),
             ("town + ward + lettered precinct split dropped (A1, AN -> A) REVIEW", lambda u: lfold(ma_unit(u)), ma_feat),
             ("town + ward + lettered precinct split dropped, layer 'W-P' (6 AN -> 6-A) REVIEW", lambda u: lfold(ma_unit(u)), ward_dash)]
    def post(res):
        # A town whose results units and layer shapes ALL went unmatched has
        # re-precincted since 2022 (Warren: results A and B, layer 1); the
        # town as a whole is still the same ground, so its units are drawn
        # together on its shapes.
        hit = {f["_fid"] for _, fs in res.values() for f in fs}
        ftown = collections.defaultdict(list)
        for f in feats:
            ftown[ma_town(f["TOWN"])].append(f)
        utown = collections.defaultdict(list)
        for u in units:
            k = ma_unit(u)
            if k and not u.get("excluded"):
                utown[k[0]].append(u)
        for t, us in utown.items():
            fs = ftown.get(t, [])
            if fs and all(id(u) not in res for u in us) and not any(f["_fid"] in hit for f in fs):
                for u in us:
                    res[id(u)] = ("whole town: every unit and every shape unmatched (re-precincted) REVIEW", fs)
        return res
    return tiers, lambda f: f["_fid"], lambda f: f["WP_NAME"], \
        "results 'Town, [Ward W ]Precinct P' = TOWN + WARD + PRECINCT (towns normalized: N. = NORTH); then the layer's 'W-P' precincts; then town + precinct ignoring ward (unique); then district-split suffixes folded (5A -> 5, A1/AN -> A); a town with nothing matched on either side is drawn whole", post



def main():
    states = [s.upper() for s in sys.argv[1:]] or sorted(
        n[5:7] for n in globals() if re.match(r"rule_[A-Z]{2}$", n))
    summ_path = os.path.join(OUT, "summary.json")
    summary = json.load(open(summ_path)) if os.path.exists(summ_path) else {}
    for st in states:
        rule = globals().get(f"rule_{st}")
        gname, feats = read_features(st)
        rmeta, units = read_units(st)
        if rule is None or feats is None or units is None:
            why = ("no boundary GeoPackage" if feats is None else
                   "no results CSV in US-House" if units is None else "no join rule written")
            summary[st] = dict(state=st, results_join=f"not attempted: {why}")
            print(f"== {st}: not attempted ({why})")
            continue
        out = rule(units, feats)
        if isinstance(out[0], dict):
            res, fid_of, fname, text = out[:4]
        else:
            tiers, fid_of, fname, text = out[:4]
            res = match(units, feats, tiers, fid_of, fname)
        if len(out) > 4:
            res = out[4](res)
        s = report(st, units, feats, res, fid_of, fname, text)
        # features in counties the results cover (some results files miss counties)
        s["results_csv"] = os.path.relpath(rmeta["path"], ROOT)
        s["results_csv_sha256"] = rmeta["sha256"]
        s["boundary_gpkg"] = gname
        s["results_join"] = (f"{s['units_matched']}/{s['units_place']} results units placed "
                             f"({s['units_excluded_nonplace']} non-place units excluded); "
                             f"{s['features_matched']}/{s['features_total']} features hit")
        summary[st] = s
        print(f"== {st}: {s['results_join']}; tiers {s['tiers']}; card {s['cardinality']}; {s['name_check']}")
        if s["unmatched_units_sample"]:
            print("   unmatched units:", s["unmatched_units_sample"][:8])
        if s["disagree_sample"]:
            print("   name disagreements:", s["disagree_sample"][:5])
    os.makedirs(OUT, exist_ok=True)
    with open(summ_path, "w") as fh:
        json.dump(summary, fh, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()

