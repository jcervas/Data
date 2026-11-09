#!/usr/bin/env python3
"""Harvest Iowa 2026 General per-county Clarity precinct detail. Serial, records status codes."""
import json, os, sys, time, urllib.request, urllib.error

OUT = sys.argv[1]          # raw dir
COUNTIES = sys.argv[2]     # file, one county name per line, alphabetical
STATE_EID = int(sys.argv[3])
HOST = "https://electionresults.iowa.gov"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

def get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
        "Accept-Encoding": "identity", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status, r.read(), dict(r.headers)

names = [l.rstrip("\n") for l in open(COUNTIES) if l.strip()]
assert len(names) == 99, len(names)
log = []
for i, name in enumerate(names, start=1):
    eid = STATE_EID + i
    slug = name.replace(" ", "_")
    rec = {"county": name, "slug": slug, "eid": eid}
    try:
        st, body, _ = get(f"{HOST}/IA/{slug}/{eid}/current_ver.txt")
        ver = body.decode().strip()
        rec["ver_status"] = st; rec["ver"] = ver
    except Exception as e:
        rec["ver_status"] = f"ERR {e}"; log.append(rec); print(rec, flush=True); continue
    d = os.path.join(OUT, slug)
    os.makedirs(d, exist_ok=True)
    for fn, path in [("detailxml.zip", f"reports/detailxml.zip"),
                     ("electionsettings.json", f"json/en/electionsettings.json"),
                     ("status.json", f"json/status.json")]:
        url = f"{HOST}/IA/{slug}/{eid}/{ver}/{path}"
        try:
            st, body, hdr = get(url)
            rec[fn] = {"status": st, "bytes": len(body), "ctype": hdr.get("Content-Type")}
            if st == 200:
                open(os.path.join(d, fn), "wb").write(body)
                rec[fn]["url"] = url
        except urllib.error.HTTPError as e:
            rec[fn] = {"status": e.code}
        except Exception as e:
            rec[fn] = {"status": f"ERR {e}"}
    log.append(rec)
    print(f"{i:3d} {slug:16s} eid={eid} ver={rec.get('ver')} "
          f"xml={rec.get('detailxml.zip',{}).get('status')}/"
          f"{rec.get('detailxml.zip',{}).get('bytes')}", flush=True)
    time.sleep(0.15)
json.dump(log, open(os.path.join(OUT, "_fetch_log.json"), "w"), indent=1)
print("done", len(log))
