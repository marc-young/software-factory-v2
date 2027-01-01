"""The Gate: the project checks decide the round (spec 005 User Stories 1, 2 and 4 to 9).

The Gate runs the main checkout's factory/checks.sh, never the workspace's
copy, with the job's workspace as the working directory: started with the
first bash on PATH (on Windows, never one inside %SystemRoot%\\System32), stdin
closed, stdout and stderr captured together and decoded as UTF-8 with
replacement.

The checks get a copy of the caller's environment in which only
FACTORY_CHECKS is decided by the Gate: full by default or with
gate_checks_mode "full", removed with gate_checks_mode "auto", whatever the
caller had set. One shared rule, checks_mode(caller, mode), decides it for
every caller: gate and merge get full (unset with auto), nudge always gets
fast and rerun always gets full. Any other gate_checks_mode is an
environment error, raised before git or the checks run.

Every run also sets FACTORY_FAILED_TESTS to the path of a new empty file in
the system temporary folder, whatever the caller had set. The checks may
write the names of their failing tests there, one per line. The Gate reads it
as UTF-8 with replacement, strips each line, skips blank lines and drops later
duplicates, then removes the file, whatever happened.

Flaky tests (US5): when the checks exit non-zero, no protected path changed,
they named 1 to 20 distinct tests and the main checkout has factory/rerun.sh,
the Gate reruns them with the main checkout's factory/rerun.sh (never the
workspace's), each test its own argument, in the same shell and workspace,
with FACTORY_CHECKS from checks_mode("rerun", ...) (always full) and its own
new FACTORY_FAILED_TESTS file. It tries at most 2 times, each time with only
the tests still failing. An attempt's named tests still fail and the others
passed; when it names none of its tests, they all passed on exit 0 and all
still fail otherwise. Names outside the attempt's tests are ignored.

It compares the branch with git merge-base origin/<base> HEAD,
listing changes with git diff --name-status --no-renames, so a rename counts
as a delete of the old path and an add of the new one.

Protected paths, each changed path counted once, in diff order:
- A branch that adds, modifies, deletes or renames a factory-owned file
  fails, even when the checks pass and whatever protected_paths says. Both
  paths of a rename count.
- The merged configuration's protected_paths are glob patterns in which `*`
  also matches `/`. Any change but an add to a matching path fails the
  branch, so a rename counts only its old path. A path that is factory-owned
  too is reported as factory-owned.
- All matching ignores case on every OS: fnmatchcase on case-folded strings
  for patterns, exact paths and folder prefixes for factory-owned files.

The applied-step allowance (User Story 6): an update branch may append to the
permission settings exactly the `allow` applied steps of upstream's changelog.
It is considered only when the branch changes both factory/UPSTREAM and the
permission settings, each by its exact path; otherwise nothing is fetched and
the file is factory-owned as above. The Gate takes nothing from the branch on
trust. It reads the new pin (factory/UPSTREAM at HEAD, a full 40-character
SHA) and the old pin (at the merge base, hex) from git objects, fetches main
from upstream_url (the main checkout's merged configuration, else
factory_config's DEFAULT_UPSTREAM, which the updater uses too) with
git fetch --no-tags --quiet <url> main,
checks that the new pin is FETCH_HEAD or an ancestor of it and that the old
pin resolves to a commit, and parses CHANGELOG.md at both pins with the
updater's own parser, factory_changelog. The allowed values are the `allow`
steps of the new entries. Both versions of the file must be regular files,
UTF-8 JSON objects with no duplicate key, permissions an object and
permissions.allow a list. HEAD's list must be the base's list plus at least
one appended allowed value, none twice or already present, and everything
else must be equal as strictly typed JSON (true is not 1, 1 is not 1.0; key
order and whitespace don't count). Creating permissions or allow to hold the
entries is allowed. Then the file is no hit, and the record says so:

    ## Summary:         - <file> only adds upstream's applied steps (upstream <short>).
    ## Protected paths: allowed: <file> adds `<a>`, `<b>` (applied steps from upstream <short>)

When it was considered and doesn't apply, every failure (git, fetch, decode,
JSON or the change itself) is a reason, never an error, and the hit reads
- <status> <file>: factory-owned (no applied-step allowance: <reason>).

The new-tool allowance (User Story 7): a branch that is not an update branch
may append to the permission settings exactly the allowlist entries for the
factory/bin/factory_<name>.py files it adds. It is considered only when the
branch changes the permission settings by their exact path, doesn't change
factory/UPSTREAM, and adds (status A) at least one path matching
factory/bin/factory_<name>.py, case-sensitive, where <name> is one or more
ASCII letters, digits and underscores (so no wildcard, space, colon or line
break reaches an entry or the record); otherwise the file is judged as above. The Gate derives the allowed entries
itself: every template in the loaded adapter's render.permissions_tool_entries
(a non-empty list of distinct strings, each with {path} exactly once), with
{path} replaced by every added tool path. The adapter is the one loaded from
the hosts folder, never the workspace, and nothing else the branch wrote is
read for the list. A branch that deletes any factory/bin/factory_*.py
(a rename too) gets no allowance. Both versions of the file must pass the US6
checks, HEAD's list must be the base's list with every derived entry
appended, in any order, each once and none already present, and everything
else must be equal as strictly typed JSON, as in US6. Then the file is no
hit, and the record says so:

    ## Summary:         - <file> only adds the allowlist entries for the new tools `<p>`.
    ## Protected paths: allowed: <file> adds `<a>`, `<b>` (entries for the new tools `<p>`)

When it was considered and doesn't apply, the hit reads
- <status> <file>: factory-owned (no new-tool allowance: <reason>).

The verdict is PASS only when no protected path changed and the checks exit
0 or every test they named passed on a rerun (a flaky pass).

Test changes (User Story 8): the optional setting test_changes is an object
with the keys paths (an array of glob patterns), test (a regular expression
whose group 1 is a test's name), skip and assertion (regular expressions), and
optionally run_base_tests (a boolean, default false; User Story 9). A present
value that isn't that, null included, or a regex that doesn't compile, is an
environment error (exit 2, nothing written), raised before the checks run. The compared files are the branch's changed paths that
match a paths pattern (as protected_paths match). Both sides, at the merge base
and at HEAD, come from git objects, never the working tree, read as UTF-8 with
replacement, CRLF as LF; a side that is no blob has no lines. Each regex is
searched in one line at a time, so a line counts once. The record lists, in
this order: each compared file deleted, or changed other than by an add; each
test name with fewer definition lines, over all compared files, at HEAD; each
file on both sides with more skip lines; and each with fewer assertion lines.
It is information only: it changes no verdict, reason, printed line or exit
code.

Base tests (User Story 9): with run_base_tests, a round's run (never a
merge-time run) whose checks passed (exit 0 or a flaky pass) and whose branch
modified or deleted a file matching paths runs the checks once more. It adds a
detached worktree of HEAD, in a folder named for the job id inside a new folder
in the system temporary folder, restores those files there from the merge base
(each path literally) and runs the main checkout's factory/checks.sh in it with
FACTORY_CHECKS=full in every gate_checks_mode, its own FACTORY_FAILED_TESTS
file and no reruns. The worktree, its folder and its registration are always
removed, and the job's workspace is never touched. So the checks must work from
a clean checkout: untracked installs are not there. The full output goes to
round-<N>/base-tests.log and the record ends with a ## Base tests section. A
worktree that can't be prepared, or a run that can't be started or saved, gives
the line Not run: <reason>. It changes no verdict, reason, printed line or exit
code.

    python3 -B factory_gate.py <job>

<job> is a job id or an issue number. The job's record must have a round of
1 or more, and round-<N>/ must exist. The Gate writes round-<N>/checks.log
(the first run's full output, then each rerun's output after a line
===== rerun <k>: <t1>, <t2> =====) and then round-<N>/checks.md,
overwriting both when the Gate runs again:

    GATE: PASS|FAIL
    COMMIT: <full sha of the workspace HEAD, read before the checks run>
    FLAKY: ["<test>", ...] (only on a flaky pass, in the order named)

    ## Summary
    - checks passed or failed, with the exit code and the seconds taken
    - Protected paths changed: <path> (factory-owned), <path> (pattern <p>)
      ..., or none
    - <file> only adds upstream's applied steps (upstream <short>). (US6 only)
    - <file> only adds the allowlist entries for the new tools <paths>. (US7 only)
    - the short commit
    - Flaky tests: <t1>, <t2> (passed after <n> rerun attempt(s)). (flaky only)
    - Test changes: <a> files modified or deleted, <b> tests removed, <c>
      files with more skip lines, <d> files with fewer assertion lines. (only
      with test_changes set, on one line)

    ## Protected paths
    - <status letter> <path>: factory-owned
    - <status letter> <path>: matches protected pattern <first pattern matched>
    allowed: <file> adds ... (US6 or US7, after any hits)
    (or None.)

    ## Test changes
    - deleted: <path>  or  - modified: <path>   (in diff order)
    - removed test: <name>
    - more skip lines: <path> (<before> -> <after>)
    - fewer assertion lines: <path> (<before> -> <after>)
    (or None., or Not configured. without test_changes)

    ## Reruns (when the Gate reran, or skipped over 20 named tests)
    Tests:
    - <test>: passed on rerun <k>|still failing|not rerun; first failure: <line>
    Attempts:
    - Rerun <k>: exit <code> after <s> seconds: <t1>, <t2>
    (or - None: <count> tests named, more than 20.)

    ## checks.sh
    the last 80 lines of the first run's output, in a fenced block

    ## Base tests (only when the base tests' run was due, US9)
    Restored from the merge base:
    - <path>   (in diff order)
    Exit <code> after <seconds> seconds.
    Failed tests:
    - <test>   (or the one line Failed tests: none named.)
    the last 80 lines of that run's output, in a fenced block
    (or only the line Not run: <reason>)

<line> is the first line of the first run's output containing the test name,
stripped and cut to 200 characters, or (not in the log).

It prints one line, starting GATE: PASS or GATE: FAIL and naming the record,
with the reasons for a FAIL (checks exited <code>; protected paths changed:
<paths>). A flaky pass prints
GATE: PASS (flaky: <t1>, <t2>; <n> rerun attempt(s)) <record>.
It never writes job.json and never moves the job. Exit codes: 0 pass, 1 fail,
2 usage or environment error (one line on stderr, nothing written).

A merge-time run (005 FR-007) is what the Ledger's merge (spec 007) calls
through merge_run() after it synced the branch with origin/<base>. It goes
through the same code path as a round's run, with FACTORY_CHECKS from
checks_mode("merge", ...), and writes round-<N>/merge-checks.log and
round-<N>/merge-checks.md instead, overwriting earlier ones. merge-checks.md
has the format above plus one ## Summary line after the commit:
"- Synced with origin/<base> before the merge." A merge-time run never writes
checks.md or checks.log.
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import fnmatch
import os
import json
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter, namedtuple
from pathlib import Path

import factory_changelog
import factory_config
import factory_hosts
import factory_jobs

TOOL = "factory_gate"
CHECKS = "factory/checks.sh"
RECORD = "checks.md"
LOG = "checks.log"
# 005 FR-007: the merge-time run's record and log, in the same round folder.
MERGE_RECORD = "merge-checks.md"
MERGE_LOG = "merge-checks.log"
TAIL = 80
# 005 FR-003: factory-owned files, relative to the repository root. The host
# permission settings come from the adapter (factory_owned_paths).
FACTORY_OWNED = (
    "factory/checks.sh",
    "factory/config.json",
    "factory/config.local.json",
    "factory/metrics.sh",
    "factory/rerun.sh",
)
FACTORY_OWNED_FOLDERS = ("factory/local",)
# 005 US4: who runs the checks, for the checks-mode rule (checks_mode).
CHECKS_CALLERS = ("gate", "merge", "nudge", "rerun")
CHECKS_VAR = "FACTORY_CHECKS"
# 005 US5: the failed-tests file, the rerun script and its limits.
FAILED_VAR = "FACTORY_FAILED_TESTS"
RERUN = "factory/rerun.sh"
RERUN_ATTEMPTS = 2
RERUN_LIMIT = 20
FIRST_FAILURE = 200
# 005 US6: the applied-step allowance fetches this upstream branch, and the new
# pin must be a full SHA on it. The pin, changelog and URL names are
# factory_config's, shared with the updater (ADR 0223).
UPSTREAM_BRANCH = "main"
FULL_SHA = re.compile(r"[0-9a-fA-F]{40}")
# 005 US7: the new-tool allowance's tool paths (case-sensitive; a name of letters,
# digits and underscores only, so no wildcard, space or line break reaches an
# entry), any deleted factory tool, and the adapter's entry templates, each
# holding the tool path's placeholder exactly once.
NEW_TOOL = re.compile(r"factory/bin/factory_[A-Za-z0-9_]+\.py")
ANY_TOOL = re.compile(r"factory/bin/factory_[^/]*\.py")
TOOL_ENTRIES = "permissions_tool_entries"
TOOL_PLACEHOLDER = "{path}"
# 005 US8: the optional setting that says what a test file and its lines are.
TEST_CHANGES = "test_changes"
TEST_CHANGES_KEYS = ("paths", "test", "skip", "assertion")
# 005 US9: the optional key of test_changes, and the base tests' log.
RUN_BASE_TESTS = "run_base_tests"
BASE_LOG = "base-tests.log"


class GateError(Exception):
    """A usage or environment error. Its message is the one line to print."""


def one_line(text):
    return factory_config.one_line(text)


# ---- factory-owned files -------------------------------------------------------

def permission_settings(adapter):
    """<host_folder>/<permissions_path> from the adapter's render declarations."""
    render = adapter.declarations.get("render")
    if not isinstance(render, dict):
        raise GateError(f"host adapter {adapter.name} has no render declarations")
    values = []
    for key in ("host_folder", "permissions_path"):
        value = render.get(key)
        if not isinstance(value, str) or not value:
            raise GateError(f"host adapter {adapter.name}: render.{key} must be a "
                            f"non-empty string")
        values.append(value)
    return "/".join(values)


