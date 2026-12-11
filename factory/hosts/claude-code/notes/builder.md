## Host notes: reading before editing, and waiting

On this host, `Edit` and `Write` refuse an existing file that has no `Read`
on record; a `Bash` read (`cat`, `sed`, `head`, `grep`, `wc`) does not count.

- Read every file you will change with `Read` (use `offset` and `limit` for a
  part of a large file), not with `Bash`.
- A `Read` from an earlier round does not carry over. When a message starts a
  new round, `Read` `build.md`, and each other file you will change, again
  before you `Edit` or `Write` it.
- A file that exists needs a `Read` before `Write`, even when it is empty or
  you replace all of it. Only a path that does not exist yet needs none.
- After a shell command creates or changes files you will then edit or write
  (for example `git restore`, `git checkout -- <path>` or a copy), `Read` each
  one first, or leave and stage it when its content is already right.
- Never wait with `sleep`, and never start work with `&` and then sleep a
  fixed time. Run a long command with `run_in_background` and act on its
  completion notice.
