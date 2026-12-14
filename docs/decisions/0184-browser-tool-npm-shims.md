# 0184: The browser tool runs npm shim targets and takes paths without `/`

Supersedes ADR 0175 decision 10's rejection of parsing the shim ("Running the
native binary the shim points to was rejected").

## Context

Health flagged UI reviewer tool errors in job 026 that came from the browser
tool itself on Windows with Git Bash and an npm-installed `agent-browser`
(issue #184). Git Bash turns an argument starting with `/` into a Windows path
(`/dashboard.html` becomes `C:/Program Files/Git/dashboard.html`), which the
tool refused. And `agent-browser` resolved to an npm `.cmd` shim, so the
metacharacter ban of ADR 0175 decision 10 refused ordinary page scripts and
selectors holding `" & | < > ^ % !`.

## Decision

1. **The shim parsing rule.** When the backend resolves to a `.bat` or `.cmd`
   file (any case), the default runner reads it as text. The target is the
   last `"%dp0%\<relative path>"` on the last line holding `%*`. The relative
   path must end in `.js` or `.exe` (any case), hold no `%` or `"`, and name an
   existing file, resolved against the shim's folder with `\` read as a path
   separator. `..` components are allowed, as in `node_modules/.bin` shims; the
   shim is a file on the operator's own `PATH`, not reviewer input.
2. **`"%~dp0\<relative path>"` counts too.** The spec names only npm's
   cmd-shim form `"%dp0%\..."`. The `agent-browser` shim actually installed
   in npm's global folder on the issue's machine is
   `"%~dp0\node_modules\agent-browser\bin\agent-browser-win32-x64.exe" %*`:
   the package rewrites its shim to call its native binary. `%~dp0` and
   `%dp0%` both expand to the shim's folder, so the parser accepts either
   spelling with the same rules. Without it, the change would fall back on
   exactly the environment the issue is about. pnpm, yarn and `.ps1` shims
   stay out of scope.
3. **The choice of `node`.** A `.js` target runs as
   `[<node>, <target>, "--session", <session>, ...]`, where `<node>` is the
   shim's own `node.exe` when that file exists, else `node` on `PATH`, which
   mirrors the shim's own `IF EXIST` / `SET "_prog=node"` logic. With neither,
   the runner fails with `cannot run ...` (exit 1). An `.exe` target runs as
   `[<target>, "--session", <session>, ...]`. Every argument is passed
   unchanged, with no shell and no command interpreter.
4. **A batch-file `node`.** When `node` itself resolves to a `.bat` or `.cmd`
   file, the metacharacter ban applies to the arguments, before any backend
   call. So no batch file ever runs with an interpreter metacharacter in an
   argument.
5. **The fallback.** When the batch file can't be read or has no target that
   meets decision 1, behavior stays as ADR 0175 decision 10 set it: an
   argument holding `" & | < > ^ % !` or a line break is a usage error (exit
   2), checked in `Browser.check` before the first call and again in
   `run_command`. A target that doesn't exist counts as no target, so
   anything unexpected keeps today's safe behavior instead of failing in a new
   way.
6. **Page paths.** `open` takes the path with or without its leading `/`; a
   path without one is taken as `/<path>`. A path matching `^[A-Za-z]:` is
   refused (exit 2) with one line that says to write the page path without the
   leading `/`; that check runs before the whitespace check, so the Git Bash
   form `C:/Program Files/Git/...` gets the hint. An empty path stays refused
   rather than meaning `/`: a blank argument is more likely a mistake. Paths
   like `http://x` and `@evil.com/` are no longer refused: they become
   `http://localhost:<port>/http://x` and `http://localhost:<port>/@evil.com/`,
   so the host stays `localhost` (010 FR-008).

## Consequences

- Windows reviewers with an npm-installed `agent-browser` open pages and run
  page scripts with any characters on the first try.
- The tool now depends on the npm shim layout; a layout it doesn't recognize
  falls back to the ban, never to running the batch file with metacharacters.
- The reviewer definitions show `open dashboard.html <width> <height>`, so
  installed projects render the host-loaded files again.
