# Feature Specification: Unattended runner

**Feature Branch**: `026-unattended-runner`
**Created**: 2026-12-02
**Status**: Draft
**Depends on**: 001, 016, 018, 024
**Governs**: `factory/bin/factory_unattended.py`

## Overview

The unattended runner runs the factory once with no session open: one headless
`/factory run` (024 H13), for the operating system's scheduler to start, for
example hourly. It covers the gap the in-session restart leaves (018): a
booking dies with its session, and a booking made in a headless run dies when
that run exits, so the next scheduled start is what restarts the factory after
a limit resets. It is optional: a project that never schedules it sees no
change.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One locked, logged, headless run (Priority: P2)

**Independent Test**: a temporary repository with a fake host CLI (substituted
through an environment variable) that records how it was started and exits
with a chosen code. Check the lock, the log, the pull, the command and the
exit code.

**Acceptance Scenarios**:

1. **Given** no lock, **When** the runner starts, **Then** it writes the lock
   (JSON with the `pid` holding it and when it `started`, UTC), then a new log
   `unattended-<YYYYMMDD-HHMMSS>.log` (local time) in the logs folder, and
   writes its own lines and the run's full output there.
2. **Given** a lock held by a live process, **Then** it prints the holder's PID
   and start time on stderr and exits 1 at once, writing no log.
3. **Given** a lock whose process is gone, or that can't be parsed, **Then** it
   is stale: the runner replaces it, and the log says so.
4. **Given** the restart off-switch file (018) exists, **Then** it logs that
   and exits 0 without a run.
5. **Given** the main checkout is not on `base_branch`, or a fast-forward-only
   pull of `base_branch` from `origin` fails, **Then** it exits 1 without a
   run. It never switches branches.
6. **Given** all is well, **Then** it runs the active adapter's headless
   command for `/factory run` from the repo root (024 FR-004), with stdin from
   the null device and no permission-skipping flag, so a command outside the
   permission allowlist is refused, not asked about. It exits with that run's
   exit code, or 1 when the host CLI isn't found.
7. **Given** any exit after it took the lock, **Then** it removes the lock if
   the lock still holds its own PID.
8. **Given** any argument, **Then** it prints usage and exits non-zero.

### Edge Cases

- Checking whether the lock's process is alive MUST NOT signal or end it on any
  platform (on Windows, a "kill" probe ends the process).
- If a stale lock's PID now belongs to an unrelated process, the lock looks
  alive. The docs say to delete the file.
- The lock doesn't cover a `/factory run` a person starts. The docs say to
  check the lock first, or two orchestrators would work on the same jobs.

## Requirements *(mandatory)*

- **FR-001**: The lock and logs MUST live in a factory logs folder that version
  control ignores (022). Nothing deletes old logs.
- **FR-002**: The runner MUST pass no flag that skips or loosens permissions.
- **FR-003**: The host CLI MUST be replaceable by a fake in tests.
- **FR-004**: The install guide MUST show how to schedule it hourly with
  Windows Task Scheduler, cron and launchd; say to run it as the user whose
  host login, forge auth and git credentials the factory uses, with the host
  CLI, the forge CLI, git and the runtime on its `PATH`; say that no one
  answers prompts, so the project's jobs' commands must be on the allowlist;
  and say how to turn it off (the restart off-switch, or removing the task).
- **FR-005**: On a host without H13, the runner exits 1 with one line saying
  the host has no headless runs, and the install guide says scheduling is
  unavailable.

## Success Criteria *(mandatory)*

- **SC-001**: With an hourly schedule, a factory that hit a usage limit with
  no session open resumes within an hour of the reset, and two unattended runs
  never overlap on one checkout.

## Assumptions

- A headless run waits for the agents it starts, so it drains the queue like
  an interactive run, then exits.
- This is the constitution's second automatic start (XI). The first, the
  in-session resume booking, is unchanged.
