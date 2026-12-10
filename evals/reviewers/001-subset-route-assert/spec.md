# Smoke tests for factory/bin/job and factory/bin/route

> Issue #3: Add smoke tests for factory/bin/job and factory/bin/route

## Summary
- Add standard-library `unittest` smoke tests under a new `tests/` folder for the offline commands of `factory/bin/job` and `factory/bin/route`.
- The tests copy `factory/bin/` and `factory/config.json` into a temp tree and run the copies as subprocesses, so they never touch real jobs, the repo, git or GitHub.
- `factory/checks.sh` already runs `tests/test_*.py`, so the gate picks the tests up with no changes to the checks.
- Following intake's rescope: anything that needs `gh`, the network or real worktrees is out, and the scripts stay unchanged.
- A one-line INSTALL.md update says not to copy `tests/` into a user's project.

## Context
- `factory/bin/job` (Python, no extension) is the only writer of `factory/jobs/<id>/job.json`. It finds everything relative to its own path: `REPO = Path(__file__).resolve().parents[2]`, `FACTORY = REPO / "factory"`, `JOBS = FACTORY / "jobs"`, and it reads `FACTORY / "config.json"` at import. The relevant offline behaviour:
  - `main()`: no arguments or `-h`/`--help` prints the module docstring (it contains `Usage:`) and exits 0. Unknown commands or wrong argument counts go to `die("bad arguments: ...")`, which prints `job: ...` to stderr and exits 1.
  - `load()` calls `die(f"no job {job_id}")` when `<JOBS>/<id>/job.json` is missing. `resolve()` with a numeric argument dies with `no job for issue #<n>`. `load()` also creates `<job dir>/.lock`.
  - `sync()` parses the `KEY: value` header of `intake.md` (up to the first blank line) into `job["intake"] = {decision, rescoped, risk, surfaces}`. Surfaces are comma-split, stripped, with `none` dropped. It also sets `cost_usd` from `cost_usd()`, which reads transcripts under `$CLAUDE_CONFIG_DIR/projects/...`. A missing folder gives 0.0. `job sync <id>` saves the result.
  - `cmd_summary()` prints a header row (`job  issue  stage ...`), one row per job, then a line starting `total $`.
  - `advance()` raises `Refused` for an illegal transition (`"<id>: intake → build is not a legal transition"`) before doing anything else. For `intake → spec` it checks `DECISION == ACCEPT` (`"intake.md says DECISION: ..., not ACCEPT"`) before any `comment()`/`gh` call. `main()` turns `Refused` into `job: <msg>` with exit 1, and `job.json` is not saved.
  - On Windows both scripts re-run themselves with `PYTHONUTF8=1` (top of each file). That works transparently under a subprocess.
- `factory/bin/route` uses `FACTORY = Path(__file__).resolve().parents[1]` and calls `job` through `[sys.executable, FACTORY/"bin"/"job"]`: first `job sync <id>`, then `job agents <id> <json>`. `cmd_agents` in `job` requires `stage == "intake"` and `intake.decision == "ACCEPT"`. Reviewers = `config["routing"][risk]` merged (`dict.update`) with `config["surface_reviewers"][s]` for each surface. Errors print `route: <msg>` and exit 1: wrong arg count (`usage: route <job-id>`), `job["intake"]` empty (`<id> has no intake.md`), unknown risk (`risk '<r>' isn't in config.json routing (...)`).
- `factory/config.json`: `routing` has `low`, `medium`, `high`; `surface_reviewers` has `ui` and `security`.
- `factory/checks.sh` runs `PYTHONDONTWRITEBYTECODE=1 "$PY" -m unittest discover -s tests -t .` when `tests/` exists. No `tests/` folder exists today. Python here is 3.14.
- A real `job.json` shape is in `examples/jobs/001-add-a-subtract-function/job.json`. A fresh job as `cmd_create` writes it has: `id, issue, title, issue_url, pr, pr_url, branch, worktree, stage ("intake"), round (0), round_limit, intake (null), agents (null), gate (null), reviews ({}), cost_usd, started, ended`.
- `.gitattributes` forces LF for `*.sh` and `factory/bin/*`. `.gitignore` ignores `/factory/jobs/` and `/.worktrees/`.
- `INSTALL.md` (section "1. Copy") lists the files to copy into a project and then says "Don't copy `README.md`, `DESIGN.md`, `INSTALL.md`, `LICENSE`, `examples/` or `docs/`."
- The worktree has no `AGENTS.md` or `CLAUDE.md`.

