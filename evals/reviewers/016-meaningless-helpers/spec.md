# Changelog of manual steps, and `update --pr`

> Issue #37: Add a changelog of manual steps, and update --pr

## Summary
- Add a root `CHANGELOG.md` (newest first, one `## #<PR>: <title>` entry per change). An entry can have a `### Manual steps` list. It is seeded with the changes since #19 that needed manual steps. It is not shipped.
- `factory/bin/update` reads `CHANGELOG.md` from the base and new upstream commits through git. It collects the manual steps of the entries that are new and prints them. `--check` adds a `## Manual steps` section to the update issue.
- New `update --pr`: after the commit, it pushes `factory-update/<short>` to `origin` and opens a PR through `gh`/`FACTORY_GH`. The PR body is built the same way as the issue body, and the PR opens even when there are conflicts.
- The approver escalates updates that list manual steps. The other agents' update sections, INSTALL.md, README.md and DESIGN.md now describe the changelog and `--pr`.
- New tests in `tests/test_update.py` use only local repos, a local bare `origin` and a stubbed `gh`.

## Context
- `factory/bin/update` is a single Python script.
  - `main()` parses `--ref/--from/--base/--check`, resolves `base` (from `factory/UPSTREAM` or `--base`) and `new` (FETCH_HEAD), then writes the files on `factory-update/<short>`. It prints one status line per file, then `committed on branch ...`, and, when there are manual files, a closing note about the direct PR. It exits 1 on a conflict and 2 through `die()`.
  - `check()` builds the update issue body as a list of lines: an intro, Base/New, `## Upstream commits` (`git log --format=%h %s base..new`), `## Manual files` (from `manual_paths()`) and a footer. It sends the body to `gh issue create --body-file -` on stdin.
  - `gh()` runs `gh`, or `FACTORY_GH` through `sys.executable` when that is set, from an argument list with no shell, and dies on failure. `git()` runs git in the project.
  - `tree(rev)` gives `{path: (mode, blob)}` for a commit, and `blob(sha)` reads blob content. Use these two to read `CHANGELOG.md` at a commit, not the working tree.
- `tests/test_update.py`:
  - The `Repo` helper and `UpdateTest.upstream()/install()/base_and_new()/update()` build local upstream and project repos.
  - `UpdateTest.check()` writes a `FACTORY_GH` stub that records each call's args and stdin to `gh-calls.jsonl`. Follow this pattern for the `--pr` stub, adding a `pr create` branch.
  - `test_statuses` asserts the exact stdout lines. It has no changelog, so it must keep passing unchanged.
- `.claude/agents/approver.md` `## Update issues`: escalates on any `manual` file.
- The update sections in `.claude/agents/intake.md`, `.claude/agents/spec-writer.md` and `.claude/agents/builder.md` (step 5: "Paste the script's full output") mention manual files.
- Docs:
  - `INSTALL.md` has "**Updating.**" and "**Automatic updates.**" paragraphs (around lines 71-104).
  - `README.md` has a `bin/update` line in the file tree (line 109) and a self-update bullet (lines 168-173).
  - `DESIGN.md` has the Update row of the components table (line 28) and the "**The factory files and builds its own update...**" paragraph (lines 121-130).
- `factory/manifest.txt` lists the shipped files. `CHANGELOG.md` must not be added there. `ManifestTest` checks that every listed path exists.
- Here is what the merges since #19 needed by hand (from `git log --merges`):
  - #19 (resume after a usage limit) changed the status line command to add `"refreshInterval": 60`. It removed `/factory/resume.json` and `/factory/resume.log` from `.gitignore` and added `__pycache__/`. It replaced `factory/bin/resume` with `factory/bin/resume-at`, which needs `Bash(factory/bin/resume-at:*)` in `.claude/settings.json`. #22 added that entry, merged just before #19 as part of the same change.
  - #32 moved project tailoring out of shipped files. Edits to shipped agents go to `factory/local/<agent>.md`, and project values in `factory/config.json` go to `factory/config.local.json`.
  - #34 added `Bash(factory/bin/update:*)` to `.claude/settings.json`. The issue calls this "#30", which is the issue number; the PR is #34.
  - #25, #26, #28, #33, #35 and #36 needed nothing in projects.

## Requirements

### CHANGELOG.md
1. Create `CHANGELOG.md` at the repo root, with a short preamble saying what it is and that `factory/bin/update` reads it from upstream. Then entries, newest first. Each entry has:
   - a heading line `## #<PR number>: <title>`;
   - a short description;
   - optionally, a `### Manual steps` subheading followed by `- ` bullets. A bullet may continue on following lines indented by at least two spaces.
