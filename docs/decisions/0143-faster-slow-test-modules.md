# 0143: Build the git-heavy test modules' fixtures once and split the largest modules

## Context

Issue #143 asks to speed up the six slowest test modules (`test_update`,
`test_gate`, `test_next`, `test_ledger_merge`, `test_ledger`,
`test_install`) without losing coverage: no module over 60 seconds, and the
serial suite at most half its time. Every round runs the suite twice, so its
time is paid twice.

The first build met the 60-second limit but cut the serial suite by about a
third, not by half. The human's feedback then accepted that result and
dropped the serial target, and asked for two more means: turn off git's
automatic maintenance and garbage collection in the fixture repositories, and
use the same template helper in all the git-heavy test modules.

Measured before any change, almost all of these modules' time is git
processes: each git call costs about 12 to 20 ms on the build machine, a push
or fetch 50 to 150 ms. Python itself is a few percent. The time splits into:

- **per-test repository setup**: `git init`, four `git config` calls per
  repository, a seed commit, a push, a clone and a `git worktree add`, about
  20 git calls in every test of `test_gate`, `test_next` and
  `test_ledger_merge`, and about 12 in `test_update` and `test_install`;
- **per-file fixture commits**: one `git hash-object` and one
  `git update-index` per file in `test_update`, `test_install` and the Gate's
  staged commits;
- **the tools under test**, which run git themselves (the updater about 40
  calls per run, the Gate about 20) and run the fixture checks scripts;
- **waits**: two credential tests fetch from `https://...@127.0.0.1:9`, a
  closed port that Windows takes about 2 seconds to refuse; the 0.5 s sleep in
  `test_a_second_move_waits_for_the_lock` is what that test checks.

## Decision

1. **A shared template helper, `tests/repo_template.py`.** A test's setUp
   calls `from_template(self, self.make_repos)`: the first test of the class
   runs `make_repos` once into a class temporary folder (removed by a class
   cleanup), and every test gets its own copy of that folder. The attributes
   `make_repos` sets are set on each test with their paths moved into the
   test's folder. A `key` gives a class several templates (the Ledger's
   `make_repos(changelog, ahead)`, the Gate's upstream per changelog pair).
2. **The copy points git's absolute paths at the copy.** Git writes absolute
   paths into a repository's `config` (remote URLs), a linked worktree's
   `.git` file and the main repository's `worktrees/<name>/gitdir`. The copy
   rewrites exactly those files, in the three forms git uses (native, forward
   slashes, and the config file's escaped backslashes), so a copy's pushes
   and fetches reach only its own origin. The rewrite opens the file in place,
   because Windows refuses to replace the hidden `.git` file. Hook samples are
   not copied.
3. **`stage_index` writes many index entries in two git calls**
   (`hash-object -w --no-filters --stdin-paths`, then
   `update-index --add -z --index-info`): the same blobs, modes and paths as
   one `hash-object` and one `update-index --cacheinfo` per file. Fixture
   commits that wrote files one `git add` at a time now add them in one call.
4. **Port 0 instead of port 9** in the two credential tests: the fetch still
   fails with the redacted URL in the error, at once instead of after the
   operating system's retries.
5. **Splits by user story**, keeping every test name and the class fixture:
   `test_update` keeps User Story 1 and the fixture class `UpdateFixture`;
   User Story 2 moves to `test_update_steps` (`StepsTest`: manual steps,
   local rules, refusals) and `test_update_applied` (`AppliedTest`: the
   settings and `.gitignore` edits), because User Story 2 alone took over
   60 seconds while the machine was busy; User Story 3 moves to
   `test_update_check` (`CheckTest`). `test_gate` keeps User Stories 1 to 5
   and the fixture class `GateFixture`; User Story 6 moves to
   `test_gate_update` (`GateUpdateTest`). The fixture classes hold no test,
   so importing them runs nothing twice. Every name other modules import
   (`changelog`, `entry`, `MergeForge`, the Ledger test names) stays where it
   was.
6. **No automatic maintenance in the fixture repositories** (after the
   feedback). `no_maintenance(repo)` in `tests/repo_template.py` sets
   `maintenance.auto=false` and `receive.autogc=false`. Without them git
   starts a maintenance process after each commit, fetch and merge, and
   garbage collection in a repository that receives a push: about 20 ms per
   commit and push on the build machine. Every fixture repository of the
   git-heavy modules gets it: each configure helper calls it, and each bare
   origin that receives pushes calls it after `git init`. The settings live in
   the repository's config, so the tools under test run with them too; they
   change no result, only which background processes git starts. A bare
   repository that only serves fetches (the eval upstreams) runs no
   maintenance and is left as it is. The one-off repositories of a single test
   in `test_route` and `test_ledger_feedback` are left too: setting two
   options there costs more git calls than it saves.
7. **The template in all the git-heavy modules** (after the feedback):
   `test_ledger_create`, `test_ledger_workspaces`, `test_unattended`,
   `test_spec_governance`, `test_eval_cases`, `test_eval_prepare`,
   `test_eval_grade`, `test_rules`, `test_diagnosis` (its `ApplyTest`) and
   `test_ledger_queue` build their repositories in a `make_repos` that
   `from_template` runs once per class. A repository a single test makes (a
   second clone, a fresh repository, an upstream for a fetch test) stays in
   that test.
8. **Not done.** Caching each updater scenario as its own template made
   `test_update` slower (most scenarios are used once, so each one paid its
   build plus a copy). `factory/checks.sh` is protected, so the builder did
   not change its `SLOW` list (a human has since added the split modules).

## Consequences

- Each module of the suite runs in under 60 seconds on its own; the measured
  times are in the job's build report.
- The serial suite does not drop by half: the tools under test still start
  the same git processes, which the tests check. The human accepted that and
  dropped the serial target.
- A test class whose `make_repos` read per-test state would share one build
  across its tests; the helper's docstring says `make_repos` may read only
  what setUp sets the same way for every test.
- A new test module that builds git repositories should build them with
  `from_template` and turn off maintenance with `no_maintenance`.
