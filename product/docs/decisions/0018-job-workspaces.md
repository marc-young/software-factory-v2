# 0018: Job workspaces: the reset, the ignore entry and cleanup

## Context

Spec 004 user stories 1 and 2 give each job its own workspace and remove it
when the job ends. Job creation already adds the worktree `.worktrees/<id>` on
`factory/<id>` at a freshly fetched `origin/<base>` (ADR 0017 point 7), and
leaves the later reset and the cleanup to this story. The spec says the
needs-info → intake and intake → spec moves put the workspace at a freshly
fetched `origin/<base>` again, that version control ignores the workspace
folder, and that cleanup runs after a terminal stage is saved, never raises,
prints at most one warning and is retried on every queue run. It leaves open
how the reset is done, how the folder is ignored, which paths cleanup trusts,
the warning texts, and the entry point a queue run calls. The queue run (spec
003 user story 1) and the moves to `merged` and needs-info → intake are not
built yet.

## Decision

1. **The reset.** `RESET_MOVES` in `factory_ledger.py` holds exactly
   `("intake", "spec")` and `("needs-info", "intake")`. `Move.run` resets the
   workspace for every pair in it, after all the move's checks pass and before
   anything is written. The reset resolves the workspace from the record,
   refuses unless it is on `factory/<id>` (so it never moves another branch),
   fetches `+refs/heads/<base>:refs/remotes/origin/<base>` and runs
   `git reset --hard refs/remotes/origin/<base>`. There is no `git clean`:
   nothing writes to the workspace before spec. A missing workspace, a wrong
   branch or a failed fetch or reset refuses the move with one line, and no
   job file changes. needs-info → intake stays "not supported yet"; it gets
   the reset as soon as it is enabled.
2. **The ignore entry is the repository's local exclude file.** Before the
   worktree is added, create runs `git check-ignore -q .worktrees/<id>` in the
   project root. When the path is not ignored, it appends `/.worktrees/` to
   the file `git rev-parse --git-path info/exclude` names (resolved against
   the project root), with LF line endings, first adding a newline when the
   file doesn't end with one. When the path is already ignored, by the
   project's ignore file or an earlier run, nothing is written. A tracked
   file is never edited, so the entry itself never shows up as a change. A
   failure here is a refusal that rolls the create back; the exclude line, if
   written, stays, because it is harmless and later creates need it.
3. **Cleanup uses the id-derived path.** `cleanup(project_root, job_id)` works
   only on `<project root>/.worktrees/<id>` and the local branch
   `factory/<id>`, never on the record's `workspace`, so a record that names
   another folder (even the main checkout) can't widen what it removes. It
   compares the path with `git worktree list --porcelain` as resolved paths.
   - Registered and present: `git worktree remove --force <path>`.
   - Registered but missing (a stale registration): the prune removes it.
   - Then `git worktree prune`, and `git branch -D factory/<id>` when the
     branch exists.
   - Not registered: an empty folder is deleted quietly; anything else is
     left alone with a warning.
   - No folder, no registration and no branch, or a project root that is not
     a git repository: nothing happens and nothing is printed.
4. **Warning texts.** Each is one line, with forward-slash paths:
   - `couldn't remove worktree <path> (<reason>); close any terminal, editor
     or file browser using it`, where `<reason>` is git's one-line error.
   - `<path> is not a registered worktree and is not empty; left it in place`.
   - `couldn't clean up job <id>: <error type>: <error>` for anything
     unexpected. `cleanup` catches every exception, so it never raises.
5. **A failed `worktree remove` keeps the branch.** `git branch -D` can't
   delete a branch that is checked out in a registered worktree, and the next
   run removes both.
6. **Cleanup on terminal moves.** After `move()` has saved a record in a
   terminal stage, it runs the cleanup and returns its warning with the
   record. `main` prints the usual `<id>: <stage> (round <n>)` line on stdout,
   exits 0, and prints a warning as one stderr line prefixed
   `factory_ledger: `. Today that is intake → rejected; moves to `merged` get
   it once they are enabled.
7. **The sweep.** `python3 -B product/factory/bin/factory_ledger.py cleanup`
   takes no arguments, loads no configuration and calls no forge. It runs the
   cleanup for every job folder whose readable record is in a terminal stage,
   in job-id order, and skips unreadable records and non-terminal jobs. It
   prints nothing on stdout and each warning as one stderr line prefixed
   `factory_ledger: `. It exits 0, even with warnings or a missing jobs
   folder; only an argument error exits 2.

## Consequences

- The queue run (spec 003 user story 1) calls `cleanup` on each run, so a
  worktree that couldn't be removed is retried until it goes (SC-001). The
  orchestrator relays the stderr warning (spec 016).
- A project gets the `/.worktrees/` exclude line on its first create, without
  install (spec 022); install may still add the entry to the project's ignore
  file, and then create writes nothing.
- The remote `factory/<id>` branch is not deleted; only the local one is.
- ADR 0017's note that the operator removes a stale `.worktrees/<id>` or
  `factory/<id>` by hand still holds for jobs whose folder was deleted:
  cleanup only covers jobs that have a record.
