# 0214: The Ledger's job core moves to factory_jobs.py

## Context

Issue #214: `factory/bin/factory_ledger.py` held the whole Job Ledger: the
job records, moves, events, create, queue, sync, agent runs, metrics, run
copies, running agents, record-routing, summary, review and run summaries,
plus the merge (spec 007) and the command line. The Gate, `next`, the Router,
health, the OpenTelemetry export, the nudge, the diagnosis tool and the eval
grading tool imported the Ledger for its core, while the Ledger's merge
imported the Gate and its `next` command imported `factory_next`, both inside
functions to break the cycle (ADR 0029 point 11). The main block registered
the running script in `sys.modules` as `factory_ledger`, so the Gate's
`import factory_ledger` found the script's exception classes instead of a
second copy.

## Decision

1. **Module name: `factory/bin/factory_jobs.py`.** The issue suggests it, and
   nothing in `factory/bin/` used the name.
2. **What moved.** The constants block and every section from "lock and
   record" through "cleanup" and from "create" through "run summaries" moved
   to `factory_jobs.py`, in their old order, with every `# ---- <name> ----`
   header, name and body unchanged. `factory_ledger.py` keeps the merge
   section (with `MERGE_STAGES`, `MERGE_METHODS`, `MERGE_RECORD`, `CONFLICT`
   and `MergeFailure`) and the command line. It imports `factory_gate`,
   `factory_next` and the other tools at the top and takes the core names its
   two sections use with one `from factory_jobs import (...)`, so their bodies
   are unchanged. `factory_jobs` imports only the standard library,
   `factory_config`, `factory_forge` and `factory_hosts`, never the Gate,
   `next`, the Router or the Ledger, and has no main block.
3. **`TOOL` stays `"factory_ledger"`** in `factory_jobs`. Its messages,
   refusals and configuration loads are the Ledger's output, and every line
   keeps its `factory_ledger: ` prefix.
4. **The merge reaches `next` as a callable.** `next` must not import the
   Ledger, and the Ledger keeps the merge, so `run_next`, `next_action` and
   `NextAction` take a `merge` argument after `router`, the way they already
   take the Gate and the Router. `factory_ledger.main` passes its own
   `merge`. There is no default: a default would need an import of the
   Ledger, and the Ledger is the only caller.
5. **No `sys.modules` line.** No module imports `factory_ledger` any more, so
   a second copy of it can't load. `Refusal` and `UsageError` exist once, in
   `factory_jobs`, and the main block no longer registers the script.
   This supersedes ADR 0029 point 11.
6. **Docstrings split by paragraph.** The next-command and merge paragraphs,
   the usage block and the exit codes stay in `factory_ledger.py`, which
   keeps its opening line "The Job Ledger: the only writer of job records
   (spec 002)." as its summary. Every other paragraph moved unchanged to
   `factory_jobs.py`, whose docstring opens with one new line naming it as the
   Job Ledger's job core, which `factory_ledger.py` runs as commands.
7. **Governance split.** Specs 002, 003 and 008 govern both files, because
   their commands are parsed in the Ledger and run in the core. Spec 007
   governs only the Ledger. Specs 004 and 009 govern only the core, because
   they describe no command.
8. **Tests patch the defining module.** A patch only reaches code that looks
   the name up in the patched module, so tests patch and call core names on
   `factory_jobs` and keep `factory_ledger` for `main` and the merge. A new
   test, `tests/test_ledger_layers.py`, parses the source and fails on an
   in-function import of `factory_gate` or `factory_next` in either file, or
   any import of them in `factory_jobs.py`.

## Consequences

- The import graph has no cycle: `factory_jobs` sits below the Gate, `next`
  and the Router, and only `factory_ledger.py` imports all of them.
- Behavior is unchanged: the same commands, output and exit codes.
- `factory_jobs.py` is a new `factory/bin/factory_*.py` file, so the
  permission allowlist gets its two entries (rule 022) through a changelog
  applied step, though it has no command line.
- Project scripts that imported Ledger internals must import `factory_jobs`;
  that was never a supported interface.
- Spec 008's agent-run, run-copy, running-agent and run-summary sections still
  share `factory_jobs.py` with the core; moving them out is a later step.
