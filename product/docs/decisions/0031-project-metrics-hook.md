# 0031: The project metrics hook

## Context

Spec 009 User Story 1 lets a project report its own numbers per job: on every
sync the Job Ledger runs the project's optional metrics script with the job
folder, validates its output (FR-001) and stores its groups in the job record,
in front of the reserved Factory group of spec 008 (ADR 0030 point 7 fixed the
`{"groups": [...]}` shape for this). A failure never blocks a move (FR-002),
the job folder reaches the script only as an argument (FR-003), the timeout is
adjustable in tests (FR-004) and the Gate protects the script (FR-005). The
spec leaves open where the script runs from, how it is started and killed,
the error texts, some validation details and where the FR-003 warning lives.

## Decision

1. **Where and when.** The script is `factory/metrics.sh` in the main checkout
   (`project_root`, the jobs folder's grandparent). Only the `sync` command
   runs it; moves, the Router's `sync_fields`, `summary`, `queue`, `create`,
   `review`, `feedback`, `reject`, `merge` and `cleanup` never do. `sync`
   resolves the job, runs the script **before** taking the job's lock, then
   applies the result under the lock in the same save as the other synced
   fields. A move therefore never waits on the script (SC-001).
2. **How it runs.** `[bash, <script as posix path>, <job folder>]`, the job
   folder as `job_dir.resolve().as_posix()` (ADR 0030's tie form, which bash
   on Windows reads). bash is the Gate's `factory_gate.find_shell` (the first
   bash on `PATH`, skipping System32 on Windows), imported inside the function
   because `factory_gate` imports the Ledger (ADR 0029). The script's
   executable bit doesn't matter. The working directory is the main checkout,
   stdin is the null device and the environment is the Ledger's own; nothing
   else about the job is passed.
3. **Untrusted job files (FR-003).** The job folder's files were written by
   agents, so a metrics script must treat them as untrusted data and must
   never be executed, sourced or evaluated. The Ledger's module docstring and
   the `AGENTS.md` sync line say so; there is no product user guide yet.
4. **Timeout and the process tree (FR-004, SC-001).** `METRICS_TIMEOUT_SECONDS
   = 60`, a module constant read at call time, so tests patch it; there is no
   configuration key. On POSIX the script starts in a new session and the
   whole group gets `SIGKILL`; on Windows it starts in a new process group and
   `taskkill /T /F /PID` kills the tree, then `kill()` as a fallback. The
   Ledger then reaps it, waiting at most `METRICS_KILL_WAIT_SECONDS`. stdout
   and stderr go to two anonymous temporary files, not pipes, so a process
   that escaped the kill and still holds them can't make the read hang.
5. **Validation (FR-001).** UTF-8 without a BOM, JSON with `NaN`,
   `Infinity` and `-Infinity` rejected and duplicate object keys rejected.
   Then, group by group and key by key in output order, the first broken rule
   is reported: the top level is an object whose only key is `groups`, a list
   of at most 5; each group has only `name`, `metrics`, `card`, `breakdown`,
   with `name` and `metrics` present; `name` is 1 to 40 characters, not
   `Factory`, not an earlier name; `metrics` has at most 12 entries, keys of 1
   to 40 characters, each a count (an `int`, not a `bool`, >= 0) or `[num,
   den]` counts with num <= den; `card` is distinct metrics keys (empty is
   fine); `breakdown` has at most 20 entries, keys of 1 to 40 characters,
   count values. Floats, `5.0` included, are never counts. `{"groups": []}`
   is valid. Valid groups are stored exactly as parsed.
6. **Project groups come only from this sync.** `metrics` is the groups from
   this run, then the Factory group, through `with_factory_group`. With no
   script or any failure there are no project groups, so groups an earlier
   sync stored are dropped (FR-002 "sets the project part to null"). This
   replaces ADR 0030 point 7's carrying over of groups already in the record.
7. **Error texts (FR-002).** One message, first in `metrics_error`:
   `metrics.sh exited <code>: <last non-empty stderr line>` (or without the
   colon part when stderr has none), `metrics.sh did not exit within <s> s`,
   `metrics.sh output: <first broken rule>`, `metrics.sh: no bash found on
   PATH` and `metrics.sh: cannot start: <reason>`. Any other exception while
   running, decoding or validating becomes `metrics.sh: <type>: <message>`
   and never fails the sync. The 008 "agent runs:" notes follow, joined with
   `; `; the whole line goes through `one_line` and is cut to 200 characters,
   which may shorten a note. A successful run adds nothing, so it clears an
   earlier project error.
8. **The Gate (FR-005).** `factory_gate.FACTORY_OWNED` already lists
   `factory/metrics.sh`, so a branch that changes it fails the Gate. The Gate
   is not changed.

## Consequences

- A slow or hanging script delays only the sync that ran it, by at most the
  timeout plus the kill wait; moves and every other command are unaffected.
- A project's numbers disappear for a sync whose script fails; the next good
  sync brings them back. A script that wants stable numbers for a finished
  job must cache them itself.
- The ADR 0030 test that seeded project groups in the stored record now gets
  them from a fixture `factory/metrics.sh`.
- Tests that run fixture scripts need bash on `PATH` and skip without it.
