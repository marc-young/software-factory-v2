# 0152: How the Ledger writes and marks its event log

## Context

Issue #152 adds a per-job event log, `events.jsonl`, written only by the Job
Ledger (spec 002 FR-016). The spec settles the event kinds and keys, but a few
implementation choices were left open:

- the refused event's `reason` is "the one-line refusal message, as printed",
  and refusals are printed with the tool name in front;
- the merge command refuses both through its own checks and through a refused
  locked move, and each refusal must be logged exactly once;
- the queue moves jobs through `move()`, not `make_move()` directly;
- an append must start a new line when the file's last line has no newline,
  without ever rewriting the file;
- create returned `(id, record)` and had no way to report a warning.

## Decision

- `reason` is the exact line the command prints, `factory_ledger: <message>`.
  A new helper, `refusal_line()`, builds that line; the `move`, `feedback`,
  `reject`, `create` and `merge` commands print through it, so the logged
  reason and the printed line can't drift apart.
- `Refusal` gets a `logged` flag. `log_refusal()` sets it after the append
  (even when the append failed, since a failed refused append adds nothing).
  `merge()` wraps its body (now `merge_job()`) and logs only a refusal whose
  flag is still unset, with `to` null; a refused `make_move()` inside it was
  already logged with the stage it asked for.
- `move()` takes the same `cause` keyword as `make_move()` (default `move`)
  and passes it on, so the queue's pre-pass logs `queue`. `factory_next.py`
  calls `make_move()` without it and logs `move`.
- The append opens the file in `a+b` mode: every write goes to the end, and
  the mode can read the last byte to decide whether a newline goes first.
- `create()` returns `(id, record, warning)`; the create command prints the
  warning as it prints a move's forge-write warning. The created event is
  appended under the new job's lock, which creates `job.lock` in the folder as
  every move does.
- A move's `make_move()` and `operator_move()` give `Move` a shallow copy of
  the record they read, so a refusal after `run()` has set the new stage
  still logs the stage the job was in.

## Consequences

- The logged refusal reason includes the tool name. A reader that wants only
  the message strips the `factory_ledger: ` prefix.
- A refusal raised outside `make_move()`, `operator_move()` and `merge()`
  (create, review, answer, request, sync) is never logged, as the spec asks.
