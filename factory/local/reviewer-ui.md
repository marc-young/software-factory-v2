<!-- factory-rule: 2026-12-12-reviewer-ui-tool-errors -->
# Local additions: UI reviewer

## The browser CLI

This project's browser CLI is `agent-browser`. Don't guess its syntax: use
exactly these command forms, with your own session name on every call
(`<job id>-reviewer-ui`):

- Set the window size: `agent-browser --session <session> set viewport <width> <height>`.
  `viewport` is a setting under `set`, never a command of its own:
  `agent-browser --session <session> viewport ...` fails with
  "Unknown command: viewport".
- Open a page: `agent-browser --session <session> open http://localhost:<port>/dashboard.html`
- Wait: `agent-browser --session <session> wait <milliseconds>`
- Screenshot: `agent-browser --session <session> screenshot <your temp folder>/<name>.png`
- Run a script on the page: `agent-browser --session <session> eval "<expression>"`
- Close your session when you are done: `agent-browser --session <session> close`

When you need any other command, read `agent-browser --help` once and use the
form it gives, including the subcommand it belongs to.

## Viewing the dashboard

The page is `factory/dashboard.html`. View it as `AGENTS.md` describes:
copy `factory/dashboard.html`, `tests/fixtures/dashboard/jobs/` and
`tests/fixtures/dashboard/limits.json` into one folder in your own temp folder,
and serve that folder with `python3 -B -m http.server <port> --directory <that folder>`
on the port from your step text.
