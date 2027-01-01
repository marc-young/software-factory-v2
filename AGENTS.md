# AGENTS.md

This repository is the software factory: the source that projects install,
and a project the factory builds itself. Read these before any change:

1. [`.specify/memory/constitution.md`](.specify/memory/constitution.md): the
   principles. They override everything else.
2. [`specs/README.md`](specs/README.md): the index, the glossary and the build
   order.
3. The spec and user story your issue names.

## Layout

- `specs/`, `.specify/`: the specification. A job that changes behavior that
  a spec in `specs/` describes updates that spec in the same PR. The
  constitution (`.specify/memory/constitution.md`) changes only when an issue
  asks for it. `REBUILD.md` records how the factory was rebuilt from the
  specs; it is history, not instructions.
- `factory/`: the shipped factory (tools in `factory/bin/`, portable agent
  definitions in `factory/agents/`, host adapters in `factory/hosts/`, the
  dashboard, the shipped config and the manifest), plus this project's own
  files (`factory/checks.sh`, `factory/config.local.json`, `factory/local/`).
- `.claude/`: host-loaded files (agent definitions, the `/factory` skill,
  permission settings), rendered from the portable definitions by the host
  adapter (spec 024). Never edit them by hand: edit the definition and render.
- `tests/`, `evals/`, `docs/decisions/`: the tests, the reviewer evals and the
  decision records. None of them ship.

## Stack

- Language and minimum version: Python 3.10, standard library only. No
  third-party packages, at run time or in tests. Shell glue is POSIX sh (Git
  Bash on Windows). On Windows `python3` may be the Microsoft Store stub, so
  scripts that start Python find a working `python3` or `python`, as
  `factory/checks.sh` does.
- No bytecode (constitution XII): every Python entry point sets
  `sys.dont_write_bytecode = True` before its first local import, and every
  command below runs Python with `-B`.
- Tests: `unittest`, run from the repository root (tests import as `tests.<module>`):
  - All: `python3 -B -m unittest discover -s tests -t .`, in one process.
    `factory/checks.sh` instead runs each test module in its own process,
    several at a time, the slow modules first; it prints an `ok` line per
    passing module and the full output of each failing one.
    `FACTORY_TEST_WORKERS` sets the number of workers (default: the CPU
    count); `1` runs the suite in one process.
  - One module: `python3 -B -m unittest tests.test_ledger`
  - One test: `python3 -B -m unittest tests.test_ledger.LedgerTest.test_intake_to_build_is_not_a_legal_transition`
- Lint / format: no installed linter. `factory/checks.sh` compiles every
  Python file in memory, so a syntax error fails the gate. Format
  as PEP 8, 4-space indent. `ruff check factory tests evals` is fine locally, but it is
  never a check, because the gate needs nothing beyond the runtime.
- Dashboard: served as static files, for example
  `python3 -m http.server <port> --directory <dir>`

## Fresh checkout setup

Nothing to install. You need Python 3.10 or later, git and `gh` on `PATH`.

## Validation

`bash factory/checks.sh`: the same checks the gate runs. They run
the tests, which include the definition checks.

Host-loaded files are rendered from the portable definitions with
`python3 -B factory/bin/factory_render.py` (into `.claude/`);
the freshness check (`--check`) runs in the tests.

The host adapter conformance suite checks every adapter in
`factory/hosts/` and the test-only fixture adapter in
`tests/fixtures/hosts/` (declarations, render, run log, limits), with
`python3 -B -m unittest tests.test_host_conformance`; a new
adapter must pass it.
The host-terms check fails on any host term of the active adapter in a core
file (everything under `factory/bin/`, `factory/agents/` and
`tests/`, plus `factory/dashboard.html`; never the adapters,
the rendered files, the shipped config, the manifest, docs or evals), with
`python3 -B -m unittest tests.test_host_terms`.

The tests also check every portable agent definition against the agent
contract in `factory/bin/factory_contract.py`. Run that check on its
own with `python3 -B factory/bin/factory_contract.py`.

