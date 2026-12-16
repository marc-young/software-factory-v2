# 0203: Health counts a fix's exposed runs (exposure markers)

## Context

Issue #203: some fixes guard against a situation that may not recur soon, such
as a usage-limit resume, a job sent back by feedback, or a review that looked
at a page. Health (spec 019 US1.7) counts every run after a merged fix, so
such a fix looks proven after a few clean runs that never met the situation.
The issue asks for a marker on the fix that names the triggering condition,
and for health and the rules report (spec 020) to count only the runs that met
it, showing a fix with none as untested. Several choices were left open.

## Decision

1. **Marker and conditions.** A fix's issue body may hold the line
   `<!-- factory-exposure: <condition> -->`, found like the pattern marker
   (a whole quoted body line `> <marker>` in the fix job's issue snapshot; the
   first one wins). The conditions are exactly `usage-limit`, `after-feedback`
   and `looked-at-page`, in `factory_health.EXPOSURES`. The decision lives in
   `factory_health.exposed(event, condition, reference)`, and each event now
   carries its agent-run row (`None` for gate rounds without a builder row,
   escapes and reverts) and its job's facts (the job's rows and its feedback
   move times from `events.jsonl`). The rules report calls the same function,
   with the rule start as the reference time; it holds no copy of the rules.
   The trigger (the limit end, the feedback move) must itself be later than
   the reference, so a fix with no limit end after it stays untested.
2. **`looked-at-page` covers reviewer runs only.** A ux or ui review row
   whose LOOKED AT is a string not starting with `nothing` is exposed; builder
   rows never are. A builder signal needs a new agent-run row field taken from
   the host's run records (spec 008 and the adapter), more than the smallest
   change, and the issue allows leaving the condition to reviewers.
3. **No snapshot refresh.** Health reads a merged fix's issue snapshot as it
   is. A merged job's snapshot is never refetched, and refreshing it would make
   plain health call the forge, which 019 US1.6 forbids. So a marker a human
   adds to an already merged fix's issue (#168, #180, #197) has no effect until
   some later tool refreshes snapshots; those fixes keep counting as before.
4. **Marker location in a diagnosis.** The diagnostician writes the marker in
   the last section: the last line of the `## Issue` body for factory scope
   (propose files the body unchanged, so the marker reaches the issue and,
   later, the fix's snapshot, with no tool change), or a line of the
   `## Local change` section outside every block for project scope (the
   rules report reads the first matching line of that section). The diagnosis
   header stays as it is, so the diagnosis parser is unchanged.
5. **Row status values.** Every JSON row gains `exposure` (the known
   condition, or null), `exposed` (the count, or null without a known
   condition) and `status`: `open` (no fix filtered the row, every row under
   `--all`), `fixed` (a fix filtered it with no known condition, or with at
   least one exposed run) and `untested` (a known condition and no exposed
   run). `runs` still counts every post-fix run; `failures`, `rate`, `jobs`
   and `flagged` count the exposed runs only, and `rate` is null with none,
   since a rate over zero runs is undefined. An untested row is never flagged
   and prints an `UNTESTED` line after the `PATTERN` lines; `HEALTH: OK` now
   means no `PATTERN` line. An unknown condition counts as no marker, with one
   stderr line per fix job (or per rule in the rules report), and the exit
   code stays 0.

## Consequences

- A usage-limit, feedback or page-looking fix stays visibly untested until a
  run meets its trigger, instead of passing quietly.
- Existing fixes without a marker count exactly as before; only the three new
  JSON keys appear on every row.
- The dashboard's Mitigations table doesn't show `untested` yet, and builder
  runs never count for `looked-at-page` until a run-level page signal exists.
- Health now reads each window job's event log, a local file, so plain health
  still reads files only.
