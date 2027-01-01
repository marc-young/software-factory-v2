"""Tests for the Gate's base tests (spec 005 User Story 9), on GateFixture.

The fixture checks run each tests/*.t file of the folder they run in as a shell
script, so a file restored from the merge base runs its old assertion.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import tempfile
from pathlib import Path
from unittest import mock

# tests.test_gate puts factory/bin on sys.path, so it comes first.
from tests.test_gate import JOB, GateFixture
from tests.test_ledger_create import git
import factory_config
import factory_gate
import factory_jobs

SETTING = {
    "paths": ["tests/*.t"],
    "test": r"^# test (\w+)",
    "skip": r"\bskip\b",
    "assertion": r"\bgrep\b",
    "run_base_tests": True,
}
BASE = {
    "app.txt": "old\n",
    "tests/a.t": "grep -q old app.txt\n",
    "tests/gone.t": "echo gone ran\n",
}
CHANGED = {"write": {"app.txt": "new\n", "tests/a.t": "grep -q new app.txt\n"}}
CHECKS = """#!/bin/sh
echo "$FACTORY_CHECKS $(git rev-parse --show-toplevel)" >> '{runs}'
status=0
for f in tests/*.t; do
  echo "run $f"
  sh "$f" || {{ echo "FAIL $f"; echo "$f" >> "$FACTORY_FAILED_TESTS"; status=1; }}
done
exit $status
"""


class GateBaseTestsTest(GateFixture):
    def setUp(self):
        super().setUp()
        self.base_commit(BASE)
        self.runs = self.dir / "runs"
        self.set_checks(CHECKS.format(runs=self.runs.as_posix()))
        self.set_setting()

    def set_setting(self, value=SETTING, **config):
        self.local.write_text(json.dumps({"test_changes": value, **config}), encoding="utf-8")

    def run_lines(self):
        """(FACTORY_CHECKS, folder) of every checks run."""
        if not self.runs.exists():
            return []
        return [tuple(line.split(" ", 1))
                for line in self.runs.read_text(encoding="utf-8").splitlines()]

    def base_section(self):
        lines = self.record_text().split("\n")
        return lines[lines.index("## Base tests"):]

    def base_log(self):
        return self.job_dir / "round-1" / "base-tests.log"

    def state(self):
        """What a base tests' run must leave unchanged."""
        return (git(self.workspace, "status", "--porcelain", "--untracked-files=all"),
                git(self.workspace, "rev-parse", "HEAD"),
                git(self.workspace, "branch", "--show-current"),
                git(self.workspace, "ls-files", "-s"),
                git(self.main, "worktree", "list", "--porcelain"))

    def assert_passes(self):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("GATE: PASS "), out)
        return out

    def merge(self):
        config = factory_config.load("factory_gate", self.shipped, self.local,
                                     factory_config.HostRegistry(self.hosts))
        return factory_gate.merge_run(self.jobs, JOB, config, self.hosts, self.main, os.environ)

    def test_us9_an_old_assertion_the_new_code_breaks_is_reported(self):
        self.commit(**CHANGED)
        before = self.state()
        self.assert_passes()
        self.assertEqual(self.state(), before)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: PASS\n"))
        section = self.base_section()
        self.assertEqual(section[:4], ["## Base tests", "Restored from the merge base:",
                                       "- tests/a.t", section[3]])
        self.assertRegex(section[3], r"^Exit 1 after \d+\.\d seconds\.$")
        self.assertEqual(section[4:], ["Failed tests:", "- tests/a.t", "```", "run tests/a.t",
                                       "FAIL tests/a.t", "run tests/gone.t", "gone ran",
                                       "```", ""])
        self.assertLess(text.index("\n## checks.sh\n"), text.index("\n## Base tests\n"))
        self.assertNotIn("FAIL tests/a.t", self.log_text())
        self.assertEqual(self.base_log().read_bytes().decode("utf-8"),
                         "run tests/a.t\nFAIL tests/a.t\nrun tests/gone.t\ngone ran\n")

    def test_us9_a_deleted_test_file_runs_in_a_folder_named_for_the_job(self):
        self.set_setting(gate_checks_mode="auto")
        self.commit(remove=["tests/gone.t"])
        before = self.state()
        self.assert_passes()
        self.assertEqual(self.state(), before)
        section = self.base_section()
        self.assertEqual(section[1:3], ["Restored from the merge base:", "- tests/gone.t"])
        self.assertTrue(section[3].startswith("Exit 0 after "), section)
        self.assertEqual(section[4], "Failed tests: none named.")
        self.assertIn("gone ran", section)
        first, second = self.run_lines()
        self.assertEqual(second[0], "full")
        tree = Path(second[1])
        self.assertEqual(tree.name, JOB)
        self.assertFalse(tree.resolve().is_relative_to(self.main))
        self.assertFalse(tree.parent.exists())

    def test_us9_a_flaky_pass_runs_the_base_tests(self):
        self.set_checks('#!/bin/sh\necho flaky >> "$FACTORY_FAILED_TESTS"\nexit 1\n')
        (self.main / "factory" / "rerun.sh").write_bytes(b"#!/bin/sh\nexit 0\n")
        self.commit(**CHANGED)
        code, out, _ = self.run_gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.base_section()[2], "- tests/a.t")

    def test_us9_no_second_run(self):
        added = {"write": {"tests/new.t": "true\n"}}
        failing = {"write": {"tests/a.t": "false\n"}}
        off = {**SETTING, "run_base_tests": False}
        absent = {k: v for k, v in SETTING.items() if k != "run_base_tests"}
        cases = [("added tests only", SETTING, added, 0), ("failed checks", SETTING, failing, 1),
                 ("off", off, CHANGED, 0), ("absent", absent, CHANGED, 0)]
        for name, setting, change, status in cases:
            with self.subTest(name):
                git(self.workspace, "reset", "-q", "--hard", "origin/main")
                self.runs.unlink(missing_ok=True)
                self.set_setting(setting)
                self.commit(**change)
                self.assertEqual(self.run_gate()[0], status)
                self.assertEqual(len(self.run_lines()), 1)
                self.assertNotIn("## Base tests", self.record_text())
                self.assertFalse(self.base_log().exists())

    def test_us9_a_merge_time_run_makes_no_second_run(self):
        self.commit(**CHANGED)
        self.assertEqual(self.merge()[0], "PASS")
        self.assertEqual(len(self.run_lines()), 1)
        folder = self.job_dir / "round-1"
        self.assertNotIn("## Base tests",
                         (folder / "merge-checks.md").read_text(encoding="utf-8"))
        self.assertFalse(self.base_log().exists())

    def test_us9_a_value_that_is_not_a_boolean_is_refused(self):
        self.commit(**CHANGED)
        for value in (None, 0, 1, "true"):
            with self.subTest(value=value):
                self.set_setting({**SETTING, "run_base_tests": value})
                self.assert_refused("test_changes")
                with self.assertRaisesRegex(factory_gate.GateError, "test_changes"):
                    self.merge()
                self.assertEqual(list((self.job_dir / "round-1").iterdir()), [])
        self.assertEqual(self.run_lines(), [])

    def assert_not_run(self, reason, runs=1):
        """The verdict and printed line are as with the setting off; nothing is left."""
        self.commit(**CHANGED)
        self.set_setting({**SETTING, "run_base_tests": False})
        without = self.run_gate()
        self.set_setting()
        self.runs.unlink()
        before = self.state()
        temporary = self.dir / "temporary"
        temporary.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(temporary)):
            self.assertEqual(self.run_gate(), without)
        self.assertEqual(without[0], 0)
        self.assertEqual(self.state(), before)
        self.assertEqual(list(temporary.iterdir()), [])
        self.assertEqual(len(self.run_lines()), runs)
        section = self.base_section()
        self.assertEqual(section[0], "## Base tests")
        self.assertRegex(section[1], f"^Not run: .*{reason}")
        self.assertEqual(section[2:], [""])

    def test_us9_a_worktree_that_cannot_be_added_is_not_run(self):
        # git keeps the worktree and fails when its post-checkout hook does.
        hook = self.main / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.assert_not_run("git worktree failed")

    def test_us9_files_that_cannot_be_restored_are_not_run(self):
        real = factory_jobs.git

        def git_without_checkout(workspace, *args, **kwargs):
            if args[0] == "checkout":
                raise factory_jobs.Refusal("cannot restore")
            return real(workspace, *args, **kwargs)

        with mock.patch.object(factory_jobs, "git", git_without_checkout):
            self.assert_not_run("cannot restore")

    def test_us9_a_log_that_cannot_be_saved_is_not_run(self):
        self.base_log().mkdir()
        self.assert_not_run("cannot write", runs=2)

    def test_us9_the_worktree_is_removed_when_an_exception_passes_through(self):
        self.commit(**CHANGED)
        before = self.state()
        real = factory_gate.run_checks
        trees = []

        def fail_in_the_tree(shell, script, workspace, env, args=()):
            if Path(workspace) == self.workspace:
                return real(shell, script, workspace, env, args)
            trees.append(Path(workspace))
            raise RuntimeError("boom")

        with mock.patch.object(factory_gate, "run_checks", fail_in_the_tree):
            code, _, err = self.run_gate()
        self.assertEqual(code, 2, err)
        self.assertFalse(trees[0].parent.exists())
        self.assertEqual(self.state(), before)
