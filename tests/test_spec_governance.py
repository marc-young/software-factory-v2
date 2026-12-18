"""The spec governance check: a branch that changes a governed file changes its spec.

Each specs/<folder>/spec.md declares the files it governs in one **Governs**:
header line. The check fails when a declaration is malformed, when a governed
path is missing, when a file under factory/bin/ or factory/agents/, or a
Python file directly in a host adapter folder factory/hosts/<adapter>/ (every
adapter, matched by that pattern, never by name), has no governing spec, when
origin/<base_branch> is missing, or when the branch
changes a governed file but none of the specs that govern it. A job's build
report excuses that last rule, and only it, with one line
`No spec change needed: <reason>`.

The check lives in tests/ because factory/checks.sh is protected and nothing
here ships (ADR 0135). SpecGovernanceTest runs it on this repository; the
other classes run it on fake repositories in a temporary folder, with their
own base branch, so they read neither the real configuration nor the real job
folders.
"""

import sys

sys.dont_write_bytecode = True

import io
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "factory" / "bin"))

import factory_config
from tests.repo_template import from_template, no_maintenance
from tests.test_ledger_create import git

GOVERNS = "**Governs**:"
REASON = "No spec change needed:"
COVERED = ("factory/bin", "factory/agents")
HOSTS = "factory/hosts"
PATH_ITEM = re.compile(r"`([^`]*)`")
DRIVE = re.compile(r"[A-Za-z]:")


# ---- the check ------------------------------------------------------------


def run_git(root, *args):
    """Run git in root; return its exit code and standard output (bytes)."""
    done = subprocess.run(["git", "-C", str(root)] + list(args), capture_output=True)
    return done.returncode, done.stdout


def path_problem(path):
    """Why a declared path is malformed, or None."""
    if not path:
        return "empty path"
    if "\\" in path:
        return f"path `{path}` contains a backslash"
    if path.startswith("/") or DRIVE.match(path):
        return f"path `{path}` is absolute"
    if ".." in path.split("/"):
        return f"path `{path}` has a `..` component"
    return None


def parse_governs(text):
    """The paths of one **Governs**: line (the text after the label) and its problems."""
    text = text.strip()
    if not text:
        return [], ["**Governs** line lists no path"]
    paths, problems = [], []
    for item in text.split(", "):
        match = PATH_ITEM.fullmatch(item)
        if not match:
            problems.append(f"malformed **Governs** item {item!r}, expected `<path>`")
            continue
        path = match.group(1)
        problem = path_problem(path)
        if problem:
            problems.append(problem)
        elif path in paths:
            problems.append(f"path `{path}` is listed twice")
        else:
            paths.append(path)
    return paths, problems


def read_declarations(root):
    """Each well-formed spec's governed paths, and one line per declaration problem."""
    governs, problems = {}, []
    for spec in sorted(root.glob("specs/*/spec.md")):
        name = spec.relative_to(root).as_posix()
        lines = [line for line in spec.read_text(encoding="utf-8").splitlines()
                 if line.startswith(GOVERNS)]
        if not lines:
            problems.append(f"{name}: no **Governs** line")
            continue
        if len(lines) > 1:
            problems.append(f"{name}: {len(lines)} **Governs** lines, expected one")
            continue
        paths, line_problems = parse_governs(lines[0][len(GOVERNS):])
        problems += [f"{name}: {problem}" for problem in line_problems]
        if not line_problems:
            governs[name] = paths
    return governs, problems


def specs_by_file(governs):
    """Each governed path and the sorted specs that govern it."""
    specs = {}
    for spec, paths in governs.items():
        for path in paths:
            specs.setdefault(path, []).append(spec)
    return {path: sorted(names) for path, names in specs.items()}


def is_adapter_python(path):
    """Whether path is a Python file directly in an adapter folder factory/hosts/<adapter>/."""
    parts = path.split("/")
    return len(parts) == 4 and "/".join(parts[:2]) == HOSTS and parts[3].endswith(".py")


def staleness_problems(root, governs):
    """Missing governed paths and tracked covered files no spec governs.

    Covered: every file under factory/bin and factory/agents, and every Python
    file directly in an adapter folder factory/hosts/<adapter>/.
    """
    problems = []
    for spec, paths in sorted(governs.items()):
        for path in paths:
            if not (root / path).is_file():
                problems.append(f"{path}: governed by {spec}, but no such file")
    code, out = run_git(root, "ls-files", "-z", "--", *COVERED, HOSTS)
    if code:
        return problems + [f"git ls-files {' '.join(COVERED)} {HOSTS} failed in {root}"]
    governed = specs_by_file(governs)
    listed = [p for p in out.decode("utf-8").split("\0") if p]
    covered = [p for p in listed if not p.startswith(HOSTS + "/") or is_adapter_python(p)]
    for path in sorted(covered):
        if path not in governed:
            problems.append(f"{path}: no spec governs it")
    return problems


