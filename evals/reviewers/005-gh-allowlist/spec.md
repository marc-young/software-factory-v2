# Restart the factory once after a usage limit resets

> Issue #11: Resume the factory automatically after a token limit resets

## Summary
- When the status line sees a usage limit at 100% while a job is still in a running stage, it starts one detached timer for the reset time plus 5 minutes.
- When the timer fires it checks again and, if work is still unfinished, runs `claude -p "/factory run"` once in the main checkout and logs the output to a gitignored file.
- The timer goes in a new script, `factory/bin/resume`. A gitignored `factory/resume.json` records the pending timer, and creating a `factory/resume.off` file turns the feature off.
- A new project `.claude/settings.json` pre-approves a fixed allowlist for the unattended run. It never uses `--dangerously-skip-permissions` or `bypassPermissions`.
- The restart happens once only (intake's rescope). INSTALL.md and DESIGN.md are updated, including the two DESIGN statements this change reverses.

## Context
- `factory/bin/statusline` (Python, stdlib only) is the Claude Code status line command. It reads `rate_limits.five_hour` / `rate_limits.seven_day` (`used_percentage`, `resets_at` as epoch seconds) from stdin. When either window is valid it writes `factory/limits.json` atomically (temp file plus `os.replace`) and prints `5h NN% · wk NN%`. It always exits 0 and never writes to stderr. It finds its files relative to its own path (`Path(__file__).resolve().parents[1]` is `factory/`). Claude Code runs it repeatedly in an open interactive window, including after a limit is hit. This makes it the only piece that can arm a timer.
- Job state is in `factory/jobs/<id>/job.json`, field `stage`. `factory/bin/job` defines the stages. The running (slot-holding) stages are everything except `TERMINAL = {merged, rejected}` and `WAITING = {needs-info, needs-human}`, which leaves `intake`, `spec`, `build`, `gate`, `review`, `approve` and `merging`.
- `/factory run` (`.claude/skills/factory/SKILL.md`, "Resuming") already resumes every job from its files, so a fresh run is all that's needed to continue.
- `factory/bin/job` and `factory/bin/gate` re-run themselves in UTF-8 mode on Windows and use `REPO = Path(__file__).resolve().parents[2]`. New scripts follow the same conventions: a `#!/usr/bin/env python3` shebang, stdlib only, and a module docstring with a `Usage:` block.
- `.gitattributes` forces LF for `factory/bin/*`. `factory/checks.sh` compiles every file in `factory/bin/` and runs `python -m unittest discover -s tests`.
- Tests: `tests/factory_tree.py` (`FactoryTreeTest`) copies `factory/bin/` and `config.json` into a temp `<tmp>/factory/`, gives you `self.jobs`, `make_job(id, stage=...)`, `self.env`, and `run_bin(script, *args, input=...)` (runs with `sys.executable`). `tests/test_statusline.py` has the existing status line tests. `test_no_temp_files_left` asserts that `factory/` contains exactly `bin, config.json, jobs, limits.json` after two non-limit runs.
- `.gitignore` currently ignores `/factory/jobs/`, `/.worktrees/` and `/factory/limits.json`.
- No `.claude/settings.json` exists in the repo. `.claude/` holds only `agents/` and `skills/`.
- INSTALL.md: step 1 has the copy list and the `chmod` line. Step 2 has the `.gitignore` lines ("Append these three lines"). Step 3 item 5 runs `git check-ignore`. Step 4 describes the status line setup as optional.
- DESIGN.md: the intro says "four scripts". The Pieces table has the row `Status line | factory/bin/statusline | Display only. … the factory doesn't change scheduling because of limits.` and the Spine row (`factory/bin/job`, `gate`, `route`). Under Decisions, "Issues are the queue; you trigger the run" says "Nothing runs in GitHub Actions or on a schedule". The Guardrails list is near the end.

## Requirements

### Arming (in `factory/bin/statusline`)
1. The status line keeps its current behaviour, output and `limits.json` format. After printing (or in a way that can't change what it prints), it tries to arm a timer. All of the arming is wrapped so that no exception, failure or slow path changes stdout, writes to stderr, or makes it exit non-zero.
2. It arms only when all of these are true:
   - at least one valid window has a raw `used_percentage >= 100`;
   - `factory/resume.off` does not exist;
   - at least one `factory/jobs/*/job.json` has `stage` in `intake, spec, build, gate, review, approve, merging` (unreadable or invalid job files are skipped);
   - no timer is pending (Req 4).
3. The fire time is the latest `resets_at` among the windows at `>= 100%`, plus 5 minutes. If that is in the past, the fire time is now.
4. Only one timer can be pending. The claim is `factory/resume.json`, created exclusively (`O_CREAT | O_EXCL` or equivalent), so concurrent status line runs can't both arm. An existing `resume.json` means a timer is pending, unless its `fires_at` is more than 24 hours in the past or the file can't be parsed. In those cases the file is stale and is replaced.
5. `resume.json` holds `{"fires_at": "<ISO-8601 UTC, Z>", "pid": <int>}`, where `pid` is the timer process. If starting the process fails, the claim file is removed.
6. The timer is started as `[sys.executable, <factory/bin/resume>, <fire epoch seconds>]`, detached so that it outlives the status line and the Claude Code window. On POSIX use `start_new_session=True`. On Windows use creation flags so that no console window appears and the process isn't tied to the parent's console or process group. stdin, stdout and stderr go to `DEVNULL`. The status line does not wait for it.

### Firing (new `factory/bin/resume`)
7. `factory/bin/resume <epoch>` sleeps until the wall-clock time is at or past `<epoch>`. It sleeps in chunks of 60 seconds or less, so a machine that wakes from sleep fires soon after the time has passed. Bad or missing arguments print usage to stderr and exit non-zero. `--help` prints usage and exits 0.
8. When the time comes it checks the conditions again. If `factory/resume.off` exists, or no job is in a running stage (same stage set as Req 2), it logs one line saying why and does nothing else.
9. Otherwise it runs `claude -p "/factory run"` exactly once:
   - `claude` is found with `shutil.which("claude")`. If it isn't found, log that and stop.
   - The working directory is the main checkout (`factory/`'s parent).
   - stdout and stderr are appended to `factory/resume.log`.
   - `CLAUDECODE` is removed from the child's environment.
   - stdin is `DEVNULL`.
   - No `--dangerously-skip-permissions`, no `--permission-mode bypassPermissions`, and no other permission flags.
10. Every log entry in `factory/resume.log` starts with an ISO-8601 UTC timestamp line. Entries are written when the timer starts (fire time), when it skips or starts the run, and when the run ends (exit code).
11. `resume.json` stays in place while the timer waits and while `claude -p` runs, so no second timer arms during the run. The script removes it when it exits for any reason it can handle (`finally`). It deletes it only if the file still names its own pid.
12. It never re-arms itself: one timer means at most one `claude -p` run.

### Permissions
13. Add `.claude/settings.json` with a `permissions.allow` list and nothing else of note. The list contains only:
    - the Bash commands an unattended `/factory run` and its agents need: `git`, `gh issue view`, `gh issue list`, `gh issue comment`, `gh issue edit`, `gh pr view`, `gh pr list`, `gh pr create`, `gh pr comment`, `gh pr ready`, `gh pr merge`, `factory/bin/job`, `factory/bin/gate`, `factory/bin/route`, `factory/checks.sh` (also as `bash factory/checks.sh`), and the read-only `cat`, `head` and `ls` that SKILL.md and the agents use to read files;
    - the tools `Read`, `Grep`, `Glob`, `Edit`, `Write`, `Agent` and `SendMessage`.

    Use Claude Code's documented rule syntax (for example `Bash(git:*)`). The settings must not contain `bypassPermissions`, `defaultMode`, `dangerously`, a bare `Bash` or `Bash(*)`, or any `statusLine` key.

### Gitignore and docs
14. `.gitignore` adds `/factory/resume.json`, `/factory/resume.log` and `/factory/resume.off`.
15. Update INSTALL.md:
    - Step 1: add `factory/bin/resume` and `.claude/settings.json` to the copy list, and add `factory/bin/resume` to `chmod`. If the project already has `.claude/settings.json`, merge the `permissions.allow` entries into it instead of overwriting (this follows the existing clash rule in step 0).
    - Step 2: add the three new `.gitignore` lines, with the count and explanation updated.
    - Step 3 item 5: check the new paths too.
    - Step 4 / a new short "Automatic restart after a limit" section covers:
      - the status line setup is required for automatic restart;
      - what arms the timer and when it fires;
      - it restarts once only;
      - the allowlist, and that a command outside it fails in the unattended run instead of prompting. Projects whose jobs need a dev server or `agent-browser` must add those commands to the allowlist themselves;
      - where the log is (`factory/resume.log`);
      - how to see the pending timer (`factory/resume.json`);
      - how to cancel it: `kill <pid>` on macOS/Linux or `taskkill /PID <pid> /F` on Windows, then delete `factory/resume.json`;
      - how to turn the feature off (create `factory/resume.off`) and back on (delete it);
      - a warning that typing in the old interactive window after the restart can start a second orchestrator on the same jobs.
16. Update DESIGN.md:
    - Change "four scripts" to five.
    - Rewrite the Status line row: it saves limit usage, and it arms a one-off restart when a limit is hit with jobs unfinished.
    - Add `resume` to the Spine row, or add a row for it.
    - Change "Nothing runs … on a schedule" so it says the one exception: the one-off restart after a limit reset, started by the status line on your machine.
    - Remove "the factory doesn't change scheduling because of limits".
    - Add one Guardrails bullet: the unattended run uses only the `.claude/settings.json` allowlist and never skips permissions.

### Tests
17. Add tests in `tests/test_statusline.py` (and/or a new `tests/test_resume.py`) using `FactoryTreeTest`. To keep tests offline, put a fake `claude` first on `PATH` in `self.env`: `claude.cmd` on Windows, an executable `sh` script elsewhere. The fake prints its arguments and working directory. Never launch the real `claude`. A test that arms waits at most about 30 seconds for the timer to finish.

## Acceptance criteria
1. Below 100%, nothing new happens. `python factory/bin/statusline` with the existing `BOTH` fixture (42%/18%) and a job in `build` prints `5h 42% · wk 18%`, exits 0, and leaves `factory/` with exactly `bin, config.json, jobs, limits.json`. Verify with the existing `test_both_windows` and `test_no_temp_files_left` plus a new test that adds a running job.
2. At 100% with a running job, it arms and fires once. With `five_hour.used_percentage` 100 and `resets_at` = now − 300 s, plus one job at stage `build`, the status line prints `5h 100% · wk …` and exits 0 with empty stderr. Within about 30 s:
   - `factory/resume.log` contains the fake claude's output, showing the args `-p` and `/factory run` and a working directory equal to the temp tree's root;
   - `factory/resume.json` no longer exists.

   Verify with a new test.
3. No running job, no arm. The same 100% input with jobs only in `needs-human`, `merged`, `needs-info` or `rejected` (or none) creates neither `resume.json` nor `resume.log`. Verify with a new test.
4. The off switch stops arming. With `factory/resume.off` present, the 100% input with a running job creates no `resume.json`. Verify with a new test.
5. A pending timer blocks a second one. With a fresh `resume.json` already present (`fires_at` in the future), the 100% input with a running job leaves the file's content unchanged and starts no process. A `resume.json` whose `fires_at` is more than 24 h in the past is replaced. Verify with new tests. For the replacement case, use a `resets_at` that makes the new timer fire immediately, so no sleeping process is left behind.
6. The fire-time check is repeated. `factory/bin/resume <now epoch>` run directly, with no running job, appends a skip line to `resume.log`, does not run the fake claude, and exits. Doing the same with `resume.off` present skips too. Verify with new tests.
7. The fire time is the later of the full windows. Both windows at 100%, with the weekly `resets_at` later, gives `resume.json` a `fires_at` equal to the weekly reset plus 5 minutes. Verify with a new test that uses future reset times, reads `resume.json`, then ends the spawned process by its `pid` and cleans up (or an equivalent unit check of the fire-time calculation).
8. Arming failures stay silent. With `factory/resume.json` made a directory (so the claim fails), the 100% input with a running job still prints the normal line, exits 0 and has empty stderr. Verify with a new test.
9. `factory/bin/resume --help` exits 0 and prints `Usage:`. `factory/bin/resume` with no arguments exits non-zero. Verify with a new test.
10. `.claude/settings.json` is valid JSON and has `permissions.allow`, which holds the entries Requirement 13 lists and no others. `grep -E "bypassPermissions|dangerously|defaultMode|\"Bash\"|Bash\(\*\)" .claude/settings.json` matches nothing. Also, `grep -rn "dangerously-skip-permissions" factory/bin` matches nothing.
11. `git check-ignore factory/resume.json factory/resume.log factory/resume.off` prints all three paths.
12. In INSTALL.md:
    - the copy list contains `factory/bin/resume` and `.claude/settings.json`;
    - the `chmod` line contains `factory/bin/resume`;
    - the `.gitignore` block has six lines;
    - a section covers the allowlist, `factory/resume.log`, `factory/resume.json`, cancel (`kill` / `taskkill`), `factory/resume.off`, restart-once, and the two-orchestrator warning.
13. In DESIGN.md:
    - `grep -n "doesn't change scheduling because of limits" DESIGN.md` matches nothing;
    - the "on a schedule" sentence names the one-off restart exception;
    - the Status line row mentions arming the restart;
    - `factory/bin/resume` appears in the Pieces table;
    - the intro says five scripts;
    - Guardrails has the allowlist bullet.

## Out of scope
- Restarting more than once, or a loop that reads the reset time from the headless run's output.
- Stopping or locking the old interactive window, or any lock that prevents two orchestrators. Only the INSTALL.md warning is in scope.
- OS scheduled tasks (cron, launchd, Task Scheduler), services or daemons.
- Any change to `factory/config.json` or `factory/checks.sh` (both protected), including adding `.claude/settings.json` to `protected_paths` or adding a config key for the switch.
- Changes to `factory/bin/job`, `gate`, `route`, `SKILL.md`, the agents, routing, reviews or `factory/dashboard.html`.
- Adding dev-server, `agent-browser`, `npm`, `python` or other project commands to the allowlist.
- Editing the user's `~/.claude/settings.json` or adding a `statusLine` to the project settings.
- Notifications or extra status line output when a timer is armed.

## Assumptions
- **New script `factory/bin/resume` for the timer.** Keeping the sleep-and-run logic out of the status line keeps the status line fast and lets the timer be tested on its own.
- **The switch is a file, `factory/resume.off`, and the feature is on by default.** `config.json` is protected, so a job can't add a key there. A file also works the same for the status line and the detached timer.
- **The margin is 5 minutes.** Intake asked for "a few minutes".
- **A `resume.json` more than 24 h past its `fires_at` is stale.** Without this, a killed timer would block arming forever. Detecting whether a pid is alive is unreliable on Windows (`os.kill` terminates the process there).
- **`CLAUDECODE` is removed from the child's environment.** The timer inherits it from the status line, and it marks a nested session, which a fresh headless run is not.
- **The allowlist adds `cat`, `head` and `ls` to intake's list.** `SKILL.md` tells the orchestrator to read `job.json` with `cat` and first lines with `head -1`, so an unattended run needs them. They are read-only.
- **The allowlist includes `Edit`, `Write`, `Agent` and `SendMessage` without path limits.** These are "the file and agent tools the orchestrator and agents use" from intake's scope. The security reviewer should confirm that this breadth is acceptable. This is a product and security call that the approver may escalate.
