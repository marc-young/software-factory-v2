# 0135: The spec governance check

## Context

Issue #135 asks the Gate to fail a round when a branch changes a file that a
spec governs without changing that spec, unless the job's build report gives
a reason no spec change is needed, and to keep the mapping from going stale:
every governed file exists, and every file under `factory/bin/` and
`factory/agents/` is governed. The answer on the issue settled two things: the
check applies only to this repository, not to installed projects, and this
job defines the build report's reason itself.

The Gate runs the main checkout's `factory/checks.sh` in the job's worktree,
and the finish nudge runs it in fast mode. That script is protected and
factory-owned, so a job can't add a step to it, and it already runs every
`tests/test_*.py`. The Gate and the nudge pass no job id to the checks.

## Decision

1. **A test module, not a tool.** The check is
   `tests/test_spec_governance.py`: its logic as plain functions, one test
   that runs it on this repository, and tests that run it on fake
   repositories. It runs wherever the tests run: the Gate, the nudge and a
   local `bash factory/checks.sh`. Nothing under `factory/` changes, so
   nothing ships, and there is no manifest or changelog change.
2. **The `**Governs**:` header line.** Each `specs/NNN-*/spec.md` has exactly
   one line `` **Governs**: `<path>`, `<path>` `` directly after
   `**Depends on**:`, with at least one repository-relative POSIX path. A path
   that is empty, absolute, has a backslash or a `..` component, or is listed
   twice is malformed. This is the one place a spec names code files
   (`specs/README.md` says so).
3. **The rules.** On every run: the declarations are well formed, every
   governed path exists, and every file git tracks under `factory/bin/` and
   `factory/agents/` has a governing spec. The diff rule takes
   `git diff --name-only --no-renames -z origin/<base_branch>...HEAD`
   (`base_branch` from the merged configuration), so only committed changes
   since the merge base count; uncommitted and untracked files never do. A
   changed governed file needs at least one of its specs in the same diff. A
   missing `origin/<base_branch>` fails the check instead of skipping it.
4. **The reason.** A line of the build report that starts with
   `No spec change needed:` and has non-empty text after it excuses the diff
   rule for the whole branch, and the check prints
   `spec governance: no spec change needed: <reason>` to standard error. It
   never excuses the format, staleness or missing-base failures, which guard
   the mapping itself. The line lives anywhere in `build.md`, because the
   builder's report template ships and was out of scope; `AGENTS.md`
   documents it.
5. **Finding the build report.** The check compares
   `git rev-parse --git-dir` with `--git-common-dir`, both resolved. When they
   differ, the root is a linked worktree: the main checkout is the common git
   folder's parent, the job id is the worktree folder's name, and the report
   is `<main checkout>/factory/jobs/<job id>/build.md`. In the main checkout,
   or when that file is missing, there is no report and no reason.

## Consequences

- A branch that changes a governed file must change a governing spec or say
  why not in its build report; the reason shows in the Gate's `checks.log`.
- A local developer in the main checkout has no way to give a reason, so they
  update the spec (or the check fails until they do).
- A branch can change `tests/test_spec_governance.py` itself, so constitution
  V ("a branch cannot change its own judges") is only partly met. The one
  judge a branch can't change, `factory/checks.sh`, is protected and out of
  scope; reviewers see any change to the test.
- The check only sees whether a spec was touched, not whether the change
  matches the code.
- A new file under `factory/bin/` or `factory/agents/` needs a `**Governs**:`
  entry in the same branch, and renaming or removing a governed file needs
  its spec's line updated.
