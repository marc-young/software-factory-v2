# 0034: The updater merges a newer upstream on a branch

## Context

Spec 021 User Story 1 adds the updater: it fetches a newer upstream, merges
every shipped file into the project on a local branch and commits the result
with the pin moved (FR-001 to FR-004). The specs leave open the built-in
upstream, the output format, the short SHA length, when a gate-protected file
is `manual`, which files are project-owned, how CRLF copies compare, what an
8.3 short name and a refspec ref are, and the exit code of a refusal.

## Decision

1. **The default upstream** is `https://github.com/marc-young/software-factory-v2.git`,
   this repository, because the product is built and promoted here. `--from`
   wins over `upstream_url` in the merged configuration, which wins over the
   default (FR-003). The ref defaults to `main` and is fetched with no tags.
2. **Output.** One line `<status> <path>` per file on stdout, in manifest
   order, then the dropped files. Warnings (`warning: skipped unsafe base
   manifest entry <path>: <reason>`) and the `no manifest at base <short>:
   nothing deleted` line go to stdout too, so a build report captures them.
   The last line is `committed <short commit> on factory-update/<short>`.
   Refusals and errors are one line on stderr.
3. **`<short>`** is the first 7 hex characters of the new upstream commit.
   The new branch stays checked out, because the builder fast-forwards onto
   it either way.
4. **`manual`** is printed only when upstream changed a gate-protected file
   (blob or mode) and the project's copy differs from upstream's new version.
   When the copy already matches, there is nothing for a human to apply.
5. **Project-owned files** are the Gate's factory-owned files that aren't
   shipped, plus the pin: `factory/checks.sh`, `factory/config.local.json`,
   `factory/metrics.sh`, `factory/rerun.sh`, everything under `factory/local/`
   and `factory/UPSTREAM`. The shipped config `factory/config.json` and the
   adapter's permission settings are gate-protected but shipped, so they may
   be in a manifest and come out as `manual`. The gate-protected set is
   always read from `factory_gate` (`factory_owned_paths`,
   `is_factory_owned`), never copied.
6. **Line endings.** A project copy is compared and merged after turning CRLF
   into LF, so a copy that matches base apart from line endings counts as
   unchanged (`updated`, `deleted`), and a CRLF copy with a non-overlapping
   change merges cleanly. Every write stages a blob with the new upstream
   mode (`update-index --cacheinfo`) and checks it out from the index
   (`checkout-index -f`), so the project's line-ending rules apply (FR-004).
7. **Smallest readings.** An 8.3 short-name component contains `~` followed
   by a digit. A refspec ref contains `:` or `*`, starts with `+`, or fails
   `git check-ref-format --allow-onelevel`.
8. **Exit codes.** 0 for an update without conflicts or already up to date,
   1 when a `conflict` line was printed, 2 for every refusal and error. A
   configuration error is caught and exits 2, not `load_or_exit`'s 1, which
   would read as a conflict.

## Consequences

- An update never writes or deletes a gate-protected file, so the update PR
  passes the Gate's protected-path check; a human applies `manual` files in
  a direct PR to the base branch.
- If the Gate's factory-owned list changes, the updater follows it with no
  change of its own; a test patches the Gate's list to prove it.
- Every check that can refuse runs before the branch is made, and nothing is
  written until every manifest entry is decided, so a refusal leaves the
  project's branches, HEAD and files as they were.
- Changelog steps, `--check`, `--pr`, `--force` and the re-render notice
  (US2, US3, FR-007) are left for later issues.
