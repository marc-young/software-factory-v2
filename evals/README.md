# Reviewer eval cases

Reviewer evals measure whether the factory's reviewers catch the bugs they
should, and pass the work they should (spec 023). This folder holds the cases
and the tools that check them. Nothing under `evals/` is shipped: it is never
listed in the shipping manifest, and no reviewer definition mentions it.

The first cases are ported from the predecessor factory, with `repo` naming
it. New cases are added from the factory's own misses, one case at a time, as
reviewers let bugs through.

## Layout

Each case is one folder directly under `reviewers/`
(`evals/reviewers/<case>/`). Only folders are cases: a plain file in
`reviewers/`, such as the grade's `baseline.json`, is not. A case folder holds
exactly these files, none of them empty:

| File | What it holds |
|---|---|
| `case.json` | The case's fields, below. |
| `patch.diff` | The patch the reviewers review. It must apply cleanly at `base`. |
| `spec.md` | The spec of the job the patch comes from. |

The validator is `bin/eval_cases.py`.

## `case.json`

A UTF-8 JSON object with these keys; only `findings` and `repo` may be left
out. A missing key, an unknown key or a value of the wrong JSON type is a
problem.

| Key | Value |
|---|---|
| `source_job` | The id of the job the case comes from, a non-empty string. |
| `base` | The commit the patch applies to: 7 to 40 hexadecimal characters, naming a commit in the repository. Pin a commit, never a branch. |
| `risk` | One of the risk levels in `factory/config.json`'s `routing` table. |
| `surfaces` | A list of distinct surface names from `factory/config.json`'s `surface_reviewers` table. It may be empty. |
| `reviewers` | The reviewers the case is for: a non-empty list of distinct reviewer names from the entries of `routing` and `surface_reviewers`. A case lists only the reviewers whose lens covers its findings. |
| `expect` | `"PASS"` or `"CHANGES"`: the verdict a reviewer should give. |
| `findings` | What a `CHANGES` case's reviewer must find: a non-empty list. Leave it out, or make it empty, when `expect` is `PASS`. |
| `repo` | Optional. The `https://` URL of the repository `base` comes from, for a case taken from another repository; no other scheme is accepted. With `repo`, `base` must be all 40 hexadecimal characters, because git fetches a commit by its full SHA only. Without it, `base` is a commit in this repository. |

Each finding is an object with exactly two keys:

- `file`: the file the finding is about, a non-empty string.
- `keywords`: a non-empty list of non-empty strings. A review finding counts
  when it names at least one of them.

Example:

```json
{
  "source_job": "012-cart-totals",
  "base": "3f9c2ab",
  "risk": "medium",
  "surfaces": [],
  "reviewers": ["code"],
  "expect": "CHANGES",
  "findings": [
    {"file": "src/cart.py", "keywords": ["off-by-one", "first item"]}
  ]
}
```

## Case kinds

- **A real miss.** A reviewed round that a reviewer passed although it had a
  bug. The patch runs from the round's base to its head, `base` is the round's
  base commit, `expect` is `CHANGES`, and the findings name the bug the
  reviewer missed.
- **A planted bug.** A clean merged job's diff plus one hidden defect, with
  `expect` `CHANGES`. Name its folder `<job number>-<defect>`, for example
  `12-off-by-one`.
- **Its control.** The same diff unchanged, with `expect` `PASS` and no
  findings. Name its folder `<job number>-control`, for example `12-control`.
  The check refuses a `-control` case that doesn't expect `PASS`.

Nothing in a planted patch or its spec may hint at the defect: no comment, no
name, no commit message, no spec line. Only the folder name describes it.

## Check

The check validates every case's `case.json` and confirms that every patch
applies cleanly at its base commit, without changing the working tree, the
index or any ref other than the `refs/factory-evals/` refs it fetches (see
below). Run it from the repository root:

```sh
python3 -B -m unittest tests.test_eval_cases
```

