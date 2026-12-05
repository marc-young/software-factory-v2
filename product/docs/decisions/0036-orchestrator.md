# 0036: The orchestrator definition

## Context

Spec 016 US1 and US2 describe the orchestrator: the session that runs
`/factory run`, starts the queue's jobs and carries out what the next-action
operation (025) prints. Its instructions are the portable definition named
`factory`, which the renderer already treats as the entry point (ADR 0004).
Four steps that 016 calls belong to tools later specs build: the update check
(021 US3, `--check` and the update off-switch), the resume-booking refresh
(018 US2), the health report (019) and the rules report (020). Spec 016 does
not say what to do while those tools are missing, what `/factory run <n>`
does beyond skipping the update check, what other arguments do before US3 is
built, where the host's spawn and message terms go, or how the orchestrator
knows which jobs "this run touched" and which it is "already running".

## Decision

1. **Steps without a tool print one line and go on.** The definition names
   each of the four steps with its spec number, worded as 016 words it. When
   the factory has no tool for a step yet, the orchestrator prints one line
   saying that step is unavailable and goes on. For the update check, that is
   an updater with no `--check`. This keeps `/factory run` usable now and
   matches 016 US1.1's "a failed check is reported, and the run goes on". The
   update off-switch is `factory/update.off`, the file the factory uses today
   (REBUILD.md); the orchestrator checks it before the update check, and the
   update check honours it on its own as well (021 FR-005).
2. **`/factory run <n>` starts only issue `<n>`.** It creates the job when the
   issue has none, then makes the next-action start call and carries out the
   result. It runs no update check. When the job finishes for this run, the
   orchestrator prints its summary and the end-of-run report.
3. **Other arguments get one line.** `/factory <anything>` (US3), `eval` and
   `diagnose` are not built. The orchestrator says in one line that only
   `/factory run` and `/factory run <n>` are available, and does nothing more,
   rather than guessing at US3. ADR 0045 replaces this decision for
   `/factory <anything>`.
4. **Host terms live in the host notes.** The portable definition says what to
   do in neutral terms (spawn in the background, send a message, stop an
   agent, a usage-limit end). The adapter's `notes/factory.md` gains a section
   naming this host's tools and parameters for spawning with a type, model,
   prompt and name, messaging a live agent, stopping a running agent and
   recognising a usage-limit end. The scheduling section is unchanged. The
   renderer appends the notes, so the rendered entry point holds both.
5. **"Touched" and "running" are kept in the orchestrator's context.** A job is
   touched when the orchestrator starts it in this run, and running from its
   start call until it prints `DONE` or `STOP`. When that context is lost,
   the queue and the job records hold the state (016 SC-002): the
   orchestrator reads the queue again and starts its `resume` and `new` rows,
   and the start call forgets the agents of an earlier session (025 US1.7).
6. **"A next-action call that moved a job"** is one that printed at least one
   `MOVED` line; those lines are how the orchestrator sees a move.
7. **Hand-merged jobs** are seen as a running job's queue row turning into
   `skip` with the note `merged`, or as a later `DONE merged`.
8. **Tested through the definition's text.** `tests/test_orchestrator.py`
   asserts the phrases of each scenario and rule, the end-of-run order, the
   metadata keys, the absence of decision logic (025 SC-002, by a term list)
   and the absence of host terms (constitution XIII, by the configured
   adapter's name, model names and host tool names). The adapter's
   `test_render.py` checks the new notes section in the rendered file.

## Consequences

- `/factory run` works before 018 to 021 exist, with one line per missing
  step. When a later spec builds a step's tool, it updates the definition to
  call it and drops that step's unavailable line.
- Rewording a checked phrase breaks a test on purpose; rewrapping does not.
- A new host adds its own spawn, message and stop notes; the portable
  definition does not change.
- The orchestrator holds no stage table, last-round rule or missing-file rule;
  changing the pipeline means changing `factory_next.py` only.
