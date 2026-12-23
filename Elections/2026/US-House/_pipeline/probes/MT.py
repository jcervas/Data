#!/usr/bin/env python3
"""Probe Montana's ENR portal: one GET of the federal results page.

Reports the portal's own "Results last updated" stamp as the version (the page
body itself changes every request because of ASP.NET ViewState, so a body hash
would trigger a rebuild on every run). `official` is true only if the page
header says Official / Certified / Canvass results outside the standing
"Unofficial write-in results" footnote.

Prints one JSON line (see _pipeline/REGISTRY.md).
"""
import datetime as dt
import json
import re
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

URL = "https://electionresults.mt.gov/ResultsSW.aspx?type=FED&map=CTY"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def main():
    out = {"found": False, "official": False, "version": None, "timestamp": None,
           "fingerprint": None, "url": URL, "blocked": False, "detail": ""}
    try:
        r = urllib.request.urlopen(urllib.request.Request(
            URL, headers={"User-Agent": UA, "Referer": "https://electionresults.mt.gov/"}), timeout=60)
        code, body = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code, body = e.code, ""
    if code in (403, 405, 429) or "captcha" in body.lower() or "cf-chl" in body:
        out.update(blocked=True, detail=f"HTTP {code}")
    elif code != 200:
        out["detail"] = f"HTTP {code}"
    else:
        m = re.search(r"Results last updated:\s*([^<]+?)\s*<", body)
        if not m or "UNITED STATES REPRESENTATIVE" not in body:
            out["detail"] = "page served but no stamp / no House contest"
        else:
            stamp = m.group(1).strip()
            out.update(found=True, version=f"last updated {stamp}", fingerprint=stamp)
            try:
                local = dt.datetime.strptime(stamp.replace(" MT", ""), "%m/%d/%Y %I:%M:%S %p")
                out["timestamp"] = local.replace(tzinfo=ZoneInfo("America/Denver")).astimezone(
                    dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                pass
            text = re.sub(r"<script.*?</script>|<[^>]+>", " ", body, flags=re.S)
            text = re.sub(r"Unofficial write-in results[^.]*\.", " ", text)
            off = re.search(r"\b(?<!Un)(Official|Certified|Canvass(?:ed)?)\b[^.]{0,40}\bResults?\b", text, re.I)
            out["official"] = bool(off)
            out["detail"] = f"House contests present; {'OFFICIAL marker: ' + off.group(0) if off else 'no official marker'}"
    print(json.dumps(out))


if __name__ == "__main__":
    main()
