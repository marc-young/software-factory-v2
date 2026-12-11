# 0142: Run the test modules in parallel in the checks script

## Context

Issue #142 asks the checks to run the test modules in parallel. In one
process the suite took 515 to 640 seconds, and every round runs it twice (the
builder's finish nudge and the Gate). The factory's job 009 could not change
`factory/checks.sh`, which is protected, so it moved the parallel run into the
`tests` package (`tests/__init__.py` and `tests/parallel.py`). That put the
logic that decides the Gate's tests verdict into files any job can change.
The job was rejected, and this change was made directly. Issue #145 asks
intake to catch such requests.

## Decision

1. **The runner lives in `factory/checks.sh`**, as Python embedded in the
   script, so it stays protected: no job can change how its own round is
   judged. The `tests` package is unchanged, and
   `python3 -B -m unittest discover -s tests -t .` still runs the whole suite
   in one process.
2. **One process per module.** Each `tests/test_*.py` runs as
   `python -B -m unittest tests.<module>` from the working directory, with
   `PYTHONDONTWRITEBYTECODE=1` and standard input closed, at most
   `FACTORY_TEST_WORKERS` at a time (default: the CPU count). Separate
   processes keep the modules' global state apart.
3. **Slow modules first.** The script's `SLOW` list (`test_update`,
   `test_gate`, `test_next`, `test_ledger_merge`) starts first, then the rest
   in name order. It is kept by hand from the seconds on the `ok` lines.
4. **Deterministic output.** Nothing is printed until every module has
   finished. Then come an `ok tests.<module> (<n> tests, <s>s)` line per
   passing module in start order, a `==== FAILED tests.<module>` block with
   each failing module's full output (unittest's `FAIL:` and `ERROR:`
   headers unchanged), `Ran <total> tests`, and last
   `tests: failing modules: ...`, which the Gate record's tail shows. A
   module that exits non-zero or reports `Ran 0 tests` fails.
5. **`FACTORY_TEST_WORKERS=1`** runs the old single-process command. Any
   value other than a positive decimal integer stops the checks with one
   line on standard error and exit 2, before any test runs.

## Consequences

- With 20 workers on a 20-core machine, the tests step took 185 seconds
  instead of about 540. The slowest module (`test_update`) now sets the time.
- The runner has no unit tests of its own: it is embedded in a protected,
  project-owned script. It was checked by hand against demo modules that
  pass, fail, crash at import and contain no test.
- Installed projects are not affected: `factory/checks.sh` is project-owned
  and not shipped.
