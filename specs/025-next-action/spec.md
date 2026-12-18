# Feature Specification: Next action

**Feature Branch**: `025-next-action`
**Created**: 2026-12-02
**Status**: Draft
**Depends on**: 002, 003, 004, 005, 006, 007, 024
**Governs**: `factory/bin/factory_next.py`, `factory/agents/factory.md`

## Overview

The next-action operation is the Ledger's answer to "what does the
orchestrator do now for this job?". It makes every move of the job that its
files and exit codes decide (route, advance, gate, merge, sync), then prints
what the orchestrator must do next: spawn an agent, resume one, wait, or
nothing more for this run. Every choice that depends only on files and exit
codes lives here, where it can be unit-tested and costs the orchestrator no
context: which stage comes next, the last-round rule, the missing-file rule's
one resume, waiting for every reviewer, and the prompts, names and ports.
Spawning and resuming agents stay in the orchestrator's session (016), because
only its own subagents leave the run records that measurement reads (008).

```
next <job>                  start or resume the job's current step
next <job> <name>           the agent <name> has returned
next <job> <name> --limit   the agent <name> ended with a usage-limit error
```

## Output

Zero or more move lines, then one or more actions, each on its own lines:

| Lines | Meaning |
|---|---|
| `MOVED <id> #<issue>: <what>` | A move this call made, for the orchestrator to relay in one line |
| `SPAWN <agent> <model> <name>`, then the prompt line | Spawn agent type `<agent>` in the background, with host model `<model>` (or the definition's own tier when it is `-`), named `<name>`, with the prompt line verbatim |
| `RESUME <name>`, then the message line | Send the message line verbatim to the live agent `<name>` |
| `WAIT` | Other agents of the job are still running: end the turn |
| `DONE <stage>` | The job is finished for this run (`merged`, `rejected`, `needs-info` or `needs-human`) |
| `STOP <reason>` | The job is finished for this run. The orchestrator tells the user the reason |

Every prompt and message is one line (whitespace collapsed) and starts with
the job header (010 FR-002).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Start or resume a job's step (Priority: P1)

The orchestrator calls the operation without an agent name when it starts a
job, picks one up after its session died, or after a human acted on it
(feedback, an answer to a question). The operation forgets the agents an
earlier session ran and runs the current stage's step again.

**Why this priority**: it is how every job starts, and how every job survives
a lost session.

**Independent Test**: fixture jobs in every stage with a fake forge, a fake
Gate, a fake Router and a fake host adapter. Check the printed lines and the
job record.

**Acceptance Scenarios**:

1. **Given** a job in `intake` or `spec`, **Then** it prints `SPAWN intake` or
   `SPAWN spec-writer` with the header as the prompt.
2. **Given** a job in `build`, **Then** it spawns a new builder for the
   current round, told it is resuming: a previous builder may have stopped
   partway through the round; read the build report and the commit log, then
   finish the round.
3. **Given** a job in `gate`, **Then** it runs the Gate and goes on as US2.4
   says.
4. **Given** a job in `review`, **Then** it spawns only the routed reviewers
   whose review for this round is missing. **Given** none is missing, **Then**
   it decides the reviews as US2.5 says.
5. **Given** a job in `approve`, **Then** it spawns the Approver. **Given** a
   job in `merging`, **Then** it runs the merge (007) again.
6. **Given** a `needs-info` job whose author replied (003 FR-005), **Then** it
   moves the job to `intake` and spawns Intake. Without a reply, and for any
   other waiting or terminal stage, it prints `DONE <stage>`.
7. **Given** any start call, **Then** the job's `running` and `live` lists are
   emptied first, so no later call resumes an agent of an earlier session.

---

### User Story 2 - Advance when an agent returns (Priority: P1)

After an agent replies, the orchestrator calls the operation with the agent's
name. The operation reads the agent's required file, makes the moves it
justifies, and prints the next action.

**Independent Test**: as US1, with fixture agent files for every outcome.

**Acceptance Scenarios**:

1. **Given** Intake returned with `DECISION: ACCEPT`, **Then** it records the
   routing (006), moves to `spec` (`MOVED … intake ACCEPT → spec (reviewers:
   <list>)`) and spawns the spec writer. **Given** `NEEDS-INFO`, **Then** it
   moves to `needs-info` and prints `DONE needs-info`. **Given** `REJECT`,
   **Then** it moves to `rejected`, cleans up the workspace (004) and prints
   `DONE rejected`. **Given** any other decision, **Then** `STOP`, naming it.
2. **Given** the spec writer returned with the spec written, **Then** it moves
   to `build` (round 1) and spawns the builder.
3. **Given** the builder returned with `STATUS: READY (round <current>)`,
   **Then** it moves to `gate` (which publishes the branch, 002 FR-014), runs
   the Gate, and goes on as scenario 4. **Given** `STATUS: BLOCKED (round
   <current>)`, **Then** it moves to `needs-human` and prints
   `DONE needs-human`.
4. **Given** the Gate passes (exit 0), **Then** it moves to `review` and spawns
   every routed reviewer in one go, each with the host model routing recorded
   for it. **Given** it fails (exit 1) before the last round, **Then** it moves
   to `build` (the next round) and resumes the builder with the round's
   prompt. **Given** it fails in the last round, **Then** it moves to
   `needs-human` and prints `DONE needs-human`. **Given** any other exit,
   **Then** `STOP`, quoting the Gate's error line.
5. **Given** a reviewer returned with its review saved, **When** another routed
   reviewer of this round is still running, **Then** it prints `WAIT`.
   **When** it was the last, **Then** it syncs and checks every review: all
   PASS moves to `approve` and spawns the Approver; any CHANGES moves to
   `build` and resumes the builder, or to `needs-human` in the last round; a
   missing or invalid review is `STOP` with the Ledger's refusal.
6. **Given** the Approver returned with `APPROVE`, **Then** it moves to
   `merging`, runs the merge (007), relays the merge's lines as `MOVED` lines,
   and prints `DONE <stage>` with the stage the merge reached. **Given**
   `ESCALATE`, **Then** it moves to `needs-human`. **Given** any other first
   line, **Then** `STOP`, quoting it.
7. **Given** a name that isn't an agent of the job's current step, **Then**
   `STOP`, saying so. **Given** the job is already in a waiting or terminal
   stage, **Then** `DONE <stage>`.
8. **Given** `--limit`, **Then** nothing moves. **Given** the host adapter
   declares H6 (024) and the name is in `live`, **Then** it prints
   `RESUME <name>` with, for the builder, the round's prompt and otherwise the
   job header, followed by
   ` The usage limit has reset: carry on with your step where you stopped.`;
   this resume doesn't count as story 3's one resume. **Otherwise** it spawns
   the step's agent again (for the builder, a new builder told it is
   resuming), so the current step runs again later.

