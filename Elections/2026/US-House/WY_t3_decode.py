#!/usr/bin/env python3
"""Decode the four Wyoming SoS Precinct-by-Precinct PDFs that use Type3 fonts
with no /ToUnicode map (Converse, Laramie, Lincoln, Park).

pdftotext emits mojibake for these: the fonts are vector CharProc programs with
meaningless glyph names, so the character identity is nowhere in the file.  The
map is recovered by hashing each CharProc stream (coordinates rounded to 3 dp,
because the same glyph differs between pages only by last-digit rounding) and
solving hash -> character against known plaintext anchored BY POSITION on every
page: the title, the date line, "UNOFFICIAL RESULTS", the contest name, the
"Page N of M" footer (which supplies all ten digits across the page set) and the
column headers.  Nothing is guessed: a decoded table is accepted only if it
reproduces the county's own printed Total row exactly.

Usage:  python3 -I WY_t3_decode.py <pbp_dir> <out.json>
        pbp_dir holds Converse.pdf Laramie.pdf Lincoln.pdf Park.pdf
Writes {county: {"rows": [[label, [7 ints]], ...], "total": [7 ints]}}.
"""
import collections, hashlib, json, os, re, sys
from pypdf import PdfReader
from pypdf.generic import ContentStream, NumberObject, FloatObject

NUMRE = re.compile(rb'-?\d*\.\d+')
def norm(b):
    def f(m):
        return b"%.3f" % round(float(m.group(0)), 3)
    return NUMRE.sub(f, b)
from pypdf import PdfReader
from pypdf.generic import ContentStream, NumberObject, FloatObject

def getobj(o):
    return o.get_object() if hasattr(o, "get_object") else o

def font_info(reader):
    info = {}
    for p in reader.pages:
        res = getobj(p.get("/Resources"))
        if not res: continue
        fd = getobj(res.get("/Font"))
        if not fd: continue
        for k, v in fd.items():
            ind = v.indirect_reference.idnum if getattr(v, "indirect_reference", None) else id(v)
            if ind in info: continue
            o = getobj(v)
            if o.get("/Subtype") != "/Type3":
                info[ind] = None; continue
            enc = getobj(o.get("/Encoding"))
            diffs = enc.get("/Differences") if isinstance(enc, dict) else None
            cp = getobj(o.get("/CharProcs")) or {}
            fm = [float(x) for x in getobj(o.get("/FontMatrix"))]
            fc = int(o.get("/FirstChar", 0))
            widths = [float(x) for x in getobj(o.get("/Widths")) or []]
            hashes = {}
            if diffs:
                code = 0
                for e in diffs:
                    if isinstance(e, (int, NumberObject)): code = int(e)
                    else:
                        try: data = cp[str(e)].get_data()
                        except Exception: data = b""
                        hashes[code] = hashlib.md5(norm(data)).hexdigest()[:12]
                        code += 1
            info[ind] = {"h": hashes, "fm": fm, "fc": fc, "w": widths}
    return info

def mul(a, b):
    return [a[0]*b[0]+a[1]*b[2], a[0]*b[1]+a[1]*b[3],
            a[2]*b[0]+a[3]*b[2], a[2]*b[1]+a[3]*b[3],
            a[4]*b[0]+a[5]*b[2]+b[4], a[4]*b[1]+a[5]*b[3]+b[5]]

