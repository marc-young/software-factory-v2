# 0044: The Gate lets an update add upstream's allowlist entries

## Context

Spec 005 User Story 6 and FR-010 build constitution V's first narrow exception
to "a branch cannot change its own judges": an update branch may append to the
host permission settings exactly the `allow` applied steps that upstream's
changelog lists (spec 021 US2, ADR 0038). Until now every change to that file was a
factory-owned hit (ADR 0024). The Gate must work the allowed list out itself,
from upstream, because the builder can write any commit, file or pin on the
branch. The specs leave open when the Gate fetches, how a refused allowance is
reported, the exact record lines, how the Gate shares the updater's upstream
URL and parser without an import cycle, how "compared as parsed JSON" treats
types and key order, and whether appended entries must keep the updater's
order.

## Decision

1. **When the fetch happens.** The allowance is considered only when the
   branch's changes (`git diff --name-status --no-renames` from the merge
   base) include both `factory/UPSTREAM` and the permission settings path,
   each by its exact path. Only then does the Gate fetch, with
   `git fetch --no-tags --quiet <url> main` in the job's workspace, and
   resolve `FETCH_HEAD`. A branch that doesn't move the pin fetches nothing
   (US6.5), and a branch that moves the pin without touching the file has
   nothing to allow, so it fetches nothing either. A path that matches only
   when case is ignored gets no allowance and keeps the US2 hit.
2. **Nothing from the branch on trust.** Both pins are read from git objects
   (`factory/UPSTREAM` at HEAD and at the merge base), never from the working
   tree. The new pin must be 40 hex characters, resolve to a commit and be
   `FETCH_HEAD` or an ancestor of it (`git merge-base --is-ancestor`). The old
   pin must pass the updater's `HEX` rule, which keeps ref names and options
   out of git's arguments, and resolve to a commit after the fetch. The URL
   is `upstream_url` from the main checkout's merged configuration, else the
   updater's `DEFAULT_UPSTREAM`; a URL starting with `-` is refused.
   `CHANGELOG.md` is read at both upstream commits from the object store, as
   strict UTF-8. The branch's own `CHANGELOG.md` is never read.
3. **One parser, no import cycle.** The Gate calls `factory_changelog.parse`
   and `factory_changelog.new_entries`, the updater's parser (021 FR-008), and
   never copies them. `factory_update` imports `factory_gate` at module level,
   so the Gate imports `factory_update` inside a function
   (`allowance_names()`), at run time, and takes `DEFAULT_UPSTREAM`,
   `upstream_url()`, `PIN`, `CHANGELOG`, `HEX`, `SHORT` and `REGULAR_MODES`
   from it. There is one definition of the upstream URL in
   `product/factory/bin/`, and `factory_update` is unchanged.
4. **The file at both commits.** Each version must be a regular blob (mode
   `100644` or `100755`, never a link), strict UTF-8 and a JSON object with no
   duplicate key at any depth (`object_pairs_hook`), with `permissions` an
   object and `permissions.allow` a list when present, as the updater
   requires of HEAD's copy.
5. **Strict-type comparison.** Parsed JSON values are compared with their
   Python types, so `true` differs from `1` and `1` from `1.0`, which Python's
   `==` would call equal. Object key order and whitespace are ignored,
   because the spec compares parsed JSON. List order counts everywhere.
6. **The change.** HEAD's `permissions.allow` must start with the base's list,
   unchanged, then append at least one entry. Each appended entry must be an
   `allow` value of the new changelog entries, appear once and not be in the
   base's list. Everything else, with `permissions.allow` left out of both
   versions (and a `permissions` that the branch created only to hold the
   list), must be equal. The appended entries may come in any order: the spec
   forbids reordering existing entries only, and the updater's order (oldest
   entry first) is its own detail.
7. **The reason form.** A considered allowance that doesn't apply leaves the
   factory-owned hit, and its line names the reason:
   `- <status> <file>: factory-owned (no applied-step allowance: <reason>)`.
   Each failure has its own reason text naming the offending value: a pin, the
   URL (`cannot fetch main from <url>`), the changelog commit, the duplicate
   key, which commit's version (`the merge base` or `HEAD`), or the entry.
   Every git, decode and JSON failure is a reason, never an exit 2 or an
   exception: the allowance fails closed. A hit whose allowance wasn't
   considered keeps ADR 0024's line.
8. **The record lines.** On success the file is not a hit (FR-009 is
   unchanged), `## Protected paths` ends with
   `allowed: <file> adds <entries> (applied steps from upstream <short>)`
   after any hit lines, the entries in file order, each in backticks, and
   `## Summary` gets `- <file> only adds upstream's applied steps (upstream <short>).`
   after the protected-paths line. `None.` appears only with neither hits nor
   an allowed line. The printed verdict line is unchanged. The merge-time run
   goes through the same `decide()`, so `merge-checks.md` carries the same
   lines.

## Consequences

- An update branch made by the updater passes the Gate without a human
  editing the permission file, and any other change to that file still fails
  the branch, with a reason a reviewer can act on.
- The Gate needs network access to upstream only for update branches, and a
  failed fetch fails the branch rather than the Gate. The fetch leaves only
  fetched objects and `FETCH_HEAD` behind.
- The allowance depends on the updater's module for its constants and URL
  rule; a change there changes the Gate's rule in the same place, which is
  what FR-010 asks for.
- An allowed file never hides another hit: a branch that also changes, say,
  `factory/checks.sh` still fails (FR-003, SC-001).
