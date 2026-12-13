# 0014: The UX and UI reviewer agent definitions

## Context

Spec 014 US4, with FR-001 to FR-006, describes the two lenses that look at the
page: `reviewer-ux` and `reviewer-ui`. They carry the shared review behavior
of US1, which `reviewer-code` already ships (ADR 0010), and add the rules for
opening pages from spec 010 FR-008. The agent contract has no rule for pages,
so the definitions state those rules themselves. The specs leave open the
browser session's name, how the reviewer gets its port, how the static-server
fallback runs, how much of reviewer-code's text to share, and how to name the
browser tool without naming a host tool (constitution XIII).

## Decision

1. **The browser session name.** The session is `<job id>-reviewer-ux` or
   `<job id>-reviewer-ui`. The `<role>` of 010 FR-008 is the definition name,
   which is unique for each lens and job, so two lenses of one job never share
   a session. The reviewer names that session on every browser CLI call.
2. **The port.** The reviewer takes its port from its step text,
   `Review round <N>. Port: <port>.` (025 FR-003), and uses only that port. It
   never computes a port from the configuration; spec 025 owns that sum.
3. **The static-server fallback.** With no documented dev server, the
   reviewer first tries the project's other documented way to view the
   change, then a static file server for the changed HTML. The fallback runs
   on the same port and by the same rules as the dev server: a background task
   the host tracks, a separate port check, and a stop by PID. So 010 FR-008
   holds for every server the reviewer starts.
4. **The background task and the workspace prefix.** The contract makes every
   shell command start with `cd <worktree> && `. The server's background task
   holds only the server command after that prefix; it never uses `&`,
   `nohup`, subshells or other chained commands. The prefix is the contract's
   own and is not a second command the task waits on.
5. **Shared text is copied, not factored out.** The contract, "Your step",
   "Read first", "Later rounds", "Confirming a finding", "The review's format"
   and "Saving the review" are copied from reviewer-code with the lens name
   changed. The step text adds `Port: <port>.`, and the format adds the
   `LOOKED AT` line. US2 is the code lens's own, so its checklist and the rule
   about unfixed findings are not copied. Each rendered file must stand alone,
   and the renderer has no include mechanism. The phrase tests share one base
   class, `LensTests` in `tests/test_reviewer_ux.py`, which
   `tests/test_reviewer_ui.py` imports, so a drift between the two lenses
   fails a test.
6. **The browser CLI stays unnamed.** The definitions say "the browser CLI"
   and leave the concrete tool to the agent guide or the local additions.
   Constitution XIII forbids naming host tools, and spec 014 names none. When
   no browser CLI is available the reviewer can't look, so it writes
   `LOOKED AT: nothing (<reason>)` and asks for CHANGES (US4.3).
   Superseded by ADR 0175.
7. **Screenshots and fixtures.** The ui lens saves its screenshots in its own
   temp folder, with any fixture data, because a reviewer changes no file in
   the workspace or the main checkout.
8. **Fallback tiers.** ux is `medium` and ui is `small`, the values the
   shipped `surface_reviewers.ui` routes to. The definitions don't mention
   routing (as in ADR 0010).

## Consequences

- Spec 025's step prompt for ux and ui must keep the form
  `Review round <N>. Port: <port>.`.
- The rendered host files `reviewer-ux.md` and `reviewer-ui.md` ship with the
  other agents; the host adapter's render test checks that no rendered
  reviewer has a write or edit tool.
- A change to the shared reviewer text has to be made in each of the three
  lens definitions; the shared `LensTests` catch a ux or ui lens that is left
  behind.
- A project that wants a specific browser CLI names it in its agent guide or
  in `factory/local/reviewer-ux.md` and `factory/local/reviewer-ui.md`.
