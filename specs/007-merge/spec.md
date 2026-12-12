# Feature Specification: Merge

**Feature Branch**: `007-merge`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 003, 004, 005
**Governs**: `factory/bin/factory_ledger.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - An approved job merges through the forge (Priority: P1)

After the Approver says APPROVE, the Ledger's merge operation moves the job to
`merging`, merges the latest base into the branch, re-runs the Gate if that
changed anything, pushes, marks the PR ready, and merges the PR on the forge
with the configured method. The user's main checkout is never touched.

**Why this priority**: another job may have merged since this one was tested.

**Independent Test**: in a temporary repository with a fake forge, run the
merge in each scenario and check the gate records and the end stage.

**Acceptance Scenarios**:

1. **Given** syncing with the base changes nothing, **and** the round's gate
   record says PASS for this exact commit, **and** `merge_gate` is `changed`,
   **When** merge runs, **Then** the Gate is skipped, `merge-checks.md` says
   `GATE: PASS` and why it was skipped, and the PR merges.
2. **Given** the base moved, **When** merge runs, **Then** the Gate runs again
   as a merge-time run before merging.
3. **Given** the round's gate record names an older commit, **Then** the Gate
   runs again.
4. **Given** `merge_gate: always`, **Then** the Gate always runs again.
5. **Given** the sync conflicts, **Then** the merge is aborted, and the job
   escalates to needs-human with the conflict output.
6. **Given** the re-run Gate fails, or the push or forge merge fails, **Then**
   the job escalates to needs-human with the reason and prints
   `<id>: needs-human: <reason>`.
7. **Given** success, **Then** the remote branch is deleted (tolerating that
   the forge already deleted it), the job moves to merged, its workspace is
   cleaned up, and it prints `<id>: merged PR #<n>`.
8. **Given** the PR was already merged by a person, **When** merge runs,
   **Then** the job moves straight to merged.

### Edge Cases

- Merge refuses a job that is neither in `approve` nor in `merging`. Re-running
  merge on a `merging` job (after a crash) resumes it.

## Requirements *(mandatory)*

- **FR-001**: The only way the factory merges MUST be this operation, through
  the forge's merge, so that branch protection and required checks apply.
- **FR-002**: The sync MUST merge `origin/<base>` into the job branch inside
  the workspace.
- **FR-003**: The skip rule of scenario 1 MUST require all three conditions.
- **FR-004**: Every failure after `merging` MUST end in `needs-human` with an
  escalation decision that says why.
- **FR-005**: Every move the operation makes MUST be logged in the job's event
  log with cause `merge` (002 FR-016); the move to `merged` carries the PR
  number (`pr`), and the move to `needs-human` the escalation's reason. A
  merge refused before the job enters `merging` logs one `refused` event with
  operation `merge`.

## Success Criteria *(mandatory)*

- **SC-001**: No PR merges with a commit the Gate has not passed.
