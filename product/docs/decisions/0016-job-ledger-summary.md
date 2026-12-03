# 0016: The Job Ledger's summary

## Context

Spec 002 User Story 5 asks the Ledger for a summary: one row per job (job,
issue, stage, round, PR, cost, time), then a total line saying the cost is
API-equivalent and covers factory agents only. Jobs can be named by id or
issue number, and a summary syncs for display only and saves nothing. The
spec fixes the columns and what the total line says, but not the formats, the
row order, the locking, the handling of a bad record, or where the cost and
time come from. Computing cost from run records is spec 008's work and is not
built yet. The record's field names come from ADR 0006, and the in-memory
refresh is sync's (ADR 0012).

## Decision

1. **The command.** `product/factory/bin/factory_ledger.py summary [job ...]`.
   Like sync, it is dispatched before the configuration loads, and it makes no
   forge call and runs no git command. Exit codes are those of ADR 0006:
   0 printed, 1 refused (an unreadable record, a refresh refusal), 2 usage
   error (an unknown job or an ambiguous issue number included).
2. **No lock, no writes.** The summary reads each record with `read_record`
   without the job lock. Taking the lock would create `job.lock` in folders
   that lack one, which breaks "saves nothing". Saves are atomic
   (`os.replace`), so a read never sees a half-written record.
3. **Display-only refresh.** Each listed record goes through `refresh` in
   memory (intake, gate, reviews) before display and is never saved.
4. **Which jobs, in what order.** With no arguments: every direct subfolder
   of the jobs folder that holds `job.json`, sorted by folder name (the job
   id, which starts with a sequence number). A missing jobs folder means no
   jobs. With arguments: each is resolved with `find_job`, the rows come in
   the order given, and a job named twice is listed once.
5. **One bad record fails the whole summary** with one stderr line and
   nothing on stdout, the way sync refuses. Bad records are rare under atomic
   saves and should be noticed rather than skipped.
6. **Formats.** A header row `job issue stage round pr cost time`, columns
   left-aligned and padded with spaces (two between columns) so they line up.
   The PR is `#<n>`, the cost `$<x.xx>`, the time `H:MM:SS` with hours not
   capped at 24. A value the record doesn't hold, or that isn't the expected
   type, shows as `-`.
7. **Cost** is the record's `cost_usd` when it is a number (not a bool). It
   is already a record field (ADR 0006), so a value that is set is shown.
   Nothing fills it until spec 008.
8. **Time** spans `started_at` to `ended_at`, or to now when `ended_at` is
   null or missing. A missing or unparseable time, or an end before the
   start, shows `-`. Nothing writes `started_at` until spec 003.
9. **The total line** is exactly
   `total: $<sum> (API-equivalent cost, factory agents only)`, summing only
   the known costs, `$0.00` when none is known.

## Consequences

- Today's jobs show `-` for cost and time until specs 008 and 003 fill
  `cost_usd` and `started_at`.
- A summary can run while another process moves a job; it shows the record
  as it was at the moment of the read.
- `summary(jobs_dir, names)` returns the refreshed records and
  `summary_lines(rows, now)` formats them, so callers and tests can inject
  "now".
- The summary code sits apart from moves and sync; its only touch on the
  existing command line is the `summary` subparser and its dispatch.
