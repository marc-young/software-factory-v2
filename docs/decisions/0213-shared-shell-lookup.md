# 0213: The shared shell lookup lives in factory_config

## Context

Issue #213: `find_shell`, which finds the bash the checks and the metrics
script run under, was defined in `factory/bin/factory_gate.py`. The finish
nudge called `factory_gate.find_shell`, and the Ledger's `run_metrics_script`
imported `factory_gate` inside the function only to call it, because
`factory_gate` imports the Ledger (ADR 0029). The Ledger thus reached up into
the Gate for a small helper that uses only `os`, and tests that patched
`factory_gate.find_shell` controlled what the Ledger saw only through that
upward import.

## Decision

1. **Home: `factory/bin/factory_config.py`.** `find_shell` moves there with
   its docstring and body unchanged; the module gains `import os`. Every tool
   already imports `factory_config` at the top, and it imports only the
   standard library, so the Gate, the nudge and the Ledger can import it with
   no cycle. A new module would have needed a manifest entry, a `**Governs**:`
   line and its own spec text for one function.
2. **One definition, no alias.** `factory_gate` keeps no re-export: callers
   and tests use `factory_config.find_shell`, so a test that patches the lookup
   patches the one the Ledger calls.
3. **The Ledger's metrics runner imports no tool.** `run_metrics_script` calls
   `factory_config.find_shell` through the top-level import; a test parses the
   function's source and fails if it imports `factory_gate` again. The merge
   section's in-function `import factory_gate` (ADR 0029) is unchanged.

## Consequences

- Spec 001 now says the configuration module also holds the shared shell
  lookup; specs 005 and 009 name it as the lookup the Gate, the nudge and the
  metrics script share.
- Behavior is unchanged: the same shell for the same `PATH`, OS and
  `SystemRoot`.
- `factory_config` holds one function that is not about configuration. If more
  shared helpers gather there, a separate low-level module may be worth it.
- ADRs 0022, 0028, 0029 and 0031 still name `factory_gate.find_shell`; they
  are history.
