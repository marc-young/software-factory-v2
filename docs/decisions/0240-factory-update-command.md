# 0240: The /factory update command

## Context

Issue #240: a person wants one command that checks upstream, files the update
issue and runs it. `--check` files the issue with no label and only a person
may label it (ADR 0043), and the orchestrator has no deterministic way to say
which issue to run.

## Decision

1. **Name.** The updater gets a mode `--request`; `/factory update` runs it and
   then `/factory run <n>`. It shares `--check`'s comparison, refusals,
   duplicate rules and issue body.
2. **Result line.** The last line on standard output is `UPDATE <n>` or
   `UPDATE none <reason>`, and the orchestrator acts on that line alone. The
   prefix does not collide with the `RUN <id>` line the run summary searches
   for.
3. **Author rule.** Anyone can open an issue with that title, so `--request`
   counts an update issue, open or closed, only when it has a job, carries the
   queue label or was opened by the operator. It ignores any other, and files
   its own when no issue counts, so a stranger can neither block nor suppress
   an update. A labeled one is run whoever opened it: a person with triage
   access added the label, which is the trust boundary. This follows the
   operator's feedback on the pull request and replaces the first design, which
   refused on a stranger's open issue.
4. **Several open issues.** The first in the forge's listing that counts is
   used.
5. **Up to date wins.** When upstream equals the base the result is
   `UPDATE none`, even with an update issue still open.
6. **Off-switch and flags.** `--request` ignores `factory/update.off`, since a
   person asked. With `--check`, `--pr` or `--force` it is a usage error.
7. **Constitution IV** gets one sentence: a command a person types to have an
   issue built counts as that person adding the queue label, and an automatic
   check never does. Governance says the constitution is amended only in a
   human-authored pull request, so a person decides at review whether to merge
   the sentence from a factory PR. The version line is unchanged.
8. **Changelog.** The entry carries the render step, as earlier entries for
   definition changes do, although the rendered skill is shipped.

## Consequences

- `--check` is unchanged: it files with no label, respects the off-switch and
  counts every issue with the title, whoever opened it.
- An unlabeled update issue with no job that another account filed, for
  example a `--check` run under another login, is ignored, so `--request` files
  a second one.
- An open update issue whose `- New:` commit is older than upstream's newest is
  run as it is, not replaced.
- No new permission entry: `factory_update.py` is already allowed with any
  arguments.
