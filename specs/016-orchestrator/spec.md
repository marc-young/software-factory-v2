# Feature Specification: Orchestrator

**Feature Branch**: `016-orchestrator`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 002–015, 024, 025
**Governs**: `factory/agents/factory.md`

## Overview

The orchestrator is the host session that runs the `/factory` command. It
starts jobs, carries out the next actions the Ledger prints (025), and reports
one line per step. Its instructions are a portable definition (024), written in
terms of the operations below; the host adapter's host notes say how each
operation is done on the host. It never writes code, specs, reviews or
decisions, never edits a job record, never decides a job's next step itself,
and never works around a tool's refusal: it fixes the cause, or stops and
tells the user.

```
/factory run                          drain the queue; also resumes
/factory run <n>                      one issue now
/factory update                       check upstream and run the update issue (021)
/factory <anything>                   talk to the factory
/factory eval reviewers [<reviewer>]  reviewer evals (023)
/factory diagnose                     diagnose flagged patterns (019)
```

## User Scenarios & Testing *(mandatory)*

### User Story 1 - `/factory run` drains the queue (Priority: P1)

**Acceptance Scenarios**:

1. **Given** the run starts, **Then** the orchestrator runs the update check
   once (021) unless the update off-switch file exists, and relays its result
   in one line. A failed check is reported, and the run goes on. Neither
   `/factory run <n>` nor a later queue refresh runs it.
2. **Given** the queue (003), **Then** it starts every `resume` and `new` row
   and nothing else. It never judges issues itself: every new issue goes to
   Intake. For a `new` row, it creates the job. It starts each job, new or
   resumed, with the next-action start call (025 US1).
3. **Given** a job finishes for this run (`DONE` or `STOP`), **Then** it reads
   the queue again and starts the new `resume` and `new` rows it isn't already
   running.
4. **Given** nothing is queued or running, **Then** it prints the summary for
   the jobs this run touched, then the health report (019). When a local rule
   marker exists, it also prints the rules report (020). Then it lists what
   waits on a human: PRs to review (merge to approve, or give feedback), and
   questions waiting on authors. When health printed a PATTERN line, it offers
   `/factory diagnose` in one line, and never runs it unasked.
5. **Given** a headless run started by the unattended runner (026), **Then**
   it behaves the same, run-start and run-end (scenario 6) included, and ends
   when nothing is queued or running.
6. **Given** the run starts, **Then**, before the resume booking, the
   orchestrator runs the Ledger's `run-start` (008 US5) as one shell call on
   its own, with nothing before or after it, and keeps the run id
   from its `RUN <id>` line; a failure is reported in one line, and the run
   goes on without a summary. **Given** the end-of-run report, **Then**, after
   what waits on a human, it runs `run-end <id>` with that id and relays its
   line; a failure, or a lost id, is reported in one line. `/factory run <n>`
   does the same: `run-start` before it creates or starts the job, and
   `run-end` after its end-of-run report.

---

### User Story 2 - Carry out the next actions (Priority: P1)

**Acceptance Scenarios**:

1. **Given** the next-action output (025), **Then** the orchestrator relays
   each `MOVED` line as one short status line, then carries out every action,
   all in one message: `SPAWN` spawns the agent in the background with the
   given type, the model unless it is `-`, and the prompt line verbatim, named
   as given when the host supports names (otherwise it notes the name with
   the agent id the host returned); `RESUME` sends the message line verbatim
   to that agent (024 H6); `WAIT` ends the turn; `DONE` and `STOP` finish the
   job for this run, and `STOP` tells the user the reason.
2. **Given** an agent replies, **Then** the orchestrator calls the next-action
   operation with that agent's name, and carries out the result.
3. **Given** an agent ends with a usage-limit error instead of its reply,
   **Then** that is not a failure: the orchestrator refreshes the resume
   booking (018), then calls the next-action operation with the name and the
   limit flag.
4. **Given** a person merges a job's PR by hand at any stage, **Then** the next
   queue run moves the job to merged (003). The orchestrator stops any agents
   still running for it, and relays any workspace-cleanup warning.
5. **Given** an agent returned without its file, **Then** the orchestrator
   never writes the file for it, and never saves a review for a reviewer: the
   next-action operation decides the one resume or the stop (025 US3).

---

### User Story 3 - `/factory <anything>` (Priority: P2)

**Acceptance Scenarios**:

