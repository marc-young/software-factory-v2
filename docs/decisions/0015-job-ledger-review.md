# 0015: The Job Ledger's review operation

## Context

Spec 002 User Story 3 and FR-009 ask the Ledger to save a reviewer's review
as the round's review file, only when the job is in `review`, the reviewer is
routed and the first line is exactly `VERDICT: PASS` or `VERDICT: CHANGES`.
FR-012 asks for one output line, and FR-001 makes the Ledger the only writer.
ADR 0010 already fixed the command form the shipped reviewer definitions use:
`factory_ledger.py review <job> <reviewer>` with the text on standard input,
printing `<absolute path>: VERDICT: <verdict>`. The spec leaves open whether
the save also writes `job.json`, how the text is read, how line endings and
a missing round folder are handled, how the write stays atomic, and what
"exactly" means for the first line.

## Decision

1. **The review command doesn't write `job.json`.** It saves only
   `round-<N>/review-<reviewer>.md`. Sync (ADR 0012) already derives
   `reviews` from that file, so the file is the one source of truth and the
   verdict shows up on the next sync. Like sync, the command loads no
   configuration, makes no forge call and runs no git command.
2. **The text is read from standard input as bytes.** `main` takes an `inp`
   stream (default: the process's binary standard input), so tests never
   touch the real standard input. Text that isn't UTF-8 is a refusal, exit 1.
   A fourth positional argument is a usage error, so the text can never come
   from the command line.
3. **Order of checks.** Under the job's lock: the stage is `review`, the
   reviewer is a key of `routed`, the round is an integer of 1 or more, the
   text is UTF-8, then the first line. Each failure is one stderr line naming
   the job, what was found and what was needed, and nothing is written.
4. **Line endings become LF.** CRLF and lone CR are turned into LF before the
   first-line check and the save; nothing else is changed (a BOM included).
   The file is written as UTF-8 with `newline="\n"`.
5. **A missing `round-<N>/` folder is created** on a valid save. The record's
   round is the authority; the folder is only a container.
6. **The save is atomic.** The text goes to a temporary file
   `review.<random>.tmp` in the round folder, then `os.replace` moves it onto
   the review file. On a failure the temporary file is removed, so an earlier
   review stays byte-for-byte. The temporary name never matches
   `review-*.md`, so sync can't read a half-written review. A second valid
   save by the same reviewer replaces the first.
7. **"Exactly" is byte-exact after the BOM and line ending.** The first line
   is read with the same `first_line` that sync's `review_state` uses, and it
   must equal one of the two verdict lines. Other case, extra words and
   trailing whitespace (`VERDICT: PASS `) are refused, so every saved review
   syncs as `PASS` or `CHANGES`, never `invalid`.
8. **The printed path is resolved**, so it is absolute even when the jobs
   folder was given as a relative path.

## Consequences

- A reviewer that gets a refusal must fix its text and save again; the
  refusal line says which check failed.
- The dashboard and orchestrator see a new verdict only after a sync, as for
  every derived field.
- A reviewer whose text has trailing whitespace on its verdict line is
  refused rather than silently corrected.
- The shipped reviewer definitions (ADR 0010, 0013, 0014) work unchanged.
