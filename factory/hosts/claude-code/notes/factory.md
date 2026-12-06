## Host notes: scheduling the restart

On this host, the restart booking is a one-shot scheduled prompt in this
session. Use the scheduling tools:

- **Book**: call `CronCreate` with `cron` set to the `<cron>` field of the
  planner's line `<cron>\t<local time>\t<reason>`, exactly as printed (five
  fields, local time), `prompt` set to `/factory run`, and `recurring` set to
  `false`, so it is one-shot and fires once.
- **List**: call `CronList` to see the session's scheduled prompts, each with
  its id, cron and prompt.
- **Keep one booking**: before booking, list. When exactly one `/factory run`
  booking exists and its cron equals the planner's `<cron>`, leave it alone
  and book nothing. Otherwise call `CronDelete` with the id of every
  `/factory run` booking, then book the new one.
- **Delete**: when the queue drains, or when the restart off-switch file
  exists, list and call `CronDelete` with the id of every `/factory run`
  booking, and book nothing.

A booking lives only in this session: closing the session cancels it.

On a host without scheduled prompts (no H10), book nothing, and say once per
run: "Automatic restart is unavailable: this host can't schedule a prompt."

## Host notes: spawning, messaging and stopping agents

- **Spawn**: for a `SPAWN <agent> <model> <name>` line, call the `Agent` tool
  with `subagent_type` set to `<agent>`, `name` set to `<name>`, `prompt` set
  to the prompt line verbatim, and `run_in_background` set to `true`. Set
  `model` to `<model>` unless it is `-`; for `-`, leave `model` out, so the
  agent's own model applies. Send every spawn and message of one next-action
  output as tool calls in one message. The host names agents, so address each
  one by its `<name>`.
- **Message a live agent**: for a `RESUME <name>` line, call `SendMessage`
  with `to` set to `<name>` and `message` set to the message line verbatim.
- **Stop a running agent**: call `TaskStop` with the task id the `Agent` tool
  returned for that agent's spawn.
- **Wait**: end the turn. The host wakes you with a notification when a
  background agent finishes, carrying its result.
- **Usage-limit end**: an agent that hit the usage limit finishes with an
  error result about the usage limit (for example "You've hit your limit" or
  "usage limit reached", often with a reset time) instead of its one reply
  line. Treat it as a usage-limit end, not a failure.

## Host notes: passing the user's words on standard input

For `feedback`, `reject`, `answer` and `request`, get the user's words onto
the Ledger command's standard input without a shell reading them:

1. Call the `Write` tool to write the text, exactly as the Ledger command
   should read it, to a new file outside the checkout: a new name in the
   session's scratchpad or temporary folder, never a file in the project.
2. Call the `Bash` tool to run the Ledger command with standard input
   redirected from that file, for example
   `python3 -B factory/bin/factory_ledger.py answer <job> < <file>`.

Never put the words in the command text, a heredoc or an `echo`.
