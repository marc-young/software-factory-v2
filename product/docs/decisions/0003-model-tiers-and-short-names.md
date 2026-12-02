# 0003: Model tiers and short model names

## Context

Spec 024 US3 asks that agents and reviewers choose a model by tier (`small`,
`medium`, `large`) through one resolution step, and that host model ids from
run records are shown by the adapter's short name (FR-004). Spec 008 fixes the
Claude Code rule: the id without the vendor prefix, cut at the first `-`. The
specs leave open where the two operations live, how an adapter declares its
rule, and what happens to an id the rule doesn't fit. The configuration loader
(ADR 0001) already checks that `models` maps every tier to a string, and the
adapter access in `factory_hosts.py` (ADR 0002) reads plain-data declarations.

## Decision

1. **Where they live.** `resolve_tier(config, tier)` is in
   `product/factory/bin/factory_config.py`, next to `TIERS` and the `models`
   check. It takes a loaded configuration and returns `config["models"][tier]`.
   It is the only product code that reads the mapping; rendering (024 US1) and
   routing (006) call it. `short_name(adapter, model_id)` is in
   `product/factory/bin/factory_hosts.py`, next to `load_adapter`. Both modules
   stay host-neutral, so no new module is needed.
2. **Unknown tiers.** A name not in `TIERS` raises `factory_config.TierError`,
   not `ConfigError`, because the bad value comes from the caller (a routing
   entry or a definition), not from a config file. Its one line names the value
   and lists the tiers in order: `unknown model tier "huge"; tiers: small,
   medium, large`. Callers add their own context.
3. **The rule's format.** An adapter declares `short_name` in `adapter.json`:
   a regular expression with exactly one capture group, matched at the start of
   the id, whose group is the short name. Claude Code declares
   `^claude-([^-]+)`. `load_adapter` fails with one `HostError` line naming the
   `adapter.json` file when the value is not a string, doesn't compile, or
   doesn't have exactly one group. Declarations stay plain data, and a second
   adapter declares its own rule without code.
4. **Unmatched ids.** An id the rule doesn't match (or whose group is empty),
   an adapter with no rule, and a non-string id (the absent model of a
   synthetic message) are returned unchanged. Displays must not break on a new
   or unknown model, and spec 008 FR-009 says run-record problems never block a
   move.

## Consequences

- Specs 006, 008, 019 and 023 call these two operations when they are built;
  none of them reads `models` or parses model ids itself.
- A new host model whose id doesn't fit the rule is shown in full until the
  adapter's rule is changed. No error is raised for it.
- `resolve_tier` trusts the loader: it doesn't check the mapping again, so it
  must only be given a configuration returned by `load`.
