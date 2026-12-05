# Reviewer eval cases

Reviewer evals measure whether the factory's reviewers catch the bugs they
should, and pass the work they should (spec 023). This folder holds the cases
and the tools that check them. Nothing under `evals/` is shipped: it is never
listed in the shipping manifest, and no reviewer definition mentions it.

The factory starts with no cases. It adds them from its own misses, one case
at a time, as reviewers let bugs through.

## Layout

Each case is one folder directly under `reviewers/`
(`product/evals/reviewers/<case>/` until promotion, then
`evals/reviewers/<case>/`). Only folders are cases: a plain file in
`reviewers/`, such as a later `baseline.md`, is not. A case folder holds
exactly these files, none of them empty:

| File | What it holds |
|---|---|
| `case.json` | The case's fields, below. |
| `patch.diff` | The patch the reviewers review. It must apply cleanly at `base`. |
| `spec.md` | The spec of the job the patch comes from. |

The validator is `bin/eval_cases.py`.

## `case.json`

A UTF-8 JSON object with exactly these keys. A missing key, an unknown key or a
value of the wrong JSON type is a problem.

| Key | Value |
|---|---|
| `source_job` | The id of the job the case comes from, a non-empty string. |
| `base` | The commit the patch applies to: 7 to 40 hexadecimal characters, naming a commit in the repository. Pin a commit, never a branch. |
| `risk` | One of the risk levels in `factory/config.json`'s `routing` table. |
| `surfaces` | A list of distinct surface names from `factory/config.json`'s `surface_reviewers` table. It may be empty. |
| `reviewers` | The reviewers the case is for: a non-empty list of distinct reviewer names from the entries of `routing` and `surface_reviewers`. |
| `expect` | `"PASS"` or `"CHANGES"`: the verdict a reviewer should give. |
| `findings` | What a `CHANGES` case's reviewer must find: a non-empty list. Leave it out, or make it empty, when `expect` is `PASS`. |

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
index or any ref. Run it from `product/`:

```sh
cd product && python3 -B -m unittest tests.test_eval_cases
```

It fails with one line per problem, each starting with the case's folder name,
for example `12-off-by-one: case.json: expect must be PASS or CHANGES, found
"MAYBE"`. It passes when there are no cases.
