# 0040: The host adapter's finish hook, limits recorder, scheduling notes and allowlist

## Context

Spec 024 User Story 4 asks the Claude Code adapter for four translations: the
finish hook (H7) that turns the host's hook input into a call to the Gate's
nudge (005 US3, ADR 0028), a limits recorder (H9) that turns the host's
usage-limit data into the neutral windows of the core recorder (018 US1,
ADR 0033), the orchestrator's host notes on scheduling the restart (H10,
018 US2.5 to US2.9), and the permission allowlist (H11, 022 US2). The adapter
already declared `render.permissions_path`, `render.notes` and a finish hook
command, `python3 -B factory/hosts/claude-code/finish_hook.py`, but none of
the files existed. The specs leave open the host's exact field names, the
block form, the script names, how the render ships the allowlist, its exact
entries, whether the shipped settings wire the status line, and how the
rendered settings say they are generated. Host formats can change (024
Assumptions), so the fixtures and this record pin them.

## Decision

1. **Hook input and block form.** Claude Code runs a `Stop` hook declared in
   an agent's metadata as a `SubagentStop` hook. Its JSON input on standard
   input carries, among others, `session_id`, `transcript_path` (the main
   session's), `cwd`, `hook_event_name`, `stop_hook_active`, `agent_id`,
   `agent_type` and `agent_transcript_path` (the agent's own transcript). The
   hook reads only `agent_transcript_path` and `stop_hook_active`. To block,
   a hook prints `{"decision": "block", "reason": "<text>"}` on standard
   output and exits 0; the host shows the reason to the agent, which keeps
   working. To allow, it exits 0 with nothing on standard output. The
   `reason` is the nudge's whole standard output. `stop_hook_active: true`
   means this stop follows a block, so the hook adds `--again`.
2. **Finding the job id.** The hook reads the transcript's first prompt
   through a new `run_log.first_prompt()`, which reuses the US2 parser, so
   `prompt_wrappers` are stripped and host meta entries are skipped. It stops
   at the first prompt, so a later prompt never counts. The job id is the
   `<id>` of `Job: <id>.` at the start of that prompt's first line (no
   whitespace or dot in the id). The transcript must lie under the host home
   (`run_log.host_home`, so `CLAUDE_CONFIG_DIR` overrides it): the hook reads
   only run records, never an arbitrary file a hook input names. The host
   home and the nudge command are injectable.
3. **The hook never traps the builder.** It runs the nudge as
   `<running interpreter> -B factory/bin/factory_nudge.py <id> [--again]`,
   in the hook's working folder. Nudge exit 1 blocks; exit 0 allows. Bad
   hook input, a transcript outside the host home, missing or unparseable,
   no job id, any other nudge exit and a nudge that can't start all allow,
   with one `finish_hook: ...; allowing the finish` line on stderr (for a
   nudge failure it carries the nudge's last stderr line). Any unexpected
   exception is caught the same way. The hook always exits 0.
4. **The limits recorder is `factory/hosts/claude-code/limits_status.py`**,
   meant to be the host's status-line command. The host's status JSON
   carries `rate_limits.five_hour` and `rate_limits.seven_day`, each with
   `used_percentage` (a number) and `resets_at` (Unix seconds). `five_hour`
   becomes `short` named `5h`, `seven_day` becomes `long` named `wk`
   (018 US1's example line), and `resets_at` becomes ISO 8601 UTC
   (`YYYY-MM-DDTHH:MM:SSZ`, through `factory_limits.format_time`). A window
   that is missing, not an object, has a non-number or bool field, a
   non-finite number or an out-of-range time is `null`; so is everything for
   input that isn't a JSON object. The script imports `factory_limits` and
   calls its `main` with the neutral JSON, so it prints exactly the core's
   line, always exits 0 and never writes to stderr. `main(path=, now=)` makes
   the snapshot and the time injectable.
5. **Scheduling notes** are `notes/factory.md`, appended to the rendered
   entry point by the existing notes mechanism. They name the host's
   scheduling tools: `CronCreate` with the planner's cron, the prompt
   `/factory run` and `recurring: false` to book; `CronList` to list;
   `CronDelete` by id to delete. The no-H10 sentence is in these notes as
   intake scoped it; the generic orchestrator wording stays with spec 016.
6. **The render copies the allowlist.** A new host-neutral declaration,
   `render.permissions_source`, names a file in the adapter's folder. When the
   adapter has H11 and declares it, `factory_render.py` reads that file's
   bytes and writes them unchanged to `<target or host folder>/<permissions_path>`;
   `--check` compares it like any rendered file. Without H11 or without the
   declaration there is no settings file. A declared source that is missing
   or not a file fails the render with one line naming it, before anything
   is written. The claude-code adapter declares
   `"permissions_source": "settings.json"`, so the rendered file is
   `product/claude/settings.json` (installed as `.claude/settings.json`).
7. **The allowlist** is `{"permissions": {"allow": [...]}}` and nothing else,
   in the host's permission-rule syntax (`Bash(<prefix>:*)` for a command
   prefix, a bare tool name for a whole tool):
   - `Bash(git:*)`;
   - `Bash(gh issue:*)`, `Bash(gh pr:*)`, `Bash(gh label:*)`;
   - for every `factory/bin/factory_*.py`, both
     `Bash(python3 -B factory/bin/<tool>:*)` and
     `Bash(python -B factory/bin/<tool>:*)`, because on Windows `python3` may
     be a store stub and an unattended run must not stall on a prompt. One
     entry per tool, not a folder wildcard, so the set is exactly the
     factory's tools; the test fails when a tool is added without its entries;
   - `Bash(bash factory/checks.sh:*)`;
   - `Bash(cat:*)`, `Bash(head:*)`, `Bash(ls:*)`;
   - the host names `render.tools` gives the classes read, search, edit,
     write, agent and message: `Read`, `Grep`, `Glob`, `Edit`, `Write`,
     `Agent`, `SendMessage`.
   No `gh api`, `gh secret` or `gh repo` entry, no bare or wildcard shell
   entry, no general `python`/`python3` entry, no `defaultMode` and no
   permission-skipping mode.
8. **The shipped settings don't wire the status line or hooks.** A shipped
   `statusLine` would replace the user's own status line, and 022 US1.5 says
   the installer explains how to turn the recorder on without editing the
   user's host settings for them. The finish hook is already wired in the
   builder's own metadata. So the file has no `statusLine` and no `hooks`.
9. **No provenance line in the rendered settings.** FR-005 asks rendered
   files to say they are generated in a form the host ignores. The host's
   settings are JSON, which has no comments, and an unknown key risks a
   settings-validation warning. The file is a verbatim copy of the adapter's
   source, which the freshness check keeps current. This departs from FR-005
   for this one file.

## Consequences

- The finish hook reads one transcript and starts one process per stop; a
  hook fault only skips the nudge, and the Gate still decides the round.
- A change in the host's hook input, transcript or status-line fields breaks
  the adapter's conformance tests, not the core.
- Adding a factory tool needs two new allowlist entries in
  `factory/hosts/claude-code/settings.json` and a render; `test_permissions`
  and the freshness check fail until both are done. Installed projects get
  new entries through the updater's applied steps (021 US2.4).
- Turning the limits recorder on is a manual step for the user (the install
  guide, 022), until the host offers a way that doesn't replace their own
  status line.
- The approver should confirm decisions 8 and 9, which are product decisions.