def factory_owned_paths(permissions):
    """The exact factory-owned paths, and the folders owned with everything under them."""
    return FACTORY_OWNED + (permissions,), FACTORY_OWNED_FOLDERS


def is_factory_owned(path, permissions):
    """Exact files and folder prefixes, ignoring case (FR-005)."""
    files, folders = factory_owned_paths(permissions)
    path = path.casefold()
    return (any(path == f.casefold() for f in files)
            or any(path == f.casefold() or path.startswith(f.casefold() + "/") for f in folders))


def matching_pattern(path, patterns):
    """The first configured pattern matching path, or None.

    fnmatchcase on case-folded strings, so `*` also matches `/` and case is
    ignored on every OS (FR-005).
    """
    folded = path.casefold()
    for pattern in patterns:
        if fnmatch.fnmatchcase(folded, pattern.casefold()):
            return pattern
    return None


def protected_hits(changes, permissions, patterns):
    """[(status letter, path, pattern)] in diff order; pattern is None when factory-owned.

    Factory-owned paths count on any status. Configured patterns count on
    every status but an add, so a rename counts only its old path (FR-004).
    """
    hits = []
    for status, path in changes:
        if is_factory_owned(path, permissions):
            hits.append((status, path, None))
        elif status != "A":
            pattern = matching_pattern(path, patterns)
            if pattern is not None:
                hits.append((status, path, pattern))
    return hits


