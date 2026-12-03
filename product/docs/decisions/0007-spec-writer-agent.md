# 0007: The spec-writer agent definition

## Context

Spec 012 US1 and FR-001 to FR-004 describe what the spec writer does: write
only `spec.md`, reply `SPEC: <short title>`, keep Intake's Scope binding,
require the smallest change, and, for an update issue, write the short update
recipe after an overlap search. It is the first real agent definition in
`product/factory/agents/` (ADR 0004), and it carries the shared contract
verbatim (ADR 0005). The spec leaves open how the definition names the updater
(spec 021 is not built in `product/` yet), where it states the spec's header
and section template, and how a test proves that a prompt says what the spec
asks.

## Decision

1. **The updater is named by role.** The definition says "the updater", and
   its upstream is "`upstream_url` from the merged configuration, else the
   updater's built-in default" (spec 021 FR-003). It names no command path,
   because the updater's path in `product/` is not settled yet.
2. **The header and the template.** The contract's `file-format` rule says the
   required file opens with its machine-readable header. The definition's own
   section "The spec's format" says that, for the spec, the header is the
   `# <short title>` line, a blank line and the `> Issue #<n>: <issue title>`
   line. It then gives the whole section order as one fenced `markdown`
   template block, so the agent copies one shape. The update-only
   `## Overlaps` section is described in the update section ("right after
   `## Context`"), not in the template, because most specs don't have it.
3. **How the tests check a prompt.** `tests/test_spec_writer.py` reads the
   real definition through `factory_render.parse_definition`, normalizes the
   instructions with `factory_contract.normalize`, and asserts short,
   distinctive phrases, one test per scenario and requirement. Order matters
   only where the spec gives one: the section headings inside the template
   block and the steps of the overlap research. Rewrapping the text does not
   break the tests; rewording a checked phrase does, on purpose. The contract
   rules stay checked by `tests/test_contract.py`, and the rendered file by the
   adapter's freshness test.
4. **The render command-line test.** `tests/test_render.py`'s
   `test_check_with_a_target_writes_nothing` assumed no real definitions
   existed. With real definitions, `--check` against an empty target reports
   each one as missing and exits 1. The test now accepts those "missing" lines
   and still asserts that the target stays empty.

## Consequences

- When spec 021 settles the updater's command, the definition may keep naming
  it by role; the recipe does not depend on its path.
- Later agent definitions (011, 013 to 015, 019) can follow the same pattern:
  contract texts first, then the agent's own rules, with a phrase-based test
  module per agent.
- The tests prove the definition states each rule, not that the live agent
  follows it. That is measured by the eval cases (specs 008, 019, 023).
