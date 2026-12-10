# Per-job metrics from an optional factory/metrics.sh, shown on the dashboard

> Issue #43: Let a project report per-job metrics, and show them on the dashboard

## Summary
- Adds one seam: an optional, project-owned `factory/metrics.sh` that `job sync` runs for each job. Its validated JSON goes into `job.json` `metrics`.
- A failing, slow, malformed or over-limit script never fails a transition. It sets `metrics: null` and a one-line `metrics_error`.
- The gate always protects `factory/metrics.sh`, additions too. `factory/bin/update` mirrors that and treats the file as project-owned.
- The dashboard shows metric chips on cards, a totals strip under the limits bar, and a "Metrics" entry in the drawer. It doesn't know what the metrics mean, and every value goes through `esc`.
- Docs (INSTALL, DESIGN, README, the gate docstring and the agents' protected-file lists) and tests in `tests/test_job.py`, `tests/test_config.py` and `tests/test_update.py`.

## Context
- **`factory/bin/job`** is the only writer of `job.json`. `sync(job)` (about line 336) derives fields from the job's files (intake header, gate, reviews, `cost_usd`). It runs in `advance` (`main`, `cmd == "advance"`: `advance(sync(...))`, then `save(sync(job))`), `cmd_merge`, `cmd_feedback`, `cmd_reject`, `cmd_agents`, `cmd_queue` (for jobs whose PR merged), `cmd_summary` (display only, not saved) and `job sync`. `REPO` is the main checkout and `FACTORY = REPO / "factory"`. `job_dir(id)` is the job folder. `run()` raises `Refused` on failure, so the metrics code must not use `run(check=True)`. The module docstring documents `FACTORY_GH` as a test-only environment variable. `cmd_create` writes the initial job dict.
- **`factory/bin/gate`**: `FACTORY_FILES` (line 45) is the always-protected list, and `protected_changes()` fails a branch that adds, modifies or deletes any of them. `run_checks()` starts bash with `shutil.which("bash") or "bash"`, because on Windows a bare `bash` can resolve to WSL's bash in System32. The module docstring describes `FACTORY_FILES`.
- **`factory/bin/update`**: `PROJECT_OWNED` (line 69) lists the paths an update never writes. `GATE_PROTECTED` (line 72) must equal the gate's `FACTORY_FILES`, and `tests/test_update.py::test_protected_list_mirrors_gate` checks this. `ManifestTest.test_checks_sh_not_listed` checks that `factory/manifest.txt` doesn't list `factory/checks.sh`.
- **`factory/dashboard.html`**: `esc` (line 327) escapes HTML. `card(job, rounds)` builds a card: card-top, feature, links, `.rounds` (the `roundRow` chips), `.meta`, hint. The `.chip` CSS class is the gate/review verdict chip (`flex: 1`, dashed border, verdict colours). `render()` builds the board and the footer `#totals`. `<section class="limits" id="limits">` is filled by `renderLimits()`, which skips the DOM write when the HTML is unchanged (`lastLimits`). `render()` does the same with `lastRender`. The drawer is `refreshDrawer()`. Its nav `#d-files` lists files grouped "Job" / "Round N", using `openPath`, `fileRank`/`sortFiles` and a `tone()` dot, and the selected file renders into `#d-doc`. `job.json` files are loaded by `loadJobs()`. Old jobs have no `metrics` key.
- **Tests**: `tests/factory_tree.py::FactoryTreeTest` copies `factory/bin` and `config.json` into `<tmp>/factory`, so the copied `job` has `REPO = <tmp>`. A stub belongs at `self.factory / "metrics.sh"`. `make_job(id, stage=..., round=...)` writes a job. `spec → build` (`advance`, requires `spec.md`, calls `next_round`) is a transition that needs no `gh`. The gate tests live in `tests/test_config.py` (`test_gate_fails_branch_that_adds_factory_files` and `test_gate_protects_factory_local_despite_empty_protected_paths` are the patterns to copy).
- **Docs**: `INSTALL.md` step 2 "Adapt" lists Shipped and Project-owned files (around line 65), has a `**factory/checks.sh**` paragraph (around line 141), and has the always-protected list in the `config.local.json` merge-rule paragraph (around line 175). `DESIGN.md` has the "Scripts decide whether it works" paragraph (around line 91), which names the always-protected files. `README.md` has a `## Dashboard` section (around line 121). `.claude/agents/builder.md` (line 65 on) and `.claude/agents/spec-writer.md` (line 108 on) both list "the factory's own files".

## Requirements

### Running the script (`factory/bin/job`)
1. `sync(job)` runs the metrics step on every call. It is the one place job fields are derived.
2. When `REPO / "factory" / "metrics.sh"` doesn't exist, `sync` sets `job["metrics"] = None` and `job["metrics_error"] = None`, and runs nothing.
3. When it exists, `sync` runs it as an argv list: `[shutil.which("bash") or "bash", "factory/metrics.sh", <job folder>]`. The working directory is `REPO`, and the job folder is the absolute path `job_dir(job["id"]).as_posix()`. There is no `shell=True` and no shell string, and the path is only ever an argv element. Stdout is decoded as UTF-8 with `errors="replace"`.
4. Timeout: 60 seconds. The `FACTORY_METRICS_TIMEOUT` environment variable (seconds) overrides it, for tests only, and it is documented next to `FACTORY_GH` in the module docstring. On timeout the whole process tree is killed (POSIX: start the script in a new session and kill its process group; Windows: `taskkill /F /T /PID <pid>`). `sync` returns promptly even when the script started children that still hold its output.
5. On success, `metrics` is the parsed, validated object and `metrics_error` is `None`, which clears any earlier error.
6. On any failure, `metrics` is `None` and `metrics_error` is a single line (no newline, at most 200 characters) that names the case. The failures are: bash or the script couldn't start, a non-zero exit (with the exit code), no exit within the timeout, stdout that isn't JSON, and output that breaks a rule in requirement 7 (naming the rule, for example `groups[0].metrics has 13 entries (max 12)`). `sync` then carries on. No metrics failure raises, calls `die`, or changes the exit code or stage result of `advance`, `merge`, `feedback`, `reject`, `agents`, `queue`, `summary` or `sync`.
7. Validation. Anything else is refused:
   - The top level is a JSON object with exactly one key, `groups`, a list of at most 5 groups. An empty list is valid.
   - Each group is an object with `name` and `metrics`, and optionally `card` and `breakdown`. It has no other keys.
   - `name`, every `metrics` key and every `breakdown` key is a string of 1 to 40 characters. Group names are unique within the output.
   - `metrics` is an object with at most 12 entries. Each value is a count or a ratio.
   - A count is a non-negative JSON integer. A ratio is a 2-element list `[num, den]` of non-negative integers with `num <= den`. Booleans, floats, NaN and Infinity are refused (Python's `bool` is an `int`, and `json.loads` accepts `NaN`, so check for both).
   - `card`, when present, is a list of distinct strings, each a key of that group's `metrics`.
   - `breakdown`, when present, is an object with at most 20 entries, each value a count.
8. `cmd_create` adds `"metrics": None, "metrics_error": None` to the new job dict.

### Protection
9. `factory/bin/gate`: append `"factory/metrics.sh"` to `FACTORY_FILES`, and name it in the module docstring with the files that are always protected.
10. `factory/bin/update`: append `"factory/metrics.sh"` to `GATE_PROTECTED`, in the same position as in `FACTORY_FILES`, so the mirror test passes. Add `"factory/metrics.sh"` to `PROJECT_OWNED`. A manifest entry naming it is then refused as project-owned, and an update never writes or deletes it.
11. `factory/manifest.txt` doesn't list `factory/metrics.sh`, and this repo has no `factory/metrics.sh`.

### Dashboard (`factory/dashboard.html`)
12. Every string from `job.metrics` or `job.metrics_error` (group names, keys, values, errors) goes through `esc` before it reaches `innerHTML`, attributes included. A job without the `metrics` key, or with `metrics: null`, is treated as having no metrics.
13. **Card chips.** When a job has metrics, the card shows one chip per `card` key of each group, in order, after the `.rounds` block and before `.meta`. A count renders as `<key> <n>` (`cleared 7`) and a ratio as `<key> <num>/<den>` (`genuine 5/6`). The chips use a new class (for example `.mchip` in a `.mchips` wrapping flex row), not `.chip`, so the verdict styles and `flex: 1` don't apply. They use the existing tokens (`--mono`, `--muted`, `--line`) and have no colour thresholds. A group with no `card` adds no chips. With no chips, the wrapper isn't rendered.
14. **Totals strip.** A new element directly under `#limits` (for example `<section class="metrics-totals" id="metrics-totals">`) has one line per group name that appears in at least one job's `metrics`. Groups are ordered by first appearance (jobs in `loadJobs` order, then group order). Each line reads `<name> (<k> jobs)` (`1 job` when k is 1), then the metrics joined by ` · `, in first-appearance order:
    - a count is the sum across jobs, shown as `caught 23`;
    - a ratio sums numerators and denominators separately and shows `genuine 18/21 (86%)`, the percentage rounded to an integer. It is never an average of percentages, and when the summed denominator is 0 there is no percentage;
    - a key that is a count in one job and a ratio in another keeps the kind it first appeared with, and values of the other kind are skipped;
    - when any job in the group has a `breakdown`, the line ends with ` · top: <a>, <b>, <c>`: the up-to-3 keys with the largest summed breakdown counts, ties broken by key name.
    When no job has a group, the strip is hidden entirely (no element content, no padding or border visible). It updates on each poll, and like `renderLimits`, only touches the DOM when its HTML changes. Its styling matches the limits bar (mono, 12px, `--muted`, the same horizontal padding, including the small-screen `@media` rule).
15. **Drawer.** When the open job has `metrics` (with at least one group) or a `metrics_error`, the nav `#d-files` shows a `Metrics` entry in the "Job" group, after the job's files and before the Round groups. Selecting it renders, in `#d-doc`, a "Metrics" heading and, per group, its name, every metric (count as `n`, ratio as `num/den (pct%)`, with no percentage when den is 0) and its full breakdown sorted by count, descending. When `metrics_error` is set, it renders as a note. The entry's tone dot is `stop` when there is a `metrics_error`. The entry is selected and re-rendered on poll the same way files are (keep `openPath`/`openText` working, for example with a sentinel path that can't clash with a file name). Jobs without metrics show no `Metrics` entry.

### Docs
16. `INSTALL.md`:
    - add `factory/metrics.sh` (optional) to the Project-owned list in step 2;
    - add a `**factory/metrics.sh** (optional)` paragraph after the `factory/checks.sh` paragraph. It gives the invocation (`bash factory/metrics.sh <absolute job folder>` from the main checkout), the JSON format with the issue's example, what `card` and `breakdown` do, every limit from requirement 7, the 60-second timeout, that failures set `metrics: null` plus `metrics_error` and never block a transition, that it runs on every `job sync` (and so fills in old jobs the next time they sync), and that the files it reads were written by agents, so it must treat them as data;
    - add `factory/metrics.sh` to the always-protected list in the merge-rule paragraph.
17. `DESIGN.md`: one paragraph on the metrics seam: project-owned and optional, run by `job sync`, stored in `job.json`, never blocks a transition, gate-protected so a branch can't change how it is measured, and rendered by the dashboard without meaning. Add the metrics script to the list of always-protected files in "Scripts decide whether it works".
18. `README.md`: one line in `## Dashboard` saying that a project's optional `factory/metrics.sh` adds metric chips to cards, a totals strip and a Metrics section in the drawer (see INSTALL.md).
19. Add `factory/metrics.sh` to the "factory's own files" lists in `.claude/agents/builder.md` and `.claude/agents/spec-writer.md`.

### Tests
20. In `tests/test_job.py`, a new test class using a stub `<tmp>/factory/metrics.sh`:
    - valid output (the issue's example) is stored in `metrics` exactly, with `metrics_error` null;
    - the stub receives the absolute job folder as `$1` (the stub echoes it into a metric key or a breakdown key, or writes it to a file in the job folder), and its working directory is `<tmp>`;
    - no script gives `metrics: null` and `metrics_error: null`;
    - each failure case (non-zero exit, timeout via `FACTORY_METRICS_TIMEOUT=1` with a stub that sleeps far longer, non-JSON output, and over-limit output) gives `metrics: null` and a non-empty, single-line `metrics_error`. For each one, `job advance <id> build` from stage `spec` (with a `spec.md`) exits 0 and leaves the job in `build`;
    - the timeout case finishes in well under the stub's sleep time;
    - over-limit refusals cover at least: 6 groups, 13 metrics, 21 breakdown entries, a 41-character name, an empty key, a ratio with `num > den`, a negative count, a `card` key missing from `metrics`, and a boolean value;
    - a successful run after a failing one clears `metrics_error`.
21. In `tests/test_config.py`, gate tests after the pattern of `test_gate_fails_branch_that_adds_factory_files`: a branch that adds `factory/metrics.sh` fails with `- A factory/metrics.sh` in `checks.md`, and a branch that modifies an existing one fails with `- M factory/metrics.sh`, even with `protected_paths: []`.
22. In `tests/test_update.py::ManifestTest`, a test that `factory/manifest.txt` doesn't list `factory/metrics.sh`. The existing mirror test must keep passing.

## Acceptance criteria
1. `grep -n '"factory/metrics.sh"' factory/bin/gate factory/bin/update` shows it in `FACTORY_FILES`, `GATE_PROTECTED` and `PROJECT_OWNED`. `python -m unittest tests.test_update` passes, including `test_protected_list_mirrors_gate`.
2. `grep -c metrics.sh factory/manifest.txt` prints `0`, and `ls factory/metrics.sh` fails.
3. `python -m unittest tests.test_job` passes and includes the tests from requirement 20. `python -m unittest tests.test_config` passes and includes the add and modify gate tests from requirement 21.
4. In `factory/bin/job`, the metrics code runs the script through a list argv with no `shell=True` (`grep -n "shell=True" factory/bin/job` finds nothing), and uses `shutil.which("bash")`.
5. Manual check: put a `factory/metrics.sh` in a scratch copy that prints `exit 1`, then run `job sync <id>`. It exits 0, and `job.json` has `"metrics": null` and a one-line `"metrics_error"` that mentions the exit code.
6. Dashboard check. Copy `examples/jobs/` to `factory/jobs/` and add `"metrics"` to two jobs' `job.json`: job A gets the issue's example, and job B the same group with `caught 16, cleared 14, genuine [13, 15]` and `breakdown {"S108": 9, "S3776": 1}`. Run `cd factory && python3 -m http.server` and open `/dashboard.html`. The results:
   - Job A's card shows chips `cleared 7` and `genuine 5/6` below its round rows.
   - Under the limits bar, a strip reads `Habit hooks (2 jobs)  caught 23 · cleared 21 · genuine 18/21 (86%) · runs 3 · top: S108, S3776, S138`.
   - Clicking job A shows a `Metrics` entry in the drawer's Job group. It lists every metric and all breakdown entries.
7. Setting a group name or key to `<img src=x onerror=alert(1)>` in a fixture `job.json` renders as literal text on the card, the strip and the drawer, and no alert fires.
8. With no `metrics` in any `job.json` (the plain `examples/jobs/`), no totals strip is visible, and cards look as before.
9. A fixture job with `"metrics": null, "metrics_error": "metrics.sh exited 1"` shows a `Metrics` entry with a red (`stop`) dot, and opening it shows the error text.
10. `INSTALL.md` contains `factory/metrics.sh` in the Project-owned list, in a paragraph giving the format and every limit (5 groups, 12 metrics, 20 breakdown entries, 1 to 40 characters, `0 <= num <= den`, 60 seconds), and in the always-protected list. `DESIGN.md` has the seam paragraph. `README.md`'s Dashboard section mentions `factory/metrics.sh`. `.claude/agents/builder.md` and `.claude/agents/spec-writer.md` list `factory/metrics.sh` among the factory's own files.

## Out of scope
- Any habit-hooks-specific code, names or defaults in the factory.
- Colour thresholds on chips, charts, sparklines or history over time.
- Backfilling metrics for old jobs (beyond what the next `sync` of a job does on its own), or a command to re-run metrics for all jobs.
- Shipping a `factory/metrics.sh` in this repo or adding it to `factory/manifest.txt` or the INSTALL step-1 copy snippet.
- Editing protected files: `factory/config.json`, `factory/checks.sh`, `.claude/settings.json`, or adding `factory/config.local.json` or `factory/local/*`. `protected_paths` in `config.json` stays as it is, because the gate's `FACTORY_FILES` already covers the new file.
- Showing metrics in `job summary` output or in `/factory run` reports.
- Changing the example jobs under `examples/jobs/`.
- A `CHANGELOG.md` entry: the change needs no manual step in projects.
- Accepting extra top-level or group keys "for the future", float counts, or configuration of the limits or the timeout (beyond the test-only environment variable).

## Assumptions
- **Counts are integers.** Floats are refused. The issue says "a non-negative number", but counts and ratio parts are naturally whole numbers, and integers keep sums exact on the dashboard (no `0.30000000000000004`).
- **Unknown keys are refused** at the top level and in groups. Strict validation keeps the dashboard's input shape fixed, and a project can ask to widen it later.
- **`[0, 0]` is a valid ratio** (`0 <= 0 <= 0` meets the stated limit), and it is shown without a percentage.
- **Group names are unique within a job.** The totals strip is keyed by name, so duplicates would merge silently.
- **The metrics step runs on every `sync()` call**, including `summary` and `agents`, rather than only on `job sync`. `sync()` is the one place derived fields are computed, and a failure costs only a field.
- **`FACTORY_METRICS_TIMEOUT` is a test-only override**, after the `FACTORY_GH` precedent. A 60-second test would be too slow for `checks.sh`.
- **The process tree is killed on timeout.** Otherwise an orphaned child keeps the output pipe open and `sync` hangs, or on Windows it holds the test's temp folder.
- **`metrics_error` is capped at 200 characters**, so the dashboard and `job.json` stay readable. "One-line" in the issue suggests a short message.
- **The drawer's "Metrics section" is a nav entry that renders into the doc pane**, rather than a block in the header. The pane has room for 5 groups x 20 breakdown entries, and the pattern matches how the drawer shows everything else.
- **The agents' protected-file lists (`builder.md`, `spec-writer.md`) get the new path.** They restate the gate's list, and a stale list would lead a builder to edit a file the gate fails on.
- **A key's kind across jobs follows its first appearance** in the totals strip. Mixing count and ratio for one key is a project bug, and skipping the other kind is simpler than flagging it.
