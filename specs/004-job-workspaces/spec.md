# Feature Specification: Job workspaces

**Feature Branch**: `004-job-workspaces`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Each accepted job gets its own checkout (Priority: P1)

When intake accepts a job, the Ledger fetches the base branch and creates an
isolated workspace on a new branch `factory/<job-id>`, starting from the latest
remote base. All of the job's code work happens there, so jobs never disturb
each other or the user's main checkout.

**Independent Test**: accept a fixture job in a temporary repository and check
the workspace, its branch and its start commit.

**Acceptance Scenarios**:

1. **Given** an accepted job, **When** it moves to spec, **Then** a workspace
   exists at the job's recorded path inside the main checkout, on branch
   `factory/<job-id>`, at `origin/<base>`.
2. **Given** the workspace folder, **Then** version control ignores it, so it
   never shows up as a change in the main checkout.

---

### User Story 2 - Finished jobs clean up without ever blocking (Priority: P1)

When a job reaches a terminal stage, its workspace and local branch are
removed. A cleanup failure prints one warning and is retried on every later
queue run.

**Acceptance Scenarios**:

1. **Given** a terminal job whose workspace is registered, **When** cleanup
   runs, **Then** the workspace is force-removed, stale registrations are
   pruned, and the local branch is deleted.
2. **Given** an unremovable workspace (for example, a file is held open),
   **When** the queue runs, **Then** the job still moves to merged, a warning
   `couldn't remove worktree <path> (<reason>)` advises closing any terminal,
   editor or file browser using it, and the next queue run tries again.
3. **Given** a folder that is no longer registered as a workspace and is empty,
   **When** cleanup runs, **Then** it is deleted quietly. **Given** it isn't
   empty, **Then** it is left alone and a warning says so.

### Edge Cases

- Paths are recorded with forward slashes, so they work in both POSIX shells
  and Windows.
- The orchestrator relays a cleanup warning to the user and carries on: the
  job has already reached its stage.

## Requirements *(mandatory)*

- **FR-001**: The workspace MUST be created only by the intake → spec move,
  from a freshly fetched `origin/<base>`.
- **FR-002**: The branch name MUST be `factory/<job-id>`. The Ledger pushes
  only this branch (002 FR-014); no agent pushes.
- **FR-003**: Cleanup MUST run after the terminal stage is saved, MUST never
  raise, and MUST print at most one warning line.
- **FR-004**: Cleanup MUST happen on: merge, rejection, any move to a terminal
  stage, and each queue run for every terminal job that still has a workspace.

## Success Criteria *(mandatory)*

- **SC-001**: No terminal job keeps a workspace after a queue run in which
  nothing held its files open.

## Assumptions

- The version control system supports several working trees of one
  repository (git worktrees).
