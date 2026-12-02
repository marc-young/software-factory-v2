## Rebuild project

- The job's acceptance criteria are copied from a story in `specs/`. Check that
  each one has a test in `product/` that would fail if the behavior broke.
  Missing or vacuous tests (asserting nothing, or asserting only that a
  command ran) are CHANGES.
- Check the change against the constitution (`.specify/memory/constitution.md`),
  especially: one clear error line and no stack traces (XII); nothing written
  into the workspace beyond source files (XII); issue text only as quoted data
  (IV); a single writer of job records (II).
- Code copied or ported from the scaffold (root `factory/bin/`, root `.claude/`)
  is CHANGES: the product is built from the specs.
- Product host files under `product/.claude/` instead of `product/claude/` are
  CHANGES.
- A host, model vendor, model or host tool name in a product file outside the
  host adapter's folder (spec 024, constitution XIII) is CHANGES. Configuration
  defaults and price rows are the only exception. So is a core test that uses
  a host-format fixture instead of neutral run records.
- A hand edit to a rendered definition, or a portable definition changed
  without its rendered file, is CHANGES.
