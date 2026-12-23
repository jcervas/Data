#!/usr/bin/env python3
"""Probe every pending state source; rebuild a state when its source posts or certifies.

Reads `_pipeline/sources/<ST>.json` (format: `_pipeline/REGISTRY.md`), keeps
per-state probe memory in `_pipeline/state/<ST>.json`, and logs to
`_pipeline/logs/run-<YYYY-MM-DD>.log`.

    python3 -I _pipeline/check_and_fetch.py              # every due state
    python3 -I _pipeline/check_and_fetch.py WY NC        # just these (still honors check_after)
    python3 -I _pipeline/check_and_fetch.py --force WY   # ignore check_after / interval
    python3 -I _pipeline/check_and_fetch.py --probe-only # probe and log, never run a rebuild
    python3 -I _pipeline/check_and_fetch.py --list       # print the registry and exit

Politeness, which is the point of the design (SCHEMA.md, "Fetch serially"):
- One request at a time, never threads. At least PAUSE seconds between any two
  probe requests, and states are visited in registry order, one at a time.
- A state is probed at most once per `interval_hours` (default 24), not before
  `check_after`, and a state marked `access: "blocked"` at most once a week.
- A 403, 429, 503 challenge, or a Cloudflare / Imperva / AWS WAF / CAPTCHA page
  is recorded as blocked and is never retried in the same run, never worked
  around. TLS verification is always on.
- HEAD first; a body is fetched only when a probe asks for it, and capped.

A rebuild runs the state's own `run` steps (its fetch and build scripts) with a
timeout, then `status_update.py --by pipeline`. Any failure keeps the previous
CSV and leaves `current` unchanged; it is logged, never recorded as "no data".

Exit code: 0 when the run completed (whatever it found), 1 on a pipeline bug.
"""
import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
SRC_DIR = os.path.join(HERE, "sources")
STATE_DIR = os.path.join(HERE, "state")
LOG_DIR = os.path.join(HERE, "logs")
LOCK = os.path.join(HERE, "state", ".lock")

PAUSE = 3.0                 # seconds between any two network requests
BODY_CAP = 2 * 1024 * 1024  # bytes read for `contains` / hashing
STEP_TIMEOUT = 3 * 3600     # a single fetch/build step
PROBE_TIMEOUT = 300         # a command probe
BLOCKED_INTERVAL_H = 24 * 7
RANK = {"none": 0, "partial": 1, "posted": 2, "unofficial": 2, "certified": 3}

# A descriptive, generic client name: no personal details (privacy), and no
# browser impersonation. Probes that need a browser-like request say so with
# "curl": true and reuse the headers the state's own fetch script documents.
UA = "us-house-precinct-monitor/1.0 (research data collection; polite daily check)"

# Strong markers identify a challenge page wherever they appear. The bare word
# "captcha" is weak: ordinary pages embed reCAPTCHA for a contact form (pa.gov
# does), so it only counts on a small HTML page that is mostly the challenge.
CHALLENGE = re.compile(
    rb"(cf-chl|challenge-platform|Just a moment\.\.\.|Attention Required! \| Cloudflare|"
    rb"_Incapsula_Resource|Incapsula incident|awswaf|Radware Captcha|perfdrive)", re.I)
WEAK_CHALLENGE = re.compile(rb"captcha", re.I)


LOGF = None


def now():
    return dt.datetime.now(dt.timezone.utc)


def stamp(t=None):
    return (t or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg):
    line = f"{stamp()}  {msg}"
    print(line, flush=True)
    if LOGF:
        LOGF.write(line + "\n")
        LOGF.flush()


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


_last_request = [0.0]


def pace():
    wait = PAUSE - (time.monotonic() - _last_request[0])
    if wait > 0:
        time.sleep(wait)
    _last_request[0] = time.monotonic()


# ---------------------------------------------------------------- URL probes

