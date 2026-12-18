# 0224: The job store's sections read as layers

## Context

Issue #224: `factory/bin/factory_jobs.py` (2,501 lines, from #219, ADR 0215)
is divided into commented sections (`# ---- <name> ----`). Of the 45 links
between sections (a top-level function or class in one section using a
top-level name of another), 9 pointed forward, all to helpers defined after the
code that used them: general helpers (`is_int`, `all_jobs`, `NONE`) sat in
"summary" near the end of the file, shared record readers (`round_number`,
`routed_names`, `gate_verdict`, `review_state`) in "sync", and "moves" used
"cleanup" and "create", which came after it. So the file couldn't be read top
to bottom as layers, and a later split of "moves" or "create" would cut
through those links. No spec describes the file's layout.

## Decision

1. **Moves only.** Every top-level name, body, value, docstring and comment is
   unchanged; only whole definitions and whole sections moved, and two section
   comment lines were added. The module's imports and its names above the
   first section comment stay as they were.
2. **New section order:** helpers, lock and record, job files, record readers,
   event log, git, create, cleanup, moves, queue, sync, the project's metrics
   script (spec 009), record-routing, summary, review.
3. **A new "helpers" section** opens the sections, right after the shared names
   above the first section comment. It holds `NONE`, `all_jobs` and `is_int`,
   moved from "summary": they use only names above the first section comment
   (`RECORD`, `Refusal`, `one_line`) and are used by create, cleanup, moves,
   queue and summary.
4. **A new "record readers" section** follows "job files". It holds
   `VERDICTS`, `round_number`, `routed_names`, `gate_verdict` and
   `review_state`, moved from "sync". They read a record or a job's files
   with the job-file readers (`read_text`, `header`, `first_line`), and the
   event log (`round_number`), moves and sync use them. `VERDICTS` moved with
   `review_state`, its first user; "review" still uses it, from later.
5. **"create" and then "cleanup" move, whole, ahead of "moves".** Moves uses
   create's `SNAPSHOT`, `config_label`, `config_positive`, `job_records` and
   `snapshot`, and cleanup's `cleanup`. Cleanup uses create's `WORKTREES`, so
   create comes first. Create uses nothing from cleanup or moves, so neither
   section is split and `WORKTREES` stays with `Creation`, which also uses it.
   "queue" stays after "moves": it uses `move`, `sweep`, `create_settings` and
   `kept_comments`. "summary" stays after "sync": it uses `refresh`.
6. **A test keeps the order.** `tests/test_ledger_layers.py`'s
   `forward_links` parses the source, assigns each top-level definition (a
   function, a class or a module-level assignment target) to its section,
   names above the first section comment counting as the earliest, and
   returns each (from section, to section, name) where a top-level function or
   class loads a name a later section defines and doesn't bind itself. On the
   base commit's file it finds exactly the issue's table; on the reordered
   file it finds none.

## Consequences

- The job store reads top to bottom as layers: every link between sections
  points back. A later split of "moves" or "create" into its own module can
  follow the section boundaries.
- Behavior is unchanged: other tools' imports of `factory_jobs` and the tests'
  `patch.object(factory_jobs, ...)` patches work as before, because code looks
  module names up at call time.
- A new forward use between sections fails the tests; the fix is to move the
  used definition earlier, or the user later.
- Module-level statements aren't checked as users: a forward use there would
  already fail at import time.
