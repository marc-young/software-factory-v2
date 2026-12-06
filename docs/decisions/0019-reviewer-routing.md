# 0019: Reviewer routing

## Context

Spec 006 User Story 1 asks for a Router: after intake ACCEPTs, it reads the
job's risk and surfaces, looks them up in the configuration's `routing` and
`surface_reviewers` tables, and records each reviewer with its model tier and
the host model that tier maps to. It must sync the job first and record the
result through the Job Ledger's record-routing operation (002 FR-010), which
only works while the job is in `intake` with `DECISION: ACCEPT`. The specs
leave open the tool's name and location, the record-routing interface, the
failure lines, how a missing RISK or SURFACES header is handled, which table
entries are tier-checked, and the exit codes. The record shape, reviewer name
-> `{tier, model}`, is fixed by ADR 0006.

## Decision

1. **The tool.** `product/factory/bin/factory_route.py <job>`, following the
   product's `factory_*.py` naming. `<job>` is a job id or an issue number,
   resolved by the Ledger's `find_job`. A pure function
   `route(config, risk, surfaces)` computes the mapping; `main(...)` takes
   injected paths and streams like `factory_ledger.main`.
2. **Order of work.** Load the configuration through `factory_config.load`
   (so local overrides apply); sync the job through `factory_ledger.sync`;
   fail when `intake.md` doesn't exist; route by the synced record's `intake`
   fields; record through the Ledger; print one line.
3. **Record-routing is a Ledger function**, `record_routing(jobs_dir, job,
   routed)`, with no Ledger subcommand. Under the job lock it reads the
   record, checks the stage is `intake` and `intake.md`'s `DECISION` is
   `ACCEPT`, replaces `routed` with the given mapping and saves atomically.
   Otherwise it raises `Refusal` with one line and saves nothing. The Ledger
   stays the only writer of `job.json`; spec 025 calls the Router, not the
   Ledger, for routing.
4. **Merging.** The set starts from `routing[risk]`; each surface's
   `surface_reviewers` entry merges in the intake's order. A later entry for
   the same reviewer replaces its tier, and the reviewer keeps its first
   position. Names match configuration keys exactly (case-sensitive).
5. **Tier checks.** Only the entries the job uses (`routing[risk]` and its
   surfaces' tables) are checked, each tier through `resolve_tier`. Validating
   unused tables belongs to the loader, which 001 FR-005 doesn't ask for.
6. **Failure lines.** One stderr line, prefixed `factory_route: `, then the
   job id for routing failures:
   - no intake file: `no intake file intake.md; routing needs DECISION: ACCEPT`;
   - a risk not in `routing`: `unknown risk "<x>"; known: <keys in config
     order>`; a missing RISK header shows `(absent)` as the value;
   - a missing SURFACES header: `intake.md has no SURFACES header; routing
     needs it` (it never means "no surfaces"; `SURFACES: none` does);
   - a surface not in `surface_reviewers`: `unknown surface "<x>"; known: ...`;
   - an entry that isn't a tier: `<table> <key> reviewer <name>: unknown model
     tier "<x>"; tiers: small, medium, large`;
   - a table or entry that isn't an object: names it and the JSON type found;
   - tables that give no reviewers at all: `the routing tables give no
     reviewers`, since the Ledger refuses intake -> spec without routing;
   - configuration errors print the loader's line, Ledger refusals the
     Ledger's line, anything else `internal error: <type>: <message>`.
7. **Exit codes** mirror ADR 0006: 0 routed, 1 any routing failure or
   refusal, 2 usage errors (no argument, two or more, an unknown job). A usage
   line joins argparse's message and its usage text on one line.
8. **Output.** `<id>: reviewers <name> <tier> (<model>), ...` in the recorded
   order; the bracket is the `models` value for the tier.

## Consequences

- Re-routing a job still in `intake` with ACCEPT replaces its `routed`, so a
  configuration change before the spec stage takes effect.
- Each reviewer's resolved model is stored, so a later `models` change doesn't
  rewrite a past job's record (FR-004).
- A routing failure can leave the job synced (sync runs first) but never
  writes `routed`.
- The orchestrator still has to call the Router after intake ACCEPTs; that
  wiring is spec 025's.
