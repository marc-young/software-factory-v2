# 0229: Specs govern the orchestrator definition

## Context

Issue #229: the orchestrator's portable definition, `factory/agents/factory.md`,
was governed only by spec 016 (orchestrator). Several other specs say in their
own text what the orchestrator does, so a change to one of those steps in
`factory.md` passed the spec governance check (ADR 0135) by changing spec 016
alone, or no spec that describes the step. ADR 0215 point 8 sets the rule
"governance follows behavior": a spec governs every file that carries its
behavior. ADR 0217 is the pattern for a governance-only change: append paths
to existing `**Governs**:` lines, with no new syntax.

## Decision

1. **The rule.** A spec governs `factory/agents/factory.md` when its own text
   says what the orchestrator does. A spec that names the orchestrator only as
   the caller of its own tool, or as the reader of that tool's output, is out.
   So is a spec whose step is specified only by spec 016.
2. **The path goes last.** `factory/agents/factory.md` is appended as the last
   entry of each new governing spec's `**Governs**:` line, as ADR 0217 did.
   No other spec text changes.
3. **Every spec checked:**

   | Spec | In or out | Reason |
   |------|-----------|--------|
   | 002 job ledger | out | Names the orchestrator only as the caller that asks the Ledger to move a job, and as the reader of its output. |
   | 003 issue queue and forge | out | Names the orchestrator only as the caller that asks the Ledger for the queue. |
   | 004 job workspaces | in | Edge Cases: "The orchestrator relays a cleanup warning to the user and carries on". |
   | 008 cost and agent runs | in | US5, the run summary (`run-start` at the start of each `/factory run`, `run-end` at its end); FR-001, each prompt the orchestrator sends starts with the job header. |
   | 015 approver agent | out | Names the orchestrator only in the list of surfaces whose changes the Approver escalates. |
   | 016 orchestrator | in (unchanged) | The orchestrator's own spec; it already governs `factory.md`. |
   | 018 usage-limit restart | in | US2 and FR-003, FR-004: the orchestrator keeps exactly one one-shot `/factory run` booking, which lives only in its session. |
   | 019 health and diagnosis | in | US2, the `/factory diagnose` flow: spawning the diagnostician, the single resume, `FIX` and `SCOPE` handling, never running `apply` or `propose-upstream`. |
   | 020 predictions ledger | out | Specifies only the rules report tool. The run step that prints the report is specified by spec 016 (US1 scenario 4). |
   | 021 self-update | in | FR-005: the `factory/update.off` switch makes `/factory run` skip the update check. |
   | 023 reviewer evals | in | US2 scenario 4 and the Assumptions: under `/factory eval reviewers` the orchestrator prepares the cases, spawns the reviewers, grades and cleans up. |
   | 024 host adapter | in | US4 scenario 3: the orchestrator books, lists and deletes the one-shot prompt with the host mechanics, or without H10 books nothing and says once per run that automatic restart is unavailable; FR-002 fixes the orchestrator definition's metadata (only `name` and `description`). |
   | 025 next action | in | US1 and US2 (when the orchestrator calls the operation, with or without an agent name), FR-001 (it carries out what the operation prints and nothing more) and SC-002 (its instructions hold no stage table, no last-round rule and no missing-file rule). |
   | 026 unattended runner | out | Specifies the runner that starts a headless `/factory run`; how that run behaves is specified by spec 016 (US1 scenario 5). Its lock note is about the docs, not an orchestrator step. |

   Every other spec does not name the orchestrator's steps and stays as it is.

## Consequences

- A change to `factory/agents/factory.md` now passes the diff rule when any
  one of specs 004, 008, 016, 018, 019, 021, 023, 024 or 025 changes in the
  same branch, or with a `No spec change needed: <reason>` line in the build
  report.
- The diff rule passes when any one governing spec changes, so this change
  does not force the spec that describes the changed step to change: a branch
  could change spec 016 and a step that spec 018 specifies. Reviewers still
  check that the right spec changed. A rule that ties sections of
  `factory.md` to specs is a separate change.
- The governance check, its tests, the orchestrator definition and the
  rendered files are unchanged.
- A new spec that specifies an orchestrator step adds `factory/agents/factory.md`
  to its `**Governs**:` line in the same branch.
