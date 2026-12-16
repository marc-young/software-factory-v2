# 0208: Builder rows record page opens for looked-at-page

## Context

Issue #208: the `looked-at-page` exposure condition (ADR 0203) covers only ux
and ui reviews, because those rows carry the review's `LOOKED AT` header. A
builder fix that guards against page work (such as #197) therefore always
shows as untested. ADR 0203 point 2 left builder runs out because a builder
signal needed a new agent-run row field taken from the run records. The
builder looks at pages only through the browser tool,
`factory_browse.py <job id> builder <command>`, so its run record already
shows every page it opened.

## Decision

1. **A measured field, `page_opens`.** Every agent-run row (spec 008 FR-003,
   US2.13) gets `page_opens`. For a builder row it is the number of distinct
   `shell` calls in the run's agent messages whose command matches
   `(?<![\w.-])factory_browse\.py\s+<job id>\s+builder\s+open(?=\s|$)` (the
   row's own job id, escaped) and whose tool result has `ok` exactly `true`;
   0 when none does. Every other agent's row has `page_opens: null`. The regex
   and the successful-call rule follow `review_command` and `save_evidence`.
2. **Measured from the run, not reported by the builder.** The count comes from
   the host's run record, as every other row field does. The builder writes no
   header for it: a reported value could be wrong or missing, and it would
   need a change to the builder definition and the build report format. Other
   browser commands (`eval`, `screenshot` and so on), other lenses, other jobs
   and raw browser program calls don't count.
3. **One shell call counts at most once.** A call that opens several pages
   (for example two `open` commands chained in one shell call) counts once, as
   `save_evidence` matches per call. The count is the number of calls that
   opened a page, which is all the exposure condition needs.
4. **Health's rule.** `factory_health.exposed` treats a builder row as exposed
   to `looked-at-page` when its `page_opens` is an integer (not a bool) of 1
   or more; a missing, null or non-integer value counts as 0. Reviewer rows
   keep their rule. The rules report calls the same function, so it holds no
   copy. This supersedes ADR 0203 point 2.
5. **Not sticky, no backfill.** `page_opens` is derived like the other fresh
   fields: a re-sync of a run the host still holds replaces it. Rows whose run
   records have expired keep no `page_opens` key and count as 0.

## Consequences

- A builder fix with the `looked-at-page` marker counts the builder runs that
  opened a page after it, instead of staying untested forever.
- Builder runs synced before this change, whose records have expired, never
  count as exposed.
- No host adapter, browser tool or builder definition change: the field comes
  from the neutral run record's tool calls.
- A builder that opens pages some other way (for example a raw browser
  program call the definition forbids) is not counted.
