# Pending-source registry: one file per state

`_pipeline/sources/<ST>.json` says what the collection is still waiting for in
that state, how to tell when it has arrived, and how to rebuild the state when
it does. `check_and_fetch.py` reads every file here on each scheduled run.

One file per state (not one big file) so several people or sessions can edit
different states without colliding, and so a broken entry breaks one state.

## Shape

```json
{
  "state": "WY",
  "current": "unofficial",
  "want": "certified",
  "check_after": "2026-11-27",
  "interval_hours": 24,
  "access": "ok",
  "probes": [
    {
      "id": "certified-zip",
      "url": "https://sos.wyo.gov/Elections/Docs/2026/Results/General/2026_Wyoming_General_Results.zip",
      "method": "HEAD",
      "expect": {"status": 200, "content_type": "zip"},
      "first_bytes": "PK",
      "means": "certified"
    }
  ],
  "run": [
    ["python3", "-I", "WY_fetch.py"],
    ["python3", "-I", "WY_build.py", "--source", "excel"]
  ],
  "status_args": {"validation": "precinct rows equal the certified workbook's county totals"},
  "notes": "Certified Excel zip replaces the PDF parse."
}
```

| field | meaning |
| --- | --- |
| `current` | What the collection holds now: `none`, `partial`, `unofficial`, `certified`. |
| `want` | What we are waiting for: `posted` (any precinct file at all), `certified`, or `null` when nothing more is expected. A `null` entry is skipped. |
| `check_after` | ISO date; no probe before it (use the statutory canvass date). |
| `interval_hours` | Minimum hours between probes of this state. 24 is the default; 6 near a known date. |
| `access` | `ok` or `blocked`. A blocked state is probed at most once a week, one request, and a 403 / challenge is recorded, never worked around. |
| `probes` | Tried in order; the first one that finds something decides. |
| `run` | argv lists run in order from `US-House/`. `python3` is replaced by the pipeline's own interpreter. Every step must exit 0, and the last must leave a CSV that passes `validate.py`. |
| `enabled` | `false` skips the state entirely (with `disabled_reason`), e.g. a host the user has not cleared for automated checks. |
| `status_args` | Extra arguments for `status_update.py` after a successful run (`validation`, `source_name`, `source_url`, `format`, `county_level_share`, `status`). |

## Probes

**URL probe** (no code): `url`, `method` (`HEAD` default, or `GET`), and what
counts as found:

- `expect.status` (default 200) and optionally `expect.content_type` (substring,
  matched case-insensitively) — a 200 HTML error page is not "found" (SCHEMA.md:
  check Content-Type, not status).
- `first_bytes` (GET, or HEAD falling back to a 64-byte ranged GET): `PK` for a
  zip / xlsx, `{` or `[` for JSON, `"` or a header prefix for CSV.
- `contains` (GET only, body capped at 2 MB): a regex that must match, for
  index pages that list a file before it exists elsewhere.
- `means`: `posted` or `certified`.
- `absent_status`: a list of codes that mean "not posted" on this host rather
  than "blocked" — S3 buckets answer 403 AccessDenied for a missing key.
- `curl: true` to send it through curl (some hosts fingerprint Python's TLS
  stack; SCHEMA.md "Access").

The fingerprint is ETag, else Last-Modified + Content-Length, else the SHA-256
of the body (GET). A change in fingerprint on a probe whose `means` is at least
as good as `current` triggers `run`.

**Command probe**: `argv` instead of `url`, for sources whose path must be
re-derived every time (Enhanced Voting blob GUIDs, Clarity versions, Tally
election UUIDs). The command prints one JSON object on its last line of stdout:

```json
{"found": true, "official": false, "version": "385892",
 "timestamp": "2026-11-24T20:11:00Z", "fingerprint": "385892",
 "url": "https://...", "blocked": false, "detail": "Charleston ver 385892"}
```

`found` false means not posted; `blocked` true means a 403 / challenge / CAPTCHA
was met (and must not be worked around); `official` true means the source
itself says certified / official. Exit non-zero only for a bug, not for "not
posted yet". Probe scripts live in `_pipeline/probes/<ST>.py`, make the fewest
requests possible (one or two), and never fan out across counties.

## What a run does

For each due state, serially, with a pause between hosts:

1. Run the probes. Record the result in `_pipeline/state/<ST>.json` (last
   probe time, fingerprint, result).
2. If a probe found something newer than what was last built, run `run`.
3. If every step exits 0 and the CSV validates, call `status_update.py` with
   `--official` from the probe, `--source-version` / `--source-timestamp` from
   the probe, `--by pipeline`, plus `status_args`. Set `current` to what was
   built; when `current` reaches `want`, set `want` to `null`.
4. If a step fails, keep the previous CSV, log the failure, and leave `current`
   alone. The next run tries again; a failure is never recorded as "no data".

Everything is logged to `_pipeline/logs/run-<date>.log`.
