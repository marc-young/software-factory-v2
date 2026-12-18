# 0230: The agent-run row's field contract

## Context

Issue #230: `run_row` in `factory/bin/factory_runs.py` writes one row per agent
run to a job's `agent-runs.json`, and health (spec 019), the rules report
(spec 020, through health), the OpenTelemetry export (spec 027) and the run
tool itself read those rows by key. Spec 008 FR-003 listed the row's contents
in prose and named several keys (`round`, `resumes`, `required_file`,
`end_kind`, `reply_verdict`, `tool_errors`) by no key at all. A renamed key, or
a reader that reads a key the run tool never writes, showed up only as a
silent null. `tests/test_ledger_runs.py` holds a hand-written `ROW_KEYS` set,
which checks the writer but not the readers, and is not the spec. ADR 0216
solved the same problem for the job record.

## Decision

1. **The list is a table in spec 008.** `### Agent-run row fields`, under the
   requirements after FR-034, with the columns
   `Key | Type | Null when | Meaning | Read by`. FR-034 makes it the contract
   and FR-003 refers to it. The test reads the table at run time, so the spec
   is the only list. One row per key `run_row` writes, in `run_row`'s order.
   Type is one of `string`, `integer`, `number`, `boolean` or `object`; Null
   when is `never` or the code's null cases; Meaning names the requirement or
   user story that defines the key.
2. **The `Read by` rule.** The specs whose tools read the key by name, in
   number order (`008`, `019`, `027`), or `none`. `008` is the run tool's own
   readers (`runs_cost`, `merge_runs`, `factory_group`, `machine_time`,
   `latest_row`, `fails_a_kind`, `failing_rows`, `save_run_copies`), `019`
   health's, `027` the export's. The rules report reads rows only through
   health's functions, so it adds no code. The diagnostician reads the whole
   log as data; the table's intro says so once instead of every row listing
   `019` for it, which keeps the column about code.
3. **The writer side** (`tests/test_agent_run_fields.py`, `WriterSideTest`).
   With the run tests' `RunsFixture` and `FakeAdapter`, a sync through
   `factory_ledger.main` writes the rows of a builder and a reviewer run in a
   temporary jobs folder. Every key a written row has and the table lacks, and
   every table key a written row lacks, is reported by name. No row is written
   by hand.
4. **The reader side** (`ReaderSideTest`): a function-scoped `ast` scan of
   `factory/bin/factory_health.py` and `factory/bin/factory_otel.py`. The
   other choice was a list of read keys that each module declares. A declared
   list is self-reported: it would mean editing two governed modules, and a
   new read the author forgets to declare passes. The scan needs no product
   change and fails on the new read itself.
5. **The `SCOPED` map**, written in the test: module → reader function → the
   variables in it that hold a row. Health: `who_of` (`row`), `latest`
   (`row`, in its nested `key`), `job_events` (`row`, `r`, `builder`),
   `resumed_rows` (`r`, `limit`), `exposed` (`row`). Export: `kept_runs`
   (`row`), `run_attributes` (`row`), `spans` (`row`, also in its nested
   `run_span`). A nested function is covered by its enclosing function's body.
   Other variables in those modules named `row` (health's report rows in
   `pattern_line` and the like), and `record` and `event`, are not rows and are
   not scanned. A function `SCOPED` names that the module lacks is reported.
6. **Key resolution.** Inside a scoped function, every `<var>.get(<key>)` and
   `<var>[<key>]` on a scoped variable is a read. The key is a string constant,
   or a name bound by an enclosing `for` over a tuple or list of string
   constants, which resolves to each of them (the export's
   `for key in ("turns", "tool_calls")`). Any other key is reported as a read
   the scan can't resolve, so the check never passes by skipping a read.
7. **Self-tests** feed each check a changed input: a written row with an extra
   key and one with a key removed, health source with `row.get("bogus_key")`
   in `job_events` and export source with the same in `run_attributes`, a read
   with a non-constant key, a renamed `SCOPED` function, and a table with a
   missing heading, a changed header, a malformed row, an empty cell or a key
   listed twice.

## Consequences

- Renaming, adding or removing a row key fails `tests.test_agent_run_fields`
  with the key named, and the fix includes the spec 008 row. So does a health
  or export read of a key the table doesn't list.
- The scan doesn't catch a new reader function, or a new variable holding a
  row, that `SCOPED` doesn't name; such code needs a `SCOPED` entry. Readers
  outside health and the export (the run tool's own readers, the rules report)
  are recorded in `Read by` but not checked; that is a later job.
- The check is one way on the reader side: a `Read by` entry whose reader no
  longer reads the key is not reported, and the Type, Null when and Read by
  cells are not checked against the code.
- `tests/test_ledger_runs.py` keeps its `ROW_KEYS` check; the two agree today.
- The run copy (FR-014), the run summary (FR-025) and the running-agents
  snapshot (FR-031) have no field table here.
