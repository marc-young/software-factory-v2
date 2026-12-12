# 0153: Usage, cost and version on each agent-run row

## Context

Issue #153 asks every agent-run row (spec 008 FR-003) to carry the run's
tokens per usage category, its cost, its cache-read ratio, its number of turns
and which version of the agent and of the factory produced it, and the job's
`cost_usd` to be the sum of its rows. Until now the job cost was summed from
the live host run records (ADR 0027), so it shrank when the host deleted old
records, and the rows had no usage, cost or version. The core may not name a
host (constitution XIII), the adapter declares only the list of usage
categories, and spec 024 (adapter declarations) is out of scope.

## Decision

1. **Category names, not a new declaration.** The cache-read ratio is the
   tokens of the declared category named `cache_read` over the tokens of
   every declared category except the one named `output`, rounded to 4
   decimals. It is null when no category is named `cache_read` or the
   input-side sum is 0. These are the neutral names the adapter declares and
   the price table uses; a new adapter declaration would grow the change into
   spec 024.
2. **Rows to 6 decimals, the job to cents.** A row's `cost_usd` is
   `round(sum, 6)` of `message_cost` over its agent messages with a model, so
   a missing price fails the sync with the same one line as before, before
   `agent-runs.json` or `job.json` is written. The job's `cost_usd` is
   `round(sum of the rows' numeric cost_usd, 2)`. Cent-rounded rows would
   not add up to the job cost. `usage` and `turns` count only agent messages
   with a model, as pricing does. `job_cost` is replaced by `runs_cost(log,
   rows)`, and both the sync and the next-action save compute the rows first,
   then the cost.
3. **The definition hash comes from the workspace.** `definition` is the git
   blob hash (`sha1(b"blob <size>\0" + bytes)`) of
   `<workspace>/factory/agents/<agent>.md`, computed in Python with no git
   subprocess, where `<workspace>` is the job record's `workspace`;
   `upstream` is the stripped text of `<workspace>/factory/UPSTREAM`. Each is
   null when the workspace is not a non-empty absolute path, the agent name
   is not `^[a-z0-9][a-z0-9-]*$` (definition) or the file is missing,
   unreadable or empty. With the repository's LF rule the hash equals git's.
4. **`definition` and `upstream` are sticky.** The merge by run id keeps an
   earlier row's non-null value when the fresh row's is null, like
   `file_first_try`. The first sync after a run is the closest to the version
   that ran, and a cleaned-up workspace must not erase it. The other new
   fields come from the fresh row.

## Consequences

- Rows of expired runs keep counting in the job cost, so it no longer shrinks
  when the host deletes old run records.
- A row saved before this change has no `cost_usd` and adds 0; with no host
  record left, such a job's cost can drop once compared with its stored value.
  Code that reads rows treats a missing new field as null.
- A definition edited in the workspace before the first sync after a run is
  attributed to that run; the sticky rule only protects an existing value.
- The dashboard and the health tool can read cost by agent and model from the
  rows; that is left to later issues (specs 017 and 019).
