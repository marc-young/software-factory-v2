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
