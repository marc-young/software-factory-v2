# 0099: The product's shipping manifest and its test

## Context

Spec 021 FR-006 asks for a shipping manifest that lists every shipped file
and only those, and a test that every listed path exists and every shipped
folder's files are listed. Spec 022 US1.2 gives the format. ADR 0034 left the
manifest itself out of the updater job. The specs leave open how installed
paths map to `product/` before promotion, whether the manifest lists itself,
which files inside the shipped folders are not shipped, and what a "shipped
folder" is.

## Decision

1. **Installed paths.** `product/factory/manifest.txt` lists paths as an
   installed project has them (`.claude/agents/builder.md`,
   `factory/bin/factory_gate.py`), because the updater and the installer read
   it from a project root, and `factory_update.unsafe_reason` refuses
   anything outside the host folder and `factory/`. Until promotion
   (`REBUILD.md`), the test maps the host folder, read from the adapter that
   `product/factory/config.json` names (`render.host_folder`), to
   `product/claude/`, and `factory/` to `product/factory/`. The manifest is
   the one file outside the adapter's folder that names the host folder and
   the adapter's folder, because those are the installed paths it must list.
2. **The manifest lists itself.** Installed projects read it (the spec
   writer's overlap research searches the files it doesn't list), and the
   updater accepts it.
3. **Never listed.** Besides the project-owned files
   (`factory_update.is_project_owned`: the checks and metrics scripts, the
   rerun script, the local config, `factory/local/` and the pin), the test
   holds one named set `NEVER_LISTED` of path components and paths:
   - `tests`: the product's tests and the adapter's conformance tests and
     fixtures, although they sit inside the shipped
     `factory/hosts/claude-code/` folder (FR-006);
   - `evals`: the eval harness (FR-006);
   - `docs`: the developer docs, `docs/decisions/` included (FR-006);
   - `.gitignore`: ignore entries are project-owned, written by the installer
     and by applied steps (022 US1.3), so `product/factory/.gitignore` is not
     shipped;
   - `CHANGELOG.md`: the changelog is never shipped (021 Assumptions);
   - `factory/limits.json`: the limits recorder's runtime snapshot.
4. **Shipped folders** are the host folder and the factory folder, walked
   recursively on the filesystem, minus the never-listed files. Every other
   file found there must be listed, so a new shipped file left out of the
   manifest fails the test with its installed path. The walk keeps the test
   free of subprocesses; `factory/limits.json` is the only runtime file the
   product's ignore rules hide in a shipped folder.
5. **Safety.** The test runs `factory_update.unsafe_reason` on every entry
   against a tree built from the product files (mode `100755` when the owner
   may execute the file, `100644` otherwise, `120000` for a symlink), with the
   permissions path from `factory_gate.permission_settings`.

## Consequences

- Every PR that adds a shipped file must list it, or the product tests fail.
  A new file that should not ship needs a rule in `NEVER_LISTED`, which a
  reviewer sees.
- The test reads only `product/` and writes nothing.
- At promotion, `product/*` moves to the repo root and `product/claude/`
  becomes `.claude/`, so the test's folder mapping changes with it.