The orchestrator's portable definition is `factory/agents/factory.md`,
rendered to `.claude/skills/factory/SKILL.md`; its rules are checked by
`tests.test_orchestrator`.

Each spec declares the files it governs in its `**Governs**:` header line
(`specs/NNN-*/spec.md`). The spec governance check runs in the tests, and
on its own with `python3 -B -m unittest tests.test_spec_governance`. It fails
when a spec has no `**Governs**:` line, more than one, or a malformed one
(a path that is empty, absolute, has a backslash or a `..` component, or is
listed twice); when a governed path doesn't exist; when a file git tracks
under `factory/bin/` or `factory/agents/`, or a Python file git tracks
directly in a host adapter folder `factory/hosts/<adapter>/` (every adapter;
not its subfolders or non-Python files), has no governing spec; when
`origin/<base_branch>` doesn't resolve; and when the branch's commits (since
the merge base with `origin/<base_branch>`) change a governed file but none of
the specs that govern it. A job excuses that last rule, the diff rule, with
one line `No spec change needed: <reason>` in its build report; the reason
never excuses the other failures, which keep the mapping from going stale.

The shipping manifest `factory/manifest.txt` lists every shipped file by its
installed path (`.claude/...`, `factory/...`), which is also its path here. Its test,
`tests.test_manifest`, fails when a listed file is missing, a shipped file is
not listed, a never-shipped file is listed or an entry is unsafe.

Reviewer eval cases (never shipped) live in `evals/reviewers/`, one
folder per case; the author guide is `evals/README.md`. The validator
`evals/bin/eval_cases.py` checks every case's `case.json` and that its
patch applies at its base, first fetching a base that is missing locally from
the case's `repo` (an `https://` URL) into `refs/factory-evals/<sha>`, with
`python3 -B -m unittest tests.test_eval_cases`.
The eval tool `python3 -B evals/bin/eval_prepare.py <case> [<reviewer>] | --list | --clean`
prepares a case for the reviewers in a fake main checkout under an eval root in
the system temp folder, lists the cases or removes every prepared case; its
tests are `python3 -B -m unittest tests.test_eval_prepare`.

The grading tool `python3 -B evals/bin/eval_grade.py [--save]` grades
the saved reviews of the prepared cases by keyword matching only (no model
call), prints one row per case and reviewer and one summary row per reviewer
and model with cost from the host adapter's run log, compares each summary
row with the baseline `evals/reviewers/baseline.json`, and with
`--save` rewrites that baseline; its tests are
`python3 -B -m unittest tests.test_eval_grade`.

