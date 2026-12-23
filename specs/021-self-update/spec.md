# Feature Specification: Self-update

**Feature Branch**: `021-self-update`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 001, 005, 024
**Governs**: `factory/bin/factory_update.py`, `factory/bin/factory_changelog.py`, `factory/agents/factory.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Merge a newer upstream on a branch (Priority: P1)

An installed project records the upstream commit it came from (the upstream
pin). The updater fetches a newer upstream ref and, on a new branch
`factory-update/<short sha>`, updates every shipped file listed in the new
manifest. It commits the result with the pin moved, and pushes nothing.

**Independent Test**: temporary upstream and project repositories. Check the
status line per file, the branch, the commit and the exit code.

**Acceptance Scenarios**:

1. **Given** each case, **Then** the status is: `added` (the project lacked the
   file); `updated` (the project's copy equaled the base version, so it is
   replaced); `merged` (both sides changed it and a three-way merge was clean);
   `conflict` (both changed it; committed with conflict markers);
   `manual` (a gate-protected file that upstream changed: never written; a
   human applies it in a direct PR to the base branch). Unchanged files print
   nothing.
2. **Given** a file the base manifest listed and the new one doesn't, **Then**
   it is `deleted` if the project never changed it, `kept` otherwise, and
   `manual` if it is gate-protected (never deleted).
3. **Given** a conflict, **Then** the exit code is 1. Manual files and manual
   steps don't change the exit code. Errors exit 2.
4. **Given** the executable bit changed upstream, **Then** the project's file
   follows it. **Given** a project copy with CRLF line endings, **Then** it
   still merges.
5. **Given** a dirty tree, a branch that already exists, a non-hex base, a
   missing pin without `--base`, an argument that starts with `-`, or a ref
   that is a refspec, **Then** it refuses. **Given** upstream equals the base,
   **Then** it prints `already up to date at <short>`.
6. **Given** a manifest entry that is absolute, has a backslash, a drive
   letter, an empty, `.` or `..` component, is inside `.git`, has an 8.3 short
   name, is outside the host folder and the factory folder, is project-owned
   (case-insensitively), or isn't a regular file, **Then** the update refuses.
   An unsafe entry in the **base** manifest is only skipped, with a warning.
7. **Given** the base has no manifest, **Then** nothing is deleted, and it says
   so.

---

### User Story 2 - Steps from the changelog (Priority: P1)

Some changes need a step in each project that no file merge can make. The
upstream changelog lists them per entry. **Applied steps** are pure data, so
the updater makes them in its own commit; **manual steps** go to a human.

**Acceptance Scenarios**:

1. **Given** the upstream changelog has entries headed `## #<PR>: <title>`, some
   with a `### Manual steps` bullet list (bullets may continue on lines
   indented two spaces), **Then** after the commit the updater prints
   `manual step #<PR>: <text>` for each step of every entry that is new since
   the base. A base without a changelog counts every entry. No new entries
   means no lines.
2. **Given** a non-UTF-8 changelog or manifest, **Then** it exits 2.
3. **Given** a local rule marker in the local additions of an agent whose
   shipped definition upstream changed, **Then** it prints
   `local rule <id> in <local file>: <agent file> changed upstream; check it still applies`.
4. **Given** new entries with a `### Applied steps` section whose bullets are
   each exactly ``- allow `<entry>` `` or ``- gitignore `<line>` ``, **Then**
   the updater applies them in its update commit, oldest entry first, to the
   files as they are at HEAD: an `allow` step appends `<entry>` to the
   adapter's permission allowlist (024 US4.4; on Claude Code, `permissions.allow`
   in its settings file), and a `gitignore` step appends `<line>` to the ignore file. It adds
   only what is missing, and leaves every other entry, key, line and byte as
   it was: it inserts into the existing list in that list's own separator
   style, creates the `permissions` object or `allow` list only when absent,
   and keeps the files' line endings.
5. **Given** each applied step, **Then** before the commit line it prints
   `applied step #<PR>: added ...` or `applied step #<PR>: ... already in ...`.
   Applied steps never make a file `manual`, and a change upstream made to
   the permission settings file itself is still `manual`.
6. **Given** a new entry whose `### Applied steps` section has any other
   non-blank line (a malformed bullet, a value that is empty, has a backtick,
   leading or trailing whitespace or a control character, or a continuation
   line), or a settings file at HEAD that isn't a JSON object with an object
   `permissions` and a list `allow`, **Then** it exits 2 before it makes a
   branch or files an issue. A malformed step in an entry the base already
   had is ignored.

---

### User Story 3 - The factory files its own update (Priority: P1)

**Acceptance Scenarios**:

1. **Given** `--check` and a newer upstream, **When** no open issue, labeled
   or not, is titled `Update the factory from software-factory`, **Then**
   it files one with no queue label (constitution IV). The body lists the base and new
   commits (as `- Base: <short>` and `- New: <short>` lines), the upstream
   commit log in a code fence longer than any backtick run in the log,
   `## Manual files`, `## Applied steps`, `## Manual steps` (or a `None: ...`
   line for each), and says the factory builds it by running the updater.
   `--check` creates no branch, changes no file and needs no clean tree.
2. **Given** such an issue is already open, or a closed one with that title
   has the line `- New: <new short sha>`, **Then** it says so and files
   nothing.