def changed_files(root, base_branch):
    """The files the branch's commits change since the merge base, or a problem line."""
    ref = f"origin/{base_branch}"
    code, _ = run_git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if code:
        return None, f"{ref}: base ref not found, so the branch's changes can't be checked"
    code, out = run_git(root, "diff", "--name-only", "--no-renames", "-z", f"{ref}...HEAD")
    if code:
        return None, f"git diff {ref}...HEAD failed in {root}"
    return {p for p in out.decode("utf-8").split("\0") if p}, None


def build_report(root):
    """The job's build report when root is a job's linked worktree and it exists, else None."""
    dirs = []
    for flag in ("--git-dir", "--git-common-dir"):
        code, out = run_git(root, "rev-parse", flag)
        if code:
            return None
        dirs.append((root / out.decode("utf-8").strip()).resolve())
    git_dir, common_dir = dirs
    if git_dir == common_dir:
        return None
    report = common_dir.parent / "factory" / "jobs" / root.resolve().name / "build.md"
    return report if report.is_file() else None


def reason(report):
    """The first non-empty `No spec change needed:` reason in the report, or None."""
    for line in report.read_text(encoding="utf-8").splitlines():
        if line.startswith(REASON) and line[len(REASON):].strip():
            return line[len(REASON):].strip()
    return None


def check(root, base_branch, err=sys.stderr):
    """Every failure line of the check on root; a reason it accepts goes to err."""
    root = Path(root)
    governs, failures = read_declarations(root)
    failures += staleness_problems(root, governs)
    changed, problem = changed_files(root, base_branch)
    if problem:
        return failures + [problem]
    specs_of = specs_by_file(governs)
    uncovered = []
    for path in sorted(changed):
        specs = specs_of.get(path)
        if specs and not changed.intersection(specs):
            uncovered.append(
                f"{path}: changed, but none of its specs changed: {', '.join(specs)}")
    if uncovered:
        report = build_report(root)
        why = reason(report) if report else None
        if why:
            print(f"spec governance: no spec change needed: {why}", file=err)
        else:
            failures += uncovered
    return failures


# ---- this repository ------------------------------------------------------


class SpecGovernanceTest(unittest.TestCase):
    def test_this_branch_keeps_its_specs_up_to_date(self):
        try:
            base_branch = factory_config.load("spec governance")["base_branch"]
        except factory_config.ConfigError as e:
            self.fail(str(e))
        failures = check(ROOT, base_branch)
        if failures:
            self.fail("spec governance check failed:\n" + "\n".join(failures))


# ---- fake repositories ----------------------------------------------------

JOB = "009-change-things"
BASE = "main"
SPEC_A = "specs/001-alpha/spec.md"
SPEC_B = "specs/002-beta/spec.md"
TOOL = "factory/bin/tool_a.py"
SHARED = "factory/bin/shared.py"
AGENT = "factory/agents/agent_b.md"
SPEC_C = "specs/003-gamma/spec.md"
ADAPTER = "factory/hosts/fake-host"
ADAPTER_LOG = f"{ADAPTER}/run_log.py"


def spec_text(*governs_lines):
    head = "# Feature Specification: Fake\n\n**Status**: Draft\n**Depends on**: none\n"
    return head + "".join(line + "\n" for line in governs_lines) + "\n## Body\n\nText.\n"


def governs_line(*paths):
    return GOVERNS + " " + ", ".join(f"`{p}`" for p in paths)


