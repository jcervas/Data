#!/usr/bin/env python3
"""CT 2026 US House: fetch the SOTS ENR (EMS) exports into _raw/CT.

Usage: python3 -I CT_fetch.py <RAW_DIR>

The statewide Report-tab export is ONE request and is reliable.  The
per-polling-place requests are only needed for polling places whose place
name collides with another in the same town; they MUST be serial -- the
report generator is not concurrency-safe and silently returns header-only
CSVs under parallel load.
"""
import json,os,sys,csv,time,collections,urllib.request,http.cookiejar
RAW,OUT,MULT=sys.argv[1],sys.argv[2],sys.argv[3]
BASE="https://ctemspublic.tgstg.net/"; ENAME="11/03/2026 -- November 2026 State Election"
lk=json.load(open(RAW+"/Lookupdata.json",encoding="utf-8"))
pt={str(p):t for t,ids in lk["townPollingPlaces"].items() for p in ids}
multis={tuple(k.split("|",1)):v for k,v in json.load(open(MULT)).items()}
bulk=collections.Counter()
for r in csv.DictReader(open(RAW+"/CT_2026_report_pollingplace.csv",newline="",encoding="utf-8-sig")):
    if r["Office Name"].startswith("Representative in Congress "):
        bulk[(r["Town Name"],r["Local District"],r["Candidate Name"],r["Party Name"])]+=int(r["Vote Totals"])
cj=http.cookiejar.CookieJar()
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
op.addheaders=[("User-Agent","Mozilla/5.0"),("Referer",BASE)]
op.open(BASE,timeout=60).read()
def fetch(tid,ppid):
    body=json.dumps({"townID":tid+"(","fileType":"csv","Congressional":"1(2(3(4(5(","Senatorial":"",
        "Assembly":"","Probational":"","pollingplaces":ppid+"(","stateOffice":"",
        "electionID":"108","electionName":ENAME}).encode()
    op.open(urllib.request.Request(BASE+"Default.aspx/GetDownloadValues",data=body,
        headers={"Content-Type":"application/json; charset=utf-8"}),timeout=150).read()
    d=op.open(BASE+"Default.aspx",timeout=150).read()
    if not d.startswith(b"Candidate Name"): raise IOError("bad")
    return d
def gsum(pids):
    s=collections.Counter()
    for p in pids:
        fp=os.path.join(OUT,p+".csv")
        if not os.path.exists(fp): return None
        for r in csv.DictReader(open(fp,newline="",encoding="utf-8-sig")):
            if r["Office Name"].startswith("Representative in Congress "):
                s[(r["Town Name"],r["Local District"],r["Candidate Name"],r["Party Name"])]+=int(r["Vote Totals"])
    return s
def want(k):
    return collections.Counter({x:v for x,v in bulk.items() if x[0]==k[0] and x[1]==k[1]})
for rnd in range(1,9):
    off=[k for k in multis if gsum(multis[k])!=want(k)]
    print(f"round {rnd}: {len(off)}/{len(multis)} unverified",flush=True)
    if not off: print("ALL VERIFIED"); break
    for k in off:
        for p in multis[k]:
            for a in range(5):
                try: open(os.path.join(OUT,p+".csv"),"wb").write(fetch(pt[p],p)); break
                except Exception: time.sleep(2+2*a)
        print(f"  {k[0]} / {k[1]} -> {'ok' if gsum(multis[k])==want(k) else 'still off'}",flush=True)
else:
    print("UNRESOLVED:",[k for k in multis if gsum(multis[k])!=want(k)])
