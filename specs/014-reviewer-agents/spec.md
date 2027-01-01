# Feature Specification: Reviewer agents

**Feature Branch**: `014-reviewer-agents`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 010
**Governs**: `factory/agents/reviewer-code.md`, `factory/agents/reviewer-security.md`, `factory/agents/reviewer-ui.md`, `factory/agents/reviewer-ux.md`, `factory/bin/factory_browse.py`

## Overview

Four review lenses run in parallel on a round that passed the Gate: **code**
(always), **security** (security surface), and **ux** and **ui** (ui surface).
They read the diff for what scripts can't judge. They never re-run the test
suite, which already passed.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Shared review behavior (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a review round, **Then** each reviewer reads the agent guide, the
   spec and the build report, the commit log and the diff from the merge base,
   and the changed files in full where the diff isn't enough.
2. **Given** round 2 or later, **Then** it reads its own review from the last
   round that had reviews, and checks whether each finding was fixed.
3. **Given** its review, **Then** it saves it by passing the text to the
   **main checkout's** Ledger review operation as data, never through the
   workspace's copy (that copy is the branch under review). It replies with
   the line the Ledger printed.
4. **Given** the Ledger refuses because of the verdict line, **Then** the
   reviewer fixes the review and saves again. **Given** any other refusal,
   **Then** it replies with the error line, and never writes the file another
   way.
5. **Given** review text that contains a line equal to the data delimiter,
   **Then** it picks another delimiter, so the review reaches the Ledger
   unchanged.
6. **Given** a reviewer confirms a specific finding by running a command,
   **Then** it never uses a mode that rewrites files.

---

### User Story 2 - Code lens (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a change, **Then** it checks: correctness against the spec's
   requirements (edge cases, missing awaits, unhandled errors, off-by-one or
   wrong-path bugs); simplicity (no speculative options, fallbacks, hidden
   defaults or swallowed errors); reuse of existing helpers; the repo's
   conventions and comment density; doc updates; tests for new behavior; and
   that no existing test was **weakened, skipped or special-cased** to pass;
   short commit messages and nothing stray committed.
2. **Given** commit trailers or attribution, **Then** it never asks for them
   to change: the builder runs on another model.
3. **Given** a diff that makes a method, its parameter list, its nesting or its
   branch count smaller, **Then** it checks that the cause went away and not
   just the number, and asks for CHANGES when: a method is split into helpers
   that mean nothing on their own (one caller each, passing the same long
   state along); conditions are merged or folded into nested conditional
   expressions only to cut the branch count; parameters are bundled into a
   type named after the method instead of a domain concept; behavior changes
   or a test is weakened in the name of a cleanup; or a new inline suppression
   or loosened linter or analyzer configuration appears. A gamed fix is a
   convention break or a spec gap, not taste, so it goes under Findings.
4. **Given** the build report explains why a finding was left unfixed, **Then**
   the review judges whether the reason holds, and says so.
5. **Given** a change that leaves a spec named by the agent guide out of date,
   **Then** the code lens asks for CHANGES, as it does for a missing doc
   update.
6. **Given** its review is ready to save, **Then** the code lens runs the save
   block (the `cd`, the main checkout's Ledger review command and the heredoc)
   as one shell call with nothing else in that call, never tests the Ledger,
   Python or heredocs first, and never calls `review` without the heredoc,
   because the Ledger reads standard input until it ends.
7. **Given** a review of a round, **Then** the code lens reads the round's gate
   record (`round-<N>/checks.md`, only when the file search finds it) and
   compares the build report's `## Changed tests` with the diff and the
   record's `## Test changes`. An existing test (a test present at the base)
   that is changed, removed or skipped needs one of two reasons: the spec
   changes the behavior it checks (a behavior change that the user's feedback
   asks for counts as one the spec makes), or a refactor moves what it calls.
   A new test needs none, and a change to a helper, fixture or set-up counts
   only when it changes what an existing test checks, for each such test. A
   missing line, or a reason that the spec doesn't support, is a finding that
   names the test and its file, and the verdict is CHANGES. When the record or
   its `## Test changes` section is absent, or the section says
   `Not configured.`, it uses the diff alone, and the absence is not a finding.
   A `modified:` entry for a file where no existing test was changed, removed
   or skipped needs no line. When a line gives a feedback file as its reason,
   it reads that file.
8. **Given** a gate record with a `## Base tests` section (005 US9) that shows
   a non-zero exit, **Then** the code lens finds each old test that failed
   (from the named tests, the output tail or `round-<N>/base-tests.log`) and
   checks it against the spec. A failure that a behavior change in the spec
   explains is expected (a behavior change that the user's feedback asks for
   counts, as in scenario 7). Any other failure is a finding that names the
   test and its file, and the verdict is CHANGES. A missing section, or a
   `Not run:` line, is not a finding.

---

### User Story 3 - Security lens (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a change, **Then** it checks: access control on every new or
   changed endpoint, handler, query and storage rule; input validation and
   escaping into SQL, shells, paths and templates; XSS through raw HTML,
   markdown, the DOM, URLs and meta tags; data exposure in responses, logs and
   errors; payments and identity (webhook signatures, privilege grants); abuse
   (rate limits on public endpoints); secrets in commits; new dependencies.
2. **Given** a pre-existing issue that the change didn't make worse, **Then**
   it goes under Notes and doesn't block.

---

### User Story 4 - UX and UI lenses look at the page (Priority: P1)

**Acceptance Scenarios**:

1. **Given** a change that shows up on a page, **Then** the reviewer starts the
   dev server from the agent guide on its port. It starts every server as a
   background task the host tracks (H12, 024), holding only the server command (never with `&`,
   `nohup`, subshells or chained commands), checks in a separate call that the
   port answers, and looks at the page only through the factory's browser tool
   (US5), run from the main checkout as the Ledger is, never calling a browser
   program itself. It closes its session with the tool's `close` command.
2. **Given** no dev server is documented, **Then** it tries the project's other
   documented way to view the change, then a static file server for the changed
   HTML. A missing dev server is never by itself a reason to skip looking.
3. **Given** it could not look at a change that shows up on a page, **Then** it
   writes `LOOKED AT: nothing (<reason>)`, and its verdict **must** be CHANGES,
   with a finding that says what the builder or project must provide so a
   reviewer can look. A failure line from the browser tool (US5) counts as not
   being able to look.
4. **Given** no user-facing change, **Then** it may PASS with
   `LOOKED AT: nothing (no page change)`.
5. **UX** checks: the flow keeps the spec's promise with no dead ends;
   loading, empty and error states; each kind of user affected (signed out,
   signed in, roles); short, plain, consistent copy; accessibility (real
   buttons and links, labels, focus order, keyboard, alt text); phone width.
6. **UI** checks, with screenshots at desktop and phone widths: it matches the
   app's colors, type scale, spacing, radii and backgrounds; it uses the
   existing styling system rather than one-off CSS or hard-coded colors where a
   theme value exists; alignment, rhythm, hierarchy, no overflow at desktop
   width or at phone width, both of the page and of an element out of its
   container (a card, chip, cell or panel); readable contrast. When the change
   shows text whose length varies, the reviewer looks at it with the longest
   value the spec or the code allows, without spaces when spaces aren't
   guaranteed, using fixture data in its own temp folder, and names the long
   values it tried in the `LOOKED AT` line.
7. **Given** either lens, **Then** it never signs in or submits forms, because
   the dev server may talk to real services.

---

### User Story 5 - The browser tool keeps the lenses on their own session and port (Priority: P1)

The UX and UI lenses, and the builder (013 US2), look at pages through one
factory tool,
`python3 -B factory/bin/factory_browse.py <job id> <lens> <command> [<args>]`,
which builds the session name and the URL itself, so 010 FR-008 holds in code.

**Independent Test**: run the tool with a fake command runner, temporary
config files and a temporary temp root; no test starts a browser.

**Acceptance Scenarios**:

1. **Given** a job id matching `^[0-9]{3}-[a-z0-9]+(-[a-z0-9]+)*$` and the lens
   `builder`, `ui` or `ux`, **Then** the session is `<job id>-builder` for the
   lens `builder` and `<job id>-reviewer-<lens>` for `ui` and `ux`, and the
   port is `ports.base + ports.step * <job number>` plus the lens's offset
   (025 FR-004: `builder` for the builder, `reviewer-<lens>` for a reviewer),
   from the merged configuration. Every backend call is
   `[<backend>, "--session", <session>, ...]`, an argument list with no shell.
   The backend is the module constant `agent-browser`; there is no setting for
   it.
2. **Given** a command, **Then** the tool makes these backend calls and prints
   on success:
   - `open <path> <width> <height>`: `set viewport <width> <height>`, then
     `open http://localhost:<port><path>`; prints
     `OPENED http://localhost:<port><path> <width>x<height>`. The viewport is set
     once. When the `open` call exits non-zero and its stderr or stdout holds
     `ERR_CONNECTION_REFUSED`, the tool pauses 0.5 seconds and makes the same
     call again, for at most 10 seconds in total from just before the first
     `open` call: no pause or further call starts that would pass that limit.
     The path may be
     given with or without its leading `/`; without one, it is taken as
     `/<path>`, so an empty path is `/`. Git Bash rewrites `/<page>` into
     `<root>/<page>` and `#/<page>` into `#<root>/<page>`, `<root>` being its
     install folder, the folder that holds `usr/bin/msys-2.0.dll` (found by
     that file, never by a fixed location). When the path, after one optional
     leading `#`, starts with a drive path to such a folder, the folder and
     its following `/` are replaced with `/` and the `#` is kept, so
     `#<root>/runs/x` opens `/#/runs/x`. Every other path that, after one
     optional leading `#`, matches `^[A-Za-z]:` (a drive path) is refused with
     one line that says to write the page path without the leading `/`, for
     example `open dashboard.html <width> <height>`. Whitespace and control
     characters are refused, checked on the restored path. Width and height
     are integers from 100 to 4000.
   - `wait <ms>`: `wait <ms>`, an integer from 1 to 60000; prints
     `WAITED <ms>`.
   - `screenshot <name>`: the name matches `^[A-Za-z0-9][A-Za-z0-9_-]*$`; the
     tool creates `<system temp>/factory-browse/<session>/`, calls
     `screenshot <that folder>/<name>.png` and prints the file's absolute path.
   - `eval <expression>`: `eval` with the one argument `{`, a line break, the
     expression, a line break, `}`, so each call runs in its own block and a
     top-level `const` or `let` never clashes with a later call on the same
     page; prints the backend's output unchanged. When that call exits non-zero
     and its stderr or stdout holds `Illegal return statement`, the tool makes
     one more `eval` call with the expression in the function form `(() => {`,
     a line break, the expression, a line break, `})()`, prints nothing from the
     first call and prints the second call's output unchanged. The function
     form is never tried first.
   - `click <selector>`: prints `CLICKED <selector>`.
   - `focus <selector>`: `focus <selector>`; prints `FOCUSED <selector>`.
   - `press <key>`: `press <key>`, the key matching
     `^[A-Za-z0-9]+(\+[A-Za-z0-9]+)*$` (for example `Enter` or `Shift+Tab`);
     prints `PRESSED <key>`.
   - `close`: prints `CLOSED <session>`.
   An expression or a selector is one non-empty argument that does not start
   with `-`.
3. **Given** a wrong argument count, a bad job id, lens, command, number,
   path, name, expression, selector or key, or a missing or invalid
   configuration, **Then** the tool exits 2 with one line on stderr and makes
   no backend call. The line for a bad lens names `builder`, `ui` and `ux`.
4. **Given** a backend that can't be run, **Then** it exits 1 with
   `factory_browse: cannot run agent-browser: <reason>`. **Given** a backend
   that exits non-zero, **Then** it exits 1 with
   `factory_browse: agent-browser <command> failed: <detail>` (the first
   non-empty of stderr, stdout or `exit <n>`, on one line), except where
   scenario 2 repeats a refused `open` or runs `eval` again after
   `Illegal return statement`. An `open` still refused at the limit exits 1
   with the last attempt's detail and prints no `OPENED` line; a failing second
   `eval` call exits 1 with its own detail, with no third call. Any other
   failure exits 1 after that one call. A failing `set viewport` is never
   retried and makes no `open` call. Every stderr line starts
   `factory_browse: `.
5. **Given** the tool's tests, **Then** the backend runs through one command
   runner that they replace with a fake, as the forge client's tests do.
   **Given** the default runner and a backend that resolves on `PATH` to a
   batch file (`.bat` or `.cmd`) that the tool parses as an npm shim (the last
   `"%dp0%\<relative path>"` or `"%~dp0\<relative path>"` on the line holding
   `%*`, naming an existing `.js` or `.exe` file, with no `%` or `"` in the
   path), **Then** the tool runs that target as an argument list with no
   command interpreter, every argument unchanged: a `.js` target through
   `node` (the shim's own `node.exe` when it exists, else `node` on `PATH`; exit
   1 with `cannot run` when neither exists), an `.exe` target directly.
   **Given** a batch file would still run (a batch file the tool can't parse
   that way, or a `node` that is itself a batch file), **Then** an argument
   holding any of `" & | < > ^ % !` or a line break is a usage error (exit 2),
   refused before any backend call, so the interpreter never acts on an
   argument. The check runs on the wrapped `eval` argument, which holds line
   breaks, so such a backend refuses every `eval`.
6. **Given** a failure line from the tool, **Then** the lens could not look:
   `LOOKED AT: nothing (<reason>)` and CHANGES (US4.3).

## Requirements *(mandatory)*

- **FR-001**: Each review MUST start:
  ```
  VERDICT: PASS | CHANGES
  LOOKED AT: <pages, states and widths checked> | nothing (<reason>)   (ux and ui only)

  ## Summary
  ## Findings        (1. <path:line or page> <problem and the fix wanted>; "None." if none)
  ## Notes           (optional, non-blocking)
  ```
- **FR-002**: CHANGES MUST be used only for blocking problems in scope: bugs,
  spec gaps, weakened tests and clear convention breaks (code); real security
  problems in this change (security); problems a visitor would actually hit
  (ux); visible inconsistency or breakage (ui). Taste goes under Notes.
- **FR-003**: Reviewers MUST have no write or edit tools.
- **FR-004**: Each lens MUST read its project's local additions when they
  exist: code conventions; security hot spots; the kinds of users; where the
  design tokens, theme and shared components live.
- **FR-005**: No reviewer definition may mention the eval harness, so a
  reviewer can't tell an eval from a job (023). The browser tool's command
  form `eval <expression>` (US5) is no mention of the harness.
- **FR-006**: The model tier is set per job by routing. The definition's tier
  is a fallback.

## Success Criteria *(mandatory)*

- **SC-001**: On the reviewer eval set (023), each lens catches its planted and
  real-miss cases, and raises no false alarm on the controls, at or above the
  committed baseline.
