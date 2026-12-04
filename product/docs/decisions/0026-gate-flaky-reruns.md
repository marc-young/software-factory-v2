# 0026: The Gate reruns flaky tests

## Context

Spec 005 User Story 5 has the Gate rerun the tests the checks name through
the project's optional rerun script, `factory/rerun.sh`, before it fails a
round, and record a flaky pass with a `FLAKY:` header that measurement
(spec 008) reads as a JSON array. The checks name their failing tests in the
file `FACTORY_FAILED_TESTS` points to (spec 022 FR-006 and FR-007). ADR 0022
set the record, the log and the order they are written in; ADR 0025 set the
shared checks-mode rule, whose `rerun` caller always gets `full`. The specs
leave open where the failed-tests files live, how names are cleaned up, how
a broken rerun result is read, which line is a test's "first failure", the
exact wording of the new lines, and whether `## Reruns` appears when no
rerun could have run.

## Decision

1. **Temporary files in the system temporary folder.** Every checks run and
   every rerun attempt gets a new empty file from `tempfile.mkstemp`, and
   `FACTORY_FAILED_TESTS` set to its path (with forward slashes) in a copy of
   the caller's environment, replacing any value the caller had. The Gate
   removes the file once it has read it, also when the script failed,
   removed it, or put a folder in its place, and when starting the script
   raised an error. The workspace and the job folder get nothing new.
2. **Names are cleaned up.** The file is read as UTF-8 with replacement, one
   name per line, stripped of surrounding whitespace (`\r` included), blank
   lines skipped and later duplicates dropped, so the order is the order of
   first mention. A missing file (or anything but a file) reads as no names.
   The 1-to-20 limit counts distinct names.
3. **A broken rerun fails closed.** An attempt's named tests still fail and
   the others passed. When it names none of its tests, they all passed on
   exit 0 and all still fail otherwise. A rerun that exits 0 but names some
   of its tests counts those as still failing, because 022 FR-007 says the
   script exits non-zero when any test fails, and the Gate is a security
   surface. Names outside the attempt's tests are ignored.
4. **The first failure line** is the first line of the first checks run's
   output that contains the test name as a plain substring, stripped and cut
   to 200 characters, or `(not in the log)`. The reruns' output describes the
   reruns, not the first failure.
5. **Wording.**
   - Record line 3: `FLAKY: ` and `json.dumps` of every named test, only on a
     flaky pass.
   - Summary, last line: `- Flaky tests: <t1>, <t2> (passed after <n> rerun
     attempt(s)).`, with `attempt` for 1 and `attempts` for 2.
   - Printed line: `GATE: PASS (flaky: <t1>, <t2>; <n> rerun attempt(s))
     <job>/round-<N>/checks.md`. A FAIL after reruns prints the US1 line,
     `checks exited <code>`.
   - `## Reruns`, after `## Protected paths` and before `## checks.sh`: a
     `Tests:` list of `- <test>: <outcome>; first failure: <line>`, with
     `passed on rerun <k>`, `still failing` or `not rerun`, then an
     `Attempts:` list of `- Rerun <k>: exit <code> after <s> seconds: <tests>`,
     or `- None: <count> tests named, more than 20.`
   - Log: the first run's output, then for each attempt a line
     `===== rerun <k>: <t1>, <t2> =====` and its output. The log is still
     written before the record (ADR 0022 decision 8).
6. **`## Reruns` only when a rerun could have run.** It appears when the Gate
   reran, or when every other condition held but more than 20 tests were
   named. Without the rerun script, without names, or with a protected path
   changed, the record, log, printed line and exit code are exactly as in
   US1, even with more than 20 names.
7. **Exit 0 checks that still wrote names are a plain pass**, with no reruns
   (FR-009 passes a round whose checks exit 0).
8. **One module.** The reruns live in `factory_gate.py`: `run_checks` takes
   the script's arguments and owns the failed-tests file for both the checks
   and the reruns, and small pure helpers (`read_names`, `still_failing`,
   `first_failure`) judge the results. The rerun environment comes from
   `checks_mode("rerun", ...)` (ADR 0025). Only the main checkout's
   `factory/rerun.sh` ever runs; a branch that adds or edits one fails as
   factory-owned and gets no reruns.

## Consequences

- A test that fails once and passes on a rerun no longer costs a round, and
  measurement can count the `FLAKY:` headers.
- A rerun script that breaks its contract can only fail a round, never pass
  one.
- A branch cannot reach a flaky pass while it touches a protected path.
- The merge gate (spec 007) can reuse `rerun` and the helpers when it is
  built; the attempt count and the 20-test limit are constants, not
  configuration.
