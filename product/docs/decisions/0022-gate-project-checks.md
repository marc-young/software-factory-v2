# 0022: The Gate runs the project checks

## Context

Spec 005 User Story 1 asks for a Gate: after a build round it runs the main
checkout's project checks in the job's workspace, fails a branch that touches
a factory-owned file, writes the round's verdict and exits 0, 1 or 2. The
specs leave open the tool's name and command line, how the factory-owned list
is held and where the host permission settings path comes from, how renames
count, how the POSIX shell is found, whether the Gate fetches before it
compares, the log file's name, how the output block is fenced and what the
printed line says. Configured `protected_paths`, case-insensitive matching,
reruns, checks modes, the finish nudge and the update allowance are later
stories (US2 to US6) and stay out.

## Decision

1. **The tool.** `product/factory/bin/factory_gate.py <job>`, following the
   product's `factory_*.py` naming. `<job>` is a job id or an issue number,
   resolved by the Ledger's `find_job`. `main(...)` takes injected paths and
   streams like `factory_route.main`, plus `project_root` (default: the
   folder above `factory/`), so tests never touch real job folders.
2. **Refusal.** The Gate exits 2 with one line on stderr and writes nothing
   when the record's `round` isn't an int of 1 or more, when `round-<N>/` is
   missing, and on any usage or environment error: an unknown job, a
   configuration that fails to load, a missing workspace, a main checkout
   without `factory/checks.sh`, no shell, no `origin/<base>`, a failed git
   command, a checks script that can't be started, or an unexpected error.
   It doesn't check the stage, so a second run in the same round works and
   overwrites the record and the log.
3. **Factory-owned files.** One constant list in the Gate, `FACTORY_OWNED`
   (`factory/checks.sh`, `factory/config.json`, `factory/config.local.json`,
   `factory/metrics.sh`, `factory/rerun.sh`), one folder list,
   `FACTORY_OWNED_FOLDERS` (`factory/local` itself and everything under it),
   and the host permission settings, joined in `factory_owned_paths` so US2
   can extend the matching there. Matching is exact and case-sensitive for
   now. Nothing in the configuration removes an entry.
4. **The adapter declares its permission settings.** The adapter's `render`
   object gains `permissions_path`, the permission allowlist's path inside
   `host_folder` (024 FR-004); the shipped adapter declares `settings.json`.
   The Gate protects `<host_folder>/<permissions_path>`. An adapter that
   can't be loaded, or lacks either value as a non-empty string, exits 2.
   No core Gate file names the host or its folder (constitution XIII).
5. **The comparison.** `git merge-base refs/remotes/origin/<base> HEAD`, then
   `git diff --name-status --no-renames -z <merge base> HEAD` in the
   workspace. With `--no-renames` a rename is a delete of the old path and
   an add of the new one, so both paths count. `-z` keeps unusual paths
   unquoted. The full remote ref avoids a local branch named `origin/<base>`.
6. **No fetch.** The Gate uses the workspace's existing `origin/<base>`: the
   Ledger fetches when it resets the workspace, and a fetch here would move
   the merge base under a branch mid-round. A missing ref exits 2.
7. **The shell.** `find_shell(path, windows, system_root)` is a pure lookup:
   the first `bash` (`bash.exe` on Windows) in the `PATH` entries, split on
   the OS path separator. On Windows it skips any entry that is, or is
   inside, `<SystemRoot>/System32`, compared case-insensitively with either
   slash, because that `bash.exe` starts a different environment. The
   checks run as `<bash> <main checkout>/factory/checks.sh` with the
   workspace as the working directory, stdin closed, stdout and stderr
   captured together, and the caller's environment unchanged.
8. **Output and log.** The output is decoded as UTF-8 with replacement and
   saved whole as `round-<N>/checks.log`, before the record, so a record
   never points at a missing log. The record keeps the last 80 lines, with
   `\r\n` read as one line break.
9. **The fence.** The `## checks.sh` block is fenced with backticks, one more
   than the longest run of backticks in its lines, and never fewer than
   three, so output can't close the block early.
10. **The record.** `GATE: PASS|FAIL`, `COMMIT: <full sha>` (HEAD, read before
    the checks run), a blank line, then `## Summary` (`Checks passed|failed:
    exit <code> after <s> seconds.`, `Factory-owned paths changed: <paths |
    none>.`, `Commit <short sha>.`), `## Protected paths` (`- <letter>
    <path>: factory-owned` per hit, or `None.`) and `## checks.sh`.
11. **The printed line.** `GATE: PASS <job>/round-<N>/checks.md`, or
    `GATE: FAIL <job>/round-<N>/checks.md: <reasons>`, where the reasons are
    the checks' exit code and the factory-owned paths changed. Exit 0 on
    PASS, 1 on FAIL.

## Consequences

- A branch can't change its own judges: the main checkout's script runs, and
  any change to a factory-owned file fails the round even when the checks
  pass (constitution V).
- The Gate writes only `round-<N>/checks.log` and `round-<N>/checks.md`. It
  never writes `job.json` or moves the job; the orchestrator moves it through
  the Ledger, whose `gate -> build` check reads this record's `GATE` and
  `COMMIT` lines.
- A workspace whose `origin/<base>` is stale is still compared correctly,
  because the merge base, not the base's tip, is the starting point.
- Every adapter must now declare `render.permissions_path`, or the Gate
  refuses to run with it.
- US2 extends `factory_owned_paths` and `is_factory_owned` with configured
  patterns and case-insensitive matching; US4 and US5 add `FACTORY_CHECKS`,
  `FACTORY_FAILED_TESTS` and reruns to the same run.
