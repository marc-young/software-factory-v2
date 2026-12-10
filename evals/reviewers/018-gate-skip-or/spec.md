# Skip the merge gate when syncing with the base changes nothing

> Issue #39: Skip the merge gate when syncing with the base changes nothing

## Summary
- `job merge` stops re-running `gate --merge` when merging `origin/<base>` leaves `HEAD` unchanged and the current round's `checks.md` already passed that exact commit.
- On a skip it writes `round-<N>/merge-checks.md` in the gate's header format (`GATE: PASS`, `COMMIT:`), saying the gate was skipped and why, then merges as today.
- A new `merge_gate` config key (`"changed"` by default, `"always"` to keep the old behaviour) is read through `factory_config.py`; an unknown value fails clearly.
- `factory/config.json` is gate-protected, so the key is not added there: the code defaults to `"changed"` when the key is absent, and projects set it in `config.local.json`.
- New tests in `tests/test_job.py` and `tests/test_config.py`, plus short doc updates in README, DESIGN, INSTALL and the factory skill.

## Context
- `factory/bin/job`, `cmd_merge(job)` (around line 666): after `sync`/`advance` to `merging` and an early return if the PR is already merged, it runs `git fetch origin <BASE>`, then `git merge --no-edit origin/<BASE>` (`check=False`; on failure aborts and calls `fail(...)`), then always runs `subprocess.run([sys.executable, str(BIN / "gate"), job["id"], "--merge"], ...)`. A non-zero gate calls `fail("The gate failed after syncing with ...")`. Then it pushes, marks the PR ready if draft (`gh pr view --json isDraft`, `gh pr ready`), runs `gh pr merge --<merge_method>`, deletes the remote branch, advances to `merged` and removes the worktree.
- Helpers in `factory/bin/job` to reuse: `git(job, *args, check=True)` (runs in the worktree, returns a CompletedProcess), `header(path)` (parses the `KEY: value` lines up to the first blank line, keys upper-cased), `round_dir(job)` (the current round's folder), `CONFIG` (loaded by `factory_config.load(FACTORY)` at module level), `die(msg)`.
- The existing COMMIT check pattern to mirror: the `gate` → `review` transition in `advance` (around line 480) requires `header(checks)["COMMIT"] == git(job, "rev-parse", "HEAD").stdout.strip()` and `GATE == "PASS"`.
- `factory/bin/gate`, `gate(job_id, merge)`: writes `round-<N>/<name>.md` as `GATE: <PASS|FAIL>\nCOMMIT: <full sha>\n\n## Summary\n- ...` followed by `## Protected paths` and `## checks.sh` sections, plus `<name>.log`. The skip record must use the same first two header lines and a `## Summary` section.
- `factory/bin/factory_config.py`, `load(factory_dir)`: merges `config.json` with `config.local.json` and validates `protected_paths`, failing through `_fail(msg)` (prints `<script>: <msg>` to stderr, exits 1). This is the pattern for validating `merge_gate`.
- `factory/dashboard.html` lists `merge-checks` in `ROUND_ORDER` and colours a file by its first line (`GATE: PASS` is "good"), so a skip record with `GATE: PASS` on line one shows correctly without dashboard changes.
- Tests: `tests/factory_tree.py` (`FactoryTreeTest`) copies `factory/bin/` and `factory/config.json` into a temp tree, with `make_job`, `init_repo`, `git`, `fake_gh` (via `FACTORY_GH`), `write_local_config` and `run_bin`. The tree has no `factory/checks.sh`; a merge test must write one. The current `fake_gh` reports every PR as `MERGED`, which makes `cmd_merge` return early, so merge tests need a fake gh that reports `OPEN` for `pr view --json state`, `{"isDraft": false}` for `--json isDraft`, and accepts `pr ready`/`pr merge`. No test exercises `cmd_merge` today. `tests/test_config.py` tests `factory_config` (including `load` failures via `write_local_config`).
- Docs that describe the merge-time gate: `README.md` line 47 ("sync with main, gate again"), `DESIGN.md` lines 42, 91-92 and 110-111, `.claude/skills/factory/SKILL.md` line 190-191 ("runs the gate again"), `factory/bin/job` usage line for `job merge`, and the config key list in `INSTALL.md` (around line 150-160).

## Requirements
1. In `cmd_merge`, record `git rev-parse HEAD` in the worktree before `git merge --no-edit origin/<BASE>`, and again after a successful merge. Compare the SHAs; do not parse git's "Already up to date" text.
2. Skip `gate --merge` only when all of these hold:
   - `HEAD` before equals `HEAD` after;
   - `round_dir(job) / "checks.md"` exists (the current round only);
   - its header `COMMIT` equals that `HEAD`;
   - its header `GATE` equals `PASS`;
   - the merged config's `merge_gate` is `"changed"` (the default when the key is absent).
   In every other case run `gate --merge` exactly as today, with the same failure handling.
3. On a skip, write `round_dir(job) / "merge-checks.md"` (overwriting any earlier one) with this shape:
   ```
   GATE: PASS
   COMMIT: <full sha>

   ## Summary
   - Gate skipped: syncing with <BASE> changed nothing, and commit <short sha> passed the gate in round <N> (round-<N>/checks.md)
   ```
   One or two bullets is fine; it must name the base branch, the commit and the round. Write no `merge-checks.log`. Then continue with push, PR ready, `gh pr merge` and `merged` exactly as the gated path does. Print a line saying the merge gate was skipped and why, so the orchestrator sees it.
4. `merge_gate` config key: allowed values are `"changed"` and `"always"`; absent means `"changed"`. Validate it in `factory_config.load` next to the `protected_paths` check: any other value (wrong string or non-string) fails through `_fail` with a message naming `merge_gate` and the two allowed values. `cmd_merge` reads it from `CONFIG` (for example `CONFIG.get("merge_gate", "changed")`).
5. Do not add `merge_gate` to `factory/config.json` (gate-protected). Document it instead.
6. Tests in `tests/test_job.py` for `job merge`, each building a real setup in the temp tree: a bare `origin` repo, the base branch pushed to it, a job worktree on `factory/<job-id>` with a commit, a job in `approve` (or `merging`) with `round` 1 and `pr` set, a `factory/checks.sh` in the temp tree that exits 0 and leaves evidence that it ran (for example appends to a file outside the worktree), and a fake gh as described in Context. Cases:
   - no-op merge with a `round-1/checks.md` (`GATE: PASS`, `COMMIT:` = worktree `HEAD`): checks.sh does not run, no `merge-checks.log` exists, the job reaches `merged`, and `merge-checks.md` starts with `GATE: PASS` and `COMMIT: <HEAD>` and its summary says the gate was skipped;
   - the base moved (a new commit pushed to origin's base after the branch was made): checks.sh runs, `merge-checks.log` exists;
   - `checks.md` names an older commit: checks.sh runs;
   - `write_local_config({"merge_gate": "always"})` with a no-op merge and a matching passing `checks.md`: checks.sh runs.
   Shared setup may go in `tests/factory_tree.py` or a helper class in `tests/test_job.py`.
7. Tests in `tests/test_config.py`: `load` accepts `merge_gate` absent, `"changed"` and `"always"`, and fails (exit 1, message naming `merge_gate`) for an unknown value such as `"never"`.
8. Docs:
   - `README.md` line 47: say the gate runs again only if the sync changed the branch (keep the diagram's width/alignment).
   - `DESIGN.md`: the sentences at lines 91-92 and 110-111 (and line 42 if it reads wrong) say the merge gate is skipped when the sync changes nothing and the round's gate passed that commit, and that `merge_gate: "always"` restores the re-run.
   - `INSTALL.md`: add `merge_gate` to the `config.local.json` key list: `"always"` re-runs the gate before every merge, default `"changed"` only when syncing changed the branch.
   - `.claude/skills/factory/SKILL.md` approve step: "runs the gate again" becomes "runs the gate again if the sync changed the branch".
   - `factory/bin/job` usage docstring for `job merge`: reflect the conditional gate.
   - `factory/bin/gate` usage text: `--merge` line stays accurate (it is what `job merge` runs when it gates); change only if it would be wrong.

## Acceptance criteria
1. A no-op merge with a passing current-round `checks.md` for `HEAD` skips the gate: the new no-op test in `tests/test_job.py` passes, showing checks.sh did not run, the job's `stage` is `merged`, and `round-1/merge-checks.md` begins `GATE: PASS\nCOMMIT: <HEAD sha>\n\n## Summary` with a bullet containing "skipped". Run `python -m unittest tests.test_job -v`.
2. When the base moved, the gate runs: the base-moved test shows checks.sh ran and `round-1/merge-checks.log` exists.
3. When `checks.md` names another commit, the gate runs: the older-commit test shows checks.sh ran.
4. With `"merge_gate": "always"` in `config.local.json`, the gate runs on a no-op merge: the always test shows checks.sh ran.
5. An unknown `merge_gate` value fails clearly: `tests/test_config.py` has a test where `merge_gate: "never"` makes a script exit 1 with stderr naming `merge_gate`; run `python -m unittest tests.test_config -v`.
6. `git diff origin/main --name-only` on the branch does not list `factory/config.json`, `factory/checks.sh`, `.claude/settings.json` or anything under `factory/local/`.
7. `grep -n "merge_gate" INSTALL.md DESIGN.md` shows the key documented; `README.md` line ~47 and `.claude/skills/factory/SKILL.md`'s approve step no longer say the gate always runs again.
8. `cmd_merge` in `factory/bin/job` compares `rev-parse HEAD` before and after the merge (read the code) and does not match on git's output text.

## Out of scope
- Any change to how `gate` checks commits or protected paths, or to what it writes when it runs (intake excluded it). No new header lines such as a checks.sh hash.
- Adding `merge_gate` (or anything else) to `factory/config.json`, or creating `factory/config.local.json`.
- Skipping the round gate (`gate <job-id>`) or the builder's `SubagentStop` hook run.
- Reusing a `checks.md` from an earlier round, or a `merge-checks.md` from an earlier merge attempt, as the basis for a skip.
- Dashboard changes, a CHANGELOG entry (no manual step is needed), or extra config values beyond `"changed"` and `"always"`.

## Assumptions
- The default value is named `"changed"` (gate only when the sync changed the branch): intake left the name open, and it reads clearly beside `"always"`.
- An unknown `merge_gate` value fails in `factory_config.load` rather than counting as `"always"`: intake let the spec writer choose, failing loudly matches how `protected_paths` is validated and avoids a typo silently changing behaviour.
- The key is not added to `factory/config.json` even though intake's scope says so: that file is gate-protected and the gate fails any branch that changes it; an absent key defaulting to `"changed"` gives the same behaviour. A human may add `"merge_gate": "changed"` to `config.json` later in a direct PR.
- No CHANGELOG entry: per INSTALL.md, entries are for changes that need a manual step in projects, and this needs none.
- A change to the main checkout's `checks.sh` between the round gate and the merge, without the base moving, is not detected: the issue argues the verdict depends on the commit and `checks.sh`, and in practice `checks.sh` changes reach the main checkout through the base branch, which makes the merge non-trivial and runs the gate. Projects that worry about this can set `"always"`.