# ---- the job -----------------------------------------------------------------------

def job_round(job_dir, record):
    current = factory_jobs.round_number(record)
    if current is None:
        raise GateError(f"{job_dir.name}: no build round started (round is "
                        f"{factory_config.quote(record.get('round'))}); "
                        f"the Gate needs a round of 1 or more")
    folder = job_dir / f"round-{current}"
    if not folder.is_dir():
        raise GateError(f"{job_dir.name}: round-{current}/ does not exist in {job_dir.as_posix()}")
    return current, folder


def workspace_path(job_dir, record, project_root):
    value = record.get("workspace")
    if not isinstance(value, str) or not value:
        raise GateError(f"{job_dir.name}: the record names no workspace")
    path = Path(value)
    if not path.is_absolute():
        path = Path(project_root) / path
    if not path.is_dir():
        raise GateError(f"{job_dir.name}: workspace {path.as_posix()} does not exist")
    return path


# ---- git ---------------------------------------------------------------------------

def branch_changes(workspace, base):
    """(HEAD, merge base, [(status letter, path)]) for the branch since origin/<base>."""
    ref = f"refs/remotes/{factory_jobs.REMOTE}/{base}"
    code, _ = factory_jobs.git(workspace, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}",
                               check=False)
    if code != 0:
        raise GateError(f"workspace {workspace.as_posix()} has no "
                        f"{factory_jobs.REMOTE}/{base}")
    head = factory_jobs.head_commit(workspace)
    merge_base = factory_jobs.git_text(workspace, "merge-base", ref, "HEAD")
    if not merge_base:
        raise GateError(f"no merge base of {factory_jobs.REMOTE}/{base} and HEAD in "
                        f"{workspace.as_posix()}")
    _, out = factory_jobs.git(workspace, "diff", "--name-status", "--no-renames", "-z",
                              merge_base, "HEAD")
    fields = out.decode("utf-8", "replace").split("\0")
    changes = [(fields[i][:1], fields[i + 1]) for i in range(0, len(fields) - 1, 2)]
    return head, merge_base, changes


# ---- test changes (US8) ------------------------------------------------------------

# test, skip and assertion are compiled patterns.
TestSettings = namedtuple("TestSettings", TEST_CHANGES_KEYS + (RUN_BASE_TESTS,))
# lines is the ## Test changes body; paths are the modified or deleted test
# files, in diff order; the rest are ## Summary counts.
TestChanges = namedtuple("TestChanges", "lines paths removed skips assertions")


def test_settings(config):
    """The checked test_changes setting, or None when absent; raise GateError otherwise."""
    if TEST_CHANGES not in config:
        return None
    value = config[TEST_CHANGES]
    if not isinstance(value, dict) or set(value) - {RUN_BASE_TESTS} != set(TEST_CHANGES_KEYS):
        raise GateError(f"{TEST_CHANGES} must be an object with the keys "
                        f"{', '.join(TEST_CHANGES_KEYS)} and optionally {RUN_BASE_TESTS}, "
                        f"found {factory_config.quote(value)}")
    run_base_tests = value.get(RUN_BASE_TESTS, False)
    if not isinstance(run_base_tests, bool):
        raise GateError(f"{TEST_CHANGES}.{RUN_BASE_TESTS} must be true or false, found "
                        f"{factory_config.quote(run_base_tests)}")
    paths = value["paths"]
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise GateError(f"{TEST_CHANGES}.paths must be an array of strings, found "
                        f"{factory_config.quote(paths)}")
    patterns = {}
    for key in TEST_CHANGES_KEYS[1:]:
        if not isinstance(value[key], str):
            raise GateError(f"{TEST_CHANGES}.{key} must be a string, found "
                            f"{factory_config.quote(value[key])}")
        try:
            patterns[key] = re.compile(value[key])
        except (re.error, OverflowError, RecursionError) as e:
            raise GateError(one_line(f"{TEST_CHANGES}.{key} is not a regular expression: "
                                     f"{e}")) from None
    if not patterns["test"].groups:
        raise GateError(f"{TEST_CHANGES}.test needs a capture group for the test's name")
    return TestSettings(paths, run_base_tests=run_base_tests, **patterns)