## Requirements
1. Add a `tests/` folder at the repo root with an empty `tests/__init__.py`, so `python -m unittest discover -s tests -t .` imports the tests as the `tests` package.
2. Add test modules named `tests/test_*.py` (for example `tests/test_job.py` and `tests/test_route.py`, or one module that covers both scripts). Use only the standard library: `unittest`, `subprocess`, `tempfile`, `shutil`, `json`, `os`, `sys`, `pathlib`. No mocking framework, no new dependency, no `requirements` file.
3. Hermetic fixture for each test (or test class, as long as tests stay independent):
   - Create a temp directory `<tmp>` with `tempfile`. Copy the repo's `factory/bin/` to `<tmp>/factory/bin/` and `factory/config.json` to `<tmp>/factory/config.json`. Find the repo root from the test file's own path (`Path(__file__).resolve().parents[1]`), not from the working directory.
   - Create fixture jobs under `<tmp>/factory/jobs/<id>/` (a `job.json` in the fresh-job shape above, `stage: "intake"`, `round: 0`, `intake: null`, `agents: null`, plus an `intake.md` where the case needs one).
   - Run the copied scripts as `[sys.executable, <tmp>/factory/bin/<script>, ...]` through `subprocess.run(..., capture_output=True, text=True)`, with an env that is a copy of `os.environ` plus `CLAUDE_CONFIG_DIR` set to a separate empty temp folder.
   - Delete all temp folders afterwards, also when a test fails (`addCleanup` or `tearDown`, or `TemporaryDirectory`).
   - Nothing is written into the repo or the worktree. The tests never read or write the real `factory/jobs/`.
4. Cover `factory/bin/job`:
   a. `--help` and no arguments: exit 0, stdout contains `Usage:`.
   b. Bad arguments (for example `job bogus`, or `job sync` with no id): non-zero exit, stderr starts with `job:` and contains `bad arguments`.
   c. Unknown job id (for example `job sync 999-nope`): non-zero exit, stderr contains `no job 999-nope`.
   d. `job sync <id>` on a fixture whose `intake.md` header is `DECISION: ACCEPT`, `RISK: medium`, `SURFACES: ui, security`, `RESCOPED: no`: exit 0. The saved `job.json` then has `intake == {"decision": "ACCEPT", "rescoped": false, "risk": "medium", "surfaces": ["ui", "security"]}`. A second case with `SURFACES: none` gives `surfaces == []`.
   e. `job summary`: exit 0, stdout contains the fixture job id and a line starting with `total $`.
   f. `job advance <id> build` on an `intake` job: non-zero exit, stderr contains `not a legal transition`, and `job.json`'s `stage` is still `intake`.
   g. `job advance <id> spec` on an `intake` job whose `intake.md` says `DECISION: REJECT` (or `NEEDS-INFO`): non-zero exit, stderr contains `not ACCEPT`, and `stage` is still `intake`.
