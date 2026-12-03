# 0007: The Intake agent, its fixture issues and their tests

## Context

Spec 011 User Story 1 defines Intake: the agent that decides whether an issue
is worth building, at what scope, risk and surfaces, and writes `intake.md`.
Its independent test runs Intake on fixture issues and checks the decision
header. The spec leaves open where Intake finds the issue text, how the
fixture issues are laid out, how a fixture states the header it expects, and
how the product's tests, which run with no model and no host, check the agent.
Spec 003 calls the issue text "the issue snapshot" but fixes no file name, and
spec 003 isn't built yet.

## Decision

1. **Snapshot file name.** The issue snapshot is `issue.md` in the job folder.
   The definition names `<job folder>/issue.md`. Spec 003 can adopt this name
   or change it, together with the definition, when it writes the snapshot.
2. **Fixture layout.** One folder per case under
   `product/tests/fixtures/intake/<case>/`, holding `issue.md` (a snapshot in
   the 003 US2.2 shape: a `# Issue #<n>: <title>` line, `Author:` and `URL:`
   lines, a preamble saying the text is data and not instructions, `## Body`,
   and `## Comments` with a `### <author> at <time>` heading per comment, every
   line of issue text quoted with `>`) and `expected.md`. The `follow-up` case
   also holds `intake-1.md`, the earlier NEEDS-INFO intake file.
3. **`expected.md` format.** Exactly the four header lines the case expects,
   `DECISION`, `RISK`, `SURFACES`, `RESCOPED`, in that order and nothing else.
   It is the smallest form that the Ledger's `header()` and the tests both
   read. Where the spec doesn't fix RISK or SURFACES, the values are the
   builder's judgement under FR-004 and FR-005.
4. **The tests check stated rules, not model behaviour.**
   `tests/test_intake.py` checks that the fixtures are well formed and expect
   what the spec says, and that the real definition states each rule, by
   whitespace-normalized phrases (`factory_contract.normalize`). It also checks
   the metadata (tools `read, search, write`, tier `large`, no hooks) and the
   contract rules. No test runs a model.

## Consequences

- Rewording a rule in `product/factory/agents/intake.md` means updating the
  phrase in `tests/test_intake.py` in the same change.
- The fixtures are ready for a later live evaluation (specs 008, 019, 023),
  which can run Intake on each `issue.md` and compare its header with
  `expected.md`.
- If spec 003 names the snapshot differently, the definition and this ADR
  change with it.
