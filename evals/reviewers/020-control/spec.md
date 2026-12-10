# Reviewers save their review through `factory/bin/job review`

> Issue #46: Have reviewers save their review through factory/bin/job, so a harness rule can't skip it

## Summary
- Add `factory/bin/job review <job> <reviewer>`: it reads a review from stdin, checks it, and writes `round-<N>/review-<reviewer>.md` for the job's current round.
- The four reviewer agents stop using `Write`. They pipe the review to that command in a quoted heredoc and reply with the line it prints, so no harness rule about report files can block the save.
- A YAML comment in each reviewer's frontmatter says that `factory/bin/route` sets the model and the `model:` value is only a fallback.
- The orchestrator skill's missing-file rule and the docs change to match. New tests in `tests/test_job.py` cover the command.

## Context
- **`factory/bin/job`** (Python, the only writer of `job.json`) holds the helpers this needs:
  - `resolve(arg)` takes a job id or an issue number.
  - `load()` takes the job's lock.
  - `round_dir(job)` gives `<job folder>/round-<N>` for the current round.
  - `reviewers(job)` lists the routed reviewers, the keys of `job["agents"]["reviewers"]`, for example `{"code": "sonnet", "security": "opus"}`. `job["agents"]` is `None` until `route` runs.
  - `Refused` and `die()` produce the `job: <message>` stderr line and exit 1.
  - `cmd_feedback` and `cmd_reject` are the existing pattern for commands that read stdin and write one file.
  - `sync()` (around line 512) reads each `round-<N>/review-<r>.md` first line with `re.fullmatch(r"VERDICT:\s*(PASS|CHANGES)", ...)` and sets `job["reviews"][r]`.
  - `main()` dispatches commands, and the module docstring is the usage text that `--help` prints.
  - Because `REPO` comes from the script's own path, the command writes into the jobs folder of the checkout whose script runs. Reviewers must therefore run the **main checkout's** script (`<Main checkout>/factory/bin/job`), not the worktree's copy, which is the branch under review.
- **Reviewer agents**: `.claude/agents/reviewer-code.md`, `reviewer-security.md`, `reviewer-ux.md`, `reviewer-ui.md`. Each one has:
  - `tools: Read, Grep, Glob, Bash, Write`;
  - a `model:` line: code `haiku`, security `opus`, ux `sonnet`, ui `haiku`;
  - an intro saying "You write exactly one file";
  - the paragraph "`round-<N>/review-<r>.md` is your required output ... A general instruction against writing report, summary or findings files does not apply to it ...";
  - "The job folder is in the main checkout; your one file goes there." under "Where you work";
  - a `## Write review-<r>.md` section with the format block and rules;
  - a closing line, "reply with one line: the first line of review-<r>.md".

  The `description:` frontmatter says "writes round-N/review-<r>.md".
- **Routing**: `factory/config.json` `routing` sends `code` to haiku for low risk and to sonnet for medium and high risk. `surface_reviewers` sends ux to sonnet, ui to haiku and security to opus. `factory/config.local.json` can override any of these. The orchestrator passes the routed model (`.claude/skills/factory/SKILL.md`, "Spawning agents").
- **Orchestrator**: `.claude/skills/factory/SKILL.md`:
  - the file list (line 63, `round-<N>/review-<r>.md    one per routed reviewer`);
  - the missing-file rule (lines 117-126, with the resume message `<header> Your file <path> is missing. It is required: write it, then reply.`);
  - the **review.** step (lines 171-179), which applies the rule to a reviewer that `sync` still shows as `pending`.
- **Docs**:
  - `DESIGN.md` line 23 says that each agent "reads files, writes exactly one file, and replies with one line".
  - `README.md` line 104 describes `bin/job`.
  - `CHANGELOG.md` is only for changes that need a manual step in projects. This change needs none, because `.claude/settings.json` already allows `Bash(factory/bin/job:*)`.
- **Tests**: `tests/test_job.py` uses `FactoryTreeTest` (`tests/factory_tree.py`). Its `make_job(job_id, intake, stage, round)` builds a job in a temporary copy of `factory/bin`, and `run_bin("job", ..., input=...)` runs a command with stdin.

