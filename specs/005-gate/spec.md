# Feature Specification: Gate

**Feature Branch**: `005-gate`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 001 (also for US6's shared upstream names), 002, 024; 021 for US6 only (the shared changelog parser)
**Governs**: `factory/bin/factory_gate.py`, `factory/bin/factory_nudge.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A script decides whether the branch works (Priority: P1)

After a build round, the Gate runs the project's checks inside the job's
workspace and checks that the branch hasn't touched protected files. It writes
a verdict for the round. No reviewer is spawned on a failing build.

**Why this priority**: it is the factory's main defense against broken code
and against a branch that loosens its own rules.

**Independent Test**: in a temporary repository with a fixture job, make
branches that pass, fail the checks, or touch protected files, and check the
verdict, the record and the exit status.

**Acceptance Scenarios**:

1. **Given** a branch on which the checks exit 0 and no protected file
   changed, **When** the Gate runs, **Then** it writes `round-<N>/checks.md`
   starting `GATE: PASS`, prints one line starting `GATE: PASS`, and exits 0.
2. **Given** checks that exit non-zero, **When** the Gate runs, **Then** the
   verdict is `GATE: FAIL` and it exits 1. The record holds the exit code, the
   time taken and the last 80 lines of output. The full output is saved next
   to it as a log.
3. **Given** the branch edits the project's checks script so that it passes,
   **When** the Gate runs, **Then** the Gate still runs the **main
   checkout's** copy of the checks, and also fails the branch for touching a
   factory-owned file.
4. **Given** a job that hasn't started a build round, **When** the Gate runs,
   **Then** it refuses (exit 2).

---

### User Story 2 - Protected files can't be touched (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a branch that **adds** the local config, a local agent-additions
   file, the local additions folder itself (for example as a link) or the
   metrics script, **When** the Gate runs, **Then** it fails. Factory-owned
   files are protected even against being added.
2. **Given** a local `protected_paths` that is an empty list, **When** a branch
   adds a local agent-additions file, **Then** the Gate still fails: a local
   list can't remove factory-owned files.
3. **Given** a branch that modifies or deletes a file matching a configured
   protected pattern, **Then** the Gate fails. **Given** it only adds a new
   file that matches a configured pattern (and isn't factory-owned), **Then**
   that alone doesn't fail it.
4. **Given** a branch that touches `FACTORY/LOCAL/x.md` (other case), **Then**
   the Gate fails: matching ignores case.
5. **Given** a rename, **Then** both paths count for factory-owned files, and
   the old path counts for configured patterns.

---

### User Story 3 - The builder is nudged before it stops (Priority: P2)

When the builder agent tries to finish, the finish hook (the host adapter's
H7, 024) runs the checks once in its workspace, in fast mode (US4). If they fail, the hook blocks the stop and shows the builder
the last 40 lines and a short instruction: fix it, or report BLOCKED. This is a
nudge only. The Gate still decides.

**Acceptance Scenarios**:

1. **Given** the builder stops with failing checks, **When** the hook runs,
   **Then** the stop is blocked with the message.
2. **Given** the hook already blocked this stop once, **When** the builder
   stops again, **Then** the hook lets it stop.

### Edge Cases

- The checks' output may not be valid UTF-8. It is decoded with replacement,
  never crashing the Gate.
- On Windows, the POSIX shell must be the one found on the PATH (for example
  Git Bash), not a system shell that runs a different environment. The lookup
  lives in `factory_config.find_shell` (001), shared by the Gate, the finish
  nudge and the Ledger's metrics script (009).
- The adapter gives the nudge the job id, from the `Job: <id>.` line of the
  builder's first prompt (024 US4.1). The nudge itself reads no host format.
- On a host without H7, there is no nudge. Nothing else changes.

---

### User Story 4 - Checks run fast for the builder and in full at the Gate (Priority: P2)

The project checks script learns which mode it runs in. The builder and its
finish nudge ask for `fast`, so a slow suite doesn't run twice a round and the
builder's long run doesn't trip the agent's no-progress watchdog. The Gate, the
merge gate and the reruns ask for `full`. A project may instead let its script
pick the mode at the Gate, with its own rule.

**Independent Test**: a fixture checks script that records the mode variable
it received, run through the Gate, the merge gate, the nudge and a rerun, with
each `gate_checks_mode` and with the caller's environment setting the variable
to something else.

**Acceptance Scenarios**:

1. **Given** the default configuration, **When** the Gate or the merge gate
   runs the checks, **Then** the checks get `FACTORY_CHECKS=full`, whatever the
   caller's environment holds.
2. **Given** the finish nudge runs the checks, **Then** they get
   `FACTORY_CHECKS=fast`.
3. **Given** `gate_checks_mode: "auto"`, **When** the Gate or the merge gate
   runs the checks, **Then** `FACTORY_CHECKS` is absent from their
   environment, even when the caller set it. Reruns still get `full` and the
   nudge `fast`.
4. **Given** any other `gate_checks_mode`, **Then** every Gate entry point
   exits 2 before running anything (001).
5. **Given** a checks script that ignores the variable, **Then** it runs
   everything, as before: supporting `fast` is optional.

---

### User Story 5 - A flaky test doesn't cost a round (Priority: P2)

When the checks fail only because of a few named tests, the Gate reruns those
tests through the project's optional rerun script before failing the round.
When they all pass on a rerun, the round passes, and the gate record says
which tests were flaky, so measurement (008) can count them.

**Independent Test**: fixture checks and rerun scripts that name failing tests,
pass on the first or second rerun, keep failing, name too many tests, or name
none. Check the verdict, the `FLAKY:` header, the `## Reruns` section and the
log.

**Acceptance Scenarios**:

1. **Given** any Gate run, **Then** the checks get, in `FACTORY_FAILED_TESTS`,
   the path of a fresh empty file, where they may write the names of their
   failing tests, one per line. The file is removed afterwards.
2. **Given** the checks fail, no protected file changed, they named 1 to 20
   tests, and the main checkout has the rerun script, **Then** the Gate runs
   the main checkout's rerun script in the workspace with each test name as
   its own argument, `FACTORY_CHECKS=full`, and its own empty
   `FACTORY_FAILED_TESTS` file. It tries at most 2 times, each time with only
   the tests still failing.
3. **Given** the rerun script exits 0 and names nothing, **Then** all its tests
   passed. **Given** it exits non-zero, **Then** the tests it named still fail;
   when it names none of its tests, all of them still fail.
4. **Given** every named test passed on a rerun, **Then** the verdict is
   `GATE: PASS`, line 3 of the record is `FLAKY: ["<test>", ...]` (a JSON
   array, in the order the checks named them), the Summary names the flaky
   tests and the number of attempts, and the printed line starts
   `GATE: PASS (flaky: <tests>; ...`.
5. **Given** a test still failing after the last attempt, **Then** the verdict
   is `GATE: FAIL`, with no `FLAKY:` line.
6. **Given** the Gate reran, or skipped the reruns because more than 20 tests
   were named, **Then** the record has a `## Reruns` section, before the checks
   output: per test, its outcome (passed on rerun k, still failing, or not
   rerun) and its first failure line from the log (cut to 200 characters, or
   `(not in the log)`); and per attempt, its exit code, time and tests. The
   full log gets each rerun's output after a `===== rerun <k>: <tests> =====`
   line.
7. **Given** no rerun script, no named tests, or a protected file changed,
   **Then** nothing is rerun, and the record is as in US1.

---

### User Story 6 - An update may add upstream's allowlist entries (Priority: P2)

The updater applies the applied steps of upstream's changelog (021 US2), and an
`allow` step appends an entry to the host permission allowlist, which the Gate
guards. The Gate lets an update branch make exactly those additions. It never
takes the list of allowed entries from the branch, where the builder could
write any commit, file or upstream pin, so it works the list out from upstream.

**Independent Test**: temporary upstream and project repositories. Make update
branches whose allowlist change is exactly upstream's applied steps, adds an
entry upstream doesn't list, reorders or removes an entry, changes another key,
duplicates a key, or points the upstream pin at a commit upstream's `main`
lacks. Check the verdict and the hit.

**Acceptance Scenarios**:

1. **Given** a branch that moves the upstream pin and whose only change to the
   permission allowlist file is appending entries that upstream's changelog
   lists as `allow` applied steps of the entries new since the old pin, **Then**
   that file is no protected-path hit. The `## Protected paths` section has a
   line `allowed: <file> adds <entries> (applied steps from upstream <short>)`,
   and the Summary says the file only adds upstream's applied steps.
2. **Given** the allowed list, **Then** the Gate derived it itself: it fetched
   `main` from `upstream_url` (from the main checkout's configuration, else
   the default upstream the updater uses too, from the configuration module,
   001), checked that the branch's new pin is a full
   40-character SHA on that history and that the old pin (at the merge base)
   resolves to a commit, read the changelog from both upstream commits in the
   object store, and parsed it with the same parser the updater uses (021).
3. **Given** a change that adds an entry upstream doesn't list, adds one twice
   or one already present, changes or reorders an existing entry, or changes
   anything else in the file (compared as parsed JSON, so `true` differs from
   `1` and `1` from `1.0`), **Then** the Gate fails, and the hit names the
   reason. Creating the list, or the object that holds it (on Claude Code,
   `permissions` and `allow`), to hold the entries is allowed.
4. **Given** either version of the file isn't a JSON object, has a duplicate
   key, isn't UTF-8, or isn't a regular file, or the fetch, the pin check or
   the changelog parse fails, **Then** there is no allowance, and the hit
   names the reason.
5. **Given** a branch that doesn't move the upstream pin, **Then** the Gate
   fetches nothing and judges the file as in US2.

---

### User Story 7 - A branch that adds a factory tool may add its allowlist entries (Priority: P2)

The permission conformance rule (022 US2.1) requires allowlist entries for
every `factory/bin/factory_*.py` tool, and the render copies the allowlist to
the host permission settings, which the Gate guards. The Gate lets a branch
that is not an update branch append exactly the entries for the tools it adds.
It derives them itself, from the tool paths in the diff and an entry template
the host adapter declares (`render.permissions_tool_entries`, 024 FR-004).

**Independent Test**: temporary project repositories and a fake adapter that
declares the templates. Make branches that add a tool and append exactly its
entries, an entry for another tool, a missing or extra entry, a reordered
existing entry or another key change, or that rename a tool. Check the verdict
and the hit.

**Acceptance Scenarios**:

1. **Given** a branch that doesn't change `factory/UPSTREAM`, adds (status
   `A`) one or more paths `factory/bin/factory_<name>.py` (case-sensitive,
   `<name>` one or more ASCII letters, digits and underscores, so no
   wildcard, space, colon or line break reaches an entry; any other added
   name is no tool), and whose only change to the permission settings
   (by their exact path) is appending, in any order and each once, every
   entry derived for those tools, none present at the base, **Then** that file
   is no hit, neither as factory-owned nor under a configured pattern. The
   `## Protected paths` section has a line
   `allowed: <file> adds <entries> (entries for the new tools <paths>)`, after
   any other hits, and the Summary has
   `- <file> only adds the allowlist entries for the new tools <paths>.`
   Entries and paths are each in backticks, separated by `, `. The merge-time
   run applies it too. The Approver escalates a PR whose final-round record
   has that line (015 scenario 9).
