# 0013: The security reviewer agent definition

## Context

Spec 014 US3 describes the security lens; US1 and FR-001 to FR-006 describe
the review behavior every lens shares. `reviewer-code` (ADR 0010) already
carries the shared behavior, fixes the Ledger review command, the `REVIEW`
delimiter and the main checkout's Ledger path, and sets the phrase-test
approach. The spec leaves open the security lens's file and reviewer name, its
fallback tier, and whether the shared text is copied or factored out.

## Decision

1. **Name.** The definition is `product/factory/agents/reviewer-security.md`,
   `name: reviewer-security`, and its Ledger reviewer name is `security`,
   matching `reviewer-code` / `code` and the `security` key in the shipped
   `surface_reviewers`. It saves `round-<N>/review-security.md` and reads
   `factory/local/reviewer-security.md` as its local additions.
2. **The review command.** It reuses ADR 0010's command unchanged apart from
   the reviewer name:
   `cd <worktree> && python3 -B <main checkout>/factory/bin/factory_ledger.py review <job id> security <<'REVIEW'`,
   with the same quoted `REVIEW` delimiter, the same rule for picking another
   delimiter, and the same main-checkout path.
3. **The fallback tier is `large`.** The shipped configuration routes the
   `security` reviewer to `large`, so the fallback matches it. Routing still
   sets the tier per job (014 FR-006); the definition doesn't mention routing.
4. **Shared text is copied.** The shared sections are copied from
   `reviewer-code.md`, not factored out: each agent definition is
   self-contained, and the render has no include mechanism.
5. **Tests.** `tests/test_reviewer_security.py` mirrors
   `tests/test_reviewer_code.py`: phrase tests over the normalized definition,
   one per scenario and requirement, the exact `read, search, shell` tools
   list, and no `eval` substring in the lowercased file (ADR 0010). The host
   adapter's rendered-file FR-003 test now loops over both reviewers.

## Consequences

- When 002 US3 builds the review operation, `review <job> security` works the
  same way as `review <job> code`.
- A change to the shared review text has to be made in each reviewer
  definition until a shared mechanism exists.
- The UX and UI lenses (014 US4) can follow the same pattern with their own
  names.
