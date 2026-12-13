# Feature Specification: Dashboard

**Feature Branch**: `017-dashboard`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002, 008, 009, 018
**Governs**: `factory/dashboard.html`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See every job on a board (Priority: P1)

The user serves the factory folder with any static file server and opens the
dashboard page. It polls the job folders every 2 seconds and shows each job as
a card in its stage's column. It needs no build step and no backend.

**Independent Test**: serve the page from a temp folder with fixture jobs in
every stage, and check the columns and cards.

**Acceptance Scenarios**:

1. **Given** jobs, **Then** the columns are: Intake (intake, needs-info), Spec,
   Build (build, gate), Review, Approve (approve, merging), Needs human, Done
   (merged, rejected). Each column header says who works there and how many
   cards it holds. Newest cards come first.
2. **Given** a card, **Then** it shows the job number and slug, a pulse when
   running, a flag (`your call` for needs-human, `asked author`, `rejected`),
   the title, links to the issue and PR, one row per round (gate chip, then a
   chip per routed reviewer once the gate passed, colored by verdict, pending,
   waiting or invalid), the project and Factory metric chips, the risk, the
   cost, the wall clock (the elapsed time, ticking while the job is open) and
   the machine time (008 FR-011, as `H:MM:SS`, or `-` before the job's first
   sync or next-action save that sets it). A needs-human card says how to
   approve (merge the PR) or give feedback.
3. **Given** a job with an unknown stage, **Then** a banner names it, and the
   other jobs still show.
4. **Given** jobs with issue URLs on the forge, **Then** the header shows the
   repository, as a link.
5. **Given** the footer, **Then** it shows the commands, how many jobs are
   running, and the total API-equivalent cost.
6. **Given** a job in a running stage whose record has a running-agents
   snapshot (008 US6), **Then** its card shows one item per valid entry: the
   agent, `round <n>`, the elapsed time since the run's start as `H:MM:SS`
   (ticking), `<k> tool calls`, `last tool call <HH:MM:SS> UTC` or `no tool
   call yet`, and `snapshot <duration> old` (ticking). An item is stuck, and
   shows a text label, not only a colour, when now − start passes
   `stuck_after.elapsed_seconds` (`stuck: running over <H:MM:SS>`) or the
   snapshot time − the last tool call (or the start, with none) passes
   `stuck_after.idle_seconds` (`stuck: no tool call for over <H:MM:SS>`). An
   entry or threshold that does not parse is skipped or checks nothing. A job
   without a snapshot, or in a waiting or terminal stage, shows no item. The
   data comes from the `job.json` the page already reads; every string goes
   through the escaper.

---

### User Story 2 - Read everything a job wrote (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a click on a card (or Enter or Space on a focused card), **Then**
   a drawer opens with the job's id, stage, round, cost and time, and a list of
   every file the job wrote, grouped as Job and Round N. Job files come in
   pipeline order (issue, intake, spec, build, decision, rejection; then
   earlier intake, feedback and decision files, such as `decision-<k>.md`).
   Round files go: gate, code, security,
   ux, ui, merge gate.
2. **Given** each file, **Then** its first line decides a tone mark: good
   (PASS, APPROVE, READY, ACCEPT), warning (CHANGES, NEEDS-INFO) or stop
   (ESCALATE, REJECTED, BLOCKED, FAIL, REJECT).
3. **Given** an open file, **Then** it renders as markdown, with its
   `## Summary` shown first as its own section.
4. **Given** a job with metrics or a metrics error, **Then** a Metrics entry
   comes after the Job files. It shows each group's metrics and breakdown, and
   the error in its stop tone.
5. **Given** Escape or a click on the backdrop, **Then** the drawer closes.

---

### User Story 3 - Limits, totals and trends (Priority: P2)

**Acceptance Scenarios**:

1. **Given** a limits snapshot (018), **Then** a panel shows the 5-hour and
   weekly usage as bars, when each resets and in how long, whether the factory
   is blocked (a window at 100% that hasn't reset) and until when, and how old
   the snapshot is. A window whose reset has passed is marked out of date.
   Without a snapshot, a note says how to turn on the host adapter's limits
   recorder, or that the host reports no limits (024 H9).
2. **Given** metrics, **Then** a totals strip shows one line per group, across
   all jobs: summed counts, ratios summed part by part with percentages, and
   the top 3 breakdown keys. The Factory group's `flaky passes` (008) shows
   like any count, and its `flaky <test>` keys like any breakdown key.
3. **Given** the Trends view (a separate URL fragment), **Then** it shows one
   table per metric group, with one row per week (Monday 00:00 UTC) of
   finished jobs, newest first: jobs, each metric, total and average cost. A
   Mitigations table follows: merged jobs whose issue was a health proposal
   (019), with the week, the pattern, the job and its links.
4. **Given** a host adapter without run records (024 H8), **Then** the board
   says once that measurement is off, and cost shows `n/a`.

## Requirements *(mandatory)*

- **FR-001**: The dashboard MUST be a single self-contained page that reads
  only files under the folder it is served from: the job folders (through the
  server's directory listings) and the limits snapshot.
- **FR-002**: It MUST escape every string from job files before showing it.
- **FR-003**: It MUST never show an error for a missing or bad limits file:
  it shows a note instead.
- **FR-004**: A metric key keeps the kind (count or ratio) it first appeared
  with. Values of another kind are skipped in totals.
- **FR-005**: The pattern kinds it knows MUST match the health tool's kinds.
  A test keeps the two lists in step.
- **FR-006**: The layout MUST work at phone width. The board drops to fewer
  columns, and the drawer stacks its file list above the document.
- **FR-007**: It MUST re-render only when content changes, and it caches the
  verdicts of finished rounds.

## Success Criteria *(mandatory)*

- **SC-001**: A user can tell what waits on them, and why, within 10 seconds
  of opening the page.

## Assumptions

- Example jobs ship with the source (not with installs), so the page can be
  shown without running the factory.
