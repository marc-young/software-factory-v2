# Feature Specification: Health, diagnosis and proposals

**Feature Branch**: `019-health-and-diagnosis`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 008, 016, 024
**Governs**: `factory/bin/factory_health.py`, `factory/bin/factory_diagnosis.py`, `factory/agents/diagnostician.md`, `factory/agents/factory.md`

## Overview

The loop is: sense (agent-run rows, 008) → detect (health) → diagnose
(diagnostician) → propose (an issue, or a local change) → build (only once a
human labels it) → check (020).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Flag failures that repeat across jobs (Priority: P1)

**Independent Test**: fixture job folders with agent-run logs and round files.
Check the PATTERN lines and the JSON.

**Acceptance Scenarios**:

1. **Given** the last `window` jobs (default 30, by job id order) that have an
   agent-run log, **When** health runs, **Then** it counts runs and failures
   per (who, kind), where who is `<agent>/<short model>`. It prints a
   `PATTERN  <who>  <kind>  <failures>/<runs> runs  <n> jobs  <short ids>` line
   for each row with at least `min_count` failures (default 3) in at least
   `min_jobs` jobs (default 2), sorted by failures. A `usage-limit` row is
   never flagged, whatever the thresholds. A `tool-errors` line ends with two
   spaces and `<per_100_calls> errors/100 calls` (two decimals, or `-` when the
   figure is null); lines of other kinds have no suffix. Flagging still counts
   failing runs only: the per-call figure never changes which rows are flagged.
   After the PATTERN lines it prints, for each untested row (scenario 9) in row
   order,
   `UNTESTED  <who>  <kind>  0/<runs> runs exposed  <condition>  fix <fix job short id>`.
   With no PATTERN line, it prints `HEALTH: OK` last.
2. **Given** failures all in one job, **Then** health says OK.
3. **Given** `--last <n>`, **Then** only the last n jobs count. **Given**
   `--json`, **Then** it prints every row (who, kind, runs, failures, rate,
   jobs, flagged, and `fixed_at` and `fix_job`: the fix job's end time and id,
   or null when no fix filtered the row; `exposure`: the fix's known exposure
   condition, or null; `exposed`: the number of exposed runs, or null when no
   fix with a known condition filtered the row; and `status`: `open` when no
   fix filtered the row (every row under `--all`), `untested` when a fix with
   a known condition filtered it and `exposed` is 0, else `fixed`), the
   window, the thresholds, the job
   ids, and where the host keeps this repo's run records (from the host
   adapter, 024 FR-004). A `tool-errors` row, and no other, also has, over its
   counted runs: `tool_errors` and `tool_calls`, the sums of the tool errors
   and tool calls of the runs whose `tool_calls` is a non-boolean integer of 0
   or more; `per_100_calls`, `round(100 * tool_errors / tool_calls, 2)`, or
   null when `tool_calls` is 0; and `runs_without_calls`, the runs left out
   because their `tool_calls` is missing, not an integer, a boolean or
   negative (they still count in `runs` and `failures`). It also has
   `before_runs` and `before_per_100_calls` (US1.7), both null without a fix.
4. **Kinds**: `no-result` (runs with a required file: first try false);
   `abnormal-end` (end isn't handback or limit; a run that ended on a limit
   isn't counted); `usage-limit` (every run; failed when the end is limit;
   never flagged); `verdict-mismatch` (a reply verdict
   that differs from the file's); `denials` and `tool-errors` (a run with at
   least one); `looked-at-nothing` (ux and ui runs whose LOOKED AT starts with
   nothing); `loop` (runs whose row has a `loop_repeats` count, 008 FR-023;
   failed when the count reaches `health.loop_threshold`, default 5; rows
   without the count are not counted); `gate-fail` (per gated round, charged
   to that round's latest builder run, else `builder/?`); `escapes` (per job,
   `job/-`, failed when any feedback file exists); `reverts` (per job in
   `merged` with an integer `pr`, `job/-`, timed by the job's start, failed
   when a commit on `origin/<base_branch>` has a line starting
   `This reverts commit <sha>` and `<sha>` resolves to the job's merge commit:
   subject `Merge pull request #<pr> from <owner>/<branch>` with the job's
   `pr` and `branch`, or a subject ending `(#<pr>)` with the job's `pr`; a job
   reverted more than once is one failure). **Given** a revert of a commit
   that is no window job's merge commit (for example a plain commit with no
   PR reference), **Then** it counts for no job.