def http(url, method="HEAD", rng=None, curl=False, headers=None):
    """One request. Returns dict(status, headers{lower}, body bytes|None, error)."""
    pace()
    hdrs = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "identity"}
    hdrs.update(headers or {})
    if rng:
        hdrs["Range"] = rng
    if curl:
        return http_curl(url, method, hdrs)
    req = urllib.request.Request(url, method=method, headers=hdrs)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
            body = r.read(BODY_CAP) if method == "GET" else None
            return {"status": r.status, "headers": {k.lower(): v for k, v in r.headers.items()},
                    "body": body, "url": r.geturl(), "error": None}
    except urllib.error.HTTPError as e:
        body = None
        try:
            body = e.read(65536)
        except Exception:
            pass
        return {"status": e.code, "headers": {k.lower(): v for k, v in (e.headers or {}).items()},
                "body": body, "url": url, "error": f"HTTP {e.code}"}
    except urllib.error.URLError as e:
        reason = e.reason
        kind = "TLS verification failed" if isinstance(reason, ssl.SSLError) else "unreachable"
        return {"status": None, "headers": {}, "body": None, "url": url,
                "error": f"{kind}: {reason}"}
    except Exception as e:  # timeouts, resets
        return {"status": None, "headers": {}, "body": None, "url": url,
                "error": f"{type(e).__name__}: {e}"}


def http_curl(url, method, hdrs):
    args = ["curl", "-sS", "--max-time", "90", "-D", "-", "-o", "-"]
    if method == "HEAD":
        args.append("-I")
    for k, v in hdrs.items():
        args += ["-H", f"{k}: {v}"]
    args.append(url)
    try:
        p = subprocess.run(args, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return {"status": None, "headers": {}, "body": None, "url": url, "error": "curl timeout"}
    if p.returncode != 0:
        return {"status": None, "headers": {}, "body": None, "url": url,
                "error": f"curl exit {p.returncode}: {p.stderr.decode(errors='replace')[:200]}"}
    raw = p.stdout
    # last header block wins (redirects are not followed; a 3xx is reported as-is)
    sep = raw.find(b"\r\n\r\n")
    head, body = (raw[:sep], raw[sep + 4:]) if sep >= 0 else (raw, b"")
    lines = head.decode("latin-1").split("\r\n")
    m = re.match(r"HTTP/\S+\s+(\d+)", lines[0] if lines else "")
    status = int(m.group(1)) if m else None
    h = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            h[k.strip().lower()] = v.strip()
    return {"status": status, "headers": h, "body": body[:BODY_CAP] if method == "GET" else None,
            "url": url, "error": None if status and status < 400 else f"HTTP {status}"}


def looks_blocked(r):
    if r["status"] in (403, 429):
        return True
    if r["headers"].get("cf-mitigated"):
        return True
    body = (r["body"] or b"")[:65536]
    if body and CHALLENGE.search(body):
        return True
    html = "html" in r["headers"].get("content-type", "").lower()
    if html and len(r["body"] or b"") < 30000 and WEAK_CHALLENGE.search(body):
        return True
    return False


def url_probe(p):
    method = p.get("method", "HEAD").upper()
    exp = p.get("expect", {})
    want_status = exp.get("status", 200)
    r = http(p["url"], method, curl=p.get("curl", False), headers=p.get("headers"))
    res = {"found": False, "blocked": False, "official": None, "url": p["url"],
           "status": r["status"], "detail": r["error"] or ""}
    if r["status"] in p.get("absent_status", []):
        # e.g. S3 answers 403 AccessDenied for a key that does not exist yet
        res["detail"] = f"HTTP {r['status']} (this host's way of saying not posted)"
        return res
    if looks_blocked(r):
        res.update(blocked=True, detail=f"blocked: HTTP {r['status']}")
        return res
    if r["status"] != want_status:
        res["detail"] = f"HTTP {r['status']} {r['error'] or ''}".strip()
        return res
    ctype = r["headers"].get("content-type", "")
    if exp.get("content_type") and exp["content_type"].lower() not in ctype.lower():
        res["detail"] = f"200 but content-type {ctype!r}, wanted {exp['content_type']!r}"
        return res
    body = r["body"]
    if p.get("first_bytes") and body is None:
        r2 = http(p["url"], "GET", rng="bytes=0-63", curl=p.get("curl", False),
                  headers=p.get("headers"))
        if looks_blocked(r2):
            res.update(blocked=True, detail=f"blocked on ranged GET: HTTP {r2['status']}")
            return res
        body = (r2["body"] or b"")[:64]
    if p.get("first_bytes"):
        fb = p["first_bytes"].encode()
        if not (body or b"").lstrip()[:len(fb)] == fb:
            res["detail"] = f"200 but body starts {(body or b'')[:16]!r}, wanted {fb!r}"
            return res
    if p.get("contains"):
        if method != "GET":
            raise ValueError(f"probe {p.get('id')}: contains needs method GET")
        if not re.search(p["contains"].encode(), body or b"", re.I):
            res["detail"] = f"200 but /{p['contains']}/ not on page"
            return res
    h = r["headers"]
    if h.get("etag"):
        fp = "etag:" + h["etag"]
    elif h.get("last-modified"):
        fp = f"lm:{h['last-modified']}|len:{h.get('content-length', '')}"
    elif method == "GET" and r["body"] is not None:
        fp = "sha256:" + hashlib.sha256(r["body"]).hexdigest()
    else:
        fp = "len:" + h.get("content-length", "?")
    res.update(found=True, fingerprint=fp,
               official=(p.get("means") == "certified"),
               version=h.get("etag") or h.get("last-modified"),
               timestamp=http_date_to_iso(h.get("last-modified")),
               detail=f"HTTP {r['status']} {ctype}".strip())
    return res


def http_date_to_iso(s):
    if not s:
        return None
    try:
        from email.utils import parsedate_to_datetime
        return stamp(parsedate_to_datetime(s).astimezone(dt.timezone.utc))
    except Exception:
        return None


# ------------------------------------------------------------ command probes

def interp(argv):
    return [sys.executable if a == "python3" else a for a in argv]


def cmd_probe(p):
    pace()
    try:
        cp = subprocess.run(interp(p["argv"]), cwd=BASE, capture_output=True, text=True,
                            timeout=PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"found": False, "blocked": False, "error": True, "detail": "probe timed out"}
    lines = [ln for ln in cp.stdout.strip().splitlines() if ln.strip()]
    if cp.returncode != 0 or not lines:
        return {"found": False, "blocked": False, "error": True,
                "detail": f"probe exit {cp.returncode}: {(cp.stderr or cp.stdout)[-300:]}"}
    try:
        res = json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"found": False, "blocked": False, "error": True,
                "detail": f"probe printed no JSON: {lines[-1][:200]}"}
    res.setdefault("found", False)
    res.setdefault("blocked", False)
    if res.get("found") and not res.get("fingerprint"):
        res["fingerprint"] = res.get("version") or res.get("timestamp") or "found"
    return res


