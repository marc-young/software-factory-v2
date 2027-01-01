# Feature Specification: Install

**Feature Branch**: `022-install`
**Created**: 2026-11-27
**Status**: Draft
**Depends on**: all shipped specs
**Governs**: `factory/bin/factory_install.py`, `factory/INSTALL.md`

## User Scenarios & Testing *(mandatory)*

### User Story 1 - An agent installs the factory from one prompt (Priority: P1)

The user pastes one prompt into their host, pointing at the factory's source.
The installing agent follows the install guide: it checks the project, copies
the shipped files from one commit, adapts the project-owned files, verifies,
and hands over.

**Independent Test**: run the documented copy procedure against a fixture
manifest, including paths with spaces and unsafe paths.

**Acceptance Scenarios**:

1. **Check**: the project is a git repository whose `origin` is on the forge;
   the forge CLI is signed in as a user who can push and manage labels; the
   default branch exists on `origin` (for a new project, US3, the Hand over
   push creates it); the host has a shipped adapter (024), and
   the host and the language runtime meet the minimum versions; and, when the
   project's changes show up on a page, the browser backend (`agent-browser`,
   014 US5, which the builder and the UI and UX reviewers look through) is on
   `PATH`. No shipped path, checks script or upstream pin
   already exists. If one does, the agent shows the clash and asks. An existing
   permission settings file has the factory's allowlist entries merged in, not
   overwritten.
2. **Copy**: every manifest path (skipping blanks and `#` comments) comes from
   one resolved commit, unchanged, plus the placeholder checks script and,
   when it is missing, an empty `factory/local/.gitkeep`, staged, so the folder
   for local agent additions always exists. That file is created, not shipped:
   `factory/local/` is project-owned. An existing one stays as it is and is no
   clash. The copy stops, and writes no upstream pin, on a path outside the
   host folder and the factory folder or with an unsafe component, and on a
   `factory/local` that is not a folder. The pin holds the full 40-character
   SHA.
3. **Adapt** (project-owned only, never a shipped file): the project checks
   script with the project's real install, lint, typecheck, test and build
   commands (non-interactive, rewriting nothing, failing on any failure); the
   local config, only with the keys that differ (base branch, merge method the
   repo allows, ports, extra protected paths, and `host` and `models` when they
   differ from the defaults, followed by a fresh render of the definitions); local agent additions only where
   there is something to say; the agent guide (fresh-checkout setup, the dev
   server on a given port, the validation commands, and a short Software
   factory section, including that tools which don't read the ignore file must
   exclude the workspace folder); the six ignore entries (job folders,
   workspaces, limits snapshot, restart off-switch, diagnoses, the unattended
   runner's logs folder), plus an un-ignore line for the tools folder when an
   earlier rule hides it; and the three labels. The optional rerun script
   (005 US5) is project-owned, and added only when the project's test runner
   can rerun tests by name.
4. **Verify**: the checks pass on the current branch; the queue command runs;
   portable definitions are valid and the rendered files are up to date (024
   US1); config files are valid JSON; shipped portable definitions are
   unchanged from the source; the ignore rules work as intended;
   every shipped file is committable; the pin is a 40-character hex SHA; and,
   when the project's changes show up on a page, the browser backend runs
   (`agent-browser --version`). Without it the builder can't check a criterion
   on a page (013 US2.3), and the UI and UX reviewers can't look at pages:
   they write `LOOKED AT: nothing (<reason>)` and ask for CHANGES on every
   page-facing change (014 US4.3).
5. **Hand over**: commit on the user's current branch, show the diff, and ask
   before pushing (jobs branch from the remote base, so the install must be
   there first). Tell the user how to start, how approval works, to start with
   concurrency 1, how to turn on the adapter's limits recorder (on Claude Code,
   the status line) without editing their host settings for them, how the
   restart works, how to schedule the unattended runner (026) if they want
   runs with no session open, and which optional host capabilities (024)
   their host lacks and what that costs them.

---

### User Story 2 - Unattended runs don't stall on permission prompts (Priority: P1)

**Acceptance Scenarios**:

1. **Given** the shipped permission settings (the active adapter's allowlist
   file, 024 US4.4), **Then** they allow without prompting exactly: version
   control; the forge's issue, PR and label commands; every factory tool; the
   project checks; `cat`, `head` and `ls`; and the tool classes `read`,
   `search`, `edit`, `write`, `agent` and `message`. Other
   forge commands (such as the raw API, secrets or deleting repositories) are
   not allowed.
2. **Given** a command outside the list, **Then** it still prompts. The
   factory never skips permissions.
3. **Given** the docs, **Then** they warn that the allowlist applies to every
   session in the repo, and that it is not a sandbox.
4. **Given** a host without a permission allowlist (024 H11), **Then** the
   guide says that unattended runs will stop on permission prompts.

---

### User Story 3 - An agent sets up a new project from an empty folder (Priority: P2)