The dashboard is one static page, `factory/dashboard.html`. To view
the board with the fixture jobs, copy `factory/dashboard.html`,
`tests/fixtures/dashboard/jobs/` and
`tests/fixtures/dashboard/limits.json` into one temporary folder, run
`python3 -m http.server <port> --directory <that folder>` and open
`/dashboard.html`. A click on a card (or Enter or Space on a focused card)
opens the job's drawer; the fixture jobs include job and round files for
checking it. The Done column groups its cards by year, month, week and day,
in groups that open and close, and the browser remembers which groups are
open. The limits panel is on the board; the
Trends view is at `/dashboard.html#trends`. The header's Theme control picks
System (the default, which follows the browser's light or dark preference),
Light or Dark, and the browser remembers the choice.
The job record fields the page reads are listed in spec 017's Job record
fields table, and `python3 -B -m unittest tests.test_dashboard_fields` checks
that table against the page, a Ledger-written record and the fixtures.
The agent-run row's keys are listed in spec 008's Agent-run row fields table,
and `python3 -B -m unittest tests.test_agent_run_fields` checks that table
against a row the run tool writes and against the row keys health and the
OpenTelemetry export read.

The Job Ledger moves jobs: `python3 -B factory/bin/factory_ledger.py move <job> <stage>`.
After a move is saved, moves post factory comments and set labels on the forge's issue and PR.
It appends each job's creation, moves and refusals, one JSON line each, to `factory/jobs/<id>/events.jsonl`.
It refreshes a job's derived fields, its agent-run log (from the host's run records; each row records the run's usage per category, cost, cache-read ratio, turns, loop count, agent definition hash and upstream pin), its cost (the sum of its agent-run rows' costs, so expired runs keep counting) and its Factory metrics group, sets the job's machine time (`machine_seconds`, the total, and `machine_phases`, the seconds per phase, from the agent-run rows less usage-limit waits and from the gate's round records), saves trimmed copies of failing runs to the job folder's `runs/` (`runs/<run id>.json`, once, limits in the optional `run_copies` setting), sets the job's running-agents snapshot (`running_agents` in `job.json`: the unfinished runs of the agents in `next.running`, with the stuck thresholds of the optional `stuck_runs` setting; the next-action save sets it too), and runs the project's metrics script (`factory/metrics.sh`, which must never execute, source or evaluate the job folder's agent-written files) for the project's groups, with `python3 -B factory/bin/factory_ledger.py sync <job>`.
It refreshes only the running-agents snapshot of the named jobs, or of every job not in a terminal stage, printing `<id>: <n> running` per job, with `python3 -B factory/bin/factory_ledger.py live [<job> ...]`.
It saves a review with `python3 -B factory/bin/factory_ledger.py review <job> <reviewer>`, the review text on standard input.
It saves feedback on a needs-human job and moves it back to build with `python3 -B factory/bin/factory_ledger.py feedback <job>`, the feedback text on standard input; after the move is saved, it keeps the old `decision.md` as `decision-<k>.md`, `<k>` being the newest feedback number.
It rejects a needs-info or needs-human job with `python3 -B factory/bin/factory_ledger.py reject <job>`, the reason on standard input.
It posts the operator's answer on a needs-info job's issue, unchanged and without the factory marker, with `python3 -B factory/bin/factory_ledger.py answer <job>`, the answer text on standard input.
It refreshes a merged or rejected job's issue snapshot (`issue.md`) from the forge, with the same quoting and comment rules as create, appends a `snapshot` event when the text changed and prints `<id>: snapshot refreshed` or `<id>: snapshot unchanged`, with `python3 -B factory/bin/factory_ledger.py snapshot <job>`.
It creates a queue-labeled issue and prints its number with `python3 -B factory/bin/factory_ledger.py request`, the title line and then the body on standard input.
It prints a table of jobs with `python3 -B factory/bin/factory_ledger.py summary [job ...]`.
It creates a job from an issue with `python3 -B factory/bin/factory_ledger.py create <issue>`.
It removes the worktree and local branch of every terminal job with `python3 -B factory/bin/factory_ledger.py cleanup`.
It prints the queue with `python3 -B factory/bin/factory_ledger.py queue`.
It merges an approved job with `python3 -B factory/bin/factory_ledger.py merge <job>`.
It prints a job's next action with `python3 -B factory/bin/factory_ledger.py next <job> [<name> [--limit]]`.
It starts a run summary, `factory/logs/runs/<run id>.json` (outside every job folder), and prints `RUN <run id>` with `python3 -B factory/bin/factory_ledger.py run-start`; the orchestrator runs it first in each `/factory run`.
It ends a run summary with the orchestrator's usage per category, turns, peak context and cost, never added to any job's cost or total, and prints `RUN <id>: cost <c> USD, peak context <p> tokens` with `python3 -B factory/bin/factory_ledger.py run-end <id>`; it reads the orchestrator's own record through the adapter's session read (`read_session` in the adapter's `run_log.py`, which finds the main session holding the `RUN <id>` line), and a missing record gives null figures and a note, never a failure.
The Router records a job's reviewers: `python3 -B factory/bin/factory_route.py <job>`.
The Gate decides a round with `python3 -B factory/bin/factory_gate.py <job>`, and lets an update branch append upstream's `allow` applied steps to the permission settings (spec 005 US6), and lets a branch that adds a `factory/bin/factory_*.py` tool append that tool's allowlist entries to the permission settings (spec 005 US7); with the `test_changes` setting its record also lists test changes, without changing the verdict (spec 005 US8); with `test_changes.run_base_tests` a round's run whose checks pass also runs them with the modified and deleted test files as at the merge base, in a temporary worktree, and reports that run in the record, never changing the verdict (spec 005 US9).
The Gate reruns failing tests the checks name through the main checkout's `factory/rerun.sh` (spec 005 US5).
Health flags failures that repeat across the last jobs' agent-run logs and round files (a `PATTERN` line per flagged who and kind, then an `UNTESTED` line per row whose merged fix carries an exposure marker `<!-- factory-exposure: <condition> -->` (`usage-limit`, `after-feedback` or `looked-at-page`) and has no post-fix run that meets it, then `HEALTH: OK` when there is no `PATTERN` line; such a fixed row counts failures over the exposed runs only; `--last N` sets the window, `--json` prints every row, `--all` ignores merged fixes; `--diagnose` prints, per flagged row, a `DIAGNOSE <name> <path>` line and the diagnostician's prompt line, or a `SKIP` line, and skips rows with an open proposal and rows past the free proposal slots), reading files only, except that `--diagnose` reads the forge's open proposals for that, with `python3 -B factory/bin/factory_health.py [--last N] [--json | --diagnose] [--all]`.
The OpenTelemetry export turns one job's event log, round records and agent-run rows into OTLP/JSON trace data (a job span, a span per round and an `invoke_agent` span per run, ids hashed from the job, round and run, GenAI conventions pinned at `1.37.0`) and writes `<folder>/<job>.json` or posts it to the `http(s)` endpoint that the optional `otel_export` setting names, printing `OTEL: off` and doing nothing when the setting is absent, with `python3 -B factory/bin/factory_otel.py <job>`.
The diagnostician (`factory/agents/diagnostician.md`) writes one diagnosis per flagged pattern to `factory/health/diagnoses/`, and `/factory diagnose` spawns it per flagged pattern.
The diagnosis tool checks a diagnosis and files or applies its fix, and checks applied local rules against their predictions, with `python3 -B factory/bin/factory_diagnosis.py proposals | propose <diagnosis> | propose-upstream <diagnosis> | apply <diagnosis> [--yes] | mode <diagnosis> | rules`: `proposals` lists the open `factory:proposed` issues and the free slots (`health.max_open_proposals`); `propose` files a factory-scope fix as an issue labeled only `factory:proposed`, with the pattern marker as the body's last line; `propose-upstream` (a human only, in an install) files the Root cause, Fix and Prediction upstream after confirmation; `apply` (a human only) writes a project-scope local change to `factory/config.local.json` or `factory/local/<name>.md` after a diff and confirmation, and commits it; `mode` prints `APPLY` or `MANUAL` for a project-scope diagnosis, reading only the diagnosis; `rules` (the rules report, spec 020) takes no arguments and, for each distinct `<!-- factory-rule: <id> -->` id in `factory/local/*.md`, sorted, counts its diagnosis's predicted who and kind over every job with an agent-run log, only activity later than the committer time of the oldest commit that added the marker under `factory/local/`, and only the exposed runs when the diagnosis's `## Local change` names an exposure condition, and prints `RULE  <id>  <who> <kind>  <before> -> <now> (<failures>/<runs>)  target <t>  <status>` (`ok`, `missed` or `too-few-runs`; `-` as `<now>` with no runs; then `  exposure <condition>` with a condition), or `RULE  <id>  no-diagnosis`, `no-prediction` or `uncommitted`, or `RULES: none` with no marker, reading files and running git only, never the forge. Factory-scope fixes (filed issues) aren't checked by the rules report yet.
The browser tool is how the builder and the UI and UX reviewers look at pages, run from the main checkout with `python3 -B factory/bin/factory_browse.py <job id> <lens> <command>` (`<lens>` is `builder`, `ui` or `ux`); it names the session `<job id>-builder` for the builder and `<job id>-reviewer-<lens>` for a reviewer, computes the port as `ports.base + ports.step * <job number>` plus the lens's offset from `factory_next.PORT_OFFSETS`, and passes `--session <session>` to the backend `agent-browser` on every call; its commands are `open <path> <width> <height>` (sets the viewport, then opens `http://localhost:<port>/<path>`; the path is written with or without its leading `/`, for example `open dashboard.html 1280 900`, an empty path is `/`; a path that Git Bash rewrote into `<root>/...` or `#<root>/...`, `<root>` being the folder that holds `usr/bin/msys-2.0.dll`, is turned back into `/...` or `#/...`; any other drive path such as `C:/...`, also after a `#`, is refused with a hint to drop the `/`; whitespace and control characters are refused, checked on the restored path; while the `open` call fails with `ERR_CONNECTION_REFUSED`, it repeats it every 0.5 seconds for at most 10 seconds, setting the viewport only once), `wait <ms>`, `screenshot <name>` (saves `<system temp>/factory-browse/<session>/<name>.png` and prints its path), `eval <expression>` (runs the expression inside a block, `{`, a line break, the expression, a line break, `}`, so each call has its own scope, and prints the backend's output unchanged; when that fails with `Illegal return statement`, it runs the expression once more as a function body, `(() => {`, a line break, the expression, a line break, `})()`, so a top-level `return` works), `click <selector>`, `focus <selector>`, `press <key>` (letters and digits, or such words joined by `+`, for example `Shift+Tab`) and `close`; when the backend resolves to a batch file that is an npm shim (`"%dp0%\<path>"` or `"%~dp0\<path>"` naming an existing `.js` or `.exe` file), it runs that target directly as an argument list (a `.js` one through the shim's `node.exe`, else `node` on `PATH`), with every argument unchanged; only when a batch file would still run (a shim it can't parse, or a `node` that is a batch file) does it refuse any argument holding `" & | < > ^ % !` or a line break (so every `eval`), before any backend call; it exits 0 on success, 1 when the backend can't be run or fails, and 2 on a usage or config error (that refusal included), always with one stderr line starting `factory_browse: `.
The finish nudge runs the checks fast for a builder about to finish with `python3 -B factory/bin/factory_nudge.py <job> [--again]`.
The limits recorder merges neutral usage-limit windows (JSON on standard input) into `factory/limits.json` and prints the status line: `python3 -B factory/bin/factory_limits.py < windows.json`.
The resume planner reads that snapshot and prints when the orchestrator should book its next `/factory run` (`<cron>\t<local time>\t<reason>`: a long window at 95% or more resets, else the short window resets, plus 3 minutes, else now plus 5 hours), with `python3 -B factory/bin/factory_resume.py`.
The adapter's finish hook, `factory/hosts/claude-code/finish_hook.py`, is what the rendered builder's finish hook runs: it reads the host's hook input on standard input, takes the job id from the builder's first prompt and calls the finish nudge.
The adapter's limits recorder translates the host's status-line JSON (standard input) into neutral windows for the limits recorder and prints its status line: `python3 -B factory/hosts/claude-code/limits_status.py < status.json`.
The render also copies the adapter's permission settings (`factory/hosts/claude-code/settings.json`) to `<target>/settings.json`, so `.claude/settings.json` is rendered too.
The updater merges a newer upstream factory into the project on a local branch `factory-update/<short>`, one status line per shipped file, makes the applied steps of the upstream changelog's new entries in the same commit and prints their manual steps and local-rule reminders, with `python3 -B factory/bin/factory_update.py [--ref REF] [--from URL] [--base SHA] [--check [--force]] [--pr]`; it first fetches `base_branch` from `origin` and refuses ("pull first") when HEAD is behind it. `--pr` then pushes the branch and opens a PR to the branch it started on. `--check` changes no file: it files the issue `Update the factory from software-factory` (no label) when upstream is newer than the pin committed on `origin/<base_branch>` and no such issue is open or closed for the same new commit, and skips when `factory/update.off` exists unless `--force`. `--request`, which a person's `/factory update` runs, compares the same way and changes no file: it files or picks the one update issue (counting only issues, open or closed, that have a job, carry the queue label or were opened by the operator), adds the queue label, ignores `factory/update.off` and ends with `UPDATE <n>` or `UPDATE none <reason>`.
The install guide `factory/INSTALL.md` (shipped at the same path) walks an installing agent through Check, Copy, Adapt, Verify and Hand over, first through its New project path (bootstrap, starter files with a checks-script skeleton, checks after the first push and seeding the queue) when the folder is empty or the repository has no commits, and carries the shipped/project-owned rules and the checks, rerun and changelog contracts; the adapter's host-specific steps are in `factory/hosts/claude-code/install.md`. Its Copy step is the install tool, which fetches one upstream commit into the project, copies every manifest path from it unchanged (staged with its mode), merges the shipped allowlist into an existing permission settings file, adds a failing placeholder `factory/checks.sh`, creates and stages an empty `factory/local/.gitkeep` when it is missing (created, not shipped) and writes the pin `factory/UPSTREAM` last; it prints `clash <path>` and exits 1 when a shipped path, the checks script or the pin exists, and refuses unsafe entries with exit 2, writing nothing either way: run `python3 -B factory/bin/factory_install.py [--from URL] [--ref REF]` from the project root.
The changelog parser `factory/bin/factory_changelog.py` turns changelog text into entries (PR number, manual steps, applied steps, malformed applied-step lines) for the updater; it does no I/O.
The unattended runner, which the OS scheduler starts, runs one headless `/factory run` through the active adapter's declared headless command (H13) under the lock `factory/logs/unattended.lock`, logging to a new `factory/logs/unattended-<YYYYMMDD-HHMMSS>.log`; it exits 0 without a run when the restart off-switch `factory/resume.off` exists, pulls `base_branch` fast-forward only first, and `FACTORY_HOST_CLI` replaces the host CLI program (the test seam), with `python3 -B factory/bin/factory_unattended.py`.

