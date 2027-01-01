# Feature Specification: Reviewer evals

**Feature Branch**: `023-reviewer-evals`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 014, 008
**Governs**: `evals/bin/eval_cases.py`, `evals/bin/eval_prepare.py`, `evals/bin/eval_grade.py`, `factory/agents/factory.md`

## Overview

Eval cases replay reviews where the right answer is known, to measure the
reviewers. They exist only in the factory's own repository and are never
shipped.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Cases from real misses, planted bugs and controls (Priority: P2)

A case holds `case.json` (source job, base commit, risk, surfaces, reviewers,
expect `PASS` or `CHANGES`, and for CHANGES the findings: a file plus keywords,
at least one of which a finding must name), a patch, and the job's spec.
`case.json` may also hold an optional `repo`: the `https://` URL of the
repository the base commit comes from. Without `repo`, the base is a commit in
this repository. With it, the base is the full 40-character commit SHA.

**Acceptance Scenarios**:

1. **Real miss**: a reviewed round that a reviewer passed although it had a
   bug, with the patch from base to head.
2. **Planted bug**: a clean merged job's diff plus one hidden defect. **Its
   control** is the same diff unchanged, with expect PASS. Nothing in a planted
   patch or spec may hint at the defect. Only the folder name
   (`<job number>-<defect>`, or `<job number>-control`) describes it.
3. **Given** the repository, **Then** a test checks every case's JSON shape,
   and that every patch applies at its base.

---

### User Story 2 - Run the reviewers on the cases, unchanged (Priority: P2)

**Acceptance Scenarios**:

1. **Given** `prepare <case> [<reviewer>]`, **Then** it builds, in a temp folder
   **outside** the repository, a fake main checkout (a copy of the tools and
   config holding one eval job in review, round 1, with the case's spec and a
   stub build report, which says `## Changed tests` `None.`) and a detached
   workspace at the base with the patch
   committed. It prints the job header line and `reviewers: <r> <model>, ...`
   (the host model each reviewer's tier maps to),
   routed as the Router would route them today. The eval job's id is the
   case's 1-based position in the `--list` order, zero-padded to three digits,
   then the slug of its source job (`003-<slug>`), so cases with one source job
   get different ids; its issue number is that position. A ux or ui entry also
   has `port <p>`, the port the browser tool (014) computes for that id and
   lens. Grading (User Story 3) takes a prepared job from the one folder under
   its checkout's `factory/jobs/`, so it never recomputes the case's position,
   which changes when a case that sorts earlier is added.
2. **Given** a reviewer filter that the case isn't for, **Then** it prints
   `skip: ...` and creates nothing. An unknown case, a missing base, a patch
   that doesn't apply, an unknown reviewer or bad arguments fail cleanly.
   Preparing again rebuilds the case.
3. **Given** the reviewer saves through the fake checkout's Ledger, **Then**
   the review lands under the eval root, never in real job folders.
4. **Given** `/factory eval reviewers`, **Then** the orchestrator prepares every
   case in order, spawns each printed reviewer in one message with the printed
   header and `Review round 1.` (plus a port for ux and ui), waits for all,
   never resumes a reviewer that saved nothing, grades, and cleans up. Without
   the eval tools, it stops with one line.
5. **Given** `--clean`, **Then** every prepared case and its workspace is
   removed.

---

### User Story 3 - Grade without a model (Priority: P2)

**Acceptance Scenarios**:

1. **Given** saved reviews, **Then** grading prints one row per case and
   reviewer: case, reviewer, model, expect, verdict, result (`caught`,
   `missed`, `pass`, `false alarm` or `no review`) and cost (from the
   reviewer's run records through the host adapter, or `n/a`). Then one summary row per reviewer and
   model: cases, caught, missed, false alarms, no review and cost, with a mark
   and footnote when some costs are unknown.
2. **Caught** means: verdict CHANGES, and every expected finding is matched by
   some numbered item under `## Findings` that names the file (full path or
   base name) and at least one keyword, case-insensitively.
3. **Given** a committed baseline, **Then** each summary row is followed by
   `vs baseline: caught ±n, missed ±n, false alarms ±n, definition same|changed, model same|<old> -> <new>, cases same|<old> -> <new>`.
   A reviewer not in the baseline says so. An unreadable baseline gives a
   warning, not a failure.
4. **Given** `--save`, **Then** the baseline is rewritten with the date, the
   commit, the cases, and per reviewer and model the portable definition's
   content hash,
   case count and results.
5. **Given** no prepared cases, or a bad argument, **Then** it exits 1.

## Requirements *(mandatory)*

- **FR-001**: Grading MUST be keyword matching only. No model call.
- **FR-002**: Reviewers MUST run unchanged and MUST NOT be able to tell an eval
  from a job: no reviewer definition mentions evals (the browser tool's command
  form `eval <expression>`, 014 US5, is not such a mention), and the eval root
  is outside the repository.
- **FR-003**: The eval root MUST be adjustable in tests.
- **FR-004**: Eval jobs are not factory jobs. They hold no concurrency slot,
  and the real Ledger never runs on them.
- **FR-005**: When a case has `repo` and its base is not present locally, the
  check and prepare MUST fetch exactly that commit from `repo` into
  `refs/factory-evals/<sha>`, with no tags and no branch, and never prompt for
  credentials. A base that is present MUST NOT be fetched. A failed fetch MUST
  be one problem line, `<case>: base <sha> not found in <repo>`.

## Success Criteria *(mandatory)*

- **SC-001**: A prompt or routing change to a reviewer can be compared with the
  baseline in one command.

## Assumptions

- The orchestrator spawns the reviewers, so they run exactly as they do in a
  job.
- Cases are built from the factory's own history, or come from another
  repository's history through `repo` (for example cases ported from a
  predecessor factory). New cases are added from the factory's own misses.
