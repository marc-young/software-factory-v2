# Software Factory: specification set

This folder specifies the software factory: a system that turns GitHub-style
issues into reviewed, merged pull requests, using language-model agents for
judgment and deterministic tools for everything else.

The specs describe **what** the factory does and **why**, not how it is built.
They name no programming language, file names of code or function names, and
outside spec 024 they name no agent host, model vendor or model. Where
a format is an interface between two parts (for example the first line an agent
writes, which a tool parses), the spec fixes that format, because it is a
contract.

The one exception to the "no file names of code" rule is each spec's
`**Governs**:` header line, which lists the files the spec governs, as
backticked repository paths. It is the one place a spec names code files.
`tests.test_spec_governance` checks it: every governed file exists, every
factory tool and agent definition is governed, the Python files directly in
each host adapter folder `factory/hosts/<adapter>/` are governed, and a branch
that changes a governed file also changes a spec that governs it.

The specs are derived from the reference implementation at
`software-factory` commit `1817fb7` (2026-12-02). They were first written
against `b6a8399` (2026-11-27); the changes since then are listed under
"Changes since the first derivation" below. The principles behind them are
in [`../.specify/memory/constitution.md`](../.specify/memory/constitution.md).
How to have the factory rebuild itself from these specs is in
[`../REBUILD.md`](../REBUILD.md).

## Specs, in build order

