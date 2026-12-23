#!/usr/bin/env python3
"""CT probe: have the US House numbers in the SOTS ENR moved?

Two requests, serial: ng-app/data/election/108/Version.json, then
stateVotes_Electiondata.json at that version.  The data version is bumped
often without any vote moving (52930 on 11/07; 56968, 56972, 56974 within
hours on 11/26), so the fingerprint is a hash of the US House entries only
(office ids 19666-19670 on 11/26, re-read from the feed by their candidate
entries, not trusted blindly), never the version.  `official` stays false:
the ENR marks every town '( *Unofficial Results )'; the certified canvass is
expected on electionhistory.ct.gov (the URL probe ahead of this one).
Prints one JSON line (REGISTRY.md).
"""
import hashlib, json, time, urllib.request, urllib.error

HOST = "https://ctemspublic.tgstg.net/ng-app/data/election/108/"
HOUSE = ["19666", "19667", "19668", "19669", "19670"]
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


st, b = get(HOST + "Version.json")
if st != 200 or not b.lstrip().startswith(b"{"):
    print(json.dumps({"found": False, "official": False, "blocked": st in (403, 429),
                      "detail": f"Version.json {st} {b[:40]!r}"})); raise SystemExit(0)
ver = json.loads(b.decode("utf-8-sig"))["Version"]
time.sleep(1.2)
url = f"{HOST}{ver}/stateVotes_Electiondata.json"
st, b = get(url)
if st != 200 or not b.lstrip().startswith(b"{"):
    print(json.dumps({"found": False, "official": False, "blocked": st in (403, 429),
                      "detail": f"stateVotes {st} {b[:40]!r}"})); raise SystemExit(0)
sv = json.loads(b.decode("utf-8-sig"))
missing = [o for o in HOUSE if o not in sv]
house = {o: sv.get(o) for o in HOUSE}
fp = hashlib.sha256(json.dumps(house, sort_keys=True).encode()).hexdigest()[:16]
total = sum(int(v["V"]) for o in HOUSE if o in sv for e in sv[o] for v in e.values())
print(json.dumps({"found": not missing, "official": False, "version": str(ver), "timestamp": None,
                  "fingerprint": fp, "url": url, "blocked": False,
                  "detail": f"version {ver}; US House total {total}" + (f"; missing office ids {missing}" if missing else "")}))
