# Feature Specification: Reviewer routing

**Feature Branch**: `006-reviewer-routing`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 001, 002, 024
**Governs**: `factory/bin/factory_route.py`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Risk and surfaces pick the reviewers (Priority: P1)

After intake ACCEPTs, the Router reads the job's risk and surfaces, looks them
up in the configuration, and records which reviewers the job gets, the model
tier each one runs on, and the host model that tier maps to (024). Routing changes in configuration, never in a prompt.

**Independent Test**: route fixture jobs with each risk and surface mix and
check the recorded reviewer set and the printed line.

**Acceptance Scenarios**:

1. **Given** risk `medium` and surfaces `ui, security` with default config,
   **When** routing runs, **Then** the reviewers are code: medium, ux: medium,
   ui: small, security: large, and it prints
   `<id>: reviewers code medium (sonnet), ux medium (sonnet), ui small (haiku), security large (sonnet)`,
   where each model in brackets is the `models` mapping's short name.
2. **Given** risk `low` and no surfaces, **Then** the only reviewer is code:
   small.
3. **Given** a risk or surface that isn't in the config, **Then** routing fails
   with one line that names it and lists the known values.
4. **Given** a job with no intake file, **Then** routing fails.
5. **Given** a local routing override, **Then** it is used.
6. **Given** no arguments, or two, **Then** it prints usage and fails.
7. **Given** a routing entry that names something other than a tier, **Then**
   routing fails with one line that names it and lists the tiers.

## Requirements *(mandatory)*

- **FR-001**: The reviewer set MUST start from `routing[risk]`. Then, for each
  surface in order, `surface_reviewers[surface]` merges into it, and a later
  entry for the same reviewer overrides an earlier one.
- **FR-002**: The Router MUST sync the job first (002), and record the result
  through the Ledger's record-routing operation.
- **FR-003**: The intake, spec-writer, builder and approver tiers MUST NOT
  come from routing. Their portable definitions fix them (010).
- **FR-004**: The record MUST hold each reviewer's tier and resolved host
  model, so a later change to `models` doesn't rewrite what a past job ran on.

## Success Criteria *(mandatory)*

- **SC-001**: A low-risk change with no UI costs exactly one `small`-tier
  review per round.

## Assumptions

- Default table (from 001): low → code on `small`; medium and high → code on
  `medium`; ui → ux on `medium` and ui on `small`; security → security on
  `large`.
