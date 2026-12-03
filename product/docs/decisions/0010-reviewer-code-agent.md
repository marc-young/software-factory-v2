# 0010: The code reviewer agent definition

## Context

Spec 014 US1 and US2, with FR-001 to FR-006, describe the shared review
behavior and the code lens. `reviewer-code` is the second real agent
definition in `product/factory/agents/` (ADR 0004). It carries the shared
contract verbatim (ADR 0005) and follows the spec-writer's pattern (ADR 0008).
A reviewer has no write tool (spec 010, FR-003), so it saves its review
through the Job Ledger's review operation (spec 002 US3, FR-009). That
operation is not built yet, so the definition has to fix the command form that
002 US3 will implement. The spec also leaves open the data delimiter, how the
main checkout's Ledger is named, the fallback tier, and how the tests prove
FR-003 and FR-005.

## Decision

1. **The review command.** The reviewer saves with

   ```sh
   cd <worktree> && python3 -B <main checkout>/factory/bin/factory_ledger.py review <job id> code <<'REVIEW'
   <the review text>
   REVIEW
   ```

   The subcommand is `review`, followed by the positional job id and the
   reviewer name (`code` for this lens). The review text comes on standard
   input, never as a command-line argument (002 FR-009), so the text is data
   and its length and characters don't matter to the shell. This follows the
   existing CLI shape `factory_ledger.py <command> <job> …`. Spec 002 US3 must
   implement exactly this form.
2. **The delimiter.** The default heredoc delimiter is `REVIEW`, quoted so the
   shell expands nothing in the text. When a line of the review equals the
   delimiter, the reviewer picks another delimiter that no line of the review
   equals (014 US1.5). A fixed default keeps the command predictable.
3. **The main checkout's Ledger path.** The definition writes it in the
   installed layout, `<main checkout>/factory/bin/factory_ledger.py`, like the
   render's provenance path `factory/agents/<name>.md`. It never uses the
   workspace's copy, because the workspace is the branch under review.
4. **The fallback tier is `medium`.** Routing sets the tier per job (014
   FR-006, spec 006); the shipped configuration routes `code` to `medium` at
   medium and high risk. The definition doesn't mention routing: routing
   overrides the tier through the configuration, not the prompt.
5. **How the tests prove FR-003 and FR-005.** `tests/test_reviewer_code.py`
   asserts that the metadata `tools` is exactly `read, search, shell`, and that
   the whole definition file, lowercased, has no substring `eval`. That rules
   out words such as "evaluate" too, which is the simplest check that the
   definition can't hint at the harness. The check that the rendered file the
   host loads has no write or edit tool lives in the host adapter's
   `tests/test_render.py`, next to the freshness test, because that file's
   folder and tool names belong to the host.
6. **Phrase tests.** As in ADR 0008, the scenarios are checked as definition
   text, one test per scenario and requirement; the live behavior is measured
   later by the reviewer eval set (spec 023).

## Consequences

- When 002 US3 builds the review operation, it takes the review text on
  standard input with `review <job> <reviewer>`, and prints
  `<absolute path>: VERDICT: <verdict>`, which the reviewer replies with.
- The security, UX and UI lenses (014 US3, US4) can reuse the same command
  with their own reviewer name, delimiter rule and shared sections.
- Until 002 US3 lands, a live reviewer can't save its review; the definition
  is ready for it.
