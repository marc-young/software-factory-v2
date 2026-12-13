# 0175: A browser tool for the UI and UX reviewers

Supersedes ADR 0014 decision 6 ("The browser CLI stays unnamed").

## Context

The UI and UX reviewer definitions said "look at the page with the browser
CLI in your own session" and left the program to the agent guide or a local
addition. Health flagged reviewers calling the backend wrongly (a bare
`viewport` command, which the backend rejects), and nothing but the
instructions kept a reviewer on its own session and port (010 FR-008).
Issue #175 asks for a factory tool the reviewers look through, and for the
install to create `factory/local/` so the search for local additions always
finds the folder. The spec leaves open where the tool lives in the specs, how
it learns the port, which copy reviewers run, and how the backend, screenshots,
bounds and exit codes work.

## Decision

1. **Spec 014 governs the tool, in a new user story (US5), not a new spec.**
   The tool exists only for the 014 lenses; the build order stays as it is.
2. **The tool computes the port itself** from the merged configuration and the
   job id, reusing `factory_next.PORT_OFFSETS` (025 FR-004). Since a reviewer
   runs the main checkout's copy, the port matches the one in its step text,
   which the next-action tool computes from the same configuration.
   `factory_next.py` is unchanged.
3. **Reviewers run the main checkout's copy**, as they do the Ledger: the
   workspace is the branch under review, and a branch must not be able to
   change the tool that enforces the session and port rules.
4. **No backend setting.** The backend is the constant
   `BROWSER_CLI = "agent-browser"`: the shipped config is protected, and the
   issue makes a setting optional.
5. **`open` takes the window size** and sets the viewport before it opens the
   page, which removes the `viewport` mistake. Opening again at another size
   covers desktop and phone widths.
6. **`click` is included**: dashboard reviews need it to open the drawer and
   change the theme. Nothing else beyond the six commands.
7. **Screenshots go to `<system temp>/factory-browse/<session>/`**, chosen by
   the tool, which prints the path. That keeps them out of the workspace and
   the main checkout in code.
8. **New bounds.** Width and height are 100 to 4000, a wait is 1 to 60000 ms,
   numbers are ASCII digits only, and an expression or selector never starts
   with `-`, which keeps option injection and absurd values out of the
   backend's argument list while covering phone (375) and desktop widths.
9. **Exit codes**: 1 when the backend can't be run or fails, 2 for a usage or
   configuration error, following the Gate's and the install tool's
   2-for-usage convention, so "could not look" differs from "called wrongly".
   An unexpected exception is an internal error, exit 1, one line.
10. **The default runner resolves the program on `PATH`** with the standard
    library's lookup before it runs it, so a Windows npm shim
    (`agent-browser.cmd`) is found; without that lookup the process call finds
    only `.exe` files. Such a shim runs through the command interpreter,
    which reads its metacharacters in the arguments whatever Python's quoting,
    so an argument like `a" & <command> & "b` would run a command under an
    allowlisted tool (the round 1 security review confirmed it). So when the
    program resolves to a `.bat` or `.cmd` file, any argument holding
    `" & | < > ^ % !` or a line break is a usage error (exit 2), checked for
    every planned call before the first one, and `run_command` checks again
    itself. With no double quote in any argument, the quoting Python adds
    stays balanced, and parentheses, spaces and the rest pass through the
    shim unchanged, so ordinary expressions with single quotes still work.
    Running the native binary the shim points to was rejected: it means
    parsing the shim, whose layout belongs to the package manager. A project
    that puts the backend's own executable on `PATH` has no such limit.
11. **`factory/local/.gitkeep` is created by the install tool, not shipped**,
    because `factory_update.unsafe_reason` refuses project-owned manifest
    entries. An existing one is no clash; only a non-directory (a file or a
    symlink) at `factory/local` blocks the install, before anything is
    written.
12. **The word `eval` in the definitions.** Spec 014 FR-005 and 023 FR-002
    forbid any mention of the eval harness, and their tests forbid the
    substring `eval`. The browser tool's command form `eval <expression>` is
    the one allowed occurrence: both specs now say so, and both tests remove
    exactly that form before they look for the substring, so any other use
    still fails.
13. **The protected local rule `factory/local/reviewer-ui.md`** still tells
    the UI reviewer to call `agent-browser` directly until a human removes it
    in a direct commit; this job can't touch it. The changelog's manual step
    tells installed projects to remove such rules.

## Consequences

- The session name and the `localhost` URL on the reviewer's port hold in
  code. A reviewer that runs the tool can't drive another job's browser or
  open another host.
- Projects with page-facing changes need `agent-browser` on `PATH`; without
  it every page-facing change gets `LOOKED AT: nothing (<reason>)` and
  CHANGES. The install guide checks it.
- The builder keeps "the browser CLI" with its own session; the tool serves
  only the `ui` and `ux` lenses.
- Installed projects get the two allowlist entries as applied steps and must
  render the host-loaded files again.
