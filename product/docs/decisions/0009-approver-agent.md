# 0009: The approver agent definition

## Context

Spec 015 US1 and FR-001 to FR-004 describe what the Approver does: write only
`decision.md`, whose first line is `APPROVE` or `ESCALATE`; approve only when
every condition of scenario 1 holds; escalate on each sensitive category, on
any change to how the factory judges or measures itself, and on hidden product
decisions; and decide update issues by the clean-update test. It carries the
shared contract verbatim (ADR 0005) and follows the pattern of the spec-writer
definition (ADR 0008). The spec leaves open how the definition names the
judges and the updater's artefacts, most of which are not built in `product/`
yet; what counts as the spot-check; how the template shows a section that only
an ESCALATE has; and what the tests can prove.

## Decision

1. **Judges and updater artefacts are named by role.** The definition says
   "the Gate", "the Router", "the Ledger's move and refusal logic", "the
   next-action operation's decision code", "the upstream pin", "the permission
   allowlist or ignore file" and so on, never a path. Their paths in
   `product/` aren't settled, and a path list would go stale as each one is
   built. ADR 0008 made the same choice for the updater.
2. **The spot-check.** "Spot-checked at least one itself" means reading the
   code that meets a criterion, or running a command in the workspace (the
   project's checks or tests). The shell is otherwise read-only, and Python
   runs with `-B` so the workspace stays free of bytecode.
3. **The ESCALATE-only section.** The template is one fenced `markdown` block
   with every section in order, including `## For the human`. That section's
   body opens with "On ESCALATE only; leave this section out on APPROVE.", so
   the agent copies one shape and the condition sits where it applies. The
   first line is written as `APPROVE or ESCALATE`, and the prose above the
   template says it holds exactly one of the two and nothing else.
4. **What the tests prove.** `tests/test_approver.py` reads the real
   definition, normalizes it and asserts distinctive phrases, one test per
   scenario and requirement, with order checked inside the template block, in
   the APPROVE conditions and in the unclean-update causes. The tests prove the
   definition states each rule, not that the live Approver follows it.

## Consequences

- When the Gate, Router, updater and the others land in `product/`, the
  definition keeps naming them by role; the escalation rules don't change.
- Project-specific escalation items (constitution amendments, for example)
  are left to a project's `factory/local/` additions, which can only add.
- Whether the live Approver decides correctly is measured by the eval cases
  (specs 008, 019, 023), not by these tests.
- This definition is itself one of the judges, so the PR that adds or changes
  it is escalated by its own rule.
