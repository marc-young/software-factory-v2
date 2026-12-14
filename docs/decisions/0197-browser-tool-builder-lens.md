# 0197: A builder lens for the browser tool, one scope per eval, focus and press

Supersedes ADR 0175's consequence "The builder keeps the browser CLI".

## Context

ADR 0175 gave the UI and UX reviewers a factory browser tool that builds the
session name and the `localhost` URL itself, and left the builder calling the
browser CLI directly in its own session. Issue #197 asks for the builder to
look through the same tool, for each `eval` to run in its own scope (a
top-level `const` or `let` in one call clashed with the same name in a later
call on the same page), and for `focus` and `press` so keyboard behavior can be
checked. The issue leaves open how the builder's lens is named, how the
expression is wrapped, how a key is checked, and what happens to `eval`
through a batch-file backend.

## Decision

1. **A third lens, `builder`.** Its session is `<job id>-builder`, the name
   the builder already used (010 FR-008), and its port adds
   `factory_next.PORT_OFFSETS["builder"]` (offset 0), the offset the
   next-action tool already gives the builder's step text. The `ui` and `ux`
   lenses keep `<job id>-reviewer-<lens>` and their own offsets.
2. **The builder runs the main checkout's copy**, with the same
   `cd <worktree> && python3 -B <main checkout>/factory/bin/factory_browse.py`
   form the reviewers use, so the shipped allowlist already covers it and no
   permission setting changes.
3. **The eval block is `{`, a line break, the expression, a line break, `}`.**
   A block gives `const` and `let` their own scope. The line breaks keep a
   trailing `//` comment in the expression from swallowing the closing brace.
   The tool still prints the backend's output unchanged.
4. **`focus <selector>` and `press <key>`**, printing `FOCUSED <selector>` and
   `PRESSED <key>`. A selector is checked as `click` checks it. A key must
   fully match `[A-Za-z0-9]+(\+[A-Za-z0-9]+)*` (`Enter`, `ArrowDown`,
   `Shift+Tab`), which keeps option injection, spaces and interpreter
   metacharacters out of the backend's argument list.
5. **The batch refusal runs on the wrapped eval argument.** The argument the
   backend receives is the one checked, so the refusal still means what it
   says.
6. **The bad-lens message names all three lenses**, `builder, ui or ux`, in the
   order of `PORT_OFFSETS`.

## Consequences

- The builder's session and port hold in code, as the reviewers' do; the
  builder definition no longer mentions a browser CLI.
- Through a backend that is a batch file the tool can't run as an npm shim
  target (or a `node` that is a batch file), every `eval` is refused with exit
  2, because the wrapped argument always holds line breaks. The usual npm shim
  and non-batch backends are unaffected.
- The UI and UX reviewers can check keyboard focus and key handling with
  `focus` and `press`.
- Installed projects render the host-loaded files again after updating (a
  changelog manual step); no allowlist entry changes.
