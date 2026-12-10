# Project tailoring in factory/local/ and factory/config.local.json

> Issue #29: Move project tailoring out of the shipped factory files

## Summary
- Each of the eight agents reads `factory/local/<agent>.md` if it exists, and the "tailor this" wording goes away.
- One shared loader in `factory/bin/` merges `factory/config.json` with `factory/config.local.json`. `job`, `gate` and `route` all use it, and new tests cover the merge.
- `factory/config.json` and `factory/checks.sh` are protected paths, so this job can't edit them. Instead the gate always protects the factory's own files, including `factory/config.local.json` and `factory/local/*`.
- INSTALL.md's Adapt step now writes only project-owned files and lists which files are shipped and which belong to the project.

## Context
- **Config loading today.** Each script reads only the shipped file with its own copy of the same line:
  `factory/bin/job:60`, `factory/bin/gate:31` and `factory/bin/route:23` all do `CONFIG = json.loads((FACTORY / "config.json").read_text())`. These scripts have no `.py` extension. Before they read config, each one re-runs itself in UTF-8 mode on Windows (for example `factory/bin/route:17-20`). `statusline` and `resume-at` don't read config.
- **Config users.** `job` uses `labels`, `base_branch`, `concurrency`, `max_rounds`, `merge_method` and `prices_usd_per_mtok`. `gate` uses `base_branch` and `protected_paths`. `route` uses `routing` and `surface_reviewers`.
- **Error messages that name config.json.** `factory/bin/route:42` and `:47` say "isn't in config.json routing / surface_reviewers", and `tests/test_route.py:47` asserts on that text. `factory/bin/job:317` says "no price for model … in factory/config.json prices_usd_per_mtok". The gate's docstring (`factory/bin/gate:11`) says "config.json `protected_paths`".
- **Protected paths.** `factory/bin/gate` `protected_changes()` (lines 48-58) fails the branch when it modifies or deletes a file that matches one of `CONFIG["protected_paths"]`. It uses fnmatch, where `*` also matches `/`. The shipped list in `factory/config.json` is `.claude/settings.json`, `factory/checks.sh` and `factory/config.json`. **This repo protects `factory/config.json` and `factory/checks.sh`, so this job cannot edit either file.**
- **Agents.** There are eight agents in `.claude/agents/`: `intake`, `spec-writer`, `builder`, `reviewer-code`, `reviewer-security`, `reviewer-ui`, `reviewer-ux` and `approver`. Each has a numbered `## Read` or `## Read first` list. The only explicit placeholder is `.claude/agents/approver.md:61` ("Tailor these lists to the project: …"). `builder.md:63-64` and `spec-writer.md:87-88` say the protected paths are "in `factory/config.json`". Every agent except intake works in a worktree, which is a checkout of the base branch and therefore contains a committed `factory/local/`. Intake reads the repo root.
- **Tests.** `tests/factory_tree.py` `FactoryTreeTest` copies `factory/bin/` and `factory/config.json` into a temp `factory/`. It runs scripts with `run_bin` and has `init_repo()`, `git()` and `make_job()`. `factory/checks.sh` runs `python -m unittest discover -s tests -t .` with `PYTHONDONTWRITEBYTECODE=1`. It also compiles every file in `factory/bin/` (`is_file()` only). `tests/test_statusline.py:66` asserts that the temp `factory/` contains exactly `bin`, `config.json`, `jobs` and `limits.json`.
- **Docs.** `INSTALL.md` covers step 1 (Copy list), step 2 (Adapt: `factory/config.json`, **Agents** tailoring), step 3 (Verify item 4) and step 4 (the `concurrency` hint). Three other docs mention config.json and tailoring: `README.md:21` ("tailors the reviewers to your stack") and `:99-100`, `.claude/skills/factory/SKILL.md:25,35,46` and `DESIGN.md:35,75`.

## Requirements
1. **Shared loader.** Add one module, `factory/bin/factory_config.py`, that `job`, `gate` and `route` import. Each script imports it after its UTF-8 re-exec block, and sets `sys.dont_write_bytecode = True` before the import so that no `__pycache__` appears in `factory/bin/`. The module provides:
   - `merge(base, local)`: returns a new dict. When both values for a key are dicts, it merges them recursively. Otherwise the local value (list, scalar or null) replaces the base value. A key that exists only in `local` is added. Neither input is changed.
   - `load(factory_dir)`: reads `factory_dir/config.json`, then `factory_dir/config.local.json` if it exists, and returns the merged dict. A missing local file returns the shipped config unchanged. If either file is invalid JSON, or the local file's top level is not a JSON object, the script stops with a non-zero exit and a one-line stderr message that names the file (for example `factory/config.local.json is not valid JSON: <detail>`). It never prints a traceback.
