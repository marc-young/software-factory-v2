# Changelog

Changes that installed projects must act on, newest first. Head each entry
`## #PRNUM: <title>`, with `### Applied steps` (permission allowlist entries
and ignore lines, which the updater makes) and `### Manual steps` (anything
else). The updater reads the entries newer than a project's pin.

## #PRNUM: Gate: run the base branch's tests against the new code

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.
- To have the Gate run the base branch's tests, set `"run_base_tests": true` inside `test_changes` in `factory/config.local.json`. It is off by default. It costs a second full checks run in a round whose checks pass and whose branch modified or deleted a test file, and it needs checks that work from a clean checkout (no untracked installs such as a package folder). It changes no verdict.

## #268: Builder, code reviewer and approver: justify every changed existing test

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #263: UI reviewer: check the longest allowed text, and overflow at desktop width too

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #256: Run summary: find the orchestrator's session when RUN <id> isn't the first output line

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #250: Gate: list changed, removed and skipped tests in the gate record

### Manual steps
- To have the gate record list test changes, add `test_changes` to `factory/config.local.json`. It takes exactly four keys: `paths` (glob patterns for your test files, matched like `protected_paths`), `test` (a regex for a line that defines a test, with the test's name in group 1), `skip` (a regex for a line that skips a test) and `assertion` (a regex for a line that asserts). Without it the record says `Not configured.`; a malformed value makes the Gate exit 2. It changes no verdict. An example for Python `unittest`: `"test_changes": {"paths": ["tests/test_*.py"], "test": "^\\s*(?:async\\s+)?def\\s+(test_\\w+)", "skip": "\\bskip(?:If|Unless|Test)?\\b|\\bexpectedFailure\\b", "assertion": "\\bself\\.(?:assert\\w+|fail)\\b"}`.

## #241: Orchestrator: add /factory update

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #239: Spec writer: check optional paths with the file-search tool

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #236: Builder host note: cover the file-tool refusals

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #228: The job store's moves and queue move to factory_moves.py

### Applied steps
- allow `Bash(python3 -B factory/bin/factory_moves.py:*)`
- allow `Bash(python -B factory/bin/factory_moves.py:*)`

## #220: Spec 008's run sections move to factory_runs.py

### Applied steps
- allow `Bash(python3 -B factory/bin/factory_runs.py:*)`
- allow `Bash(python -B factory/bin/factory_runs.py:*)`

## #219: The Ledger's job core moves to factory_jobs.py

### Applied steps
- allow `Bash(python3 -B factory/bin/factory_jobs.py:*)`
- allow `Bash(python -B factory/bin/factory_jobs.py:*)`

## #198: Browser tool: a builder lens, one scope per eval, and focus and press

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #187: Browser tool runs npm shim targets directly and takes page paths without `/`

## #186: Builder: check optional paths with the file-search tool

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #177: A browser tool for the UI and UX reviewers

### Applied steps
- allow `Bash(python3 -B factory/bin/factory_browse.py:*)`
- allow `Bash(python -B factory/bin/factory_browse.py:*)`

### Manual steps
- When the project's changes show up on a page, install `agent-browser` and put it on `PATH`: the UI and UX reviewers now look at pages only through `factory/bin/factory_browse.py`, which runs it.
- In a direct commit to the base branch, add an empty `factory/local/.gitkeep` if the `factory/local/` folder is missing, and remove any local addition that tells the UI or UX reviewer how to call a browser program.
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #166: Run summaries with the orchestrator's usage

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #167: Export a job as OpenTelemetry spans

### Applied steps
- allow `Bash(python3 -B factory/bin/factory_otel.py:*)`
- allow `Bash(python -B factory/bin/factory_otel.py:*)`

### Manual steps
- Nothing to do unless you want the export: it is optional and off by default. To turn it on, add `"otel_export": "<folder or http(s) URL>"` to `factory/config.local.json` on the base branch, then run `python3 -B factory/bin/factory_otel.py <job>`.

## #150: Builder host note: later rounds, existing files and waiting

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.

## #138: Builder host note: read before editing

### Manual steps
- Render the host-loaded files again after updating: `python3 -B factory/bin/factory_render.py`.