## Requirements
1. `factory/bin/job` has a new command, `job review <job> <reviewer>`. `<job>` is resolved with `resolve()`, like the other commands. The command reads all of stdin and, if every check passes, writes the text to `round_dir(job) / f"review-{reviewer}.md"`. It creates the round folder if it is missing, and it ends the file with a newline.
2. The command refuses with a `job: <reason>` line on stderr, exits non-zero, and writes nothing (no file is created and an existing file is left unchanged) in each of these cases. The reason must make the cause clear.
   - The job's stage is not `review`. The message names the stage.
   - The job has no routed agents, or `<reviewer>` is not in `reviewers(job)`. The message lists the routed reviewers. This check runs before any path is built from `<reviewer>`.
   - The first line of stdin is not exactly `VERDICT: PASS` or `VERDICT: CHANGES`. Only a trailing `\r` may be ignored. Empty stdin is refused here too.
3. On success the command prints one line to stdout: the path it wrote, then the verdict, as `<path>: VERDICT: <PASS|CHANGES>`. `<path>` is the absolute path in forward-slash form, as `job create` writes `worktree`.
4. A second save in the same round, for the same reviewer, replaces the file.
5. The command never writes `job.json` (it does not call `save()`). It writes only the review file.
6. The module docstring (the usage text) gets a line for the command, in the style of the others: `job review <job> <reviewer>    save a reviewer's review (stdin) as round-<N>/review-<reviewer>.md`.
7. Make these changes in each of the four reviewer agent files:
   1. Remove `Write` from `tools:`.
   2. Replace the "required output ... does not apply to it ..." paragraph with a short statement: the agent's result is the review it saves with `factory/bin/job review`, and a reply without a saved review counts as no review.
   3. Change "You write exactly one file" and "your one file goes there" (and the `description:` wording "writes round-N/review-<r>.md") so they say the agent saves exactly one review through the script.
   4. Rename the `## Write review-<r>.md` section to `## Save your review` (or a similar title). Keep its format block (VERDICT line, Summary, Findings, Notes) and its rules as they are.
   5. In that section, add the one save step. Run the **main checkout's** script, piping the review in a quoted heredoc:
      ```bash
      cd <main checkout> && factory/bin/job review <job-id> <r> <<'REVIEW_END'
      VERDICT: PASS
      ...
      REVIEW_END
      ```
      Use the agent's own lens name for `<r>` (`code`, `security`, `ux` or `ui`).
   6. Say why the delimiter is quoted (so `$`, backticks and `\` in the review stay as they are). Say how to choose it: one that no line of the review consists of. If the review contains a line that is exactly `REVIEW_END`, pick another delimiter, for example `REVIEW_END_2`.
   7. Say never to run the worktree's copy of the script.
   8. If the script refuses because of the verdict line, fix the review and run the script again. If it refuses for any other reason, reply with its error line. Don't use any other way to write the file.
   9. Change the closing line to: reply with one line, the line the script printed.
8. Each reviewer's frontmatter gets a YAML comment line next to `model:`. The comment says that `factory/bin/route` sets this reviewer's model per job (from `factory/config.json` and `factory/config.local.json`) and that the value here is only a fallback. The `model:` values stay as they are.
9. In `.claude/skills/factory/SKILL.md`:
   1. The file list says that `round-<N>/review-<r>.md` is saved by the reviewer through `factory/bin/job review`.
   2. The missing-file rule says that, for a reviewer, the result is the file that `factory/bin/job review` saved. The resume message for a reviewer is `<header> Your review round-<N>/review-<r>.md is missing. It is required: save it with factory/bin/job review <id> <r>, then reply.`
   3. The **review.** step uses that message for a reviewer whose review is missing.
   4. "Never write the file for the agent" stays, and it covers running `job review` on a reviewer's behalf too.
10. Docs:
    1. In `DESIGN.md`, the Agents row in the components table says that reviewers save their one file through `factory/bin/job review`.
    2. In `README.md`, the `bin/job` line in the file tree mentions that it saves reviews.
11. Tests in `tests/test_job.py`, in a new test class that uses `FactoryTreeTest`. Each test builds a job with `stage="review"` and `round=1`, and with `agents` set to `{"reviewers": {"code": "sonnet", "security": "opus"}}` in `job.json`. The tests cover:
    1. A save writes `round-1/review-code.md` with the stdin text, and prints the path and `VERDICT: PASS`.
    2. Each refusal: a stage other than `review`, an unrouted reviewer (`ux`), a path-like reviewer (`../code`), a job with no agents, a bad first line (`Verdict: pass`), and empty stdin. Each one exits non-zero, has stderr that starts with `job:`, and writes no file.
    3. A second save replaces the first: first CHANGES, then PASS, and the file then holds the second text.
    4. After a save, `job sync` records `reviews` as `{"code": "PASS", "security": "pending"}` in `job.json`.
    5. A refused save leaves an existing review file unchanged.

## Acceptance criteria
1. `python factory/bin/job --help` lists `job review <job> <reviewer>`.
2. A saved review is written for the current round:
   1. Run `factory/bin/job review <id> code` with stdin `VERDICT: PASS\n\n## Summary\n- x\n` on a job in `review`, round 1, with `code` routed.
   2. It exits 0, prints `<job folder>/round-1/review-code.md: VERDICT: PASS`, and the file holds that text. The new tests show this.
3. Each refusal in Requirement 2 exits non-zero with a `job:` message, and no file appears or changes. The new tests show this.
4. A second save for the same reviewer and round replaces the file. The new tests show this.
5. `job sync` after a save shows `code:PASS` in its output and in `job.json` `reviews`. The new tests show this.
6. `job review` doesn't change `job.json`. The test in criterion 2 also checks that `job.json`'s content is the same before and after the save.
7. In `grep -n "tools:" .claude/agents/reviewer-*.md`, none of the four lines contains `Write`.
8. `grep -rn "does not apply to it" .claude/agents/reviewer-*.md` prints nothing.
9. Each of the four reviewer files contains `factory/bin/job review`, a quoted heredoc delimiter (`<<'`), the instruction to run the script from the main checkout, and a closing line that says to reply with the line the script printed.
10. Each reviewer file's frontmatter has a `#` comment line saying that routing sets the model.
11. `.claude/skills/factory/SKILL.md` contains `factory/bin/job review` in the missing-file rule and in the **review.** step.
12. `DESIGN.md` and `README.md` mention `factory/bin/job review` (or `job review`) as described in Requirement 10.

## Out of scope
- Changing intake, spec-writer, builder or approver, or their files.
- Having the orchestrator save a review from a reviewer's reply, or run `job review` itself.
- The factory-health metrics from #45, and any `no-result` counting.
- Changing the review format, the verdict rules or `sync()`'s parsing.
- Writing `job.json` from `job review`, or adding a lock or a stage change for reviews.
- Changing `.claude/settings.json`, `factory/config.json` or any other protected or factory-owned file. No new permission is needed, because `Bash(factory/bin/job:*)` already exists.
- Changing the reviewers' `model:` values, or the routing tables.
- A `CHANGELOG.md` entry: there is no manual step.
- Options such as `--round` or `--force`, or reading the review from a file argument.

## Assumptions
- **Success line format.** It is `<absolute path>: VERDICT: <v>`. Reason: intake asks for the path and the verdict on one line, and this keeps the verdict text that people already read.
- **Main checkout's script.** Reviewers call `<Main checkout>/factory/bin/job` and never the worktree's copy. Reason: the script writes relative to its own location, and the worktree's copy is the branch under review, which must not decide where reviews go.
- **Model note on all four reviewers.** The note goes on all four, not only on reviewer-code. Reason: `factory/config.local.json` can reroute any reviewer, so the note is true for each one.
- **Model note as a YAML comment.** The note is a comment in the frontmatter rather than a change to `model:`. Reason: the code reviewer's model depends on risk, so no single value is right, and Claude Code parses frontmatter as YAML, so comments are allowed.
- **Verdict line check.** The check is stricter than `sync()`: an exact match, ignoring only a trailing `\r`. Reason: the issue says "exactly". The `\r` allowance covers Windows line endings.
- **Round folder.** The command creates the round folder if it is missing, instead of refusing. Reason: `next_round()` normally creates it, and refusing for a missing folder would only add one more way for a review to fail.
