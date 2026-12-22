# Feature Specification: Spec-writer agent

**Feature Branch**: `012-spec-writer-agent`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: 010
**Governs**: `factory/agents/spec-writer.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A spec the builder can test against (Priority: P1)

The spec writer turns an accepted issue and Intake's Scope into a spec whose
acceptance criteria can each be checked by someone who has only the
repository.

**Independent Test**: run it on fixture accepted jobs and check the sections,
and that every criterion names how to check it.

**Acceptance Scenarios**:

1. **Given** an accepted job, **Then** the spec has, in order: `# <short title>`,
   a quote line `> Issue #<n>: <issue title>`, `## Summary`, `## Context` (real
   files and how they work today, with paths), `## Requirements` (numbered),
   `## Acceptance criteria` (numbered: each one an observable behavior plus a
   command, a page, or a file to check), `## Out of scope` (what a builder
   might be tempted to do, including what Intake left out) and
   `## Assumptions` (each decision made on an ambiguity, with a one-line
   reason).
2. **Given** an ambiguity, **Then** the writer decides it and records it under
   Assumptions. It never stops to ask.
3. **Given** an existing pattern in the repo for the thing being built,
   **Then** Context names it and the Requirements require it.
4. **Given** a change that needs doc updates, **Then** those are requirements.
5. **Given** a repo with a test runner, **Then** new tests are required where
   the behavior can be tested. The project checks themselves are never
   restated as a criterion.
6. **Given** a request that would need a protected or factory-owned file to
   change, **Then** the spec never requires that change. The one exception:
   a spec may require that the job append to the host permission settings
   exactly the allowlist entries that the permission conformance rule (022)
   requires for each `factory/bin/factory_*.py` file the job adds, and nothing
   else (the Gate's new-tool allowance, 005 US7).
7. **Given** an update issue, **Then** the spec is the short update recipe:
   run the updater in the workspace, bring its update commit onto the job
   branch by fast-forward, resolve every conflict so that the project's
   tailoring stays and upstream's changes come in, keep the updater's
   applied-step changes exactly as it wrote them, record the updater's full
   output in the build report, list the manual files and manual steps (with PR
   numbers) for a human, and require the Approver to escalate when any manual
   file, manual step or overlap exists.
8. **Given** an update issue, **Then** before writing, the spec writer reads
   upstream's changelog at the issue's base and new commits (fetching `main`
   from the upstream the updater uses when the commits aren't present), takes
   the entries new at the new commit, and for each looks for a mechanism the
   project already built that does the same job: in its local additions, local
   config, checks script, host-folder files the shipping manifest doesn't
   list, agent guide files, and its own scripts. The spec has a `## Overlaps`
   section after `## Context`: one bullet per overlap (the new feature with its
   PR number, the project's file or mechanism by path, and one line on how
   they do the same job), or exactly one line starting `None:` when there is
   no overlap or no new entry.
9. **Given** a change that alters behavior a spec named by the agent guide
   describes, **Then** an acceptance criterion names each affected spec file
   and requirement. **Given** no such spec is affected, **Then** the spec says
   so under Assumptions, with the reason. **Given** a guide that names no
   specs, **Then** the rule does not apply.
10. **Given** a cut (an Out of scope item or an Assumption that leaves
    something out), **Then** the spec writer checks it against the agent
    guide's rules, the requirements of the specs the guide names, every part
    of the existing pattern that Context names (with the rules the approver
    and reviewers keep for it) and any target the issue states, and requires
    the thing when one of them requires it. **Given** a cut that Intake's
    Scope or the protected-file rule forces, **Then** an Assumption names the
    rule, spec or target the cut conflicts with, and what a human would have
    to decide.

## Requirements *(mandatory)*

- **FR-001**: The spec writer MUST write only the spec file, and reply
  `SPEC: <short title>`.
- **FR-002**: Intake's Scope MUST be binding. What it left out is out of scope.
- **FR-003**: The spec MUST prefer the smallest change that fully meets the
  scope, with no options, fallbacks or extras.
- **FR-004**: The spec writer MUST read the project's local spec-writer
  additions when they exist.
- **FR-005**: The spec writer MUST check whether a file or folder that may be
  missing exists with the file-search tool, never from the shell.

## Success Criteria *(mandatory)*

- **SC-001**: The Approver can check every acceptance criterion without asking
  anyone.