2. **Given** the allowed list, **Then** the Gate derived it itself: every
   template in the adapter's `render.permissions_tool_entries` (a non-empty
   list of distinct strings, each holding `{path}` exactly once), with
   `{path}` replaced by every added tool path. The adapter is the one the Gate
   loads from the main checkout's hosts folder, never the workspace, and
   nothing else the branch wrote is read for the list.
3. **Given** an adapter without a valid declaration, a branch that deletes any
   `factory/bin/factory_*.py` (a rename too), an entry missing, extra,
   appended twice or already present, an existing entry removed, changed or
   reordered, another key changed (compared as strictly typed JSON, as in
   US6), or a version of the file that is missing or fails the US6.4 checks,
   **Then** there is no allowance, and the hit reads
   `- <status> <file>: factory-owned (no new-tool allowance: <reason>)`.
   Creating the list, or the object that holds it, to hold the entries is
   allowed.
4. **Given** a branch that changes the permission settings but adds no
   factory tool, or changes them only under a path in another case, **Then**
   the Gate judges the file as in US2. A branch that also changes
   `factory/UPSTREAM` is judged by US6, never US7.

---

### User Story 8 - The gate record lists test changes (Priority: P2)

Tests are not protected, so a branch can delete, skip or weaken them and still
pass. With the optional `test_changes` setting, the gate record says what the
branch did to its test files, so a reader sees it. It is information only.

