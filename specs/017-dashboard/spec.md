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
every stage, and check the columns and cards. The Done fixtures end in two
years, two months, a week that crosses a month boundary, two weeks and two
days of one week, with rejected jobs among them: fixture `023` ends in 2025,
and fixture `024` has no parsable `ended_at`, so it goes in `No end date`.

**Acceptance Scenarios**:

1. **Given** jobs, **Then** the columns are: Intake (intake, needs-info), Spec,
   Build (build, gate), Review, Approve (approve, merging), Needs human, Done
   (merged, rejected). Each column header says who works there and how many
   cards it holds. Newest cards come first. The Done column groups its cards
   in nested, collapsible groups by the UTC date of `ended_at`: year (`2026`),
   month (`December 2026`), week (`Week of 30 Nov`, the Monday 00:00 UTC; a
   week that crosses a month boundary is one group under each month, holding
   only that month's days) and day (`Sat 12 Dec`). Groups come newest first at
   every level, and the cards in a day keep the board order. Done cards whose
   `ended_at` does not parse go in one last group, `No end date`, after the
   oldest year. Each group header gives its name and card count (`1 job`,
   `<n> jobs`), plus `, <k> rejected` when it holds rejected jobs. With no
   stored state, only the groups that hold the newest Done day are open. The
   browser remembers each group's open state (local storage key
   `factory-dashboard-done-groups`); a redraw keeps every group's state, the
   focused group header and the scroll position, and only a new group gets its
   default. `Expand all` and `Collapse all` at the top of the column open or
   close every Done group. The column's count still counts every Done card,
   and with no Done cards the column shows `No jobs`, with no buttons.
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

### User Story 3 - Limits and trends (Priority: P2)

**Independent Test**: serve the page with the fixture jobs and open
`#trends`. Fixture `022` ends at the same moment as `016`, on the same UTC
day, and carries a second health fix: it covers the job-number tie-break and
two fixes on one day, beside `016`'s two fixes after one column. The finished
fixtures end in three weeks (2026-11-09, 2026-11-23 and 2026-11-30) with an
empty week (2026-11-16) between them, and `015`'s Factory `recovered` is
`[0, 0]`, so the Weekly section shows gap weeks, dashed segments and a weekly
ratio with a whole of 0. Fixture `023` (2025) is the timeline's oldest
column; it has no cost and no metrics, so the three weeks above still hold
every finished job with a metric group. Serving only unfinished jobs shows the
note and no timeline or Weekly section.

**Acceptance Scenarios**:

1. **Given** a limits snapshot (018), **Then** a panel shows the 5-hour and
   weekly usage as bars, when each resets and in how long, whether the factory
   is blocked (a window at 100% that hasn't reset) and until when, and how old
   the snapshot is. A window whose reset has passed is marked out of date.
   Without a snapshot, a note says how to turn on the host adapter's limits
   recorder, or that the host reports no limits (024 H9).
2. **Given** the Trends view (a separate URL fragment), **Then** it shows a
   job-by-job timeline at the top, drawn as inline SVG by the page's own
   script:
   - **Order.** One column per finished job (a terminal stage and a parsable
     `ended_at`), oldest on the left, by `ended_at` and then job number, at
     equal widths that fill the card down to a minimum width, below which the
     card scrolls sideways (at phone width too). Columns are grouped by the
     UTC day of `ended_at`: the day sits over its jobs, a hairline between
     days, and a row gives each job's number.
   - **Last N switch.** A labelled group of buttons `10`, `30` (chosen on
     load, not remembered), `100` and `All`, with `aria-pressed` on the chosen
     one, shows the last N jobs. Changing it redraws only the timeline from the
     content already loaded. The page's `trend-timeline` settings block holds
     the choices, the default, the median window (5 jobs) and each health
     kind's Factory row.
   - **Cost chart.** A USD axis from 0. A merged job's column is in the series
     colour and a rejected job's in a neutral gray; a job whose cost is not a
     number has no column, and its tooltip says `n/a`. A line joins one point
     per job: the median of the numeric costs among that job and the 4 before
     it, over all finished jobs, so a point doesn't change with N; a job with
     no numeric cost in its window has no point and breaks the line. The
     latest point's value is labelled at the line's end.
   - **Heat strips.** One per metric group (project groups first, Factory
     last), one row per key and one cell per job. A ratio shades by part ÷
     whole and shows `part/whole` when the part is above 0; a whole of 0 is an
     empty outline. A count shades by its share of the row's largest value
     over the shown jobs and shows the count when above 0. A missing value, or
     one of the other kind (FR-004), leaves the slot blank. One single-hue
     scale from the palette's own tokens serves every row, each labelled step
     at 4.5:1 or more against its label in both themes. A totals column sums
     each row over the shown jobs. A key whose every shown value is 0 gets no
     row: the strip ends with `All zero: <names>`.
   - **Fix rules.** Each Mitigations row is a fix, numbered `F1`, `F2`, … over
     all rows in timeline order (then body order), so a tag keeps its number
     whatever N is. A shown fix is a dashed rule just after its job's column,
     through the chart and every strip, drawn darker on the Factory row its
     kind names; its tag sits in a lane above the chart, moved sideways from
     overlapping tags with a leader line. A list under the chart gives each
     shown fix's tag, pattern, job, issue and PR links and merge date.
   - **Tooltips and legend.** Every cost column, median point, heat cell and
     fix tag is focusable and labelled, and one tooltip shows its text on hover
     and focus: the job number, title, issue, stage, date and value, or the
     fix's tag, pattern, job and merge date. A legend names `job cost`,
     `rejected job`, `median` and `fix rule`. The timeline redraws when its
     card's width changes, and with no finished job it isn't shown.

   Below it, a `Weekly` section draws the weekly figures as small inline-SVG
   charts (ADR 0190):
   - **Axis.** One axis of weeks (Monday 00:00 UTC) serves the whole section:
     every week from the oldest to the newest finished job that carries a
     metric group, oldest on the left, none skipped. A group's week holds the
     finished jobs that carry the group, as in its table; a week without one
     is a gap in all of that group's charts.
   - **Grids.** One grid per group with a finished job (project groups first,
     Factory last), under the group's name: `jobs finished` (stacked columns,
     merged in the series colour, rejected in the neutral gray), `total cost`
     and `average cost` (separate charts over the numeric costs; a week with
     jobs but no numeric cost keeps an unpainted, focusable `n/a` slot), then
     one chart per key in key order, counting only values of the key's kind
     (FR-004). A count is drawn as columns. A ratio is a line of summed part ÷
     summed whole on a 0–100% axis: a week with a whole of 0 or no value has
     no point; points in adjacent weeks are joined solid, points with only gap
     weeks between them dashed, and points with a week between them that has
     jobs but no point are not joined. No chart has a second y axis.
   - **Axis and figure.** Every y axis starts at 0 and labels its top value
     (the timeline's USD step rule for counts and costs). Each chart shows, as
     a large figure in its corner, its value in the group's newest week with
     jobs: the jobs count, the cost (or `n/a`), the count, `part/whole`, or
     `-` when that week has no value of the key's kind.
   - **Zero card.** A key whose every weekly value is 0 (a count of 0, a ratio
     with part 0) gets no chart; such keys are listed in one card at the end of
     the grid, `All zero: <names>`. A key with no value gets no chart.
   - **Fix rules.** Every fix keeps its `F<n>` tag, whatever N is. It is a
     dashed rule only in the Factory chart of the key that its kind names in
     `trend-timeline`, at its job's `ended_at` within that week's slot, with a
     focusable tag. A fix whose key has no chart isn't drawn.
   - **Tooltips, legend and layout.** Every column, `n/a` slot, line point and
     fix tag is focusable and labelled, and the shared tooltip shows `week
     <date> · <chart>: <value> · <n> jobs finished` (merged and rejected
     counts for the jobs chart), or the fix's tag, pattern, job and merge
     date. A legend names `merged`, `rejected` and `fix rule`. The charts sit
     four a row, two at tablet width and one at phone width, each drawn at its
     cell's width, so the section never scrolls sideways; it redraws when its
     width changes. With no group that has a finished job, it isn't shown.

   Below it, unchanged, come one table per metric group, with one row per week
   (Monday 00:00 UTC) of finished jobs, newest first: jobs, each metric, total
   and average cost (or `No finished jobs with metrics yet.`); then a
   Mitigations table: merged jobs whose issue was a health proposal (019),
   with the week, the pattern, the job and its links.
3. **Given** a host adapter without run records (024 H8), **Then** the board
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
- **FR-008**: The job record fields the page reads MUST be the `yes` rows of
  the Job record fields table below, and every field in that table MUST be one
  the Ledger writes. `tests.test_dashboard_fields` checks both, and checks that
  every field of the fixture records is in the table.

### Job record fields

The fields of `job.json` that the page's script reads (`yes`), and the fields
it does not read that a fixture record carries (`no`). A path is dotted keys;
`[]` stands for each item of a list of objects and `*` for a map keyed by data.
A path stops at a scalar, a list of scalars or `*`, and every parent of a
listed path is listed too. Defined by names the defining spec and its
requirement (`FR-nnn`), user story (`USn`) or `Key Entities` section.

| Field | Defined by | Read |
|---|---|---|
| `id` | 002 Key Entities | no |
| `issue` | 002 Key Entities | yes |
| `title` | 002 Key Entities | yes |
| `issue_url` | 002 Key Entities | yes |
| `stage` | 002 FR-002 | yes |
| `round` | 002 FR-006 | yes |
| `round_limit` | 002 FR-005 | no |
| `started_at` | 002 Key Entities | yes |
| `ended_at` | 002 FR-008 | yes |
| `pr` | 002 FR-014 | yes |
| `pr_url` | 002 FR-014 | yes |
| `next` | 002 FR-015 | no |
| `next.running` | 002 FR-015 | no |
| `next.live` | 002 FR-015 | no |
| `next.resumed` | 002 FR-015 | no |
| `next.cause` | 002 FR-015 | no |
| `intake` | 002 FR-011 | yes |
| `intake.risk` | 002 FR-011 | yes |
| `intake.decision` | 002 FR-011 | no |
| `intake.surfaces` | 002 FR-011 | no |
| `intake.rescoped` | 002 FR-011 | no |
| `routed` | 006 FR-004 | yes |
| `routed.*` | 006 FR-004 | yes |
| `gate` | 002 FR-011 | yes |
| `reviews` | 002 FR-011 | yes |
| `reviews.*` | 002 FR-011 | yes |
| `cost_usd` | 008 FR-002 | yes |
| `machine_seconds` | 008 FR-011 | yes |
| `metrics` | 009 FR-001 | yes |
| `metrics.groups` | 009 FR-001 | yes |
| `metrics.groups[].name` | 009 FR-001 | yes |
| `metrics.groups[].metrics` | 009 FR-001 | yes |
| `metrics.groups[].metrics.*` | 009 FR-001 | yes |
| `metrics.groups[].card` | 009 FR-001 | yes |
| `metrics.groups[].breakdown` | 009 FR-001 | yes |
| `metrics.groups[].breakdown.*` | 009 FR-001 | yes |
| `metrics_error` | 009 FR-002 | yes |
| `running_agents` | 008 US6 | yes |
| `running_agents.taken_at` | 008 FR-031 | yes |
| `running_agents.stuck_after` | 008 FR-031 | yes |
| `running_agents.stuck_after.elapsed_seconds` | 008 FR-030 | yes |
| `running_agents.stuck_after.idle_seconds` | 008 FR-030 | yes |
| `running_agents.runs` | 008 FR-031 | yes |
| `running_agents.runs[].name` | 008 FR-031 | no |
| `running_agents.runs[].agent` | 008 FR-031 | yes |
| `running_agents.runs[].round` | 008 FR-031 | yes |
| `running_agents.runs[].run` | 008 FR-031 | no |
| `running_agents.runs[].start` | 008 FR-031 | yes |
| `running_agents.runs[].tool_calls` | 008 FR-031 | yes |
| `running_agents.runs[].last_tool_call` | 008 FR-031 | yes |

The page reads no field of `agent-runs.json`. From the round files it reads
only the `GATE:` header of `round-<n>/checks.md` (005) and the first line of
`round-<n>/review-<name>.md` (014).

## Success Criteria *(mandatory)*

- **SC-001**: A user can tell what waits on them, and why, within 10 seconds
  of opening the page.

## Assumptions

- Example jobs ship with the source (not with installs), so the page can be
  shown without running the factory.
