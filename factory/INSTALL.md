# Installing the software factory

This guide is for the agent that installs the factory into a project. The user
pastes one prompt that points at the factory's source. When the project folder
is empty or its repository has no commits, the installing agent first follows
the New project path below. Then it follows the five steps below in order:
Check, Copy, Adapt, Verify and Hand over. Stop and ask the user whenever a step
says so.

The steps that depend on the host are in the active host adapter's install
notes, `factory/hosts/<host>/install.md`, where `<host>` is the `host`
named in `factory/config.json`. Follow them alongside this guide.

## New project

Follow this path when the project folder is empty, or when it is a git
repository with no commits. It adds to the five steps: Bootstrap comes before
Check, the starter files are written in Adapt, and the After the push steps
follow Hand over.

### What to ask the user

Ask the user only these questions:

- a short description of the app;
- the stack, or approval of a stack you propose from the description;
- the repository name and visibility;
- approval before the push;
- agreement before filing the first issues.

The stop-and-ask points of the other steps (a failed prerequisite, a clash)
still apply.

### Bootstrap

1. Confirm that the forge CLI is signed in (the Check prerequisite) before you
   create anything.
2. Run `git init` when there is no repository.
3. Name the first branch after `base_branch` in `factory/config.json`
   (`main`): `git init -b main`, or `git symbolic-ref HEAD refs/heads/main` in
   a repository that has no commits.
4. After the user agrees to the name and visibility, create the repository on
   the forge with the forge CLI and set `origin` to it.

Check then goes on as for an existing project, except that the default branch
does not exist on `origin` yet: the first push in Hand over creates it.

### Starter files

Add these in Adapt, never in a job. They are all project-owned.

- **The checks script** `factory/checks.sh` for the chosen stack, replacing
  the placeholder that Copy wrote. It follows the checks script's contract
  below and passes on the starter project. It runs each step only when that
  step's config file exists, so later jobs can add a linter or tests without
  changing the protected script. Start from this stack-independent skeleton:
  replace each `*_CONFIG` with the file that configures the step and each
  `*_COMMAND` with the stack's command, and drop the steps the stack lacks.

  ```sh
  #!/usr/bin/env bash
  # The project checks. The Gate runs this script in each job's workspace.
  set -euo pipefail

  mode="${FACTORY_CHECKS:-full}"            # fast or full; unset is full
  failed_tests="${FACTORY_FAILED_TESTS:-}"  # failing test names go here
  unset FACTORY_FAILED_TESTS                # before any project step

  case "$mode" in
    fast | full) ;;
    *) echo "checks: FACTORY_CHECKS is $mode, not fast or full" >&2; exit 2 ;;
  esac

  # run_if <config file> <command...>: run a step only when its config file
  # exists, so a job adds a step by adding its config.
  run_if() {
    local config="$1"
    shift
    if [ -e "$config" ]; then
      echo "== $*"
      "$@"
    fi
  }

  run_if INSTALL_CONFIG INSTALL_COMMAND
  run_if LINT_CONFIG LINT_COMMAND
  run_if TYPECHECK_CONFIG TYPECHECK_COMMAND
  if [ "$mode" = full ]; then
    run_if BUILD_CONFIG BUILD_COMMAND   # the slowest steps run in full only
  fi
  # The test step comes last. When "$failed_tests" is set, it may list its
  # failing tests there, one name per line.
  run_if TEST_CONFIG TEST_COMMAND
  ```

- **A minimal scaffold** for the stack with one smoke test, so the checks pass
  and test something from the first commit.
- **The agent guide** `AGENTS.md`: the stack, the fresh-checkout setup, the
  validation commands, the Software factory section that Adapt describes, and
  the dev-server command when the app has pages. Also the host's guide file
  that points at it, as the adapter's install notes say.
- **The local intake additions** `factory/local/intake.md`, from the user's
  description: what the app is for and what does not belong.
- **The ignore and attributes lines**: the six ignore lines in `.gitignore`
  and the line-ending line in `.gitattributes` that Adapt requires.

### After the push

Hand over commits and, once the user approves, pushes. That push creates the
base branch on `origin`. Then:

- Confirm that the pushed base branch is the commit you checked:
  `git ls-remote origin refs/heads/main` prints the same SHA as
  `git rev-parse HEAD`.