---

### User Story 3 - Missing files and refusals get one retry, then stop (Priority: P1)

**Independent Test**: as US1, with agents that return without their file,
with a malformed build report, and with a build → gate move the Ledger
refuses, once and twice.

**Acceptance Scenarios**:

1. **Given** an agent returned without its required file (for a reviewer, no
   review saved through the Ledger; for the builder, no report line for the
   current round), **Then** it resumes that agent once with
   `Your file <path> is missing. It is required: write it, then reply.`, or
   for a reviewer
   `Your review round-<N>/review-<r>.md is missing. It is required: save it with <the Ledger's review command for this job and reviewer>, then reply.`,
   or for the builder
   `Build round <N>. Port: <port>. build.md has no STATUS line for round <N>. Finish round <N> and write build.md, then reply.`
2. **Given** the same agent returns without its file again in the same stage
   visit (for the builder and reviewers, the same round), **Then** `STOP`,
   naming the agent and the file. It never writes the file for the agent.
3. **Given** the build → gate move is refused (for example a dirty tree or a
   detached HEAD), **Then** it resumes the builder once with
   `<the Ledger's advance command> refused: <reason>. Fix it, then reply.`
   **Given** a second refusal in the same stage visit, **Then** `STOP`, quoting
   it.
4. **Given** a reviewer missing its review while others still run, **Then** it
   resumes that reviewer and prints no `WAIT`: the orchestrator waits anyway.
