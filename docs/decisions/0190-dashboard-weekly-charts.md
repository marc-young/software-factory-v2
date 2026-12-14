# 0190: The Trends view's weekly charts

## Context

Issue #190 asks for weekly charts in the dashboard's Trends view, between the
job-by-job timeline (ADR 0188) and the weekly tables: the same figures the
tables give, drawn per week so trends show at a glance. The page has no
library and the gate has no JS runtime, so the tests pin a Python reference
of the weekly values on the fixtures, and the rendered page is checked in a
browser. The spec (017 US3.3) leaves several choices open; this record settles
them.

## Decision

1. **One axis for the whole section.** The weeks run from the oldest to the
   newest finished job that carries any metric group, every Monday included,
   so every grid lines up and groups can be compared week by week. A group's
   week holds the jobs that carry that group, the same set as its table row.
2. **Gaps and breaks.** A week with no job of the group is a gap: no column
   and no point in that group's charts, never a 0 column. A ratio line joins
   points in adjacent weeks solid and points with only gap weeks between them
   dashed (class `wk-gap`, `stroke-dasharray`); a week that has jobs but no
   point (a whole of 0, or no value of the key's kind) breaks the line, as a
   missing median breaks the timeline's line.
3. **The latest figure** is the chart's value in the group's newest week with
   jobs, not its newest week with a value, so an older week never reads as
   latest. A missing value there shows `-`; a week without a numeric cost
   shows `n/a`.
4. **Costs.** Total and average cost are two charts, each with one y axis.
   Only numeric costs count. A week with jobs but no numeric cost keeps a
   focusable, unpainted slot whose tooltip says `n/a` (ADR 0188 item 3).
5. **Columns are one target each.** A column is a `<g>` holding an unpainted
   full-height hit area and its painted bar (for jobs, the merged part with
   the rejected part on top), so a zero or short column is as easy to hover
   and focus as a tall one, and a stacked column has one tooltip.
6. **Zero card.** The test is the timeline strip's (`stripRows()`), applied to
   the weekly sums: a key whose every weekly sum is 0 is listed in an
   `All zero: <names>` card at the end of the grid instead of a chart.
7. **Fix rules** come from the timeline's `fixes`, all of them, so a tag keeps
   its number whatever the Last N switch shows. A rule is drawn only in the
   Factory chart of the key `pattern_metrics` names for its kind, at
   slot start + (time since the Monday ÷ 7 days) × slot width. A fix whose key
   is collapsed or absent is not drawn, as a collapsed timeline row gets no
   darker segment (ADR 0188 item 6), and neither is a fix whose job's week is
   off the axis (a merged job that carries no metric group, outside the span
   of those that do).
8. **Geometry.** Each chart's SVG is 150px high with an 18px week-label row,
   and a 24px tag lane only when the chart has fix rules; it is drawn at its
   card's width, with a gutter sized to its y labels (`0` and the top). Week
   labels show as `MM-DD` under every slot when they fit, else only the first
   and last week in full. The y top follows the timeline's `axisStep()`;
   a ratio's axis is fixed at 0–100%, and a value outside the axis is clamped
   to it.
9. **Breakpoints.** Four charts a row by default, two in the existing
   `max-width: 900px` query and one in the `max-width: 600px` query. The
   section watches its own width with a `ResizeObserver` and redraws every
   chart from the content it holds.

## Consequences

- The section adds no colour: it uses the timeline's `.tl-*` classes and new
  `wk-*` classes that use only palette tokens, so both themes follow.
- Fixture 015 moved to the week of 2026-11-09 with Factory `recovered`
  `[0, 0]`, so the fixtures show gap weeks, dashed segments and a weekly ratio
  with a whole of 0; the timeline's order and expected values are unchanged.
- The Weekly section has no Last N switch or filter: it always shows every
  finished job's week.
