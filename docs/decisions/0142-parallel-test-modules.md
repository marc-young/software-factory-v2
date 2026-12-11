# 0142: Run the test modules in parallel

## Context

Issue #142 asks the checks to run the test modules in parallel: the suite
took 515 to 640 seconds in one process, and 187 seconds with 10 modules at a
time, on a 20-core machine. `factory/checks.sh` runs the suite with
`python3 -B -m unittest discover -s tests -t .`, but that script is protected
(`protected_paths`) and factory-owned, and the Gate fails a round whose diff
changes it. The Gate runs the main checkout's copy of the script with the
job's worktree as the working directory, so the `tests` package in the
worktree decides how the suite runs.

## Decision

1. **The parallel run lives in the `tests` package's `load_tests`.**
   Discovery with start directory `tests` imports the package and, when it
   defines `load_tests`, uses only what that returns. `tests/__init__.py`
   defines it and hands over to `tests/parallel.py` (not named `test*.py`, so
   discovery never loads it as tests). The script's existing command runs the
   suite in parallel without any change to the script, the Gate or the
   finish nudge.
2. **One process per module.** The suite it returns runs each
   `tests/test_*.py` as `python -B -m unittest tests.<module>` from the
   repository root, with `PYTHONDONTWRITEBYTECODE=1`, standard output and
   standard error captured together, at most `FACTORY_TEST_WORKERS` at a time
   (default: the CPU count). Separate processes keep the modules' global
   state (environment, working directory, patched modules) apart, as one
   process per suite does today.
3. **Output.** Nothing is printed until every module has finished; then one
   `ok tests.<module> (<n> tests, <seconds>s)` line per passing module, in
   the start order. Each failing module (non-zero exit, or `Ran 0 tests`) is
   one unittest failure headed `FAIL: tests.<module>` whose message is the
   module's output unchanged. unittest's `Ran N tests` counts the modules'
   tests. The last line of a failing run is
   `tests: failing modules: tests.<a>, ...`, from an exit handler, so the
   Gate record's tail always names them.
4. **`FACTORY_TEST_WORKERS=1`** returns the ordinary in-process suite (the
   documented `loader.discover` call from a package's `load_tests`), exactly
   as before. Any value other than a positive decimal integer stops the run
   with one line on standard error before any test runs.
5. **The slow list.** `SLOW_MODULES` in `tests/parallel.py` names the
   slowest modules (`test_update`, `test_gate`, `test_next`,
   `test_ledger_merge`), which start first so they don't finish last; names
   with no file are skipped. It is maintained by hand: when the seconds on
   the `ok` lines show a module has become one of the slowest, or stopped
   being one, a job updates the constant. No times are saved between runs.

## Consequences

- The suite's wall time drops to about the slowest module's time when there
  are enough cores.
- Loading one module by name (`python3 -B -m unittest tests.test_ledger`)
  never calls the package's `load_tests`, so single-module runs are
  unchanged.
- A module that crashes at import exits before its `Ran` line, so it adds no
  tests to the `Ran N tests` count, and fails.
- Installed projects are not affected: the `tests` package does not ship.
