# 0037: The dashboard's board

## Context

Spec 017 User Story 1 asks for one static page that polls the job folders
every 2 seconds and shows each job as a card in its stage's column (FR-001,
FR-002, FR-006 board half, FR-007). The spec names the columns, the card's
parts and the chip states, and leaves open the points below. The drawer
(US2), the limits, totals and Trends (US3), and FR-003 to FR-005 are later
issues.

## Decision

1. **Path.** The page is `product/factory/dashboard.html`, installed as
   `factory/dashboard.html` (the reference layout in `specs/README.md`). It is
   one file with inline CSS and JS, no build step and no backend, and it is
   listed in the shipping manifest. It reads only paths relative to its own
   folder: `jobs/`, `jobs/<id>/job.json` and finished rounds'
   `jobs/<id>/round-<N>/checks.md` and `review-<r>.md`.
2. **Listing parse.** Job folders come from the static server's directory
   listing of `jobs/`: every `<a href="name/">` entry, URL-decoded, skipping
   names with a `/`, `.` and `..`. That is the form `python3 -m http.server`
   writes. A folder whose `job.json` is missing or is not a JSON object is
   skipped; the others still show. The page uses the folder name as the job
   id, as the Ledger's `summary` does.
3. **Newest first.** Within a column, cards are sorted by the id's leading
   sequence number, highest first, which `create` assigns in order. It needs
   no time parsing.
4. **Running.** The pulse and the footer's running count mean a running stage
   under 002 FR-002 (not terminal, not waiting), not a non-empty
   `next.running`. A job with an unknown stage gets no card, so it is not
   counted as running; its `cost_usd` still counts in the total.
5. **Chip states and round data.** The gate chip is `PASS` or `FAIL` by the
   gate value's first word, `waiting` with no value yet, and `invalid`
   otherwise. Reviewer chips, in `routed`'s order, show only when the gate
   passed: `PASS`, `CHANGES`, `pending` (no review file yet), `waiting` (the
   record has no entry for the reviewer yet) or `invalid`. Each state has its
   own colour and border style, and the state is written as text. The current
   round of a non-terminal job comes from the record's `gate` and `reviews`.
   Every other round (below the current one, or any round of a terminal job)
   comes from `round-<N>/checks.md`'s `GATE:` header line and the first line
   of `round-<N>/review-<r>.md`, with past rounds' reviewers taken from the
   current `routed`. Review files are fetched only when that round's gate
   passed. A finished round is cached in memory once read and never fetched
   again (FR-007); a fetch that fails for a reason other than 404 is not
   cached, so the next poll reads it again.
6. **Repository link.** The header links `<repo>` from the newest job (by
   sequence number) whose `issue_url` is an `http:` or `https:` URL of the
   form `<repo>/issues/<n>`. With none, no repository is shown.
7. **Footer commands.** `/factory run` (drain the queue) and
   `/factory run <n>` (one issue now), the orchestrator commands of spec 016.
   The needs-human card names the Ledger's feedback command by its installed
   path, `python3 -B factory/bin/factory_ledger.py feedback <id>`.
8. **Column table.** The stage-to-column table and the worker labels are one
   JSON block, `<script type="application/json" id="board-columns">`, which
   the page's script reads and the Python test parses.
9. **Re-rendering.** Each poll builds a view model and serialises it; the
   board's DOM is rebuilt only when that serialisation changed (FR-007). The
   elapsed time of an open job moves with the clock, so it is kept out of the
   view model, and only the text of each card's time field is updated after a
   poll, and only when it changed.
10. **Escaping.** Every job-derived string passes through one `esc` function
    before it reaches markup. URLs are used as `href` only after an
    `http:`/`https:` check.
11. **Phone width.** At or below 600px the board is one column; it is four
    columns at or below 1400px and two at or below 900px. Long strings wrap,
    so the page never scrolls sideways.
12. **Tests.** The gate has only the Python runtime, and the standard library
    can't run the page's JS. `tests.test_dashboard` serves the page and the
    fixture jobs (`product/tests/fixtures/dashboard/jobs/`) from a temporary
    folder with `http.server`, and checks the served listing, the absence of
    external resources, the column table, the polling interval, the
    phone-width media query and the fixtures' coverage. The rendered board is
    checked in a browser by UI review.

## Consequences

- The page works with any static server whose directory listing uses
  `<a href="name/">` entries. A server with another listing format shows no
  jobs.
- A finished round's cached verdicts stay until the page is reloaded.
- The page's rendering logic has no automated test in the gate; a change to it
  relies on UI review with the fixture jobs.
