# 0032: The builder agent definition

## Context

Spec 013 US1, US2 and FR-001 to FR-006 describe the builder: it implements
the job's spec in its workspace, verifies each acceptance criterion, commits,
never publishes, and rewrites `build.md` every round. It carries the shared
contract verbatim (ADR 0005) and follows the pattern of the other portable
definitions (ADR 0008). The specs leave open how a test proves the stories,
whether the `finish` hook is declared before the host's hook script exists
(ADR 0004 item 6 deferred it), the browser session name, the exact checks
command, what a round without a cause reads, and how the updater is named.

## Decision

1. **Tested through the definition's text.** `tests/test_builder.py` reads
   the real definition with `factory_render.parse_definition`, normalizes it
   with `factory_contract.normalize`, and asserts the phrases of each
   scenario and requirement, as `tests/test_spec_writer.py` does. It also
   cross-checks the definition against the Ledger: the required file equals
   `REQUIRED_FILES["builder"]`, and the status-line template, with `<N>` set
   to 3, matches `READY_LINE`. The spec's Independent Test (a live builder on
   a fixture repository with a fake forge) needs a running agent, so it is
   not automated.
2. **The finish hook is declared now.** FR-005 requires `hooks: finish`, and
   this spec wins over ADR 0004 item 6. The rendered `Stop` hook points at
   `factory/hosts/claude-code/finish_hook.py`, which spec 024 US4 builds. No
   host loads `product/claude/` before promotion, so the missing script has
   no effect until then.
3. **The browser session is `<job id>-builder`,** following 010 FR-008's
   `<job-id>-<role>` and the UI reviewer's wording for ports, sessions and
   stopping a server by PID.
4. **The checks command.** The builder runs
   `cd <worktree> && FACTORY_CHECKS=fast <shell> <main checkout>/factory/checks.sh`,
   where `<shell>` is the shell the script's first line names: the main
   checkout's checks, in the workspace, as the Gate and the nudge run them.
   The shell is named by role, not by program, so the definition names no
   host tool (constitution XIII, and the job's no-host-name check).
5. **A round with no cause** reads the last round's results and the newest
   feedback file, as 025 FR-003 says. This follows the step text and is not
   a new rule.
6. **The updater is named by role** ("the updater", "the updater's local
   update branch"), as in ADR 0008 decision 1, because spec 021's updater is
   not built in `product/` yet.

## Consequences

- Rewording a checked phrase breaks a test on purpose; rewrapping does not.
- The builder is the first real definition with a hook, so the rendered
  `product/claude/agents/builder.md` carries a `Stop` hook block. Until 024
  US4 lands, that hook's command would fail if a host loaded it.
- A change to the Ledger's status line or required file name fails
  `tests.test_builder` until the definition follows.
