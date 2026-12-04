# 0028: The Gate's finish nudge

## Context

Spec 005 User Story 3 has a hook run the project checks when the builder
tries to finish, block the stop once with the failure when they fail, and let
the builder stop the second time. Spec 024 capability H7 lets a host run a
command when an agent tries to finish and block that finish once with a
message; the host-side hook script (024 US4.1) is a separate story. US4.2
gives the nudge `FACTORY_CHECKS=fast`, and US4.4 says every Gate entry point
exits 2 on an invalid `gate_checks_mode`. The specs leave open where the
nudge lives, how it knows it already blocked a stop, what it prints, and
which of the Gate's other steps it shares.

## Decision

1. **A separate module.** The nudge is
   `product/factory/bin/factory_nudge.py <job> [--again]`, not a flag on
   `factory_gate.py`, so the Gate's CLI, record and tests stay unchanged. It
   is still a Gate entry point: it imports `checks_mode`, `checks_env`,
   `run_checks`, `find_shell`, `workspace_path`, `output_lines` and `fence`
   from `factory_gate` and reimplements none of them (ADR 0025 decision 1).
   Like the Gate, it runs the main checkout's `factory/checks.sh` in the
   job's workspace with the first bash on PATH (ADR 0022).
2. **`--again` is the "already blocked once" signal.** A host with H7 tells
   its hook whether this stop already follows a block, so the adapter passes
   `--again` then. The nudge keeps no state on disk and counts no blocks:
   keeping state would mean writing into the job folder and knowing when a
   stop ends.
3. **Output and exit codes**, following 005 FR-008:
   - exit 0 and one line starting `NUDGE: ALLOW` on stdout: allow the stop
     (the checks passed, or `--again`);
   - exit 1 and the block message on stdout: block the stop. Its first line
     is `NUDGE: BLOCK: the project checks exited <code>`, then an
     instruction to fix the failure and finish again or report `BLOCKED`,
     then the last 40 lines (`NUDGE_TAIL`) of the output in a fenced block;
   - exit 2 and one line on stderr starting `factory_nudge: `: a usage or
     environment error. What the adapter does with it is its own decision.
4. **All refusals happen even with `--again`.** The nudge loads the config,
   resolves the mode, reads the job and finds the workspace, the main
   checkout's checks script and the shell before it looks at `--again`, so
   an invalid mode or a missing job gives exit 2 either way.
5. **No protected-path check, no reruns, no gate record.** The nudge only
   tells the builder early that the checks fail. It writes no `checks.md` or
   `checks.log`, needs no build round and never moves the job; the Gate
   still decides the round with the full checks, protected paths and reruns.

## Consequences

- A builder that ignores the block once can still stop; the Gate then fails
  the round as before.
- The nudge runs `fast` checks whatever `gate_checks_mode` says, so a project
  can keep the builder's wait short while the Gate runs the full suite.
- A protected-path change is not reported until the Gate runs.
- On a host without H7 nothing calls the nudge, and nothing else changes.
