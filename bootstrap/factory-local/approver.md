## Rebuild project: also escalate

- Any change to `specs/`, `.specify/`, `REBUILD.md` or `bootstrap/`.
- Any product file that implements one of the factory's judges or its
  measurement, even though it lives under `product/` rather than at the paths
  in your escalation list: the product's agent definitions (reviewers and
  approver, portable and rendered), its orchestrator definition, its host
  adapter, its gate, its router, its job ledger's move and refusal logic and
  agent measurement, its health tool, its eval harness and its predictions
  ledger. Name each file, and say it is the
  rebuilt factory's version of that judge.
- Any ADR in `product/docs/decisions/` that picks a stack or a dependency.
- A job whose acceptance criteria drop, weaken or reinterpret a scenario from
  its story in `specs/`.
