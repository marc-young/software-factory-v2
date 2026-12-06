# 0125: The dashboard's dark mode and theme control

## Context

Issue #125 asks for a dark mode option for the dashboard,
`factory/dashboard.html`. The page takes almost all of its colors from CSS
custom properties in one `:root` block; three colors were literal (the text on
the "your call" flag, the drawer's backdrop and its shadow). Spec 017 sets no
rule on colors, themes or browser storage, and FR-001 keeps the page one
self-contained file. The tests allow only one plain `<script>` element (the
main script, at the end of `<body>`), and the gate has no JS runtime.

## Decision

1. **System is CSS only.** The header has a native `<select id="theme">`
   labeled Theme, with System (the default), Light and Dark. System follows
   the browser's `prefers-color-scheme` through a media query, so it changes
   with the OS or browser preference without a reload and without a
   `matchMedia` listener, and it works without the script.
2. **`data-theme` on `<html>`.** Light and Dark set `data-theme="light"` or
   `data-theme="dark"` on the root element; System removes the attribute. The
   dark palette applies under `:root[data-theme="dark"]`, and under the dark
   media query only when the root is not `[data-theme="light"]`.
3. **Storage key and fallback.** The choice is stored in `localStorage` under
   `factory-dashboard-theme` (namespaced, since every page served from the
   same `localhost` origin shares the storage), as `system`, `light` or
   `dark`. On load a missing or unknown value means System. Every read and
   write is in `try`/`catch`: when the browser's storage throws, the page uses
   System, and a choice made then holds until the page reloads.
4. **The dark block is written twice.** Plain CSS can't share one declaration
   block between an attribute selector and a media query, so the dark palette
   appears in both with identical declarations. A test keeps the two the same
   and checks that they set every variable the light palette sets.
5. **The light palette is frozen.** The light `:root` block keeps every value
   it had; the three literal colors became the variables `--on-fail`,
   `--backdrop` and `--shadow`, with the same values. A test freezes the light
   values and forbids literal colors outside the palette blocks.
6. **Contrast.** In the dark palette, each status color on its background,
   `--text` and `--muted` on `--bg`, `--panel` and `--card`, `--accent` on
   `--bg` and `--card`, and `--on-fail` on `--fail` reach the WCAG AA 4.5:1
   ratio for normal text; a test computes the ratios. The light palette is not
   re-tuned.

## Consequences

- When a stored choice differs from the OS preference (for example Dark on a
  light OS), the page may show the other theme briefly before the main script
  runs, at the end of `<body>`. Avoiding it would need a second inline script
  in `<head>`, which the one-plain-script rule rules out; the flash is
  cosmetic.
- A new palette variable must be added to the light block and to both dark
  blocks; the tests fail otherwise.
- The choice lives only in the browser: no factory config holds it, and
  installed projects need no action.
