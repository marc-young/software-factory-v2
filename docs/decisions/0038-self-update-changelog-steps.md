# 0038: The updater acts on the changelog's applied and manual steps

## Context

Spec 021 User Story 2 has the updater read upstream's `CHANGELOG.md` from the
fetched commits and act on the entries that are new since the base: it makes
applied steps (`allow`, `gitignore`) in its update commit and prints manual
steps and local-rule reminders. FR-008 asks for one changelog parser for the
updater and later the Gate (005 US6). The specs leave open how headings and
sections end, what "oldest first" means, how text is inserted into the
permission settings without re-serialising them, which settings files are
refused, the output wording and order, and which file is "the agent file" for
local rules. FR-001 ("never write a gate-protected file") contradicts US2.4,
which appends to the permission settings file.

## Decision

1. **One pure parser.** `factory/bin/factory_changelog.py` has `parse(text)`,
   which returns `Entry(pr, manual, applied, malformed)` in file order, and
   `new_entries(entries, base_entries)`, where a base of `None` (no
   changelog) makes every entry new. It imports no `os`, `subprocess` or
   `pathlib` and opens no file. The Gate doesn't use it yet.
2. **Headings.** Only `## #<digits>` followed by `:` or the end of the line
   starts an entry. Any other level-one or level-two heading, `## #PRNUM:`
   included, ends the current entry, so steps under an unnumbered entry never
   attach to the entry before it (FR-009). A section runs until the next line
   starting with `#`. Level-three headings other than `### Manual steps` and
   `### Applied steps` start no section.
3. **Manual bullets** start with `- `. A line indented exactly two spaces
   continues the previous bullet, joined with one space; other lines are
   ignored. **Applied lines** must be exactly ``- allow `<value>` `` or
   ``- gitignore `<value>` `` with a non-empty value without backticks,
   leading or trailing whitespace or a Unicode `Cc` character. Every other
   non-blank line in an applied section is malformed, kept as the raw line.
4. **Oldest first** is reverse file order, because entries are added at the
   top. Bullets keep their order within an entry.
5. **The allowlist shape is hardcoded.** The allowlist is `permissions.allow`
   inside the adapter's settings file, whose path comes from
   `factory_gate.permission_settings(adapter)`. 021 US2.6 fixes that shape in
   host-neutral words, so no new adapter declaration is added.
6. **Insertion, not re-serialisation.** A small scanner finds the members of
   the top object, of `permissions` and the elements of `allow` with
   `json.JSONDecoder.raw_decode`. New values, written with
   `json.dumps(value, ensure_ascii=False)`, go after the last element with
   the separator between the last two elements; for a one-element list the
   separator is a comma and the whitespace before that element, or `", "`
   when there is none; an empty list gets the values joined by `", "`. A
   missing `allow` or `permissions` is inserted as one new member of its
   parent in the same way, written on one line
   (`"permissions": {"allow": [...]}`). Every other byte, line endings
   included, stays as it was.
7. **Refused settings.** The settings file is checked only when a new entry
   has an `allow` step. A missing or non-regular file, one that isn't UTF-8
   or valid JSON, has a duplicate key at any level, isn't an object, or has a
   non-object `permissions` or non-list `allow` exits 2 before any branch. A
   missing file is not created, because the Gate's allowance (005 US6.4)
   doesn't cover one.
8. **`.gitignore`.** A value is present when a line of the file, without its
   `\r`, equals it. New lines end in CRLF when the file has any CRLF, else LF;
   a missing final newline is added first; a missing file is created with
   mode `100644`. A `.gitignore` that is a folder or not a regular file is
   refused, because writing it would fail after the branch is made.
9. **Output.** Status lines, then ``applied step #<PR>: added `<value>` to
   <file>`` or ``applied step #<PR>: `<value>` already in <file>`` in
   application order, then `committed ...`, then `manual step #<PR>: <text>`
   in file order, then the local-rule lines. A malformed step is reported as
   `malformed applied step in #<PR> at upstream <short>: "<line>"`, the line
   as a JSON string so a tab or control character stays visible on one line.
10. **Local rules** compare the portable definition `factory/agents/<agent>.md`
    of the new manifest between base and new (blob or presence), not the
    rendered host copy, so the core names no host path. Markers are read from
    HEAD's `factory/local/<agent>.md`, which is never written.
11. **FR-001 versus US2.4.** Constitution V's update exception wins: the only
    gate-protected file the updater writes is the permission settings file,
    and only by appending applied `allow` steps. Applied steps never make a
    file `manual`; an upstream change to the settings file itself still does.

## Consequences

- Every refusal, the changelog parse and the step plan run before
  `git checkout -b`, so a refusal leaves branches, HEAD and files unchanged.
- The update commit holds the applied steps with the file changes and the
  pin, so the Gate can check the settings file's diff against the parsed
  steps once 005 US6 is built.
- A project whose settings file is malformed can't update while upstream has
  a new `allow` step; it must fix the file first.
- A settings file written on one line gains new members on that line, and a
  newly created `allow` list is always on one line, whatever the file's
  layout.