def lines_at(workspace, commit, path):
    """The lines of path's blob at commit; none when it is missing or no blob."""
    code, out = factory_jobs.git(workspace, "cat-file", "blob", f"{commit}:{path}", check=False)
    return output_lines(out.decode("utf-8", "replace")) if code == 0 else []


def matching_lines(pattern, lines):
    return sum(1 for line in lines if pattern.search(line))


def test_names(pattern, lines):
    """The test name of each definition line."""
    matches = (pattern.search(line) for line in lines)
    return [m.group(1) for m in matches if m and m.group(1) is not None]


def compare_tests(workspace, merge_base, head, changes, settings):
    """What the branch changed in its test files, from git objects (US8)."""
    paths, files, skips, assertions = [], [], [], []
    before_names, after_names = Counter(), Counter()
    for status, path in changes:
        if matching_pattern(path, settings.paths) is None:
            continue
        before = lines_at(workspace, merge_base, path)
        after = lines_at(workspace, head, path)
        before_names.update(test_names(settings.test, before))
        after_names.update(test_names(settings.test, after))
        if status == "A":
            continue
        paths.append(path)
        files.append(f"- {'deleted' if status == 'D' else 'modified'}: {path}")
        if status == "D":
            continue
        old, new = matching_lines(settings.skip, before), matching_lines(settings.skip, after)
        if new > old:
            skips.append(f"- more skip lines: {path} ({old} -> {new})")
        old = matching_lines(settings.assertion, before)
        new = matching_lines(settings.assertion, after)
        if new < old:
            assertions.append(f"- fewer assertion lines: {path} ({old} -> {new})")
    removed = [f"- removed test: {name}" for name, count in before_names.items()
               if after_names[name] < count]
    return TestChanges(files + removed + skips + assertions, paths, len(removed),
                       len(skips), len(assertions))


# ---- the applied-step allowance (US6) ----------------------------------------------

# tools is None for US6 and the added tool paths for US7 (new_tool_allowance).
Allowance = namedtuple("Allowance", "path entries short reason tools", defaults=(None,))


class NoAllowance(Exception):
    """The allowance was considered and doesn't apply. Its message is the reason."""


def git_ok(workspace, *args):
    """(exit code, stdout bytes) of git; a git that can't start is a NoAllowance."""
    try:
        return factory_jobs.git(workspace, *args, check=False)
    except factory_jobs.Refusal as e:
        raise NoAllowance(str(e)) from None


def commit_of(workspace, name):
    """The full SHA of commit name, or None."""
    code, out = git_ok(workspace, "rev-parse", "-q", "--verify", f"{name}^{{commit}}")
    return out.decode("utf-8", "replace").strip() if code == 0 else None


def pin_at(workspace, commit, where):
    """factory/UPSTREAM at commit from the object store, stripped."""
    code, out = git_ok(workspace, "cat-file", "blob", f"{commit}:{factory_config.PIN}")
    if code != 0:
        raise NoAllowance(f"no {factory_config.PIN} at {where}")
    try:
        return out.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise NoAllowance(f"{factory_config.PIN} at {where} is not UTF-8") from None


def changelog_at(workspace, commit):
    """The changelog's entries at an upstream commit, or None when it has none."""
    code, out = git_ok(workspace, "cat-file", "blob", f"{commit}:{factory_config.CHANGELOG}")
    if code != 0:
        return None
    try:
        return factory_changelog.parse(out.decode("utf-8"))
    except UnicodeDecodeError:
        raise NoAllowance(f"{factory_config.CHANGELOG} at upstream "
                          f"{commit[:factory_config.SHORT]} is not UTF-8") from None