`test_changes` is an object with the keys `paths` (an array of glob patterns
for test files), `test` (a regular expression with at least one capture group;
group 1 is a test's name), `skip` and `assertion` (regular expressions), all
four required, and optionally `run_base_tests` (a JSON boolean, default
`false`; US9). With `run_base_tests`, the checks must work from a clean
checkout, because untracked installs are not in the temporary worktree.

**Independent Test**: temporary repositories and a fake adapter. Make branches
that delete a test file, remove or move a test, add a skip line, remove an
assertion line or only add test files, and run the Gate and the merge-time run
with the setting absent, valid and malformed. Check the record, the verdict and
the exit status.

**Acceptance Scenarios**:

1. **Given** `test_changes` is present and isn't as above (any other type,
   `null` included, a missing required key, an unknown key, a wrong value type,
   a `run_base_tests` that isn't a boolean, a regex that doesn't compile or a
   `test` regex with no group), **When** a round's run or
   a merge-time run starts, **Then** it exits 2 before the checks run, with one
   line naming `test_changes`, and writes no record or log. The Gate makes this
   check itself; other tools don't.
2. **Given** a valid setting, **Then** the compared files are the branch's
   changed paths that match a `paths` pattern (matched as `protected_paths`,
   FR-005). Their contents come from git objects at the merge base and at HEAD,
   never the working tree, decoded as UTF-8 with replacement, CRLF read as LF;
   a side that doesn't exist or isn't a blob has no lines. Each regex is
   searched in one line at a time, so a line counts at most once. A `test`
   match whose group 1 took no part is ignored.
