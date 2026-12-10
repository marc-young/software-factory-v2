# Feature Specification: Reviewer agents

**Feature Branch**: `014-reviewer-agents`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 010
**Governs**: `factory/agents/reviewer-code.md`, `factory/agents/reviewer-security.md`, `factory/agents/reviewer-ui.md`, `factory/agents/reviewer-ux.md`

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
   port answers, and looks at the page with the browser CLI in its own session.
2. **Given** no dev server is documented, **Then** it tries the project's other
   documented way to view the change, then a static file server for the changed
   HTML. A missing dev server is never by itself a reason to skip looking.
3. **Given** it could not look at a change that shows up on a page, **Then** it
   writes `LOOKED AT: nothing (<reason>)`, and its verdict **must** be CHANGES,
   with a finding that says what the builder or project must provide so a
   reviewer can look.
4. **Given** no user-facing change, **Then** it may PASS with
   `LOOKED AT: nothing (no page change)`.
5. **UX** checks: the flow keeps the spec's promise with no dead ends;
   loading, empty and error states; each kind of user affected (signed out,
   signed in, roles); short, plain, consistent copy; accessibility (real
   buttons and links, labels, focus order, keyboard, alt text); phone width.
6. **UI** checks, with screenshots at desktop and phone widths: it matches the
   app's colors, type scale, spacing, radii and backgrounds; it uses the
   existing styling system rather than one-off CSS or hard-coded colors where a
   theme value exists; alignment, rhythm, hierarchy, no overflow at phone
   width; readable contrast.
7. **Given** either lens, **Then** it never signs in or submits forms, because
   the dev server may talk to real services.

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
  reviewer can't tell an eval from a job (023).
- **FR-006**: The model tier is set per job by routing. The definition's tier
  is a fallback.

## Success Criteria *(mandatory)*

- **SC-001**: On the reviewer eval set (023), each lens catches its planted and
  real-miss cases, and raises no false alarm on the controls, at or above the
  committed baseline.