# --------------------------------------------------------------- per state

def due(entry, mem, force):
    if entry.get("want") is None:
        return False, "nothing more expected"
    if entry.get("enabled") is False:
        return False, "disabled: " + (entry.get("disabled_reason") or "see notes")
    if force:
        return True, "forced"
    today = now().date().isoformat()
    if entry.get("check_after") and today < entry["check_after"]:
        return False, f"not before {entry['check_after']}"
    last = mem.get("last_probe")
    if last:
        hours = BLOCKED_INTERVAL_H if entry.get("access") == "blocked" else \
            float(entry.get("interval_hours", 24))
        age = (now() - dt.datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 3600
        if age < hours - 0.25:   # a little slack so a daily timer is not skipped by minutes
            return False, f"probed {age:.1f} h ago (interval {hours:g} h)"
    return True, "due"


def run_steps(st, entry):
    for i, argv in enumerate(entry.get("run", []), 1):
        cmd = interp(argv)
        log(f"{st}: run step {i}/{len(entry['run'])}: {' '.join(argv)}")
        t0 = time.monotonic()
        try:
            cp = subprocess.run(cmd, cwd=BASE, capture_output=True, text=True,
                                timeout=entry.get("step_timeout", STEP_TIMEOUT))
        except subprocess.TimeoutExpired:
            log(f"{st}: step {i} TIMED OUT; previous CSV kept")
            return False
        out_tail = (cp.stdout or "")[-1500:].strip().replace("\n", "\n      ")
        err_tail = (cp.stderr or "")[-1500:].strip().replace("\n", "\n      ")
        log(f"{st}: step {i} exit {cp.returncode} in {time.monotonic() - t0:.0f}s")
        if out_tail:
            LOGF and LOGF.write(f"      stdout: {out_tail}\n")
        if err_tail:
            LOGF and LOGF.write(f"      stderr: {err_tail}\n")
        if cp.returncode != 0:
            log(f"{st}: step {i} FAILED; previous CSV kept, current unchanged")
            return False
    return True


def record_status(st, entry, res, level):
    argv = [sys.executable, "-I", os.path.join(HERE, "status_update.py"), st, "--by", "pipeline",
            "--official", "true" if res.get("official") else "false"]
    if res.get("version") or res.get("fingerprint"):
        argv += ["--source-version", str(res.get("version") or res.get("fingerprint"))]
    if res.get("timestamp"):
        argv += ["--source-timestamp", res["timestamp"]]
    for k, v in (entry.get("status_args") or {}).items():
        argv += ["--" + k.replace("_", "-"), str(v)]
    argv += ["--note", f"Pipeline rebuild: probe {res.get('probe_id')} found {level} "
                       f"({res.get('detail', '')[:120]})."]
    cp = subprocess.run(argv, cwd=BASE, capture_output=True, text=True)
    log(f"{st}: status_update exit {cp.returncode}: {(cp.stdout or cp.stderr).strip()[-300:]}")
    return cp.returncode == 0


def process(st, entry, args):
    mem_path = os.path.join(STATE_DIR, f"{st}.json")
    mem = load_json(mem_path, {}) or {}
    ok, why = due(entry, mem, args.force)
    if not ok:
        log(f"{st}: skip ({why})")
        return "skip"

    level_now = entry.get("current", "none")
    result, chosen = None, None
    for p in entry.get("probes", []):
        pid = p.get("id") or p.get("url") or " ".join(p.get("argv", []))
        try:
            res = cmd_probe(p) if "argv" in p else url_probe(p)
        except Exception as e:
            res = {"found": False, "blocked": False, "error": True,
                   "detail": f"probe bug: {type(e).__name__}: {e}"}
        res["probe_id"] = pid
        if "argv" in p and res.get("found"):
            # a command probe reports `official`; map it onto the ladder
            res.setdefault("means", "certified" if res.get("official") else p.get("means", "unofficial"))
        else:
            res.setdefault("means", p.get("means", "posted"))
        log(f"{st}: probe {pid}: found={res.get('found')} blocked={res.get('blocked')} "
            f"official={res.get('official')} {res.get('detail', '')[:160]}")
        result = result or res
        if res.get("blocked"):
            result = res
            break                      # never keep knocking on a host that refused us
        if res.get("found"):
            result, chosen = res, p
            break

    mem.update(last_probe=stamp(), last_result={k: result.get(k) for k in
               ("probe_id", "found", "blocked", "official", "fingerprint", "version",
                "timestamp", "detail", "url")} if result else None)
    hist = mem.setdefault("probes", [])
    if result:
        hist.append({"at": stamp(), **{k: result.get(k) for k in
                     ("probe_id", "found", "blocked", "official", "fingerprint", "detail")}})
        del hist[:-60]

    outcome = "nothing new"
    if result and result.get("blocked"):
        mem["blocked_since"] = mem.get("blocked_since") or stamp()
        outcome = "blocked"
        attention(st, mem, "blocked:" + mem["blocked_since"][:10],
                  f"probe {result.get('probe_id')} was refused ({result.get('detail')}); "
                  "recorded as blocked, not worked around")
    elif result and result.get("found"):
        mem.pop("blocked_since", None)
        level = result.get("means", "posted")
        if level == "posted":
            level = "unofficial"
        new_fp = result.get("fingerprint")
        newer = RANK.get(level, 0) > RANK.get(level_now, 0)
        changed = new_fp and new_fp != mem.get("built_fingerprint")
        if "built_fingerprint" not in mem and not newer and level_now != "none":
            # First probe of a state that was built by hand: nothing records which
            # version that build read, so adopt what is up now as the baseline
            # rather than rebuilding every state on the first scheduled run.
            mem.update(built_fingerprint=new_fp, built_at=None, built_level=level_now,
                       baseline_adopted=stamp())
            outcome = f"baseline adopted ({level}, {new_fp})"
        elif not (newer or (changed and RANK.get(level, 0) >= RANK.get(level_now, 0))):
            outcome = "unchanged"
        elif new_fp and new_fp == mem.get("failed_fingerprint") and not args.force:
            # The rebuild already failed on exactly this source version; wait for
            # the state to republish rather than re-downloading it every run.
            outcome = f"unchanged since the failed rebuild of {new_fp} (use --force to retry)"
        elif args.probe_only:
            outcome = f"would rebuild ({level}; probe-only run)"
        elif not entry.get("run"):
            outcome = f"{level} found, but no run steps registered"
            attention(st, mem, f"norun:{new_fp}",
                      f"{level} source is up ({result.get('url') or result.get('probe_id')}) "
                      "but this state has no fetch/build scripts yet; write them, then add `run`")
        else:
            log(f"{st}: {level} source found (fingerprint {new_fp}); rebuilding")
            if run_steps(st, entry) and record_status(st, entry, result, level):
                mem.update(built_fingerprint=new_fp, built_at=stamp(), built_level=level)
                mem.pop("failed_fingerprint", None)
                entry["current"] = level
                if RANK.get(level, 0) >= RANK.get(entry.get("want") or "none", 0):
                    entry["want"] = None
                entry["last_rebuilt"] = stamp()
                save_json(os.path.join(SRC_DIR, f"{st}.json"), entry)
                outcome = f"rebuilt ({level})"
            else:
                mem["last_failure"] = stamp()
                mem["failed_fingerprint"] = new_fp
                outcome = "rebuild FAILED"
                attention(st, mem, f"fail:{new_fp}",
                          f"{level} source found but the rebuild failed; see logs/run-{now().date()}.log")
    elif result and result.get("error"):
        outcome = "probe error"
    save_json(mem_path, mem)
    log(f"{st}: => {outcome}")
    return outcome


def attention(st, mem, key, msg):
    """Append to ATTENTION.md once per (state, key): things a person must act on."""
    seen = mem.setdefault("attention_sent", [])
    if key in seen:
        return
    seen.append(key)
    del seen[:-20]
    path = os.path.join(HERE, "ATTENTION.md")
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8") as fh:
        if new:
            fh.write("# Needs a person\n\nAppended by check_and_fetch.py; delete a line once handled.\n\n")
        fh.write(f"- {stamp()} **{st}**: {msg}\n")
    log(f"{st}: ATTENTION: {msg}")
    try:  # a desktop notification is a convenience, never a requirement
        subprocess.run(["/usr/bin/osascript", "-e",
                        f'display notification "{st}: {msg[:120]}" with title "Precinct pipeline"'],
                       capture_output=True, timeout=10)
    except Exception:
        pass


def acquire_lock():
    try:
        os.mkdir(LOCK)
        return True
    except FileExistsError:
        age = time.time() - os.path.getmtime(LOCK)
        if age > 6 * 3600:
            log(f"stale lock ({age / 3600:.1f} h); taking it")
            os.rmdir(LOCK)
            os.mkdir(LOCK)
            return True
        return False


def main():
    global LOGF
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("states", nargs="*")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--probe-only", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    for d in (STATE_DIR, LOG_DIR):
        os.makedirs(d, exist_ok=True)
    entries = {}
    for f in sorted(glob.glob(os.path.join(SRC_DIR, "*.json"))):
        st = os.path.basename(f)[:-5].upper()
        try:
            entries[st] = load_json(f)
        except json.JSONDecodeError as e:
            print(f"{st}: registry file does not parse: {e}", file=sys.stderr)
    if a.list:
        for st, e in entries.items():
            print(f"{st}  current={e.get('current'):<10} want={str(e.get('want')):<10} "
                  f"after={e.get('check_after')}  access={e.get('access', 'ok')}  "
                  f"probes={len(e.get('probes', []))}")
        return 0

    LOGF = open(os.path.join(LOG_DIR, f"run-{now().date().isoformat()}.log"), "a", encoding="utf-8")
    if not acquire_lock():
        log("another run holds the lock; exiting")
        return 0
    try:
        wanted = [s.upper() for s in a.states] or list(entries)
        log(f"run start: {len(wanted)} state(s), python {sys.version.split()[0]}, "
            f"pid {os.getpid()}{' probe-only' if a.probe_only else ''}{' forced' if a.force else ''}")
        summary = {}
        for st in wanted:
            if st not in entries:
                log(f"{st}: no registry entry")
                continue
            try:
                summary[st] = process(st, entries[st], a)
            except Exception:
                log(f"{st}: PIPELINE BUG\n{traceback.format_exc()}")
                summary[st] = "pipeline bug"
        acted = {k: v for k, v in summary.items() if v != "skip"}
        log("run end: " + (", ".join(f"{k} {v}" for k, v in acted.items()) or "nothing due"))
        save_json(os.path.join(STATE_DIR, "_last_run.json"),
                  {"finished": stamp(), "summary": summary})
        return 1 if "pipeline bug" in summary.values() else 0
    finally:
        try:
            os.rmdir(LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
