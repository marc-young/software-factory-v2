# Rebuild issues

One issue per buildable unit, grouped into **waves**. Every issue in a wave
depends only on issues in earlier waves, so you can label a whole wave
`factory` at once, but only after the previous wave has **merged**.
Escalated jobs don't count as done until you merge them.

| Wave | Spec | Stories | Title |
|---|---|---|---|
| 1 | 001 | 1, 2 | Layered configuration |
| 1 | 024 | 2 | Host adapter: the neutral run log |
| 2 | 024 | 3 | Host adapter: model tiers |
| 3 | 024 | 1 | Host adapter: portable definitions, rendered for the host |
| 4 | 010 | 1, 2, 3 | Agent contract and definition checks |
| 5 | 002 | 1 | Job Ledger: only legal moves happen |
| 5 | 011 | 1 | Intake agent |
| 5 | 012 | 1 | Spec-writer agent |
| 5 | 015 | 1 | Approver agent |
| 5 | 014 | 1, 2 | Reviewer agents: shared behavior and the code lens |
| 6 | 002 | 2 | Job Ledger: rounds are counted and bounded |
| 6 | 002 | 4 | Job Ledger: derived fields stay fresh |
| 6 | 014 | 3 | Reviewer agents: the security lens |
| 6 | 014 | 4 | Reviewer agents: the UX and UI lenses |
| 7 | 002 | 3 | Job Ledger: reviewers save reviews through the Ledger |
| 7 | 002 | 5 | Job Ledger: summary table |
| 7 | 003 | 2 | Issue queue: creating a job snapshots the issue as data |
| 7 | 004 | 1, 2 | Job workspaces |
| 7 | 006 | 1 | Reviewer routing |
| 8 | 003 | 1 | Issue queue: the queue says what to do with each issue |
| 8 | 003 | 3 | Issue queue: moves talk to the issue and the PR |
| 8 | 005 | 1 | Gate: project checks decide |
| 8 | 011 | 1 (scenario 8, FR-001) | Intake reads the job's workspace |
| 9 | 003 | 4 | Issue queue: feedback and rejection |
| 9 | 005 | 2 | Gate: protected files can't be touched |
| 9 | 005 | 4 | Gate: fast checks for the builder, full at the Gate |
| 9 | 005 | 5 | Gate: rerun flaky tests |
| 9 | 008 | 1 | Cost per job |
| 10 | 005 | 3 | Gate: the builder finish-hook nudge |
| 10 | 007 | 1 | Merge |
| 10 | 008 | 2 | Agent-run measurement and the Factory group |
| 11 | 009 | 1 | Project metrics hook |
| 11 | 013 | 1, 2 | Builder agent |
| 11 | 018 | 1 | Usage limits: the limits recorder |
| 11 | 021 | 1 | Self-update: merge a newer upstream on a branch |
| 11 | 025 | 1, 2 | Next action: start a step and advance on a return |
| 12 | 016 | 1, 2 | Orchestrator: /factory run and carrying out next actions |
| 12 | 017 | 1 | Dashboard: the board |
| 12 | 021 | 2 | Self-update: applied and manual steps from the changelog |
| 12 | 025 | 3 | Next action: missing files and refusals |
| 12 | 024 | 4 | Host adapter: finish hook, limits, scheduling and permissions |
| 13 | 017 | 2 | Dashboard: the job drawer |
| 13 | 019 | 1 | Health: flag failures that repeat |
| 13 | 021 | 3 | Self-update: the factory files its own update |
| 13 | 005 | 6 | Gate: an update may add upstream's allowlist entries |
| 14 | 016 | 3 | Orchestrator: /factory <anything> |
| 14 | 026 | 1 | Unattended runner |
| 14 | 018 | 2 | Usage limits: resume after a reset |
| 14 | 017 | 3 | Dashboard: limits, totals and trends |
| 14 | 019 | 2 | Health: diagnose a pattern |
| 15 | 019 | 3 | Health: file or apply the fix |
| 15 | 023 | 1 | Reviewer evals: case format and checks |
| 16 | 020 | 1 | Predictions ledger |
| 16 | 023 | 2 | Reviewer evals: prepare and run |
| 17 | 023 | 3 | Reviewer evals: grade |
| 17 | 022 | 1, 2 | Install guide and permission allowlist |
| 17 | 024 | 5 | Host adapter: conformance suite and host-terms check |

## Create them

Run this from the repo root once the repo is on GitHub. It creates every issue
**unlabeled** and prints the numbers by wave. Add `factory` to a wave with
`gh issue edit <n> --add-label factory`.