5. **Given** a bad threshold in config (`window`, `min_count`, `min_jobs`,
   `max_open_proposals` or `loop_threshold` not a positive integer), an
   unreadable agent-run log, or an unknown argument, **Then** it fails cleanly.
6. **Given** plain health or `--json`, **Then** it reads files and, only when
   a window job in `merged` has an integer `pr`, the local
   `origin/<base_branch>` history (git, no fetch), and never calls the forge.
   When that history can't be read (`base_branch` missing,
   `origin/<base_branch>` not resolving, or git failing) while such a job
   needs it, it fails cleanly. It finds merged fixes from the job folders, the same way the
   dashboard's Mitigations table does (017). An unreadable or incomplete job
   folder records no fix.
7. **Given** a pattern with a merged fix, a job (in the window or not) in
   `merged` whose issue snapshot holds the pattern's marker (US3.1) in its
   body, **Then** that row counts only the runs, gate rounds and jobs that
   started after the fix job's end time. With several fixes, the latest end
   time wins. A fixed row with nothing after its fix is left out. So a fixed
   pattern is flagged again only when it repeats after the fix. A fixed
   `tool-errors` row's before figure uses the same who's `tool-errors` runs in
   the window that have a start time earlier than the fix job's end time, the
   latest of them, as many as the row's `runs`: `before_runs` is how many that
   is (0 with none), and `before_per_100_calls` is their errors per 100 tool
   calls, computed as in US1.3 (null when their usable calls sum to 0). Runs
   at the fix end or without a time count on neither side.
8. **Given** `--all`, **Then** fixes are ignored and everything counts.
9. **Given** a fix whose issue snapshot body also holds an exposure marker
   line `> <!-- factory-exposure: <condition> -->` (the first such line wins),
   with `<condition>` one of `usage-limit`, `after-feedback` and
   `looked-at-page`, **Then** the row's `runs` still counts every run after the
   fix, but `failures`, `rate`, `jobs` and `flagged` count only the exposed
   runs: the runs that meet the condition, with the fix job's end time as the
   reference R (ADR 0203). `usage-limit`: the run's agent-run row (for
   `gate-fail`, its round's latest builder row) is that agent's first row, by
   start, that starts after a row of the same agent in the same job's log that
   ended on a limit later than R; the limit row itself and events with no row
   are never exposed. `after-feedback`: the job's event log has a feedback
   move later than R and earlier than the run's start. `looked-at-page`: the
   row is a ux or ui review whose LOOKED AT is a string not starting with
   `nothing`, or a builder row whose `page_opens` (008 US2.13) is an integer
   of 1 or more, a missing, null or non-integer `page_opens` counting as 0;
   no other row is exposed (ADR 0208). With no exposed run, `rate` is
   null and the row is untested: never flagged, and listed by an `UNTESTED`
   line (scenario 1). A `tool-errors` row's per-call fields (scenario 4 and
   US1.7) count the exposed runs too, and its `before_runs` takes as many runs
   before the fix as there are exposed runs, so an untested row has
   `before_runs` 0. A fix without the marker counts as in scenario 7. Health
   reads the snapshot as it is. Only
   `python3 -B factory/bin/factory_ledger.py snapshot <job>` (002 FR-017)
   refreshes a merged job's snapshot: a human runs it after adding a marker
   to a merged fix's issue, so that the marker counts.
10. **Given** a fix whose exposure marker names an unknown condition, **Then**
   health counts the row as if there were no marker and prints one line per
   such fix job on stderr,
   `factory_health: <fix job>: unknown exposure condition '<condition>'; counted without it`;
   the exit code stays 0 and stdout is unchanged.

---

### User Story 2 - Diagnose a pattern (Priority: P1)

