# 0215: Spec 008's run sections move to factory_runs.py

## Context

Issue #215: after #214 (ADR 0214), `factory/bin/factory_jobs.py` held the
Ledger's whole job core, 3,830 lines, and about 1,700 of them were spec 008's
agent-run measurement: the run cost and tie-in helpers, agent runs, run
copies, running agents and run summaries, with the sync, live, run-start and
run-end command code. ADR 0214's last consequence left moving them out as a
later step. Health, the OpenTelemetry export, `next` and the eval grading tool
took those names from `factory_jobs`.

## Decision

1. **Module name: `factory/bin/factory_runs.py`.** The issue suggests it, and
   nothing in `factory/bin/` used the name. It is the Job Ledger's agent-run
   layer: above the job core, below the Ledger's command line, with no main
   block.
2. **What moved.** In this order, each with its `# ---- <name> ----` header,
   every name and every body unchanged: a new section "run cost and tie-in"
   (`NO_RUN_RECORDS`, `tied`, `message_cost`, `runs_cost`, which sat at the
   end of the core's "sync" section), "agent runs (spec 008 User Story 2)",
   "run copies (spec 008 User Story 4)", "running agents (spec 008 User Story
   6)" and "run summaries (spec 008 User Story 5)". Helpers only the moved code
   uses (`file_text`, `count`, `saved_verdict`, `record_time`, `file_mtime`,
   `ROUND_FOLDER`, `REVIEW_FILE`, `REQUIRED_FILES` and the like) moved with it.
3. **What stayed.** `FACTORY_GROUP` and `BREAKDOWN_KEYS` stay in the core, now
   at the top of the "the project's metrics script (spec 009)" section, because
   the core's `check_group` uses them (it enforces spec 008 FR-007's reserved
   `Factory` name and the breakdown limit) and the core must not import the
   upper module. `factory_runs` takes them from the core. `sync_fields` stays
   in the core, at the end of the "sync" section: it is the Router's
   refresh-only sync (spec 002), uses only core names, and `factory_route.py`
   calls it on `factory_jobs`; it sat in the running-agents section only by
   position.
4. **Import rules.** `factory_runs` imports the standard library,
   `factory_config`, `factory_hosts` and the core names it uses, with one
   top-level `from factory_jobs import (...)`, so the moved bodies are
   unchanged. It never imports `factory_ledger`, `factory_gate`,
   `factory_next` or `factory_route`, and no function, method or lambda in it
   imports any `factory_*` module. `factory_jobs` never imports `factory_runs`.
   The core drops the imports no remaining code in it uses: `hashlib` and
   `factory_hosts`, so it now imports only the standard library,
   `factory_config` and `factory_forge`. `factory_ledger.py` imports
   `run_sync`, `run_live`, `run_run_start` and `run_run_end` from
   `factory_runs`; health, the OpenTelemetry export, `next` and the eval
   grading tool import `factory_runs` at the top level and take every moved
   name from it. Nothing re-exports a moved name from `factory_jobs`.
   `tests/test_ledger_layers.py` checks these rules with `ast`.
5. **`TOOL` stays `"factory_ledger"`**, taken from the core, so every message
   keeps its `factory_ledger: ` prefix.
6. **Docstrings split by paragraph.** The core's spec 008 text (the agent-run
   and run-copy text of its first paragraph, the running-agents and live
   paragraph and the run-start and run-end paragraph) moved unchanged to
   `factory_runs.py`. The core's first paragraph keeps its non-008 text and
   says that the commands sync, live, run-start and run-end run in
   `factory_runs.py`.
7. **Tests patch the module that looks a name up.** A patch reaches only code
   that looks the name up in the patched module. Tests that reach moved code
   patch `factory_runs`, even for core names it imports (`utc_now`,
   `write_text`, `project_metrics`, `job_lock`), and take moved names from it.
8. **Governance follows behavior (ADR 0214 point 7).** Spec 008 governs
   `factory_ledger.py` (it parses the commands; FR-033 names
   `factory_ledger.py live`), `factory_jobs.py` (it still enforces FR-007's
   reserved name) and `factory_runs.py`. Spec 002 adds `factory_runs.py`,
   because the sync command and its line (FR-011, FR-012) run there. Spec 009
   adds it too, because the sync calls the metrics script before it takes the
   lock (SC-001) there. No other spec text changes: no spec names the module
   that holds this code.

## Consequences

- ADR 0214's last consequence is done: spec 008's agent-run, run-copy,
  running-agent and run-summary sections no longer share `factory_jobs.py`
  with the core.
- The import graph keeps its layers: `factory_jobs` at the bottom,
  `factory_runs` on it, the Gate, `next` and the Router beside it, and only
  `factory_ledger.py` imports all of them. `next` imports `factory_runs` for
  its synced save.
- Behavior is unchanged: the same commands, arguments, output and exit codes.
- `factory_runs.py` is a new `factory/bin/factory_*.py` file, so the
  permission allowlist gets its two entries (rule 022) through a changelog
  applied step, though it has no command line.
- Project scripts that took agent-run internals from `factory_jobs` must take
  them from `factory_runs`; that was never a supported interface.
