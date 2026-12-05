# 0049: Diagnose a flagged pattern

## Context

Spec 019 User Story 2 adds the diagnostician, an agent with no shell that
writes one diagnosis per flagged health pattern (FR-001 to FR-007), and
`/factory diagnose`, which spawns one per flagged row with the prompt
`Diagnose: <who> <kind>. Jobs: <full job ids>. Main checkout: <repo>. Run
records: <dir>. Host: <adapter>. Date: <YYYY-MM-DD>.` Health (ADR 0042) already
finds the flagged rows. The spec leaves open who builds the prompts, the file
name's extension, what happens on a rerun, the date's time zone, the jobs
separator and what `<dir>` is when the host keeps no run records. Spec 010
FR-002 (every prompt starts with the job header) contradicts 019's prompt,
because a diagnosis belongs to no job. US3 (proposals, slots, propose, apply,
mode) is a later issue.

## Decision

1. **Contract exemption.** `factory_contract.Rule` gains an `exempt` field: the
   names of the agents the rule doesn't apply to (empty by default).
   `job-header` and `absolute-paths` exempt `diagnostician`, because 019's
   specific prompt wins over 010 FR-002, and `absolute-paths` points at "the
   worktree in the job header". `applies(rule, tools, name)` checks it.
   Every other rule, and every other agent, is unchanged. The diagnostician's
   definition states its own prompt line and absolute-path rule instead. This
   partly supersedes ADR 0005 item 4, which assumed the diagnostician would
   carry the job header.
2. **A tool prints the prompts.** `factory_health.py --diagnose` builds every
   prompt from tool data, so the orchestrator never builds one and the prompts
   are testable. For each flagged row, in health's order, it prints
   `DIAGNOSE <name> <path>`, then the prompt line. `--diagnose` combines with
   `--last N` and `--all`; with `--json` it is a usage error (exit 2), through
   an argparse mutually exclusive group. It reads files only and writes
   nothing, like plain health; plain and `--json` output are unchanged.
3. **File name and folder.** `<repo>/factory/health/diagnoses/<date>-<agent>-<kind>.md`,
   where `<agent>` is the part of who before the `/` and `<repo>` is the project
   root (the jobs folder's grandparent), absolute and with forward slashes.
   The folder comes from the reference layout in `specs/README.md`; the
   extension `.md` because a diagnosis is Markdown.
4. **Skip rules.** One diagnosis per name per day. A row whose file exists
   prints `SKIP <who> <kind>: <path> exists`, so a rerun never overwrites a
   diagnosis, and "returned without its file" stays detectable by existence.
   A row whose name an earlier row of this run took (same agent and kind on
   another model) prints `SKIP <who> <kind>: <name> is taken by <who> <kind>`,
   naming the earlier row; the first in health's order wins. With no
   flagged row it prints `HEALTH: OK`.
5. **Date.** Today's local calendar date (`date.today()`), what a human reading
   the file name expects. `main()` takes an injectable `today` for tests.
6. **Run records.** `<dir>` is health's `run_records` value; without H8 (no
   location) it is `none`, and the diagnostician uses the job files, as
   US2.1's fallback says.
7. **Jobs.** `Jobs:` holds the row's failing jobs (health's `jobs`, full ids),
   joined by `,` with no spaces, as health's short ids are (ADR 0042 item 5).
   `<adapter>` is the configured `host`.
8. **Orchestrator.** `/factory diagnose` runs the tool, relays `HEALTH: OK`,
   `SKIP` and failure lines, and carries out each `DIAGNOSE` line as
   `SPAWN diagnostician - <name>` with the next line as the prompt, so the
   existing host notes for spawning and messaging cover it and the adapter's
   notes are unchanged. Because a diagnosis has no job, the next-action
   operation can't decide its resume, so the orchestrator gives the one resume
   itself, reusing the next-action operation's missing-file wording.
   `tests.test_orchestrator`'s no-decision-logic check now looks at the text
   outside the diagnose section for the missing-file wording, and at the
   diagnose section for the other job terms. Until US3, the command ends by
   listing the written paths.
9. **Ignored folder.** `product/factory/.gitignore` gains `/health/`, as with
   `/limits.json` (ADR 0033 item 10).

## Consequences

- The diagnostician is the only agent whose prompt isn't a job header; a
  future agent with no job joins the exemption set explicitly.
- US3 reads the `factory/health/diagnoses/` files this records, and adds its
  own filtering (open proposals, free slots) in front of the `DIAGNOSE` lines.
- A second `/factory diagnose` on the same day skips patterns already
  diagnosed; a new diagnosis of the same pattern waits for the next day, or a
  human removes the old file.
- No changelog entry: the repository has no changelog yet (ADR 0042).
- This record replaces ADR 0045 decision 6 for `/factory diagnose`: it is now
  a command, and only `/factory eval reviewers` keeps the one-line "not
  available yet" reply. Other words still go to `/factory <anything>`.