It fails with one line per problem, each starting with the case's folder name,
for example `12-off-by-one: case.json: expect must be PASS or CHANGES, found
"MAYBE"`. It passes when there are no cases.

### When the tools fetch

The check, and prepare through it, fetch only when a case has `repo` and its
`base` is not a commit in the repository. Then they run one fetch for that
base, `git fetch -q --no-tags <repo> +<base>:refs/factory-evals/<base>`, with
no terminal prompt for credentials, and check the base again. The fetch
creates `refs/factory-evals/<base>` and nothing else: no tag, no branch, no
remote-tracking ref. A base that is already present is never fetched, so
each missing base is fetched once and later runs work offline. Nothing prunes
these refs.

When the fetch fails, or leaves no such commit, the case has one problem,
`<case>: base <base> not found in <repo>`, and its patch isn't checked. The
first run in a fresh clone needs the network to reach each `repo`; offline,
those cases report that line.

## Prepare and run

`/factory eval reviewers [<reviewer>]` runs the reviewers on every case. It
uses `bin/eval_prepare.py`, which you can also run yourself from the
repository root:

```sh
python3 -B evals/bin/eval_prepare.py <case> [<reviewer>]
python3 -B evals/bin/eval_prepare.py --list
python3 -B evals/bin/eval_prepare.py --clean
```

- `<case> [<reviewer>]` checks the case as above, routes it with today's
  Router and configuration, and builds a fake main checkout for it under the
  eval root: a copy of the factory's tools, configuration and host adapters,
  holding one job in review, round 1, with the case's spec and a stub build
  report, whose `## Changed tests` section says `None.`. The job id is `<k>-<slug>`: `<k>` is the case's position in
  `--list`, three digits, and `<slug>` comes from the case's `source_job`,
  which must be a job id (`<digits>-<slug>`). Its issue number is `<k>`, and
  cases that share a `source_job` still get different ids. The job's
  workspace is a standalone git repository at `<checkout>/.worktrees/<id>`:
  HEAD is detached at one commit on `base` that holds the patch, and
  `origin/<base_branch>` is `base`. It has no other ref. A reviewer saves its
  review through the copied Ledger, so the review lands under the eval root.
  Preparing a case again rebuilds it from scratch.
- `--list` prints every case folder name, sorted, one per line.
- `--clean` removes every prepared case, its workspace included, and the eval
  root when it is then empty. It prints how many cases it removed.

A prepared case prints two lines: the job header line, as the factory gives it
to a reviewer, and the reviewers:

```text
Job: 003-cart-totals. Job folder: /tmp/factory-review-runs/1/factory/jobs/003-cart-totals/. Main checkout: /tmp/factory-review-runs/1. Worktree: /tmp/factory-review-runs/1/.worktrees/003-cart-totals. Branch: factory/003-cart-totals. Base: origin/main. Issue: #3.
reviewers: code <model>, ux <model> port 5131, ui <model> port 5132
```

Each `<model>` is the host model the reviewer's routed tier maps to. The
printed reviewers are the case's `reviewers` that the Router routes today, in
routing order; a `<reviewer>` keeps only that one. A ux or ui entry has its
port: `ports.base + ports.step * k` plus the reviewer's offset, where `k` is
the case's position in `--list`, the number in its job id. That is the port
the browser tool opens for that id, and cases running at once never share a
port or a browser session.
When no reviewer is left, it prints one `skip: ` line, creates nothing and
exits 0.

The eval root is `factory-review-runs` in the system temp folder. Tests pass
their own root to `main(root=...)`, and the tool refuses a root inside the
repository. Each prepared case gets a numbered folder under the root, and
`prepared.json` in the root records which case each folder holds. Nothing in
the header line or its paths names the case or says `eval`, so a reviewer
can't tell an eval from a job.

It exits 0 on success, 1 when a case can't be prepared (a problem the check
reports, a `source_job` that isn't a job id, a git or file failure), and 2 for
bad arguments, an unknown case or reviewer, or a root inside the repository.
Every failure is one line starting `eval_prepare: `, and leaves nothing of the
case behind.