3. **Given** the comparison, **Then** the record's `## Test changes` section,
   after `## Protected paths` and before `## Reruns` and `## checks.sh`, lists
   one line per item, in this order:
   - `- deleted: <path>` for a deleted file, or `- modified: <path>` for any
     other change but an add, in diff order, mixed;
   - `- removed test: <name>` for each name with fewer definition lines, summed
     over all compared files, at HEAD than at the merge base, once, in the
     order names first appear at the merge base;
   - `- more skip lines: <path> (<before> -> <after>)` for each file on both
     sides with more `skip` lines at HEAD;
   - `- fewer assertion lines: <path> (<before> -> <after>)` for each file on
     both sides with fewer `assertion` lines at HEAD.

   Added files are never listed, but their test names count at HEAD, so a test
   moved to a new file is not removed. A rename is a delete plus an add.
4. **Given** nothing to list, **Then** the section is `None.`. **Given** no
   `test_changes` setting, **Then** it is `Not configured.`.
5. **Given** the setting is configured, **Then** the last line of `## Summary`
   is `- Test changes: <a> files modified or deleted, <b> tests removed, <c>
   files with more skip lines, <d> files with fewer assertion lines.`, zeros
   included, the words unchanged for 1. Without the setting there is no such
   line.
6. **Given** any run, **Then** the verdict, reasons, printed line, exit code,
   header lines, reruns and log are the same with the setting absent or
   configured, whatever is listed.
7. **Given** a merge-time run, **Then** `merge-checks.md` has the same section
   and Summary line. The record the Ledger writes when it skips that run (007)
   has neither.

---

### User Story 9 - The base branch's tests run against the new code (Priority: P2)

A branch can rewrite an old assertion to match new, wrong behavior and still
pass. With `test_changes.run_base_tests`, the Gate also runs the checks with
the branch's modified and deleted test files as they were at the merge base,
and the record says what failed. It is information only: the code reviewer
checks each failing old test against the spec (014).

**Independent Test**: temporary repositories, a fake adapter and a fake checks
script. Make branches that break an old assertion, delete a test file, only add
test files or fail the checks, and run the Gate and the merge-time run with the
setting on, off and malformed, and with a worktree that can't be prepared.
Check the record, the log, the verdict, the exit status, and that the
workspace is unchanged and the temporary worktree is gone.

**Acceptance Scenarios**:

1. **Given** all of these, **Then** the Gate makes a second run of the checks:
   `run_base_tests` is `true`; the run is a round's run, not a merge-time run;
   the round's checks passed (exit 0, or a flaky pass); and at least one
   changed path that matches `paths` has a status other than `A`.
2. **Given** a second run, **Then** the Gate creates a new folder in the system
   temporary folder and, in it, a detached worktree of the record's `COMMIT` in
   a folder named for the job id. In that worktree only, it restores every
   modified and deleted file that matches `paths` from the merge base, each
   path taken literally, not as a pattern. It runs the main checkout's checks
   script there, with `FACTORY_CHECKS=full` in every `gate_checks_mode` and a
   new `FACTORY_FAILED_TESTS` file, once, with no reruns.
3. **Given** a passing run, a failing run, a failed preparation or an exception
   passing through, **Then** the temporary worktree, its folder and its git
   registration are removed, and the job's workspace (files, index, HEAD,
   branch) is unchanged.
4. **Given** the second run happened, **Then** `round-<N>/base-tests.log` holds
   its full output, and `checks.md` ends with this section, after the
   `## checks.sh` block:
   - the heading `## Base tests`;
   - `Restored from the merge base:` and one `- <path>` line per restored
     file, in diff order;
   - `Exit <code> after <seconds> seconds.` with one decimal;
   - `Failed tests:` and one `- <name>` line per test named through
     `FACTORY_FAILED_TESTS`, or the one line `Failed tests: none named.`;
   - the last 80 lines of the output in a fenced block, with the fence rule of
     `## checks.sh`.
