# 0052: Predictions ledger (the rules report)

## Context

Spec 020 User Story 1 asks for a rules report: for each applied local rule
(a `<!-- factory-rule: <id> -->` marker that 019's `apply` writes, ADR 0050),
compare its diagnosis's prediction with what happened after the rule was
committed. The spec gives the output lines, the statuses and FR-001 to FR-004,
but names no command and leaves open where the report lives, how numbers are
printed, which jobs count, which files hold markers and how failures behave.
Spec 016 says the orchestrator prints the report at the end of a run when a
marker exists.

## Decision

1. **The report is `factory_diagnosis.py rules`.** The diagnosis tool owns
   diagnoses, the prediction regex and the rule marker, and already imports
   health; health can't import it back. The tool is already shipped and
   allowlisted, so installs need no applied or manual step. Plain health and
   `--json` stay untouched. `rules` takes no arguments or options: any is a
   usage error (exit 2). `main` gains an injectable `adapter`, as health's has.
2. **Counting reuses health.** Events come from `factory_health.job_events`,
   read with `read_window` over every job folder with an agent-run log
   (`factory_health.log_jobs`, which `window_jobs` now also uses), ignoring the
   health window. Only events of the predicted (who, kind) with a time strictly
   later than T count; events without a parseable time don't. Merged health
   fixes are not applied: T already marks where the rule's effect starts.
3. **T is the committer time of the oldest commit that changed the marker's
   count under `factory/local/`**, the first line of
   `git log -S<marker> --reverse --format=%cI -- factory/local`. In HEAD's
   history the first such commit is the one that added it, so a marker that
   was removed and added again starts at its first addition. With no such
   commit, or no commit at all, the rule is `uncommitted`. Times parse with
   `factory_health.parse_time`.
4. **Markers come from `factory/local/*.md` only** (top level), because
   `apply` writes them only there. A line counts when its stripped text is
   exactly the marker with an id that has no whitespace. Ids are listed once,
   sorted.
5. **A diagnosis is read leniently.** Only the header lines up to the first
   blank line and the `## Prediction` section are read; the rest need not pass
   `load`'s full checks, so an unrelated formatting problem doesn't hide a
   rule. An id with a path separator, `.` or `..`, or a missing file is
   `no-diagnosis`. An unreadable or non-UTF-8 file, a bad or missing PATTERN,
   a missing Prediction section, a first line that isn't the prediction, a
   prediction for another pattern, n < 1 or a rate or target that isn't a
   finite number is `no-prediction`. Precedence: `no-diagnosis`,
   `no-prediction`, `uncommitted`, then the counted line.
6. **Numbers print with three decimals** (`0.400`), the precision of health's
   `rate`. The status compares the unrounded rate with the target: `ok` at or
   below, `missed` above, `too-few-runs` with fewer than n runs (`-` as the
   rate with none).
7. **Failures are one line, exit 1:** git missing or the root not a work tree
   (checked only when a marker exists), an unreadable or non-UTF-8
   `factory/local/*.md` file, a configuration or adapter problem, or an
   unreadable agent-run log. The forge client is never built on this path.
8. **The orchestrator runs the report** at end of run step 3 when a marker
   exists, relays its output and reports a failure in one line. Its "Steps
   that later specs build" section now names only the update check.
9. **Factory-scope fixes (filed issues) aren't checked yet** (FR-004). The
   tool's docstring and `AGENTS.md` say so.

## Consequences

- An operator sees, per applied rule, whether its prediction held, from files
  and git alone.
- A rule whose diagnosis file was deleted shows `no-diagnosis`; diagnoses are
  gitignored (019 FR-006), so the report works only in the checkout that keeps
  them.
- A history rewrite that changes committer times moves T.
- Checking factory-scope fixes needs a later change.
