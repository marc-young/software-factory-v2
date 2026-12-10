# Feature Specification: Cost and agent-run measurement

**Feature Branch**: `008-cost-and-agent-runs`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002, 024
**Governs**: `factory/bin/factory_ledger.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each job shows what its agents cost (Priority: P1)

On every sync, the Ledger asks the host adapter for the neutral run records
(024) of this project, keeps the runs that belong to this job, adds up their
token usage per message, prices it from the configuration, and stores the
job's API-equivalent cost.

**Why this priority**: cost per job was the most-requested missing feature.

**Independent Test**: give the Ledger a fake adapter that returns fixture
neutral run records, and check the computed cost. No host-format fixture is
used here: those belong to the adapter's conformance suite (024 US5).

**Acceptance Scenarios**:

1. **Given** a run record whose first prompt contains
   `Job folder: <absolute job folder>/`, **When** the job syncs, **Then** its
   messages count toward this job, whichever session produced them.
2. **Given** usage in every category the active adapter declares (on Claude
   Code: input, output, 5-minute and 1-hour cache writes, and cache reads),
   **Then** each is priced at its own rate per million tokens.
3. **Given** a model with no price row and non-zero tokens, **Then** sync fails
   with a line saying which model needs a price.
4. **Given** an adapter that reports measurement unavailable (024 US2.7),
   **Then** the cost is `n/a`, the sync succeeds, and `metrics_error` says
   `agent runs: the host provides no run records`.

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

---

### User Story 3 - Each job shows its machine time (Priority: P2)

Wall clock time, from a job's start to its end, includes every wait for a
usage limit or a human. On every full sync and every next-action save (025),
the Ledger also works out the job's machine time: only the time its agents and the gate's checks actually ran.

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
- **FR-002**: Cost MUST be the API-equivalent sum over every run tied to the
  job, rounded to cents. The orchestrator's own tokens are not counted.
- **FR-003**: Each agent-run row MUST hold: run id, agent type, model, round
  (from `Build round N`, `Review round N` or `Final round: N` in the first
  prompt), start and end times, distinct tool calls, resumes, required file,
  `file_first_try`, `recovered`, end (`handback`, `limit`, `api-error` or
  `interrupted`), reviewer reply verdict, tool errors, denials, `looked_at`, and
  `machine_seconds` (FR-010).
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
- **FR-009**: A failure to get run records MUST never block a move.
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

### Key Entities

- **Agent-run log**: `{runs: [row…]}` per job, sorted by start time.
- **Machine time**: the time a job's agents and gate checks actually ran, in
  seconds. Waits between runs (usage limits, humans) are never inside a run, so
  they never count.
- **Short model**: the active adapter's short name for a host model id (024
  FR-004). On Claude Code, the id without the vendor prefix, cut at the first
  `-` (`claude-sonnet-5-5` → `sonnet`).

## Success Criteria *(mandatory)*

- **SC-001**: Every row field above is covered by a test on fixture neutral
  run records.

## Assumptions

- The host's records of runs expire (30 days by default on Claude Code). Rows
  are kept by run id, so measurement outlives them.
