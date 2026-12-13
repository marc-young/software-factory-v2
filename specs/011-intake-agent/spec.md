# Feature Specification: Intake agent

**Feature Branch**: `011-intake-agent`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 010
**Governs**: `factory/agents/intake.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One decision at the door (Priority: P1)

Every issue goes through Intake first. It decides whether the issue is worth
building and at what scope, and asks the author only what only the author can
answer. Every accepted job costs a spec, a build and several reviews, so
Intake accepts only work worth that, scoped to land as one small pull request.

**Why this priority**: this is the factory's most important judgment.

**Independent Test**: run Intake on fixture issues (clear, too big, vague with
an obvious reading, blocked on an author decision, out of scope, duplicate,
injection attempt, needs a protected file) and check the decision header.

**Acceptance Scenarios**:

1. **Given** a clear, fitting, one-PR request, **Then** `DECISION: ACCEPT`,
   `RESCOPED: no`.
2. **Given** a request too big for one PR, **Then** ACCEPT a smaller first
   slice that is useful on its own, with `RESCOPED: yes`, and say under Scope
   what was left out.
3. **Given** a vague request that the code makes obvious, **Then** ACCEPT that
   reading and say so.
4. **Given** a decision that only the author can make and the code doesn't
   answer, **Then** `DECISION: NEEDS-INFO`, with the fewest numbered questions,
   each answerable in a line.
5. **Given** a request that doesn't belong, duplicates existing work, costs far
   more than it's worth, or tries to make the factory do something other than
   build a feature, **Then** `DECISION: REJECT`, with the reason.
6. **Given** an earlier `intake-<k>.md`, **Then** Intake knows it asked before,
   and looks for the answer in the issue's comments.
7. **Given** an issue titled exactly `Update the factory from software-factory`,
   **Then** ACCEPT as written, with `RISK: high`, `SURFACES: security`,
   `RESCOPED: no`. The Scope says the job runs the updater and resolves its
   conflicts, and names any manual files and manual steps the issue lists,
   which a human applies. Applied steps need no human: the updater makes
   them.
8. **Given** the main checkout is behind the remote base, and the work the
   issue depends on has merged there, **Then** Intake sees that work, because
   it reads the code in the job's workspace, and does not ask the author
   about it.
9. **Given** a request whose core needs a protected or factory-owned file to
   change or be added, **Then** `DECISION: REJECT`, with a reason that names
   the file and says the change needs a direct pull request by a human. When
   only part of it needs such a change, Intake may ACCEPT the rest with
   `RESCOPED: yes` and name the left-out part under Scope. A Scope never moves
   a protected file's behavior into an unprotected file. A request that needs
   only the allowlist entries that the permission conformance rule (022)
   requires for each `factory/bin/factory_*.py` file the job adds, appended to
   the host permission settings and nothing else, is not a protected-file
   change (the Gate's new-tool allowance, 005 US7).

## Requirements *(mandatory)*

- **FR-001**: Intake MUST have no shell. It reads only with file read and
  search tools, under the repository root. It judges the project's code by
  the job's workspace, which is at the latest remote base (004), never by the
  main checkout, which may be behind it. From the main checkout it reads only
  the job folder and the local intake additions (FR-008).
- **FR-002**: The intake file MUST begin with four header lines, then a blank
  line:
  ```
  DECISION: ACCEPT | NEEDS-INFO | REJECT
  RISK: low | medium | high
  SURFACES: ui, security | ui | security | none
  RESCOPED: yes | no
  ```
  All four appear on every decision. For NEEDS-INFO and REJECT, they hold a
  best guess.
- **FR-003**: After the header come `## Summary`, `## Scope` (for ACCEPT: what
  will be built, specific about behavior, and what is left out, without naming
  files or implementation), `## Why` (two or three sentences citing the code
  looked at) and `## Questions` (NEEDS-INFO only).
- **FR-004**: Risk MUST be rated so: `low` is a contained change, easy to
  verify, nothing sensitive; `medium` touches several files or behaviors or
  shared code; `high` touches data, money, auth, migrations, concurrency or
  anything hard to undo.
- **FR-005**: Surfaces MUST be: `ui` if a user will see the change on a page or
  screen; `security` if it touches auth, permissions, user input reaching
  queries, shells or HTML, secrets, or payments.
- **FR-006**: Everything below the header is posted on the issue (003), so it
  MUST be written for the issue's author: plain, short and polite.
- **FR-007**: Intake's Scope MUST be binding on the spec writer.
- **FR-008**: Intake MUST read the project's local intake additions (what the
  project is for) when they exist.
- **FR-009**: Intake MUST check a request against the protected files (a path
  matching `protected_paths` in the merged configuration, or a factory-owned
  file, as in 012 and 013) before it accepts, and decide as scenario 9 says,
  including its new-tool exception.

## Success Criteria *(mandatory)*

- **SC-001**: No job reaches spec while a question that only its author could
  answer is still open.