The user starts from an empty folder, or a git repository with no commits. The
install guide's New project section, which comes directly before Check, sets
up git and the forge repository, asks the user a short fixed list of
questions, adds the project-owned starter files in Adapt, and after the Hand
over push checks the pushed base branch and offers to seed the queue.

**Independent Test**: read the guide's New project section, and run its
checks-script skeleton with bash in an empty temporary folder.

**Acceptance Scenarios**:

1. **Given** an empty folder or a repository with no commits, **Then** the
   guide's opening says to follow the New project path first, and the agent
   asks the user only: a short description of the app; the stack, or approval
   of a stack it proposes from the description; the repository name and
   visibility; approval before the push; and agreement before filing the first
   issues. The stop-and-ask points of the other steps still apply.
2. **Bootstrap**: the agent confirms that the forge CLI is signed in before it
   creates anything, runs `git init` when there is no repository, names the
   first branch after `base_branch` in the shipped config (`main`), and, after
   the user agrees to the name and visibility, creates the repository on the
   forge with the forge CLI and sets `origin` to it. Check then goes on as for
   an existing project, except that the Hand over push creates the default
   branch.
3. **Starter files**, added in Adapt and never in a job, all project-owned:
   the checks script for the chosen stack, replacing the placeholder, which
   follows the checks script's contract, passes on the starter project and
   runs each step only when that step's config file exists; a minimal scaffold
   with one smoke test; the agent guide (the stack, fresh-checkout setup,
   validation commands, the Software factory section, and the dev-server
   command when the app has pages) and the host's guide file that points at
   it; the local intake additions (what the app is for and what does not
   belong); and the six ignore lines and the line-ending attributes line.
4. **Given** the guide's checks-script skeleton (the New project section's one
   fenced `sh` block), **Then** it starts with `#!/usr/bin/env bash` and
   `set -euo pipefail`, reads the mode as `${FACTORY_CHECKS:-full}`, keeps the
   `FACTORY_FAILED_TESTS` path in a variable and unsets the variable before
   any project step, and has at least one step that runs only when its config
   file exists. Run unchanged with bash in an empty folder, with or without
   `FACTORY_CHECKS=fast` and a `FACTORY_FAILED_TESTS` file, it exits 0 and
   leaves the folder empty, apart from that file, which is missing or empty.
5. **After the push**: the agent confirms that the pushed base branch is the
   checked commit (`git ls-remote origin refs/heads/main` prints the same SHA
   as `git rev-parse HEAD`), that the checks pass on it with a clean working
   tree, and that the queue command runs. It then offers the user a first few
   issues cut from the description, each one PR and useful on its own, and
   files them with the Ledger's `request` command only when the user agrees.

## Requirements *(mandatory)*

- **FR-001**: Installing MUST copy shipped files unchanged. All tailoring goes
  in project-owned files.
- **FR-002**: The install guide MUST state which files are shipped (replaced on
  update), which are project-owned (never touched by an update), and that the
  host permission settings stay one file that a human merges by hand. The
  rendered host files are shipped, and are generated from the portable
  definitions, so nobody edits them by hand.
- **FR-003**: The docs MUST say that local config and local additions change
  the factory just by existing, so only a human creates or edits them, in a
  direct commit to the base branch. Tests must not be added to
  `protected_paths`.
- **FR-004**: The guide MUST tell contributors how to write a changelog entry
  that needs a step in projects: `### Applied steps`, one line per step in
  exactly the form ``- allow `<entry>` `` or ``- gitignore `<line>` ``, for a
  step that only adds an allowlist entry or an ignore line; `### Manual steps`
  for everything else; and the `## #PRNUM:` placeholder heading (021 FR-009).
- **FR-006**: The guide MUST state the checks script's contract with the Gate
  (005): it reads `FACTORY_CHECKS` as `fast` or `full`, treating it as `full`
  when unset (as it is outside the factory), and in `fast` skips only the
  slowest checks; with `gate_checks_mode: "auto"` it decides the mode itself,
  and the project owns the risk of its skip rule. It may write its failing
  tests' names to the file named in `FACTORY_FAILED_TESTS`, which it reads
  as empty when unset, only when every other step ran and passed; it keeps
  the path and removes the variable before running project code, so the
  branch's tests can't write to it. With `test_changes.run_base_tests` (005
  US9), the checks must work from a clean checkout.
- **FR-007**: The guide MUST state the rerun script's contract (005 US5): it
  gets test names as arguments and its own `FACTORY_FAILED_TESTS` file, names
  the tests that still fail there, and exits non-zero when any does. It is
  gate-protected, so it is added in a direct commit to the base branch.
- **FR-005**: Shell scripts and factory tools MUST keep LF line endings on
  every platform (enforced through repository attributes), so that they run
  from a POSIX shell on Windows.

## Success Criteria *(mandatory)*

- **SC-001**: On a fresh project with working checks, the first labeled issue
  runs end to end with no manual step beyond the hand-over.