- The checks pass on that commit, with a clean working tree:
  `bash factory/checks.sh`.
- The queue command runs: `python3 -B factory/bin/factory_ledger.py queue`.
- **Seed the queue**: offer the user a first few issues cut from the
  description. Each issue is one PR and useful on its own. File them only when
  the user agrees, each with `python3 -B factory/bin/factory_ledger.py request`
  (the title line and then the body on standard input).

## Check

Confirm each prerequisite before you copy anything. When one fails, tell the
user what is missing and stop.

- The project is a git repository whose `origin` is on the forge.
- The forge CLI is signed in as a user who can push and manage labels.
- The default branch exists on `origin`. For a new project it doesn't exist
  yet: the Hand over push creates it.
- The host has a shipped adapter: a folder under `factory/hosts/` in the
  factory's source.
- The host and the language runtime meet the minimum versions: Python 3.10 or
  later, and the host version the adapter's install notes give.
- When the project's changes show up on a page: the browser backend
  `agent-browser` is on `PATH`. The builder and the UI and UX reviewers look
  at pages through it.

None of these may exist in the project yet: a shipped path (a path listed in
`factory/manifest.txt`), the checks script `factory/checks.sh` or the upstream
pin `factory/UPSTREAM`. If one does, show the user the clash and ask how to go
on. Never overwrite it.

The one exception is the host permission settings file. When the project
already has one, the factory's allowlist entries are merged into it, not
overwritten: the project's own entries and keys stay as they are.

## Copy

Clone the factory's source to a temporary folder outside the project, then run
the copy tool from that clone, with the project root as the working directory:

```sh
python3 -B <source clone>/factory/bin/factory_install.py [--from URL] [--ref REF]
```

