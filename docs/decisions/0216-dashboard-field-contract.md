# 0216: The dashboard's job record field contract

## Context

Issue #216: `factory/dashboard.html` reads each job's `job.json`, and the
Ledger writes it, but no file named the fields the page relies on. A renamed
Ledger field, or a page read of a field the Ledger never writes, showed up
only as a blank on the board. The dashboard tests check the page against
hand-written fixtures, which could drift from what the Ledger writes. Spec 017
governed the page but listed no record fields.

## Decision

1. **The list is a table in spec 017.** `### Job record fields`, under the
   requirements, with the columns `Field | Defined by | Read`. FR-008 makes it
   the contract. The test reads the table at run time, so the spec is the only
   list. `yes` rows are fields the page's script reads; `no` rows are fields
   the page does not read that a fixture record carries (`id`, `round_limit`,
   `next…`, three intake fields and two running-agent fields). Ledger fields
   that the page does not read and no fixture carries (`machine_phases`,
   `branch`, `workspace`) get no row.
2. **Path notation.** Dotted keys (`intake.risk`); `[]` for each item of a
   list of objects (`running_agents.runs[].agent`); `*` for a map keyed by
   data (`routed.*`, `reviews.*`, `metrics.groups[].metrics.*`,
   `metrics.groups[].breakdown.*`). A path stops at a scalar, a list of
   scalars or `*`, and every parent of a listed path is listed. The same rules
   turn a record into its set of paths, on every side of the check: a `*` path
   is present when its map is non-empty, a `[]` path when some item has the
   key. The table's `*` rows tell the walker which objects are maps.
3. **The Ledger side** (`tests/test_dashboard_fields.py`, `LedgerSideTest`).
   One job goes through the Ledger's own operations in a temporary main
   checkout: create with the create tests' fake forge, the next-action save
   (which names the intake agent in `next.running`), the routing save, a sync
   with the run tests' fake adapter holding an unfinished intake run and a
   project metrics script, then the moves to spec, build, gate (publishing
   through the move tests' fake forge, which gives `pr` and `pr_url`) and
   review, and a second sync. The test unions the paths of the record saved
   after each sync and reports every listed path neither has. No field or
   record is written by hand. It needs bash for the metrics script, so it is
   skipped without one, as the metrics tests are.
4. **The page side** (`PageSideTest`). A regular-expression scan of the page's
   main script, with no JavaScript parser:
   - `record.<chain>` anywhere in the script, with nested keys
     (`record.intake.risk` is `intake.risk`);
   - `<x>[1].<chain>` on `[id, record]` entry pairs, except the regex match
     arrays `match` and `heading`;
   - a scoped table, `SCOPED`, written in the test: page function → variable →
     the field path it holds (`runningAgents`: `snapshot` → `running_agents`,
     `limits` → `running_agents.stuck_after`, `entry` →
     `running_agents.runs[]`; `metricGroups`: `metrics` → `metrics`; the
     metric-group variables `g` and `group` in the functions that hold metric
     groups → `metrics.groups[]`; `r` in `trendTables` and `weekly` → the
     record). The variable's property chains are collected only inside that
     function's body (from `function <name>(` to the next `}` at column 0).
   A trailing method call is not a field (`record.ended_at.slice(…)` reads
   `ended_at`). A read that is not a `yes` row is reported by path, and a
   function that `SCOPED` names but the page lacks is reported too, so the
   table can't go stale silently.
5. **The fixture side** (`FixtureSideTest`). Every parsable fixture record's
   paths must be table rows, unless the test's constant
   `DELIBERATELY_INVALID` maps `(fixture id, path)` to a one-line reason. It
   starts empty: today's hostile fixtures are hostile in their values (`013`)
   or don't parse (`014`, skipped as `fixture_records()` does), not in their
   field names. A test checks each entry has a reason and is still needed.
6. **Self-tests** feed each check a changed input: a Ledger record with
   `metrics_error` renamed, a page script with `record.title_x` added and one
   with `entry.calls` inside `runningAgents`, a fixture record with `bogus`,
   and a table with a missing heading, a malformed row or a missing parent.

## Consequences

- Renaming a field the page reads, on either side, fails
  `tests.test_dashboard_fields` with the path named, and the fix includes the
  spec 017 row.
- The scan does not catch a new helper that reads record data under a new
  variable name or in a function `SCOPED` does not list, nor a read through
  bracket access (`record["x"]`) or destructuring. Such a helper needs a
  `SCOPED` row. Bracket reads of map keys (`group.metrics[key]`) are covered
  by the map's `*` row by design.
- The check is one way on the page side: a `yes` row the page no longer reads
  is not reported (out of scope for #216).
- `agent-runs.json`, the round files' headers, `limits.json` and
  `events.jsonl` have no field contract here.
