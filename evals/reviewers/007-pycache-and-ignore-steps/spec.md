# Resume after a usage limit from the orchestrator's own session

> Issue #16: Resume after a usage limit from inside the orchestrator's session

## Summary
- Replaces the detached `factory/bin/resume` timer (armed by the status line, which runs `claude -p`) with a one-shot `CronCreate` booking that the orchestrator keeps in its own session.
- Adds `factory/bin/resume-at`. It reads `factory/limits.json` and prints the cron time to resume at, with unit tests for every case.
- Removes the arming code from `factory/bin/statusline`, deletes `factory/bin/resume` and its tests, and drops `resume.json`/`resume.log` from `.gitignore` and INSTALL.
- Updates the skill, INSTALL.md, DESIGN.md and README.md. Adds `"refreshInterval": 60` to the status line snippet.
- The spec can't change `.claude/settings.json` because it's protected. So the allowlist can't get `factory/bin/resume-at` in this PR (see Assumptions).

## Context
- **Today's mechanism.** `factory/bin/statusline` reads the session JSON on stdin. It saves `factory/limits.json` and prints `5h N% · wk N%`. Then `arm()` runs, using `fire_time`, `job_running`, `claim_is_stale`, `write_claim` and the constants `CLAIM`, `RUNNING`, `MARGIN` and `STALE`. When a window is at 100% and a job is in a running stage, `arm()` writes the claim `factory/resume.json` and starts `factory/bin/resume` detached. That script sleeps until the reset, then runs `claude -p "/factory run"` and logs to `factory/resume.log`. `factory/resume.off` turns it off. The module docstring describes the arming and gives the `statusLine` example.
- **`factory/limits.json` format** (written by `statusline`'s `save()`): `{"five_hour": {"used_percentage": <float>, "resets_at": "YYYY-MM-DDTHH:MM:SSZ"} | null, "seven_day": {...} | null, "updated_at": "..."}`.
- **Windows UTF-8 re-exec pattern.** See `factory/bin/job` lines 31-35. If `os.name == "nt"` and not `sys.flags.utf8_mode`, it sets `PYTHONUTF8=1` and re-runs itself with `subprocess.run([sys.executable, *sys.argv])`.
- **Scripts find their files relative to their own path** (`FACTORY = Path(__file__).resolve().parents[1]`). `tests/factory_tree.py` (`FactoryTreeTest`) relies on this. It copies `factory/bin` and `config.json` into a temp dir, and `run_bin(script, *args, input=)` runs a script there with `self.env`.
- **Tests.** `tests/test_statusline.py` covers the status line output and the snapshot. It has no arming tests. `tests/test_resume.py` covers arming and `factory/bin/resume`, and must be deleted. The tests run under `python -m unittest discover -s tests -t .` (from `factory/checks.sh`).
- **Skill.** `.claude/skills/factory/SKILL.md` contains:
  - the "Files" list of `factory/bin/*`;
  - "Spawning agents";
  - "Advancing a job", whose intro says to report one line per transition;
  - "/factory run" steps 1 to 4;
  - **Resuming**, which says how to re-run a job's current stage.
- **Docs that mention the old design.**
  - `INSTALL.md`:
    - the file list (line 45) and the `chmod` line (55);
    - the `.gitignore` block (lines 129-135) and the paragraph after it, which says "six lines", "three `factory/resume.*` files" and "these six paths";
    - verify step 5 (line 166), which says "all six paths";
    - the hand-over bullet that calls the status line "required for the automatic restart", and its `statusLine` snippet (line 195);
    - the section "### Automatic restart after a limit" (lines 203-240).
  - `DESIGN.md`:
    - the "Status line" and "Restart timer" rows of the Pieces table (lines 26-27);
    - the "Issues are the queue" decision (lines 51-57), which calls the restart something "the status line starts";
    - the last Guardrails bullet (lines 142-143).
  - `README.md`: the `factory/` file list (around line 104).
  - `.gitignore`: lines 4-6.
- `factory/dashboard.html` reads only `limits.json` and doesn't refer to the removed files.
- `protected_paths`: `.claude/settings.json`, `factory/checks.sh` and `factory/config.json`.

## Requirements
1. **New `factory/bin/resume-at`** (Python 3, standard library only, `#!/usr/bin/env python3`, with a module docstring that gives usage and behaviour). Model it on the reference script quoted in the issue, with these differences:
   - It uses the Windows UTF-8 re-exec from `factory/bin/job`.
   - It reads `FACTORY / "limits.json"`, where `FACTORY = Path(__file__).resolve().parents[1]`. There is no `FACTORY_RATE_LIMITS` or `~/.claude` path.
   - It reads the windows from the top-level keys `seven_day` and `five_hour`. A window is usable only if it is an object with a numeric (not bool) `used_percentage` and a `resets_at` string that parses as `%Y-%m-%dT%H:%M:%SZ` in UTC.
   - "Now" is `time.time()`, unless the environment variable `FACTORY_NOW` is set to a number of epoch seconds. Then it uses that value. This is for tests.
   - With any argument it prints `usage: resume-at` to stderr and exits 1.
2. `resume-at` chooses the resume time like this, in order:
   - a. The 7-day window is usable, its `used_percentage >= 95`, and its reset is after now: use the 7-day reset + 180 s. The reason is `7-day window at <pct>%; its reset`.
   - b. Otherwise, the 5-hour window is usable and its reset is after now: use the 5-hour reset + 180 s. The reason is `5-hour window at <pct>%; its reset`.
   - c. Otherwise, the file is missing, unreadable, not valid JSON or not a JSON object, or it has no usable window: use now + 5 h. The reason is `no usable rate-limit snapshot in factory/limits.json; 5 hours from now`.
   - d. Otherwise (there are usable windows, but every applicable reset is already past): use now + 5 h. The reason is `the snapshot's resets have passed; 5 hours from now`.
   - `<pct>` is formatted `{:.0f}`.
3. It prints exactly one line, `<M> <H> <D> <Mon> *\t<YYYY-MM-DD HH:MM>\t<reason>`, and exits 0. Both times are the chosen time in local time (`datetime.fromtimestamp`). The cron fields have no zero padding.
4. **New `tests/test_resume_at.py`** (a `FactoryTreeTest` subclass). Each test writes `self.factory / "limits.json"` (or not), sets `FACTORY_NOW` in `self.env`, runs `run_bin("resume-at")`, and asserts the exact stdout. Compute the expected cron and local time in the test with `datetime.fromtimestamp`. There is at least one test for each of these:
   - weekly at 95% or more with a future reset (it beats a future 5-hour reset);
   - weekly exactly at 95%;
   - weekly under 95% (the 5-hour reset is used);
   - only the 5-hour window present (`seven_day: null`);
   - weekly at 95% or more but its reset is past (falls to the 5-hour reset);
   - missing file;
   - invalid JSON;
   - a valid file with both windows null or malformed;
   - both resets in the past;
   - any argument (usage on stderr, exit 1, empty stdout).
5. **Skill** (`.claude/skills/factory/SKILL.md`):
   - a. Add `<repo>/factory/bin/resume-at` to the Files list, with a one-line description.
   - b. Add a short subsection under **/factory run** (for example **Restart after a limit**) that says:
     - When `/factory run` starts, and each time a job is advanced, run `factory/bin/resume-at` (unless `factory/resume.off` exists). Then keep exactly one scheduled task: prompt `/factory run`, `recurring: false`, at the printed cron. Check `CronList`: if a `/factory run` task is already booked at that cron, leave it. Otherwise `CronDelete` any `/factory run` task and `CronCreate` the new one.
     - When nothing is queued or running (step 4), `CronDelete` it.
     - When `factory/resume.off` exists, book nothing, and delete any existing booking.
     - When the task fires while jobs are running normally, it is an ordinary `/factory run`. Start only what isn't already running, then book again.
     - The booking lives only in this session. If the session is closed, nothing restarts.
   - c. Say this in the skill (in **Spawning agents** or **Resuming**): an agent that ended with a usage-limit error instead of its one-line reply has not failed. Don't `advance` it. Run its job's current step again, as under **Resuming**.
6. **`factory/bin/statusline`**:
   - Remove `arm`, `fire_time`, `job_running`, `claim_is_stale` and `write_claim`, the constants `CLAIM`, `RUNNING`, `MARGIN` and `STALE`, the `arm(limits)` call in `main`, and any imports that are no longer used.
   - Remove the docstring paragraph about arming. Add `"refreshInterval": 60` to the docstring's `statusLine` example.
   - The output and the `limits.json` content stay exactly as they are now (the existing `tests/test_statusline.py` passes unchanged, apart from fixes if a test referred to removed code).
7. Delete `factory/bin/resume` and `tests/test_resume.py`.
8. **`.gitignore`**: remove `/factory/resume.json` and `/factory/resume.log`. Keep `/factory/resume.off`.
9. **`INSTALL.md`**:
   - The file list: replace `factory/bin/resume` with `factory/bin/resume-at`. Do the same in the `chmod` line.
   - The `.gitignore` block and its paragraph: there are now 4 lines. `factory/resume.off` is the off switch for the restart.
   - Verify step 5: `git check-ignore factory/jobs/x .worktrees/x factory/limits.json factory/resume.off`, "prints all four paths".
   - The `statusLine` snippet gets `"refreshInterval": 60`. Say that this keeps `limits.json` fresh while the orchestrator waits on subagents.
   - The hand-over bullet no longer calls the status line "required" for the restart. It makes the restart time accurate, and without it the restart falls back to 5 hours.
   - Rewrite "### Automatic restart after a limit" for the new design, covering:
     - the orchestrator keeps one one-shot `/factory run` task booked, 3 minutes after the reset it must wait for (the weekly reset when that window is at 95% or more, otherwise the 5-hour reset, otherwise 5 hours from now). It refreshes the booking at each step and cancels it when the queue is empty;
     - it fires in the same session, with the same permissions, so there is no second orchestrator and no wait cap;
     - it works only while that session stays open. Closing the terminal means nothing restarts;
     - agents stopped by a limit are re-run, not failed;
     - `factory/resume.off` turns it off;
     - `.claude/settings.json` is kept so that a resumed run nobody is watching doesn't stall on permission prompts. Describe it as that, not as a headless run's allowlist. Keep the list of what it allows and the bullet "The allowlist applies to every session ... not a sandbox";
     - remove the Log, Pending timer, Cancel it (pid) and Warning (old window) bullets.
10. **`DESIGN.md`**:
    - Pieces table: the Status line row only saves limit usage (for the dashboard and `resume-at`). Replace the Restart timer row with `factory/bin/resume-at` ("Reads `limits.json` and prints when to resume. The orchestrator books a one-shot `/factory run` in its own session at that time.").
    - Rewrite the exception sentence in "Issues are the queue" to describe the in-session booking.
    - Rewrite the last Guardrails bullet: the restart after a limit happens in the orchestrator's own session, with its permissions. There is no second, headless session.
11. **`README.md`**: add `bin/resume-at` to the `factory/` file list, with a short description.

## Acceptance criteria
1. Running `FACTORY_NOW=<t> python factory/bin/resume-at` with a `factory/limits.json` where `seven_day` is at 97% and resets in the future prints the 7-day reset + 3 minutes as `M H D Mon *`, a tab, the same time as `YYYY-MM-DD HH:MM`, a tab, and `7-day window at 97%; its reset`. Verify with `tests/test_resume_at.py`.
2. With weekly under 95% and a future 5-hour reset, the output uses the 5-hour reset + 3 min and the reason `5-hour window at <pct>%; its reset`. Verify with the test.
3. With weekly at 95% or more but a past reset, and a future 5-hour reset, the output uses the 5-hour reset. Verify with the test.
4. With the file missing, invalid JSON, or no usable window, the output is now + 5 h, with the reason `no usable rate-limit snapshot in factory/limits.json; 5 hours from now`. Verify with the tests.
5. With every reset in the past, the output is now + 5 h, with the reason `the snapshot's resets have passed; 5 hours from now`. Verify with the test.
6. `python factory/bin/resume-at x` exits 1, prints `usage: resume-at` to stderr and prints nothing to stdout. Verify with the test.
7. `factory/bin/resume-at` imports only standard-library modules and contains the `PYTHONUTF8` re-exec block. Verify by reading the file.
8. `git grep -nE "bin/resume([^-]|$)|resume\.json|resume\.log"` prints nothing. `factory/bin/resume` and `tests/test_resume.py` don't exist.
9. `git grep -nE "arm\(|CLAIM|job_running|subprocess" factory/bin/statusline` prints nothing. `tests/test_statusline.py` passes with the same expected outputs as before.
10. `.gitignore` contains `/factory/resume.off` and not `resume.json` or `resume.log`.
11. `INSTALL.md`'s `statusLine` snippet contains `"refreshInterval": 60`, and its step 5 `check-ignore` line lists exactly four paths.
12. `INSTALL.md`'s "Automatic restart after a limit" section mentions `CronCreate` (or "scheduled task"), says that closing the session means nothing restarts, and names `factory/resume.off`. It doesn't contain `claude -p`, `kill`, `taskkill` or the warning about the old window.
13. `SKILL.md` names `factory/bin/resume-at`, `CronList`, `CronCreate` and `CronDelete`, `recurring: false` and `factory/resume.off`. It also has the rule that an agent ending in a usage-limit error is re-run, not advanced.
14. `DESIGN.md` has no `Restart timer` row and doesn't contain `claude -p`. Its Pieces table has a `factory/bin/resume-at` row. `README.md` lists `bin/resume-at`.
15. No file under `protected_paths` is changed: `git diff --name-only origin/main...HEAD` lists none of them.

## Out of scope
- Any change to `.claude/settings.json`, `factory/checks.sh` or `factory/config.json` (they're protected), including adding `Bash(factory/bin/resume-at:*)` to the allowlist.
- Restarting after the session is closed (no OS scheduler, no detached process, no `claude -p`).
- Changes to `factory/bin/job`, `gate`, `route` or `factory/dashboard.html`.
- Changing what the status line prints or the `limits.json` format.
- Recurring cron jobs, configurable margins or thresholds, or `resume-at` options other than the `FACTORY_NOW` test hook.
- Removing the `factory/resume.off` switch.

## Assumptions
- **`FACTORY_NOW` is the test hook for "now".** Intake left the mechanism to the spec, and an env var keeps the CLI argument-free, as the issue specifies.
- **Missing, invalid and empty-snapshot cases share one reason**, and "resets passed" has its own reason. This matches the reference script's two fallback messages.
- **A weekly window at 95% or more with a past reset falls through to the 5-hour rule.** That reset has already happened, so waiting for it is pointless, and this matches the reference script.
- **"Nothing queued or running" means `factory/bin/job queue` has no `new`, `resume` or `hold` line and no job is running in this session.** Only `wait` or `skip` lines remain then, and nothing would resume.
- **With `factory/resume.off` present, the skill also deletes any existing booking.** That makes it a real off switch mid-session.
- **`factory/bin/resume-at` can't be added to `.claude/settings.json` in this PR because the file is protected.** So in a resumed run nobody is watching, the first `resume-at` call may prompt. A human should add `Bash(factory/bin/resume-at:*)` after merge. The approver should flag this.
