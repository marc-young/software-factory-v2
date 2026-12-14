# 0188: The Trends view's job-by-job timeline

## Context

Issue #188 asks for a job-by-job timeline at the top of the dashboard's
Trends view: cost with a rolling median, the metric groups as heat strips, and
the health fixes marked. The page has no library and the gate has no JS
runtime, so the tests pin the settings, the fixtures and a Python reference of
the expected values, and the rendered page is checked in a browser (ADR 0037,
0041, 0048). The spec (017 US3.3) leaves several choices open; this record
settles them. The issue's weekly charts (its part 2) are not built.

## Decision

1. **Settings in a JSON block.** The Last N choices (`10`, `30`, `100`,
   `all`), the default (`30`), the median window (5 jobs) and the map from a
   health kind to its Factory metric row live in the page's
   `<script type="application/json" id="trend-timeline">` block, like
   `board-columns` and `pattern-kinds`, so the tests can pin them. The Last N
   choice is not remembered across reloads.
2. **The median runs over all finished jobs.** Each job's point is the median
   of the numeric costs among it and the 4 jobs before it in the full
   timeline order (by `ended_at`, then job number), not only the shown jobs,
   so a point doesn't move when N changes. Non-numeric costs are skipped; an
   even count takes the mean of the two middle values; a window with no
   numeric cost has no point and breaks the line.
3. **Null-cost jobs.** A job whose `cost_usd` is not a number (measurement
   off, `n/a`) keeps its column slot and its strip cells but has no cost bar:
   a bar at 0 would misstate the cost. The slot holds an unpainted, focusable
   area whose tooltip says `cost n/a`.
4. **Blank versus outline versus zero.** A missing value, or one of the other
   kind (FR-004), leaves the slot blank. A ratio whose whole is 0 is an empty
   outline (`--line` stroke, no fill): there was nothing to measure. A value
   of 0 is a filled `--panel` cell with no label.
5. **Zero rows.** A key whose every present value over the shown jobs is 0
   (a count of 0, a ratio whose part is 0) gets no row; the strip ends with
   `All zero: <names>` in `metricKinds` key order. A key with no present value
   over the shown jobs gets no row and isn't named either.
6. **Fix numbering.** Each Mitigations row is a fix, numbered `F1`, `F2`, …
   over all rows in timeline order and then body order, so a tag keeps its
   number whatever N is chosen. Fixes after one column are drawn 5px apart.
   Tags move only sideways (right, then back left at the edge), with a leader
   line to their rule. A target row that is collapsed or absent gets no darker
   segment, since it has no row to draw on.
7. **The colour scale from existing tokens.** The heat steps are
   `color-mix(in srgb, var(--accent) P%, var(--card))` with P at 12, 26, 40,
   90 and 100: five steps, light to dark, chosen so each step meets 4.5:1
   against its label colour in both palettes (`--text` on the three light
   steps, `--card` on the two dark ones). The middle of the range (about 50%
   to 85%) is left out because no label colour reaches 4.5:1 there in both
   palettes. A value's step is `ceil(fraction × 5)`. No new palette variable
   or colour literal is added; the test recomputes the mix from the palette
   values.
8. **Geometry.** The row-label gutter fits the longest label (between 72 and
   260px; a longer label is cut with `…` and keeps its full text in a
   `<title>`). Columns are at least 44px wide. A cell label that doesn't fit
   its column is left out (its tooltip still gives the value). A day label
   shows `YYYY-MM-DD` when its jobs' span fits it, `MM-DD` when only that
   fits, and nothing otherwise (its `<title>` keeps the date).
9. **One SVG.** The tag lane, the chart, the day and number rows and every
   strip are one SVG, so the fix rules and day hairlines run through all of
   them. The fix tags come first in the SVG so the tab order starts at the
   top. The timeline redraws from the held content when its card's width
   changes (a `ResizeObserver`, which also draws it when the Trends view is
   first shown), and from new data only through `show("trends", …)`.

## Consequences

- The Trends view answers "is the factory getting cheaper and cleaner, and
  did the fixes help" per job, without changing the weekly tables or the
  Mitigations table.
- The many focusable marks make for a long tab order on a wide history; the
  Last N switch keeps it short by default.
- The heat scale jumps from the third to the fourth step; a finer scale would
  need a label colour that changes per palette, which the existing tokens
  don't give.
