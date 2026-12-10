# Keep factory/bin/ committable when .gitignore ignores bin/

> Issue #18: Install: keep factory/bin/ committable when .gitignore ignores bin/

## Summary
- Documentation-only fix to `INSTALL.md`, accepted by intake as written.
- Some projects already ignore every `bin/` folder (for example Visual Studio's `[Bb]in/`). In those projects `factory/bin/` is silently left out of the commit.
- The `.gitignore` step gets a check (`git check-ignore factory/bin/job`) and, only when it prints the path, a commented `!/factory/bin/` line.
- Verify item 5 also checks that `factory/bin/job` is not ignored.

## Context
- `INSTALL.md` is the guide an installing agent follows to copy the factory into another project. There is no `AGENTS.md` or `CLAUDE.md` in this repo. `README.md` only links to `INSTALL.md` and needs no change.
- Section 2, "Adapt", has the **`.gitignore`** paragraph (about lines 126-146). It shows a fenced `gitignore` block with six lines (`/factory/jobs/`, `/.worktrees/`, `/factory/limits.json`, `/factory/resume.json`, `/factory/resume.log`, `/factory/resume.off`). The prose after the block explains each path and ends with "so ignore only these six paths, never `.claude/` or `factory/`."
- Section 3, "Verify", item 5 (about lines 166-169) runs `git check-ignore` on the six runtime paths, expects all six to print, and checks with `git status --porcelain --untracked-files=all` that the step 1 files are committable.
- Nothing in either place catches an existing, broader rule such as `bin/` or `[Bb]in/` that already hides `factory/bin/` (`job`, `gate`, `route`, `resume`, `statusline`).
- Git behaviour this relies on: `!/factory/bin/` re-includes the directory because its parent `factory/` is not excluded. After that, `git check-ignore factory/bin/job` prints nothing (exit 1).
- `.gitignore` in this repo holds the same six lines. It does not ignore `bin/` and needs no change.

## Requirements
1. In `INSTALL.md` section 2, in the `.gitignore` paragraph and after the six-line block, tell the installer to run `git check-ignore factory/bin/job` after appending the lines.
2. Say that if the command prints the path, an existing rule in the project (for example `bin/` or Visual Studio's `[Bb]in/`) hides the factory scripts. The fix is to add `!/factory/bin/` below the six factory lines, with a one-line comment saying why. Show the fix as a fenced `gitignore` block, for example:
   ```gitignore
   # keep the factory scripts: an earlier rule ignores bin/
   !/factory/bin/
   ```
3. Make clear that this line is needed only in that case: when the command prints nothing, add nothing.
4. Keep the "ignore only these six paths, never `.claude/` or `factory/`" message. Mention the `!/factory/bin/` negation as its one exception, because it un-ignores rather than ignores.
5. In section 3, "Verify", item 5: keep the existing check that the six runtime paths print and the `git status --porcelain --untracked-files=all` check. Add an explicit check that `git check-ignore factory/bin/job` prints nothing.
6. Keep the wording consistent with the rest of `INSTALL.md`: short sentences, second person, inline code for paths and commands.

## Acceptance criteria
1. The `.gitignore` paragraph in section 2 of `INSTALL.md` tells the installer to run `git check-ignore factory/bin/job` and gives `!/factory/bin/` with a comment line as the fix. Verify with `grep -n "check-ignore factory/bin/job\|!/factory/bin/" INSTALL.md`: there are matches between the `**\`.gitignore\`.**` heading and the `**Labels.**` heading.
2. That paragraph says the negation is needed only when the check prints the path, and names a broad `bin/` rule (for example `[Bb]in/`) as the cause. Check by reading the paragraph.
3. Section 2 still says to ignore only the six paths and never `.claude/` or `factory/`, and it presents the negation as the one exception. Check by reading the paragraph.
4. The six-line `gitignore` block in section 2 is unchanged. Verify with `git diff origin/main -- INSTALL.md`: none of the six lines are removed or changed.
5. In section 3, item 5 still has the six-path `git check-ignore` command and the `git status --porcelain --untracked-files=all` check. It also says that `git check-ignore factory/bin/job` prints nothing. Check by reading item 5.
6. The documented fix works. In a scratch git repo outside the worktree, with a `.gitignore` of `[Bb]in/` followed by the six factory lines and the documented two-line fix, and a file `factory/bin/job`, `git check-ignore factory/bin/job` prints nothing. Without the fix it prints `factory/bin/job`.
7. `INSTALL.md` is the only file the branch changes. Verify with `git diff --name-only origin/main`.

## Out of scope
- Any change to the scripts in `factory/bin/`, `factory/checks.sh`, or any automated check of a project's `.gitignore`.
- Advice for other ignore rules that might hide parts of `.claude/` or `factory/` (intake limited this to `bin/`).
- Changes to this repo's own `.gitignore`, `README.md`, `DESIGN.md`, the skill or the agents.
- New tests: this is prose in a document the installing agent reads, and there is nothing under `tests/` that could exercise it.
- Reorganizing or rewording other parts of `INSTALL.md`.

## Assumptions
- The fix is shown as a fenced `gitignore` block with the comment above the negation line. Reason: this matches how the six lines are shown, and the issue asks for a comment.
- The comment wording is free, as long as it says an earlier rule ignores `bin/`. Reason: intake gave the wording only as an example.
- No README or DESIGN update. Reason: neither describes the `.gitignore` step, and the repo has no AGENTS.md.
