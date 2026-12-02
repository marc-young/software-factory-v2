# 0006: The job record, the lock and the build -> gate move

## Context

Spec 002 makes the Ledger the only writer of job records (FR-001), fixes the
stages and the legal-move table (FR-002, FR-003), the evidence each move needs
(FR-004) and publishing in the build -> gate move (FR-013, FR-014). It leaves
open the record's encoding and field names, how two invocations on one job are
kept apart, the exit codes, and the order of the publishing steps. User Story
1 needs all of them; the later stories reuse them.

## Decision

1. **The tool.** `product/factory/bin/factory_ledger.py move <job> <stage>`.
   `<job>` is a job id, or an issue number matched against the records'
   `issue` field. The jobs folder defaults to `factory/jobs/` next to the
   tool's `bin/`; tests pass another one. A relative `workspace` resolves
   against the jobs folder's grandparent (the project root).
2. **The record.** One UTF-8 JSON object per job, `<jobs>/<id>/job.json`,
   written with two-space indent and LF line endings. The job id is the
   folder name. Field names for every Key Entity of 002:

   | Field | Meaning |
   |---|---|
   | `id` | the job id, as the folder name |
   | `issue` | the issue number (integer) |
   | `title` | the issue title |
   | `issue_url` | the issue's URL |
   | `pr`, `pr_url` | the PR number (integer) and URL, once published |
   | `branch` | the job branch, `factory/<id>` |
   | `workspace` | the workspace path |
   | `stage` | one of the eleven stages |
   | `round` | the current round (0 before the first build) |
   | `round_limit` | the last allowed round |
   | `intake` | `{decision, risk, surfaces, rescoped}` |
   | `routed` | reviewer name -> `{tier, model}` |
   | `gate` | the current round's gate verdict |
   | `reviews` | reviewer name -> `PASS`, `CHANGES`, `pending` or `invalid` |
   | `cost_usd` | the API-equivalent cost in USD |
   | `metrics`, `metrics_error` | the metrics object and the last error getting it |
   | `started_at`, `ended_at` | ISO 8601 UTC times |
   | `next` | `{running, live, resumed, cause}` (FR-015) |

   A move reads the whole object and writes it back, so fields it doesn't
   use keep their values. Story 1 reads and writes `stage`, `round`,
   `branch`, `workspace`, `issue`, `pr`, `pr_url` and `routed`.
3. **Atomic saves.** The Ledger writes the new record to a temporary
   `job.*.tmp` file in the job folder, flushes it to disk, then
   `os.replace`s `job.json`. On a failure it removes the temporary file and
   refuses, so the old record stays whole.
4. **The lock.** Every move runs under an exclusive OS file lock on
   `<jobs>/<id>/job.lock`: `fcntl.flock` on macOS and Linux, and
   `msvcrt.locking` on the first byte, retried every 50 ms, on Windows. A
   second invocation waits. The OS drops the lock when the holder exits, even
   when it is killed, so a crash never blocks the job (SC-002). The lock file
   stays in the job folder and holds nothing.
5. **Exit codes.** 0: moved, with one stdout line `<id>: <stage> (round <n>)`.
   1: refused, or the configuration, record or a tool failed, with one stderr
   line. 2: usage error (unknown command, missing argument, unknown job, an
   issue number that matches more than one job), with one stderr line. `-h`
   prints usage and exits 0.
6. **Order of checks.** The legal-move table comes first, so any move outside
   it says `not a legal transition`, an unknown stage included. Then, from
   `gate`, the round's gate record must name the workspace HEAD (`run the gate
   again`). Then the move's own evidence. Legal moves whose evidence belongs to
   later stories refuse with `not supported yet`.
7. **Publishing order (build -> gate).** All checks first, with no side
   effect: the `STATUS: READY (round <n>)` line; the workspace on
   `factory/<id>`, clean (`git status --porcelain --untracked-files=all`) and
   ahead of `origin/<base_branch>`; the spec's `# ` heading; the build
   report's `## Summary`; the record's issue number. Then:
   1. push `refs/heads/factory/<id>` to `origin`, and nothing else;
   2. list the forge's open PRs from the branch: reuse one, refuse more than
      one, or open a draft PR to the base with body `Closes #<issue>`, a blank
      line and the Summary;
   3. find the `## #PRNUM:` lines the branch adds to `CHANGELOG.md` (the
      `-U0` diff from the merge base with `origin/<base_branch>` to HEAD),
      replace `#PRNUM` in exactly those lines as bytes, commit only that file
      as `Set the PR number in the changelog entry`, and push again;
   4. check that `git ls-remote` shows the branch at HEAD and that the forge
      shows at most one open PR from it;
   5. record `pr`, `pr_url` and `branch`, set `stage` to `gate`, save.
   A failure in steps 1 to 4 refuses and leaves the record in `build`. A
   retry reuses the open PR and finds no `#PRNUM` heading left to number.
8. **The forge client.** `product/factory/bin/factory_forge.py` has
   `open_prs(cwd, head)` and `create_draft_pr(cwd, base, head, title, body)`.
   The real client runs the forge's command-line client in the workspace
   through one injectable runner and passes the body on stdin
   (`--body-file -`). Tests pass a fake client to the Ledger.

## Consequences

- The dashboard can read `job.json` over static HTTP; `job.lock` and a
  leftover `*.tmp` (only after a crash mid-write) are never read.
- Later stories add their evidence to the same `Move` dispatch and replace
  the `not supported yet` refusals; they keep the field names above.
- The Ledger trusts the local `origin/<base_branch>` ref and does not fetch
  first, so a stale ref only makes the ahead check more lenient, and the gate
  compares with the same ref.
- A push that the remote rejects (for example after a rewrite of the branch)
  is a refusal; the Ledger never force-pushes.
