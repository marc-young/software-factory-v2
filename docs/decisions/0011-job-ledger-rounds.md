# 0011: Rounds, the round limit and escalation in the Job Ledger

## Context

Spec 002 User Story 2 makes the Ledger count and bound rounds: spec -> build
starts round 1 (FR-004), a gate failure or a review that asks for changes
goes back to build or, in the last round, to needs-human (FR-005), starting a
round clears the gate and review fields (FR-006), a last-round failure writes
an escalation (FR-007), and feedback from a human starts a fresh set of
rounds. FR-008 sets and clears the end time on every move, and FR-015 makes
every move clear `next.resumed`. The spec leaves open the values a cleared
field takes, where the first `round_limit` comes from, how a gate verdict is
read, what "newest" and "newer" mean for feedback, the layout of the decision
file and the defaults of `next`. The field names stay those of ADR 0006.

## Decision

1. **Cleared values.** Starting a round sets `gate` to `null` and `reviews`
   to `{}`. A move into a running stage sets `ended_at` to `null`; a move
   into a terminal or waiting stage sets it to the current time, ISO 8601 UTC
   to the second (`2026-12-02T10:00:00Z`). Story 1's moves (intake moves,
   build -> gate) follow the same rule.
2. **Starting a round.** Every move into `build` starts a round: `round`
   becomes the record's round plus one (a missing round counts as 0),
   `round-<N>/` is created in the job folder (an existing folder is kept),
   and `next.cause` is set to `spec`, `gate`, `review` or `feedback-<k>`.
3. **The first `round_limit`.** Job creation (spec 003) is not built yet, so
   spec -> build sets `round_limit` to the configuration's `max_rounds` when
   the record has no positive integer `round_limit`. A valid one is kept.
   needs-human -> build sets it to the current round plus `max_rounds`,
   before the new round starts (round 3, `max_rounds` 3: limit 6, round 4).
4. **The last-round rule.** From gate or review, a missing or non-integer
   `round_limit` (or one below 1) is a refusal that names `round_limit`. A
   job is in its last round when `round >= round_limit`; then only
   needs-human is allowed, and before it only build. Each refusal names the
   stage to go to instead.
5. **The gate verdict.** The round's `round-<N>/checks.md` is read with the
   Ledger's header parser (case-insensitive keys, up to the first blank
   line). It is a failure when the first word of the `GATE` value is exactly
   `FAIL`. Anything else, `PASS (flaky: ...)` included, refuses build and
   needs-human, naming the value found and `GATE: FAIL`. The commit check of
   ADR 0006 runs first.
6. **Review changes.** Only reviewers that are keys of `routed` count. A
   reviewer asked for changes when `round-<N>/review-<r>.md` exists and its
   first line is exactly `VERDICT: CHANGES`. With none, both moves are
   refused before the last-round rule.
7. **The decision file.** On gate or review -> needs-human, the Ledger writes
   `decision.md` in the job folder, UTF-8 with LF line endings, replacing any
   earlier one:

   ```
   ESCALATE

   ## Why
   <one paragraph>
   ```

   For a gate failure the paragraph gives the round (`round N of L`) and the
   gate record's relative path `round-<N>/checks.md`. For review changes it
   names the reviewers that said `VERDICT: CHANGES`, and only those, with
   their review files. The file is written after every check has passed and
   before the record is saved, so a refused move writes nothing.
8. **Feedback.** The newest feedback file is the `feedback-<k>.md` in the job
   folder with the highest integer `k`, whatever the modification times.
   It is newer than the decision when its modification time
   (`st_mtime_ns`) is strictly later than `decision.md`'s. needs-human ->
   build refuses when there is no `feedback-<k>.md`, when `decision.md` is
   missing, or when the newest feedback is not newer.
9. **`next` defaults.** A record without a `next` object (or with a value
   that is not an object) gets `{"running": [], "live": [], "resumed": [],
   "cause": ""}`. Every successful move sets `resumed` to `[]` and keeps the
   other fields, except `cause` when a round starts.

## Consequences

- A job can never loop past its limit: the only way out of the last round is
  needs-human, and only fresh feedback raises the limit.
- The escalation is always the newest `decision.md`, so feedback is compared
  against the latest escalation. An earlier decision file is not kept.
- Modification times depend on the file system's resolution; a feedback file
  written in the same tick as the decision does not count as newer, and the
  human has to save it again.
- If saving the record fails after `decision.md` or the round folder was
  written, the record stays in its old stage; a retry rewrites the decision
  and reuses the folder.
- Story 4's sync and spec 025's next-action operation read and extend the
  same fields.
