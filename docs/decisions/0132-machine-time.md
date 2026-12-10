# 0132: Machine time on job cards

## Context

Issue #132 asks for a job card to show two times: the wall clock (from the
job's start to its end, which includes every wait for a usage limit or a
human) and the machine time (only the time agents and the gate's checks
actually ran). Spec 008 (US3, FR-010, FR-011) and spec 017 (US1 scenario 2)
now describe machine time; this record keeps the choices behind them. The
data already exists in two places: each agent run's neutral run record (spec 024 FR-006),
read by the full sync into `agent-runs.json`, and the gate's round records
(`round-<N>/checks.md` and `merge-checks.md`), whose `## Summary` and rerun
lines hold the seconds the checks took.

## Decision

1. **A per-row `machine_seconds`.** `run_row` stores each run's `end` minus
   its `start`, less its usage-limit waits, on the agent-run row. A wait is the
   gap from an `agent` message whose `error` is `limit` to the next message in
   the same run, since the run record has no other wait marker and the agent
   does nothing in that gap; a limit message with no later message adds no
   wait. The waits are only known while the raw run record is read, so the row
   keeps them for later syncs, even after the host's records are gone. A row
   saved before this change adds its `end` minus its `start`.
2. **Two job fields, set by the full sync only.** `sync` sets
   `machine_seconds` (the total) and `machine_phases` (exactly `intake`,
   `spec`, `build`, `gate`, `review` and `approve`) on every sync, from the
   rows `agent_runs` used. `agent_runs` now returns those rows. The Router's
   `sync_fields` and `move` don't set them.
3. **Phases by agent.** `intake`, `spec-writer`, `builder`, any `reviewer-*`
   and `approver` map to the five agent phases. Approver runs get their own
   `approve` phase so the total is the phases' sum. A row of any other agent
   adds to the total only, which keeps the six keys fixed. Overlapping rows
   (reviewers run side by side) each add their full time.
4. **Gate time from the existing round records.** Each `checks.md` and
   `merge-checks.md` adds the seconds of its `- Checks passed|failed: exit
   <code> after <s> seconds.` line and each `- Rerun <k>: exit <code> after <s>
   seconds:` line. Lines after the `## checks.sh` heading are the checks'
   output, so they are not read. A file or line that is missing or doesn't
   parse adds 0 and never fails the sync. `merge-checks.md` is overwritten by
   each merge-time run, so only the last merge-time run per round counts; the
   gate is left unchanged.
5. **Units and display.** Values are seconds rounded to one decimal, matching
   the gate's `.1f`. The card shows the total as `H:MM:SS` (whole seconds,
   rounded down), the wall clock's format, or `-` when the record has no
   number of 0 or more, as `cost` falls back. A job with no runs and no round
   files gets 0.
6. **Waits between runs need nothing.** Usage-limit and human waits between
   runs are never inside a run or a checks run, so they are never counted.

## Consequences

- The card's time fact is now labeled `wall clock`; a `machine` fact follows
  it. The drawer, the totals strip, Trends and the limits panel are unchanged,
  and the per-phase seconds are stored but shown nowhere yet.
- A job synced before this change shows `-` until its next full sync; older
  rows then count with their limit waits included, because the raw records
  that would show the waits may be gone.
- Earlier merge-time gate runs of a round are lost to machine time, because
  the gate overwrites `merge-checks.md`.
- Time the finish nudge spends running the checks is inside the builder's run,
  so it counts as `build`, not `gate`.
