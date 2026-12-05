# 0043: The updater files its own update issue and PR

## Context

Spec 021 User Story 3 adds two modes to the updater (ADR 0034, ADR 0038):
`--check` files an issue when the upstream is newer, and `--pr` pushes the
update branch and opens a PR. US3.1 says the issue is filed "with the queue
label", but constitution IV says anything the factory proposes for itself
never carries it. The spec also leaves open the off-switch's message, the
duplicate check's exact scope, the body's wording and log format, what
"credentials" covers, which project side `--check` compares against, and what
happens when a push or forge call fails after the update commit.

## Decision

1. **No label.** The constitution wins: `--check` files the issue with no
   label, and a human adds the queue label to have it built. So the duplicate
   check looks at every issue titled exactly
   `Update the factory from software-factory`, labelled or not. Any open one
   stops the filing; a closed one stops it when a body line is exactly
   `- New: <new short>` (a trailing `\r` ignored). One listing with state
   `all` serves both.
2. **The project side of `--check` is `origin/<base_branch>`.** `--check`
   fetches `base_branch` from `origin` into `refs/remotes/origin/<base_branch>`
   and reads the pin from that commit (`--base` still wins). `plan()` and
   `applied_steps()` take the project-side commit as a parameter (default
   `HEAD`), so manual files and settings refusals come from that commit, and a
   stale or dirty checkout doesn't change the body. `--check` writes no
   working-tree file, makes no branch and never checks out.
3. **Pull first.** The plain run and `--pr` fetch `base_branch` the same way,
   after the clean-tree check and before the upstream fetch, and refuse when
   `origin/<base_branch>` isn't an ancestor of HEAD. `base_branch` must be a
   valid branch name without a leading `-`. A missing `origin` or a failed
   fetch refuses too.
4. **One body.** `body()` builds the issue body and, with a conflict list,
   the PR body: a sentence, `- Upstream:`, `- Base:`, `- New:` (7 hex
   characters), a sentence naming the updater, the log `git log --format=%h
   %s <base>..<new>` in a backtick fence one longer than its longest backtick
   run (3 at least), then `## Manual files`, `## Applied steps`,
   `## Manual steps` and, for the PR, `## Conflicts`. An empty section holds a
   `None:` line. The issue lists every applied step of the new entries; the
   PR lists only those the commit added, because a value already present was
   not applied.
5. **Credentials** are the userinfo of a `scheme://` URL, up to the last `@`
   before the host. `redact()` removes it. `main()` wraps stdout and stderr in
   a stream that redacts every write, so every printed line, git's stderr in
   error messages included, is redacted; the bodies are redacted as a whole.
   An scp-style `user@host:path` holds no secret and is left alone.
6. **`--pr` after the commit.** It pushes `refs/heads/factory-update/<short>`
   to `origin` as the Ledger pushes a job branch, opens a non-draft PR to the
   branch HEAD was on at the start (a detached HEAD refuses before anything
   is fetched), and prints `opened PR #<n>: <url>`. A conflict keeps exit 1. A
   failed push or forge call exits 2 with one line and leaves the local branch
   and commit for a retry by hand; nothing is rolled back.
7. **The off-switch** is `factory/update.off` in the git top level of the
   current directory. With it and no `--force`, `--check` prints
   `update check skipped: factory/update.off exists (--force runs it)` and
   exits 0 before any fetch or forge call. The plain run and `--pr` never read
   it. `--force` without `--check`, and `--pr` with `--check`, are usage
   errors.
8. **Forge methods.** `Forge.issues(cwd, state)` reads the REST listing to the
   last page without pull requests and returns number, title, state and body.
   `Forge.create_issue` and `Forge.create_pr` (not a draft) send the body on
   stdin and return `{number, url}`. `main()` takes `forge=None` for tests and
   only builds the real client for `--check` and `--pr`.

## Consequences

- An update issue waits for a human to add the queue label before the factory
  builds it.
- A merged update can't be proposed again from a stale checkout, because the
  base comes from `origin`, and a closed issue for the same commit blocks a
  second filing.
- Every run but `--check` now needs an `origin` remote and a HEAD that holds
  `origin/<base_branch>`.
- A `--pr` that fails after the commit leaves `factory-update/<short>` locally
  (and maybe on `origin`); a rerun refuses until it is deleted.
