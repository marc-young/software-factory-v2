# Feature Specification: Approver agent

**Feature Branch**: `015-approver-agent`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 010
**Governs**: `factory/agents/approver.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Merge what it would merge itself; escalate a real decision (Priority: P1)

After a round where the Gate passed and every review passed, the Approver
decides whether the PR merges with no human looking (APPROVE), or goes to a
human with a specific question (ESCALATE). It does not escalate just to be
safe.

**Independent Test**: fixture jobs that meet every condition, fail one, or
touch each escalation category. Check the first line of the decision and its
`## For the human`.

**Acceptance Scenarios**:

1. **Given** every acceptance criterion met with convincing evidence (and the
   Approver spot-checked at least one itself), a final-round gate PASS, every
   review PASS with no Note describing a real problem, and a change inside
   Intake's Scope, **Then** `APPROVE`.
2. **Given** a change that touches payments, auth, permissions or database and
   storage security rules; deploy, CI or hosting config; a schema migration,
   sending email, writing production data, or a new dependency; the prompts
   sent to a paid API (a language model, for example) or how often or how much
   such an API is called; the build's toolchain or package version pins,
   compiler, analyzer or warning settings, or the rules a linter enforces; or
   an edit to an existing decision record in the repo (a decision record, or a
   decisions section in a spec or design document), **Then** `ESCALATE`.
3. **Given** a change that adds, modifies or deletes how the factory judges or
   measures itself — the reviewer and approver definitions (portable and
   rendered), the orchestrator, the Gate, the Router, the Ledger's move and
   refusal logic, the next-action operation's decision code (025), the
   Ledger's agent measurement, the host adapter (its
   renderer, run-log translation, denial phrases and host notes), the health
   tool, the eval harness
   or cases, or the predictions ledger — **Then** `ESCALATE`, naming each
   matched file (and each matched part of the Ledger) and saying that the
   change alters how the factory judges or measures itself.
4. **Given** a spec Assumption that is really a product or business decision
   (pricing, public copy about the business, what is free and what is paid),
   **Then** `ESCALATE`.
5. **Given** an update issue, **Then** it is **clean** when all hold: the
   updater output in the build report has no `conflict` or `manual` status
   line and no `manual step` line; the issue body's `## Manual files` and
   `## Manual steps` sections hold only their `None:` line; the spec's
   `## Overlaps` section holds only its `None:` line (a spec without the
   section isn't clean); the branch holds exactly one commit, the updater's
   `Update factory to <short>`; every changed path is the upstream pin, a path
   the output reports as `added`, `updated`, `merged` or `deleted`, or the
   permission allowlist or ignore file when the output has an
   `applied step #<PR>: added ...` line naming it; and the final round's gate
   and every review passed. Applied steps don't make an update unclean.
6. **Given** a clean update, **Then** `APPROVE`, unless another escalation
   trigger applies or an APPROVE condition fails. The triggers for a change to
   how the factory judges or measures itself, to paid-API prompts, to build
   settings and to an existing decision record do not apply: those changes come
   unmodified from upstream, which the owner trusts (constitution V).
7. **Given** an update that isn't clean, **Then** it is decided as usual, the
   judges-itself trigger included, and `ESCALATE` names the cause: each
   `conflict` file; each commit besides the updater's; each `manual` file (to
   apply in a direct PR to the base branch); each manual step with its PR
   number; each overlap (the new feature with its PR number and the project's
   mechanism with its path), asking the human to pick one.
8. **Given** project additions to the escalation list, **Then** they add to
   the list. Nothing can remove an item from it.
9. **Given** a final-round gate record with an `allowed:` line that ends
   `(entries for the new tools <paths>)` (005 US7), **Then** `ESCALATE`, and
   `## For the human` names each new tool and its entries and asks the human
   to confirm that the factory may run them. A test ties this rule's wording
   to the line the Gate writes, so a change to either one fails it.
10. **Given** an existing test (a test present at the base) that was changed,
    removed or skipped without a reason that the spec supports, **Then**
    `ESCALATE`, and `## For the human` names each such test. The only reasons
    are that the spec changes the behavior the test checks (a behavior change
    that the user's feedback asks for counts as one the spec makes), or that a
    refactor moves what the test calls. A new test needs no reason, and a
    change to a helper, fixture or set-up counts only when it changes what an
    existing test checks, for each such test.

## Requirements *(mandatory)*

- **FR-001**: The decision file MUST start with exactly `APPROVE` or
  `ESCALATE`, then `## Summary`, `## Why` (two or three sentences),
  `## Acceptance criteria` (each: met or not met, and how it knows) and, on
  ESCALATE, `## For the human` (the exact decision or check needed, and the
  files to look at).
- **FR-002**: On ESCALATE, everything below the first line is posted on the PR
  (003), so it MUST be written for the human.
- **FR-003**: The Approver MUST read everything in the job folder (issue
  snapshot, intake, spec, build report, feedback, every round's gate record and
  reviews) and the diff. Its prompt lists those files (025 FR-003).
- **FR-004**: The Approver MUST be spawned from the main checkout, so the host
  loads its definition from the base branch, not from the branch under
  decision. Its local additions file is factory-owned, so the Gate guards it.

## Success Criteria *(mandatory)*

- **SC-001**: No change to the factory's judges or measurement merges without
  a human, except a clean update from upstream (scenario 6).
- **SC-003**: No new tool's allowlist entries merge without a human
  (scenario 9).
- **SC-002**: Escalations carry a specific question. "Please review" alone is
  not a decision.
