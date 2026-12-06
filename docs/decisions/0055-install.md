# 0055: Install guide, copy tool and permission allowlist

## Context

Spec 022 User Story 1 has an agent install the factory from one prompt by
following an install guide through Check, Copy, Adapt, Verify and Hand over;
User Story 2 is the permission allowlist and its warnings. The spec doesn't
settle where the guide lives, whether the copy step is prose or a tool, where
host-specific steps go, how clashes and refusals differ, what the placeholder
checks script does, how the executable bit survives the copy, or whether the
two new allowlist entries need a changelog entry.

## Decision

1. **The copy is a tool.** `product/factory/bin/factory_install.py`
   (`factory/bin/factory_install.py` installed) is the guide's documented copy
   procedure, so the Independent Test is a unit test. It reuses the updater's
   manifest parser, unsafe-entry rules (021 US1.6), git helpers, ref and
   option checks, `add_allow` and redaction, and adds no rule of its own.
   Being a factory tool, it gets a manifest entry and the two launcher
   entries in the adapter's allowlist.
2. **The guide is `factory/INSTALL.md`.** It must be shipped, and a `docs`
   component is never listed in the manifest, so it lives in the factory
   folder (`product/factory/INSTALL.md`).
3. **Host-specific steps go in the adapter.** AGENTS.md and constitution XIII
   forbid host names outside the adapter folder, so the guide points to
   `factory/hosts/<host>/install.md`. This adapter's notes name the
   permission settings file, the agent guide files, the status line and the
   headless command. They sit beside `adapter.json`, not in `notes/`: the
   conformance suite (024 US5) requires every file in the notes folder to be
   a render note for a portable definition, and there is no `install` role.
4. **Only the shipped config is read.** The tool takes the host folder and the
   permission settings path from the adapter that the `config.json` next to
   it names. It never reads a `config.local.json` in the source clone, which
   belongs to the source's own development, not to the project.
5. **Clashes exit 1, refusals exit 2.** Either way nothing is written. This
   matches the updater's split: 1 needs a human look, 2 is an error. The
   refusals are checked before the clashes, so a refusal shows even when a
   path also clashes.
6. **The executable bit is staged.** Each copied file is written with its
   blob's bytes and then staged with `git update-index --cacheinfo` at the
   blob's mode (`100644` or `100755`), as are the placeholder checks script
   (`100755`) and the pin. On a file system without an executable bit
   (Windows), a later `git add` would otherwise record `100644`. Staging is
   not committing: the hand-over commit is still the agent's. A merged
   permission settings file is not staged, so the project's own unstaged
   changes to it aren't staged with it.
7. **The settings merge.** The shipped file's `permissions.allow` entries that
   the project's file lacks are appended with `add_allow`, in the shipped
   order; everything else stays byte for byte. It prints `merged <path>` even
   when nothing was missing.
8. **The placeholder checks script fails.** It prints one line on stderr
   saying to replace it and exits 1, so an unadapted install never passes
   the Gate.
9. **No changelog entry for the two new allowlist entries.** There is no
   product changelog yet and no installed project, so there is nothing to
   act on. The approver may escalate this as a product decision.
10. **The ignore lines.** The six lines are root-anchored and the un-ignore
    line is `!/factory/bin/` ("the tools folder"). The diagnoses line is
    `/factory/health/diagnoses/`, the folder the spec names, not the whole
    health folder.
11. **LF in installed projects is the guide's job.** The guide states the
    rule and suggests a `.gitattributes` line. The tool writes blob bytes
    as they are and never edits `.gitattributes`, which isn't among the Adapt
    files.

## Consequences

- The tool is run from a clone of the same source it fetches, so its own
  manifest rules and adapter declarations match the copied commit's.
- After the copy, the project's index holds the new files; the agent commits
  them at hand-over, after Adapt and Verify.
- A future change to the unsafe-entry rules or `add_allow` changes both the
  updater and the install, which is intended.
- Before promotion, the tool can't install this repository's own layout
  (`product/`); the smoke test (SC-001) waits for promotion.