def page_glyphs(page, finfo):
    out = []
    try: cs = ContentStream(page.get_contents(), page.pdf)
    except Exception: return out
    res = getobj(page.get("/Resources")); fd = getobj(res.get("/Font")) or {}
    name2id = {str(k): (v.indirect_reference.idnum if getattr(v, "indirect_reference", None) else id(v)) for k, v in fd.items()}
    cur = None; fs = 1.0; Tc = 0.0; Tw = 0.0; Th = 1.0; Trise = 0.0
    tm = [1,0,0,1,0,0]; tlm = list(tm); cm = [1,0,0,1,0,0]; stack = []; TL = 0.0
    for operands, op in cs.operations:
        o = op.decode("ascii","replace") if isinstance(op, bytes) else str(op)
        try:
            if o == "q": stack.append(list(cm))
            elif o == "Q":
                if stack: cm = stack.pop()
            elif o == "cm": cm = mul([float(x) for x in operands], cm)
            elif o == "BT": tm = [1,0,0,1,0,0]; tlm = list(tm)
            elif o == "Tf": cur = name2id.get(str(operands[0])); fs = float(operands[1])
            elif o == "Tc": Tc = float(operands[0])
            elif o == "Tw": Tw = float(operands[0])
            elif o == "Tz": Th = float(operands[0])/100.0
            elif o == "TL": TL = float(operands[0])
            elif o == "Ts": Trise = float(operands[0])
            elif o == "Tm": tm = [float(x) for x in operands]; tlm = list(tm)
            elif o in ("Td","TD"):
                if o == "TD": TL = -float(operands[1])
                tlm = mul([1,0,0,1,float(operands[0]),float(operands[1])], tlm); tm = list(tlm)
            elif o == "T*":
                tlm = mul([1,0,0,1,0,-TL], tlm); tm = list(tlm)
            elif o in ("Tj","TJ","'",'"'):
                if o in ("'",'"'):
                    tlm = mul([1,0,0,1,0,-TL], tlm); tm = list(tlm)
                items = operands[-1] if o == "TJ" else operands[0]
                if o != "TJ": items = [items]
                fi = finfo.get(cur)
                for it in items:
                    if isinstance(it, (int, float, NumberObject, FloatObject)):
                        tm = mul([1,0,0,1, -float(it)/1000.0*fs*Th, 0], tm); continue
                    raw = it.original_bytes if hasattr(it, "original_bytes") else (it if isinstance(it, bytes) else str(it).encode("latin-1","replace"))
                    for bc in raw:
                        full = mul(tm, cm)
                        h = fi["h"].get(bc) if fi else None
                        out.append((round(full[4],3), round(full[5],3), cur, bc, h))
                        if fi:
                            i = bc - fi["fc"]
                            w0 = fi["w"][i]*fi["fm"][0] if 0 <= i < len(fi["w"]) else 0.0
                        else:
                            w0 = 0.5
                        adv = (w0*fs + Tc + (Tw if bc == 32 else 0.0))*Th
                        tm = mul([1,0,0,1,adv,0], tm)
        except Exception:
            continue
    return out


# ---------------------------------------------------------------- line model
def doc_lines(path):
    reader = PdfReader(path)
    fi = font_info(reader)
    out = {}
    for i, p in enumerate(reader.pages):
        ts = page_glyphs(p, fi)
        groups = []
        for t in sorted(ts, key=lambda t: t[0]):
            if groups and t[0] - groups[-1][0][0] <= 0.6:
                groups[-1].append(t)
            else:
                groups.append([t])
        out[i] = [(round(sum(t[0] for t in g)/len(g), 2),
                   sorted(g, key=lambda t: t[1])) for g in groups]
    return out

CONTESTS = ["United States Senator", "United States Representative", "Governor",
            "Secretary of State", "State Auditor", "State Treasurer",
            "Superintendent of Public Instruction", "Total Ballots Cast by Precinct"]
HDR_LINES = [(4, ["Chuck", "Lisa", "Shawn", "Jeffrey"]),
             (5, ["Write-Ins", "Overvotes", "Undervotes"]),
             (6, ["Gray (R)", "Kinney (D)", "Johnson (L)", "Haggit (C)"]),
             (7, ["Precinct"])]
NUMOK = re.compile(r"[0-9]{1,3}(,[0-9]{3})*$")


class Doc:
    def __init__(self, path, county):
        self.lines = doc_lines(path)
        self.county = county
        self.npages = len(self.lines)
        self.m = {}

    def gs(self, line):
        return [t[4] for t in line[1]]

    def dec(self, seq):
        return "".join(self.m.get(h, "¤") for h in seq)

    def apply(self, seq, k):
        if len(seq) != len(k):
            return False
        for h, c in zip(seq, k):
            if h in self.m and self.m[h] != c:
                raise SystemExit(f"CONFLICT {self.county} {h}: {self.m[h]!r} vs {c!r} in {k!r}")
        for h, c in zip(seq, k):
            self.m[h] = c
        return True

    def fits(self, seq, k):
        """True if seq could spell k: same length, consistent with the map, and
        the glyph-equality pattern matches the character-equality pattern."""
        if len(seq) != len(k):
            return False
        fw, bw = {}, {}
        for h, c in zip(seq, k):
            if h in self.m and self.m[h] != c:
                return False
            if fw.get(h, c) != c or bw.get(c, h) != h:
                return False
            fw[h] = c; bw[c] = h
        return True

    def stage_positional(self):
        """Anchor the four fixed lines on every page."""
        for pg in sorted(self.lines):
            L = self.lines[pg]
            for idx, exp in ((-1, f"Page {pg+1} of {self.npages}"),
                             (0, f"{self.county} County Unofficial Precinct-by-Precinct Summary"),
                             (1, "Wyoming General Election - November 3, 2026"),
                             (2, "UNOFFICIAL RESULTS")):
                if not self.apply(self.gs(L[idx]), exp):
                    raise SystemExit(f"{self.county} pg{pg}: anchor {exp!r} length mismatch")

    def stage_contest(self):
        for _ in range(6):
            n = len(self.m)
            for pg in sorted(self.lines):
                seq = self.gs(self.lines[pg][3])
                ok = [k for k in CONTESTS if self.fits(seq, k)]
                if len(ok) == 1:
                    self.apply(seq, ok[0])
            if len(self.m) == n:
                break

    def contest(self, pg):
        return self.dec(self.gs(self.lines[pg][3]))


