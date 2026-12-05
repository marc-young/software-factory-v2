# 0053: Reviewer evals: prepare cases and run the reviewers

## Context

Spec 023 User Story 2 runs the factory's reviewers, unchanged, on the eval
cases of User Story 1 (ADR 0051). A prepare step builds, outside the
repository, a fake main checkout holding one eval job in review and a
detached workspace with the case's patch, and prints the job header and the
reviewers. `/factory eval reviewers` spawns them, waits and cleans up. The
spec doesn't settle the job id, how prepared cases are named and found again,
the eval root, the ports, how the orchestrator gets the case order, which
reviewers a case gets, or how the workspace is built. Grading (User Story 3)
is a later issue.

## Decision

1. **Tool.** `product/evals/bin/eval_prepare.py` (`evals/bin/eval_prepare.py`
   at promotion), next to `eval_cases.py`. It imports only `eval_cases`,
   `factory_config`, `factory_route` and `factory_next` (for `PORT_OFFSETS`),
   and never the Ledger: an eval job is not a factory job (FR-004).
2. **Job id and issue.** The job id is the case's `source_job`, which must be
   a job id `<digits>-<slug>`; the issue number is its leading digits. The
   header then looks like the real job's and never shows the case folder
   name, which would reveal a planted defect.
3. **Per-case folders and the record file.** A planted case and its control
   share a `source_job`, so each prepared case gets its own checkout, a
   folder named by the lowest free number (`<root>/1`, `<root>/2`, ...).
   `<root>/prepared.json` maps each folder to its case. Preparing a case
   again removes its old folder first and builds a new one; `--clean` removes
   every recorded folder and the record file, then the root when it is
   empty, and touches nothing unrecorded. The later grading tool reads the
   same file.
4. **Default root.** `factory-review-runs` in the system temp folder: no
   `eval` in it, and outside the repository. `main(root=...)` is the test
   seam (FR-003). A root inside the repository is refused with exit 2, the
   comparison case-insensitive on Windows and macOS.
5. **Ports.** A ux or ui entry prints `port <p>`, where
   `p = ports.base + ports.step * k + PORT_OFFSETS["reviewer-<r>"]` and `k`
   is the case's 1-based position in `--list` order. Cases that share a
   source job would clash on the job-number port, and the orchestrator never
   builds a port itself.
6. **`--list`.** Prints the case folder names, sorted, so the orchestrator
   prepares "every case in order" without reading folders itself.
7. **Reviewer selection.** The printed reviewers are those that
   `factory_route.route(config, risk, surfaces)` routes and the case lists,
   in routing order; a `<reviewer>` filter keeps only that one. A case
   reviewer the Router doesn't route today has no tier or model, so it is
   left out. When none is left, the tool prints `skip: ...`, creates nothing
   and exits 0.
8. **Workspace with no extra refs.** `git init --template=` makes a
   standalone repository (no hooks from a template); `git fetch --no-tags
   <repo> <base>` brings only the base's history, and `FETCH_HEAD` is
   deleted. `refs/remotes/origin/<base_branch>` is set to the base with
   `update-ref`. The patch commit is made with a temporary index
   (`read-tree`, `apply --cached`, `write-tree`, `commit-tree -p <base>`), a
   fixed message `Implement the spec` and a fixed author set in the
   environment, so no git identity is needed. `checkout --detach` with
   `core.autocrlf=false` writes the files without CRLF conversion. No branch
   or tag exists, and later history, such as a real miss's fix, is never
   fetched. The repository's refs, index, working tree and worktree list are
   never touched.
9. **Fake checkout contents.** `factory/bin/*.py`, `config.json`,
   `config.local.json` when present, and `hosts/` (without caches), so the
   copied Ledger's `review` and `summary` commands work; its jobs folder is
   inside the copy. `job.json` holds `id`, `issue`, `branch`, `workspace`,
   `stage: review`, `round: 1`, `routed` and pending `reviews`. `build.md` is
   the same neutral stub for every case.
10. **Orchestrator.** `/factory eval reviewers` prepares every case first,
    then spawns every printed reviewer in one message, checks only whether
    each review file exists, never resumes or respawns a reviewer, prints
    that grading is unavailable until the grading tool exists, and runs
    `--clean`. It never runs a Ledger command or the next-action operation
    on an eval job.

## Consequences

- Reviewer definitions stay unchanged and never mention evals (FR-002).
- A root path that itself contains `eval` would show in the header; the
  default never does.
- Eval jobs never enter the repository's `factory/jobs/`, so they hold no
  concurrency slot.
- The prepared folders survive until `--clean`; the orchestrator cleans up
  after every run.
