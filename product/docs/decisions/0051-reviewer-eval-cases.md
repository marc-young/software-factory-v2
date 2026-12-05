# 0051: Reviewer eval cases: format and check

## Context

Spec 023 User Story 1 defines reviewer eval cases: one folder per case with
its fields, a patch and the job's spec, plus a check that every case's JSON is
well formed and every patch applies at its base. The spec lists the fields but
not their names, nor where the cases and the validator live in the rebuild,
how strict the shape is, or how the patch check avoids touching the working
tree. A rebuilt factory starts with no cases. Stories 2 (prepare and run) and
3 (grade) are later issues.

## Decision

1. **Names.** A case holds `case.json`, `patch.diff` and `spec.md`. The keys
   are `source_job`, `base`, `risk`, `surfaces`, `reviewers`, `expect` and
   `findings`, each finding having `file` and `keywords`. They follow the
   spec's wording.
2. **Location.** The cases root is `product/evals/reviewers/`, and the
   validator is `product/evals/bin/eval_cases.py`, not `product/factory/bin/`:
   eval tools never ship, and story 2's `prepare` can import it. At promotion
   they become `evals/reviewers/` and `evals/bin/`. Only subfolders of the
   root are cases, and a missing root means no cases.
3. **Strict shape.** Unknown keys are rejected, to catch typos in hand-written
   cases, and a `PASS` case may not list findings (absent or empty only).
   Lists of surfaces and reviewers must hold distinct names.
4. **Pinned base.** `base` must be 7 to 40 hexadecimal characters and resolve
   to a commit, so cases stay reproducible.
5. **Vocabularies.** The validator takes the known risks, surfaces and
   reviewers as parameters. `vocabularies(config)` derives them from the
   shipped `product/factory/config.json` only (risks from `routing`'s keys,
   surfaces from `surface_reviewers`' keys, reviewers from every entry of
   both), not merged with a local config: cases describe the factory's own
   routing tables.
6. **Control cases.** A folder whose name ends in `-control` must expect
   `PASS`. This is the one part of the naming rule that can be checked; real
   miss folder names have no pattern, and the no-hint rule for planted bugs is
   documented only.
7. **Patch check.** The validator reads the base tree into a temporary index
   file in the system temp folder (`GIT_INDEX_FILE`, `git read-tree <base>`)
   and runs `git apply --cached --check` against it, so the working tree, the
   real index and every ref stay untouched. An unknown base, a patch that
   doesn't apply and a git that can't start are problems, never a traceback.

## Consequences

- `tests.test_eval_cases` runs the validator on the repository's cases with
  the config's names; it passes with no cases and lists every problem, one
  line each, prefixed by the case's folder name.
- A case author who misspells a key or a name gets a problem instead of a
  silently ignored field.
- Adding a risk level, surface or reviewer to the config makes it valid in
  cases with no validator change. Removing one invalidates the cases that use
  it.
- Story 2's `prepare` can reuse `validate()` and `vocabularies()` before it
  builds an eval root.
