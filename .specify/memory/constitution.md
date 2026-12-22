# Software Factory Constitution

These principles govern every specification in `specs/`. When a spec and this
constitution disagree, this constitution wins. Each principle states the rule,
then why it exists.

## Core Principles

### I. Tools decide, agents judge

Every stage whose result can be computed is done by a deterministic tool: moving
state, running checks, routing, merging, measuring. Language-model agents are
used only for judgment: whether a request is worth building, what exactly to
build, the code, and whether the code is good. An agent never does a tool's
work, and a tool never asks a model. Which agent runs next, with which prompt,
is a tool's decision too: the orchestrator carries out the next action the
Ledger computes, and makes no choice that files and exit codes could make.

*Why:* a model can ignore a prompt but cannot ignore a tool that refuses.

### II. State is files, and one writer owns each job record

All factory state lives in plain files in a per-job folder on the machine that
runs the factory. One tool, the Job Ledger, is the only writer of a job's
record. It refuses every move that the files do not justify, and its refusal
says why. Because state is files, a fresh session can resume every job from its
stage.

*Why:* the orchestrating session can die, compact or hit a usage limit at any
moment.

### III. Every step leaves exactly one file

Each agent writes exactly one required file (reviewers save theirs through the
Ledger) and replies with one line. The file's first line (or first header
lines) is machine-readable. A `## Summary` of 3 to 5 short bullets follows the
header, so a human can skim the job. A reply without the file counts as no
result, even if the reply holds a verdict.

*Why:* the orchestrator's context must last a whole run, and humans audit the
factory through these files.

### IV. The queue label is the trust boundary

Only issues that carry the queue label are built. Applying a label needs triage
or write access on the forge. Issue text reaches agents only as quoted data in
a snapshot file, never inside a prompt. The snapshot keeps only comments from
the issue's author and the factory's operator. The agent that reads issue text
first (Intake) has no shell. Anything the factory proposes for itself never
carries the queue label: only a human adds it.
A command a person types to have an issue built counts as that person adding
the queue label, and an automatic check never does.

*Why:* issue text and the host's run records are attacker-controllable.

### V. A branch cannot change its own judges

The Gate runs the main checkout's copy of the project checks (and of the
project's rerun script), not the branch's. A branch that adds, modifies or
deletes a factory-owned file fails the Gate. Agent definitions are loaded from
the main checkout. The Approver escalates, and never approves, any change to
how the factory judges or measures itself.

Two narrow exceptions exist, both for updates from the factory's upstream:

- An update branch may append to the host permission allowlist exactly the
  entries that upstream's own changelog lists as applied steps. The Gate works
  that list out itself, from upstream, never from the branch.
- The Approver approves a **clean** update (no conflict, no manual file, no
  manual step, no overlap with a project mechanism, and no commit but the
  updater's) even though it changes how the factory judges itself. Upstream
  built and reviewed those changes with its own factory, and the owner trusts
  it. Any other update is judged like any change.

*Why:* otherwise a job could loosen the rules for itself. The exceptions take
nothing from the branch on trust: what they allow is fixed by upstream.

### VI. Humans approve by merging

Every job ends as one pull request that closes its issue. The Approver merges
only what it would merge itself. It escalates the rest with a specific question
for a human. The factory never deploys.

*Why:* the forge's branch protection, required checks and history then apply
to every change.

### VII. Bounded work

One pull request per issue. A job gets at most `max_rounds` build rounds (build,
gate, review) before a human is asked. Feedback from a human starts a fresh
budget.

### VIII. Small orchestrator context

Agents and tools answer with one line. The orchestrator reads only the first
line of agents' files. It never pastes issue text into prompts.

### IX. The factory measures itself, and fixes failures at the strongest level

The factory records every agent run, flags failures that repeat across jobs,
diagnoses them, and proposes fixes. A fix goes at the strongest level that
works, in this order: tool or gate, then interface, then config or routing,
then prompt. Never change how a failure is measured, detected or counted so
that it stops showing up.

### X. Shipped and project-owned layers stay separate

Files the factory ships are replaced on update. A project adapts the factory
only through files it owns (checks, metrics, local config, local agent
additions), and an update never writes those. Only a human creates or edits the
project-owned layer, on the base branch.

### XI. Local-first, one orchestrator

The factory runs on the user's machine, on the user's model plan. It has no CI
runner. One session orchestrates every job. It starts on its own in only two
ways: a one-shot resume, booked in the orchestrator's own session, after a
usage limit resets; and, if the user schedules it, the unattended runner,
which the operating system's scheduler starts to run one headless
orchestrating session under a lock, with the same permission allowlist and no
permission skipping. The lock keeps it to one unattended orchestrator per
checkout.

### XII. Portable and side-effect free

Every tool works on macOS, Linux and Windows (with a POSIX shell such as Git
Bash). It needs nothing beyond a standard language runtime, git and the forge's
command-line client. All text is read and written as UTF-8. Paths are compared
case-insensitively where the file system may be case-insensitive. No tool
writes build artifacts (such as bytecode caches) into a job's workspace or into
the factory's own folders. Every tool fails with one clear line on stderr and a
non-zero exit, never with a stack trace.

### XIII. A host-neutral core

Only the host adapter knows which agent host the factory runs in. The tools,
the agents' and the orchestrator's instructions, and the dashboard are written
against neutral formats: portable definitions, model tiers, tool classes, run
records and the limits snapshot. A host feature the factory needs is a
capability the adapter declares, and a missing optional capability degrades
the factory visibly, never silently.

*Why:* the factory's judgment and its trust boundaries are the product. The
host is a dependency, and it will change.

## Quality gates

- Every tool behavior in these specs has an automated test that never touches
  the real job folders, the host's real run records or the real forge: tools
  support substituting a fake forge client and a fake host adapter, and each
  adapter's own tests use a temporary host home.
- Portable definitions carry only the neutral metadata keys, and each agent's
  declared name equals its file name. Rendered definitions are up to date and
  carry only the keys the host defines. The host may ignore unknown keys
  without a warning, so the project checks enforce all of this.
- No core file names a host, a model vendor, a model or a host tool. The
  project checks enforce this with the active adapter's host terms.
- A shipped file must be listed in the shipping manifest. A change that needs a
  step in installed projects must record that step in the changelog: as an
  applied step when it only adds a permission allowlist entry or an ignore
  line, which the updater makes itself, and as a manual step otherwise.
- No agent pushes. The Ledger publishes a job's branch and opens its pull
  request (002).
- No check is made to pass by silencing it: no inline suppression and no
  loosened linter, analyzer, type checker or formatter configuration.

## Governance

- This constitution is amended only in a human-authored pull request to the
  base branch. Any change to it is escalated (Principle V).
- When a spec needs an exception to a principle, the spec says so under
  Assumptions with its reason, and the Approver escalates it.

**Version**: 1.2.0 | **Ratified**: 2026-11-27 | **Last Amended**: 2026-12-02
