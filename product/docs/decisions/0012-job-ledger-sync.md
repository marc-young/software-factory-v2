# 0012: The Job Ledger's sync

## Context

Spec 002 User Story 4 and FR-011 ask the Ledger to refresh a record's derived
fields from the job's files on a sync: the intake summary, the current
round's gate verdict and, from `review` onward, the routed reviewers'
verdicts. FR-012 asks for one output line. The spec leaves open what a field
holds when its source is missing or says something unexpected, which stages
count as "from review onward", how stale review entries are handled, and
whether sync needs the factory configuration. Cost and metrics (specs 008 and
009) are not part of this decision; their own issues add them to sync. The
record's field names come from ADR 0006.

## Decision

1. **The command.** `product/factory/bin/factory_ledger.py sync <job>`, with
   `<job>` a job id or an issue number, as for `move`. It reads the record
   under the job's lock (`job.lock`), refreshes it and saves the whole record
   atomically, so the fields it doesn't refresh keep their values. It saves
   even when nothing changed. Exit codes are those of ADR 0006: 0 synced,
   1 refused (an unreadable record, a review stage with no round), 2 usage
   error.
2. **Missing intake values are `null`.** With no `intake.md`, all four of
   `decision`, `risk`, `surfaces` and `rescoped` are `null`; with a key
   missing, only that field is. Sync doesn't fail. `null` keeps "not given"
   apart from a real empty surfaces list or a real `false`.
3. **`surfaces`** is the `SURFACES` value split on commas, each item trimmed,
   empty items dropped. `none` (any case) gives `[]`.
4. **`rescoped`** is `true` for `yes` and `false` for `no`, in any case. Any
   other value is `null`, since it is neither answer.
5. **The gate verdict** is the `GATE` header value of
   `round-<round>/checks.md` as written (spec 005 FR-006). With no such file,
   or no round of 1 or more, it is `""`: the record has no gate verdict for
   the current round.
6. **"From review onward"** means FR-002's stage order: `review`, `approve`,
   `merging`, `needs-human`, `merged`, `rejected`. It is the only stage order
   the spec gives. In those stages a round that isn't an integer of 1 or more
   makes sync fail, writing nothing, because there is no round folder to read
   reviews from. Before `review`, sync leaves `reviews` as it is.
7. **`reviews` is rebuilt from `routed`.** In those stages it gets one entry
   per reviewer in `routed`, in `routed`'s order, and nothing else, so a
   reviewer that is no longer routed leaves no stale verdict. A missing
   `routed`, or one that isn't an object, gives `{}`.
8. **Review states.** First line exactly `VERDICT: PASS` or
   `VERDICT: CHANGES` gives `PASS` or `CHANGES`; a missing file gives
   `pending`; any other first line, an empty file, or a file that isn't UTF-8
   gives `invalid`. A non-UTF-8 review is a bad verdict, as scenario 3 treats
   a garbage first line, not a sync failure. A file that exists but can't be
   read is a refusal.
9. **The output line** is `<id>: <stage> (round <n>) gate:<gate>` followed by
   `<name>:<state>` for each reviewer in `routed`, in order. An empty gate
   verdict prints as `gate:-`, and a routed reviewer with no `reviews` entry
   prints as `<name>:-`, so every field of the line is always one token.
10. **No configuration.** Sync reads only the job's files, so it doesn't load
    the factory configuration, makes no forge call and runs no git command.
    A broken configuration file therefore can't hide a job's state, and sync
    works on a checkout with no configured host.

## Consequences

- A job escalated from `build` to `needs-human` shows its routed reviewers as
  `pending`, since `needs-human` comes after `review` in FR-002's order.
- Readers of `intake` must allow `null` in every field, and of `rescoped` a
  third value besides `true` and `false`.
- The orchestrator and dashboard can trust `reviews` to name exactly the
  routed reviewers once a job reaches `review`.
- The sync code sits apart from the `Move` class; its only touch on the
  existing command line is the `sync` subparser and its dispatch, which runs
  before the configuration is loaded.
- When specs 008 and 009 land, their cost and metrics refresh joins `refresh`
  in the same lock and save.
