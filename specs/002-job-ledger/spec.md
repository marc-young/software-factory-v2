# Feature Specification: Job Ledger

**Feature Branch**: `002-job-ledger`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 001
**Governs**: `factory/bin/factory_ledger.py`, `factory/bin/factory_jobs.py`, `factory/bin/factory_runs.py`, `factory/bin/factory_moves.py`, `factory/bin/factory_forge.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Only legal moves happen (Priority: P1)

The orchestrator asks the Ledger to move a job to a new stage. The Ledger
checks the legal-move table and the files that justify the move, and either
makes the move or refuses with one line saying why. Nothing else writes the
job record.

**Why this priority**: every other part relies on the record being trustworthy.

**Independent Test**: create fixture job folders in each stage, request legal
and illegal moves, and check the record and the refusal lines.

**Acceptance Scenarios**:

1. **Given** a job in `intake`, **When** a move to `build` is requested,
   **Then** it is refused as "not a legal transition" and the record is
   unchanged.
2. **Given** a job in `intake` whose intake file says `DECISION: REJECT`,
   **When** a move to `spec` is requested, **Then** it is refused, naming the
   decision found and the one needed.
3. **Given** a job in `build`, round 2, whose build report's first line is
   `STATUS: READY (round 1)`, **When** a move to `gate` is requested, **Then**
   it is refused because the report is from another round.
4. **Given** a build report whose first line is `STATUS: READY` with no round,
   **When** a move to `gate` is requested, **Then** it is refused because the
   line names no round.
5. **Given** a job in `gate` whose gate record names a commit other than the
   workspace's HEAD, **When** any move is requested, **Then** it is refused:
   run the gate again.
6. **Given** a job in `build` with a READY report for this round, **When** a
   move to `gate` is requested while the workspace is on another branch or a
   detached HEAD, or has uncommitted changes, or has no commit on top of the
   remote base, **Then** it is refused, naming the problem, and nothing is
   pushed.
7. **Given** a job in `build` with a READY report, a clean workspace on the
   job branch and no PR, **When** it moves to `gate`, **Then** the Ledger
   publishes the branch (FR-014): it pushes it, opens the draft PR, records
   the PR's number and URL, and the job is in `gate`. **Given** the branch
   already has an open PR, **Then** it only pushes and records that PR.
8. **Given** the branch adds a changelog entry headed `## #PRNUM: <title>`,
   **When** it moves to `gate`, **Then** the heading reads `## #<PR number>:
   <title>` in a new commit on the branch, which is pushed. Other lines of the
   changelog, `#PRNUM` headings the branch didn't add included, are unchanged.
9. **Given** a job in `intake` whose intake file says `DECISION: NEEDS-INFO`,
   **When** it moves to `needs-info`, **Then** the job's event log
   `events.jsonl` gets one line: a `move` event from `intake` to `needs-info`
   with cause `move` (FR-016). **When** a move to `build` is then requested,
   **Then** it is refused, the log gets one `refused` event whose reason is
   the printed refusal line, and no other file changes.

---

### User Story 2 - Rounds are counted and bounded (Priority: P1)

Each pass through build, gate and review is one round. When a gate fails or a
review asks for changes in the last allowed round, the job goes to a human
instead of another round.

**Independent Test**: drive a fixture job through failing rounds and check the
round numbers, the round folders and the escalation at the limit.

**Acceptance Scenarios**:

1. **Given** a job in `spec` with a spec file, **When** it moves to `build`,
   **Then** the round becomes 1, `round-1/` exists, and the gate and review
   fields are cleared.
2. **Given** a failed gate in round 2 of 3, **When** a move to `needs-human`
   is requested, **Then** it is refused: go to `build`.
3. **Given** a failed gate in round 3 of 3, **When** a move to `build` is
   requested, **Then** it is refused: go to `needs-human`. **When**
   `needs-human` is requested, **Then** the Ledger writes an escalation
   decision citing the round's gate record.
4. **Given** review CHANGES in the last round, **When** the job moves to
   `needs-human`, **Then** the escalation names the reviewers that asked for
   changes.
5. **Given** a `needs-human` job that got feedback, **When** it moves to
   `build`, **Then** its round limit becomes the current round plus
   `max_rounds`.

---

### User Story 3 - Reviewers save reviews through the Ledger (Priority: P1)

A reviewer passes its whole review as data to the Ledger's review operation.
The Ledger checks it and saves it as the round's review file for that
reviewer.