```bash
while IFS='|' read -r wave spec stories title; do
  dir=$(ls -d specs/${spec}-*/)
  body=$(printf '%s\n' \
    "Implement user stories ${stories} of \`${dir}spec.md\`." \
    "" \
    "Read \`.specify/memory/constitution.md\`, \`specs/README.md\` and the whole spec first." \
    "Scope: exactly these stories' acceptance scenarios and the functional requirements they exercise." \
    "Build under \`product/\` (host-loaded files under \`product/claude/\`), as \`AGENTS.md\` and \`REBUILD.md\` say." \
    "" \
    "Rebuild wave ${wave}. It depends on every issue of earlier waves having merged.")
  url=$(gh issue create --title "${spec}: ${title}" --body "$body")
  echo "wave ${wave}  ${url##*/}  ${spec}: ${title}"
done <<'EOF'
1|001|1, 2|Layered configuration
1|024|2|Host adapter: the neutral run log
2|024|3|Host adapter: model tiers
3|024|1|Host adapter: portable definitions, rendered for the host
4|010|1, 2, 3|Agent contract and definition checks
5|002|1|Job Ledger: only legal moves happen
5|011|1|Intake agent
5|012|1|Spec-writer agent
5|015|1|Approver agent
5|014|1, 2|Reviewer agents: shared behavior and the code lens
6|002|2|Job Ledger: rounds are counted and bounded
6|002|4|Job Ledger: derived fields stay fresh
6|014|3|Reviewer agents: the security lens
6|014|4|Reviewer agents: the UX and UI lenses
7|002|3|Job Ledger: reviewers save reviews through the Ledger
7|002|5|Job Ledger: summary table
7|003|2|Issue queue: creating a job snapshots the issue as data
7|004|1, 2|Job workspaces
7|006|1|Reviewer routing
8|003|1|Issue queue: the queue says what to do with each issue
8|003|3|Issue queue: moves talk to the issue and the PR
8|005|1|Gate: project checks decide
9|003|4|Issue queue: feedback and rejection
9|005|2|Gate: protected files can't be touched
9|005|4|Gate: fast checks for the builder, full at the Gate
9|005|5|Gate: rerun flaky tests
9|008|1|Cost per job
10|005|3|Gate: the builder finish-hook nudge
10|007|1|Merge
10|008|2|Agent-run measurement and the Factory group
11|009|1|Project metrics hook
11|013|1, 2|Builder agent
11|018|1|Usage limits: the limits recorder
11|021|1|Self-update: merge a newer upstream on a branch
11|025|1, 2|Next action: start a step and advance on a return
12|016|1, 2|Orchestrator: /factory run and carrying out next actions
12|017|1|Dashboard: the board
12|021|2|Self-update: applied and manual steps from the changelog
12|025|3|Next action: missing files and refusals
12|024|4|Host adapter: finish hook, limits, scheduling and permissions
13|017|2|Dashboard: the job drawer
13|019|1|Health: flag failures that repeat
13|021|3|Self-update: the factory files its own update
13|005|6|Gate: an update may add upstream's allowlist entries
14|016|3|Orchestrator: /factory <anything>
14|026|1|Unattended runner
14|018|2|Usage limits: resume after a reset
14|017|3|Dashboard: limits, totals and trends
14|019|2|Health: diagnose a pattern
15|019|3|Health: file or apply the fix
15|023|1|Reviewer evals: case format and checks
16|020|1|Predictions ledger
16|023|2|Reviewer evals: prepare and run
17|023|3|Reviewer evals: grade
17|022|1, 2|Install guide and permission allowlist
17|024|5|Host adapter: conformance suite and host-terms check
EOF
```

## Notes

- Spec 024's first three stories come first (waves 1–3), because everything
  after them is written against the host adapter's neutral formats: the
  neutral run log, model tiers and portable definitions. No agent definition
  can be built until wave 3 merges.
- Waves 5–7 build agent definitions alongside the Ledger. The definitions are
  text, checked by the metadata checks in `factory/checks.sh` and by review.
  They can't be run end to end until the orchestrator exists (wave 12) and the
  product is promoted (REBUILD.md step 6), so the smoke test at promotion is
  where they first run for real.
- The shipping manifest arrives in wave 11 (021). From then on, every new
  shipped file must be added to it: the manifest's own test fails otherwise.
- The Ledger publishes job branches (002 FR-014) from wave 5, but the forge
  side of it (opening the draft PR) arrives with 003 US3 in wave 8.
- 025 (next action) comes before the orchestrator (wave 12), because the
  orchestrator only carries out what it prints. The old orchestrator stories
  for the missing-file rule and resuming after a lost session are now 025's.
- 005 US6 waits for 021 US2 (wave 12), whose changelog parser it shares.
- "Intake reads the job's workspace" (wave 8) came from a spec change after
  the other issues were filed (PR #67), so it is issue #68 and is not in the
  script above. It waits for 004 US1–2 and 003 US2 (wave 7), which create the
  workspace when a job is created.
- 026 needs the adapter to declare its headless command (024 H13). Its issue
  adds that declaration to the Claude Code adapter.
