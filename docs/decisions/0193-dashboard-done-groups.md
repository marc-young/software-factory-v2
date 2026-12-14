# 0193: Group the dashboard's Done column

## Context

Issue #193 asks for the board's Done column to group its cards by year,
month, week and day, collapsibly, with the open groups kept across polling and
reloads. Spec 017 US1 scenario 1 describes the columns; it does not say how
the groups are built, keyed or remembered, nor what happens to a Done job
whose `ended_at` does not parse.

## Decision

- **Native `<details>`/`<summary>`.** Each group is a `<details>` whose
  `<summary>` is the header. The element gives mouse, Enter and Space toggling
  and the expanded state to assistive tech without extra script. The `toggle`
  event does not bubble, so the board listens for it in the capture phase.
- **Group keys.** Each group carries a stable `data-group` key: `YYYY` for a
  year, `YYYY-MM` for a month, `YYYY-MM/<Monday YYYY-MM-DD>` for a week part
  (a week that crosses a month boundary is one part under each month, so the
  month is in its key), `YYYY-MM-DD` for a day and `none` for the last group.
  The keys never collide across levels.
- **Storage key and format.** The open state is one JSON object
  `{group key: true | false}` in local storage under
  `factory-dashboard-done-groups`, read once on load. Anything missing,
  unparsable or not an object counts as an empty map, and a value that is not
  a boolean counts as missing. Reads and writes sit inside `try`; a failed
  write leaves the in-memory map in use until the page reloads.
- **Defaults for groups that appear later.** A group whose key is not in the
  map gets its default, and the default is written to the map at once: open
  for the groups that hold the newest Done day (day, week part, month, year),
  closed for every other group. Because every shown group then has a stored
  state, a newer day appearing later opens only its own new groups and
  collapses nothing that was shown before.
- **Card order inside a day.** Cards keep the board's order, job number
  highest first, as in every other column.
- **`No end date` placement.** Done cards whose `ended_at` does not parse go
  in one top-level group after the oldest year, closed by default: it holds no
  newest day, and the issue calls it a last group.
- **Clocks.** The wall clocks and running-agent items stay bound by index:
  the render collects the Done cards in the order it writes them (depth first
  through the groups), so that order matches the DOM's.

## Consequences

- The board's redraw now saves and restores the focused group header (by
  `data-group`) and the window's scroll position around its `innerHTML` swap.
- The stored map grows by one entry per group ever shown; entries for groups
  that no longer exist are kept, which is harmless and small.
- Fixture `023` (2025) adds the timeline's oldest column, so the Trends
  references change only by that column: the timeline order starts with `023`
  and the medians start with `None`. Fixture `024` has no parsable `ended_at`.
- The gate has no JS runtime, so the tests pin a Python reference of the
  groups and check the script's parts; the rendered page is checked in a
  browser (as in ADR 0188 and ADR 0190).
