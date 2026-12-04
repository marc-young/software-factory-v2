# 0024: The Gate protects configured paths

## Context

Spec 005 User Story 2 extends the Gate of ADR 0022. Besides the fixed
factory-owned files, the merged configuration's `protected_paths` now fail a
branch that modifies or deletes a matching file (FR-004). Patterns are globs
in which `*` also matches `/`, matched case-insensitively on every platform
(FR-005), and a rename counts both paths for factory-owned files but only
the old path for configured patterns (US2.5). The specs leave open which diff
statuses count as "modifies or deletes", how case is ignored, which label a
path gets when it is both kinds, and how the record and the printed line
word the hits.

## Decision

1. **Statuses.** Configured patterns count on every diff status but `A`:
   `M`, `D` and `T` (a type change rewrites the file, so it is treated as a
   modify). With `--no-renames` a rename is `D <old>` plus `A <new>`, so the
   old path counts and the new one doesn't, with no separate rename
   detection. Factory-owned files still count on every status, and the
   configured list never removes one: an empty local list protects them all
   the same.
2. **Matching.** Patterns are matched with `fnmatch.fnmatchcase` on the
   `casefold()` of both the pattern and the path. `fnmatchcase` turns `*`
   into "any run of characters", `/` included, and never consults the OS,
   unlike `fnmatch.fnmatch`, whose case handling differs between Windows
   and POSIX. Pattern syntax is the standard library's (no `**`, no
   negation). Factory-owned files keep exact-path and folder-prefix
   matching, now on case-folded strings, so `FACTORY/LOCAL/x.md` is
   factory-owned.
3. **One hit per path.** Each changed path is checked once, in diff order. A
   factory-owned path is labelled factory-owned even when a configured
   pattern matches it too, because that is the stronger rule and the shipped
   configuration lists factory-owned files in `protected_paths` as well.
   Otherwise the hit names the first configured pattern that matched, in
   list order.
4. **The record.** `## Protected paths` has one line per hit:
   `- <letter> <path>: factory-owned` or
   `- <letter> <path>: matches protected pattern <pattern>`, or `None.`. The
   Summary's second line becomes `- Protected paths changed: <list>.`, each
   entry `<path> (factory-owned)` or `<path> (pattern <pattern>)`, or
   `none`. The Summary keeps three lines, and the header, the sections and
   their order stay as ADR 0022 decision 10 set them.
5. **The printed line.** It keeps the ADR 0022 shape; its protected-path
   reason becomes `protected paths changed: <paths>`, naming the paths only.
   Exit codes stay 0, 1 and 2.

## Consequences

- A branch can't loosen its own rules (constitution V): the factory-owned
  list is fixed in the Gate, and the Gate reads `protected_paths` from the
  main checkout's merged configuration, never from the branch.
- A branch may add new files under a configured pattern; only changing or
  removing what is already there fails it.
- The same configuration gives the same verdict on every OS, because no
  matching depends on the filesystem's or the platform's case rules.
- The Summary and the printed reason no longer say "factory-owned paths
  changed". The Ledger reads only the `GATE:` and `COMMIT:` lines, so
  nothing else depends on that wording.
