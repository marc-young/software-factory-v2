# Install notes: Claude Code

The host-specific steps for the install guide, `factory/INSTALL.md`, on
Claude Code.

## Check

- Claude Code is installed and current enough to load project subagents
  (`.claude/agents/`), skills (`.claude/skills/`), hooks and a status line.
- The host folder is `.claude/`.

## Copy: the permission settings file

The permission settings file is `.claude/settings.json`. It holds only
`permissions.allow`. When the project has no `.claude/settings.json`, the copy
tool adds it. When it already has one, the copy tool merges the factory's
`permissions.allow` entries into it and keeps every other key and entry as it
was (`merged .claude/settings.json`).

After that, a human merges any later change to this file by hand: it is
gate-protected, and the updater adds only the allowlist entries of a
changelog's applied steps. Keep personal settings, such as the status line,
in `.claude/settings.local.json` or your user settings
(`~/.claude/settings.json`), never in `.claude/settings.json`.

## Adapt: the agent guide

Claude Code reads `CLAUDE.md` in the project root as the agent guide. When
the project keeps its guide in `AGENTS.md`, make `CLAUDE.md` import it with
one line, `@AGENTS.md`, and put the factory's sections in `AGENTS.md`.

## Hand over: the limits recorder

The limits recorder is this adapter's status line. It reads the status-line
JSON that Claude Code sends on standard input, records the usage-limit
windows in `factory/limits.json`, and prints a short status line. Tell the
user to add it to their own settings (`.claude/settings.local.json` in the
project, or `~/.claude/settings.json`); never edit their settings for them:

```json
{
  "statusLine": {
    "type": "command",
    "command": "python3 -B factory/hosts/claude-code/limits_status.py"
  }
}
```

## Hand over: the unattended runner

The headless command is Claude Code's print mode, as `headless` in
`adapter.json` declares it:

```sh
claude -p "/factory run"
```

The unattended runner (`python3 -B factory/bin/factory_unattended.py`) runs
it with the project's permission allowlist from `.claude/settings.json`. It
never adds a permission-skipping flag, and neither should you.
