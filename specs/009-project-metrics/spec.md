# Feature Specification: Project metrics hook

**Feature Branch**: `009-project-metrics`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002, 008
**Governs**: `factory/bin/factory_jobs.py`, `factory/bin/factory_runs.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A project reports its own numbers per job (Priority: P2)

A project may provide an optional metrics script. On every sync, the Ledger
runs it with the job folder and stores its validated output in the job record.
The dashboard shows the numbers without knowing what they mean.

**Independent Test**: provide fixture scripts that print valid output, invalid
output, time out or fail, and check `metrics` and `metrics_error`.

**Acceptance Scenarios**:

1. **Given** a script that prints
   `{"groups":[{"name":"Hooks","metrics":{"caught":7,"genuine":[5,6]},"card":["genuine"],"breakdown":{"S3776":3}}]}`,
   **When** the job syncs, **Then** `metrics` holds that group followed by the
   Factory group, and `metrics_error` is empty.
2. **Given** the script runs, **Then** its working directory is the main
   checkout, and its only argument is the absolute job folder.
3. **Given** no script, **Then** `metrics` holds only the Factory group (or
   nothing when there are no runs), with no error.
4. **Given** the script exits non-zero, **Then** `metrics_error` says
   `metrics.sh exited <code>: <last stderr line>`.
5. **Given** the script runs past the timeout (60 s), **Then** it and **every
   process it started** are killed, and the error says it didn't exit in time.
6. **Given** output that isn't JSON, or breaks a rule (NaN, a float, a boolean,
   an unknown key, a duplicate or reserved group name, too many entries, a card
   key not in metrics), **Then** the project groups are dropped, the error
   names the first broken rule, and the Factory group remains.
7. **Given** a later successful run, **Then** the earlier error is cleared.

## Requirements *(mandatory)*

- **FR-001**: Output MUST be an object with exactly one key, `groups`: at most
  5 groups. Each group has `name` (1–40 characters, unique, not `Factory`) and
  `metrics` (at most 12 keys of 1–40 characters). Each metric value is a count
  (non-negative integer) or a ratio `[num, den]` of counts with num ≤ den. A
  group may also have `card` (distinct metric keys, shown on the job card) and
  `breakdown` (at most 20 keys of 1–40 characters, with count values). No
  other keys. The limits are inclusive.
- **FR-002**: A metrics failure MUST never block a move. It sets the project
  part of `metrics` to null and writes a one-line `metrics_error` of at most
  200 characters.
- **FR-003**: The job folder MUST reach the script only as an argument. The
  docs MUST warn that the folder's files were written by agents and must
  never be executed, sourced or evaluated.
- **FR-004**: The timeout MUST be adjustable in tests.
- **FR-005**: The Gate MUST protect the metrics script (005), so a branch can't
  change how its own job is measured.
- **FR-006**: The Ledger MUST run the script with the bash found by the shared
  shell lookup, `factory_config.find_shell` (001), the same lookup as the
  Gate's (005). When it finds none, the error is
  `metrics.sh: no bash found on PATH`.

## Success Criteria *(mandatory)*

- **SC-001**: A hanging metrics script never delays a move by more than the
  timeout, and leaves no orphan processes on any platform.

## Assumptions

- The factory's source may carry example metrics scripts that are not shipped
  to installs. The reference carries one that reports code duplication from a
  duplicate-code detector run on the workspace, and caches its output in the
  job folder so a finished job keeps its numbers after its workspace is
  removed. A project adopts an example by copying it to its metrics script in
  a direct commit to the base branch, since the Gate protects that path.
