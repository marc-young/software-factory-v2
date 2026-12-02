## Rebuild project: writing the job spec from a Spec Kit spec

### Read

- Read `.specify/memory/constitution.md`, `specs/README.md` (glossary and build
  order) and the whole spec the issue names, not just its stories: user
  stories, acceptance scenarios, `FR-xxx`, `SC-xxx`, edge cases, key entities
  and assumptions.
- If the feature folder also has `plan.md`, `data-model.md`, `research.md`,
  `contracts/` or `tasks.md`, read them too. Their decisions become
  requirements.

### Scope

- Build only the stories the issue names (or the `tasks.md` items, if it names
  those). Intake's Scope still comes first. When intake narrowed the issue,
  use its scope.
- Under `## Out of scope`, name the other stories of the same spec, and any
  later spec this story's code might be tempted to start on.

### Write

- Copy every acceptance scenario of the named stories into your
  `## Acceptance criteria`, keeping the Given/When/Then wording. Add how to
  check each one: almost always an automated test in `product/` that you name.
  Add the edge cases and `SC-xxx` criteria that apply to these stories. These
  are binding. Don't drop, weaken or reinterpret one. If one can't be checked,
  say so under Assumptions.
- In `## Requirements`, list the spec's FR ids the stories exercise (for
  example `FR-004 (002)`), each restated in one line.
- In `## Context`, cite the spec files you used by path, and describe what
  already exists in `product/` that the change builds on, with paths. Never
  cite the scaffold's own implementation (root `factory/bin/`, root
  `.claude/`) as a pattern to reuse: the product is built from the specs.
- All product code goes under `product/`. Host-loaded files (agent
  definitions, the skill, permission settings) go under `product/claude/`,
  never `product/.claude/`. Once the host adapter exists (spec 024), they are
  rendered from portable definitions with `product/claude/` as the target
  folder: require the portable change and the render, never a hand edit.
- Requirements and criteria for anything outside spec 024 must not name a
  host, model vendor, model or host tool. Use tool classes and model tiers.
- The stack and conventions come from `AGENTS.md`. When the spec leaves an
  implementation choice open and `AGENTS.md` doesn't settle it, require an
  ADR in `product/docs/decisions/` and list the choice under Assumptions.
- A `[NEEDS CLARIFICATION]` marker in the named stories means a question is
  still open. Choose the smallest reasonable answer. List it under
  Assumptions, and label it a product decision so that the approver escalates
  it.
- Where the specification contradicts itself, the constitution wins over a
  spec, and a spec wins over `specs/README.md`, `plan.md` and `tasks.md`.
  List each contradiction under Assumptions.
- Never require a change to `specs/`, `.specify/`, `REBUILD.md` or
  `bootstrap/` unless the issue asks for one, and never require ticking off
  items in `tasks.md`: parallel jobs would conflict on that file.
