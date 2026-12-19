## Host notes: reading before editing, and waiting

On this host, `Edit` and `Write` refuse an existing file that has no `Read`
on record; a `Bash` read (`cat`, `sed`, `head`, `grep`, `wc`) does not count.

- Read every file you will change with `Read` (use `offset` and `limit` for a
  part of a large file), not with `Bash`.
- A `Read` from an earlier round does not carry over. When a message starts a
  new round, `Read` `build.md`, and each other file you will change, again
  before you `Edit` or `Write` it.
- A file that exists needs a `Read` before `Write`, even when it is empty, you
  replace all of it, or this run created it with an earlier `Write`. Only the
  first `Write` of a new path needs no `Read`.
- After a shell command creates or changes files you will then edit or write
  (for example `git restore`, `git checkout -- <path>` or a copy), `Read` each
  one first, or leave and stage it when its content is already right.
- `Read` only a path you have seen exist: in a listing, a search result or a
  file that names it. A `Read` of a missing path fails the call. When you
  build a path yourself (for example a spec folder from its number),
  find it with `Glob` first.
- In round 1, `build.md` does not exist yet.
  Create it with `Write` and no `Read`. If you write it again later in the
  run, `Read` it first. This host may refuse a second `Write` to a file the
  run created.
- Send at most one `Edit` per file in a single turn, unless the edits touch
  separate text that no other edit in the batch changes. After an `Edit`, the
  next `old_string` must match the file as that edit left it. When an `Edit`
  fails with "String to replace not found", `Read` the lines again before
  retrying.
- Never send an `Edit` whose `old_string` and `new_string` are the same.
- Never wait with `sleep`, and never start work with `&` and then sleep a
  fixed time. Run a long command with `run_in_background` and act on its
  completion notice.
