# 0154: Run copies of failing agent runs

## Context

Issue #154 asks the Ledger to keep the evidence of a failed agent run after
the host deletes its run record. Spec 008 User Story 4 (FR-013 to FR-022) says
which runs are saved, what a copy holds, the caps and the notes. A few details
are not settled there.

## Decision

1. **Selection is written again in the ledger.** `failing_rows` and
   `fails_a_kind` repeat the per-run kinds of `factory_health.job_events`, and
   `health_time` repeats `factory_health.parse_time` so the latest builder of
   a failed round is picked by the same start ordering. Health imports the
   ledger, and health's file stays unchanged.
2. **Messages of other roles are left out.** A copy keeps only `prompt`,
   `agent` and `tool` messages; a message of any other role, or one that is
   not an object, is not copied, since FR-014 lists keys only for those three
   roles. A `tool_calls` value that is not a list is left out, and so is a
   call that is not an object.
3. **Only text fields are cut.** `id`, `time`, `role`, `model`, `usage`,
   `error`, `call_id` and `ok` are copied as they are. A non-string value of a
   field that is cut is copied unchanged.
4. **The file cap uses a binary search.** A copy's size grows with each kept
   message, so the longest leading run that fits is found by a binary search
   over the number of messages, with `cut_messages` counted in the size.
5. **Atomic write without `write_text`.** A copy is written with its own
   `mkstemp` in `runs/`, `fsync` and `os.replace`, like `save_record`, so a
   failed write removes the temporary file and the agent-run log's
   `write_text` stays separate.
6. **Checks in order.** Per run: a safe name, then an existing file (saved
   copies are never rewritten), then the file cap, then the job cap, then the
   write. An `OSError` at any of these steps, including `runs` being a
   regular file, is a `runs: <id>: <reason>` note. Any other unexpected error
   is a `runs: <id>: <type>: <message>` note, so a copy never fails the sync.
7. **The setting is checked once per call** with run records, before any copy
   is made; a bad setting gives one note and saves nothing.
8. **Signature.** `agent_runs(job_dir, record, adapter, log, config, groups,
   problem)`: the configuration is a required positional argument, passed by
   `sync` and by the next-action save.

## Consequences

- Health's counting and the copies' selection must change together; a change
  to one of health's per-run kinds needs the same change in `fails_a_kind`.
- A copy holds no full tool output and no message of an unknown role, so a
  diagnosis from a copy sees the tool-call trail and first lines only.
- The job cap counts only regular `*.json` files in `runs/`, so other files
  there never block a copy.
