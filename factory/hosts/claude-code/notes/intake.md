## Host notes: finding files in the worktree

On this host, `Glob` finds nothing under the job's worktree, because the
worktree lies in the main checkout's ignored `.worktrees/` folder. An empty
`Glob` result there does not mean the file is missing.

- To list worktree files by name, call `Grep` with `output_mode` set to
  `files_with_matches`, pattern `.`, the worktree as `path`, and a `glob`
  filter that starts with `**/`, for example `**/specs/*/spec.md` or
  `**/docs/decisions/*.md`. The results may show each path from the main
  checkout, starting `.worktrees/<job id>/`.
- A `glob` filter without the leading `**/`, such as `specs/*/spec.md`, finds
  nothing there.
- Take spec folder names from `specs/README.md`, or from the spec index the
  agent guide names, when the guide names one.
- Never `Read` or `Grep` a path that has not appeared in a search result or in
  a file you have already read. Never guess a spec folder or decision record
  name.