5. **Given** any move it makes is refused, **Then** the job record is left
   exactly as it was before that move, and it prints `STOP` with the refusal.
6. **Given** the agent to resume is not in `live` (another session spawned it,
   the session restarted, or the host has no resume, 024 H6), **Then** it
   prints a `SPAWN` of the same agent type and name instead, with the step's
   prompt followed by `You are resuming: <the message>`. That counts as the
   one resume.

### Edge Cases

- The one-time resumes count per stage visit: every move clears them (002
  FR-015).
- Routing takes the job's lock, so the operation releases its own lock around
  the Router and reloads the record afterwards.
- A merge started from `merging` after a crash resumes the merge (007).
- A person may merge the PR by hand at any stage. The queue moves the job to
  merged (003); a later call for it prints `DONE merged`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The operation MUST be the only place that decides a job's next
  step. The orchestrator carries out what it prints and nothing more (016).
- **FR-002**: Agent names MUST be `<agent>-<id>` for intake, the spec writer,
  the builder and the Approver, and `reviewer-<r>-<id>-r<N>` for reviewers, so
  each round's reviewers are distinct.
- **FR-003**: Step prompts, after the header, MUST be:
  - builder: `Build round <N>. Port: <port>.` plus what the round is for, from
    the record's `cause`: after a gate failure, read the last round's gate
    record and log, fix it, and update the report; after reviews, address
    every `VERDICT: CHANGES` in the last round's folder and update the report
    for round N; after feedback, read `feedback-<k>.md`, address it and update
    the report; with no cause after round 1, read the last round's results and
    the newest feedback file, if any. None of them says to push.
  - reviewer: `Review round <N>.`, plus `Port: <port>.` for ux and ui.
  - Approver: `PR: #<pr>. Final round: <N>. Job files: <list>.`, where the
    list names, relative to the job folder and comma-separated, each of these
    that exists: the issue snapshot, the intake file, the spec, the build
    report, the `feedback-<k>.md` files by `k`, the `decision-<k>.md` files
    by `k`, then for each round by number
    its gate record and its reviews. With no feedback file, the prompt ends
    with ` No feedback files.`, so the Approver knows none was missed.
  - intake and spec writer: the header alone.
- **FR-004**: Ports MUST be: builder `base + step·n`, ux `base + step·n + 1`,
  ui `base + step·n + 2`, where `n` is the job number (`004` → 4) and `base`
  and `step` come from `ports` (001).
- **FR-005**: Only reviewers MUST get a host model in `SPAWN`: the one routing
  recorded for them (006). Other agents get `-`.
- **FR-006**: The operation MUST keep the record's `next` object (002 FR-015):
  every `SPAWN` and `RESUME` adds the name to `running`; a `SPAWN` also adds it
  to `live`; a return removes the name from `running`. It MUST NOT print
  `RESUME` on a host without H6 (024).
- **FR-007**: The operation MUST save the record, synced, before it prints, so
  a session that dies right after a call loses nothing. The save sets the
  job's cost, agent runs, run copies (008 US4), machine time (008 FR-011) and
  the running-agents snapshot (008 US6).
- **FR-008**: Its decision code (everything in this spec) is part of how the
  factory judges itself: the Approver escalates any change to it (015).

## Success Criteria *(mandatory)*

- **SC-001**: Every scenario above passes against fakes, with no host, no
  forge and no model.
- **SC-002**: The orchestrator's instructions hold no stage table, no
  last-round rule and no missing-file rule: they only carry out actions.

## Assumptions

- Spawning stays in the orchestrator's session, because only the session's own
  subagents leave the run records cost and measurement read (008, 024 H8).
- On a usage limit a live agent is resumed, so the stopped run goes on and
  ends with its file. A new agent is spawned only when the host can't resume
  it or it isn't live; then the step's files say how far the stopped one got.
