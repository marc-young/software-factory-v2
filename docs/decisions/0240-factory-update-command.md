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
3. **Author rule.** An open update issue with no job and no queue label is
   labeled only when the operator opened it, because anyone can open an issue
   with that title. One that already carries the label is run whoever opened
   it: a person with triage access added it, which is the trust boundary.
4. **Several open issues.** The first in the forge's listing is used, as
   `--check` matches them.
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

- `--check` is unchanged: it files with no label and respects the off-switch.
- An open update issue whose `- New:` commit is older than upstream's newest is
  run as it is, not replaced.
- No new permission entry: `factory_update.py` is already allowed with any
  arguments.