**Independent Test**: save valid and invalid reviews and check what is
written.

**Acceptance Scenarios**:

1. **Given** a job in `review` with `code` routed, **When** a review starting
   with `VERDICT: PASS` is saved for `code`, **Then**
   `round-<N>/review-code.md` holds it, and the Ledger prints one line
   `<absolute path>: VERDICT: PASS`.
2. **Given** a job not in `review`, or a reviewer that isn't routed, or a first
   line other than exactly `VERDICT: PASS` or `VERDICT: CHANGES`, **When** a
   save is attempted, **Then** it is refused and nothing is written. An
   earlier valid review stays.
3. **Given** a saved review, **When** the same reviewer saves again, **Then**
   the second save replaces the first.
4. **Given** a saved review, **When** the job syncs, **Then** the record shows
   that reviewer's verdict.

---

### User Story 4 - Derived fields stay fresh (Priority: P2)

On a sync, the Ledger refreshes the record's derived fields from the job's
files, so the dashboard and the orchestrator see the truth.

**Acceptance Scenarios**:

1. **Given** an intake file with header `DECISION: ACCEPT`, `RISK: medium`,
   `SURFACES: ui, security`, `RESCOPED: no`, **When** the job syncs, **Then**
   the record's intake is decision ACCEPT, risk medium, surfaces
   [ui, security], rescoped false.
2. **Given** `SURFACES: none`, **When** it syncs, **Then** surfaces is an empty
   list.
3. **Given** a job in review where one reviewer's file is missing and another's
   first line is garbage, **When** it syncs, **Then** their verdicts are
   `pending` and `invalid`.

---

### User Story 5 - A summary table of jobs (Priority: P3)

**Acceptance Scenarios**:

1. **Given** jobs, **When** a summary is requested, **Then** it prints one row
   per job (job, issue, stage, round, PR, cost, time), then a total line
   saying the cost is API-equivalent and covers factory agents only.
2. **Given** a summary request naming jobs by id or issue number, **Then** only
   those jobs are listed. A summary syncs for display only and saves nothing.

### Edge Cases

- Two Ledger invocations on the same job at once: one waits for the other
  (per-job exclusive lock). Writes are atomic: a crash never leaves a
  half-written record.
- A job may be named by its id (`004-dark-mode`) or by its issue number (`12`).
- An unknown job, a missing argument or an unknown command prints usage or one
  error line and exits non-zero. A help request prints usage and exits 0.
- A job created before the event log existed has no `events.jsonl`. That is
  valid: it moves, syncs and summarizes as before, and its first logged event
  creates the file. Earlier events are never backfilled.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The Ledger MUST be the only writer of job records. Each record
  MUST be machine-readable, and readable by the dashboard over static HTTP.
- **FR-002**: Stages MUST be: `intake`, `needs-info`, `spec`, `build`, `gate`,
  `review`, `approve`, `merging`, `needs-human`, `merged`, `rejected`.
  Terminal: `merged`, `rejected`. Waiting: `needs-info`, `needs-human`. Every
  other stage is running and holds a concurrency slot, whether or not an agent
  is working on it.
- **FR-003**: Legal moves MUST be exactly these:

  | From | To |
  |---|---|
  | intake | needs-info, rejected, spec |
  | needs-info | intake, rejected |
  | spec | build |
  | build | gate, needs-human |
  | gate | review, build, needs-human |
  | review | approve, build, needs-human |
  | approve | merging, needs-human |
  | merging | needs-human |
  | needs-human | build, rejected |
  | any non-terminal stage | merged, only when the job's PR is merged on the forge |

