## Host notes: reading before editing

On this host, `Edit` and `Write` refuse an existing file that this run has
not opened with `Read`; a `Bash` read (`cat`, `sed`, `head`, `grep`) does not
count.

- Read every file you will change with `Read` (use `offset` and `limit` for a
  part of a large file), not with `Bash`.
- After a shell command creates or changes files you will then edit or write
  (for example `git restore`, `git checkout -- <path>` or a copy), `Read` each
  one first, or leave and stage it when its content is already right.
- `Write` of a new file needs no read.
