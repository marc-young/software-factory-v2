# 0030: Agent-run rows and the Factory metrics group

## Context

Spec 008 User Story 2 asks the Job Ledger to turn every agent run tied to a
job into a measured row on each sync (FR-003 to FR-005), to keep those rows by
run id so they outlive the host's records, and to add the reserved `Factory`
metrics group after the project's groups (FR-006, FR-007). Denials use the
active adapter's declared phrases (FR-008), and run-record trouble never
blocks a move (FR-009). The neutral run record (spec 024 FR-006) has no
hand-back marker and no tool inputs beyond `path` and `command`. The spec
leaves open the log's file name and keys, how a hand-back is recognised, how
the review command is matched, how merging works, the `metrics` shape, the
breakdown kinds and what an unreadable log does. This extends ADR 0027 points
7 and 8: sync is no longer the only writer of a cleared `metrics_error`; with
run records it now holds the US2 notes, and adapter warnings are reported.

## Decision

1. **Where it runs.** `sync` reads `factory_hosts.run_log` once and uses it
   for the cost (ADR 0027, unchanged) and for the rows. The rows, the log
   file, `metrics` and `metrics_error` are all set under the job's lock, in
   the same save as the refreshed fields. The cost is computed first, so a
   missing price still fails the sync before anything is written. The
   Router's `sync_fields`, moves, `create`, `queue` and `summary` read no run
   records.
2. **The log.** `agent-runs.json` in the job folder, `{"runs": [row, ...]}`
   sorted by `start` then `id`, written with `write_text` (UTF-8, LF). Row
   keys: `id`, `agent`, `model`, `round`, `start`, `end`, `tool_calls`,
   `resumes`, `required_file`, `file_first_try`, `recovered`, `end_kind`,
   `reply_verdict`, `tool_errors`, `denials`, `looked_at`. The end kind is
   `end_kind` so it doesn't clash with the `end` time. Only runs tied by the
   ADR 0027 rule (`Job folder: <forward-slash job folder>/` in the first
   prompt) become rows. With no tied run, or without H8, no log is written
   and an existing one is left as it is.
3. **The hand-back.** An `agent` message without `error` that is the last
   `agent` message before a later `prompt`, or the last `agent` message of a
   run with `finished: true` (ADR 0002 point 4's rule). Its time is the
   message's `time`. Save evidence counts as before the first hand-back when
   the agent message holding the call is the hand-back or comes before it.
   The reply verdict is the last `VERDICT: PASS|CHANGES` in the text of the
   last hand-back message, for reviewer rows only. On a host that sends the
   reply only through the hand-back tool's input, the record holds no such
   text and `reply_verdict` is `null`, so it never counts as a mismatch.
4. **Save evidence.** A `write` or `edit` call whose `path` is the required
   file, compared after turning `\` into `/` and applying `os.path.normcase`
   to both sides, against the resolved job folder; or, for a reviewer, a
   `shell` call whose `command` matches `factory_ledger.py review <job id>
   <r>` as whitespace-separated tokens, `<r>` followed by whitespace or the
   end. Either needs a `tool` result for its `call_id` with `ok: true`. The
   file's mtime is read in UTC and cut to milliseconds before it is compared
   with the hand-back time (first try) or the run's `end` (recovered).
5. **Resumes and the round.** A resume is a `prompt` after the first whose
   text starts with `Job: <id>. Job folder: <forward-slash folder>/`. The
   round is the first `Build round N`, `Review round N` or `Final round: N`
   in the first prompt.
6. **Sticky merging.** The existing log's rows are read first; a tied record
   replaces the row with its id, and rows of runs no longer in the records
   are kept unchanged. Successes are sticky: an earlier `file_first_try:
   true` stays true (and `recovered` becomes false), and an earlier
   `recovered: true` stays true unless the merged row is first try.
7. **`metrics` shape.** `{"groups": [...]}`, the shape spec 009's script
   output will use. Every group not named `Factory` keeps its place, any old
   `Factory` group is dropped and the new one goes last. A `metrics` that
   isn't such an object counts as no project groups. The group's metrics are
   counted from the merged rows (`no-result`, `recovered`, `abnormal ends`,
   `verdict mismatch`, `denials`, `tool errors`) and from the job folder's
   files (`changes asked`, `looked at nothing`, `gate fails`, `flaky passes`,
   `escapes`); its card is `["no-result"]`.
8. **Breakdown.** Kinds: `no-result`, `recovered`, `mismatch`, `denial` and
   `tool error` per `<agent>/<short model>` (`-` without a model), `end
   <kind>` for abnormal ends only, `changes <r>` per CHANGES review and
   `flaky <test>` once per distinct test in each valid `FLAKY` header. Zero
   counts are left out, keys are cut to 40 characters and equal keys summed,
   and the 20 highest counts are kept, ties broken by key in ascending order.
9. **Denials.** A failed `tool` message whose `first_line`, after one optional
   leading `Error: `, contains one of the adapter's `denial_phrases`
   (case-sensitive). An adapter without the key has none. The shipped
   adapter declares its host's permission-denial messages.
10. **`LOOKED AT`.** `header()`'s key grammar has no spaces, so the review's
    `LOOKED AT` value is read by a small dedicated reader over the same
    header block (case-insensitive key).
11. **Trouble is a note.** Without H8 `metrics_error` stays `agent runs: the
    host provides no run records`. With run records it is the `; `-joined
    notes, or `""`: `agent runs: <n> run record(s) could not be read: <first
    warning>` for adapter warnings; `agent runs: agent-runs.json: <reason>`
    for a log that can't be read or isn't `{"runs": [objects]}`; `agent runs:
    <reason>` for a log that can't be written. The value is one line of at
    most 200 characters. An unreadable log is left untouched, not
    overwritten; the group then counts this sync's rows only. Job files the
    metrics read are read leniently: one that is missing, unreadable or not
    UTF-8 counts as absent, so the metrics never fail a sync.

## Consequences

- Measurement outlives the host's records: rows are kept by run id, and a
  success once seen is never lost when a file is rewritten later.
- A human can fix or remove a corrupt `agent-runs.json`; until then its rows
  are not overwritten and new rows are not persisted.
- Spec 009 can put the project's groups in front of the Factory group
  without reshaping `metrics`, and the dashboard (017) and health checks
  (019) can read the log's keys as listed here.
- Reply-verdict mismatches can only be seen on hosts whose run records carry
  the hand-back reply as text; changing that is a change to 024's format.