- **FR-004**: Each move MUST require its justifying evidence:
  - intake → spec / needs-info / rejected: the intake file's `DECISION` is
    ACCEPT / NEEDS-INFO / REJECT. For spec, routing must also be recorded,
    and the workspace is put at a freshly fetched remote base (004).
  - needs-info → intake: a free concurrency slot. The old intake file is kept
    as `intake-<k>.md`, the issue snapshot is refreshed, and the workspace is
    put at a freshly fetched remote base (004).
  - spec → build: the spec file exists. Round 1 starts.
  - build → gate: the build report's first line is
    `STATUS: READY (round <current>)`; the workspace is on the job branch and
    has no uncommitted changes; the branch has at least one commit on top of
    the remote base. The Ledger then publishes the branch (FR-014), and
    requires that the local HEAD equals the pushed remote branch and that at
    most one open PR comes from the branch; its number and URL are recorded.
  - build → needs-human: the first line is `STATUS: BLOCKED (round <current>)`.
    The Ledger writes an escalation whose reason is the report's
    `## Blocked` section.
  - gate → review / build / needs-human: the round's gate record exists and
    names the workspace's HEAD commit. Review needs PASS and sets every routed
    review to `pending`. Build or needs-human needs FAIL, and which one depends
    on whether this is the last round (FR-005).
  - review → approve: every routed reviewer's file exists with a valid verdict,
    and none says CHANGES. review → build / needs-human: at least one says
    CHANGES, and which one depends on the last-round rule.
  - approve → merging / needs-human: the decision file's first line is exactly
    `APPROVE` / `ESCALATE`.
  - needs-human → build: the newest feedback file is newer than the decision
    file. After the save, the Ledger keeps the decision file as
    `decision-<k>.md`, `<k>` being the newest feedback number, so the job
    folder has no `decision.md`; a failed rename is one warning line and
    never undoes the saved move. A refused move leaves `decision.md` as it
    was.
  - needs-info or needs-human → rejected: a rejection file exists.
  - → merged: the PR is merged on the forge.
- **FR-005**: The last-round rule: a job is in its last round when
  `round >= round_limit`. In the last round, a failure must go to
  `needs-human`. Otherwise it must go to `build`, which starts the next round.
- **FR-006**: Starting a round MUST increment the round number, create the
  round folder, and clear the gate and review fields.
- **FR-007**: When the Ledger escalates on its own (blocked builder, last-round
  failure, merge failure), it MUST write a decision file whose first line is
  `ESCALATE`, followed by a `## Why` section.
- **FR-008**: Entering a terminal or waiting stage MUST set the record's end
  time. Entering any other stage MUST clear it.
- **FR-009**: The review operation MUST accept review text as data (not as a
  command-line argument). It MUST save the text only when the job is in
  `review`, the reviewer is routed and the first line is exactly
  `VERDICT: PASS` or `VERDICT: CHANGES`. On success it prints
  `<absolute path>: VERDICT: <verdict>`.
- **FR-010**: The record-routing operation MUST work only while the job is in
  `intake` and intake ACCEPTed.
- **FR-011**: Sync MUST refresh: intake fields from the intake file's header;
  the current round's gate verdict; review verdicts (`PASS`, `CHANGES`,
  `pending` or `invalid`) for stages from review onward; cost (008); metrics
  (008, 009). A failure to get run records or metrics MUST never block a
  move.
- **FR-012**: Every successful command MUST print one line that the
  orchestrator can relay, for example `<id>: <stage> (round <n>)`. Sync prints
  the stage, round, gate verdict and every routed reviewer's state
  (`code:PASS ux:pending …`), so the orchestrator can spot a finished reviewer
  that saved no review.
- **FR-013**: The forge side effects of a move (comments, labels, PR state,
  publishing the branch) and creating and removing workspaces happen inside
  the move, as 003 and 004 specify. A move that refuses before publishing has
  made no side effect.
- **FR-014**: Publishing, in the build → gate move, MUST: push the job branch
  to the remote (only that branch); when the branch has no open PR, open a
  **draft** PR to the base titled with the spec's `# ` heading, with a body of
  `Closes #<issue>`, a blank line and the build report's `## Summary` (a
  missing heading or Summary is a refusal); and replace `#PRNUM` with the PR
  number in every `## #PRNUM:` changelog heading that the branch adds
  relative to the remote base, in one commit
  (`Set the PR number in the changelog entry`) that it pushes. It keeps the
  changelog's line endings. No agent pushes or opens a PR (010 FR-009).
- **FR-015**: The job record MUST hold a `next` object, kept by the
  next-action operation (025): the names of the agents it is waiting on
  (`running`), the agents this session can address (`live`), the one-time
  resumes used in the current stage visit (`resumed`), and why the current
  round began (`cause`: `spec`, `gate`, `review`, `feedback-<k>`, or empty).
  Starting a round MUST set `cause`; every move MUST clear `resumed`. A job
  without the object reads as empty.
