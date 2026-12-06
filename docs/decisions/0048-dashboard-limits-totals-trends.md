# 0048: The dashboard's limits panel, totals strip and Trends view

## Context

Spec 017 User Story 3 adds to the board (ADR 0037, ADR 0041) a limits panel
that reads the limits snapshot (spec 018, ADR 0033), a totals strip that sums
each metric group across all jobs, a Trends view of weekly tables and a
Mitigations table of merged health-proposal fixes (spec 019), and a
measurement-off notice for a host adapter without run records (spec 024 H8).
FR-001 to FR-007 bound it. The spec and the job's spec leave open the points
below.

## Decision

1. **Measurement off.** A job record whose `cost_usd` is the string `"n/a"`
   (the ledger's H8 signal) means measurement is off. The board then shows one
   grey notice above the limits panel, outside the red banner. That job's cost
   shows `n/a` on its card, in its drawer header and in Trends. The footer
   total shows `n/a` only when some job says `n/a` and no job has a numeric
   cost; any other non-number cost still shows `-`. The page reads no adapter
   declaration or config (FR-001).
2. **One note for both "no snapshot" cases.** The page can't tell "the
   limits recorder isn't on" from "the host reports no limits" (024 H9) with
   the files it may read. A missing, unfetchable or unparseable `limits.json`,
   one that isn't an object, and one with no valid window all show the same
   note. It names no host (constitution XIII). A 404 is not an error, as for
   every other file the page reads.
3. **Window validity and display.** A window is valid under ADR 0033 item 3
   with the snapshot's own time format, `YYYY-MM-DDTHH:MM:SSZ`. Each window
   is a `progressbar` with the window name as its label and `NN% used` as its
   value text; the bar is capped at 100% width and turns the failure colour at
   100% or more. The percentage is rounded half up, as the limits recorder's
   status line rounds it. A `null` or invalid window shows "short window: no
   data" or "long window: no data". Times show as `YYYY-MM-DD HH:MM UTC`.
4. **Blocked and out of date.** Out of date means `resets_at` is at or before
   now. Blocked means `used_percentage` ≥ 100 with a reset after now, so a
   window past its reset is never blocking. With two blocking windows the
   later reset wins. The blocked line is the panel's first line, so the state
   is visible at once (SC-001); without a block it says "Not blocked by a
   usage limit."
5. **Clock-bound text.** The blocked line, each "in …"/"… ago", each
   out-of-date mark and the snapshot age are filled by `tick()` from the
   rendered snapshot, as elapsed times are (ADR 0037 item 9). The view model
   holds only the snapshot's values, so the panel is rebuilt only when
   `limits.json` changes. Spans show as `Nd Nh`, `Nh NNm` or `Nm`.
6. **Keyed parts (FR-007).** `poll()` keys four parts on their own JSON: the
   board (with banner, notice and footer), the limits panel, the totals strip
   and the Trends view. A change to one part re-renders only that part.
7. **First appearance (FR-004).** Jobs are taken in ascending sequence order
   (the order they were created), then each key in its group's object order.
   A key's kind is that of its first value that is a count or a ratio; a
   value of another shape never fixes the kind. Within one record the first
   group of a name wins, as for the rest of the page.
8. **Group order.** Groups go in first-appearance order over the same job
   order, with project groups first and `Factory` last, as `metricGroups()`
   orders one record's groups. The totals strip and Trends use that order.
9. **Sums.** Counts are summed; ratios are summed part by part and shown as
   `part/whole (NN%)`, the percentage rounded and omitted when the whole is 0.
   Sums are rounded to three decimals for display, so float noise doesn't
   show. The top 3 breakdown keys rank by summed numeric value, highest first,
   ties by key in code-point order. `flaky passes` and `flaky <test>` get no
   special handling.
10. **Finished jobs and weeks.** A finished job has stage `merged` or
    `rejected` and an `ended_at` in the time format. Its week is the latest
    Monday 00:00 UTC at or before `ended_at`, labelled `YYYY-MM-DD`. A group's
    table has a row per week with at least one finished job carrying the
    group; `jobs` counts those jobs. Its metric columns are the group's keys in
    first-appearance order that have a value in at least one row; a week
    without a value for a key shows `-`. Total and average cost are over that
    week's jobs with a numeric cost, and show `n/a` when there is none. A group
    with no finished job has no table.
11. **Mitigations.** A row per marker line of each merged, finished job: the
    issue snapshot's `## Body` lines up to `## Comments`, trailing whitespace
    removed, that read exactly `> <!-- factory-pattern: <who> <kind> -->` with
    `<kind>` in the `pattern-kinds` block. This copies `factory_health.fix_for`
    (019 US1.6). Rows go newest `ended_at` first, ties by sequence descending,
    then marker order. Links pass `webUrl()`; a missing one shows `-`. A
    merged job's markers are read once and cached (a missing `issue.md` caches
    none); a failed read isn't cached and gives no row.
12. **Known kinds (FR-005).** The page holds the kinds in `<script
    type="application/json" id="pattern-kinds">`. `factory_health.KINDS` is
    the same tuple in 019 US1.4's order; `tests.test_dashboard` checks the two
    are equal, and `tests.test_health` checks every kind health reports is in
    `KINDS`. `job_events` keeps its literals, so health's behaviour is
    unchanged.
13. **Views.** Trends is at `#trends`; any other fragment shows the board. The
    header has `Board` (`href="#"`) and `Trends` links, the current one marked
    `aria-current="page"`; `hashchange` switches views without a reload. The
    limits panel, the notice and the totals strip sit between the header and
    the board, on the board view only. Switching to Trends closes an open
    drawer, so the drawer opens only from the board.
14. **Phone width (FR-006).** At 600px the panels lose their side margins, a
    limit's reset text takes its own row, and each Trends table scrolls inside
    its `.table-wrap` (focusable, so it scrolls from the keyboard). Table
    cells don't wrap except the pattern cell.
15. **Test method.** As for US1 and US2, the gate has no JS runtime, so
    `tests.test_dashboard` checks the page's structure, its JSON blocks and the
    fixtures (jobs 015 to 019 and `limits.json`), and UI review checks the
    rendering in a browser.

## Consequences

- Health and the page find merged fixes by the same rule, and a new kind
  must be added to both `KINDS` and the page's block, or the test fails.
- A key that changes kind between jobs shows only its first kind's values.
  Changing the metrics script's output shape therefore hides the newer
  values until the old jobs are gone.
- A merged job's `issue.md` is never read again once read, so a hand edit to
  it shows only after a page reload.
- The page can't tell a host without limits from a recorder that isn't on;
  the note covers both.
