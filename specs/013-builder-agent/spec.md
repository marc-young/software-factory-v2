# Feature Specification: Builder agent

**Feature Branch**: `013-builder-agent`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 010, 005
**Governs**: `factory/agents/builder.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Build the spec and open the draft PR (Priority: P1)

The builder implements the spec on the job branch, verifies every acceptance
criterion, commits, and writes the build report. It never pushes and never
opens a PR: the Ledger publishes the branch when the job moves to the gate
(002 FR-014). It is resumed for each later round, so it keeps its context
(on a host without H6, a new builder is told it is resuming, 025 US3.6).

**Independent Test**: run it on a small fixture spec in a temporary repository
with a fake forge, and check the branch, the PR call and the report.

**Acceptance Scenarios**:

1. **Given** round 1, **Then** the builder first checks that the workspace is
   on the branch from its prompt (a mismatch means a BLOCKED report), then runs
   the fresh-checkout setup that the agent guide gives.
2. **Given** it has made changes, **Then** it runs the main checkout's project
   checks in the workspace in fast mode (`FACTORY_CHECKS=fast`, 005 US4) and
   makes them pass, and then verifies each acceptance criterion with evidence
   (the command and its result, or what the page showed). `## Validation` says
   it ran the checks in fast mode and left the full suite to the Gate. A
   full-suite failure at the Gate comes back as the next round's work.
3. **Given** commits, **Then** they have short one-line messages, one per
   distinct piece of work; only explicit paths are staged; and the tree is
   clean at the end.
4. **Given** it finishes a round, **Then** it has pushed nothing and opened no
   PR. **Given** it adds a changelog entry before the PR exists, **Then** it
   heads it `## #PRNUM: <title>`; the Ledger numbers it.
5. **Given** a later round, **Then** it reads the round's failing gate record
   and log, or every `VERDICT: CHANGES` review, or the named feedback file
   (with `decision.md`, every `decision-<k>.md` and every round folder for
   history). It finds the optional files (the newest feedback file,
   `decision.md`, every `decision-<k>.md`, the round folders) with the
   file-search tool and reads those that exist. It addresses each
   finding. Feedback beats reviews and spec where they disagree.
6. **Given** the spec can't be met (it contradicts itself, it needs a human
   decision, the environment fails, or it would need a protected file),
   **Then** the report's first line is `STATUS: BLOCKED (round <N>)`, with a
   `## Blocked` section that says exactly why.
7. **Given** an update issue, **Then** the builder runs the updater once
   (skipped when the branch already has the update commit), fast-forwards the
   job branch onto the update branch and deletes that local branch without
   pushing it, resolves every conflict keeping the project's tailoring, never
   touches gate-protected or project-owned files beyond what conflicts need,
   leaves the updater's applied-step changes to the permission allowlist and
   the ignore file exactly as it wrote them, and pastes the updater's full
   output into the report, its `applied step` and `manual step` lines
   included.
8. **Given** a change that alters behavior a spec named by the agent guide
   describes, **Then** the builder updates that spec in the same branch and
   lists it under `## Changes`. If no spec is affected, `## Changes` says so.

---

### User Story 2 - Safe, minimal edits (Priority: P1)

**Acceptance Scenarios**:

1. **Given** any file change, **Then** it is made with the host's edit and
   write tools, never by a shell script, heredoc or in-place stream editor.
2. **Given** formatters or linters, **Then** only the repo's configured ones
   run, only on lines the builder changed. It never reformats a whole file and
   never runs a repo-wide auto-fix.
3. **Given** a criterion visible on a page, **Then** the builder starts the dev
   server on its port, looks at the page only through the factory's browser
   tool (014 US5) with the lens `builder` (session `<job id>-builder`), never
   calling a browser program itself, closes the session with the tool's
   `close` and stops only its own server by PID.
4. **Given** a check that fails, **Then** the builder fixes the cause. It never
   makes a check pass by silencing it: no inline suppression (such as a
   lint-disable comment, a type-ignore comment or a warning pragma) and no
   change to a linter's, analyzer's, type checker's or formatter's
   configuration that turns a rule off, lowers its severity or excludes files.
   When the cause can't be fixed within the spec's scope, the report is
   BLOCKED, naming the check and the finding under `## Blocked`. It never
   hands back a READY build it knows will fail the Gate.
5. **Given** an existing test (a test present at the base), **Then** the
   builder never deletes, skips, loosens or special-cases it to make it pass.
   It changes, removes or skips one only for one of two reasons: the spec
   changes the behavior the test checks (a behavior change that the user's
   feedback asks for counts as one the spec makes), or a refactor moves what
   the test calls. A new test needs no reason. A change to a helper, fixture
   or set-up counts only when it changes what an existing test checks, and
   then it counts for each such test.

## Requirements *(mandatory)*

- **FR-001**: The build report MUST be rewritten at the end of every round:
  ```
  STATUS: READY (round <N>)        or   STATUS: BLOCKED (round <N>)

  # Build: <spec title>
  ## Summary
  ## Changes
  ## Changed tests         (one line per existing test, or None.)
  ## Acceptance criteria   (1. [x] <criterion>: <evidence>)
  ## Validation
  ## Log                   (### Round <N> per round, earlier rounds kept)
  ## Blocked               (BLOCKED only)
  ```
  `<N>` is the round from the prompt. The Ledger refuses a report from another
  round. `## Changed tests` gives each existing test that was modified,
  removed or skipped one line: the test, what changed, and the spec
  requirement or reason (for a change that feedback asks for, the
  `feedback-<k>.md` file). It says `None.` when there are none. New tests need
  no line. It covers the whole branch against the base, not only the latest
  round.
- **FR-002**: The builder MUST make the simplest change that fully meets the
  spec, matching the surrounding code's idioms, naming, imports and comment
  density.
- **FR-003**: The builder MUST never modify, delete or add a protected or
  factory-owned file, with two exceptions: what an update issue's conflict
  resolution needs, and appending to the host permission settings exactly the
  allowlist entries that the permission conformance rule (022) requires for
  each `factory/bin/factory_*.py` file the job adds, and nothing else (the
  Gate's new-tool allowance, 005 US7).
- **FR-004**: The builder MUST never push, never open or mark ready a PR, and
  never merge (010 FR-009).
- **FR-005**: The builder's portable definition MUST declare the `finish`
  hook (024 FR-002), which runs the Gate's nudge (005 US3) before it finishes.
- **FR-006**: The builder MUST read the project's local builder additions when
  they exist.
- **FR-007**: The builder MUST check whether a file or folder that may be
  missing exists with the file-search tool, never from the shell.

## Success Criteria *(mandatory)*

- **SC-001**: In round 1, at least 80% of builds pass the Gate on the first try
  in a healthy project.