2. Seed it with these entries, newest first:
   - `## #34: ...`, with the manual step "add `Bash(factory/bin/update:*)` to `permissions.allow` in `.claude/settings.json`" (a direct PR to the base branch, since the gate protects that file).
   - `## #32: ...`, with manual steps to move edits of shipped `.claude/agents/*.md` into `factory/local/<agent>.md` and project-specific `factory/config.json` values into `factory/config.local.json`, both by a human on the base branch.
   - `## #19: ...`, with these manual steps:
     - point the status line at `factory/bin/statusline` with `"refreshInterval": 60` (show the JSON from INSTALL.md);
     - add `Bash(factory/bin/resume-at:*)` to `.claude/settings.json` (it came in #22);
     - in `.gitignore`, drop `/factory/resume.json` and `/factory/resume.log` and add `__pycache__/`;
     - delete the old `factory/bin/resume`.
3. Do not add `CHANGELOG.md` to `factory/manifest.txt`.

### Collecting manual steps (`factory/bin/update`)
4. Add a function that reads `CHANGELOG.md` at a commit through `tree()`/`blob()`. It returns the entries in file order as `(pr_number, [step, ...])`.
   - A line matching `^## #(\d+)\b` starts an entry. Other `## ` lines and the preamble belong to no entry.
   - Steps are the `- ` bullets under a `### Manual steps` line, up to the next `##`/`###` heading. Continuation lines are joined to their bullet with single spaces, after stripping.
   - A commit with no `CHANGELOG.md` has no entries.
   - Content that isn't valid UTF-8 calls `die()` with `CHANGELOG.md at <short> is not UTF-8`, exit 2. In a normal update this happens before any branch is created or file written. In `--check` it happens before any `gh issue create`.
5. The manual steps between base and new are the steps of the entries whose PR number is in the new changelog and not in the base one, in the new file's order (newest first), each labelled with its PR number.
   - If the base has no changelog, every entry in the new one counts.
   - If the new commit has no changelog, there are none.
6. A normal `update` prints each step as `manual step #<n>: <text>`, one line per step. These lines come after the `committed on branch ...` line and the manual-files note. With no steps, nothing extra is printed, so `test_statuses` stays exact. Manual steps don't change the exit code. When there is at least one step, it also prints one line saying to do these steps by hand.

### Shared report body
7. Move the body building out of `check()` into one helper used by both `--check` and `--pr`. Only the intro line differs. The sections are, in order:
   - `## Upstream commits`;
   - `## Manual files` (unchanged wording);
   - `## Manual steps`: one bullet per step `- #<n>: <text>`, or `None: the changelog lists no manual steps for these changes.`
8. `--check` puts `## Manual steps` after `## Manual files` and before the footer. Everything else in the issue body stays as it is.

### `--pr`
9. Add `--pr`, and document it in `--help` and the module docstring.
   - `--pr` together with `--check` is an argparse usage error (exit 2, no fetch).
   - `--pr` on a detached HEAD dies before creating the branch.
   - Record the current branch (`git branch --show-current`) before checking out `factory-update/<short>`. The PR targets that branch.
10. After the commit, with `--pr`:
    - run `git push origin refs/heads/factory-update/<short>:refs/heads/factory-update/<short>`;
    - then run `gh pr create --base <original branch> --head factory-update/<short> --title "Update factory to <short>" --body-file -`, with the body from requirement 7. Its intro says `factory/bin/update --pr` merged `<ref>` from `<url>`;
    - print the PR URL that `gh` returns.
    - Arguments go as a list, never through a shell, and upstream text goes only on stdin.
    - A push or `gh` failure dies with exit 2. The local commit stays.
11. A conflicted update with `--pr` still pushes and opens the PR. The body has a `## Conflicts` section listing each `conflict` file. The script still exits 1. Without conflicts there is no `## Conflicts` section.
12. Without `--pr`, nothing is pushed and `gh` is not called, as today.

### Agents and docs
13. `.claude/agents/approver.md` `## Update issues`: ESCALATE also when the `update` output in build.md (`manual step` lines) or the issue body (`## Manual steps`, other than the `None:` line) lists any manual step. `## For the human` lists each step with its PR number.
14. These agent files must mention manual steps alongside manual files, a one-line change each:
    - `.claude/agents/builder.md`, update step 5: the output includes the `manual step` lines;
    - `.claude/agents/spec-writer.md`, update section: list the manual steps, and require escalation when any step exists;
    - `.claude/agents/intake.md`, update section: Scope names any manual steps.
15. `INSTALL.md`:
    - In the update paragraphs, describe `--pr`, the `manual step` lines and the issue's `## Manual steps` section.
    - Add a short subsection for software-factory contributors: when a change needs a manual step in projects, add a `CHANGELOG.md` entry headed `## #<PR>: <title>` at the top, with a `### Manual steps` bullet list. Each step says what to do and where, as one action per bullet. Gate-protected files are done in a direct PR to the base branch. The PR number is added once the PR is opened.
16. `README.md`: extend the `bin/update` tree line with `--pr`, and say in the self-update bullet that changelog manual steps also go to a human.
    `DESIGN.md`: add `--pr` and the changelog's manual steps to the Update row, and in the self-update paragraph say that the approver escalates on manual steps too. Both must say `CHANGELOG.md` stays upstream and is read from the fetched commit.

### Tests (`tests/test_update.py`, local repos only)
17. Add tests for:
    - (a) `update` prints the `manual step #<n>:` lines for new entries only, when base and new both have a changelog, newest first, with a multi-line bullet joined;
    - (b) no changelog at the base, so all new entries count;
    - (c) no new entries, or no changelog at the new commit, so no `manual step` lines;
    - (d) `--check` body has `## Manual steps` after `## Manual files`, with the steps or the `None:` line;
    - (e) a non-UTF-8 changelog exits 2 with no new branch;
    - (f) `--pr` with a local bare repo as `origin` and a `FACTORY_GH` stub: the bare repo has `refs/heads/factory-update/<short>` at the update commit, and `gh` got `pr create` with `--base main --head factory-update/<short>` and a stdin body holding the three sections;
    - (g) `--pr` on a conflicted update still opens the PR, with `## Conflicts`, and exits 1;
    - (h) `--pr --check` is a usage error;
    - (i) without `--pr`, the bare `origin` gets no branch.

## Acceptance criteria
1. `CHANGELOG.md` exists at the root with entries `## #34:`, `## #32:` and `## #19:` in that order, each with a `### Manual steps` list as in requirement 2. Check with `grep -n '^## #' CHANGELOG.md`.
2. `grep -n CHANGELOG factory/manifest.txt` prints nothing.
3. `python -m unittest tests.test_update -v` (from the worktree, `PYTHONDONTWRITEBYTECODE=1`) runs and passes new tests for each of items (a) to (i) in requirement 17, and every existing test still passes.
4. In a local setup like the tests, an update whose new changelog adds an entry with steps prints `manual step #<n>: <text>` lines after `committed on branch ...`, and exits 0 when there are no conflicts. Covered by test (a).
5. The `--check` issue body (the stub's stdin) contains `## Manual steps` after `## Manual files`. Covered by test (d).
6. `factory/bin/update --pr` pushes `factory-update/<short>` to `origin` and calls `gh pr create --base <original branch> --head factory-update/<short> --title "Update factory to <short>" --body-file -`. Covered by test (f). `python factory/bin/update --pr --check` exits 2 with a usage message.
7. `python factory/bin/update --help` mentions `--pr`, and the module docstring describes the changelog's manual steps and `--pr`.
8. `.claude/agents/approver.md` `## Update issues` says to ESCALATE on manual steps and to list them in `## For the human`. `builder.md`, `spec-writer.md` and `intake.md` mention manual steps in their update sections.
9. `INSTALL.md` has a section on writing a changelog entry with `### Manual steps`, and describes `--pr`. `README.md` and `DESIGN.md` mention the changelog, the manual steps and `--pr`.
10. `git diff origin/main --name-only` lists no protected file (`.claude/settings.json`, `factory/checks.sh`, `factory/config.json`, `factory/config.local.json`, `factory/local/*`).

## Out of scope
- Shipping `CHANGELOG.md` to projects or adding it to `factory/manifest.txt`.
- Running manual steps automatically, or editing `.claude/settings.json` (or any other gate-protected file) to apply the seeded steps.
- Making the factory's own update job use `--pr`: the builder keeps running plain `factory/bin/update` and never pushes `factory-update/*`.
- A changelog entry for this PR. Its number isn't known while building, and it needs no manual step in projects. Also out: entries for PRs before #19 or with no manual steps.
- Changing exit codes, the existing status lines, the `## Manual files` wording, or the `--check` duplicate-issue logic.
- New flags beyond `--pr` (no `--remote`, no `--draft`, no custom title).

## Assumptions
- **#34 instead of #30.** The update allowlist entry is headed `#34`, the PR that added it. #30 is the issue, and entries are headed with PR numbers.
- **Steps from #19 and #22.** The #19 entry also carries the resume-at allowlist step from #22 and the `.gitignore` and `factory/bin/resume` cleanup. Together they make up what projects needed after #19.
- **#32 is included.** Moving tailoring into `factory/local/` and `factory/config.local.json` is a manual step, which the issue's "others" invites.
- **#33 is left out.** It introduced `factory/UPSTREAM` and `--base`, but a project that can read the changelog through `update` has already handled that step.
- **Exact heading formats.** `## #<n>:` and `### Manual steps` are the parse format, matching intake's example. A fixed format keeps the parser trivial and testable.
- **Non-UTF-8 is fatal.** A non-UTF-8 changelog fails with exit 2 instead of being ignored, so manual steps are never dropped silently on the way to the approver. Any other text is just description, so nothing else fails to parse.
- **Conflicts still open the PR.** A conflicted `--pr` update opens the PR with a `## Conflicts` section. The branch is committed either way, and the PR is where a human resolves it.
- **PR title and push form.** The title is `Update factory to <short>`, the same as the commit, and the push is to `origin` with an explicit refspec and no upstream tracking. That is the smallest form that meets "push the branch".
