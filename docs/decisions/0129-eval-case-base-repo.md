# 0129: Eval cases with a base from another repository

## Context

Issue #129 ports the predecessor factory's 19 reviewer eval cases into
`evals/reviewers/`. Their `base` commits exist only in the predecessor's
repository, `https://github.com/marc-young/software-factory`, so in this
repository the check (`evals/bin/eval_cases.py`) reported every one as "not a
commit in the repository", and prepare (`evals/bin/eval_prepare.py`) refused
them. Spec 023 had no way for a case to name where its base comes from.
Prepare's `build_workspace` already fetches the base into the standalone
workspace from the repository being checked, by SHA.

## Decision

1. **A namespaced ref, not a cache.** `case.json` gets an optional `repo`.
   When it is set and the base is not a commit locally, the check fetches that
   one commit into `refs/factory-evals/<sha>` in the repository being checked:
   `git fetch -q --no-tags <repo> +<sha>:refs/factory-evals/<sha>`, with
   `GIT_TERMINAL_PROMPT=0` and standard input closed. A cache outside the
   repository was rejected: prepare's existing local fetch reaches a commit
   that is a ref tip with no change to prepare, and a ref under
   `refs/factory-evals/` stays out of the user's branches, tags and
   remote-tracking refs. A base that is already present is never fetched. The
   main checkout and its worktrees share one ref store, so one fetch serves
   them all. Nothing prunes these refs.
2. **A 40-character base.** With `repo`, `base` must be all 40 hexadecimal
   characters: git fetches a commit by its full SHA only, never by an
   abbreviation. Every ported base is already full length.
3. **`https://` only.** `repo` must be a string that starts with `https://`;
   anything else is one problem line and is never fetched. This keeps other
   transports (`file://`, ssh, `git://`, local paths) and option-like values
   out of the fetch, and with no terminal prompt a missing or private
   repository fails at once as `<case>: base <sha> not found in <repo>`.
4. **The test seam is `insteadOf`.** The tests keep the https-only rule and
   never touch the network: a case names an `https://example.invalid/...` URL,
   and the temporary repository's config maps it to a local bare repository
   with `url.<path>.insteadOf`.

## Consequences

- `tests.test_eval_cases`' repository case test needs the network the first
  time it runs in a fresh clone, to fetch the ported bases. Offline, those
  cases report the not-found line; once fetched, the refs make later runs work
  offline.
- The check now changes refs: it may add `refs/factory-evals/<sha>`, and
  nothing else. The eval guide and spec 023 say so.
- If the predecessor repository becomes unreachable, or its history is
  rewritten so a base is no longer reachable, the ported cases fail the check
  in clones that haven't fetched them yet.