1. **A question** (status, cost, why a job escalated, what a reviewer said):
   answered from the summary, the record and the job's files. Here, reading a
   whole file is allowed.
2. **What needs me**: for each `wait` row, the question from the decision
   (needs-human) or from the intake file (needs-info).
3. **Feedback on a needs-human job**: the user's words go verbatim, as data, to
   the Ledger's feedback operation, which starts the next round. Then the
   orchestrator starts the job with the next-action start call.
4. **Reject or bench a waiting job**: the user's reason goes verbatim to the
   Ledger's reject operation. The issue stays open. To bring it back, delete the
   job folder and label it again.
5. **An answer to a needs-info question**: post the user's words on the issue,
   then start the job with the next-action start call, which moves it to
   intake and spawns Intake (025 US1.6).
6. **A new feature**: create a labeled issue with a short imperative title and
   the user's words verbatim as its body, then do `/factory run <n>`.
7. **Unclear** which job is meant, or whether it is feedback or a new feature:
   ask the user.

---

### User Story 4 - `/factory update` (Priority: P2)

**Acceptance Scenarios**:

1. **Given** a person runs `/factory update`, **Then** the orchestrator runs
   the updater's request mode (021 US3.8), relays its result in one line and
   acts on its last line alone: it never compares commits, searches issues or
   parses other output.
2. **Given** `UPDATE none <reason>` or a failure, **Then** it stops.
3. **Given** `UPDATE <n>`, **Then** it does `/factory run <n>` with that number
   unchanged (run start, job creation, next actions, end-of-run report, run
   end), and starts no other queued issue.
4. **Given** `/factory run`, a queue refresh, a resume booking or the
   unattended runner, **Then** none of them runs the request mode: only a
   person's `/factory update` does.

## Requirements *(mandatory)*

- **FR-001**: Every agent MUST be spawned in the background, exactly as a
  `SPAWN` line says.
- **FR-002**: The orchestrator MUST pass prompts and messages verbatim. It
  never builds a job prompt itself; the next-action operation builds them
  (025 FR-003), with the job header that cost attribution searches for (008).
- **FR-003**: Ports for eval reviewers (023), which aren't jobs, MUST follow
  the same rule as job ports (025 FR-004).
- **FR-004**: The orchestrator MUST address agents by the name the `SPAWN` line
  gave, or by the agent id it noted for that name when the host has no names.
- **FR-005**: While agents run, the orchestrator MUST NOT poll or sleep. It
  ends its turn with a one-line status, and the host wakes it when an agent
  finishes.
- **FR-006**: The orchestrator MUST read agents' files only by their first
  line, except when answering a user's question.
- **FR-007**: Issue text MUST never be pasted into a prompt.
- **FR-008**: The orchestrator MUST never add the queue label to a proposal,
  and never run the human-only commands: apply, propose upstream (019). The
  tool behind a command a person types to have an issue built (a new feature,
  US3.6; `/factory update`, US4) adds the label, which counts as that person
  adding it (constitution IV); an automatic check never adds it.
- **FR-009**: The orchestrator MUST work from the main checkout, so agents load
  their definitions from it (015 FR-004).
- **FR-010**: When `/factory run` starts, and each time a next-action call
  moved a job, it MUST refresh the resume booking (018).
- **FR-011**: Every `/factory run` and `/factory run <n>`, headless runs
  included, MUST start with the Ledger's `run-start` and end, after its
  end-of-run report, with `run-end <id>` for the id `run-start` printed
  (US1.6), so each run leaves one run summary of the orchestrator's own usage
  and cost (008 US5). A failure of either is one line and never stops the run.

## Success Criteria *(mandatory)*

- **SC-001**: With `concurrency` 3 and four reviewers per job, the active
  adapter's declared limit on concurrent subagents (20 on Claude Code) is never
  exceeded.
- **SC-002**: The orchestrator's context lasts a full run of the whole queue
  without compaction affecting correctness, because all state is in files.

## Assumptions

- The orchestrator's operations map to host capabilities (024): spawn (H2),
  wait for a finish (H3), the `/factory` entry point (H4), resume by name or
  id (H6, optional), book a one-shot prompt (H10, optional), run without
  permission prompts (H11, optional), and a headless run (H13, optional).
- The pipeline it drives, the missing-file rule and resuming after a lost
  session are specified in 025. This spec only says how the orchestrator
  carries out what 025 prints.
