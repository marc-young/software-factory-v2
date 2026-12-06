# 0027: The cost per job

## Context

Spec 008 User Story 1 asks the Job Ledger to work out each job's
API-equivalent cost on every sync, from the active host adapter's neutral run
records (spec 024 FR-006), and to store it as `cost_usd`. FR-001 ties a run to
its job by `Job folder: <job folder>/` in its prompt, FR-002 asks for the sum
rounded to cents, and FR-009 says getting run records never blocks a move.
Scenario 3 makes a missing price fail sync, and scenario 4 makes a host
without run records (no H8) give `n/a`. The spec leaves open how the sync
reaches the configuration and the adapter, how rounding and partial price
rows work, what `metrics_error` holds when run records are available, and
whether the Router's sync computes the cost too. User Story 2 (agent-run rows
and the Factory metrics group) is not part of this decision.

## Decision

1. **Sync loads the configuration and the adapter.** This supersedes ADR 0012
   point 10. The `sync` command loads the configuration through
   `factory_config.load` (tool `factory_ledger`), then the active adapter
   with `factory_hosts.load_adapter(config["host"], hosts_dir)`, and reads
   `factory_hosts.run_log(adapter, project_root)` with the project root
   `jobs_dir.parent.parent`, as `move` uses. A configuration error or an
   adapter that can't be loaded fails sync with one line and exit 1, saving
   nothing, the way `move` reports a configuration error. These are
   configuration problems, not run-record failures.
2. **Cost is computed in `sync`, not in `refresh`.** The run log is read and
   the cost set under the job's lock, in the same save as the refreshed
   fields. `summary` keeps calling `refresh` only: it shows the stored
   `cost_usd`, loads neither the configuration nor the adapter, and can't
   fail on a missing price. Moves, `create` and `queue` don't read run
   records, so a run log can never block a move (FR-009).
3. **The tie.** A run belongs to the job when the text of its first `prompt`
   message contains `Job folder: <job folder>/`, where `<job folder>` is
   `Path(job_dir).resolve().as_posix()`. It is an exact, case-sensitive
   substring test, in forward-slash form on every platform; the trailing `/`
   keeps `001-a` from matching `001-ab`. A later prompt naming the folder
   doesn't tie the run. Runs count whichever session produced them.
4. **Pricing.** For every `agent` message of a tied run that has a `model`,
   each usage category the adapter declares (`usage_categories`) costs
   `tokens × prices_usd_per_mtok[model][category] / 1_000_000`. A category
   absent from `usage` is 0 tokens, a category the adapter doesn't declare is
   ignored, and messages without a `model` (synthetic) are skipped.
5. **Rounding.** The total is rounded once, at the end, with Python's
   `round(total, 2)`, and stored as a JSON number. With run records available
   and no tied run, `cost_usd` is `0`, not `n/a`: measurement worked and found
   nothing.
6. **Missing prices.** Non-zero tokens for a model with no price row fail
   sync: `factory_ledger: <job id>: no price for model <model> in
   prices_usd_per_mtok`. A row that exists but lacks the rate for a category
   with non-zero tokens fails the same way and names the category, since the
   configuration allows partial rows and pricing those tokens at 0 would
   understate the cost silently. A model whose tokens are all zero needs no
   price.
7. **`metrics_error`.** Without H8 (`run_log` says unavailable), `cost_usd` is
   the string `n/a` and `metrics_error` is exactly `agent runs: the host
   provides no run records`; the sync succeeds. With run records available,
   sync sets `metrics_error` to `""`, so a stale note doesn't outlive its
   cause. Until User Story 2 and spec 009 land, sync is its only writer.
8. **Warnings.** Run-log warnings don't change the cost or fail the sync; the
   parseable records are priced. Reporting them is User Story 2's.
9. **The Router's sync.** The Router refreshes the job's derived fields
   through `sync_fields`, the old sync without the cost. Routing runs during
   intake, needs only the intake fields, and must not read the host's run
   records or fail on a missing price; the next `sync` command sets the cost.
10. **Testability.** `factory_ledger.main` takes an `adapter=` keyword, like
    `forge=`. When given, it replaces the configured adapter for `sync`; the
    configuration is still loaded. The lower-level
    `sync(jobs_dir, job, config, adapter, project_root)` takes all three as
    arguments. Tests pass a fake adapter returning neutral run records, or a
    temporary hosts folder whose adapter lacks H8, so no test reads a real
    host home.

## Consequences

- A broken configuration or adapter now fails `sync`, where ADR 0012 let it
  pass. `summary` still works without a readable configuration or host home.
- Each sync reads the whole project's run log, under the job's lock.
- A job's cost includes only runs whose spawn prompt carries the job header;
  the orchestrator's own tokens are never counted.
- Adding a model to the host needs a price row before the next sync of a job
  that used it.
- `metrics_error` is overwritten on every sync; User Story 2 adds its own
  `agent runs:` notes to the same field.
