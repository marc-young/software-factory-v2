# Feature Specification: Usage-limit restart

**Feature Branch**: `018-usage-limit-restart`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 016, 024
**Governs**: `factory/bin/factory_limits.py`, `factory/bin/factory_resume.py`, `factory/agents/factory.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Record the user's usage limits (Priority: P1)

The host adapter's limits recorder, which the host runs periodically (on
Claude Code, as the status-line command, every minute), reads the session's
short and long usage-limit windows (5-hour and weekly on Claude Code). It
saves them as the neutral limits snapshot (024 FR-007) and prints one short
line such as `5h 42% · wk 18%`, using each window's display name.

**Independent Test**: feed neutral window data (024 FR-007) to the recorder's
core, and check the snapshot and the printed line. Translating the host's own
data into neutral windows is the adapter's part, tested in its conformance
suite (024 US4.2). The planner's tests use neutral snapshots only.

**Acceptance Scenarios**:

1. **Given** both windows, **Then** the snapshot holds each window's used
   percentage and its reset time (UTC, ISO 8601), plus the time it was updated,
   and the line shows both, rounded.
2. **Given** no rate-limit data, **Then** the old snapshot is kept, and the line
   shows `--` for each window.
3. **Given** one valid window, **Then** the snapshot is written with the other
   window empty.
4. **Given** invalid or empty input, or a folder it can't write, **Then** it
   still prints a line and exits 0, with no stack trace.
5. **Given** any write, **Then** it is atomic and leaves no temp file behind.
6. **Given** several sessions open at once, each reporting the figures from its
   own last request, **Then** the recorder merges into the saved snapshot
   instead of overwriting it, keeping the newest figure per window: an
   incoming window replaces a saved one that has reset or is missing; when
   both reset within one hour of each other they are the same window, and the
   higher use wins (use only rises until the reset); otherwise the later reset
   wins.
7. **Given** an incoming snapshot that lacks a window, **Then** a saved window
   that hasn't reset stays. A saved window that has reset and has no incoming
   figure is cleared.
8. **Given** no incoming window wins, **Then** nothing is written, so the
   snapshot's update time is when its figures were last confirmed. The printed
   line shows the merged figures.

---

### User Story 2 - Resume just after the limit resets (Priority: P1)

While jobs are queued or running, the orchestrator keeps exactly one one-shot
scheduled `/factory run` in its own session, at the time the resume planner
prints.

**Acceptance Scenarios**:

1. **Given** long-window usage at 95% or more, with a reset in the future,
   **Then** the planner picks the long window's reset plus 3 minutes, even when
   the short window resets sooner.
2. **Given** long-window usage under 95%, **Then** it picks the short window's
   reset plus 3 minutes.
3. **Given** no usable snapshot (missing, invalid JSON, not an object, both
   windows null or malformed), or resets that have all passed, **Then** it
   picks 5 hours from now.
4. **Given** any argument, **Then** it prints usage and exits 1.
5. **Given** the planner's line `<cron>\t<local time>\t<reason>`, **Then** the
   orchestrator keeps one `/factory run` task booked at that cron, using the
   adapter's host notes for booking (024 US4.3). It leaves an identical booking
   alone, and otherwise deletes every `/factory run` booking and books the new
   one.
6. **Given** the queue drains, **Then** the booking is deleted.
7. **Given** the restart off-switch file exists, **Then** nothing is booked and
   any booking is deleted.
8. **Given** the booking fires while jobs are running normally, **Then** it is
   an ordinary `/factory run`: it starts only what isn't already running, then
   books again.
9. **Given** a host without scheduled prompts (024 H10), **Then** nothing is
   booked, and the orchestrator says once per run that automatic restart is
   unavailable. **Given** a host without limits data (H9), **Then** the
   planner always takes the no-snapshot path (scenario 3).

## Requirements *(mandatory)*

- **FR-001**: The cron expression MUST be a one-shot, five-field expression in
  local time (`<min> <hour> <day> <month> *`).
- **FR-002**: The current time MUST be adjustable in tests, for the planner
  and for the recorder's merge.
- **FR-003**: The planner MUST run when `/factory run` starts and each time a
  job advances.
- **FR-004**: The booking lives only in the orchestrator's session. Closing the
  session means nothing restarts, and the docs MUST say so, and point to the
  unattended runner (026), whose next scheduled start restarts the factory.
  A booking made in a headless run dies with that run.
- **FR-005**: The limits snapshot and the off-switch file MUST be ignored by
  version control.

## Success Criteria *(mandatory)*

- **SC-001**: After a 5-hour limit, an unattended run continues within 5
  minutes of the reset, with no permission prompt (022 allowlist).