- **FR-016**: The Ledger MUST keep a per-job event log, `events.jsonl` in the
  job folder, and be its only writer. Each event is one line: a JSON object
  (UTF-8, ended by LF). The Ledger only ever appends to the file, under the
  job's lock, and never rewrites, truncates or deletes it; when the file
  doesn't end with a newline, the append writes one first. Every event has
  `time` (ISO 8601 UTC, to the second), `kind`, `job` (the id) and `round`
  (the record's round, or null when it is not an integer of 1 or more), then
  the keys of its kind:
  - `created` (`issue`): appended once by create, after the record is saved;
    a refused or rolled-back create appends nothing.
  - `move` (`from`, `to`, `cause`): appended once for every saved move, after
    the save and before the forge writes. `cause` is `move` (the move command
    and the next-action operation's moves), `queue` (the queue's move to
    merged), `feedback` or `reject` (the operator commands) or `merge` (every
    move the merge command makes). `round` is the round after the move. A move
    out of `gate` adds `gate` (the first word of the round's gate record's
    `GATE:` header, or null); a move to `needs-info` or `needs-human` adds
    `reason` (the `## Why` text the Ledger wrote to the decision file in this
    move, else null); a move to `merged` adds `pr` (the record's PR number, or
    null).
  - `refused` (`operation`, `from`, `to`, `reason`): appended once for a
    refused move, queue move, feedback, reject or merge. `operation` uses the
    `cause` vocabulary, `from` is the record's stage (null when unreadable),
    `to` the requested stage (null for a merge refused before it picked one),
    and `reason` the one-line refusal as printed. Refusals of the other
    operations, and unknown jobs, append nothing.
  - `snapshot` (no keys beyond the common ones): appended once by the
    snapshot command (FR-017), after it rewrites `issue.md`; an unchanged
    snapshot or a refused snapshot command appends nothing.
  A `created`, `move` or `snapshot` event that can't be appended never fails
  the create, move or snapshot command: the command still succeeds and prints
  one warning line naming `events.jsonl`. A `refused` event that can't be
  appended adds no output.
  The Ledger's reader of the log skips a line that isn't a UTF-8 JSON object,
  with one warning naming the file and the line number, and skips empty lines
  silently; a missing log reads as empty. Moves never read the log.
- **FR-017**: The snapshot command,
  `python3 -B factory/bin/factory_ledger.py snapshot <job>` (a job id or an
  issue number), MUST refresh the issue snapshot (`issue.md`, 003 FR-007) of a
  job in `merged` or `rejected` only. It refuses a job in any other stage
  before any forge call, and an unknown job, with one stderr line and exit 1.
  For a terminal job it reads the record's issue, the operator and the issue's
  comments from the forge (a forge error is a refusal, exit 1), and builds the
  new text with the same snapshot builder as create, so the same quoting and
  comment rules apply; it doesn't check the issue's state, labels or
  pull-request flag. Under the job's lock it compares the text with the
  current `issue.md`, byte for byte as UTF-8: when they are the same it writes
  nothing and prints `<id>: snapshot unchanged`; otherwise (a missing
  `issue.md` included) it writes `issue.md` (UTF-8, LF), appends one
  `snapshot` event (FR-016) and prints `<id>: snapshot refreshed`. It never
  changes the job record, writes no other job file, makes no forge write and
  runs no git command. A refusal writes nothing.

### Key Entities

- **Job record**: id, issue number, title, issue URL, PR number and URL,
  branch, workspace path, stage, round, round limit, intake summary (decision,
  risk, surfaces, rescoped), routed agents (reviewer → tier and host model), current gate
  verdict, review verdicts, cost in USD, metrics, metrics error, start time,
  end time, the next-action state (FR-015), and, while agents run, the
  running-agents snapshot `running_agents` (008 US6).
- **Job folder files**: issue snapshot, intake file (and earlier
  `intake-<k>.md` files), spec, build report, `round-<N>/` (gate record, gate
  log, reviews, merge-gate record), decision (and earlier `decision-<k>.md`
  files), `feedback-<k>.md`, rejection,
  agent-run log, event log (`events.jsonl`, FR-016).
- **Agent file header**: `KEY: value` lines at the top of a file, up to the
  first blank line. Keys are matched case-insensitively.

## Success Criteria *(mandatory)*

- **SC-001**: Every row of the legal-move table, and every refusal in FR-004,
  is covered by an automated test.
- **SC-002**: Killing the orchestrator at any point leaves every job record
  valid and resumable.

## Assumptions

- The record's on-disk encoding is the implementation's choice. JSON fits,
  because the dashboard reads it over static HTTP.