2. `factory/bin/job`, `factory/bin/gate` and `factory/bin/route` replace their own `json.loads(... "config.json" ...)` line with the loader, and use the merged result for every config value they read. No other script reads config.
3. **The gate always protects the factory's own files.** `gate` fails a branch that modifies or deletes a file matching either the merged `protected_paths` or a fixed built-in list: `.claude/settings.json`, `factory/checks.sh`, `factory/config.json`, `factory/config.local.json` and `factory/local/*`. Because of this, a local `protected_paths` list, which replaces the shipped list whole, can never drop the factory's own entries. Update the gate's docstring to describe this.
4. **Error messages.** Messages that name config values say where the values come from in a way that stays true when a value came from the local file. They name both `factory/config.json` and `factory/config.local.json`. This applies to `route`'s unknown-risk and unknown-surface errors and to `job`'s missing-price error. Update `tests/test_route.py`'s assertion to match.
5. **Agents.** Each of the eight agents in `.claude/agents/` gets one new item in its `## Read` or `## Read first` list. It tells the agent to read `factory/local/<agent-name>.md` if it exists, and says what that file holds for this agent's role. A missing file means no project additions. The path is in the worktree for agents that have one, and in the repo root for intake. Use these roles:
   - `intake`: what the project is for and what belongs in it.
   - `spec-writer`, `builder`, `reviewer-code`: project conventions for this agent's work.
   - `reviewer-security`: the project's hot spots (auth, data access rules, payment and webhook code, where user input meets queries or HTML).
   - `reviewer-ui`: where the design tokens, theme and shared components live.
   - `reviewer-ux`: the kinds of users the app has.
   - `approver`: project additions to the ESCALATE list. They add to the list and never remove anything from it.
6. Remove the "Tailor these lists to the project…" line from `.claude/agents/approver.md`, and any other wording in a shipped agent that tells an installer to edit it. Keep each agent's frontmatter, section structure, first-line formats and one-line replies unchanged.
7. Update `builder.md` and `spec-writer.md`, which say protected paths are "in `factory/config.json`". They now say the paths are the merged `protected_paths` (`factory/config.json` plus `factory/config.local.json`) plus the factory's own files.
8. **Tests.** Add `tests/test_config.py`, and add a helper to `tests/factory_tree.py` that writes `factory/config.local.json` in the temp tree. Don't write the file by default, so that `test_statusline.py:66` still passes. Cover these cases:
   - `merge`: a nested object merged key by key (sibling keys kept), a list replaced whole, a scalar replaced, a key that exists only in the local file, and null replacing a value.
   - `load`: a missing local file returns `config.json` unchanged.
   - End to end: `route` with a local override, for example `{"routing": {"medium": {"code": "opus"}}}`, records `opus` for medium and keeps `low` and `high` as shipped.
   - Invalid JSON in `config.local.json`: `route` exits non-zero and stderr names `config.local.json`, without a traceback.
   - Gate: a branch that modifies `factory/local/<x>.md` gets `GATE: FAIL` and lists that path, even when `config.local.json` sets `"protected_paths": []`. An offline setup is enough: `init_repo`, a ref such as `refs/remotes/origin/main` made with `git update-ref`, and a job whose worktree is the temp repo.
9. **INSTALL.md.**
   - Step 1 adds `factory/bin/factory_config.py` to the Copy list.
   - Step 2 (Adapt) is rewritten so that it only writes project-owned files: `factory/checks.sh`, `factory/local/<agent>.md` and `factory/config.local.json`. That last file holds only the keys the project changes: `base_branch`, `merge_method`, `ports`, extra `protected_paths`, `concurrency`. Step 2 never edits a shipped agent or `factory/config.json`.
   - Step 2 explains the merge rule: objects merge and lists replace. Because lists replace, a local `protected_paths` lists only the project's extra paths, and the gate always protects the factory's own files. The existing advice not to protect tests stays.
   - Step 2 includes a short list of shipped files (overwritten on update: the skill, the agents, `factory/config.json`, `factory/bin/*`, `factory/dashboard.html`) and project-owned files (`factory/checks.sh`, `factory/local/`, `factory/config.local.json`).
   - It says that `.claude/settings.json` stays one file because Claude Code reads only that file, that the project adds its own allowlist entries there, and that it is the one shipped file an update has to merge.
   - Step 3 (Verify) also runs `python3 -m json.tool factory/config.local.json` when that file exists, and checks that no file in `.claude/agents/` differs from the source.
   - Step 4's `concurrency` hint points to `factory/config.local.json`.