def settings_at(workspace, commit, path, where):
    """The permission settings at commit as parsed JSON, checked (US6.4)."""
    code, out = git_ok(workspace, "ls-tree", "-z", commit, "--", path)
    entry = None
    for item in out.split(b"\0") if code == 0 else ():
        meta, _, name = item.partition(b"\t")
        if name.decode("utf-8", "replace") == path:
            entry = meta.decode("ascii", "replace").split(" ")
    if entry is None:
        raise NoAllowance(f"{path} is missing at {where}")
    if len(entry) != 3 or entry[1] != "blob" or entry[0] not in factory_config.REGULAR_MODES:
        raise NoAllowance(f"{path} at {where} is not a regular file")
    code, data = git_ok(workspace, "cat-file", "blob", entry[2])
    if code != 0:
        raise NoAllowance(f"cannot read {path} at {where}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise NoAllowance(f"{path} at {where} is not UTF-8") from None

    def unique(pairs):
        keys = [key for key, _ in pairs]
        for key in keys:
            if keys.count(key) > 1:
                raise NoAllowance(f"{path} at {where} has a duplicate key "
                                  f"{factory_config.quote(key)}")
        return dict(pairs)

    try:
        settings = json.loads(text, object_pairs_hook=unique)
    except ValueError as e:
        raise NoAllowance(f"{path} at {where} is not valid JSON: {e}") from None
    if not isinstance(settings, dict):
        raise NoAllowance(f"{path} at {where} is not a JSON object")
    permissions = settings.get("permissions", {})
    if not isinstance(permissions, dict):
        raise NoAllowance(f"{path} at {where}: permissions is not an object")
    if not isinstance(permissions.get("allow", []), list):
        raise NoAllowance(f"{path} at {where}: permissions.allow is not a list")
    return settings


def difference(a, b, where):
    """The first place where a and b differ as strictly typed JSON, or None.

    true differs from 1 and 1 from 1.0; object key order doesn't count.
    """
    if type(a) is not type(b):
        return where
    if isinstance(a, dict):
        for key in list(a) + [key for key in b if key not in a]:
            inner = f"{where}.{key}" if where else key
            if key not in a or key not in b:
                return inner
            found = difference(a[key], b[key], inner)
            if found is not None:
                return found
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return where
        for i, (x, y) in enumerate(zip(a, b)):
            found = difference(x, y, f"{where}[{i}]")
            if found is not None:
                return found
        return None
    return None if a == b else where


def same(a, b):
    return difference(a, b, "") is None


def contains(values, value):
    return any(same(item, value) for item in values)


def entry_text(value):
    return f"`{value}`" if isinstance(value, str) else factory_config.quote(value)


def without_allow(settings, keep_empty):
    """settings without permissions.allow; an emptied permissions stays only with keep_empty."""
    result = dict(settings)
    if "permissions" in result:
        permissions = dict(result["permissions"])
        permissions.pop("allow", None)
        if permissions or keep_empty:
            result["permissions"] = permissions
        else:
            del result["permissions"]
    return result


def appended_entries(path, old, new, allowed,
                     unlisted="which upstream's applied steps don't list"):
    """The entries new appends to old, each one allowed (US6.1, US6.3, US7).

    unlisted ends the reason for an appended entry that allowed lacks.
    """
    old_allow = old.get("permissions", {}).get("allow", [])
    new_allow = new.get("permissions", {}).get("allow", [])
    for i, value in enumerate(old_allow):
        if i < len(new_allow) and same(new_allow[i], value):
            continue
        if contains(new_allow, value):
            raise NoAllowance(f"{path} reorders the existing entry {entry_text(value)}")
        if i < len(new_allow) and len(new_allow) >= len(old_allow) and not contains(
                old_allow, new_allow[i]):
            raise NoAllowance(f"{path} changes the existing entry {entry_text(value)} to "
                              f"{entry_text(new_allow[i])}")
        raise NoAllowance(f"{path} removes the existing entry {entry_text(value)}")
    appended = new_allow[len(old_allow):]
    for i, value in enumerate(appended):
        if contains(old_allow, value):
            raise NoAllowance(f"{path} adds {entry_text(value)}, which is already present")
        if contains(appended[:i], value):
            raise NoAllowance(f"{path} adds {entry_text(value)} twice")
        if not isinstance(value, str) or value not in allowed:
            raise NoAllowance(f"{path} adds {entry_text(value)}, {unlisted}")
    changed = difference(without_allow(old, True),
                         without_allow(new, "permissions" in old), "")
    if changed is not None:
        raise NoAllowance(f"{path} changes {changed or 'the whole file'} besides "
                          f"permissions.allow")
    if not appended:
        raise NoAllowance(f"{path} adds no entry")
    return appended


def allowed_change(workspace, merge_base, head, permissions, config):
    """(appended entries, short new pin) of a valid allowance; raise NoAllowance otherwise."""
    new_pin = pin_at(workspace, head, "HEAD")
    old_pin = pin_at(workspace, merge_base, "the merge base")
    if not FULL_SHA.fullmatch(new_pin):
        raise NoAllowance(f"new pin {factory_config.quote(new_pin)} is not a full "
                          f"40-character SHA")
    if not factory_config.HEX.fullmatch(old_pin):
        raise NoAllowance(f"old pin {factory_config.quote(old_pin)} is not hex")
    try:
        url = factory_config.upstream_url(None, config)
    except factory_config.ConfigError as e:
        raise NoAllowance(str(e)) from None
    if url.startswith("-"):
        raise NoAllowance(f"upstream_url {url} starts with -")
    code, _ = git_ok(workspace, "fetch", "--no-tags", "--quiet", url, UPSTREAM_BRANCH)
    if code != 0:
        raise NoAllowance(f"cannot fetch {UPSTREAM_BRANCH} from {url}")
    fetched = commit_of(workspace, "FETCH_HEAD")
    if fetched is None:
        raise NoAllowance(f"{UPSTREAM_BRANCH} from {url} is not a commit")
    new = commit_of(workspace, new_pin)
    if new is None or git_ok(workspace, "merge-base", "--is-ancestor", new, fetched)[0] != 0:
        raise NoAllowance(f"new pin {new_pin} is not on upstream {UPSTREAM_BRANCH} from {url}")
    old = commit_of(workspace, old_pin)
    if old is None:
        raise NoAllowance(f"old pin {old_pin} is not a commit after fetching "
                          f"{UPSTREAM_BRANCH} from {url}")
    short = new[:factory_config.SHORT]
    entries = changelog_at(workspace, new)
    fresh = factory_changelog.new_entries(entries or [], changelog_at(workspace, old))
    allowed = []
    for entry in fresh:
        if entry.malformed:
            raise NoAllowance(f"malformed applied step in #{entry.pr} at upstream {short}: "
                              f"{factory_config.quote(entry.malformed[0])}")
        allowed += [value for kind, value in entry.applied if kind == "allow"]
    before = settings_at(workspace, merge_base, permissions, "the merge base")
    after = settings_at(workspace, head, permissions, "HEAD")
    return appended_entries(permissions, before, after, allowed), short


def update_allowance(workspace, merge_base, head, changes, permissions, config):
    """The US6 allowance for the permission settings, or None when it isn't considered.

    It is considered only when the branch changes both the pin and the
    permission settings, each by its exact path; nothing is fetched otherwise.
    Any failure is a reason, never an exception (fail closed).
    """
    paths = [path for _, path in changes]
    if factory_config.PIN not in paths or permissions not in paths:
        return None
    try:
        entries, short = allowed_change(workspace, merge_base, head, permissions, config)
    except NoAllowance as e:
        return Allowance(permissions, None, None, one_line(str(e)))
    except RecursionError:
        return Allowance(permissions, None, None, f"{permissions} is nested too deeply")
    return Allowance(permissions, entries, short, None)


# ---- the new-tool allowance (US7) --------------------------------------------------

def tool_templates(adapter):
    """The adapter's render.permissions_tool_entries, checked; raise NoAllowance otherwise."""
    render = adapter.declarations.get("render")
    templates = render.get(TOOL_ENTRIES) if isinstance(render, dict) else None
    if (not isinstance(templates, list) or not templates
            or not all(isinstance(t, str) and t.count(TOOL_PLACEHOLDER) == 1 for t in templates)
            or len(set(templates)) != len(templates)):
        raise NoAllowance(f"host adapter {adapter.name} has no valid render.{TOOL_ENTRIES}")
    return templates


def tool_entries(workspace, merge_base, head, changes, permissions, adapter, tools):
    """The entries the branch appends for its new tools; raise NoAllowance otherwise."""
    templates = tool_templates(adapter)
    for status, path in changes:
        if status == "D" and ANY_TOOL.fullmatch(path):
            raise NoAllowance(f"the branch deletes the factory tool {path}")
    derived = [template.replace(TOOL_PLACEHOLDER, tool) for tool in tools
               for template in templates]
    before = settings_at(workspace, merge_base, permissions, "the merge base")
    after = settings_at(workspace, head, permissions, "HEAD")
    appended = appended_entries(permissions, before, after, derived,
                                "which is not an entry for a new tool")
    for entry in derived:
        if entry not in appended:
            raise NoAllowance(f"{permissions} does not add {entry_text(entry)}")
    return appended


def new_tool_allowance(workspace, merge_base, head, changes, permissions, adapter):
    """The US7 allowance for the permission settings, or None when it isn't considered.

    It is considered only when the branch changes the permission settings by
    their exact path, doesn't change the pin and adds a factory tool. Any
    failure is a reason, never an exception (fail closed).
    """
    paths = [path for _, path in changes]
    tools = [path for status, path in changes if status == "A" and NEW_TOOL.fullmatch(path)]
    if permissions not in paths or factory_config.PIN in paths or not tools:
        return None
    try:
        entries = tool_entries(workspace, merge_base, head, changes, permissions, adapter, tools)
    except NoAllowance as e:
        return Allowance(permissions, None, None, one_line(str(e)), tools)
    except RecursionError:
        return Allowance(permissions, None, None, f"{permissions} is nested too deeply", tools)
    return Allowance(permissions, entries, None, None, tools)


# ---- the checks --------------------------------------------------------------------

def checks_mode(caller, mode):
    """The FACTORY_CHECKS value for caller under gate_checks_mode, or None for unset.

    caller is one of CHECKS_CALLERS; mode is None (absent), "full" or "auto".
    gate and merge get full, or unset with auto; nudge always gets fast and
    rerun always gets full. Any other mode or caller raises GateError, whether
    or not the config loader has validated the mode.
    """
    if mode is not None and not (isinstance(mode, str)
                                 and mode in factory_config.GATE_CHECKS_MODES):
        choices = " or ".join(factory_config.quote(m) for m in factory_config.GATE_CHECKS_MODES)
        raise GateError(f"gate_checks_mode must be {choices} or absent, found "
                        f"{factory_config.quote(mode)}")
    if not isinstance(caller, str) or caller not in CHECKS_CALLERS:
        raise GateError(f"unknown checks caller {factory_config.quote(caller)}")
    if caller == "nudge":
        return "fast"
    if caller == "rerun" or mode != "auto":
        return "full"
    return None


def checks_env(env, value):
    """A copy of env with FACTORY_CHECKS set to value, or removed when value is None."""
    result = dict(env)
    if value is None:
        result.pop(CHECKS_VAR, None)
    else:
        result[CHECKS_VAR] = value
    return result


def failed_tests_file():
    """A new empty file in the system temporary folder, for FACTORY_FAILED_TESTS."""
    try:
        handle, name = tempfile.mkstemp(prefix="factory-failed-tests-", suffix=".txt")
        os.close(handle)
    except OSError as e:
        raise GateError(one_line(f"cannot create a failed-tests file: {e.strerror or e}")) from None
    return Path(name)


def remove_file(path):
    """Remove path, also when the script removed it or put a folder there."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as e:
        raise GateError(one_line(f"cannot remove {path.as_posix()}: {e.strerror or e}")) from None


def read_names(path):
    """The test names in path: one per line, stripped, no blanks, first occurrence kept.

    A missing file (or anything but a file) reads as no names.
    """
    if not path.is_file():
        return []
    try:
        text = path.read_bytes().decode("utf-8", "replace")
    except OSError as e:
        raise GateError(one_line(f"cannot read {path.as_posix()}: {e.strerror or e}")) from None
    names = []
    for line in text.split("\n"):
        name = line.strip()
        if name and name not in names:
            names.append(name)
    return names


def run_checks(shell, script, workspace, env, args=()):
    """Run <shell> <script> <args...> with env and a new FACTORY_FAILED_TESTS file.

    Return (exit code, seconds, decoded output, test names the script wrote).
    The file is removed afterwards, whatever happened.
    """
    path = failed_tests_file()
    try:
        env = dict(env)
        env[FAILED_VAR] = path.as_posix()
        start = time.monotonic()
        try:
            done = subprocess.run(
                [shell, script.as_posix(), *args], cwd=str(workspace),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                env=env,
            )
        except OSError as e:
            raise GateError(one_line(f"cannot start {script.as_posix()} with {shell}: "
                                     f"{e.strerror or e}")) from None
        seconds = time.monotonic() - start
        names = read_names(path)
    finally:
        remove_file(path)
    return done.returncode, seconds, done.stdout.decode("utf-8", "replace"), names


def still_failing(tests, code, named):
    """The tests of one rerun attempt that still fail (005 US5.3).

    The tests it named still fail; names outside tests are ignored. When it
    named none of its tests, all of them still fail unless it exited 0.
    """
    failing = [test for test in tests if test in named]
    if failing or code == 0:
        return failing
    return list(tests)


def first_failure(test, lines):
    """The first output line containing test, stripped and cut, or (not in the log)."""
    for line in lines:
        if test in line:
            return line.strip()[:FIRST_FAILURE]
    return "(not in the log)"


def attempts_word(count):
    return f"{count} rerun attempt" if count == 1 else f"{count} rerun attempts"


def rerun(shell, script, workspace, env, tests):
    """Rerun tests up to RERUN_ATTEMPTS times, each time with the tests still failing.

    Return ({test: attempt it passed on}, [still failing], [(attempt, exit
    code, seconds, tests, output)]).
    """
    passed, failing, attempts = {}, list(tests), []
    for attempt in range(1, RERUN_ATTEMPTS + 1):
        if not failing:
            break
        code, seconds, output, named = run_checks(shell, script, workspace, env, failing)
        attempts.append((attempt, code, seconds, failing, output))
        still = still_failing(failing, code, named)
        for test in failing:
            if test not in still:
                passed[test] = attempt
        failing = still
    return passed, failing, attempts


def log_text(output, attempts):
    """The first run's output, then each attempt's output after its ===== rerun line."""
    parts = [output]
    for attempt, _, _, tests, text in attempts:
        if parts[-1] and not parts[-1].endswith("\n"):
            parts.append("\n")
        parts.append(f"===== rerun {attempt}: {', '.join(tests)} =====\n")
        parts.append(text)
    return "".join(parts)


def reruns_lines(tests, passed, attempts, output):
    """The ## Reruns section; no attempts means the reruns were skipped (over the limit)."""
    lines = output_lines(output)
    result = ["## Reruns", "Tests:"]
    for test in tests:
        if test in passed:
            outcome = f"passed on rerun {passed[test]}"
        else:
            outcome = "still failing" if attempts else "not rerun"
        result.append(f"- {test}: {outcome}; first failure: {first_failure(test, lines)}")
    result.append("Attempts:")
    for attempt, code, seconds, attempt_tests, _ in attempts:
        result.append(f"- Rerun {attempt}: exit {code} after {seconds:.1f} seconds: "
                      f"{', '.join(attempt_tests)}")
    if not attempts:
        result.append(f"- None: {len(tests)} tests named, more than {RERUN_LIMIT}.")
    return result


def output_lines(text):
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def fence(lines):
    longest = 0
    for line in lines:
        run = 0
        for char in line:
            run = run + 1 if char == "`" else 0
            longest = max(longest, run)
    return "`" * max(3, longest + 1)


def tail_block(output):
    """The last TAIL lines of output, in a fenced block."""
    tail = output_lines(output)[-TAIL:]
    marks = fence(tail)
    return [marks] + tail + [marks]


# ---- the base tests (US9) ----------------------------------------------------------

@contextlib.contextmanager
def base_worktree(workspace, head, job_id):
    """A detached worktree of head in a new temporary folder, removed afterwards."""
    parent = Path(tempfile.mkdtemp(prefix="factory-base-tests-"))
    path = parent / job_id
    remove = ("worktree", "remove", "--force", str(path))
    try:
        factory_jobs.git(workspace, "worktree", "add", "-q", "--detach", str(path), head)
        yield path
    finally:
        if factory_jobs.git(workspace, *remove, check=False)[0] != 0:
            # With the folder gone, git can still drop the registration.
            shutil.rmtree(path, ignore_errors=True)
            factory_jobs.git(workspace, *remove, check=False)
        shutil.rmtree(parent, ignore_errors=True)


def base_tests(shell, script, workspace, env, merge_base, head, paths, job_id, log):
    """Run the checks on HEAD with paths as at the merge base; return ## Base tests.

    The run's output goes to log. A run that can't happen says why, never raises.
    """
    try:
        with base_worktree(workspace, head, job_id) as tree:
            factory_jobs.git(tree, "checkout", "-q", merge_base, "--",
                             *(f":(literal){path}" for path in paths))
            code, seconds, output, named = run_checks(shell, script, tree, env)
        factory_jobs.write_text(log, output)
    except (GateError, factory_jobs.Refusal, OSError) as e:
        return ["## Base tests", f"Not run: {one_line(str(e))}"]
    failed = (["Failed tests:"] + [f"- {name}" for name in named] if named
              else ["Failed tests: none named."])
    return (["## Base tests", "Restored from the merge base:"]
            + [f"- {path}" for path in paths]
            + [f"Exit {code} after {seconds:.1f} seconds."]
            + failed + tail_block(output))


def hit_line(status, path, pattern, allowance=None):
    """A hit's line; a factory-owned hit refused the US6 or US7 allowance names the reason."""
    if pattern is None:
        if allowance is not None and allowance.reason is not None and path == allowance.path:
            kind = "applied-step" if allowance.tools is None else "new-tool"
            return f"- {status} {path}: factory-owned (no {kind} allowance: {allowance.reason})"
        return f"- {status} {path}: factory-owned"
    return f"- {status} {path}: matches protected pattern {pattern}"


def quoted_list(values):
    return ", ".join(f"`{value}`" for value in values)


def allowed_line(allowance):
    entries = quoted_list(allowance.entries)
    if allowance.tools is not None:
        return (f"allowed: {allowance.path} adds {entries} "
                f"(entries for the new tools {quoted_list(allowance.tools)})")
    return (f"allowed: {allowance.path} adds {entries} "
            f"(applied steps from upstream {allowance.short})")


def hit_entry(path, pattern):
    return f"{path} (factory-owned)" if pattern is None else f"{path} (pattern {pattern})"


def record_text(verdict, head, code, seconds, hits, output, flaky=None, reruns=None,
                synced=None, allowance=None, tests=None, base=None):
    """The record. flaky is (tests, attempts) on a flaky pass; reruns the ## Reruns lines.

    synced is the merge-time run's ## Summary line about the sync, else None.
    allowance is the US6 or US7 Allowance when it was considered, else None.
    tests is the US8 TestChanges, or None when test_changes isn't set. base is
    the US9 ## Base tests lines, or None when no second run was due.
    """
    allowed = allowance is not None and allowance.reason is None
    passed = "passed" if code == 0 else "failed"
    changed = ", ".join(hit_entry(path, pattern) for _, path, pattern in hits) or "none"
    lines = [f"GATE: {verdict}", f"COMMIT: {head}"]
    if flaky is not None:
        lines.append(f"FLAKY: {json.dumps(flaky[0])}")
    lines += [
        "",
        "## Summary",
        f"- Checks {passed}: exit {code} after {seconds:.1f} seconds.",
        f"- Protected paths changed: {changed}.",
    ]
    if allowed and allowance.tools is not None:
        lines.append(f"- {allowance.path} only adds the allowlist entries for the new tools "
                     f"{quoted_list(allowance.tools)}.")
    elif allowed:
        lines.append(f"- {allowance.path} only adds upstream's applied steps "
                     f"(upstream {allowance.short}).")
    lines += [
        f"- Commit {head[:7]}.",
    ]
    if synced is not None:
        lines.append(f"- {synced}")
    if flaky is not None:
        lines.append(f"- Flaky tests: {', '.join(flaky[0])} "
                     f"(passed after {attempts_word(flaky[1])}).")
    if tests is not None:
        lines.append(f"- Test changes: {len(tests.paths)} files modified or deleted, "
                     f"{tests.removed} tests removed, {tests.skips} files with more skip "
                     f"lines, {tests.assertions} files with fewer assertion lines.")
    lines += ["", "## Protected paths"]
    protected = [hit_line(*hit, allowance) for hit in hits]
    if allowed:
        protected.append(allowed_line(allowance))
    lines += protected or ["None."]
    lines += ["", "## Test changes"]
    lines += ["Not configured."] if tests is None else tests.lines or ["None."]
    if reruns is not None:
        lines += [""] + reruns
    lines += ["", "## checks.sh"] + tail_block(output)
    if base is not None:
        lines += [""] + base
    return "\n".join(lines) + "\n"


def gate(jobs_dir, job, config, hosts_dir, project_root, env):
    """Decide the round. Return (verdict, job id, record path, reasons, flaky).

    flaky is (tests, rerun attempts) on a flaky pass, else None.
    """
    verdict, _, job_id, path, reasons, flaky = decide(
        "gate", jobs_dir, job, config, hosts_dir, project_root, env)
    return verdict, job_id, path, reasons, flaky


def merge_run(jobs_dir, job, config, hosts_dir, project_root, env):
    """The merge-time run (005 FR-007, spec 007), after the Ledger synced the branch.

    Return (verdict, gated commit, record path, reasons). It writes
    merge-checks.md and merge-checks.log, never checks.md or checks.log.
    """
    verdict, head, _, path, reasons, _ = decide(
        "merge", jobs_dir, job, config, hosts_dir, project_root, env)
    return verdict, head, path, reasons


def decide(caller, jobs_dir, job, config, hosts_dir, project_root, env):
    """The one code path of a round's run (gate) and a merge-time run (merge).

    Return (verdict, head, job id, record path, reasons, flaky).
    """
    checks_environment = checks_env(env, checks_mode(caller, config.get("gate_checks_mode")))
    rerun_environment = checks_env(env, checks_mode("rerun", config.get("gate_checks_mode")))
    settings = test_settings(config)
    record_name, log_name = (RECORD, LOG) if caller == "gate" else (MERGE_RECORD, MERGE_LOG)
    job_dir = factory_jobs.find_job(jobs_dir, job)
    record = factory_jobs.read_record(job_dir)
    current, folder = job_round(job_dir, record)
    base = config.get("base_branch")
    if not isinstance(base, str) or not base:
        raise GateError(f"base_branch must be a non-empty string, found "
                        f"{factory_config.quote(base)}")
    synced = None
    if caller == "merge":
        synced = f"Synced with {factory_jobs.REMOTE}/{base} before the merge."
    adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
    permissions = permission_settings(adapter)
    workspace = workspace_path(job_dir, record, project_root)
    script = Path(project_root) / CHECKS
    if not script.is_file():
        raise GateError(f"the main checkout has no {CHECKS}: {script.as_posix()}")
    shell = factory_config.find_shell(env.get("PATH", ""), os.name == "nt",
                                      env.get("SystemRoot"))
    if shell is None:
        raise GateError("no POSIX shell: no bash found on PATH")
    head, merge_base, changes = branch_changes(workspace, base)
    hits = protected_hits(changes, permissions, config["protected_paths"])
    allowance = update_allowance(workspace, merge_base, head, changes, permissions, config)
    if allowance is None:
        allowance = new_tool_allowance(workspace, merge_base, head, changes, permissions,
                                       adapter)
    if allowance is not None and allowance.reason is None:
        hits = [hit for hit in hits if hit[1] != permissions]
    tests = None
    if settings is not None:
        tests = compare_tests(workspace, merge_base, head, changes, settings)
    code, seconds, output, named = run_checks(shell, script, workspace, checks_environment)

    rerun_script = Path(project_root) / RERUN
    attempts, reruns, flaky = [], None, None
    if code != 0 and not hits and named and rerun_script.is_file():
        passed = {}
        if len(named) <= RERUN_LIMIT:
            passed, failing, attempts = rerun(shell, rerun_script, workspace,
                                              rerun_environment, named)
            if not failing:
                flaky = (named, len(attempts))
        reruns = reruns_lines(named, passed, attempts, output)

    verdict = "PASS" if (code == 0 or flaky is not None) and not hits else "FAIL"
    factory_jobs.write_text(folder / log_name, log_text(output, attempts))
    base_lines = None
    if (caller == "gate" and (code == 0 or flaky is not None)
            and settings is not None and settings.run_base_tests and tests.paths):
        # rerun_environment has FACTORY_CHECKS=full in every gate_checks_mode.
        base_lines = base_tests(shell, script, workspace, rerun_environment, merge_base, head,
                                tests.paths, job_dir.name, folder / BASE_LOG)
    factory_jobs.write_text(folder / record_name, record_text(
        verdict, head, code, seconds, hits, output, flaky, reruns, synced, allowance, tests,
        base_lines))
    reasons = []
    if code != 0 and flaky is None:
        reasons.append(f"checks exited {code}")
    if hits:
        reasons.append("protected paths changed: " + ", ".join(p for _, p, _ in hits))
    path = f"{job_dir.name}/round-{current}/{record_name}"
    return verdict, head, job_dir.name, path, reasons, flaky


def verdict_line(verdict, record, reasons, flaky=None):
    if flaky is not None:
        verdict = f"{verdict} (flaky: {', '.join(flaky[0])}; {attempts_word(flaky[1])})"
    line = f"GATE: {verdict} {record}"
    return one_line(f"{line}: {'; '.join(reasons)}" if reasons else line)


# ---- command line ------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def __init__(self, *args, out=None, err=None, **kwargs):
        self.out = out
        self.err = err
        super().__init__(*args, **kwargs)

    def print_help(self, file=None):
        super().print_help(file or self.out)

    def error(self, message):
        print(one_line(f"{TOOL}: {message}; {self.format_usage()}"), file=self.err)
        sys.exit(2)


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         out=None, err=None, project_root=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    parser = Parser(prog=TOOL, description="The Gate: run the project checks for a job's round.",
                    out=out, err=err)
    parser.add_argument("job", help="a job id or an issue number")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        verdict, _, record, reasons, flaky = gate(
            factory_jobs.JOBS_DIR if jobs_dir is None else jobs_dir, args.job, config,
            hosts_dir, factory_config.FACTORY_DIR.parent if project_root is None else project_root,
            os.environ,
        )
    except (GateError, factory_jobs.UsageError, factory_jobs.Refusal,
            factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 2
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 2
    print(verdict_line(verdict, record, reasons, flaky), file=out)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
