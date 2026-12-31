# Feature Specification: Cost and agent-run measurement

**Feature Branch**: `008-cost-and-agent-runs`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002, 024
**Governs**: `factory/bin/factory_ledger.py`, `factory/bin/factory_jobs.py`, `factory/bin/factory_runs.py`, `factory/agents/factory.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each job shows what its agents cost (Priority: P1)

On every sync, the Ledger asks the host adapter for the neutral run records
(024) of this project, keeps the runs that belong to this job, adds up their
token usage per message, prices it from the configuration, stores each run's
usage and cost on its agent-run row (User Story 2), and stores the job's
API-equivalent cost as the sum of its rows' costs.

**Why this priority**: cost per job was the most-requested missing feature.

**Independent Test**: give the Ledger a fake adapter that returns fixture
neutral run records, and check the computed cost. No host-format fixture is
used here: those belong to the adapter's conformance suite (024 US5).

**Acceptance Scenarios**:

1. **Given** a run record whose first prompt contains
   `Job folder: <absolute job folder>/`, **When** the job syncs, **Then** its
   messages count toward this job, whichever session produced them.
2. **Given** usage in every category the active adapter declares (for
   example input, output, short and long cache writes, and cache reads),
   **Then** each is priced at its own rate per million tokens.
3. **Given** a model with no price row and non-zero tokens, **Then** sync fails
   with a line saying which model needs a price, and saves neither the job
   record nor the agent-run log.
4. **Given** an adapter that reports measurement unavailable (024 US2.7),
   **Then** the cost is `n/a`, the sync succeeds, and `metrics_error` says
   `agent runs: the host provides no run records`.
5. **Given** two tied fixture runs on different priced models, with tokens in
   several declared categories and one synthetic message, **Then** each row's
   `usage` has every declared category, summed over the run's messages with a
   model, its `cost_usd` and `turns` match those messages, and the job's cost
   is the sum of the rows' `cost_usd`, rounded to cents.
6. **Given** a run synced once, **When** a later sync gets no record of it
   from the host, **Then** its row stays and its `cost_usd` still counts in the
   job's cost.
7. **Given** a row saved before rows had the FR-012 fields, **When** the host
   has no record of it, **Then** a sync keeps the row unchanged and it adds 0
   to the job's cost; **When** the host still has its record, **Then** a sync
   fills the fields.
8. **Given** an adapter that declares no category named `cache_read`, or a run
   whose input-side tokens are all 0, **Then** the row's `cache_read_ratio` is
   null; otherwise it is the `cache_read` tokens over the input-side tokens.

---

### User Story 2 - Every agent run becomes a measured row (Priority: P1)

On every sync, the Ledger also writes one row per agent run to the job's
agent-run log, and adds a built-in **Factory** metrics group to the job's
metrics. Rows are merged by run id, so a row survives after the host's record
of the run expires.

**Independent Test**: fixture neutral run records for clean runs, missed
files, resumes, usage limits, denials and verdict mismatches, then check the
rows and the Factory group.

**Acceptance Scenarios**:

1. **Given** a run that wrote its required file before its first hand-back,
   **Then** its row says `file_first_try: true`.
2. **Given** a reviewer that handed back without saving, was resumed, and then
   saved, **Then** `file_first_try: false` and `recovered: true`.
3. **Given** a run that handed back while its required file already existed
   with a modification time at or before the hand-back, **Then** it counts as
   first try, not as no-result.
4. **Given** a run whose last message has `error: limit`, **Then** its end is
   `limit`. `error: api-error` is `api-error`. A run with `finished: false`, or
   one resumed after its last hand-back, is `interrupted`. Otherwise the end is
   `handback`.
5. **Given** a reviewer whose reply says `VERDICT: PASS` while its saved file
   says CHANGES, **Then** the Factory group counts one verdict mismatch.
6. **Given** a tool result with `ok: false` whose first line (after an optional
   leading `Error: `) contains one of the adapter's denial phrases, **Then** it
   counts as a denial and as a tool error. The phrase anywhere else (a later
   line, or a successful result that quotes it) is no denial.
7. **Given** a UX or UI review whose `LOOKED AT:` header starts with `nothing`,
   **Then** it counts toward `looked at nothing`.
8. **Given** a run whose earlier row recorded a success, **When** a later sync
   reads it again after the file was rewritten, **Then** the success stays
   (sticky).
9. **Given** an unreadable agent-run log, or a run log that the adapter
   returned with warnings, **Then** sync still succeeds, and `metrics_error`
   gets an `agent runs:` note.
10. **Given** no run records at all, **Then** no agent-run log is written.
11. **Given** a round's gate record or merge-gate record whose `FLAKY:` header
    is a non-empty JSON array of strings (005 US5), **Then** it counts as one
    `flaky passes`, and the breakdown counts `flaky <test>` once per distinct
    test in it. A `FLAKY:` header that isn't such an array is ignored.
12. **Given** a run in which one call (same class, name, path and command)
    failed three times under three call ids and another call failed once,
    **Then** its row says `loop_repeats: 3` (FR-023). Identical calls that all
    succeed give 0, different calls that each fail once give 1, and a clean
    run gives 0.
13. **Given** a builder run, **Then** its row's `page_opens` is the number of
    distinct `shell` calls whose command matches `factory_browse.py <job>
    builder open` (the row's own job id, the `builder` lens and the `open`
    command, with the same lookbehind as the review command) and whose tool
    result has `ok: true`; 0 when there is none. One call counts at most once.
    Another lens or job id, another browser command and a raw browser program
    call don't count. Every other agent's row has `page_opens: null`, and a
    row whose run record has expired keeps no `page_opens` value (ADR 0208).

---

### User Story 3 - Each job shows its machine time (Priority: P2)

Wall clock time, from a job's start to its end, includes every wait for a
usage limit or a human. On every full sync and every next-action save (025),
the Ledger also works out the job's machine time: only the time its agents
and the gate's checks actually ran.

**Independent Test**: fixture neutral run records with and without usage-limit
errors, and a temporary job folder with gate records, then check each row's
machine time and the job's total and phases.

**Acceptance Scenarios**:

1. **Given** a run with an agent message whose `error` is `limit` at T1 and a
   next message at T2, **Then** its row's `machine_seconds` is its end minus
   its start, less T2 - T1. A limit message with no later message adds no
   wait.
2. **Given** two reviewer runs that overlap, **Then** each adds its full time
   to the `review` phase.
3. **Given** a row saved before rows had `machine_seconds`, **Then** it adds
   its end minus its start.
4. **Given** a round's gate record and merge-gate record (005), **Then** the
   seconds of their checks line and of each rerun line add to the `gate`
   phase. A file or line that is missing or doesn't parse adds 0 and never
   fails the sync.

---

### User Story 4 - A failing run keeps its evidence (Priority: P2)

The host deletes its run records after a while, so the evidence of a failed
run would be gone before anyone diagnoses it (019 US2). On every full sync and
every next-action save (025), the Ledger saves a trimmed copy of each finished
run that fails a per-run health kind to the job folder's `runs/`, once.

**Independent Test**: a fake adapter with fixture neutral run records, failing
and clean, and a temporary job folder; sync, then read `runs/`.

**Acceptance Scenarios**:

1. **Given** a finished run whose row fails a per-run kind (no-result,
   abnormal-end, verdict-mismatch, denials, tool-errors, looked-at-nothing,
   loop, or the latest builder run of a round whose gate record says
   `GATE: FAIL`),
   **Then** the sync writes `runs/<run id>.json`. A clean run, an earlier
   builder run of a failed round that is otherwise clean, a run whose end is
   `limit` and that fails no other per-run kind and is not charged with a
   failed gate round (`usage-limit` saves no copy), and a run with
   `finished: false` get none.
2. **Given** a saved copy, **Then** it holds only the listed keys: no full tool
   output, and text past its limit cut with ` [cut]`.
3. **Given** a copy larger than the file cap, **Then** trailing messages are
   dropped and counted in `cut_messages`; when even no message fits, or the
   copy would take `runs/` past the job cap, it is not saved and
   `metrics_error` gets a `runs:` note.
4. **Given** a saved copy, **When** a later sync reads a changed record of the
   run, or none, **Then** the file stays byte-identical.
5. **Given** a write that fails, a bad `run_copies` setting or an unsafe run
   id, **Then** nothing is saved for it, `metrics_error` gets a `runs:` note,
   and the sync and every later move still succeed.
6. **Given** a bad `health` setting or a bad `health.loop_threshold`, **Then**
   `metrics_error` gets a `runs:` note (FR-024), no row counts as failing
   `loop` in that call, and the copies for the other failing kinds are still
   saved.

---

### User Story 5 - Each run shows what the orchestrator cost (Priority: P2)

The orchestrator's own tokens are in no job's cost (FR-002), so they went
unmeasured. Each `/factory run` (and `/factory run <n>`, and a headless run)
starts with the Ledger's `run-start` and ends with its `run-end` (016 FR-011),
which write one run summary, `factory/logs/runs/<run id>.json`, outside every
job folder: the run's start and end, and the orchestrator's usage, cost, turns
and peak context, read from the host's record of the orchestrator's session
(024 US2).

**Independent Test**: temporary `factory/jobs/` and `factory/logs/` folders
and a fake adapter whose session read returns a fixture neutral record; run
`run-start`, then `run-end`, and read the summary.

**Acceptance Scenarios**:

1. **When** `run-start` runs, **Then** it writes `factory/logs/runs/<id>.json`
   with `id` and `start` set and every other key null, and prints
   `RUN <id>`, where `<id>` is the UTC time as `YYYYMMDD-HHMMSS` (with `-2`,
   `-3`, ... when that summary exists). It needs no configuration, forge or
   git.
2. **Given** an orchestrator record holding the `RUN <id>` line as a whole
   line of any of its tool results, not only the first line (024 US2.9),
   **When** `run-end <id>` runs, **Then** the summary gets its `end` and the usage,
   turns, peak context and cost of the record's agent messages with a model
   timed within `[start, end]`, and the command prints
   `RUN <id>: cost <c> USD, peak context <p> tokens`.
3. **Given** a used model with no price, **Then** the counts are kept,
   `cost_usd` is null and `note` is the price error.
4. **Given** a host without run records, no record, a warning or a read that
   raises, **Then** the counts and cost are null, `note` says why in one
   line, the summary is written and `run-end` exits 0.
5. **Given** a run summary, **Then** no job's `cost_usd`, agent-run log,
   machine time or the summary table's total changes.

---

### User Story 6 - The board sees running agents (Priority: P2)

While the orchestrator waits on its agents, the user can't tell a long run
from a stuck one. The Ledger writes a running-agents snapshot into the job
record, from the host's unfinished run records, on every sync and next-action
save and on its `live` command, and the board (017 US1.6) shows it and flags
stuck runs.

**Independent Test**: a fake adapter with fixture neutral run records, one
unfinished, temporary job folders and a fixed clock; sync, save or run `live`,
then read `job.json`.

**Acceptance Scenarios**:

1. **Given** a name in `next.running` and an unfinished run tied to the job of
   that agent (for a reviewer, of the name's round), **Then** `running_agents`
   holds its entry: start and last tool call cut to the second, the distinct
   tool calls, the job's round, and `taken_at` the time of the save.
2. **Given** only a finished run, a run of another job or round, or a run of an
   agent not in `next.running`, **Then** there is no entry; with no entry, or
   without run records, `running_agents` is removed.
3. **Given** a local `stuck_runs` value, **Then** `stuck_after` holds it; a bad
   value gives the defaults and a `live:` note last in `metrics_error`.
4. **Given** `live` with no job, **Then** every job not in a terminal stage is
   refreshed and `<id>: <n> running` printed for each; with jobs, only those;
   an unknown job exits 1 and saves nothing. No other record field changes.

### Edge Cases

- The path in prompts uses forward slashes on every platform, so matching
  compares the forward-slash form of the job folder.
- Agent messages with no model (synthetic, 024 FR-006) are ignored when
  finding a run's model. The run's model is the one most of its messages used.
- A resume is a prompt message, after the first, that starts with the job
  header. The adapter has already removed any host wrapper text (024 US2.4).

## Requirements *(mandatory)*

- **FR-001**: Each prompt the orchestrator sends MUST start with the job
  header, which contains `Job folder: <absolute path>/` exactly. This string
  ties a run to its job. The next-action operation builds every job prompt
  (025 FR-003).
- **FR-002**: Cost MUST be the sum of the numeric `cost_usd` of the job's
  agent-run rows, rounded to cents, so rows of runs whose host records have
  expired keep counting. A row with no numeric `cost_usd` adds 0. With run
  records and no rows the cost is 0. A row's cost is API-equivalent. The
  orchestrator's own tokens are counted only in run summaries (FR-025 to
  FR-029), never in a job's cost.
- **FR-003**: Each agent-run row MUST hold: run id, agent type, model, round
  (from `Build round N`, `Review round N` or `Final round: N` in the first
  prompt), start and end times, distinct tool calls, resumes, required file,
  `file_first_try`, `recovered`, end (`handback`, `limit`, `api-error` or
  `interrupted`), reviewer reply verdict, tool errors, denials,
  `loop_repeats` (FR-023), `looked_at`, `page_opens` (US2.13),
  `machine_seconds` (FR-010), and
  `usage`, `cost_usd`, `cache_read_ratio`, `turns`, `definition` and
  `upstream` (FR-012). The row's keys are those of the Agent-run row fields
  table below (FR-034).
- **FR-004**: The required file MUST be: intake file for intake, spec for the
  spec writer, build report for the builder, decision for the approver,
  `round-<N>/review-<r>.md` for reviewer `r`.
- **FR-005**: A first-try success MUST be one of these: before the first
  hand-back, a successful tool call of class `write` or `edit` on the required
  file; for a reviewer, a successful `shell` call that runs the Ledger's
  review command for this job and reviewer; or the file already existed with
  mtime ≤ the hand-back time.
- **FR-006**: The Factory group MUST hold: `no-result` [missed, tried],
  `recovered` [recovered, missed], `abnormal ends`, `changes asked`
  [CHANGES verdicts, all review verdicts in round folders], `verdict mismatch`,
  `denials`, `tool errors`, `looked at nothing`, `gate fails` [FAIL rounds,
  gated rounds], `flaky passes` (gate and merge-gate records with a valid
  `FLAKY:` header), and `escapes` (feedback files). Its card shows
  `no-result`. Its breakdown counts per `<kind> <agent>/<short model>`, plus
  `end <kind>`, `changes <reviewer>` and `flaky <test>`, keeps the top 20 by
  count, and cuts keys to 40 characters.
- **FR-007**: The group name `Factory` MUST be reserved. The Factory group is
  appended after the project's groups (009).
- **FR-008**: The denial phrases MUST be the active adapter's declared list
  (024 FR-004), matching its host's permission-denial messages.
- **FR-009**: A failure to get run records MUST never block a move. Only the
  Ledger writes run copies (FR-013 to FR-022); no tool executes, sources or
  evaluates them: they are data.
- **FR-010**: A row's `machine_seconds` MUST be the run's end minus its start,
  less its usage-limit waits, rounded to one decimal, or 0 when a time is
  missing or the result is negative. A usage-limit wait is the time from an
  agent message whose `error` is `limit` to the next message in the same run.
- **FR-011**: Every full sync and every next-action save (025 FR-007) MUST
  set the job's `machine_seconds` (the total)
  and `machine_phases` (seconds for exactly `intake`, `spec`, `build`, `gate`,
  `review` and `approve`), rounded to one decimal, from the agent-run rows and
  the round files. The intake, spec writer, builder, reviewer and approver rows
  go to their phases; a row of any other agent adds to the total only. Gate
  time is the seconds of the `Checks passed|failed` and `Rerun <k>` lines of
  every round's gate and merge-gate record. The Router's sync and moves don't
  set them, and wall clock time doesn't change.
- **FR-012**: Each row built from a run record MUST hold, counting only the
  run's agent messages that have a model:
  - `usage`: one integer per category the active adapter declares (every
    declared category is a key, 0 when unused), the sum of that category's
    tokens over those messages;
  - `cost_usd`: the sum of those messages' prices (FR-002, US1.2), rounded to
    6 decimals; a model with non-zero tokens and no price row, or no rate for a
    used category, fails the sync with one line (US1.3);
  - `cache_read_ratio`: the tokens of the declared category named
    `cache_read` over the sum of the tokens of every declared category except
    the one named `output`, rounded to 4 decimals; null when no category is
    named `cache_read` or that sum is 0;
  - `turns`: the number of those messages;
  - `definition`: the git blob hash (40 lowercase hex characters) of
    `<workspace>/factory/agents/<agent>.md`, where `<workspace>` is the job
    record's `workspace`; null when the agent name doesn't match
    `^[a-z0-9][a-z0-9-]*$`, the workspace is not a non-empty absolute path,
    or the file is missing or can't be read;
  - `upstream`: the stripped text of `<workspace>/factory/UPSTREAM` (021);
    null when the workspace is unknown or the file is missing, unreadable, not
    UTF-8 or empty.
  The merge by run id keeps an earlier row's non-null `definition` and
  `upstream` when the fresh row's value is null (sticky); the other fields
  come from the fresh row. A row with no fresh record stays unchanged, and code
  that reads rows treats a missing FR-012 field in an older row as null.
- **FR-013**: Every full sync and every next-action save (025 FR-007) with run
  records MUST, after merging the rows, save a run copy for each run tied to
  the job in the current run log, in merged-row order, whose record has
  `finished: true`, whose merged row fails a per-run kind of 019 US1.4
  (no-result, abnormal-end, verdict-mismatch, denials, tool-errors,
  looked-at-nothing, loop, or being the builder row charged with a
  `GATE: FAIL` round), decided exactly as health decides them (loop with the
  threshold of FR-024), and that has no file yet at
  `runs/<run id>.json`. `escapes` and `usage-limit` save nothing, so a run
  whose end is `limit`, that fails no other per-run kind and is not charged
  with a `GATE: FAIL` round gets no copy; a row whose record is gone
  from the log saves nothing and adds no note.
- **FR-014**: A run copy MUST be UTF-8 JSON with a 2-space indent and LF line
  endings, with exactly the top-level keys `id`, `agent`, `start`, `end`,
  `finished`, `cut_messages` and `messages`. Messages keep record order, and
  each copies only these keys, when present: a prompt `id`, `time`, `role`,
  `text` (cut to `prompt_chars`); an agent message `id`, `time`, `role`,
  `model`, `usage`, `error`, `text` (cut to `text_chars`) and `tool_calls`,
  each call only `id`, `class`, `name`, and `path` or `command`, each cut to
  `text_chars`; a tool result `id`, `time`, `role`, `call_id`, `ok`,
  `first_line` (cut to `text_chars`). It MUST never hold full tool output.
- **FR-015**: A string longer than its limit MUST keep its first `<limit>`
  characters followed by exactly ` [cut]`; a string within it is unchanged.
- **FR-016**: A copy larger than `file_bytes` (UTF-8 bytes) MUST keep the
  longest leading run of messages that fits and set `cut_messages` to the
  number dropped (0 when none). When no message fits, the run MUST NOT be
  saved: `runs: <id>: not saved, over the file cap of <file_bytes> bytes`.
- **FR-017**: When the regular `*.json` files already in `runs/` plus the new
  copy would be larger than `job_bytes`, the run MUST NOT be saved:
  `runs: <id>: not saved, over the job cap of <job_bytes> bytes`.
- **FR-018**: The limits MUST come from the optional `run_copies` setting
  (001), positive integers with code defaults `prompt_chars` 2000,
  `text_chars` 500, `file_bytes` 65536 and `job_bytes` 1048576. A setting that
  is not an object, or a key that is not a positive integer, MUST save nothing
  in that call: `runs: run_copies must be an object, found <value>` or
  `runs: run_copies.<key> must be a positive integer, found <value>`.
- **FR-019**: A run id that doesn't match `^[A-Za-z0-9._-]+$`, or is `.` or
  `..`, MUST NOT be saved: `runs: <id>: not a safe file name`.
- **FR-020**: The Ledger MUST create `runs/` when needed and write each copy
  through a temporary file in `runs/` and an atomic replace, so no partial
  copy is left. A failed write removes the temporary file and adds
  `runs: <id>: <reason>`. A saved copy MUST never be rewritten, refreshed or
  deleted.
- **FR-021**: `runs:` notes MUST go into `metrics_error` after the
  `agent runs:` notes, through the same join and 200-character cut. Saving
  copies MUST never fail the sync or the next-action save, and never block a
  move.
- **FR-022**: The diagnostician reads a run's copy when its host record has
  expired or there are none (019 US2.1).
- **FR-023**: A row's `loop_repeats` MUST be the largest number of failing
  calls in the run that share one key, or 0 when the run has no failing call,
  counted from the neutral run record only. A call is a dict in an agent
  message's `tool_calls`; it fails when a tool message in the same run has
  `call_id` equal to the call's `id` and `ok` exactly `false`. Its key is its
  `class`, `name`, `path` and `command` together, a missing or non-string
  value counting as absent. Each distinct call id counts once; a call with no
  `id`, or with no failing result, counts nothing. Rows saved before this
  field existed have none, and health counts no `loop` run for them.
- **FR-024**: Run copies MUST decide `loop` with the optional
  `health.loop_threshold` (001, 019 US1.4), a positive integer with the code
  default 5, the same constant health uses. A `health` setting that is not an
  object, or a `loop_threshold` that is not a positive integer, MUST add the
  note `runs: health must be an object, found <value>` or
  `runs: health.loop_threshold must be a positive integer, found <value>`;
  then no row counts as failing `loop` in that call, the other kinds' copies
  are still saved, and the sync never fails (FR-021).
- **FR-025**: `run-start` MUST take the run id from the current UTC time as
  `YYYYMMDD-HHMMSS`, appending `-<k>` with the smallest free `k` from 2 when
  `factory/logs/runs/<id>.json` exists; create `factory/logs/runs/` when
  needed; write `<id>.json` with exactly the keys `id`, `start`
  (`YYYY-MM-DDTHH:MM:SSZ`), `end`, `usage`, `cost_usd`, `turns`,
  `peak_context` and `note`, all but `id` and `start` null, through a temporary file in the same
  folder and an atomic replace, as UTF-8 JSON with a 2-space indent, LF line
  endings and a final newline; and print exactly `RUN <id>`. It needs no
  forge, git or configuration.
- **FR-026**: `run-end <id>` MUST exit 2 with one line for an `<id>` that
  doesn't match `^[A-Za-z0-9._-]+$` or is `.` or `..`, and exit 1 with one
  line naming the id, writing nothing, when `factory/logs/runs/<id>.json` is
  missing or isn't a JSON object with a string `start`. It loads the
  configuration and the active adapter (a failure exits 1 with one line), sets
  `end`, and reads the orchestrator's record with the marker `RUN <id>`
  (024 US2.9). Calling it again recomputes the summary with a new `end`.
- **FR-027**: With a record, `run-end` MUST count the record's agent messages
  that have a model and whose `time` is within `[start, end]`, compared as
  instants: `usage` one integer per declared category (every category a key,
  0 when unused); `turns` their number; `peak_context` the largest, over them,
  of a message's tokens in every declared category except `output` (0 with
  none); `cost_usd` the sum of their prices (FR-012), rounded to 6 decimals;
  `note` null. A model with no price row or no rate for a used category keeps
  the counts, with `cost_usd` null and `note` the price error line.
- **FR-028**: Without run records, `usage`, `turns`, `cost_usd` and
  `peak_context` MUST be null and `note` `the host provides no run records`.
  With run records and no record they are null and `note` is
  `orchestrator record: <first warning>`, or `orchestrator record: not found`
  with no warning; a read that raises gives
  `orchestrator record: <exception type>: <message>`. Every `note` is one line
  cut to 200 characters. None of these is a failure: `run-end` rewrites the
  summary (format of FR-025, keeping `id` and `start`), prints
  `RUN <id>: cost <c> USD, peak context <p> tokens` (`<c>` with two decimals,
  each `n/a` when null) and exits 0.
- **FR-029**: `run-start` and `run-end` MUST never read or write a file under
  `factory/jobs/`, and no other Ledger operation reads `factory/logs/runs/`.
  The orchestrator's cost is never added to a job's `cost_usd`, agent-run log,
  machine time or the summary table's total.
- **FR-030**: The stuck thresholds MUST come from the optional `stuck_runs`
  setting (001), an object with positive integers `elapsed_seconds` (default
  5400) and `idle_seconds` (default 900); a missing key takes its default. A
  setting that is not an object, or a present key that is not a positive
  integer, MUST give both defaults and the note `live: stuck_runs must be an
  object, found <value>` or `live: stuck_runs.<key> must be a positive
  integer, found <value>`.
- **FR-031**: The running-agents snapshot MUST be built from the job record,
  the job folder and the run log. For each name in `next.running`, in order,
  the agent is the name less its `-<job id>` suffix and anything after it; the
  matching run is a run tied to the job (FR-001) of that agent with `finished`
  not `true` and, for a reviewer name `…-r<N>`, whose first prompt's round
  (FR-003) is N; of several, the latest `start`. A name with no match, or whose
  run's start does not parse, gets no entry. An entry is `{name, agent, round,
  run, start, tool_calls, last_tool_call}`: the job record's round, the run
  id, the start in UTC as `YYYY-MM-DDTHH:MM:SSZ`, the distinct tool calls
  (FR-003), and the time, in the same format, of the last agent message with a
  tool call, or null. With an entry the record's `running_agents` MUST be
  `{taken_at, stuck_after: {elapsed_seconds, idle_seconds}, runs: [entry…]}`
  with the thresholds in effect; with none, or without run records (024 H8),
  it MUST be removed.
- **FR-032**: Every full sync and every next-action save (025 FR-007) MUST set
  the snapshot from the run log they read. A `stuck_runs` note goes into
  `metrics_error` as `live: …` after the `agent runs:` and `runs:` notes,
  through the same join and 200-character cut. Building it MUST never fail the
  sync or the save: an unexpected error removes `running_agents` and adds a
  `live: <reason>` note.
- **FR-033**: `factory_ledger.py live [<job> …]` MUST load the configuration
  and the adapter as `sync` does, read the run log once and run no metrics
  script, forge or git. With no job it refreshes every job not in a terminal
  stage; with jobs (id or issue number, any stage) only those, all resolved
  before anything is saved, an unknown one printing one line on stderr and
  exiting 1. For each job, in id order, under its lock, it sets or removes
  only `running_agents` (FR-031) and prints `<id>: <n> running`. A bad
  `stuck_runs` prints its `live:` note once on stderr and still exits 0;
  configuration, adapter and Ledger errors print one line and exit 1.
- **FR-034**: Every row built from a run record MUST have exactly the keys of
  the Agent-run row fields table below, and every row key that health (019) or
  the OpenTelemetry export (027) reads MUST be in that table.
  `tests.test_agent_run_fields` checks both.

### Agent-run row fields

The keys of an agent-run row (FR-003), each a top-level key of the row. `usage`
is an object keyed by the active adapter's declared usage categories. A row
saved before a field existed may lack that field, and code that reads rows
treats it as null (FR-012). Null when says when the value is null (`never` when
it can't be). Read by lists, in number order, the specs whose tools read the
key by name, or `none`. The diagnostician (019) also reads the whole agent-run
log as data.

| Key | Type | Null when | Meaning | Read by |
|---|---|---|---|---|
| `id` | string | never | The run id of the host's run record (024 FR-006); rows merge by it (US2). | 008, 027 |
| `agent` | string | never | The agent type, the run record's definition name (FR-003). | 008, 019, 027 |
| `model` | string | the run has no agent message with a model | The model most of the run's agent messages used (FR-003, Edge Cases). | 008, 019, 027 |
| `round` | integer | the first prompt has no `Build round N`, `Review round N` or `Final round: N` | The round from the first prompt (FR-003). | 008, 019, 027 |
| `start` | string | never | The run's start time, from the run record (FR-003). | 008, 019, 027 |
| `end` | string | never | The run's end time, from the run record (FR-003). | 008, 019, 027 |
| `machine_seconds` | number | never | The run's end minus its start, less its usage-limit waits (FR-010). | 008, 027 |
| `tool_calls` | integer | never | The run's distinct tool calls (FR-003). | 019, 027 |
| `resumes` | integer | never | The prompts after the first that start with the job header (FR-003, Edge Cases). | none |
| `required_file` | string | the agent has no required file (FR-004), or the agent is a reviewer and the run has no round | The required file's path in the job folder (FR-004). | 008, 019 |
| `file_first_try` | boolean | `required_file` is null | The required file was saved before the first hand-back (FR-005, US2.1, US2.3); sticky (US2.8). | 008, 019 |
| `recovered` | boolean | `required_file` is null | The required file was saved only after the first hand-back (US2.2); sticky (US2.8). | 008 |
| `end_kind` | string | never | How the run ended: `handback`, `limit`, `api-error` or `interrupted` (FR-003, US2.4). | 008, 019, 027 |
| `reply_verdict` | string | the agent is not a reviewer, or its last hand-back holds no `VERDICT: PASS` or `VERDICT: CHANGES` | The reviewer's reply verdict, `PASS` or `CHANGES` (FR-003, US2.5). | 008, 019 |
| `tool_errors` | integer | never | The run's tool results with `ok: false` (FR-003, US2.6). | 008, 019 |
| `denials` | integer | never | The tool errors whose first line holds a denial phrase (FR-008, US2.6). | 008, 019 |
| `loop_repeats` | integer | never | The largest number of failing calls that share one key (FR-023, US2.12). | 008, 019 |
| `looked_at` | string | the agent is not `reviewer-ux` or `reviewer-ui`, or its required file is null, can't be read or has no `LOOKED AT:` header | The saved review's `LOOKED AT:` header (US2.7). | 008, 019 |
| `page_opens` | integer | the agent is not `builder` | The builder's successful browser `open` calls (US2.13). | 019 |
| `usage` | object | never | Tokens per declared category over the messages with a model (FR-012). | 027 |
| `cost_usd` | number | never | The run's API-equivalent price (FR-002, FR-012). | 008, 027 |
| `cache_read_ratio` | number | no declared category is named `cache_read`, or the ratio's denominator is 0 (FR-012) | The `cache_read` tokens over the tokens of every category but `output` (FR-012). | none |
| `turns` | integer | never | The run's agent messages with a model (FR-012). | 027 |
| `definition` | string | the agent name is not a definition name, the workspace is unknown, or the definition file can't be read (FR-012) | The git blob hash of the agent's definition in the workspace (FR-012); sticky. | 008 |
| `upstream` | string | the workspace is unknown, or `factory/UPSTREAM` is missing, unreadable, not UTF-8 or empty (FR-012) | The workspace's upstream pin (FR-012, 021); sticky. | 008 |

### Key Entities

- **Agent-run log**: `{runs: [row…]}` per job, sorted by start time.
- **Agent-run row**: one measured run (FR-003): what it did, how it ended,
  what it cost (`usage`, `cost_usd`, `cache_read_ratio`, `turns`) and which
  agent definition and upstream factory version produced it (`definition`,
  `upstream`). The job's cost is the sum of its rows' costs.
- **Machine time**: the time a job's agents and gate checks actually ran, in
  seconds. Waits between runs (usage limits, humans) are never inside a run, so
  they never count.
- **Run copy**: `runs/<run id>.json` in the job folder, a trimmed copy of a
  failing finished run's neutral record (FR-014), written once by the Ledger.
- **Run summary**: `factory/logs/runs/<run id>.json`, one per orchestrator
  run (FR-025): its start and end and the orchestrator's `usage`, `cost_usd`,
  `turns`, `peak_context` and a `note` when they couldn't be measured. It is
  outside every job folder, gitignored with `factory/logs/`, and in no job's
  cost or total.
- **Running-agents snapshot**: `running_agents` in the job record (FR-031),
  the unfinished runs of the agents the orchestrator waits on, with the stuck
  thresholds in effect; refreshed, never kept stale, by every sync, save and
  `live`.
- **Short model**: the active adapter's short name for a host model id (024
  FR-004), for example the id without its vendor prefix, cut at the first
  `-`.

## Success Criteria *(mandatory)*

- **SC-001**: Every row field above is covered by a test on fixture neutral
  run records.

## Assumptions

- The host's records of runs expire (after 30 days by default on some hosts).
  Rows are kept by run id, so measurement and the job's cost outlive them.
- Runs whose host records expired before run copies existed, and runs that
  are not finished, are not saved: an unfinished run may still change, and a
  copy is never rewritten.