The table is in build order: each spec depends only on specs above it, except
where a story says otherwise (005 US6 needs 021's changelog parser). The
number is an id, not a position, so 024 sits near the top and 025 and 026 sit
in the middle. Each user story in
a spec is meant to be one issue, built as one pull request.

| # | Spec | What it covers | Depends on |
|---|---|---|---|
| 001 | [layered-configuration](001-layered-configuration/spec.md) | Shipped config merged with project config; validation | — |
| 024 | [host-adapter](024-host-adapter/spec.md) | The one place that knows the agent host: renders portable definitions, translates run records and limits, maps model tiers | 001 |
| 002 | [job-ledger](002-job-ledger/spec.md) | Job records, stages, legal moves, refusals, rounds, review saving | 001 |
| 003 | [issue-queue-and-forge](003-issue-queue-and-forge/spec.md) | The queue, job creation, issue snapshots, comments, labels, feedback, rejection | 002 |
| 004 | [job-workspaces](004-job-workspaces/spec.md) | Per-job isolated workspace and branch, and cleanup | 002 |
| 005 | [gate](005-gate/spec.md) | Project checks, flaky-test reruns and protected files decide whether a branch is fit to review | 001, 002 (021 for US6) |
| 006 | [reviewer-routing](006-reviewer-routing/spec.md) | Risk and surfaces → reviewers and model tiers | 001, 002, 024 |
| 007 | [merge](007-merge/spec.md) | Sync with base, conditional re-gate, merge through the forge | 003, 004, 005 |
| 008 | [cost-and-agent-runs](008-cost-and-agent-runs/spec.md) | Per-job cost and per-run agent measurement from the neutral run log | 002, 024 |
| 009 | [project-metrics](009-project-metrics/spec.md) | A project's optional per-job metrics hook | 002, 008 |
| 010 | [agent-contract](010-agent-contract/spec.md) | Rules every agent follows | 002, 024 |
| 011 | [intake-agent](011-intake-agent/spec.md) | ACCEPT / NEEDS-INFO / REJECT, scope, risk, surfaces | 010 |
| 012 | [spec-writer-agent](012-spec-writer-agent/spec.md) | The job's spec with testable acceptance criteria | 010 |
| 013 | [builder-agent](013-builder-agent/spec.md) | Code, commits, the draft PR, build report | 010, 005 |
| 014 | [reviewer-agents](014-reviewer-agents/spec.md) | Code, security, UX and UI review lenses, and the browser tool the UX and UI lenses and the builder look through | 010 |
| 015 | [approver-agent](015-approver-agent/spec.md) | APPROVE or ESCALATE, and clean updates | 010 |
| 025 | [next-action](025-next-action/spec.md) | Makes a job's deterministic moves and prints the orchestrator's next action | 002–007, 024 |
| 016 | [orchestrator](016-orchestrator/spec.md) | The `/factory` command: starts jobs and carries out the next actions | 002–015, 025 |
| 017 | [dashboard](017-dashboard/spec.md) | Static board of jobs, limits, metrics and trends | 002, 008, 009, 018 |
| 018 | [usage-limit-restart](018-usage-limit-restart/spec.md) | Record usage limits; resume after a reset | 016 |
| 026 | [unattended-runner](026-unattended-runner/spec.md) | One locked, logged, headless `/factory run` for the OS scheduler | 016, 018, 024 |
| 019 | [health-and-diagnosis](019-health-and-diagnosis/spec.md) | Repeated-failure patterns, diagnoses, proposals, local fixes | 008, 016 |
| 020 | [predictions-ledger](020-predictions-ledger/spec.md) | Check that applied local fixes met their predictions | 019 |
| 021 | [self-update](021-self-update/spec.md) | Merge a newer upstream factory into an installed project; applied and manual changelog steps | 001, 005 |
| 022 | [install](022-install/spec.md) | Install the factory into a project | all shipped specs |
| 023 | [reviewer-evals](023-reviewer-evals/spec.md) | Replay known reviewer misses and controls; grade without a model | 014, 008 |
| 027 | [otel-export](027-otel-export/spec.md) | Export one job as OpenTelemetry spans (OTLP/JSON), off by default | 002, 008, 024 |

## Glossary

| Term | Meaning |
|---|---|
| **Factory** | The whole system in these specs. |
| **Host** | The agentic coding CLI the factory runs in. Spec 024 lists the capabilities the factory needs from it. Claude Code is the host the factory ships an adapter for. |
| **Host adapter** | The one part of the factory that knows the host (024). Everything else is the **core**. |
| **Portable definition** | The host-neutral source of an agent or of the orchestrator: name, description, tool classes, model tier, hooks and instructions. |
| **Rendered definition** | The host file the adapter generates from a portable definition. Committed, never edited by hand. |
| **Tool class** | `read`, `search`, `shell`, `edit`, `write`, `agent` or `message`. Instructions name tools by class. |
| **Model tier** | `small`, `medium` or `large`. The configuration maps each tier to a host model. |
| **Run record** | The adapter's neutral record of one agent run: prompts, messages with model and usage, tool calls and results. |
| **Forge** | The code host and issue tracker: issues, labels, comments, pull requests, merges. GitHub is the current forge. |
| **Main checkout** | The user's clone of the project, where the factory is installed and started. The factory never changes it except through its tools. |
| **Base branch** | The branch jobs start from and merge into (default `main`). |
| **Operator** | The forge user the factory acts as. |
| **Job** | One issue's trip through the pipeline. Identified as `NNN-slug`. |
| **Job folder** | The folder that holds a job's record and every file its steps wrote. Local, never committed. |
| **Job record** | The machine-readable state of one job, written only by the Job Ledger. |
| **Workspace** | The job's isolated checkout on its own branch. |
| **Round** | One build → gate → review pass. |
| **Next action** | What the next-action operation (025) prints for the orchestrator: `SPAWN`, `RESUME`, `WAIT`, `DONE` or `STOP`, after any `MOVED` lines. |
| **Publishing** | The Ledger pushing a job's branch, opening its draft PR and numbering its `#PRNUM` changelog headings, in the build → gate move (002). No agent pushes. |
| **Checks mode** | `fast` or `full`, given to the project checks in `FACTORY_CHECKS` (005 US4). |
| **Flaky pass** | A round the Gate passed only because every failing test it named passed on a rerun (005 US5). |
| **Applied step** | A changelog step that only adds a permission allowlist entry or an ignore line; the updater makes it (021). |
| **Manual step** | Any other changelog step; a human does it. |
| **Clean update** | An update with no conflict, manual file, manual step or overlap, and no commit but the updater's. The Approver approves it (015). |
| **Overlap** | A feature an update brings in that duplicates a mechanism the project built for itself (012). |
| **Unattended runner** | The optional tool the OS scheduler starts to run one headless `/factory run` (026). |
| **Stage** | Where a job is in the pipeline (see 002). |
| **Running / waiting / terminal** | Stages that hold a concurrency slot / wait on a person / are finished. |
| **Job Ledger** | The tool that owns job records and every stage move. |
| **Gate** | The tool that runs the project's checks and the protected-file check. |
| **Router** | The tool that maps risk and surfaces to reviewers and model tiers. |
| **Orchestrator** | The host session running `/factory`. Carries out the next actions, writes nothing itself. |
| **Agent** | A host subagent, rendered from a portable definition, with one role, one required file and a one-line reply. |
| **Surface** | `ui` (a user sees it on a page) or `security` (auth, input reaching queries/shells/HTML, secrets, payments). |
| **Factory-owned files** | Files the Gate always protects: the host permission settings, the project checks script, the shipped config, the local config, the local agent additions, the metrics script and the rerun script. |
| **Shipped files** | Files the factory ships and the updater replaces, listed in the shipping manifest. |
| **Project-owned files** | Files the project writes and an update never touches. |
| **Escalation** | Moving a job to `needs-human` with a recorded reason. |
| **Escape** | A human had to give feedback after a job escalated. |
| **Pattern** | An agent/model/failure-kind combination that `health` flagged as repeating. |
| **Upstream** | The factory's source repository that installs update from. |

## Informative: the reference layout

This mapping is how the reference implementation lays the parts out. It is not
part of the requirements. A rebuild may choose other names, except where the
host dictates a location (agent definitions, the slash-command skill, the
permission settings file).

| Part | Reference location |
|---|---|
| Orchestrator | `.claude/skills/factory/SKILL.md` |
| Agents | `.claude/agents/<name>.md` |
| Host permissions | `.claude/settings.json` |
| Shipped config / local config | `factory/config.json` / `factory/config.local.json` |
| Local agent additions | `factory/local/<agent>.md` |
| Project checks / metrics / reruns | `factory/checks.sh` / `factory/metrics.sh` / `factory/rerun.sh` |
| Tools | `factory/bin/{job,gate,route,statusline,resume-at,update,health,unattended}` |
| Next action | `factory/bin/job next <job> [<name> [--limit]]`, its state in `job.json`'s `next` object |
| Changelog parser (shared by update and gate) | `factory/bin/factory_changelog.py` |
| Unattended runner's lock and logs | `factory/logs/unattended.lock`, `factory/logs/unattended-<stamp>.log` |
| Example metrics scripts (not shipped) | `examples/metrics/` |
| Dashboard | `factory/dashboard.html` |
| Shipping manifest / upstream pin | `factory/manifest.txt` / `factory/UPSTREAM` |
| Job folders / workspaces | `factory/jobs/<id>/` / `.worktrees/<id>/` |
| Diagnoses | `factory/health/diagnoses/` |
| Eval cases and tools (not shipped) | `evals/reviewers/<case>/`, `evals/bin/{prepare,grade}` |

## Changes since the first derivation

From `b6a8399` to `1817fb7` (2026-12-02), the reference changed these, and the
specs follow:

| Reference change (PR) | Specs |
|---|---|
| `job next` decides the next step; the orchestrator only carries it out (#128) | 025 (new), 016, 002 FR-015, 015, constitution I |
| The Ledger publishes at build → gate: push, draft PR, `#PRNUM` headings; the builder no longer pushes (#127, #PRNUM work) | 002, 003, 004, 010, 013, 021 FR-009, 022 |
| Checks get `FACTORY_CHECKS` (`fast` for the builder, `full` at the gate); `gate_checks_mode: "auto"` (#117, #124) | 001, 005 US4, 013, 022 |
| The gate reruns failing tests through `rerun.sh`; flaky passes are counted (#107) | 005 US5, 008, 017, 022 |
| Changelog applied steps; the gate allows upstream's allowlist additions (#110) | 021 US2, 005 US6, 022, constitution V and quality gates |
| Clean updates merge with no human; overlap check; `update --check` reads origin, honours `update.off`, skips closed duplicates (#97, #106, #109) | 015, 012, 021 US3, constitution V |
| Unattended runner on an OS schedule (#108) | 026 (new), 024 H13, 018, 022, constitution XI |
| Health skips runs before a merged fix; `--all` (#104) | 019 |
| The limits recorder merges sessions' figures, newest per window (#105) | 018 |
| The queue lists issues from the REST issues endpoint (#133) | 003 |
| The approver escalates paid-API, build-settings and decision-record changes (#119) | 015 |
| The code reviewer catches fixes that game the measure (#118) | 014 |
| The builder never silences a check (#115) | 013, constitution quality gates |
| An example jscpd metrics script | 009 |
| The Approver's prompt lists the job's files (#134) | 025 FR-003, 015 FR-003 |
| `health mode` tells a local fix `apply` can apply from one a human makes by hand; `/factory diagnose` reports each (#136) | 019 US3 |
| The reference's own checks script runs only the affected test modules in fast mode | None: the project's checks script is project-owned (022), and the rebuild's bootstrap checks script (since removed) always ran everything |

The reference implementation has no host adapter: its agent definitions are
written directly in Claude Code's format. A rebuild might put the portable
definitions in `factory/agents/<name>.md` and `factory/agents/factory.md`, and
the adapter in `factory/hosts/claude-code/`, rendering into `.claude/`.
