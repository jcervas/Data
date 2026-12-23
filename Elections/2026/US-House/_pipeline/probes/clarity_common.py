#!/usr/bin/env python3
"""Polite, serial HTTP for Clarity/Scytl hosts (CO, IA, SC, WV, NJ, TX).

Shared by the <ST>_fetch.py scripts of the Clarity states and by their command
probes in this directory. It exists because Clarity's WAF is touchy, and every
rule below was learned the hard way:

* ONE CLIENT, STRICTLY SERIAL, >= 1.6 s BETWEEN REQUESTS to any Clarity host
  (results.enr.clarityelections.com and the white-labeled
  electionresults.iowa.gov count as one host). On October 30 a 6-thread
  current_ver.txt scan got this machine's IP WAF-blocked for about 30 minutes.
  The gap is enforced across processes too, through a timestamp file in the
  system temp directory, so a probe followed by a fetch cannot burst.
* NEVER SCAN OR ENUMERATE ELECTION IDS. Read eid/ver pairs from the state's
  json/en/electionsettings.json (participatingcounties) or a county's own
  current_ver.txt. Nothing here offers a scan helper, on purpose.
* HTTP 405 WITH AN EMPTY BODY IS A THROTTLE, NOT ABSENCE. Back off 30 s, then
  120 s, then 120 s (three retries at most), then raise ClarityThrottled so
  the caller fails loudly instead of recording "no election".
* HTTP 403 ("Request blocked") IS A WAF BLOCK. Raise ClarityBlocked at once and
  let the caller stop ALL Clarity requests. Never retry around it with other
  headers; the operator waits 30+ minutes once, then records it as blocked.
* Clarity's 404 page is served as HTTP 200 + application/json, so sniff the
  first body byte; CloudFront gzips some paths unasked, so gunzip on the magic
  bytes. TLS is always verified (urllib's default context).
"""
import gzip
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MIN_GAP = 1.6
BACKOFF = (30, 120, 120)
STAMP = os.path.join(tempfile.gettempdir(), "clarity_polite_last_request")
LOG = []            # one dict per request, for the caller's manifest


class ClarityBlocked(RuntimeError):
    """403 / WAF block. Stop every Clarity request; do not work around it."""


class ClarityThrottled(RuntimeError):
    """405 persisted through every backoff. A throttle, never 'absent'."""


def _wait():
    try:
        last = os.path.getmtime(STAMP)
    except OSError:
        last = 0.0
    gap = time.time() - last
    if gap < MIN_GAP:
        time.sleep(MIN_GAP - gap)


def _mark():
    try:
        with open(STAMP, "w") as fh:
            fh.write(str(time.time()))
    except OSError:
        pass


def first_byte(body):
    s = body.lstrip()
    return s[:1].decode("latin-1") if s else ""


def get(url, timeout=90, quiet=False):
    """Serial GET. Returns (status, content_type, body). Raises
    ClarityBlocked on 403 and ClarityThrottled on a persistent 405."""
    attempt, sock_retry = 0, False
    while True:
        _wait()
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Accept": "*/*", "Connection": "close"})
        status, ctype, body, err = None, "", b"", None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, body = r.status, r.read()
                ctype = r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            status, ctype = e.code, e.headers.get("Content-Type", "")
            try:
                body = e.read()
            except Exception:       # noqa: BLE001
                body = b""
        except Exception as e:      # noqa: BLE001 - reported to the caller
            err = repr(e)[:160]
        finally:
            _mark()
        if body[:2] == b"\x1f\x8b":
            try:
                body = gzip.decompress(body)
            except OSError:
                pass
        rec = {"url": url, "status": status, "bytes": len(body),
               "first_byte": first_byte(body), "error": err,
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        LOG.append(rec)
        if not quiet:
            print(f"    [clarity] {status} fb={rec['first_byte']!r} "
                  f"{len(body):>9} {url}" + (f"  {err}" if err else ""),
                  flush=True)
        if status == 403:
            raise ClarityBlocked(
                f"HTTP 403 on {url}: {body[:200].decode('latin-1', 'replace')!r}"
                " -- stop all Clarity requests; wait 30+ minutes once; if it "
                "persists record the state as blocked. Do not work around it.")
        if status == 405:
            if attempt >= len(BACKOFF):
                raise ClarityThrottled(
                    f"HTTP 405 persisted through {len(BACKOFF)} backoffs on "
                    f"{url}. This is a throttle, NOT absence.")
            wait = BACKOFF[attempt]
            attempt += 1
            print(f"    [clarity] 405 (throttle, {len(body)}-byte body); "
                  f"backing off {wait}s, retry {attempt}/{len(BACKOFF)}",
                  flush=True)
            time.sleep(wait)
            continue
        if err and not sock_retry:
            sock_retry = True               # one retry on a socket error
            time.sleep(10)
            continue
        return status, (ctype if not err else err), body


def get_json(url, timeout=90):
    """GET + first-byte sniff. Returns (ok, status, ctype, fb, body)."""
    status, ctype, body = get(url, timeout)
    fb = first_byte(body)
    return (status == 200 and fb in ("{", "[")), status, ctype, fb, body


def current_ver(url):
    """GET a current_ver.txt. Returns (ver or None, error string or None)."""
    status, ctype, body = get(url, 45)
    txt = body.decode("latin-1", "replace").strip()
    if status != 200 or not txt.isdigit():
        return None, f"{status} {ctype!r} {txt[:40]!r}"
    return txt, None


def _find_key(obj, key):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, str):
                yield v
            else:
                yield from _find_key(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _find_key(v, key)


def _clean(h):
    h = re.split(r"(?i)<!doctype|<html|<style|<script", h)[0]
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def header_status(settings):
    """Read the site's own results banner out of an electionsettings.json.

    The live banner is pagesettings.web.header (e.g. '<strong>Unofficial
    Results</strong>', sometimes followed by a pasted HTML widget, which is
    cut off). pagesettings."global settings".header is a legacy field -- CO's
    still names a 2016 primary -- and is used only if web.header is empty.
    Returns (official: True/False/None, banner text)."""
    if isinstance(settings, (bytes, str)):
        settings = json.loads(settings)
    ps = settings.get("pagesettings") or {}
    banner = _clean((ps.get("web") or {}).get("header") or "")
    if not banner:
        banner = _clean((ps.get("global settings") or {}).get("header") or "")
    low = banner.lower()
    if re.search(r"\bunofficial\b", low):
        return False, banner
    if re.search(r"\b(official|certified|final)\b", low):
        return True, banner
    return None, banner


def die_blocked(exc, state):
    print(f"\n{state}: CLARITY BLOCKED -- {exc}", file=sys.stderr)
    sys.exit(3)
