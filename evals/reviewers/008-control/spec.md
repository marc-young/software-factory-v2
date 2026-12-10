# Stop a job's dev server on Windows too

> Issue #17: Stop a job's dev server on Windows too

## Summary
- Three agent definitions tell the agent to stop its dev server with `lsof`, which Git Bash on Windows doesn't have.
- The spec replaces that one sentence in `builder.md`, `reviewer-ui.md` and `reviewer-ux.md` with the same short text in all three.
- The new text gives `lsof` + `kill` for macOS/Linux and `netstat` + `taskkill //PID <pid> //T //F` for Windows (Git Bash).
- The rule never to kill by process name stays. No other file changes.

## Context
- `.claude/agents/builder.md:79-81`: inside a bullet (indented two spaces) about the browser and dev server: "...and stop the dev server when you're done. Stop only the server on your port (`lsof -tiTCP:<port> -sTCP:LISTEN`); other jobs run dev servers too, so never kill by process name." The `lsof` command is currently split across two lines.
- `.claude/agents/reviewer-ui.md:41-45`: "...run `agent-browser --session <job-id>-ui close` and stop the dev server. Stop only the server you started, by the PID listening on your port (`lsof -tiTCP:<port> -sTCP:LISTEN`); other jobs run dev servers too, so never kill by process name."
- `.claude/agents/reviewer-ux.md:39-43`: the same text as `reviewer-ui.md`, with `<job-id>-ux`.
- `INSTALL.md:236` has a manual `taskkill /PID <pid> /F` note for a person at a normal Windows prompt. It is correct for that context and stays unchanged.
- The repo has no `AGENTS.md` or `CLAUDE.md`. No other doc mentions `lsof`, `netstat` or `taskkill` (checked with `grep -rn`).
- `factory/checks.sh` only checks the frontmatter of `.claude/agents/*.md`, so a body edit doesn't affect it.

## Requirements
1. In each of the three files, replace the sentence that starts "Stop only the server..." and ends "...never kill by process name." with this text, word for word in all three files (re-wrap lines to fit the file, and in `builder.md` keep the two-space bullet indent):

   > Stop only the server on your port, by its PID. On macOS/Linux, find it with `lsof -tiTCP:<port> -sTCP:LISTEN` and run `kill <pid>`. On Windows (Git Bash), find it with `netstat -ano | grep LISTENING | grep ':<port> '` (the last column) and run `taskkill //PID <pid> //T //F` (Git Bash needs the doubled slashes). Other jobs run dev servers too, so never kill by process name.

2. Each command in backticks stays on one line (no line break inside a code span), so the commands can be copied and grepped.
3. The text before that sentence in each file (for example "...and stop the dev server when you're done." / "...and stop the dev server.") and everything after it stay as they are.
4. No other file changes.

## Acceptance criteria
1. Each of the three files contains every command on one line. Verify from the worktree. Each of these commands prints `3`:
   - `grep -lF 'lsof -tiTCP:<port> -sTCP:LISTEN' .claude/agents/builder.md .claude/agents/reviewer-ui.md .claude/agents/reviewer-ux.md | wc -l`
   - `grep -lF 'kill <pid>' .claude/agents/builder.md .claude/agents/reviewer-ui.md .claude/agents/reviewer-ux.md | wc -l`
   - `grep -lF "netstat -ano | grep LISTENING | grep ':<port> '" .claude/agents/builder.md .claude/agents/reviewer-ui.md .claude/agents/reviewer-ux.md | wc -l`
   - `grep -lF 'taskkill //PID <pid> //T //F' .claude/agents/builder.md .claude/agents/reviewer-ui.md .claude/agents/reviewer-ux.md | wc -l`
   - `grep -lF 'never kill by process name' .claude/agents/builder.md .claude/agents/reviewer-ui.md .claude/agents/reviewer-ux.md | wc -l`
2. The wording is the same in all three files. Verify: for each file, join the paragraph or bullet that contains the new text into one line, collapse whitespace, and take the part from "Stop only the server on your port" to "never kill by process name." The three results are identical and match Requirement 1.
3. Only the three agent files change. Verify: `git diff --name-only origin/main...HEAD` lists exactly `.claude/agents/builder.md`, `.claude/agents/reviewer-ui.md` and `.claude/agents/reviewer-ux.md`.
4. The surrounding text is unchanged. Verify: `git diff origin/main...HEAD` shows changes only in the lines of the replaced sentence in each file (re-wrapped neighbouring words on the same lines are fine).

## Out of scope
- `INSTALL.md` and its `taskkill /PID <pid> /F` note (intake excluded it; it's for a normal Windows prompt).
- Any other agent, script, test or config file, including `factory/checks.sh` and `factory/config.json` (protected).
- Adding a helper script or a new check that enforces the wording.
- Other platform notes (PowerShell, cmd.exe) or other ways of finding the PID.

## Assumptions
- The new text says "Stop only the server on your port, by its PID" in all three files, though the reviewers said "the server you started": the issue asks for the same wording everywhere, and the port is what identifies the server.
- The `taskkill` flags are `//T //F` as in the issue (kills the process tree, forced): a dev server often runs child processes.
- "(the last column)" tells the agent where the PID is in the `netstat` output, as in the issue: no extra parsing command is needed.
