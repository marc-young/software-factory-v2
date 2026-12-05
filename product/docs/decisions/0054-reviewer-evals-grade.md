# 0054: Reviewer evals: grade the saved reviews

## Context

Spec 023 User Story 3 grades the reviews the reviewers saved for the
prepared eval cases (ADR 0053): one row per case and reviewer, one summary row
per reviewer and model, cost from the run records, and a comparison with a
committed baseline that `--save` rewrites. Grading is keyword matching only
(FR-001), and an eval job is not a factory job (FR-004). The spec doesn't
settle the tool's name, the baseline's path and format, how a review's
findings are read, how an unusable review counts, which runs a row's cost
comes from, how unknown costs show, the comparison's wording, or how the
tool shares the Ledger's cost and verdict rules.

## Decision

1. **Tool.** `product/evals/bin/eval_grade.py` (`evals/bin/eval_grade.py` at
   promotion), after `specs/README.md`'s `evals/bin/{prepare,grade}` and
   `eval_prepare.py`. Usage `eval_grade.py [--save]`. It exits 1 for no
   prepared cases, a bad argument, an unreadable prepared case, case or eval
   job, a configuration or adapter that can't be loaded and a failed save, as
   US3 scenario 5 says (unlike `eval_prepare`'s exit 2). `main()` takes
   `eval_prepare.main`'s seams plus `baseline` and `adapter`; the default
   baseline is `<cases root>/baseline.json`, so a test that passes its own
   cases root never reaches the real one.
2. **Baseline.** `product/evals/reviewers/baseline.json`, a plain file in the
   cases root, which `eval_cases` and `eval_prepare` already ignore. UTF-8
   JSON, indent 2, sorted keys, LF and a trailing newline:
   `{date: YYYY-MM-DD, commit: <full HEAD>, cases: [<sorted names>],
   reviewers: [{reviewer, model, definition_sha256, cases, caught, missed,
   false_alarms, no_review}]}`, one entry per summary row in summary order.
   `definition_sha256` is the SHA-256 of the bytes of
   `factory/agents/reviewer-<r>.md`, the portable definition. `model` is the
   model as the grade shows it (the adapter's short name). JSON is the
   smallest format the standard library reads and writes.
3. **Findings items.** The `## Findings` section runs from that heading to the
   next `## ` heading or the end of the review. An item starts at a line
   matching `^\s*\d+[.)]\s` and runs to the next one, continuation lines
   included; text before the first item (such as `None.`) is no item. A
   finding is matched when one item contains, ignoring case and with `\` read
   as `/`, the finding's `file` or its base name, and at least one keyword.
   One item may match several findings. Caught needs verdict `CHANGES` and
   every finding matched.
4. **No review.** A missing review, one that isn't UTF-8 or one whose first
   line isn't `VERDICT: PASS` or `VERDICT: CHANGES` has verdict `-` and
   result `no review`: the reviewer saved nothing usable, and the Ledger
   calls such a file `invalid`, not a verdict.
5. **Run matching.** A row's runs are those whose agent is `reviewer-<r>`,
   whose first prompt holds `Job folder: <eval job dir>/` (the Ledger's tie),
   and whose `start` is no earlier than the eval job's `job.json`
   modification time (cut to milliseconds, as run times are). Folder numbers
   are reused after `--clean`, so without the time filter an earlier eval
   session's runs would be counted. Saving a review doesn't rewrite
   `job.json`, so the filter keeps the current reviewer's run. The run log is
   read for the repository root, where the orchestrator and the reviewers it
   spawns run.
6. **Unknown cost.** A row's cost is `n/a` when the adapter has no run records
   (H8), when no run matches, or when a matched message's model has no price.
   One missing price never fails the grade. A summary cost adds the known
   costs and gets a `*` when some are `n/a` (`$1.23*`, or `n/a*` when none is
   known); then the table ends with
   `* some costs are unknown (n/a) and left out of the total`.
7. **Comparison wording.** `vs baseline: caught ±n, missed ±n, false alarms
   ±n, definition same|changed, model same|<old> -> <new>, cases
   same|<old> -> <new>`, deltas now minus baseline, `+0` for zero. A reviewer
   with no entry gets `vs baseline: <r> is not in the baseline`. A baseline
   that can't be read or has the wrong shape prints
   `eval_grade: warning: <path>: can't be read: <reason>` and no comparison
   lines, and the grade still exits 0. `--save` overwrites it.
8. **Model change.** The entry compared is the one with the same reviewer and
   model. When there is none, it is the reviewer's first entry, and the line
   shows `model <old> -> <new>`: comparing one reviewer across models is what
   the line's model field is for.
9. **Ledger helpers.** The tool imports `factory_ledger` for its pure helpers
   only (`VERDICTS`, `first_line`, `tied`, `message_cost`, `Refusal`,
   `record_time`, `file_mtime`), so a verdict, a tie and a price are read
   exactly as the Ledger reads them. It never calls a Ledger command
   (`main`, `move`, `review`, `sync`), and a test checks that with `ast`. It
   reuses `eval_prepare` for the record file, the configuration, the
   repository root, the eval root default and the argument parser.

## Consequences

- One `eval_grade.py` run compares a reviewer change with the baseline
  (023 SC-001); committing the file `--save` wrote makes it the new baseline.
- The orchestrator's `/factory eval reviewers` step 5 runs the tool when it
  exists and relays its output, and never passes `--save`.
- A change to the Ledger's verdict, tie or pricing rules changes the grade's
  too.
- The repository has no cases yet, so no `baseline.json` is committed.
- Nothing under `evals/` ships, so the manifest and changelog are unchanged.