`factory_install.py` fetches `--ref` (default `main`) from `--from` (default
the factory's source) into the project, with no tags, and resolves it to one
commit. From that one commit it copies every path in `factory/manifest.txt`,
skipping blank lines and `#` comments, byte for byte and with the executable
bit of the source. Shipped files are copied unchanged: every bit of tailoring
goes in project-owned files (Adapt).

- An existing permission settings file gains only the allowlist entries it
  lacks (`merged <path>`); every other byte stays.
- It adds the placeholder checks script `factory/checks.sh`, which fails until
  you replace it.
- It creates and stages an empty `factory/local/.gitkeep` when that file is
  missing, so the folder for local agent additions always exists. The file is
  created, not shipped; an existing one stays as it is.
- Last, it writes the upstream pin `factory/UPSTREAM`: the full 40-character
  SHA of the copied commit.

It refuses (exit 2), and writes no file and no pin, when a manifest path is
unsafe: outside the host folder and the factory folder, absolute, with a
backslash, a drive letter, an empty, `.` or `..` component, a `.git`
component or an 8.3 short name, project-owned, or not a regular file. It also
refuses a missing manifest, a failed fetch, a bad `--ref`, a permission
settings file it can't append to and a `factory/local` that is not a folder. When a shipped path, the checks script or
the pin already exists, it prints `clash <path>` for each one, exits 1 and
writes nothing: show the clashes to the user and ask.

The tool stages the files it adds but never commits, pushes or calls the
forge. Remove the temporary clone when the install is done.

## Adapt

Tailor the project-owned files only. Never change a shipped file.

- **The checks script** `factory/checks.sh`: replace the placeholder with the
  project's real install, lint, typecheck, test and build commands. It runs
  non-interactively, rewrites nothing (no formatter in write mode, no lint
  `--fix`) and fails on any failure. Follow the checks script's contract
  below.
- **The local config** `factory/config.local.json`: only the keys that differ
  from `factory/config.json`, such as `base_branch`, a `merge_method` the
  repository allows, `ports`, extra `protected_paths`, and `host` and `models`
  when they differ from the defaults. After a change to `host` or `models`,
  run a fresh render of the definitions:
  `python3 -B factory/bin/factory_render.py`.
- **Local agent additions** `factory/local/<agent>.md`: only where there is
  something project-specific to say to that agent.
- **The agent guide** (the project instructions file the host reads, named in
  the adapter's install notes): fresh-checkout setup, how to start the dev
  server on a given port, the validation commands, and a short Software
  factory section. That section says each job works in its own workspace
  under `.worktrees/`, so tools which don't read the ignore file must exclude
  `.worktrees/` in their own config.
- **The ignore entries**: add these six lines to `.gitignore`:

  ```gitignore
  /factory/jobs/
  /.worktrees/
  /factory/limits.json
  /factory/resume.off
  /factory/health/diagnoses/
  /factory/logs/
  ```

  They are the job folders, the workspaces, the limits snapshot, the restart
  off-switch, the diagnoses and the unattended runner's logs folder. When an
  earlier rule hides the tools folder (a `bin/` rule, for example), also add
  `!/factory/bin/`.
- **The labels**: create the three labels on the forge, as named under
  `labels` in `factory/config.json`: `factory` (the queue),
  `factory:needs-info` and `factory:needs-human`.
- **The rerun script** `factory/rerun.sh` (optional): add it only when the
  project's test runner can rerun tests by name. Follow the rerun script's
  contract below.
- **Line endings**: keep the shell scripts and factory tools LF through the
  project's `.gitattributes`, for example `/factory/** text eol=lf`.

## Verify

Run each check and fix what fails before you hand over.

- The checks pass on the current branch: `bash factory/checks.sh`.
- The queue command runs: `python3 -B factory/bin/factory_ledger.py queue`.
- The portable definitions are valid:
  `python3 -B factory/bin/factory_contract.py`.
- The rendered files are up to date:
  `python3 -B factory/bin/factory_render.py --check`.
- The config files are valid JSON: `factory/config.json`,
  `factory/config.local.json` when it exists, and the host permission settings.
- The shipped portable definitions are unchanged from the source:
  `git diff --exit-code $(cat factory/UPSTREAM) -- factory/agents` prints
  nothing, or an equivalent comparison with the source clone.
- The ignore rules work as intended: `git check-ignore` matches a path under
  each of the six ignored folders and files, for example
  `git check-ignore -v factory/jobs/x .worktrees/x factory/logs/x`.
- Every shipped file is committable, so none is ignored:
  `git check-ignore` on each path in `factory/manifest.txt` prints nothing.
- The pin `factory/UPSTREAM` is a 40-character hex SHA and a newline.
- When the project's changes show up on a page, the browser backend runs:
  `agent-browser --version`. Without it the builder can't check a criterion
  on a page, and the UI and UX reviewers can't look at pages: they write
  `LOOKED AT: nothing (<reason>)` and ask for CHANGES on every page-facing
  change.

## Hand over

Commit the install on the user's current branch, show the user the diff, and
ask before pushing. Push only when the user agrees: jobs branch from the
remote base branch, so the install must be there before the first job.

Then tell the user:

- **How to start**: label an issue `factory` and run `/factory run` in the
  host. Each labeled issue goes through intake, spec, build, gate, review and
  approve, with one PR per issue.
- **How approval works**: the Approver merges a PR it approves, or escalates
  it to a human with the `factory:needs-human` label. Humans approve by merging
  the PR themselves.
- **Start with concurrency 1**: keep `concurrency` at 1 until a few jobs have
  run end to end, then raise it in `factory/config.local.json`.
- **The limits recorder**: how to turn on the adapter's limits recorder in
  their own host settings, as the adapter's install notes say. Never edit
  their host settings for them.
- **The restart**: after a usage limit, the orchestrator books one
  `/factory run` for just after the limit resets, on a host that can schedule
  a prompt. The booking lives only in the open session. The restart
  off-switch is the file `factory/resume.off`: while it exists, nothing is
  booked and the unattended runner starts no run.
- **The unattended runner** (026): for runs with no session open, schedule
  `python3 -B factory/bin/factory_unattended.py` in the operating system's
  scheduler (hourly, for example), in the project root. It is unavailable on a
  host without a headless run (H13).
- **The missing host capabilities**: read `capabilities` in the active
  adapter's `adapter.json`, and name each optional capability (H6 to H13) the
  host lacks and what it costs:
  - H6 (resume a finished agent): the builder loses its context between
    rounds.
  - H7 (a finish hook): no builder nudge; the Gate still decides.
  - H8 (agent-run records): cost is `n/a`, there are no agent-run rows, and
    health has no run data.
  - H9 (usage-limit data): the restart falls back to 5 hours from now, and the
    dashboard shows no limits.
  - H10 (scheduled prompts): no automatic restart after a usage limit.
  - H11 (a permission allowlist): unattended runs stop on permission prompts.
  - H12 (tracked background shell tasks): agents start dev servers the host's
    way and stop only their own, by PID.
  - H13 (a headless run): no unattended runner, so scheduling is unavailable.

## The permission allowlist

The host permission settings file holds the factory's allowlist, so runs
don't stop on permission prompts. It allows, without prompting, exactly:

- version control (git);
- the forge's issue, PR and label commands;
- every factory tool (`python3 -B factory/bin/factory_*.py` and
  `python -B factory/bin/factory_*.py`);
- the project checks (`bash factory/checks.sh`);
- `cat`, `head` and `ls`;
- the tool classes `read`, `search`, `edit`, `write`, `agent` and `message`.

Any other command still prompts, including the forge's other commands (its raw
API, secrets, deleting repositories). The factory never skips permissions: it
uses no permission-skipping flag or mode.

Warning: the allowlist applies to every session in the repository, not only to
the factory's agents. It is not a sandbox: an allowed command can do anything
that command can do.

On a host without a permission allowlist (H11), unattended runs stop on
permission prompts.

## Shipped and project-owned files

These rules hold for every project and for everyone who changes the factory.

- **Shipped files** are the paths in `factory/manifest.txt`. The updater
  replaces them on update, so never tailor them.
- **Project-owned files** are never touched by an update:
  `factory/checks.sh`, `factory/rerun.sh`, `factory/metrics.sh`,
  `factory/config.local.json`, `factory/local/`, `factory/UPSTREAM`, the agent
  guide and `.gitignore`.
- **The host permission settings** stay one file, which a human merges by
  hand when it changes upstream, besides the allowlist entries an update adds
  itself.
- **The rendered host files** are shipped. They are generated from the
  portable definitions in `factory/agents/`, so nobody edits them by hand:
  change the definition (upstream) or a local addition, and render again.
- **Local config and local additions** (`factory/config.local.json` and
  `factory/local/`) change the factory just by existing. Only a human creates
  or edits them, in a direct commit to the base branch, never in a job.
- **Tests** must not be added to `protected_paths`: jobs must be able to add
  and change them.
- **Line endings**: shell scripts and factory tools keep LF line endings on
  every platform, enforced through the repository attributes
  (`.gitattributes`), so they run from a POSIX shell on Windows too.

### The checks script's contract

The Gate runs `factory/checks.sh` in each job's workspace.

- It reads `FACTORY_CHECKS` as `fast` or `full`. When it is unset, as it is
  outside the factory, it treats it as `full`. In `fast` it skips only the
  slowest checks.
- With `gate_checks_mode: "auto"` in the config, the Gate leaves
  `FACTORY_CHECKS` unset and the script decides the mode itself. The project
  owns the risk of its skip rule.
- It may write the names of its failing tests, one per line, to the file
  named in `FACTORY_FAILED_TESTS`, which it reads as empty when unset. It
  writes them only when every other step ran and passed.
- It keeps that path and removes the variable (`unset FACTORY_FAILED_TESTS`)
  before running project code, so the branch's tests can't write to the file.
- With `test_changes.run_base_tests` in the config, the checks also run in a
  fresh temporary worktree, so they must work from a clean checkout, with no
  untracked installs such as a package folder.

### The rerun script's contract

The optional `factory/rerun.sh` reruns failing tests by name, so a flaky test
doesn't fail the Gate.

- It gets the test names as arguments and its own `FACTORY_FAILED_TESTS` file.
- It writes the names of the tests that still fail to that file, and exits
  non-zero when any does.
- It is gate-protected, so it is added in a direct commit to the base branch,
  never in a job.

### Writing a changelog entry

A change that projects must act on gets an entry in the factory's changelog.
Head a new entry with the placeholder `## #PRNUM: <title>`; the factory puts
in the PR number when it opens the PR.

- `### Applied steps`, for a step that only adds an allowlist entry or an
  ignore line. The updater makes these steps itself. Give each step one line,
  in exactly one of these forms:
  - ``- allow `<entry>` ``
  - ``- gitignore `<line>` ``
- `### Manual steps`, for everything else: one line per step that a human
  makes.
