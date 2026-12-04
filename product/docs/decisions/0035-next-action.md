# 0035: The next-action operation

## Context

Spec 025 User Stories 1 and 2 make the Ledger the only place that decides a
job's next step: `next <job> [<name> [--limit]]` makes every move the job's
files and exit codes decide, then prints `MOVED` lines and one or more
actions (`SPAWN`, `RESUME`, `WAIT`, `DONE`, `STOP`). Story 2 needs four legal
moves the Ledger still refused as `not supported yet` (002 FR-004):
build → needs-human, gate → review, review → approve and approve →
needs-human. Story 3 (one retry for a missing file or a refused move, the
`resumed` count, the `You are resuming:` form) is issue #39. The spec gives
the output's shape and the prompts' fixed parts, and leaves open the points
below. Per 015 and 025 FR-008, the Approver escalates any change to this
decision code, so this PR is expected to reach a human.

## Decision

1. **Module and fakes.** The decision code is `product/factory/bin/factory_next.py`.
   The Ledger's `next` subcommand imports it lazily, as `merge` imports the
   Gate (ADR 0029), because it imports the Ledger, the Gate and the Router.
   The forge, the host adapter, the Gate and the Router are arguments of
   `factory_ledger.main` (`forge`, `adapter`, `gate`, `router`) and of
   `factory_next.next_action`. The Gate is a callable
   `(jobs_dir, job, config) -> (exit code, line)`; by default it wraps
   `factory_gate.gate` with `factory_gate.main`'s mapping (0 PASS, 1 FAIL,
   2 for a `GateError`, a usage, Ledger, configuration or adapter error, or
   any other exception, with one `factory_gate: ...` line). The Router is a
   callable `(jobs_dir, job, config)`, by default `factory_route.run`.
2. **Locking.** The operation takes the job's lock twice: first to apply the
   bookkeeping that needs no decision (a start call empties `running` and
   `live`; a return removes its name from `running`), last for the synced
   save. Moves (`make_move`), the Router, the Gate and the merge each take the
   lock themselves; the record is read again after each.
3. **`MOVED` wording.** `MOVED <id> #<issue>: <from> → <to>`, with
   ` (round <n>)` added when entering `build`. Intake's moves read
   `intake <DECISION> → <to>`, and ACCEPT adds ` (reviewers: <r1>, <r2>)` in
   the routed order. The merge's result line and each of its warnings are
   relayed as `MOVED <id> #<issue>: <line without "<id>: ">`. Forge-write and
   cleanup warnings of the other moves go to stderr as one line each, as the
   `move` command prints them.
4. **Builder sentences.** After `Build round <N>. Port: <port>.`:
   - `gate`: `The gate failed in round <N-1>: read round-<N-1>/checks.md and round-<N-1>/checks.log, fix the failure, and update build.md for round <N>.`
   - `review`: `Reviewers asked for changes in round <N-1>: address every VERDICT: CHANGES review in round-<N-1>/, and update build.md for round <N>.`
   - `feedback-<k>`: `A human gave feedback: read feedback-<k>.md, address it, and update build.md for round <N>.`
   - empty after round 1: `Read round <N-1>'s results in round-<N-1>/` plus
     ` and feedback-<k>.md` for the newest one when there is one, then
     `, then update build.md for round <N>.`
   - `spec` (round 1): nothing more.
   - resuming (a start call in `build`, and `--limit`): `A previous builder may have stopped partway through round <N>: read build.md and the commit log, then finish the round.`
   No prompt says to push.
5. **Approver files.** `issue.md`, `intake.md`, `spec.md`, `build.md`, every
   `feedback-<k>.md` by `k`, then per round folder by number its `checks.md`
   and its `review-<r>.md` files by name; only files that exist. `decision.md`,
   kept `intake-<k>.md` files, logs and merge records are not listed. Without
   a feedback file the prompt ends with ` No feedback files.`.
6. **SPAWN instead of RESUME.** `RESUME builder-<id>` is printed only when the
   adapter declares H6 and the name is in `live`. Otherwise the builder is
   spawned (`SPAWN builder - builder-<id>`) with the plain round prompt that
   `RESUME` would have carried, not story 3's `You are resuming:` form. After
   a start call `live` is empty, so a Gate failure found by a start call
   always spawns. Story 3 replaces this with US3.6's form.
7. **Agents of a step.** Whether `<name>` belongs to the current step comes
   from the stage, the round and the routing, never from `running`, so a
   return after a session restart is accepted. A missing required file is
   `STOP <id>: <name> returned without <file>`, also for a reviewer while
   others still run (story 3 adds the one retry).
8. **The review decision.** When any routed review says CHANGES, the job goes
   back to `build` (or `needs-human` in the last round), even when another
   review is missing: 002 FR-004 needs only one CHANGES for that move.
   Otherwise it moves to `approve`, and the Ledger's refusal (a missing or
   invalid review, naming the reviewer) is the `STOP`.
9. **Exit codes.** `next` exits 0 whenever it printed actions, `STOP`
   included: `STOP` is an outcome the orchestrator carries out. It exits 2 for
   a usage error (an unknown job, `--limit` without `<name>`) and 1, with one
   stderr line and nothing done, when the configuration or the host adapter
   can't be loaded.
10. **UTF-8.** `MOVED` lines hold `→`, so the output stream is reconfigured
    to UTF-8 when it supports it (a console stream does; a test's string
    buffer doesn't need to).
11. **A failed sync.** The final save refreshes the derived fields, the cost
    and the agent runs (as `sync`) and adds the printed names to `running`
    and `live`. When it refuses (for example, a model with no price), the
    moves already made stay saved and are printed, the actions are replaced
    by `STOP the sync failed: <refusal>`, and no name is added. A refusal or
    error anywhere else also ends in `STOP`, keeping the `MOVED` lines.
12. **The four Ledger moves.** build → needs-human needs
    `STATUS: BLOCKED (round <current>)` and a non-empty `## Blocked` section,
    written into `decision.md` as `ESCALATE`, a blank line, `## Why` and that
    text; a BLOCKED report without the section is refused. gate → review needs
    `GATE: PASS` (after the COMMIT = HEAD check) and sets every routed
    reviewer to `pending`. review → approve needs every routed review to say
    `VERDICT: PASS`, refusing with the first reviewer, in routed order, whose
    review is missing, invalid or CHANGES. approve → needs-human needs
    `decision.md`'s first line to be exactly `ESCALATE`, and keeps the
    Approver's `decision.md`.
13. **Sync of a job rejected at intake.** `refresh` no longer reads reviews
    for a terminal job without a round: a job rejected at intake (round 0)
    never had any, and the refusal made every later sync, and so every `next`
    call for it, fail.
14. **Ports.** `base + step·n` (+1 for ux, +2 for ui), `n` the job id's
    leading number. A missing or non-integer `ports.base` or `ports.step` is
    `STOP` naming it; the ports are read only when a prompt needs one.

## Consequences

- The orchestrator (016, issue #36) carries out the printed lines and holds
  no stage table, last-round rule or prompt text.
- `next.resumed` is neither read nor written here; story 3 (issue #39) adds
  the retries and replaces point 6's spawn with its `You are resuming:` form.
- The `move` command now also makes the four moves, with the same evidence.
- The header and the `Build round`, `Review round` and `Final round:` forms
  match what the agent-run measurement ties and reads (ADR 0030).
