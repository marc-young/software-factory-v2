# 0023: The Ledger's feedback and reject commands

## Context

Spec 003 user story 4 lets a human give feedback on a needs-human job, or
reject a needs-info or needs-human job. The text is "passed as data", the
feedback is "attributed to the operator", and a rejection leaves "a rejection
file starting REJECTED" that records who rejected the job and from which
stage. 002 FR-004 makes that file the evidence for the move to rejected, and
the needs-human -> build move needs feedback newer than decision.md. The
specs leave open how the text reaches the Ledger, the file names and formats,
whether an empty reason is allowed, what a refusal leaves behind, which
waiting label is removed and the forge commands that close a PR and delete a
branch.

## Decision

1. **Input.** Two commands, `factory_ledger.py feedback <job>` and
   `factory_ledger.py reject <job>`, read the text from standard input, as the
   review command does (ADR 0015). The text is never a command argument, of
   the Ledger or of the forge client. It must be UTF-8; CRLF and CR become LF.
   Text that is empty or only whitespace is refused, for feedback and for a
   reason alike: the rejection comment and file need a reason.
2. **The operator** is the forge's authenticated user, read with
   `operator()` (003 FR-010). A read error refuses the command before
   anything is written.
3. **File formats**, in the job folder, with LF line endings:
   - `feedback-<k>.md`, k one more than the highest existing `feedback-<k>.md`,
     starting at 1: `BY: <operator>`, a blank line, the text unchanged.
   - `rejection.md`: `REJECTED`, `BY: <operator>`, `FROM: <stage>`, a blank
     line, the reason unchanged. The header is the `KEY: value` header other
     job files use, so `below_header` gives back the reason.
4. **Order and refusals.** Under the job's lock: the stage check (feedback
   needs needs-human; reject needs needs-info or needs-human, so a running or
   terminal job is refused), the text check and the operator read. Then the
   file is written and the move runs through the ordinary `Move`, which checks
   the labels and the evidence, writes locally and saves. When the move is
   refused, or the save fails, the new `feedback-<k>.md` is deleted, or the
   earlier `rejection.md` is written back as it was, so a refusal leaves no
   new or changed file and no forge write. The forge writes and the cleanup
   follow the save as ADR 0021 describes.
5. **Output.** Feedback prints `<id>: feedback-<k>.md, round <n>`. Reject
   prints the usual move line `<id>: rejected (round <n>)`. Exit codes are
   the move's: 0, 1 refused, 2 usage error (an unknown job included).
6. **The move to rejected from a waiting stage** needs `rejection.md` whose
   first line is exactly `REJECTED`. The plain `move <job> rejected` works too
   when such a file exists. It checks `labels.queue` and the label of the
   stage it leaves (`labels.needs_info` or `labels.needs_human`) and the issue
   number before anything is written. After the save, in order:
   - a comment on the issue: the marker line, `### Factory: rejected`, a blank
     line, then `rejection.md` below its header (the reason);
   - remove the queue label;
   - remove the waiting label of the stage the job left (the only waiting
     label such a job carries);
   - only when the record has an integer `pr`: close the PR, then delete the
     remote branch `factory/<id>`.
   No write closes or edits the issue. The terminal cleanup then removes the
   worktree and the local branch (spec 004).
7. **Forge commands**, through the client's one runner:
   - `close_pr(cwd, number)`: `gh pr close <n>`, without `--delete-branch`,
     which would also delete the local branch that the worktree still has
     checked out.
   - `delete_branch(cwd, branch)`: `gh api repos/{owner}/{repo}/git/refs/heads/<branch> --method DELETE`,
     the branch URL-quoted with `/` kept. It deletes only the remote ref. The
     branch name comes only from the job id.
   A non-zero exit is a one-line `ForgeError`; after the save it is a warning
   under ADR 0021's policy.

## Consequences

- The orchestrator relays the user's words to the Ledger on standard input,
  so no shell ever reads them.
- A feedback or rejection file names who wrote it; the dashboard can show it
  without asking the forge.
- Deleting an already deleted remote branch fails with a warning that asks to
  do it by hand; nothing checks first.
- intake -> rejected is unchanged: it still needs intake.md's
  `DECISION: REJECT`, not `rejection.md`.