10. **Other docs.** Update only the mentions that would now be wrong. `README.md`'s install summary (line 21) and its file tree (add `config.local.json` and `local/`, and `bin/factory_config.py`). `SKILL.md:46`'s file list (add `config.local.json`, `local/`). Where `DESIGN.md` or `SKILL.md` say "config.json" about routing, rounds or protected paths, add "merged with `config.local.json`".

## Acceptance criteria
1. `grep -rni "tailor" .claude/agents` prints nothing.
2. For each of the eight agents, `grep -n "factory/local/<name>.md" .claude/agents/<name>.md` prints exactly one line, inside its `## Read`/`## Read first` list, and the line says the file is optional ("if it exists").
3. `git diff origin/main -- factory/config.json factory/checks.sh` is empty.
4. Each of `job`, `gate` and `route` imports `factory_config`, and `grep -n '"config.json").read_text' factory/bin/*` prints nothing.
5. `tests/test_config.py` exists and covers these cases, each as its own test: nested merge, list replace, scalar replace, local-only key, null replace, missing local file, the route override end to end, invalid local JSON, and the gate with `factory/local/` plus an empty local `protected_paths`. `python -m unittest tests.test_config -v` (from the repo root) lists all of these cases and passes.
6. In a scratch copy (or a test), add `factory/config.local.json` containing `{` and run `python factory/bin/route 001-x`. The command exits non-zero, and its stderr contains `config.local.json` and no `Traceback`.
7. Running the tests or any script leaves no `factory/bin/__pycache__` folder. To check, run `python factory/bin/job summary` in the worktree, then `ls factory/bin`. The listing shows no `__pycache__`.
8. `factory/bin/route`'s unknown-risk message and `factory/bin/job`'s missing-price message both contain `factory/config.local.json`. Check with `grep -n "config.local.json" factory/bin/route factory/bin/job`.
9. In `.claude/agents/builder.md` and `.claude/agents/spec-writer.md`, the protected-paths rule mentions `factory/config.local.json`.
10. INSTALL.md's step 2 contains no instruction to edit `.claude/agents/*` or `factory/config.json`. It names `factory/local/` and `factory/config.local.json`, and has the shipped and project-owned file lists. It explains that lists replace and that the factory's own files are always protected. It says `.claude/settings.json` is the one shipped file an update has to merge. Check by reading the section.
11. INSTALL.md's Copy list includes `factory/bin/factory_config.py`. Step 3 validates `factory/config.local.json` when it exists. Step 4's `concurrency` hint names `factory/config.local.json`.
12. `README.md` and `.claude/skills/factory/SKILL.md` list `config.local.json` and `local/` in their file trees.

## Out of scope
- Editing `factory/config.json` or `factory/checks.sh`, even to add `factory/config.local.json` or `factory/local/*` to the shipped `protected_paths` or to make checks.sh validate the local file. Both files are protected, so the gate would fail the branch. Requirement 3 and the loader's JSON error cover the same ground.
- The update script (#30) and the factory-issue trigger (#31).
- Splitting or merging `.claude/settings.json`, and changing its allowlist. It is protected and stays one file.
- Making `statusline`, `resume-at` or `dashboard.html` read the local config.
- Config schema validation beyond "valid JSON, top-level object", new config keys, or a way to delete a shipped key from the local file.
- Creating a `factory/local/` folder or a `factory/config.local.json` in this repo.
- Rewriting the agents beyond the one read-list item and the wording in requirements 6 and 7.

## Assumptions
- **The gate's built-in list replaces "add the entries to the shipped `protected_paths`".** The shipped `config.json` is protected in this repo, and the built-in list also protects the factory's files against a local list that replaces the shipped one, as intake allowed. A human can still add the entries to `config.json` in a separate change.
- **checks.sh doesn't validate `config.local.json`.** `checks.sh` is protected. Every script already fails clearly on invalid local JSON, and INSTALL's Verify step checks the file.
- **`.claude/settings.json` is in the built-in protected list.** It is in the shipped list today, and a job shouldn't be able to widen its own permissions by dropping it in a local list.
- **The loader is one module, `factory/bin/factory_config.py`, not a copy in each script.** One merge implementation can be tested directly. Scripts find it next to themselves on `sys.path`.
- **Each agent's local file is named after the agent's `name`** (for example `factory/local/reviewer-security.md`). This matches the issue's example and the agent file names.
- **The local file's top level must be a JSON object.** Anything else can't be merged key by key, so it is an error rather than a silent replacement.
