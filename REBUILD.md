# Rebuilding the factory from its specs

> **Status: promoted.** Steps 0 to 6 are done: `product/` is now the repo
> root, and this file is history. What remains is the smoke test (step 6.4)
> and the parity check (step 7).
>
> The `bootstrap/` folder this file links to has been removed. Restore it from
> git history with `git checkout 1827307 -- bootstrap` to follow these steps.

How to have the current software factory build a new factory from the
specifications in [`specs/`](specs/README.md), one issue at a time, and then
hand over to it.

## The idea

- The **scaffold** is the current factory, installed in this repo. It does the
  building.
- The **product** is the new factory. Jobs build it in `product/`.
- When every spec has merged, a human promotes `product/` to the repo root.
  From then on the new factory builds itself.

## Why it's done this way

These constraints come straight from the current factory:

| Constraint | Consequence |
|---|---|
| The Gate fails any branch that adds, modifies or deletes a factory-owned file at the root (the permission settings, `factory/checks.sh`, `factory/config*.json`, `factory/local/`, `factory/metrics.sh`, `factory/rerun.sh`) | Jobs can't write the new factory over the live one. They build it in `product/`, where those patterns don't match. Every root-level factory file is written by a human. |
| The host may discover `.claude/` folders nested in subdirectories (skills especially). A half-built `product/.claude/skills/factory/` could shadow the scaffold's `/factory`. | Until promotion, the product keeps host-loaded files in `product/claude/` (no dot). They are rendered there by the product's host adapter (spec 024), using `product/claude/` as the render target folder. Promotion renders them into `.claude/` instead. |
| The Approver escalates every change to how the factory judges or measures itself | Most rebuild PRs escalate to you. That is intended: you merge them. |
| One issue is one PR, and Intake rescopes anything bigger | Each user story in a spec is one issue. |
| Jobs branch from `origin/<base>` | File an issue only after the issues it depends on have merged. |
| `factory/bin/update --check` files update issues when the old upstream moves | Turn it off during the rebuild with `factory/update.off`. The script itself honours it, so even a manual `--check` skips (unless `--force`). |
| A clean update is approved and merged with no human (no conflict, manual file, manual step or overlap) | If you do let the scaffold update mid-rebuild, a clean one merges on its own. Keep `update.off` unless you want that. |
| The Gate runs `factory/checks.sh` with `FACTORY_CHECKS=full`, and the builder with `fast` | `bootstrap/checks.sh` ignores the variable and always runs everything, which is always correct. |

## Steps

### 0. Choose the stack (you)

The specs are implementation-agnostic on purpose, so the stack is a human
decision made once, before the first job. Record it in [`AGENTS.md`](AGENTS.md)
under **Stack**: the language and minimum version, the test runner, the
linter, and how to serve the dashboard. Any choice must honor constitution
principle XII: only a standard runtime, git and the forge CLI, on macOS, Linux
and Windows (Git Bash).

### 1. Put this repo on GitHub

```bash
cd C:/Repos/software-factory-v2
git init -b main && git add . && git commit -m "Specs for the software factory"
gh repo create <owner>/software-factory-v2 --private --source . --push
```

### 2. Install the scaffold

Open Claude Code in this repo and paste the prompt from the current factory's
README, pointing at your copy of the source, for example
`https://github.com/marc-young/software-factory`. The installing agent follows
`INSTALL.md`. When it gets to `factory/checks.sh`, give it
[`bootstrap/checks.sh`](bootstrap/checks.sh) with your Step 0 commands filled
in.

### 3. Add the bootstrap files (you, directly on `main`)

These are factory-owned, so no job may write them:

```bash
mkdir -p factory/local
cp bootstrap/factory-local/*.md factory/local/
touch factory/update.off
printf '{\n  "concurrency": 1\n}\n' > factory/config.local.json
git add factory/local factory/update.off factory/config.local.json
git commit -m "Bootstrap the scaffold for the rebuild" && git push
```

Check that `bash factory/checks.sh` passes on `main` with `product/` still
empty. It must: an empty product is a valid start.

### 4. File the issues in waves

[`bootstrap/issues.md`](bootstrap/issues.md) lists one issue per buildable
story, in dependency order, with a ready-to-run `gh issue create` loop. Create
them all **without** the `factory` label. Then add the label to one wave at a
time, once everything the wave depends on has merged. The label is the trust
boundary and your throttle.

Keep `concurrency` at 1 for wave 1. Raise it later for waves whose issues don't
depend on each other.

### 5. Run and review

```text
/factory run
```

Expect most PRs to escalate under "changes how the factory judges or measures
itself". For each one:

- Check it against its story's acceptance scenarios. The spec writer copies
  them into the job's spec as acceptance criteria.
- Merge it, or give feedback with `/factory <your feedback>`.

When a job asks a question that is really a stack decision, answer it in
`AGENTS.md` (on `main`) so the next jobs see it.

### 6. Promote (you, one direct PR)

When every issue has merged and `product/` passes its own checks:

1. Move `product/*` to the repo root, replacing the scaffold's files. Delete
   `product/claude/` and render the definitions again with no target folder,
   so the adapter writes them into `.claude/` (spec 024). The new shipped config, permission
   settings and checks are factory-owned at the root, so this is a human PR,
   not a job.
2. Set `upstream_url` (if the new factory reads one) to this repo, and delete
   `factory/UPSTREAM`: this repo is now the source, not an install.
3. Replace `factory/local/*` with the new factory's own local files (drop the
   rebuild rules), and delete `factory/update.off` if you want update checks.
4. Smoke test: label one small issue against the new factory, run
   `/factory run`, and watch it reach `merged` or `needs-human` through every
   stage. Check the dashboard and `factory/bin/job summary` (or the new
   equivalents).

### 7. Verify parity

The rebuild is done when:

- Every spec's acceptance scenarios have automated tests in the new factory
  (each spec's SC-001 asks for this).
- A full run on a fresh project, installed by the new factory's install guide,
  takes one issue from label to merged PR with no manual step beyond the
  hand-over (spec 022 SC-001).
- `/factory eval reviewers` runs. The rebuilt factory starts with no eval
  cases (spec 023): add them from its first real misses.
- The Claude Code adapter passes the conformance suite, and the host-terms
  check passes on the whole core (spec 024 SC-002, SC-003).

## What the scaffold's agents are told

`bootstrap/factory-local/` tells the scaffold's agents:

- the product lives in `product/`, and its host-loaded files in
  `product/claude/`;
- each issue implements one story from `specs/`, and that story's acceptance
  scenarios are binding acceptance criteria;
- the constitution overrides everything;
- **don't** copy or port the scaffold's own implementation (root `factory/bin/`,
  root `.claude/`). The product is built from the specs, so it is a real
  rebuild and not a copy;
- stack and conventions come from `AGENTS.md`;
- outside the host adapter, the product names no host, model vendor, model or
  host tool, and host-loaded files are rendered, never hand-written (spec 024,
  constitution XIII).