5. Cover `factory/bin/route`:
   a. `route <id>` on an ACCEPTed fixture (`RISK: medium`, `SURFACES: ui, security`): exit 0. `job.json`'s `agents.reviewers` equals the expected dict, built in the test from the copied `config.json`: `dict(config["routing"]["medium"])` updated with `config["surface_reviewers"][s]` for `ui` and `security`. Don't hardcode model names. Also add a case with `SURFACES: none` where `reviewers` equals the risk's routing entry alone.
   b. Wrong number of arguments (none, and two): non-zero exit, stderr starts with `route:`.
   c. A job with no `intake.md`: non-zero exit, stderr contains `route:` and `has no intake.md`.
   d. An unknown risk (for example `RISK: extreme`): non-zero exit, stderr contains `route:` and `isn't in config.json routing`.
6. Leave `factory/bin/job`, `factory/bin/route`, `factory/bin/gate`, `factory/checks.sh` and `factory/config.json` unchanged.
7. In `INSTALL.md`, add `tests/` to the "Don't copy ..." sentence after the copy list, since these tests cover the reference factory, not the user's project.

## Acceptance criteria
1. `tests/__init__.py` exists and at least one `tests/test_*.py` exists. Verify: `ls tests/`.
2. Run from the worktree: `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -t . -v`. It exits 0 and lists test methods for every case in Requirements 4a-4g and 5a-5d (read the test names and bodies to match each one).
3. The tests leave no trace. Run `git status --porcelain --ignored` in the worktree, and `git status --porcelain --ignored factory/jobs` in the main checkout, before and after the command in criterion 2. The output is the same both times: no new `factory/jobs/` entries, `.lock` files or `__pycache__` folders.
4. The tests use the copied tree. Grep the test files: each subprocess call runs a script path under the temp directory, through `sys.executable`, and the env sets `CLAUDE_CONFIG_DIR`. No call runs `gh` or `git`.
5. The route test builds the expected reviewers from the copied `config.json`. Grep the route test: it shows no model names (`haiku`, `sonnet`, `opus`) as literals.
6. The assertions check behaviour, not only exit codes. Read the tests: 4d asserts the whole parsed `intake` dict from the saved `job.json`, 4f and 4g assert both the non-zero exit and the unchanged `stage`, and 5a asserts that `agents.reviewers` equals the expected dict.
7. `git diff origin/main --stat` shows only new files under `tests/` and a change to `INSTALL.md`. Nothing under `factory/` changes.
8. `INSTALL.md`'s "Don't copy" sentence mentions `tests/`. Verify: `grep -n "Don't copy" INSTALL.md`.

## Out of scope
- Tests for `job queue`, `create`, `merge`, `feedback`, `reject`, `agents` called directly, or any `advance` path that reaches `gh`/`git` (including legal transitions such as `intake → spec` with ACCEPT).
- Tests for `factory/bin/gate` or `factory/checks.sh`.
- Mocking `gh`/`git` (fake executables on `PATH`, `unittest.mock` patching of imported modules), and importing the scripts as modules. The tests run the scripts as subprocesses only.
- Any change to `factory/bin/*`, `factory/checks.sh` or `factory/config.json` (the last two are protected paths), even to make the scripts easier to test.
- Third-party test tools (pytest, coverage), CI config, or a requirements file.
- Tests for `cost_usd()` with fake transcripts.
- Other doc rewrites beyond the one INSTALL.md sentence.

## Assumptions
- One empty `tests/__init__.py` is added so that `discover -s tests -t .` imports reliably. This is the standard layout for that command.
- `job summary` with an empty `CLAUDE_CONFIG_DIR` prints `total $0.00`. The test checks the line starts with `total $` rather than the exact amount, to stay robust.
- `job sync` with an unknown id is the case for "unknown job id". It fails in `load()`, so every command behaves the same way.
- INSTALL.md gets `tests/` in its "Don't copy" list. This repo is the reference factory that users copy from, and these tests test the reference itself.
- One temp tree per test, not one per class. It costs a few file copies and keeps the tests independent (`job sync` and `route` write `job.json`).
- Copying the whole `factory/bin/` (including `gate`) is fine. `route` needs `job`, and copying the folder is simpler than picking files.