## Conventions

- Every product tool behavior has a test that never touches real job folders,
  the host's real run records or the real forge: substitute a fake forge and a
  fake host adapter. Only the adapter's own conformance tests use host-format
  fixtures, in a temporary host home.
- Outside the host adapter's folder, product files name no host, model vendor,
  model or host tool (constitution XIII). Tools are named by class and models
  by tier.
- Tools and tests write nothing into the workspace beyond source files (no
  caches, no bytecode).
- Tools fail with one line on stderr and a non-zero exit, never a stack trace.
- Text files use LF line endings, on every OS (`.gitattributes` enforces it).
  Tools write `\n`, never `\r\n`: in Python, open text files for writing with
  `newline="\n"`, because the default writes CRLF on Windows. Every entry
  point (a `.py` file with a main block directly in `factory/bin/`,
  `evals/bin/` or an adapter's folder) starts its main block by reconfiguring
  standard output and standard error to UTF-8 with `newline="\n"`;
  `tests.test_entry_point_newlines` checks it.
- Every new shipped file is added to the shipping manifest in the same PR. A
  change that installed projects must act on
  gets a changelog entry: `### Applied steps` for a new permission allowlist
  entry or ignore line, which the updater makes, and `### Manual steps` for
  anything else. Head a new entry `## #PRNUM: <title>`; the factory numbers it
  when it opens the PR (spec 021 FR-009).
- When an implementation decision isn't settled by the specs or this file,
  record it in `docs/decisions/NNNN-<slug>.md` (context, decision,
  consequences), and list it in your build report. `NNNN` is the number of
  the issue your job builds, padded to four digits (issue #7 →
  `0007-<slug>.md`), never "the next free number": jobs run side by side, so
  two of them would pick the same one. Put all of one job's decisions in its
  one record. To refer to another record, use its number (`ADR 0005`).

## Software factory

`/factory run` builds every open GitHub issue labeled `factory` through
intake → spec → build → gate → review → approve, one PR per issue. State is in
`factory/jobs/` (gitignored), and the Job Ledger
(`factory/bin/factory_ledger.py`) is its only writer. Checks:
`factory/checks.sh`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too, so exclude `.worktrees/` in its
config.
