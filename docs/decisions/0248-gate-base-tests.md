# 0248: The Gate runs the base branch's tests

## Context

Issue #248 asks the Gate to run the base branch's tests against the new code,
so a branch that rewrites an old assertion to match wrong behavior shows it.
The run has a price, needs a place with the project's dependencies, and can
fail for reasons that aren't bugs.

## Decision

1. **Cost.** The run is a second full checks run. It is opt-in
   (`test_changes.run_base_tests`, default `false`) and made only when the
   round's checks passed and the branch modified or deleted a test file. Its
   seconds are not gate machine time.
2. **Dependencies.** The run happens in a fresh temporary worktree, and the
   Gate installs and copies nothing into it. The checks must work from a clean
   checkout: untracked installs, such as a package folder, are not there.
3. **Noise.** The result never changes the verdict. An old test can fail
   because a shared helper changed, or because a check depends on the branch or
   the path: the temporary worktree is on a detached HEAD, in a folder outside
   the main checkout. So the code reviewer checks each failure against the
   spec.
4. **This repository's spec governance check** finds the build report by the
   worktree folder's name, and its diff rule compares commits. The temporary
   folder is therefore named for the job id, and restored, uncommitted files
   don't count. Confirmed by running the full checks, that check included, on
   a detached HEAD in a temporary worktree in a folder named for job 069: all
   passed.
5. **Restoring** uses one `git checkout` of the merge base, each path as a
   `:(literal)` pathspec.

## Consequences

- A project whose checks need an untracked install gets a failing base tests'
  section until its checks install what they need.
- A branch that modifies so many test files that their paths exceed the
  system's command line limit gets a `Not run:` line.
- A worktree that can't be removed (a process still holds it) is left in the
  system temporary folder, and the round goes on.
