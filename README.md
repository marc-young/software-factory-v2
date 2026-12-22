# Software Factory

**Label a GitHub issue `factory`, and get back a reviewed, tested pull request
that closes it.** Agents do the judging, and deterministic tools do everything
else.

[Demo](#demo) · [Results](#results-evals) · [Architecture](#architecture) ·
[Cost & latency](#cost--latency) · [Run it](#run-it) ·
[Specs](specs/README.md) · [Principles](.specify/memory/constitution.md) ·
[License](#license)

> This repository was built by the factory itself. Its first 26 specs were
> filed as issues, and the previous factory turned them into **58 merged pull
> requests (+46,811 lines) in 3 days**. Then the new factory replaced
> the old one. It now builds its own changes: **40 merged PRs** so far, from
> [#126](https://github.com/marc-young/software-factory-v2/pull/126) (dark
> mode) to [#212](https://github.com/marc-young/software-factory-v2/pull/212)
> (refresh a merged job's issue snapshot), 16 of them in the last four days.

## The problem

Coding agents write plausible code, but on their own they also mark their own
homework. They loosen the tests that fail, skip review, run up cost without a
limit and leave no record a team can audit. The factory runs every change
through the pipeline a careful team would use: triage, spec, build, an
independent gate, reviews by risk, then a merge decision. Any step that can be
computed is done by a tool the agent can't argue with.

## Demo

![A time-lapse of issue #142 on the factory board. Job 009's card moves from Intake through Spec, Build, Review and Approve to Needs human, while captions name each stage and its results: Intake accepts at medium risk, the builder measures 1,520 tests in 539 s the old way and 170 s the new way, the gate and the code review pass, and the approver escalates. It ends with "Job 009: 1 round, 34 min 49 s, $2.46" and "NEEDS HUMAN · PR #144 waits for you to merge it or give feedback".](docs/images/factory-142.webp)

*A one-minute time-lapse of a real job: issue
[#142](https://github.com/marc-young/software-factory-v2/issues/142) ("run the
test modules in parallel") on the board (`factory/dashboard.html`, one static
file and no build step), 35 minutes of real time. Intake accepts it, the spec
writer writes the spec, the builder measures the old and new test runs (539 s
against 170 s), the gate and the code review pass, and the approver hands
[PR #144](https://github.com/marc-young/software-factory-v2/pull/144) to a
human. One round, $2.46.*

The human said no, and that is the point of the escalation. The job had put the
new test runner in `tests/`, outside the protected `factory/checks.sh`. That
moved how the gate runs the checks out from under its protection. The change
landed instead as a direct PR to the protected script
([#146](https://github.com/marc-young/software-factory-v2/pull/146)). Then the
factory built its own fix for the gap
([#151](https://github.com/marc-young/software-factory-v2/pull/151)): Intake
now rejects a request like #142 before any build spend.

A job's trip, as the forge sees it:

1. You file an issue and label it `factory`. The label is the trust boundary:
   only labeled issues ever reach an agent.
2. **Intake** accepts it, asks the author a question (`factory:needs-info`) or
   rejects it with a reason. It also sets the risk (low, medium, high) and the
   surfaces (UI, security). A request whose core needs a protected file is
   rejected, with the file named, so that a human makes the change in a direct
   PR.
3. **Spec writer** turns the issue into acceptance criteria that anyone with
   the repo can check.
4. **Builder** works in its own git worktree and branch, commits and opens a
   draft PR. When the change has a page, it looks at the page itself, through
   the same browser tool the page-looking reviewers use.
5. **Gate** (a tool) runs the *main checkout's* checks against the branch,
   reruns flaky tests and fails any branch that touches a protected file. It
   also fails a branch that changes a file a spec governs without updating
   that spec, so the specs stay true. The one narrow exception: a branch that
   adds a new `factory/bin/factory_*.py` tool may append that tool's own
   allowlist entries to the permission settings, and the Approver then sends
   the PR to a human.
6. **Router** (a tool) picks the reviewers and their model tier from the risk
   and the surfaces. **Reviewers** (code, security, UX, UI) each save a
   verdict. The UX and UI reviewers look at the real page, through a browser
   tool that builds the session name and the `localhost` URL itself, and can
   check keyboard behavior with its `focus` and `press` commands.
7. **Approver** merges the PR, or escalates it to you with one specific
   question (`factory:needs-human`).

<details>
<summary>The Trends view: a job-by-job timeline of cost and metrics with the health fixes marked, then weekly charts per metric group, above weekly tables and the Mitigations table</summary>

![The Trends view: a job-by-job timeline of cost and metrics with the factory's health fixes marked, above weekly tables of tests, docs and factory health metrics and a Mitigations table that links each repeated failure pattern to the issue and PR that fixed it.](docs/images/dashboard-trends.png)

</details>

## Architecture

```mermaid
flowchart TD
    issue(["Issue labeled factory"]) --> queue["Queue and create job"]
    queue --> intake["Intake agent<br/>ACCEPT, NEEDS-INFO or REJECT<br/>with risk and surfaces"]
    intake -- "NEEDS-INFO" --> author(["Issue author answers"])
    author --> intake
    intake -- ACCEPT --> spec["Spec writer agent<br/>spec.md with checkable criteria"]
    spec --> build["Builder agent<br/>own worktree and branch<br/>commits, draft PR, build.md"]
    build --> gate{"Gate<br/>main checkout's checks<br/>flaky reruns, protected paths"}
    gate -- "FAIL: next round" --> build
    gate -- PASS --> route["Router<br/>risk and surfaces to reviewers and tiers"]
    route --> reviews["Reviewer agents<br/>code, security, UX, UI"]
    reviews -- "CHANGES: next round" --> build
    reviews -- "all PASS" --> approve{"Approver agent"}
    approve -- APPROVE --> merge["Merge<br/>sync base, re-gate if base moved"]
    approve -- ESCALATE --> human(["Human merges or sends feedback"])
    human -- feedback --> build
    merge --> done(["PR merged, issue closed"])

    subgraph measure ["The factory measures itself"]
        runs["Agent run records"] --> cost["Cost, run log and event log per job"]
        cost --> otel["OpenTelemetry export"]
        cost --> health["Health: repeated failures"]
        health --> diag["Diagnostician agent<br/>root cause, one fix, a prediction"]
        diag --> rules["Rules report: did the fix<br/>meet its prediction?"]
    end
    build -.-> runs
    reviews -.-> runs

    classDef tool fill:#e8f0fe,stroke:#1a56db,color:#111
    classDef agent fill:#fef3c7,stroke:#b45309,color:#111
    classDef ext fill:#f3f4f6,stroke:#6b7280,color:#111
    class queue,gate,route,merge,runs,cost,otel,health,rules tool
    class intake,spec,build,reviews,approve,diag agent
    class issue,author,human,done ext
```

Blue boxes are deterministic tools, and amber boxes are model agents. Four
rules hold it together (from the [constitution](.specify/memory/constitution.md)):

- **Tools decide, agents judge.** Moving state, running checks, routing,
  merging and measuring are tools. Even *which agent runs next* is a tool's
  output (`factory_ledger.py next`), so the orchestrator makes no choice that
  files and exit codes could make. A model can ignore a prompt, but it can't
  ignore a tool that refuses.
- **One writer.** Each job is a folder of files (`issue.md`, `intake.md`,
  `spec.md`, `build.md`, `round-N/`, `decision.md`), and the Job Ledger is the
  only writer of its record. Illegal stage moves are refused.
- **A branch can't change its own judges.** The gate runs the main checkout's
  checks, not the branch's. Agent definitions load from main. The Approver
  never approves a change to how the factory judges or measures itself.
- **A host-neutral core.** Everything outside `factory/hosts/claude-code/`
  names no host, vendor or model. A test fails if a core file does. Agents are
  portable definitions with model *tiers* (small, medium, large), and the
  adapter renders them into `.claude/`. A conformance suite checks every
  adapter.

| Part | Where |
|---|---|
| Tools (ledger, gate, router, merge, health, browser, OpenTelemetry export, update, install, unattended runner) | [`factory/bin/`](factory/bin) |
| Portable agent definitions | [`factory/agents/`](factory/agents) |
| Host adapter (Claude Code) | [`factory/hosts/claude-code/`](factory/hosts/claude-code) |
| Dashboard | [`factory/dashboard.html`](factory/dashboard.html) |
| 27 specs, in build order | [`specs/`](specs/README.md) |
| 77 decision records | [`docs/decisions/`](docs/decisions) |
| Reviewer eval harness | [`evals/`](evals/README.md) |

### What every job leaves behind

A job folder is an audit trail, not just a status:

- **An event log.** `events.jsonl` gets one JSON line for the job's creation,
  each stage move and each refused move.
- **An agent-run log.** Each row records that run's own token usage per
  category, cost, cache-read ratio, turns, loop count, agent definition hash
  and upstream pin, and a builder row counts the pages it opened. The job's
  cost is the sum of its rows, so a run whose host record has expired still
  counts.
- **Copies of failing runs.** A trimmed copy of each failing run is saved to
  `runs/`, so the diagnostician can still read it after the host's own record
  is gone.
- **Run summaries.** Each `/factory run` is bracketed by `run-start` and
  `run-end`, which record the orchestrator's own usage, peak context and cost,
  kept apart from every job's cost.
- **Traces.** `factory_otel.py <job>` exports a job as OpenTelemetry spans (a
  job span, a span per round and an `invoke_agent` span per run, on the GenAI
  semantic conventions), to a folder or an OTLP/HTTP endpoint.

## Results (evals)

The factory's own records give the evaluation: every job's `job.json`,
`decision.md`, round files and agent-run log, for the **41 jobs this repo has
run since the rebuild** (issues #125 to #211, 2026-12-06 to 2026-12-16).
Every one of them changes the factory itself. Results from a project built
with this factory from its first commit will be added once there is one.

The 58 rebuild PRs (26 specs → 58 PRs in 3 days) were built by the previous
factory. Their job folders didn't survive the promotion, so they are not in
this table.

| Metric | Result | Target |
|---|---|---|
| Accepted issues that ended as a merged PR | **40 / 41 (98%)** | 100% |
| Merged in the first round (gate and every reviewer passed at once) | **32 / 40 (80%)** | ≥ 80% |
| Reviewer verdicts that asked for changes | 6 / 77 (8%) | (none) |

The one accepted issue that didn't merge is #142, the demo above: a human
rejected the factory's PR and made the change directly. The first-round
target is now just met: 8 jobs needed a second round or more, and job 023 (a
Gate allowance for permission settings) took four. The first 25 jobs merged
in one round 71% of the time (17 / 24); the 16 jobs since then, 94% of the
time (15 / 16).

The Approver escalated 33 of the 40 merged PRs to a human, **by design**: any
change to how the factory judges or measures itself, or to the prompts its
agents run on, goes to a human. The rebuild escalated 48 of its 58 PRs for the
same reason.

**Before/after: a design the eval talked us out of.** Intake and the spec
writer together were then about a third of agent cost, so merging them into
one "planner" agent looked like an easy win. It was tested on 12 past issues,
two reps per arm, with a blind pairwise judge and controls:

| | Intake → spec writer (current) | One planner agent |
|---|---|---|
| Cost per accepted job | $0.86 | **$0.58 (−33%)**, cheaper in 20/20 pairs |
| Wall time | baseline | **25% faster** |
| Intake decisions | 24/24 | 24/24 identical |
| Blind judge preferred its spec | **15 / 20** (p = 0.04) | 5 / 20 |
| Checkable acceptance criteria (score) | **4.6** | 4.1 |

The planner was cheaper and faster, but it wrote weaker acceptance criteria.
Those criteria are what the builder and the gate are judged against, so the
merge was **not adopted**.

**Reviewer evals.** Do the reviewers catch real bugs, and stay quiet on
clean work? [`evals/`](evals/README.md) holds 19 frozen cases: patches pinned
at their original base commits, each with a spec. There are three kinds.
A **real miss** is a bug a reviewer let through in production. A **planted
bug** is a clean merged diff with one hidden defect. A **control** is the
same clean diff unchanged, which must pass. The current reviewers, on their
routed models, each review every case once, with no retries. Grading uses
keywords only, with no model in the loop. The result is the committed
baseline [`evals/reviewers/baseline.json`](evals/reviewers/baseline.json),
from 2026-12-10.

| Case kind | Result | What it means |
|---|---|---|
| Real misses | **2 / 4 caught** | All 4 bugs got through review in production; 2 are now caught |
| Planted bugs | **8 / 8 caught** | Every hidden defect found by at least one routed reviewer |
| Controls | **6 / 7 clean** | One false alarm: a small-tier code reviewer claimed CRLF line endings that aren't there |
| Reviews saved | **29 / 30** | 1 medium-tier code reviewer ended without saving its review (no retries in an eval) |
| Cost of the run | **$3.53** | 30 reviewer runs, $0.01 to $0.43 each |

The two real misses still missed are the hard kind. One is a gate that
matched protected paths case-sensitively, so on a case-insensitive file
system (macOS by default) a path like `Factory/Local/...` slipped past it. The security reviewer flagged a *different* real problem in that
round but not this one. The other is an overflowing layout with long metric
keys, which both page-looking reviewers passed.

## Cost & latency

All costs are API-equivalent: token usage from each agent's run records,
priced by `prices_usd_per_mtok` in [`factory/config.json`](factory/config.json).

Machine time is the sum of a job's agent runs plus the gate, less any wait
for a usage limit: the time the factory spent working, not the time a PR
waited for a human. The Ledger records it per job and per phase, and each
card on the board shows it.

Over the 40 merged PRs, all of them changes to the factory itself:

| Per merged PR | p50 | p95 | n |
|---|---|---|---|
| Agent cost | **$2.81** | $6.54 | 40 |
| Machine time | **17 min** | 60 min | 40 |

Cost per agent (all 41 jobs, $143 in all, priced from the host's run records):

| Agent | Share of cost | Median cost | Median time |
|---|---|---|---|
| Builder | 59% | $1.22 | 407 s |
| Spec writer | 19% | $0.57 | 105 s |
| Approver | 9% | $0.28 | 36 s |
| Intake | 8% | $0.24 | 31 s |
| Code reviewer | 3% | $0.11 | 17 s |
| Security reviewer | 2% | $0.25 | 23 s |
| UX and UI reviewers | 1% | $0.13 / $0.02 | 29 s / 60 s |

What keeps cost down:

- **Routing by risk.** A low-risk change gets one code reviewer on the small
  tier. Security review on the large tier runs only when Intake flags the
  security surface.
- **Bounded rounds.** Three rounds at most (`max_rounds`), then a human. Most
  jobs need one (80%).
- **A fast gate.** The checks run each test module in its own process,
  several at once, the slowest first. The gate now runs 1,854 tests in about
  80 s, where job 006's gate took 641 s.
- **The finish nudge.** A hook runs the fast checks when the builder is about
  to finish, so the gate rarely fails on something the builder could have caught.
- **Tools, not tokens.** Moving state, running checks, routing, merging and
  measuring cost nothing in tokens.
- **Usage limits.** The status line records the limit windows. When one is
  blocking, the factory books its next run for just after the reset (a cron
  line, run by the OS scheduler through the unattended runner) instead of
  failing jobs. An agent cut off by a limit is resumed where it stopped, not
  started again from scratch.
- **Jobs side by side.** Up to three jobs run at once (`concurrency`), each in
  its own worktree. The board shows each job's running agents and flags a run
  that looks stuck.
- **It watches itself.** `factory_health.py` flags failures that repeat across
  jobs: gate fails, tool errors (also as a rate per 100 tool calls), verdict
  mismatches, agents stuck in a loop, and reverts of factory merges on the
  base branch. Usage-limit ends are counted apart from abnormal ends, so a
  busy day doesn't look like a broken agent. A diagnostician proposes one fix
  with a prediction (in this repo it prefers a fix to the factory itself over
  a local rule), and the rules report later checks the prediction against new
  runs. A fix for a situation that may not recur soon (a usage-limit resume, a
  job sent back by feedback, a run that looked at a page) carries an exposure
  marker, so only the runs that met that situation count, and a fix with none
  yet shows as untested instead of proven.

## Run it

You need Python 3.10 or later, git and `gh`. There are no packages to install,
at run time or in tests.

**Check it works from a clean clone** (no model calls, no network):

```sh
git clone https://github.com/marc-young/software-factory-v2 && cd software-factory-v2
python3 -B -m unittest discover -s tests -t .      # the whole suite: 1,854 tests, one process
bash factory/checks.sh                             # exactly what the gate runs, modules in parallel
```

**See the board:**

```sh
mkdir -p /tmp/board
cp -r factory/dashboard.html tests/fixtures/dashboard/jobs tests/fixtures/dashboard/limits.json /tmp/board/
python3 -m http.server 8000 --directory /tmp/board  # open http://localhost:8000/dashboard.html
```

The fixture jobs are test data, so some are hostile on purpose (an HTML
injection title, an unknown stage, a half-written record). The board is
expected to show those safely. Click a card to open the job's drawer. The Done
column groups its cards by year, month, week and day, and the browser
remembers which groups you opened.

**Install it into your own project.** Open [Claude Code](https://claude.com/claude-code)
in your repository and paste:

```text
Install the software factory into this project. Clone
https://github.com/marc-young/software-factory-v2 to a temporary folder, then
follow its factory/INSTALL.md and factory/hosts/claude-code/install.md step by
step: Check, Copy, Adapt, Verify, Hand over. Stop and ask me where the guide says to.
```

The same prompt works in an empty folder or a repository with no commits: the
guide then starts with its New project path, which bootstraps the repository,
writes starter files with a skeleton checks script, sets up the checks after
the first push and offers a first few issues to seed the queue.

Then label an issue `factory` and run `/factory run`. Later, run
`/factory update`: it checks upstream for a newer factory, files the update
issue (or picks the open one) and builds just that issue. You can also run
`python3 -B factory/bin/factory_update.py` yourself: it merges newer factory
versions into your project on a branch and lists the manual steps from the
changelog.

## What's next

What's still weak, honestly:

- **Escaped defects aren't measured.** "Merged" isn't "correct". The numbers
  above stop at the merge, so a bug found a week later doesn't count against
  the job that shipped it. Next: link fix-up issues and reverts back to the
  job that caused them, and report an escape rate per reviewer and tier.
- **The reviewers miss half of the real misses.** The case-insensitive path
  bug and the long-key layout bug still get through. Next: sharpen the
  security and UI definitions against those two cases, rerun the evals, and
  keep the change only if the baseline improves with no new false alarms.
- **One host, one machine.** There is only one adapter (Claude Code), with one
  local orchestrator. The core is host-neutral and checked by a conformance
  suite, but nobody has proved that with a second real host yet.

The rebuild's parity check (does v2 behave like v1 on the same issues?) is the
last open step of [`REBUILD.md`](REBUILD.md).

## License

Copyright (C) 2026 Marc Young.

The software factory is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version.

It is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR
A PARTICULAR PURPOSE. See the GNU General Public License for more details.
You should have received a copy of the GNU General Public License along with
this program. If not, see <https://www.gnu.org/licenses/>.

When you install the factory into your project, the factory's own files
(everything listed in [`factory/manifest.txt`](factory/manifest.txt)) stay
under the GPL. The code the factory builds for you, and your project's own
files, are yours: running the factory on a project doesn't put that project
under the GPL.

---

Built with the factory, from [specs](specs/README.md) through
[decisions](docs/decisions) to merged PRs. Contributions start as an issue:
label it `factory`. By contributing, you agree that your contribution is
licensed under the same terms.
