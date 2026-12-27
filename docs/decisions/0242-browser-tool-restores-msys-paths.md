# 0242: The browser tool restores paths Git Bash rewrote

Supersedes the empty-path refusal in ADR 0184 decision 6.

## Context

Under Git Bash, `open` could not reach the root page or a hash route (issue
#242). Git Bash rewrites the argument `/` into `<root>/` and `#/runs/x` into
`#<root>/runs/x`, where `<root>` is its install folder. ADR 0184 decision 6
refused an empty path, and the root page's only other spelling, `/`, reaches
the tool as a drive path. A rewritten hash route starts with `#`, so it passed
the drive-path check.

## Decision

1. **The empty path** is taken as `/`.
2. **Restoring.** When the path, after one optional leading `#`, starts with a
   drive path to a folder that holds `usr/bin/msys-2.0.dll`, that folder and
   its following `/` are replaced with `/`, and the `#` is kept. The folder is
   found by that file; no install location is hard-coded. The `/` after the
   drive letter and the `/` after the folder are required, as Git Bash writes
   them. With more than one such folder in the path, the outermost one wins.
3. **Refusing.** Every other path that, after one optional leading `#`, starts
   with `<letter>:` is refused with the same hint as before.
4. **Order.** The whitespace and control character check runs on the restored
   path, so a space in the install folder's name doesn't matter.

## Consequences

- `open /`, `open ""` and `open '#/runs/x'` work from Git Bash with no
  environment setting.
- A page path that itself starts with an MSYS root folder can't be told from a
  rewritten one and is restored.
- `open` now reads the file system to check for the MSYS file.
