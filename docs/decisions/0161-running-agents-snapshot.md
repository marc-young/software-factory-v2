# 0161: Running-agents snapshot on the board

## Context

Issue #161 asks the board to show which agents are running for a job, how
long they have run and when they last called a tool, and to flag runs that
look stuck. The host's run records already hold unfinished runs with timed
messages (spec 024 FR-006), but the board reads only the job folders, and the
orchestrator never writes to them while it waits. Spec 008 User Story 6 (FR-030
to FR-033) and spec 017 User Story 1.6 describe the behavior; these choices
were left to the build.

## Decision

1. **A field in `job.json`, not a separate file.** The Ledger writes the
   snapshot as `running_agents` in the job record. The board already polls
   `job.json`, so it fetches no new path, and a leftover snapshot is cleared
   by removing the key. The name avoids `next.live`, which already means
   "agents this session can address".
2. **The setting is `stuck_runs`**, with `elapsed_seconds` 5400 and
   `idle_seconds` 900 as code defaults, read like `run_copies`. A bad value
   gives both defaults, not a partial mix, and a `live:` note. The snapshot
   carries the thresholds in effect (`stuck_after`), so the page needs no
   configuration of its own.
3. **Name-to-run matching.** The agent is the `next.running` name less its
   `-<job id>` suffix and anything after it (the `-r<N>` of a reviewer). The
   run is an unfinished run tied to the job of that agent; a reviewer's must
   also carry round N in its first prompt. The latest `start` wins, so an
   earlier interrupted run of the same agent never shows. A reviewer name
   without `-r<N>` matches nothing.
4. **Times are cut to the second** (`YYYY-MM-DDTHH:MM:SSZ`), the only format
   the page's `parseTime` accepts; second precision is enough for
   minute-scale thresholds.
5. **Computed in `agent_runs`.** The snapshot is built in the shared
   agent-run step from the run log it already has, so `sync` and the
   next-action save both refresh it and `factory_next.py` (whose decision code
   the Approver guards, spec 025 FR-008) is unchanged. At a `SPAWN` save the
   new agent has no run record yet, so building it before the spawned names
   are added gives the same result.
6. **The idle check is fixed by the snapshot** (`taken_at` − last tool call,
   or the start without one), because a newer tool call can only be known
   from a newer snapshot. The elapsed check uses the page's clock and ticks.
7. **`live` changes only `running_agents`.** It resolves every named job
   before any save, so an unknown name saves nothing, and it prints a bad
   `stuck_runs` note on stderr rather than in `metrics_error`, which it leaves
   alone.
8. **Entries the page cannot parse are skipped**: a missing or bad start,
   agent, round or tool-call count, or a last tool call that is neither null
   nor a time. A bad threshold or `taken_at` turns only its check off.

## Consequences

- The snapshot is as fresh as the last sync, next-action save or `live` run.
  Nothing refreshes it on a timer while the orchestrator waits; a follow-up
  can add that. The card shows the snapshot's age so a stale one is visible.
- A move to a waiting or terminal stage outside the next-action operation may
  leave a stale snapshot until the next sync; the board shows snapshots only
  for running stages.
- The item text uses the singular "1 tool call" for one call.
