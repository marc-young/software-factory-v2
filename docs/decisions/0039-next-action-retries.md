# 0039: Next action: one retry for missing files and refused moves

## Context

Spec 025 User Story 3 (issue #39) gives an agent that returns without its
required file one resume, and a builder whose build → gate move the Ledger
refuses one resume, before the next-action operation stops. ADR 0035 built
stories 1 and 2: there a missing file was an immediate `STOP` (point 7), and
an agent that couldn't be resumed was spawned with its plain prompt (point 6).
002 FR-015 gives the record's `next.resumed` and says every move clears it,
but not its shape. The spec gives the messages and leaves open the points
below. Per 015 and 025 FR-008, the Approver escalates any change to this
decision code.

## Decision

1. **One resume per agent name per stage visit.** `next.resumed` holds the
   resumed agents' names (`builder-<id>`, `reviewer-<r>-<id>-r<N>`), the same
   names as `running` and `live`. The count is per name, not per kind of
   trouble: a builder resumed for a malformed report whose build → gate move
   is then refused gets `STOP`, quoting the refusal. Reviewer names hold the
   round and every Ledger move clears the list, so "the same round" and "the
   same stage visit" both hold. A start call does not clear it: 002 FR-015
   clears it only on a move, and US1.7 empties only `running` and `live`.
2. **Messages.** Each is one line after the job header:
   - intake, spec writer, Approver: `Your file <path> is missing. It is required: write it, then reply.`,
     `<path>` relative to the job folder (`intake.md`, `spec.md`, `decision.md`).
   - reviewer: `Your review round-<N>/review-<r>.md is missing. It is required: save it with python3 -B <main checkout>/factory/bin/factory_ledger.py review <id> <r>, then reply.`
   - builder: `Build round <N>. Port: <port>. build.md has no STATUS line for round <N>. Finish round <N> and write build.md, then reply.`
     This covers a missing `build.md` and any first line other than
     `STATUS: READY (round <N>)` or `STATUS: BLOCKED (round <N>)`.
   - refused build → gate: `python3 -B <main checkout>/factory/bin/factory_ledger.py move <id> gate refused: <reason>. Fix it, then reply.`,
     `<reason>` the Ledger's one-line refusal as it raises it.

   The commands use the installed form the agent definitions give (ADR
   0010), with the resolved main checkout. The Ledger has no separate
   advance command: `move` is how it advances a job.
3. **Second miss.** `STOP <id>: <name> returned again without <path> after its one resume`
   (the builder: `returned again with <what it found> ...`, naming
   `build.md`), or for a second refused build → gate move
   `STOP <id>: builder-<id> was resumed once already, and the move to gate was refused again: <reason>`.
   The operation never writes an agent's file.
4. **RESUME or SPAWN.** `RESUME <name>` and `<header> <message>` only when
   the adapter declares H6 and the name is in `live`. Otherwise
   `SPAWN <agent> <model> <name>` as the step's normal spawn, its prompt the
   step's FR-003 prompt (without the start call's "A previous builder may
   have stopped…" sentence), then ` You are resuming: ` and the message
   without its header: the prompt already starts with the header. This
   supersedes ADR 0035 point 6 for retries, and point 7's immediate `STOP`
   for a missing file.
5. **The new-round resume stays as ADR 0035 point 6.** `back_to_build`'s
   resume of the builder after a failed gate or CHANGES follows a move, so it
   isn't a retry and doesn't touch `next.resumed`; its message would only
   repeat the step's prompt. This narrows ADR 0035's forecast that story 3
   would replace point 6, and is a product decision for the Approver.
6. **Bookkeeping.** A resumed name goes into `next.resumed` and `running`;
   the `SPAWN` form also puts it into `live`. All of it is written in the
   synced save before printing. When the actions end in `STOP`, a failed
   sync included, no name is added. `next_of` treats a missing or non-list
   `resumed` as empty.
7. **Other refusals.** Only the build → gate move is retried. Any other
   refused move, a Gate error and a Router refusal stay `STOP`; `make_move`
   saves only after every check passes, so the record is left as it was.

## Consequences

- The orchestrator carries out a retry like any other `RESUME` or `SPAWN`
  and waits for the agent; a reviewer's retry prints no `WAIT`.
- An agent that misses its file twice in a stage visit, or a branch the
  Ledger refuses to publish twice, ends the run with `STOP` for a human.
- ADR 0035 points 6 and 7 hold only where this record doesn't replace them.
