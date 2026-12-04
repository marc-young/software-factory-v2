# 0020: The Job Ledger's queue and the move to merged

## Context

Spec 003 user story 1 asks for a queue: one row per issue saying what the
orchestrator should do with it, with the concurrency limit applied by the
Ledger. FR-001 gives the five fields and the five actions, FR-002 the order,
FR-003 the free slots, FR-004 a pre-pass that moves jobs whose PR is merged and
cleans up terminal jobs, FR-005 and FR-010 when an author has replied, and
FR-011 how open issues are listed. The pre-pass needs the `-> merged` move,
whose evidence (002 FR-004: the PR is merged on the forge) was not built yet.
The spec leaves open the placeholders, the order inside a group, the exact
skip notes, the reply cutoff before the factory has commented, the error
policy and the forge endpoints.

## Decision

1. **Row format.** `queue` prints one row per line, the fields `action`,
   `issue`, `job`, `stage`, `note` separated by tabs, with no header line. A
   field with no value is `-`, as in the summary table: job and stage on a
   `new` row and on a `hold` row for a new issue, and the note on a `new`
   row. A `hold` row for a replied needs-info job keeps its job and stage.
   No rows print nothing and exit 0.
2. **Order.** Three groups, as FR-002 says: the running jobs' `resume` rows;
   then the replied needs-info jobs and the open labeled issues with no job,
   merged and sorted by issue number, the first `free` of them `resume` or
   `new` and the rest `hold` with note `concurrency <n> reached`; then every
   other row. Inside each group rows are sorted by ascending issue number
   (oldest first), then by job id. A record without an integer issue sorts
   last.
3. **Free slots** are `concurrency` minus the jobs in running stages, never
   below 0, counted after the pre-pass. A running job whose issue was closed
   or unlabeled gets a `skip` row but still holds its slot.
4. **Row rules and notes.** Each readable record gives one row:
   - `merged`: `skip`, note `merged`.
   - `rejected`: `skip`, note `rejected: delete <jobs dir>/<id> to retry`
     (forward slashes).
   - A record whose stage is not a known stage, or whose issue is not an
     integer: `skip`, note `invalid record: no known stage or issue number`.
     FR-001 needs one row for it, and no action fits better.
   - A non-terminal job whose issue is not in the open labeled listing:
     `skip`. One `issue` read decides the note: `issue closed` when the issue
     is not open, else `issue lost the label <queue label>`. This comes
     before the stage rules.
   - A running job: `resume`, note `round <n>`.
   - `needs-info`: a candidate `resume`, note `author replied`, when the
     author replied; else `wait`, note `waiting for the author`.
   - `needs-human`: `wait`, note `merge PR #<pr>, or give feedback`, or
     `give feedback` without a PR.
   - An open labeled issue that no record names (whatever its stage) is a
     candidate `new`, so a rejected or merged job's issue gets no `new` row.
5. **Replies.** The issue's author comes from one `issue` read and the
   comments from `issue_comments`; the operator is read at most once per run,
   and only when a needs-info job needs it. The existing `kept_comments`
   classifies comments: an operator comment whose first line is the marker is
   the factory's; only the author's and the operator's other comments count.
   The cutoff is the latest factory comment's time. When the issue has no
   factory comment yet (the needs-info comment of story 3 is not built), the
   cutoff is the record's `ended_at`, the time the job entered needs-info;
   with neither, nobody has replied. Times are parsed as ISO 8601 and
   compared in UTC; a comment time that does not parse is a refusal.
6. **The pre-pass.** For every non-terminal record with an integer `pr`, the
   queue asks `pr_merged`. When it is merged, the job moves through `move()`,
   the same locked, evidence-checked path as `move <job> merged`. A move
   refused by its own checks (a race) prints one warning and the job keeps
   its stage. The move's own cleanup warning is dropped, because `sweep()`
   then runs over every terminal job and prints each warning once. Only the
   record's `pr` is checked; PRs are not looked up by branch.
7. **The `-> merged` evidence.** `Move.run` accepts any non-terminal stage to
   `merged` only when the record has an integer `pr` and the forge says it is
   merged. It refuses with `no PR recorded; ...` or `PR #<n> is not merged;
   ...`, and a forge error is a refusal. The gate-commit check, which applies
   to the moves out of gate that FR-004 lists, does not apply to
   `gate -> merged`. The move sets `ended_at`, and the terminal cleanup runs
   after the save.
8. **Error policy.** A configuration error or any forge error during the
   queue (listing, merge state, issue, comments, operator) fails the whole
   queue: one stderr line, exit 1, no rows. Partial rows could start the wrong
   jobs. Cleanup warnings and refused pre-pass moves never change the rows or
   the exit code. An extra argument is a usage error, exit 2.
9. **Forge endpoints.** `Forge.open_issues(cwd, label)` runs
   `gh api "repos/{owner}/{repo}/issues?state=open&labels=<label>&per_page=100" --paginate`,
   with the label URL-quoted and the endpoint as one argument, decodes every
   concatenated page (the decoder is now shared with `issue_comments`), drops
   items with a `pull_request` key and returns `{number, title, state,
   labels}` with the state lower-cased. It never uses a search endpoint and
   has no cap. The queue still keeps only items that are open and carry the
   label. `Forge.pr_merged(cwd, number)` runs
   `gh api repos/{owner}/{repo}/pulls/<n>` and returns the boolean `merged`.
   Malformed output from either is a one-line `ForgeError`.

## Consequences

- The orchestrator can act on the rows directly: start `new`, resume
  `resume`, and leave `hold`, `wait` and `skip` alone.
- `move <job> merged` works from the command line once the PR is merged.
  Removing the waiting labels on that move is story 3's.
- The queue only reports `resume` for a replied needs-info job; the
  needs-info -> intake move and its snapshot refresh are still to be built.
- A queue run costs one listing, one merge-state read per job with a PR, and
  issue and comment reads for needs-info jobs and jobs missing from the
  listing. Nothing is cached.
- The `ended_at` cutoff should be revisited once story 3 posts the needs-info
  comment, which then becomes the cutoff.
