import json, os, sys, time, gzip, urllib.request, concurrent.futures as cf

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "Chrome/131.0 Safari/537.36")
OUT = sys.argv[1]
CLIST = sys.argv[2]
os.makedirs(OUT, exist_ok=True)

def get(url, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                       "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=40) as r:
                b = r.read()
            if b[:2] == b"\x1f\x8b":
                b = gzip.decompress(b)
            return b
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last

rows = [l.strip() for l in open(CLIST) if l.strip()]
def one(line):
    parts = line.split("|")
    county, eid = parts[0], parts[1]
    base = f"https://results.enr.clarityelections.com/WV/{county}/{eid}"
    try:
        ver = get(base + "/current_ver.txt").decode().strip()
    except Exception as e:
        return county, eid, None, f"ver-fail {e}"
    b = f"{base}/{ver}"
    try:
        for name in ("summary", "all", "status"):
            u = {"summary": "/json/en/summary.json",
                 "all": "/json/ALL.json",
                 "status": "/json/status.json"}[name]
            d = get(b + u)
            json.loads(d)
            open(os.path.join(OUT, f"{county}_{eid}_{ver}_{name}.json"), "wb").write(d)
    except Exception as e:
        return county, eid, ver, f"fail {name}: {e}"
    return county, eid, ver, "ok"

with cf.ThreadPoolExecutor(max_workers=8) as ex:
    res = list(ex.map(one, rows))
for c, e, v, s in res:
    print(f"{c:<14}{e}  ver={v}  {s}")
print("ok:", sum(1 for r in res if r[3] == "ok"), "of", len(res))
