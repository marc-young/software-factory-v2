# 0021: The Ledger's forge side effects

## Context

Spec 003 user story 3 asks the Ledger's moves to talk to the forge: a factory
comment for every intake decision, the needs-info and needs-human labels on
the way into and out of those stages, the queue label removed on a rejection,
and a draft PR marked ready when a job needs a human. FR-008 asks for a hidden
marker as the first line of every factory comment, and FR-009 for the forge
operations behind them. 002 FR-004 also asks for the needs-info -> intake
move, which was not built yet. The specs leave open when the forge writes run
relative to the save, what happens when one fails after the move is saved, the
exact comment texts, the name of a replaced intake file and the forge commands.

## Decision

1. **The order of a move.** Checks and evidence first, including the labels
   the move uses and, for needs-info -> intake, the forge reads. Then the
   local writes (decision.md, the workspace reset, the kept intake file, the
   refreshed snapshot, the round). Then `save_record`. Then the forge writes,
   still under the job lock. Then the terminal cleanup. A forge write can't be
   rolled back, so it never happens for a move that is refused; a refused move
   makes no forge write.
2. **Labels.** Each move checks only the labels it uses, with the same name
   rule `create_settings` uses (non-empty, no whitespace, no leading dash):
   `labels.needs_info` for intake -> needs-info and needs-info -> intake,
   `labels.queue` for intake -> rejected, `labels.needs_human` for every move
   into needs-human and for needs-human -> build and needs-human -> merged. A
   missing or invalid one is a refusal before anything is written. Label
   names come only from configuration; no issue or agent text is ever a
   command argument.
3. **The failure policy.** A forge write that fails after the save does not
   undo the move. The Ledger still tries each remaining write of that move,
   still runs the terminal cleanup, prints the normal success line, and prints
   exactly one warning line on stderr naming every failed write:
   `factory_ledger: <id>: moved to <stage>, but couldn't <write>: <detail>[; couldn't <write>: <detail>]; do it by hand`.
   It exits 0. A cleanup warning stays its own line. Refusing instead would
   leave decision.md, the round and the workspace reset already done, and a
   retry would post duplicate comments. The queue's pre-pass prints the same
   warning to stderr; it never changes the rows or the exit code. Nothing is
   retried or queued for later.
4. **Comment formats.** Every comment starts with the marker line
   `<!-- factory -->`, then a heading, a blank line and a body:
   - out of intake: `### Factory intake: ACCEPT (risk <RISK>, surfaces: <SURFACES>)`,
     `### Factory intake: NEEDS-INFO` or `### Factory intake: REJECT`, then
     everything in intake.md after the header's ending blank line, unchanged.
     A missing RISK shows `unknown`; an empty or missing SURFACES, or `none`,
     shows `none`.
   - into needs-human: `### Factory: needs a human`, then the decision's body:
     decision.md without its first line (`ESCALATE` or `APPROVE`) and with
     leading blank lines removed, so it starts `## Why`. It goes on the PR when
     the record has an integer `pr` (after `mark_ready`), else on the issue.
     It is keyed on the target stage, so moves into needs-human that later jobs
     turn on get it unchanged. decision.md is read when the comment is posted.
5. **needs-info -> intake.** It needs a free slot: fewer jobs in running
   stages than `concurrency`. It then reads the issue, the operator and the
   comments (a read error is a refusal), resets the workspace, renames
   intake.md to `intake-<k>.md`, with k one more than the highest existing
   `intake-<k>.md` (starting at 1, as `feedback-<k>.md` does) and only when
   intake.md exists, and rewrites issue.md with the create's `snapshot()`.
   After the save it removes the needs-info label. `routed` is kept as it is.
6. **Forge commands.** All go through the client's one runner:
   - `comment(cwd, number, body)`: `gh api repos/{owner}/{repo}/issues/<n>/comments --method POST -F body=@-`,
     the body on stdin, unchanged. The REST issue comments endpoint takes
     issue and PR numbers alike. The client adds the marker line when the
     body doesn't already start with it, so no caller can post without it.
   - `add_label(cwd, number, label)`: `gh api repos/{owner}/{repo}/issues/<n>/labels --method POST -f labels[]=<label>`.
     Adding a label the issue already carries changes nothing.
   - `remove_label(cwd, number, label)`: reads the issue (`gh api repos/{owner}/{repo}/issues/<n>`)
     and, only when it carries the label, runs
     `gh api repos/{owner}/{repo}/issues/<n>/labels/<url-quoted label> --method DELETE`.
     Reading first keeps it idempotent without parsing an HTTP 404 message.
   - `mark_ready(cwd, number)`: reads `gh api repos/{owner}/{repo}/pulls/<n>`
     and, only when `draft` is true, runs `gh pr ready <n>`. A PR that is not
     a draft is left alone.
   - Whether a PR is merged is still the existing `pr_merged`.
   A non-zero exit or malformed output is a one-line `ForgeError`.
7. **build -> gate** is unchanged: it pushes and opens or reuses the draft PR
   that closes the issue, and posts no comment and changes no label.

## Consequences

- An operator sees every intake decision and escalation on the forge, and the
  labels show which jobs wait for whom.
- A forge outage after a save leaves the job moved and one warning saying what
  to do by hand. The orchestrator reads the warning; nothing tracks it.
- `remove_label` and `mark_ready` cost one extra read each.
- `move()` now returns the forge warning as well as the cleanup warning.
- ADR 0020's reply cutoff falls back to `ended_at` only for a needs-info job
  whose needs-info comment failed to post; otherwise that comment is the
  latest factory comment and is the cutoff.
- The needs-info -> intake move fetches and resets the workspace like
  intake -> spec, so a returning job starts again from the current base.
