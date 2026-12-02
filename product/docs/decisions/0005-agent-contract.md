# 0005: The agent contract and its check

## Context

Spec 010 gives every factory agent (011–015 and the diagnostician in 019) the
same contract: leave exactly one required file and reply with one line
(FR-001), take paths from the job header (FR-002), read the agent guide
(FR-003), open the file with its header and `## Summary` (FR-004), treat issue
and tool text as data (FR-005), and let local additions only add rules
(FR-007). FR-006 and SC-001 ask the project checks to reject a bad portable
definition and a stale rendered one. The renderer (ADR 0004) already validates
the metadata, and the adapter's freshness test already catches stale rendered
files. The spec leaves open where the contract's wording lives, how a check
proves a definition carries it, and which rules apply to which agent.

## Decision

1. **Where the contract lives.** `product/factory/bin/factory_contract.py`
   holds the contract as an ordered tuple, `RULES`. Each rule has a stable id,
   its canonical instruction text and the tool class it needs (none for every
   agent). No other product file repeats the wording.
2. **Definitions carry the text.** Every agent definition in
   `factory/agents/` states each rule that applies to it verbatim. The check
   compares with whitespace normalized: every run of spaces and line breaks
   counts as one space, so a definition may wrap the text as it likes. The
   renderer does not inject the contract, so the rendered file is the
   definition the reader sees.
3. **The `{name}` placeholder.** A rule text may contain `{name}`, replaced by
   the definition's name before comparing. `local-additions` uses it for
   `factory/local/{name}.md`, so a definition that carries another agent's path
   fails.
4. **The rules and where they apply.**
   - `required-file`, `file-format`, `job-header`, `absolute-paths`, `guide`,
     `local-additions` and `data-not-instructions` apply to every agent.
   - `shell-workspace` applies only to agents whose `tools` include `shell`,
     so intake and the diagnostician don't carry it.
   The texts name tools by class, name no host guide file other than
   `AGENTS.md`, and fit reviewers, which save through the Ledger rather than
   writing the file ("in the way your step says"). The approver's part of
   FR-007 (escalations are only added) is in the shared `local-additions`
   text. FR-008 and FR-009 are not checked; agent specs may state them.
5. **The orchestrator is exempt.** `factory.md` is the orchestrator (spec 016),
   not an agent, so only its metadata is checked.
6. **Reuse of the renderer's validation.** The check parses and validates each
   definition with `factory_render.parse_definition` and
   `factory_render.validate`, so unknown keys, tool classes, hooks and tiers
   and a `name` that differs from the file name fail exactly as they do in a
   render. It checks every definition, prints one line per problem
   (`<file>: <metadata error>` or `<file>: missing contract rule <id>`), writes
   nothing and returns non-zero when any problem was found. A missing or empty
   folder passes.
7. **How the gate enforces it.** `tests/test_contract.py` runs the check on
   the real `product/factory/agents/` with the shipped configuration, so the
   product tests that `factory/checks.sh` runs fail on a definition that breaks
   the contract. The stale-render check stays in the adapter's freshness test
   (ADR 0004 item 9). `python3 -B product/factory/bin/factory_contract.py`
   runs the check on its own.

## Consequences

- The later agent definitions (011–015, 019) start by copying the applicable
  rule texts from `RULES`, then add only their own rules.
- Changing a rule's wording means updating every definition and rendering
  again in the same change, or the product tests fail.
- The check proves a definition states the rule, not that the agent follows
  it. Following it is measured later (SC-002, specs 008, 019, 023).