class FakeRepoTest(unittest.TestCase):
    """A bare origin, a main checkout cloned from it and a job worktree, all temporary.

    The repositories are built once per class and copied into each test's
    folder (tests/repo_template.py).
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        from_template(self, self.make_repos)
        self.job_dir = self.main / "factory" / "jobs" / JOB

    def configure(self, repo):
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(repo, "config", key, value)
        no_maintenance(repo)

    def make_repos(self):
        origin = self.dir / "origin.git"
        seed = self.dir / "seed"
        git(self.dir, "init", "-q", "--bare", "-b", BASE, str(origin))
        no_maintenance(origin)
        git(self.dir, "init", "-q", "-b", BASE, str(seed))
        self.configure(seed)
        self.write(seed, {
            "README.md": "base\n",
            SPEC_A: spec_text(governs_line(TOOL, SHARED)),
            SPEC_B: spec_text(governs_line(SHARED, AGENT)),
            SPEC_C: spec_text(governs_line(ADAPTER_LOG)),
            TOOL: "print('a')\n",
            ADAPTER_LOG: "print('log')\n",
            SHARED: "print('shared')\n",
            AGENT: "# Agent B\n",
        })
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "Base")
        git(seed, "remote", "add", "origin", str(origin))
        git(seed, "push", "-q", "origin", BASE)
        self.main = self.dir / "main"
        git(self.dir, "clone", "-q", "-c", "core.autocrlf=false", str(origin), str(self.main))
        self.configure(self.main)
        (self.main / ".git" / "info" / "exclude").write_bytes(b"/.worktrees/\n/factory/jobs/\n")
        self.workspace = self.main / ".worktrees" / JOB
        git(self.main, "worktree", "add", "-q", "-b", f"factory/{JOB}", str(self.workspace),
            f"origin/{BASE}")

    def write(self, repo, files):
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_bytes(text.encode())

    def commit(self, files, repo=None):
        repo = self.workspace if repo is None else repo
        self.write(repo, files)
        git(repo, "add", "--", *files)
        git(repo, "commit", "-q", "-m", "Change")

    def write_report(self, text, job=JOB):
        folder = self.main / "factory" / "jobs" / job
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "build.md").write_bytes(text.encode())

    def run_check(self, root=None):
        err = io.StringIO()
        failures = check(self.workspace if root is None else root, BASE, err=err)
        return failures, err.getvalue()


class DiffRuleTest(FakeRepoTest):
    UNCOVERED = f"{TOOL}: changed, but none of its specs changed: {SPEC_A}"

    def test_governed_file_changed_with_its_spec_passes(self):
        self.commit({TOOL: "print('a2')\n",
                     SPEC_A: spec_text(governs_line(TOOL, SHARED)) + "More.\n"})
        self.assertEqual(self.run_check(), ([], ""))

    def test_file_governed_by_two_specs_changed_with_one_of_them_passes(self):
        self.commit({SHARED: "print('s2')\n",
                     SPEC_B: spec_text(governs_line(SHARED, AGENT)) + "More.\n"})
        self.assertEqual(self.run_check(), ([], ""))

    def test_governed_file_changed_without_its_spec_fails_naming_file_and_spec(self):
        self.commit({TOOL: "print('a2')\n", SHARED: "print('s2')\n"})
        failures, err = self.run_check()
        self.assertEqual(failures, [
            f"{SHARED}: changed, but none of its specs changed: {SPEC_A}, {SPEC_B}",
            self.UNCOVERED,
        ])
        self.assertEqual(err, "")

    def test_reason_in_build_report_passes_and_is_reported(self):
        self.commit({TOOL: "print('a2')\n"})
        self.write_report(
            "STATUS: READY (round 1)\n\nNo spec change needed: only a comment moved\n")
        failures, err = self.run_check()
        self.assertEqual(failures, [])
        self.assertEqual(err, "spec governance: no spec change needed: only a comment moved\n")

    def test_empty_reason_fails(self):
        self.commit({TOOL: "print('a2')\n"})
        self.write_report("STATUS: READY (round 1)\n\nNo spec change needed:   \t\n")
        self.assertEqual(self.run_check(), ([self.UNCOVERED], ""))

    def test_without_build_report_fails(self):
        self.commit({TOOL: "print('a2')\n"})
        self.assertFalse(self.job_dir.exists())
        self.assertEqual(self.run_check(), ([self.UNCOVERED], ""))

    def test_in_main_checkout_fails_even_with_reports(self):
        git(self.main, "checkout", "-q", "-b", "local-work")
        self.commit({TOOL: "print('a2')\n"}, repo=self.main)
        self.write_report("No spec change needed: job report\n")
        self.write_report("No spec change needed: main folder report\n", job=self.main.name)
        self.assertEqual(self.run_check(self.main), ([self.UNCOVERED], ""))

    def test_change_to_ungoverned_file_passes(self):
        self.commit({"README.md": "changed\n"})
        self.assertEqual(self.run_check(), ([], ""))

    def test_uncommitted_change_to_governed_file_is_not_counted(self):
        self.write(self.workspace, {TOOL: "print('staged')\n", SHARED: "print('unstaged')\n"})
        git(self.workspace, "add", "--", TOOL)
        self.assertEqual(self.run_check(), ([], ""))

    def test_adapter_file_changed_without_its_spec_fails(self):
        self.commit({ADAPTER_LOG: "print('log2')\n"})
        self.assertEqual(self.run_check(), (
            [f"{ADAPTER_LOG}: changed, but none of its specs changed: {SPEC_C}"], ""))

    def test_adapter_file_changed_with_reason_passes(self):
        self.commit({ADAPTER_LOG: "print('log2')\n"})
        self.write_report("STATUS: READY (round 1)\n\nNo spec change needed: a comment\n")
        self.assertEqual(self.run_check(),
                         ([], "spec governance: no spec change needed: a comment\n"))

    def test_adapter_file_changed_with_its_spec_passes(self):
        self.commit({ADAPTER_LOG: "print('log2')\n",
                     SPEC_C: spec_text(governs_line(ADAPTER_LOG)) + "More.\n"})
        self.assertEqual(self.run_check(), ([], ""))

    def test_missing_base_ref_fails_naming_it(self):
        git(self.main, "update-ref", "-d", f"refs/remotes/origin/{BASE}")
        failures, _ = self.run_check()
        self.assertEqual(len(failures), 1)
        self.assertTrue(failures[0].startswith(f"origin/{BASE}: base ref not found"), failures)


class StalenessRuleTest(FakeRepoTest):
    REPORT = "No spec change needed: the reason never excuses staleness\n"

    def test_missing_governed_path_fails_even_with_reason(self):
        self.commit({SPEC_A: spec_text(governs_line(TOOL, SHARED, "factory/bin/gone.py"))})
        self.write_report(self.REPORT)
        failures, _ = self.run_check()
        self.assertEqual(failures,
                         [f"factory/bin/gone.py: governed by {SPEC_A}, but no such file"])

    def test_ungoverned_bin_and_agents_files_fail_even_with_reason(self):
        self.commit({"factory/bin/new_tool.py": "x = 1\n", "factory/agents/new.md": "# New\n"})
        self.write_report(self.REPORT)
        failures, _ = self.run_check()
        self.assertEqual(failures, ["factory/agents/new.md: no spec governs it",
                                    "factory/bin/new_tool.py: no spec governs it"])

    def test_ungoverned_adapter_python_file_fails_even_with_reason(self):
        self.commit({f"{ADAPTER}/new_hook.py": "x = 1\n",
                     "factory/hosts/other-host/status.py": "y = 2\n"})
        self.write_report(self.REPORT)
        failures, _ = self.run_check()
        self.assertEqual(failures, [f"{ADAPTER}/new_hook.py: no spec governs it",
                                    "factory/hosts/other-host/status.py: no spec governs it"])

    def test_adapter_tests_non_python_and_fixture_adapter_files_are_not_covered(self):
        self.commit({f"{ADAPTER}/tests/test_hook.py": "z = 3\n",
                     f"{ADAPTER}/adapter.json": "{}\n",
                     f"{ADAPTER}/notes/limits.md": "# Notes\n",
                     "tests/fixtures/hosts/fake-host/run_log.py": "w = 4\n"})
        self.assertEqual(self.run_check(), ([], ""))


class DeclarationTest(FakeRepoTest):
    def assert_spec_fails(self, text, problem):
        self.write(self.workspace, {SPEC_B: text})
        failures, _ = self.run_check()
        self.assertIn(f"{SPEC_B}: {problem}", failures)

    def test_spec_without_governs_line_fails(self):
        self.assert_spec_fails(spec_text(), "no **Governs** line")

    def test_spec_with_two_governs_lines_fails(self):
        self.assert_spec_fails(spec_text(governs_line(SHARED), governs_line(AGENT)),
                               "2 **Governs** lines, expected one")

    def test_malformed_paths_fail_naming_the_spec(self):
        cases = (
            ("/factory/bin/shared.py", "path `/factory/bin/shared.py` is absolute"),
            ("C:/repo/shared.py", "path `C:/repo/shared.py` is absolute"),
            ("factory\\bin\\shared.py", "path `factory\\bin\\shared.py` contains a backslash"),
            ("factory/../factory/bin/shared.py",
             "path `factory/../factory/bin/shared.py` has a `..` component"),
            ("", "empty path"),
        )
        for path, problem in cases:
            with self.subTest(path=path):
                self.assert_spec_fails(spec_text(governs_line(AGENT, path)), problem)

    def test_duplicate_path_fails_naming_the_spec(self):
        self.assert_spec_fails(spec_text(governs_line(AGENT, SHARED, AGENT)),
                               f"path `{AGENT}` is listed twice")

    def test_line_without_paths_or_backticks_fails_naming_the_spec(self):
        self.assert_spec_fails(spec_text(GOVERNS + " "), "**Governs** line lists no path")
        self.assert_spec_fails(spec_text(GOVERNS + " " + AGENT),
                               f"malformed **Governs** item {AGENT!r}, expected `<path>`")


if __name__ == "__main__":
    unittest.main()
