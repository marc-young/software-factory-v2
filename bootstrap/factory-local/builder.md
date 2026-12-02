## Rebuild project

- Build only under `product/`. Host-loaded files go in `product/claude/`
  (agents in `product/claude/agents/`, the skill in
  `product/claude/skills/factory/`), never in `product/.claude/`.
- Once the host adapter exists (spec 024), host-loaded files are rendered,
  never written by hand. Edit the portable definition, render with
  `product/claude/` as the target folder, and commit both.
- Outside the host adapter's folder, name no host, model vendor, model or host
  tool (constitution XIII). Refer to tools by class and models by tier. Core
  tests use neutral run records through a fake adapter. Host-format fixtures
  belong only in the adapter's conformance tests.
- Never read, copy or port the scaffold's implementation (root `factory/bin/`,
  root `.claude/`) into the product. Work from the job's spec and from
  `specs/`. The scaffold's files are the tool doing the building, not the
  reference.
- The job's `spec.md` is what you build. Read the spec files it cites in the
  worktree (`.specify/memory/constitution.md` and the named
  `specs/<NNN-feature>/spec.md`) for the details it summarizes. If the feature
  folder has `plan.md`, `data-model.md` or `contracts/`, use their names,
  fields and interfaces exactly as written.
- The stack comes from `AGENTS.md`. Don't add a dependency that `AGENTS.md` or
  an accepted ADR doesn't list. Record any implementation decision that the
  spec and `AGENTS.md` leave open as an ADR in `product/docs/decisions/`.
- Every acceptance criterion gets an automated test in `product/`. Write the
  test first and see it fail. Tests never touch the real `factory/jobs/`, the
  the host's real run records or the real forge.
- In build.md's `## Acceptance criteria`, keep each Given/When/Then scenario
  as the spec words it, and give the test that covers it as the evidence.
- Don't change `specs/`, `.specify/`, `REBUILD.md` or `bootstrap/`, including
  the checkboxes in any `tasks.md`. The merged PR shows what is done.
- Never run Spec Kit's own commands (`/speckit.*`), and above all not
  `/speckit.implement`. This job is the implementation.
