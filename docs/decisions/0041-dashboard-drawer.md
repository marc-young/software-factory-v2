# 0041: The dashboard's job drawer

## Context

Spec 017 User Story 2 adds a drawer to the board (ADR 0037): a click, Enter
or Space on a card opens it, it lists every file the job wrote with a tone
mark from each file's first line, renders the selected file as markdown with
its `## Summary` first, shows the job's metrics, and closes on Escape or a
backdrop click (FR-001, FR-002, FR-006 drawer half, FR-007). The spec leaves
open the points below.

## Decision

1. **Only markdown files are listed.** The drawer lists the known markdown
   names of spec 002's "Job folder files": `issue.md`, `intake.md`,
   `spec.md`, `build.md`, `decision.md`, `rejection.md`, `intake-<k>.md` and
   `feedback-<k>.md` in the job folder, and `checks.md`, `review-code.md`,
   `review-security.md`, `review-ux.md`, `review-ui.md` and `merge-checks.md`
   in each round folder. Logs, `job.json`, `agent-runs.json` and any unknown
   `.md` are left out. The story's order list names only these files, and
   "renders as markdown" fits only markdown. This reads "every file the job
   wrote" narrowly, so the approver may escalate it.
2. **Order.** Groups go Job, Metrics, then Round 1..N ascending. Within Job,
   the six pipeline files come first, then `intake-<k>.md` and then
   `feedback-<k>.md`, each with k ascending. Round files go gate, code,
   security, ux, ui, merge gate. The orders, the round labels and the tone
   words are one JSON block, `<script type="application/json"
   id="drawer-files">`, which the page reads and the Python test parses.
3. **Discovery.** Files and round folders come only from the static server's
   listings of `jobs/<id>/` and `jobs/<id>/round-<N>/` (FR-001), not from
   `record.round`: a listing also shows a terminal job's folders. A second
   listing parser, `files()`, takes `<a href="name">` entries with no
   trailing `/`, in the same style as `folders()`. A round folder is
   `round-<N>` with N a positive integer without leading zeros.
4. **Tone.** The first line is split into whole tokens of letters and
   hyphens; the first token found in one of the lists decides the tone, so
   `REJECTED` and `REJECT` both match and `PASSED` does not. Matching is
   case-sensitive, as the agents write these words in capitals. The mark
   shows the tone word and the token as text (for example `good READY`) in
   the `st-pass`, `st-changes` or `st-fail` colour. A file that can't be read
   has no mark.
5. **Summary first.** The Summary section runs from a `## Summary` line to
   the next `##` heading (not `###`) or the end of the file, ignoring lines
   inside fenced code, as the Ledger reads `build.md`. It is rendered first
   in its own bordered section; the rest follows without it.
6. **Markdown subset.** A small inline renderer handles ATX headings,
   paragraphs, unordered and ordered lists (an indented line continues the
   item; nested lists are not built), blockquotes, fenced code, inline code,
   bold, italic and links. Everything else, tables included, is escaped
   text. Each string is escaped before any markup is added; a link becomes
   an `href` only for an `http:` or `https:` URL (`webUrl()`), and any other
   link shows as its literal text. Headings move down two levels (`#` is
   `h3`), under the drawer's `h2` title.
7. **Metrics.** The Metrics entry exists when the record has at least one
   group with a name and a metrics object, or a non-empty `metrics_error`.
   Groups are ordered as on the card (project groups, then `Factory`), and
   the group's `card` list is not needed. All metrics are shown, a count as
   its number and a ratio as `part/whole`; other shapes are skipped. The
   breakdown shows each key with a numeric count. The error is shown first,
   in the stop colour, labelled `stop: metrics error`, and the Metrics entry
   then carries a `stop error` mark.
8. **Opening.** Cards are `tabindex="0"`, `role="button"`,
   `aria-haspopup="dialog"`, with the accessible name "Open the files of job
   <id>". A click on the card's issue or PR link follows the link. Enter and
   Space open the drawer on keydown, and the default action is prevented so
   Space doesn't scroll. No file is selected when the drawer opens; the
   document pane asks the user to choose one.
9. **Modal.** The drawer is a `role="dialog"`, `aria-modal="true"` section
   labelled by its `h2`, inside a fixed backdrop and outside `#board`. While
   it is open the header, banner, board and footer are `inert` and the page
   body doesn't scroll. It has a Close button as well as Escape and the
   backdrop, because at phone width the drawer covers the whole viewport and
   leaves no backdrop to click. Focus moves to the dialog on open, and back to
   the card with the same job id on close, or to the board when that card is
   gone.
10. **Polling.** Each poll re-reads the open job after the board. The
    header, the file list (with tones and the metrics flag) and the document
    each keep a serialised key, and each is re-rendered only when its key
    changed; the document's scroll position is restored after a re-render.
    The selection and the drawer survive every poll and every board
    re-render. When the job folder's listing can't be read, the drawer keeps
    what it showed. A finished round (below the current round, or any round
    of a terminal job) is cached in memory with its texts once every file in
    it was read. A refresh that a newer one overtook is discarded.
11. **Phone width.** At or below 600px the drawer is the full viewport
    width, the file list sits above the document (at most 40% of the height,
    scrolling), and the document scrolls. Wider, the list is a 260px column
    beside the document. Code blocks scroll inside the document; other long
    text wraps, so the page never scrolls sideways.
12. **Tests.** As ADR 0037 item 12: the gate has no JS runtime, so
    `tests.test_dashboard` checks structure (the `drawer-files` table, the
    dialog, focusable cards, the Escape, Enter and Space handling, the 600px
    drawer rule), the served listings of the fixture files, and fixture
    coverage. The drawer's behaviour is checked in a browser by UI review
    with the fixtures: job `006` has every job file and a round with all six
    round files, job `009` has a metrics error and a breakdown, and job `013`
    has a markdown file with raw HTML and a `javascript:` link.

## Consequences

- A file the agents write under a new name doesn't show in the drawer until
  the `drawer-files` table lists it.
- Markdown beyond the subset, such as tables and nested lists, shows as
  plain text rather than formatted.
- The drawer fetches every listed file of the open job on each poll, except
  cached finished rounds, so a job with many rounds costs a few more requests
  per poll while its drawer is open.