def cells(ln, thr=20.0):
    out, cur = [], [ln[0]]
    for i in range(1, len(ln)):
        if ln[i][1] - ln[i-1][1] > thr:
            out.append(cur); cur = [ln[i]]
        else:
            cur.append(ln[i])
    out.append(cur)
    return out


def run(path, county):
    d = Doc(path, county)
    d.stage_positional()
    d.stage_contest()
    house = [pg for pg in sorted(d.lines) if d.contest(pg) == "United States Representative"]
    if not house:
        raise SystemExit(f"{county}: no US House page")
    for pg in house:
        L = d.lines[pg]
        for idx, exp in HDR_LINES:
            cs = cells(L[idx][1])
            if len(cs) != len(exp):
                raise SystemExit(f"{county} pg{pg} ln{idx}: {[d.dec([t[4] for t in c]) for c in cs]}")
            for c, e in zip(cs, exp):
                if not d.apply([t[4] for t in c], e):
                    raise SystemExit(f"{county} pg{pg}: header anchor {e!r}")
    # the thousands separator is the one unresolved glyph inside all-digit cells
    cand = collections.Counter()
    for pg in house:
        for x, ln in d.lines[pg][8:]:
            for c in cells(ln):
                g = [t[4] for t in c]; s = d.dec(g)
                if len(s) > 3 and sum(ch.isdigit() for ch in s) == len(s) - 1:
                    for h, ch in zip(g, s):
                        if ch == "¤":
                            cand[h] += 1
    if len(cand) > 1:
        raise SystemExit(f"{county}: ambiguous separator glyph {cand}")
    for h in cand:
        d.m[h] = ","
    rows, total = [], None
    for pg in house:
        for x, ln in d.lines[pg][8:]:
            cs = [d.dec([t[4] for t in c]) for c in cells(ln)]
            j = "".join(cs)
            if len(cs) == 1:
                seq = [t[4] for t in cells(ln)[0]]
                hit = False
                for k in ("Precincts Continue", "on Next Page"):
                    if d.fits(seq, k):
                        d.apply(seq, k); hit = True; break
                if hit:
                    continue
            if re.fullmatch(r"Page [0-9]+ of [0-9]+", j):
                continue
            if len(cs) != 8:
                raise SystemExit(f"{county} pg{pg} x={x}: {cs}")
            lab, vals = cs[0], cs[1:]
            for v in vals:
                if not NUMOK.fullmatch(v):
                    raise SystemExit(f"{county} pg{pg}: bad number {v!r} in {cs}")
            v = [int(s.replace(",", "")) for s in vals]
            if lab == "Total":
                if total is not None:
                    raise SystemExit(f"{county}: two Total rows")
                total = v
            else:
                if not re.fullmatch(r"[0-9]+-[0-9]+", lab):
                    raise SystemExit(f"{county}: bad precinct label {lab!r}")
                rows.append([lab, v])
    s = [sum(r[1][i] for r in rows) for i in range(7)]
    if total is None or s != total:
        raise SystemExit(f"{county}: {s} != printed Total {total}")
    if len(set(r[0] for r in rows)) != len(rows):
        raise SystemExit(f"{county}: duplicate precinct label")
    return rows, total


if __name__ == "__main__":
    pbp, outp = sys.argv[1], sys.argv[2]
    out = {}
    for county in ("Converse", "Laramie", "Lincoln", "Park"):
        rows, total = run(os.path.join(pbp, county + ".pdf"), county)
        print(f"{county:10s} precincts={len(rows):4d} total={total}  rows sum to printed Total: OK")
        out[county] = {"rows": rows, "total": total}
    json.dump(out, open(outp, "w"), indent=1)
    print("wrote", outp)
