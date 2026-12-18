# 0227: The job store's moves and queue move to factory_moves.py

## Context

Issue #227: after #215 (ADR 0215), `factory/bin/factory_jobs.py` still held
2,509 lines. Its "moves" section (`Move`, `move`, `make_move`,
`join_warnings`, `operator_move`, `answer`, `request`) and its "queue" section
(`utc_time`, `author_replied`, `merged_pre_pass`, `row_key`, `job_row`,
`queue_rows`, `queue`) were close to 1,000 of them. ADR 0224 ordered the
core's sections so that no section uses a later one; the moves and the queue
sat in the middle and only the Ledger's command line and `next` used them.

## Decision

1. **Module name: `factory/bin/factory_moves.py`.** The issue suggests it, and
   nothing in `factory/bin/` used the name. It is the Job Ledger's moves layer:
   above the job core, below the Ledger's command line, the Gate and `next`,
   with no main block.
2. **What moved.** In this order, each with its `# ---- <name> ----` line and
   every name, body, docstring and comment unchanged: the whole "moves"
   section, then the whole "queue" section.
3. **What stayed.** Every other section of the core, and every name above its
   first section comment (`STAGES`, `LEGAL_MOVES`, `RESET_MOVES`,
   `INTAKE_DECISIONS`, `Refusal`, `UsageError`, `one_line`, ...), even the
   names only the moved code uses: the Gate and other tools import these
   shared names from `factory_jobs`, and keeping them keeps the change a pure
   section move.
4. **The queue joins `factory_moves.py`, not a module of its own.** It is the
   only user of `move` left in the file, the layer order already had it right
   after the moves, and one module means one new file, one pair of allowlist
   entries and one changelog entry.
5. **Import rules.** `factory_moves` imports the standard library,
   `factory_forge` and the core names its bodies use, with one top-level
   `from factory_jobs import (...)`, so the moved bodies are unchanged. It
   never imports `factory_ledger`, `factory_gate` or `factory_next`, and no
   function, method or lambda in it imports a `factory_*` module.
   `factory_jobs` never imports `factory_moves`, and re-exports no moved name.
   The core drops `functools`, which only the queue used. `factory_ledger.py`
   takes `Move`, `answer`, `make_move`, `move`, `operator_move`, `queue` and
   `request` from `factory_moves`; `factory_next.py` imports `factory_moves`
   at the top and calls `make_move` and `author_replied` on it.
   `tests/test_ledger_layers.py` checks these rules with `ast`, and checks
   with `forward_links` that no section of `factory_jobs.py` or
   `factory_moves.py` uses a later section.
6. **`TOOL` stays `"factory_ledger"`**, taken from the core, so every message
   keeps its `factory_ledger: ` prefix.
7. **Docstrings split by paragraph (ADR 0214 point 6).** The paragraphs that
   describe only moved code moved unchanged to `factory_moves.py`: the forge
   comments and labels of moves (spec 003 US3), the queue (spec 003 US1),
   rounds and escalation, the other moves' evidence, feedback and reject
   (spec 003 US4), and answer and request (spec 016 US3). The paragraphs that
   also describe code staying in the core stay there only, not copied, so no
   text is kept twice: the first paragraph, the RESET_MOVES and cleanup
   paragraph (the cleanup command runs in the core) and the needs-info ->
   intake paragraph (the snapshot command runs in the core). The core's first
   paragraph gains the line "Moves, the queue, answer and request run in
   factory_moves.py."
8. **Tests take and patch names on the module that looks them up (ADR 0214
   point 8, ADR 0215 point 7).** Tests call `move`, `queue` and
   `author_replied` on `factory_moves`, and patch `cleanup` and
   `append_event` on `factory_moves` where the move's own lookup must see the
   patch. Patches that reach core code (`git` in the Gate, create and
   cleanup, `append_event` in `log_refusal`, `os.replace` in `save_record`)
   stay on `factory_jobs`. The ADR 0021 docstring test looks for the forge
   phrases in `factory_moves.__doc__` and for `intake-<k>.md` in the core's.
9. **Governance follows behavior (ADR 0214 point 7).** Specs 002 (moves,
   evidence, refusals, events, rounds, feedback, reject), 003 (forge comments
   and labels, the queue, answer, request) and 004 (the RESET_MOVES workspace
   reset and the cleanup after a terminal move) add `factory_moves.py`.
   Specs 008 and 009 do not: the moved code computes no cost and never runs
   the metrics script. All five keep `factory_jobs.py`. No other spec text
   changes: no spec names the module that holds this code.

## Consequences

- `factory_jobs.py` loses about 970 lines; the import graph keeps its layers:
  `factory_jobs` at the bottom, `factory_runs` and `factory_moves` on it,
  `next` on `factory_moves`, and `factory_ledger.py` on all of them.
- Behavior is unchanged: the same commands, arguments, output and exit codes.
- `factory_moves.py` is a new `factory/bin/factory_*.py` file, so the
  permission allowlist gets its two entries (rule 022) through a changelog
  applied step, though it has no command line.
- Project scripts that took moves or queue internals from `factory_jobs` must
  take them from `factory_moves`; that was never a supported interface.
