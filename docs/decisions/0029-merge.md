# 0029: The Ledger's merge command

## Context

Spec 007 User Story 1 adds the only way the factory merges a job's PR: the
Ledger's merge operation syncs the branch with the base inside the job's
workspace, re-runs the Gate unless the FR-003 skip rule holds, pushes, marks
the PR ready and merges it on the forge. Every failure once the job is in
`merging` ends in `needs-human` (FR-004, 002 FR-007). Spec 005 FR-007 has a
merge-time Gate run write `merge-checks.md` and its log. The specs leave open
where those files go, the command's exit codes, the record written when the
Gate is skipped, how the forge merge is tied to the gated commit, what a
failed branch deletion does, how the Ledger reaches the Gate (the Gate
already imports the Ledger), and how the job lock is held while the checks
run.

## Decision

1. **Record location.** `merge-checks.md` and `merge-checks.log` go in the
   current round's folder, `round-<N>/`, next to `checks.md`, overwriting
   earlier ones. A merge-time run never writes `checks.md` or `checks.log`.
2. **One Gate code path.** `factory_gate.decide(caller, ...)` decides both a
   round (`gate`) and a merge-time run (`merge`); `gate()` and `merge_run()`
   are thin wrappers. The merge-time run takes `FACTORY_CHECKS` from
   `checks_mode("merge", gate_checks_mode)` and adds one `## Summary` line,
   `- Synced with origin/<base> before the merge.`, after the commit line.
   Protected paths, flaky reruns and the record format are unchanged.
3. **The skip record.** When the Gate is skipped, merge writes
   `merge-checks.md` as `GATE: PASS`, `COMMIT: <HEAD>`, a blank line,
   `## Summary` and one line naming all three conditions: the sync changed
   nothing, `round-<N>/checks.md` says PASS for this commit, and `merge_gate`
   is `changed` (or absent, which means changed). No log is written.
4. **Head guard.** `Forge.merge_pr(cwd, number, method, head)` runs the forge
   CLI's `pr merge <n>` with `--merge`, `--squash` or `--rebase` and
   `--match-head-commit <head>`, where `head` is `merge-checks.md`'s
   `COMMIT:`. The forge refuses to merge if the branch moved after the push.
   It never passes the CLI's branch-deletion option, and refuses a method
   outside the three or a head that is not a full hex sha before running
   anything. Before the merge, the Ledger also checks that the pushed remote
   branch equals that commit (SC-001).
5. **Branch deletion.** After the forge merged the PR, merge deletes the
   remote branch `factory/<id>` through `Forge.delete_branch`. When that
   fails but the remote branch is gone (the forge deleted it), nothing is
   said. When the branch is still there, it is one warning line on stderr
   and the job still moves to `merged`: the PR is merged and can't be
   undone, so this follows ADR 0021's after-the-fact policy rather than
   FR-004's escalation. The approver should confirm this reading.
6. **Exit codes.** 0 when merge reached `merged` or `needs-human` (a move was
   made; the printed line names the stage reached), 1 for a refusal before
   `merging`, 2 for a usage error such as an unknown job. A failure that
   happens while escalating (the escalation move itself refused) is 1.
7. **Refusals before merging.** Merge refuses, changing nothing, a job in any
   stage but `approve` or `merging`, a record with no integer `pr` or no
   round, a `merge_method` other than `merge`, `squash` or `rebase` (`merge`
   when absent; merge checks it itself, not the config loader), an
   unconfigured needs-human label, and a missing workspace. These checks run
   for a `merging` job too, because merge can't escalate without the label
   or work without the workspace. From `approve`, a forge error reading
   whether the PR is merged is a refusal; from `merging` it escalates.
8. **Already merged.** Merge first asks the forge whether the PR is merged.
   If it is, the job moves straight to `merged` (from `approve` or
   `merging`), with no sync, Gate, push, forge merge or branch deletion, and
   merge prints `<id>: merged PR #<n>`.
9. **Resume.** A `merging` job re-runs the whole flow from the start; nothing
   partial is trusted.
10. **Plain moves.** The plain `move` command refuses `approve -> merging`
    and `merging -> needs-human` with a line naming the merge command: those
    moves need merge's evidence (the `by_merge` flag) and reason. Merge's
    moves go through `make_move`, the same locked, evidence-checked move.
11. **Import cycle.** The Ledger imports `factory_gate` inside the function
    that runs the merge-time Gate, never at module top level. When
    `factory_ledger.py` runs as a script, it registers itself in
    `sys.modules` as `factory_ledger` first, so the Gate's own
    `import factory_ledger` finds this module and its exception classes
    instead of loading a second copy.
    Superseded by ADR 0214.
12. **The lock.** The job lock is held only during each move, never while
    the sync or the checks run: the lock can't be taken twice by the same
    process, and a checks run can take minutes.
13. **Escalation text.** `decision.md`'s `## Why` holds the one-line reason;
    a sync conflict adds git's merge output below it in a fenced block. The
    stdout line is `<id>: needs-human: <reason>`. The workspace must be on
    `factory/<id>` with nothing uncommitted before the sync, else merge
    escalates.

## Consequences

- No PR merges with a commit the Gate has not passed: the gated commit is
  pushed, compared with the remote branch, and guards the forge merge.
- The main checkout is never touched by merge's git commands; only the
  terminal cleanup runs there, as for every terminal move.
- A stale `merge-checks.log` from an earlier run may sit next to a later
  skip record; the record says which run it is.
- Wiring merge into next-action (spec 025) is still to do; until then the
  operator runs `factory_ledger.py merge <job>`.
