# Browser tool: retry a refused open, accept return in eval

> Issue #243: Browser tool: wait for the dev server on open, and accept a top-level return in eval

## Summary
- `open` repeats the backend's `open` call for up to 10 seconds while the dev server refuses the connection.
- `eval` runs the expression again as a function body when the block form fails with `Illegal return statement`.
- Every other backend failure still exits 1 at once, with the same one-line error.
- Tests use the fake runner and a substituted clock and sleep; spec 014 US5, the module docstring and `AGENTS.md` are updated.

## Context
- `factory/bin/factory_browse.py` is the browser tool. `Browser.call` runs one backend call through `self.runner`, which returns `(code, stdout, stderr)`, and on a non-zero code raises `BrowseError("agent-browser <command> failed: <detail>")`, where `<detail>` is the first non-empty of stderr, stdout or `exit <n>`. `main` prints it as one line and exits 1.
- `browse` handles `open` as `browser.check(viewport, open)`, then one `set viewport` call, then one `open` call, then the `OPENED` line. It handles `eval` as one call with the argument `"{\n" + expression + "\n}"`, and writes its stdout unchanged.
- `main` takes its collaborators as keyword arguments that default to the real ones (`runner`, `temp_root`, `out`, `err`, and so on). A substituted clock and sleep follow the same pattern.
- The module docstring says each command is "one call (open two)" and that a backend that exits non-zero exits 1.
- `tests/test_browse.py` drives `factory_browse.main` with `FakeRunner`, which records each call and answers from a list. `run_main` passes the collaborators.
- `specs/014-reviewer-agents/spec.md` governs the tool. US5 scenario 2 describes the `open` and `eval` backend calls, and scenario 4 says a backend that exits non-zero exits 1.
- `AGENTS.md` has a paragraph that describes the browser tool's commands, including `eval`, and its exit codes.
- The batch-file check (`check_command`) refuses any argument with a line break, so a batch-file backend already refuses the first, block-wrapped `eval` call.

## Requirements
1. In `factory/bin/factory_browse.py`, `open`: when the backend's `open` call exits non-zero and its stderr or stdout holds `ERR_CONNECTION_REFUSED`, pause 0.5 seconds and make the same `open` call again.
2. Retries are bounded by 10 seconds in total, measured by the clock from just before the first `open` call: no pause and no further call starts once it would pass that limit. Then the command exits 1 with the current one-line `agent-browser open failed: <detail>` error, using the detail of the last attempt, and prints no `OPENED` line.
3. `set viewport` runs once and is never retried; when it fails, no `open` call is made. Any other `open` failure exits 1 after that one call. A successful retry prints the single `OPENED` line as today.
4. `eval`: run the block form first, as today. When that call exits non-zero and its stderr or stdout holds `Illegal return statement`, make one more `eval` call with exactly `"(() => {\n" + expression + "\n})()"`, and write that call's stdout unchanged. Print nothing from the failed first call.
5. Any other first-call failure exits 1 after one call. When the second call fails, exit 1 with the second call's error, with no third call. The function form is never tried first.
6. The clock and the sleep are keyword arguments of `main` that default to the real ones (for example `time.monotonic` and `time.sleep`), so tests replace them. Use the standard library only.
7. Update the module docstring: the `open` retry (limit and pause), the `eval` second form, and the call counts and exit-code text that these change.
8. Update `specs/014-reviewer-agents/spec.md` US5: scenario 2 (`open` and `eval`) and scenario 4 (which non-zero exits are retried or run again, and what exits 1).
9. Update the browser tool paragraph in `AGENTS.md` so that its description of `open` and `eval` matches the new behavior.
10. Add tests to `tests/test_browse.py` with the fake runner and a substituted clock and sleep, so that no test waits or starts a browser. Do not change `page_path` or its tests.

## Acceptance criteria
1. With `open` refused twice (`net::ERR_CONNECTION_REFUSED`) and then accepted, the command makes one `set viewport` call and three `open` calls with the same URL, exits 0 and prints exactly one `OPENED` line. A test in `tests/test_browse.py` checks this; run `python3 -B -m unittest tests.test_browse`.
2. With `open` always refused, the command stops at the 10-second limit on the substituted clock (more than one `open` call, total sleep at most 10 seconds), exits 1, prints nothing on stdout and exactly one stderr line starting `factory_browse: agent-browser open failed: `, taken from the last attempt. A test checks this; same command.
3. With `open` failing with another error, such as `net::ERR_NAME_NOT_RESOLVED`, there is one `open` call, no sleep and exit 1. A test checks this; same command.
4. A failing `set viewport` still makes no `open` call and does not sleep, even when its output holds `ERR_CONNECTION_REFUSED`. A test checks this; same command.
5. `eval "return 1"`, with the first call failing with `Illegal return statement`, makes a second call whose expression argument is exactly `"(() => {\nreturn 1\n})()"`, prints that call's output unchanged and exits 0. A test checks this; same command.
6. `eval` failing with another error makes one call and exits 1. A test checks this; same command.
7. `eval` where the second call fails too makes exactly two calls and exits 1, with one stderr line that holds the second call's error. A test checks this; same command.
8. `specs/014-reviewer-agents/spec.md` US5 scenario 2 states the `open` retry on `ERR_CONNECTION_REFUSED` (at most 10 seconds, viewport set once) and the second `eval` call on `Illegal return statement` in the function form; scenario 4 agrees with it and no longer says that every non-zero backend exit ends the command at once. Read the file.
9. The module docstring of `factory/bin/factory_browse.py` and the browser tool paragraph of `AGENTS.md` describe both behaviors. Read the files.
10. The function `page_path` and the tests of path handling in `tests/test_browse.py` are unchanged. Check with `git diff origin/main -- factory/bin/factory_browse.py tests/test_browse.py`.

## Out of scope
- How `open` reads its path (`page_path`: empty paths, paths that Git Bash rewrote) and its tests; that is #242.
- Changes to the agent definitions in `factory/agents/` or the rendered files in `.claude/`.
- Retrying any other command, any other `open` error, or `set viewport`.
- A setting, flag or environment variable for the retry limit or pause.
- Trying the function form of `eval` first, or changing the block form.

## Assumptions
- The pause between `open` attempts is 0.5 seconds: the issue says only "wait briefly", and this adds little delay once the server listens.
- "About 10 seconds" is a 10-second limit that counts the time of the calls as well as the pauses: the issue says "in total".
- "Output holds" means either stderr or stdout of the backend call: the backend's choice of stream is not stated anywhere in the repository.
- `AGENTS.md` is updated although Intake's Scope names only the docstring and spec 014: its browser tool paragraph describes this behavior, and Intake did not leave it out.
- No `CHANGELOG.md` entry: the change needs no action from an installed project (no allowlist entry, ignore line or render).
- Only spec 014 needs an update: the other specs that mention the tool (008, 010, 023) do not describe how `open` or `eval` call the backend.