3. **Given** `--pr`, **Then** after the commit it pushes the update branch and
   opens a PR to the branch it started on, with the same body (its
   `## Applied steps` naming each step the commit applied) plus a
   `## Conflicts` list. A conflicted update still opens the PR. `--pr` refuses
   on a detached HEAD, and `--pr` with `--check` is a usage error.
4. **Given** any URL with credentials in it, **Then** every message and body
   shows it with the credentials removed.
5. **Given** `--check`, **Then** it reads the base from the upstream pin as
   committed on `origin/<base_branch>`, never the working tree's copy, so a
   stale local checkout can't file an update that already merged. `--base`
   still wins. A missing or empty pin there exits 2, saying to pass `--base`.
6. **Given** the update off-switch file exists, **When** `--check` runs,
   **Then** it prints one line and exits 0 without fetching anything.
   `--force` runs it anyway. `--force` without `--check` is a usage error.
   `--request` ignores the off-switch: a person asked.
7. **Given** a plain run or `--pr`, **Then** it fetches `base_branch` from
   `origin` and refuses to start (exit 2) when HEAD is missing any of its
   commits: pull first. It ignores the off-switch.
8. **Given** `--request` (what `/factory update` runs, 016 US4), **Then** it
   has `--check`'s refusals, base, upstream fetch, duplicate rules (over the
   issues that count, US3.10) and issue body, changes no file and makes no
   branch, and on success exits 0 with `UPDATE <n>` (the issue to run) or
   `UPDATE none <reason>` as its last line.
   `--ref`, `--from` and `--base` work as with `--check`. `--request` with
   `--check`, `--pr` or `--force` is a usage error.
9. **Given** `--request` and upstream equals the base, **Then** it prints
   `UPDATE none already up to date at <short>` and writes nothing to the forge.
10. **Given** `--request`, **Then** an update issue, open or closed, counts
    only when it has a job (a record in the jobs folder with its number),
    carries the queue label (`labels.queue`) or was opened by the operator
    (003 FR-010). Any other is ignored; `--check` still counts it.
11. **Given** `--request`, a newer upstream, no open update issue that counts
    and no closed one that counts for the same commit, **Then** it files the
    issue, adds the queue label and prints `UPDATE <n>`.
12. **Given** `--request` and an open update issue that has a job or carries
    the queue label, **Then** it prints `UPDATE <n>`, changes no label and
    files nothing.
13. **Given** `--request` and an open update issue the operator opened, with no
    job and no queue label, **Then** it adds the label and prints `UPDATE <n>`.
14. **Given** `--request`, no open update issue that counts and a closed one
    that does with the line `- New: <new short sha>`, **Then** it prints
    `UPDATE none` with a reason that names that issue, and files nothing.
15. **Given** `--request` and any refusal or failed fetch or forge call,
    **Then** it exits 2 with one line on stderr and no `UPDATE` line. The label
    name is checked before an issue is filed. When the label can't be added,
    the line names the issue and the label, and running it again picks up the
    issue and adds the label.

## Requirements *(mandatory)*

- **FR-001**: The updater MUST never write, or delete, a gate-protected file,
  and MUST never write a project-owned file other than the upstream pin.
- **FR-002**: The gate-protected list it uses MUST equal the Gate's
  factory-owned list. A test keeps the two in step. The updater takes it from
  the Gate, which it imports; the Gate never imports the updater (ADR 0223).
- **FR-003**: The upstream MUST be `--from`, else `upstream_url` from config,
  else the built-in default. The ref defaults to `main`. The default and this
  rule (`factory_config.upstream_url`), the pin path, the changelog path, the
  short SHA length, the regular file modes and the old-pin pattern live in the
  configuration module (001), which the updater and the Gate's US6 allowance
  share; the updater binds them to its own names.
- **FR-004**: Files MUST be written through version control's line-ending
  rules, so that checkouts stay consistent.
- **FR-005**: The update off-switch file MUST make `/factory run` skip the
  check (016), and MUST make `--check` itself skip, wherever it is run from,
  unless `--force`. It MUST NOT affect `--request`.
- **FR-006**: The shipping manifest MUST list every shipped file and only
  those. The project checks script, the metrics script, the eval harness, the
  tests and the developer docs are never listed. A test checks that every
  listed path exists and that every shipped folder's files are listed.
- **FR-007**: After an update, when the local config overrides `models` or
  `host`, the update report MUST say to render the definitions again (024
  FR-009), and the update job's builder does it on the branch.
- **FR-008**: One changelog parser MUST serve the updater and the Gate (005
  US6). It takes text and does no I/O, and yields per entry its PR number,
  its manual steps, its applied steps and its malformed applied-step lines.
- **FR-009**: A changelog heading MUST name a real PR number for the updater
  to read it. While the PR doesn't exist, an entry is headed
  `## #PRNUM: <title>`; the Ledger numbers it when it opens the PR (002
  FR-014), and the factory's source checks fail on a `## #PRNUM:` heading
  left in.

## Success Criteria *(mandatory)*

- **SC-001**: An update never loses a project's tailoring, and never changes a
  file the Gate guards.

## Assumptions

- The changelog is never shipped. It is read from the fetched commits.
- An update that is clean (015) merges with no human, applied steps or not:
  the updater made them, and the Gate checked each allowlist entry against
  upstream (005 US6).
