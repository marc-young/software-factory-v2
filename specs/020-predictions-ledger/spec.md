# Feature Specification: Predictions ledger

**Feature Branch**: `020-predictions-ledger`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 019
**Governs**: `factory/bin/factory_diagnosis.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Did an applied local rule work? (Priority: P2)

Each applied local rule carries a marker `<!-- factory-rule: <id> -->`, and its
diagnosis predicts a failure rate. The rules report compares that prediction
with what happened after the rule was committed.

**Independent Test**: a temporary repository with committed rule markers,
diagnoses, and job folders whose runs fall before and after the commit.

**Acceptance Scenarios**:

1. **Given** a marker committed at time T and a diagnosis predicting
   `` `builder/opus gate-fail`: 4/10 (0.400) now, target 0.1, over 5 runs ``,
   **When** the rules report runs, **Then** it counts that row over **every**
   job, but only activity later than T, and prints
   `RULE  <id>  <who> <kind>  <before> -> <now> (<failures>/<runs>)  target <t>  <status>`.
   The rates in the prediction are decimals or percents (spec 019 FR-002); a
   percent is scored as its decimal, so `(75%)` / `target 25%` prints and
   scores exactly as `(0.75)` / `target 0.25`.
2. **Status**: `ok` when the rate is at or below the target; `missed` when it is
   above; `too-few-runs` with fewer than n runs (`-` as the rate when there are
   no runs).
3. **Activity times**: runs count from their start; a gate-fail round from its
   latest builder run's start; an escape from the job's start.
4. **Given** a marker with no diagnosis file, a diagnosis with no valid
   prediction line (or a prediction for another pattern, n < 1, or a rate or
   target that is neither a decimal from 0 to 1 nor a percent from 0% to
   100%), or a marker
   that isn't committed, **Then** it prints `RULE  <id>  no-diagnosis`,
   `no-prediction` or `uncommitted`.
5. **Given** no markers, **Then** it prints `RULES: none`.
6. **Given** timestamps with `Z` or any number of fractional-second digits,
   **Then** they parse on the oldest supported runtime.
7. **Given** arguments, **Then** it refuses. Plain health output is unchanged by
   any of this.
8. **Given** a diagnosis whose `## Local change` section holds an exposure
   marker (019 FR-008; the first line that, stripped, is
   `<!-- factory-exposure: <condition> -->`) with a known condition, **Then**
   the report counts only the runs later than T that meet the condition
   (health's exposure rules, 019 US1.9, with T as the reference time):
   `<failures>/<runs>`, `<now>` and the `too-few-runs` check (exposed runs
   fewer than n) use those runs, and the line ends with two spaces and
   `exposure <condition>` after the status. Without a marker, the line and the
   counting are unchanged. **Given** an unknown condition, **Then** it counts
   as without a marker and prints one stderr line,
   `factory_diagnosis: <rule id>: unknown exposure condition '<condition>'; counted without it`.

## Requirements *(mandatory)*

- **FR-001**: A rule's start MUST be the committer time of the oldest commit
  that added its marker under the local additions folder.
- **FR-002**: Rules MUST be listed sorted by id, and each distinct id once.
- **FR-003**: The report MUST read files and run version control only. It never
  calls the forge.
- **FR-004**: Factory-scope fixes aren't checked yet. The docs MUST say so.

## Success Criteria *(mandatory)*

- **SC-001**: Every applied local rule shows a status after its window of runs.
