# 0042: Health flags failures that repeat across jobs

## Context

Spec 019 User Story 1 adds `health`: a read-only report over the last
`window` jobs' agent-run logs (008) and round files. It counts runs and
failures per (who, kind), prints `PATTERN` lines or `HEALTH: OK`, prints every
row with `--json`, and skips the activity a merged fix already addressed. The
spec gives the kinds' failure conditions and the line format, and leaves open
the denominators, the short-id separator, the JSON key names, the fix marker,
the time each kind of activity starts, where the run-records location comes
from and the exit codes. US2 (diagnose) and US3 (propose, apply) are later
issues; US3.1 writes the marker this record fixes.

## Decision

1. **Tool.** `product/factory/bin/factory_health.py`,
   `python3 -B factory_health.py [--last N] [--json] [--all]`. It reads the
   configuration, the adapter's declarations and the job folders under the
   jobs folder only: no forge, no git, no subprocess, no host run records, and
   it writes nothing. Its CLI shape follows the Router's (`main` with
   injectable folders, adapter, environment and streams).
2. **Exit codes.** 0 when it printed a report (`HEALTH: OK`, `PATTERN` lines
   or JSON), 1 on a configuration, adapter or job-file failure (an unreadable
   agent-run log in the window included), 2 on a usage error. A flagged
   pattern is a report, not an error. Every failure is one stderr line
   prefixed `factory_health: `, unexpected exceptions included.
3. **Settings.** The optional `health` setting (001 FR-006) is read from the
   loaded configuration; when present it must be an object, and each of
   `window`, `min_count` and `min_jobs` it holds must be a positive integer
   (booleans excluded). Defaults 30, 3 and 2. `max_open_proposals` is US3's
   and is not checked. `factory_config.validate` is unchanged.
4. **Who and kinds.** Who is `<agent>/<short model>` (`-` for a missing agent
   or model). The kinds and their runs (denominators), matching
   `factory_ledger.factory_group`'s failure definitions:
   - `no-result`: rows with a required file; failed when the first try isn't
     `true`.
   - `abnormal-end`, `denials`, `tool-errors`: every row; failed when the end
     isn't `handback`, or with at least one denial or tool error.
   - `verdict-mismatch`: rows with a PASS or CHANGES reply verdict and a
     required file; failed when the saved file's verdict exists and differs.
   - `looked-at-nothing`: `reviewer-ux` and `reviewer-ui` rows; failed when
     the row's `looked_at` starts with `nothing`.
   - `gate-fail`: one per round whose `checks.md` says `GATE: PASS` or `FAIL`,
     charged to the round's latest `builder` row (greatest `start`), else
     `builder/?`.
   - `escapes`: one per job, `job/-`, failed when a `feedback-<k>.md` exists.
5. **Flags and output.** A row is flagged with at least `min_count` failures
   in at least `min_jobs` distinct jobs. Rows sort by failures descending,
   then who, then kind. Short ids are the job number before the first `-`,
   joined with `,` and no spaces, so the field stays one token between the
   two-space separators.
6. **JSON keys.** `window`, `thresholds` (`min_count`, `min_jobs`), `job_ids`
   (the window's full ids), `run_records` and `rows`. Each row has `who`,
   `kind`, `runs`, `failures`, `rate` (3 decimals), `jobs` (the failing jobs'
   full ids, which US2 needs), `flagged`, `fixed_at` and `fix_job`.
7. **Pattern marker.** `<!-- factory-pattern: <who> <kind> -->`, from
   `factory_health.marker(who, kind)`, which US3.1 imports. A job's issue
   snapshot holds it when a quoted line of its `## Body` section reads exactly
   `> <marker>` (trailing whitespace ignored); `## Comments` never counts. An
   HTML comment is hidden on the forge and mirrors 020's `factory-rule`
   marker. This is a contract with US3.1, so it is a product decision.
8. **Merged fixes and activity times.** A fix is any job folder (in the window
   or not) whose record is readable with `stage` `merged` and a parseable
   `ended_at`, and whose `issue.md` is readable UTF-8 with the marker; any
   other folder records no fix and raises no error. The latest `ended_at`
   wins. For a fixed row only activity that started strictly after it counts,
   following 020 US1.3: a run from its row's `start`; a gate round from its
   latest builder row's `start`, else the job's `started_at`; an escape from
   the job's `started_at`. A missing or unparseable time doesn't count. A
   fixed row with no run left is left out. `--all` ignores fixes.
9. **Times.** One helper parses ISO 8601 UTC with `Z` or a numeric offset and
   any number of fractional digits (cut to microseconds), since Python 3.10's
   `fromisoformat` accepts neither.
10. **Run-records location (024 FR-004).** The adapter's `run_log.py` exposes
    `run_records_dir(project_root, env=None)`, which `read_run_log` uses, and
    `load_adapter` attaches it to the `Adapter`. The neutral
    `factory_hosts.run_records_location(adapter, project_root, env=None)`
    returns it as a `Path`, or `None` without H8. Health passes the project
    root (the jobs folder's grandparent) and the environment, and prints the
    location with forward slashes; it never lists or reads that folder.
11. **Window.** Only the window's agent-run logs are read; an unreadable log
    in an older job neither counts nor fails the report.

## Consequences

- The orchestrator's end of run now runs `factory_health.py` and relays its
  output; the "no health tool yet" placeholder is gone.
- The tool ships (manifest line, both launcher allowlist entries). The repo
  has no changelog yet, so the new entries ship with the first install.
- A second host adapter must provide `run_records_dir` beside
  `read_run_log` when it declares H8.
- US3.1 must write the marker exactly as `marker()` builds it, as the last
  line of a proposal body, for its fix to be recognised.