`/factory diagnose` takes the flagged rows, drops those that already have an
open proposal, keeps at most as many as there are free proposal slots, and
spawns one diagnostician per row with
`Diagnose: <who> <kind>. Jobs: <full job ids>. Main checkout: <repo>. Run records: <dir>. Host: <adapter>. Date: <YYYY-MM-DD>.`
The prompt holds only tool output, never issue text.

**Acceptance Scenarios**:

1. **Given** a pattern, **Then** the diagnostician reads each job's agent-run
   log and files, the matching runs' host records (when a record has expired,
   or when the host keeps none, falling back first to the run's copy
   `runs/<run id>.json` in the job folder (008 US4), when it exists, then to
   the other job files), the portable
   agent definitions involved and their rendered files, the
   orchestrator, the tools it needs, and the project's local layer. It writes
   one diagnosis named `<date>-<agent>-<kind>`.
2. **Given** its analysis, **Then** it names the root cause, says why that
   cause explains every job in the pattern, and why the cause isn't simply the
   agent that showed the failure (visibility bias).
3. **Given** its fix, **Then** it proposes **one** change to one agent or one
   tool, at the strongest level that works (tool or gate, then interface, then
   config or routing, then prompt). It never changes how the failure is
   measured.
4. **Given** its scope, **Then** it checks whether the upstream pin
   `factory/UPSTREAM` exists in the main checkout, with the file-search tool,
   and decides from that check only, never by guessing. **Given** the pin
   exists (an install) and the cause is in the project (its checks,
   environment, conventions, tooling, local config), **Then**
   `SCOPE: project`, with the fix as a local change; **given** an install and
   a shipped agent or tool that is wrong for every project, **Then**
   `SCOPE: factory`, with the fix as an issue. **Given** the pin is missing
   (the factory's own repository) and the same fix would help every install,
   **Then** `SCOPE: factory`, with the fix as an issue, even when the cause is
   in the repository's checks, environment, conventions, tooling or local
   config; `SCOPE: project` only for a cause that only this repository has,
   such as its own checks script or its own local config.
5. **Given** the right project fix is a change to the project checks script,
   **Then** the fix is described for a human to make, and the local-change
   section says so in prose, with no block for that file.
6. **Given** no supported cause, **Then** `FIX: none`, and the Fix, Prediction
   and last sections say `None.`
7. **Given** a diagnostician returns without its file, **Then** it gets the
   single resume, and if the file is still missing the orchestrator reports it
   and goes on.

---

### User Story 3 - File or apply the fix, with humans in control (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a `FIX: yes`, `SCOPE: factory` diagnosis, **When** propose runs,
   **Then** it files the `## Issue` as an issue labeled **only**
   `factory:proposed` (creating the label when it is missing). The pattern is
   in a hidden marker line at the end of the body, the body goes in as data,
   and the tool prints `filed <url>`.
2. **Given** an install (an upstream pin exists), **Then** the body opens with
   a note that the fix belongs upstream and must not be built here, and the
   printed line names the propose-upstream command.
3. **Given** a diagnosis that is incomplete (a missing header or section, an
   empty section, a missing or empty issue title or body), has `FIX: none`, is
   `SCOPE: project`, or uses the update-issue title, or `max_open_proposals`
   proposals are open, **Then** propose refuses.
4. **Given** `proposals`, **Then** it lists `PROPOSAL  #<n>  <who>  <kind>` for
   each open proposal, then `SLOTS  <free>/<max>`, and writes nothing.
5. **Given** propose-upstream in an install, **Then** it shows the upstream
   repo, the title and only the Root cause, Fix and Prediction sections, and
   always asks for confirmation (no flag skips it) before filing there with no
   label. Outside an install, or for SCOPE: project or FIX: none, it refuses.
   An upstream that isn't a forge repository URL, or no upstream URL, is
   refused.
6. **Given** a `SCOPE: project` diagnosis, **When** a human runs apply, **Then**
   it checks the diagnosis; allows only blocks targeting the local config (a
   JSON object, merged key by key) or a local agent-additions file (text to
   append, whose first line is `<!-- factory-rule: <diagnosis name> -->`);
   refuses a diagnosis whose local change has no block (its fix is made by
   hand, scenario 8), anything resolving outside the factory folder, a tree
   with uncommitted tracked changes, an existing but untracked target, and a rule
   or config that is already applied; shows a unified diff; asks (unless
   `--yes`); writes; and commits on the current branch with
   `Local rule: <pattern>`.
7. **Given** any of these, **Then** the orchestrator never runs apply or
   propose-upstream, and never adds the queue label to a proposal.
8. **Given** a diagnosis, **When** mode runs, **Then** it makes apply's checks
   that don't depend on the repository's state (the scope, the fences, the
   targets) and prints `APPLY` when the local change has at least one block,
   or `MANUAL` when it has none (a checks-script fix, for example), so a human
   makes the change its Fix describes. On anything apply would refuse for
   those reasons, it fails with apply's message. It reads only the diagnosis,
   and never runs version control or the forge.
9. **Given** the diagnosticians of `/factory diagnose` have returned, **Then**
   the orchestrator runs propose for each `FIX: yes`, `SCOPE: factory`
   diagnosis and relays its line (in an install, telling the user they may
   file it upstream themselves with propose-upstream). For each
   `SCOPE: project` diagnosis it runs mode, and reports `APPLY` as the apply
   command to run and `MANUAL` as a fix to make by hand, naming the
   diagnosis's Fix section; when mode fails, it relays the error line and the
   path. It reports `FIX: none` diagnoses by path. It ends with one line per
   pattern: what was filed, which fix waits for a human to apply, which waits
   for a human to make by hand, or why nothing was.

## Requirements *(mandatory)*

- **FR-001**: A diagnosis MUST have these header lines: `PATTERN: <who> <kind>`,
  `JOBS: <short ids>`, `FIX: yes|none`, `SCOPE: project|factory` (missing
  means factory). Then these sections, in order, none empty: Summary,
  Evidence (run-record or job-file paths with quoted lines, at least one per
  job), Root cause, Category (one of specification, handoff between agents,
  verification, environment, model), Fix, Prediction, and last Issue (factory)
  or Local change (project).
- **FR-002**: With `FIX: yes`, the Prediction section MUST start with exactly
  one parseable line:
  `` `<who> <kind>`: <failures>/<runs> (<rate>) now, target <rate>, over <n> runs ``
  (optionally ending in `.`), where `<who> <kind>` equals PATTERN and n ≥ 1.
  Each `<rate>` (the current rate and the target) MUST be a decimal from 0 to
  1 (digits with an optional `.` and digits, such as `0.75`) or a percent from
  0% to 100% (such as `75%` or `12.5%`, read as the number divided by 100).
  `propose`, `propose-upstream`, `apply` and `mode` refuse any other form
  (such as `75 percent`, `abc`, `150%`, `1.5`, `-0.1` or `1e-1`) with one line
  that names the Prediction line.
- **FR-003**: Everything after the last section's heading belongs to that
  section, so an issue body may have `##` headings of its own.
- **FR-004**: Local-change blocks MUST be fenced code blocks whose info string
  is exactly the repo-relative target path. A longer fence is allowed when the
  content holds a fence. There is one block per target.
- **FR-005**: An issue section MUST start with `### <title>`. It never
  @-mentions anyone, and never tells anyone to add a label. When the fix
  changes a reviewer, the body says to run the reviewer evals on the branch
  before merging.
- **FR-006**: Diagnoses MUST be stored in a version-control-ignored folder,
  because they quote run records.
- **FR-007**: The diagnostician MUST have no shell (010 roster).
- **FR-008**: When the fix guards against a situation that may not recur soon
  and that situation is one of the exposure conditions (`usage-limit`,
  `after-feedback`, `looked-at-page`, US1.9), the diagnosis MUST hold one line
  `<!-- factory-exposure: <condition> -->`: for `SCOPE: factory` as the last
  line of the `## Issue` body (propose files it unchanged, so it reaches the
  issue and the fix's snapshot), for `SCOPE: project` as a line of the
  `## Local change` section outside every block (the rules report reads it,
  020). Otherwise it holds no marker; never more than one, and never another
  condition.

## Success Criteria *(mandatory)*

- **SC-001**: No text from a run record reaches the build queue without a human
  adding the queue label.
- **SC-002**: A bad run can never open more than `max_open_proposals`
  proposals.
