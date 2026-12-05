# 0047: The resume planner and the resume booking

## Context

Spec 018 User Story 2 has the orchestrator book its own `/factory run` for
just after a usage limit resets. The limits recorder (ADR 0033) already writes
the neutral snapshot `factory/limits.json`, and the adapter's host notes (ADR
0040) already say how this host books, lists and deletes a one-shot scheduled
prompt. The spec gives the rules (long window at 95% or more, else the short
window, plus 3 minutes, else 5 hours) and the cron shape, and leaves open the
tool's name, the off-switch path, the other fields of the planner's line, the
rounding, the long-window-only case, failure handling and where the
orchestrator's rules live.

## Decision

1. **Tool.** `product/factory/bin/factory_resume.py`, run with no arguments.
   The product names its tools `factory_<name>.py`; the reference's
   `resume-at` is informative only. It reuses `factory_limits`
   (`SNAPSHOT_PATH`, `read_snapshot`, `windows`, `parse_time`), so a missing,
   unreadable or invalid snapshot, or a malformed window, counts as absent
   exactly as the recorder treats it. It writes nothing and never books: the
   orchestrator books.
2. **Rules.** Long window valid, used 95 or more (inclusive, on the saved
   float) and resetting after now: its reset plus 3 minutes. Otherwise the
   short window valid and resetting after now: its reset plus 3 minutes.
   Otherwise now plus 5 hours. A long window under 95% with no future short
   reset falls back to 5 hours: a long reset can be days away, and scenario 3
   intends the fallback for "no usable reset".
3. **Rounding.** The target is converted to the machine's local zone and, when
   it has seconds, rounded up to the next whole minute, so the one-shot cron
   never fires before the reset plus 3 minutes. A target whose local
   conversion fails (out of range) is skipped for the next rule.
4. **Line.** `<cron>\t<local time>\t<reason>`: the cron is
   `<min> <hour> <day> <month> *` with plain integers, the local time is
   `YYYY-MM-DD HH:MM`, and the reason is one short phrase whose first word is
   `long`, `short` or `fallback`. Fixed first words make the rule testable.
5. **Failures.** Any argument is a usage error: one stderr line, nothing on
   stdout, exit 1. An unexpected failure is one stderr line prefixed
   `factory_resume: `, exit 1, never a stack trace. The orchestrator reports a
   planner failure in one line and the run goes on, as with the update check
   (ADR 0036).
6. **Off-switch.** `factory/resume.off`, matching `factory/update.off`. The
   orchestrator checks it, not the planner, so the planner only prints a line;
   the unattended runner (026) will read the same file. It is ignored by the
   nested `product/factory/.gitignore` (beside `/limits.json`, ADR 0033) and is
   in `test_manifest`'s `NEVER_LISTED`, because it is a local file inside the
   shipped `factory/` folder.
7. **Orchestrator.** The definition defines the resume-booking refresh once,
   in its own `## Resume booking` section, and every refresh point (run start,
   after a `MOVED` line, on a usage-limit end) uses it. End of run deletes
   every `/factory run` booking, since that is where the definition already
   knows the queue has drained. "Once per run" for the no-scheduling message
   is enforced by the wording only (ADR 0036 decision 8). The host terms stay
   in the adapter's notes, which need no change.
8. **No changelog entry.** The repo has no `CHANGELOG.md`; as in ADR 0042, the
   new allowlist entries ship with the first install.

## Consequences

- A session with no limits data (no H9) always books 5 hours ahead.
- A session on a host without scheduled prompts (no H10) never restarts
  itself; the definition and the host notes say so once per run.
- A closed session, or a headless run, loses its booking; the unattended
  runner (026) covers that case with its own schedule.