5. **Given** the worktree can't be prepared, or the second run can't be started
   or saved, **Then** the section is `## Base tests` and one line
   `Not run: <reason>`, and the round goes on.
6. **Given** any run, **Then** the second run changes no verdict, reason,
   printed line, exit code, header line, `## Summary` line, other section or
   `checks.log`. When scenario 1 doesn't hold, the record has no `## Base
   tests` section and no `base-tests.log` is written. A merge-time run writes
   neither.

## Requirements *(mandatory)*

- **FR-001**: The Gate MUST run the main checkout's project checks script with
  the job's workspace as the working directory, setting `FACTORY_CHECKS` as
  US4 says and `FACTORY_FAILED_TESTS` as US5 says.
- **FR-002**: The Gate MUST compare the branch with the merge base of
  `origin/<base>` and HEAD.
- **FR-003**: Factory-owned files MUST be: the host permission settings, the
  checks script, the shipped config, the local config, the local additions
  folder and everything in it, the metrics script, and the rerun script. Any
  add, modify, delete or rename of one of them fails the branch, whatever the
  configured list says, except the applied-step allowance of US6 and the
  new-tool allowance of US7.
- **FR-004**: Configured `protected_paths` MUST fail a branch that modifies or
  deletes a matching file, except the host permission settings under the
  applied-step allowance of US6 and the new-tool allowance of US7.
- **FR-005**: Patterns MUST be glob patterns in which `*` also matches `/`,
  matched case-insensitively on every platform.
- **FR-006**: The gate record MUST start with `GATE: PASS|FAIL`, then
  `COMMIT: <full sha>`, then `FLAKY: <JSON array>` only on a flaky pass (US5),
  then a blank line, then `## Summary` (checks passed/failed with exit and
  seconds; protected paths changed or none, and the allowance when US6
  applied, or `- <file> only adds the allowlist entries for the new tools
  <paths>.` when US7 applied; the short commit; the flaky tests, if any; and,
  last, the `- Test changes: ...` counts line when `test_changes` is set,
  US8.5), `## Protected paths`, `## Test changes` (always, US8), `## Reruns`
  when US5.6 applies, and `## checks.sh` with the last 80 lines of the first
  checks run, then `## Base tests` when US9.1 applies. The base tests' full
  output is `round-<N>/base-tests.log` (US9.4).
- **FR-007**: A merge-time run (007) MUST write the same record as
  `merge-checks.md` (and its log), noting that the branch was synced with the
  base. It makes no base tests' run (US9).
- **FR-008**: Exit codes: 0 pass, 1 fail, 2 usage or environment error.
- **FR-009**: The verdict is PASS only when no protected file changed **and**
  the checks exit 0 or every test they named passed on a rerun (US5).
- **FR-010**: The changelog parser that US6 uses MUST be the updater's own
  (021 FR-008), so the Gate allows exactly what the updater applies. The pin
  path, changelog path, default upstream and `upstream_url` rule that US6
  shares with the updater come from the configuration module (001), so the
  Gate never imports the updater; the updater imports the Gate (ADR 0223).

## Success Criteria *(mandatory)*

- **SC-001**: No branch that touches a factory-owned file can reach review.
- **SC-002**: Every scenario above passes in automated tests.

## Assumptions

- The project's checks script is fast, deterministic, non-interactive, and
  rewrites no files. That is the project's duty, stated in 022.
- Tests are **not** protected: features must be able to change them. With
  `test_changes` set, the Gate lists test changes (US8), as information only.
  The code reviewer still catches weakened tests (014), including an assertion
  loosened in place, which the Gate doesn't detect. With `run_base_tests`, an
  old test can also fail for another reason, such as a changed shared helper or
  a check that depends on the branch or the path, so a failure is a thing to
  check, not a verdict (US9).
- The base tests' run costs a second full checks run, so it is off by default.
  Its seconds are not gate machine time (008).
- Naming failing tests is the checks script's promise that every other step
  (lint, build, the rest of the suite) ran and passed: the Gate trusts a
  non-empty list to mean "only these tests failed". More than 20 failing tests
  isn't flakiness.
- With `gate_checks_mode: "auto"`, a skip rule in the project's script that
  misses a path lets a branch skip tests that would have failed. The project
  owns that risk. The checks script is still factory-owned and read from the
  main checkout, so a branch can't change the rule.
- The rerun script is project-owned and optional. Without it, nothing changes.