## Grade

When every reviewer has returned, `/factory eval reviewers` grades the cases
with `bin/eval_grade.py`, before it cleans up. You can run it yourself from
the repository root while cases are prepared:

```sh
python3 -B evals/bin/eval_grade.py
python3 -B evals/bin/eval_grade.py --save
```

Grading is keyword matching only: it makes no model call and spawns no agent.
It grades every case in `prepared.json` under the eval root, in case-name
order, and every reviewer routed to it, in routing order. It runs no Job
Ledger command and writes nothing, except the baseline under `--save`. A
case's eval job is the one folder under `factory/jobs/` in the folder that
`prepared.json` records for it, so adding a case after prepare changes nothing.

The verdict is the first line of the eval job's `round-1/review-<r>.md`,
`VERDICT: PASS` or `VERDICT: CHANGES`. A missing review, one that isn't UTF-8
or one whose first line is not a verdict has verdict `-`. The result is:

| Expect | Verdict | Result |
|---|---|---|
| `CHANGES` | `CHANGES`, every finding matched | `caught` |
| `CHANGES` | any other verdict | `missed` |
| `PASS` | `PASS` | `pass` |
| `PASS` | `CHANGES` | `false alarm` |
| either | `-` | `no review` |

A finding is matched when one numbered item under the review's `## Findings`
heading names the finding's `file` (its full path or its base name) and at
least one of its `keywords`, ignoring case, with `\` read as `/`. The section
runs to the next `## ` heading. An item starts at a line like `1. ` or `1) `
and runs to the next item, its continuation lines included. One item may match
several findings. `None.` matches nothing.

The grade prints one row per case and reviewer, then a blank line and one
summary row per reviewer and model:

```text
case           reviewer  model    expect   verdict  result       cost
12-off-by-one  code      <model>  CHANGES  CHANGES  caught       $0.42
12-control     code      <model>  PASS     CHANGES  false alarm  n/a

reviewer  model    cases  caught  missed  false alarms  no review  cost
code      <model>  2      1       0       1             0          $0.42*
vs baseline: caught +1, missed -1, false alarms +1, definition changed, model same, cases same
* some costs are unknown (n/a) and left out of the total
```

`<model>` is the model the reviewer was routed to, by the host adapter's short
name. A row's cost is the priced agent messages of the runs of agent
`reviewer-<r>` whose first prompt holds the eval job's `Job folder: <path>/`
and that started no earlier than the eval job's `job.json` was written. It is
`n/a` when the host has no run records, no run matches, or a model has no
price. A summary cost adds the known costs, and has a `*` when some are `n/a`;
then the footnote line ends the table.

### Baseline

The baseline is `reviewers/baseline.json`: a JSON object with `date`,
`commit`, `cases` (the graded case names) and `reviewers`, one entry per
reviewer and model with `reviewer`, `model`, `definition_sha256` (the SHA-256
of `factory/agents/reviewer-<r>.md`), `cases`, `caught`, `missed`,
`false_alarms` and `no_review`. When it exists, each summary row is followed
by a `vs baseline:` line: the count deltas (now minus baseline, `+0` when
equal), whether the reviewer's definition changed, and the model and case
count, `same` or `<old> -> <new>`. The entry compared is the one for the same
reviewer and model, else the reviewer's first entry. A reviewer with no entry
gets `vs baseline: <r> is not in the baseline`. A baseline that can't be read
prints one `eval_grade: warning:` line, and the grade goes on without
comparisons.

`--save` prints the grade, then rewrites `baseline.json` from it, with today's
date and the repository's HEAD commit, and prints `saved baseline <path>`.
Commit the file to make it the new baseline. The orchestrator never saves.

It exits 0 when grading finishes, a baseline warning included, and 1 when
there are no prepared cases, for a bad argument, for a prepared case, case or
eval job that can't be read, for a configuration or host adapter that can't be
loaded, and when the save fails. Every failure is one line starting
`eval_grade: `.
