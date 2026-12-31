"""Tests for the Gate's test changes (spec 005 User Story 8), on GateFixture."""

import sys

sys.dont_write_bytecode = True

import json
import os

# tests.test_gate puts factory/bin on sys.path, so it comes first.
from tests.test_gate import JOB, GateFixture
from tests.test_ledger_create import git
import factory_config
import factory_gate

SETTING = {
    "paths": ["tests/*.t"],
    "test": r"^test (\w+)?",
    "skip": r"\bskip\b",
    "assertion": r"\bassert\b",
}
BASE = {
    "tests/a.t": "test one\n  assert x\n  assert y\ntest two\n  assert z\n",
    "tests/b.t": "test three\n  assert x\n",
    # "test " alone matches `test` with no name, which is ignored.
    "tests/gone.t": "test four\ntest \n  assert x\n",
}
CHANGED = {
    "write": {"tests/a.t": "test one\n  skip skip\n  assert x\n",
              "tests/b.t": "test three\n  assert changed\n"},
    "remove": ["tests/gone.t"],
}
LISTED = [
    "- modified: tests/a.t",
    "- modified: tests/b.t",
    "- deleted: tests/gone.t",
    "- removed test: two",
    "- removed test: four",
    "- more skip lines: tests/a.t (0 -> 1)",
    "- fewer assertion lines: tests/a.t (3 -> 1)",
]


def counts(files=0, removed=0, skips=0, assertions=0):
    return (f"- Test changes: {files} files modified or deleted, {removed} tests removed, "
            f"{skips} files with more skip lines, {assertions} files with fewer assertion "
            f"lines.")


class TestChangesFixture(GateFixture):
    def setUp(self):
        super().setUp()
        self.base_commit(BASE)

    def set_setting(self, value=SETTING):
        self.local.write_text(json.dumps({"test_changes": value}), encoding="utf-8")

    def gate_record(self):
        code, _, err = self.run_gate()
        self.assertEqual(err, "")
        self.assertIn(code, (0, 1))
        return self.record_text()

    def changes(self, text):
        return self.section(text, "## Test changes").split("\n")

    def last_summary(self, text):
        return self.section(text, "## Summary").split("\n")[-1]


class GateTestChangesTest(TestChangesFixture):
    def test_us8_lists_each_change_with_counts(self):
        self.set_setting()
        self.commit(**CHANGED)
        text = self.gate_record()
        self.assertEqual(self.changes(text), LISTED)
        self.assertEqual(self.last_summary(text), counts(3, 2, 1, 1))
        lines = text.split("\n")
        positions = [lines.index(h) for h in ("## Protected paths", "## Test changes",
                                              "## checks.sh")]
        self.assertEqual(positions, sorted(positions))

    def test_us8_a_test_moved_with_its_name_kept_is_not_removed(self):
        self.set_setting()
        self.commit(write={"tests/a.t": "test one\n  assert x\n  assert y\n  assert z\n",
                           "tests/new.t": "test two\n"})
        text = self.gate_record()
        self.assertEqual(self.changes(text), ["- modified: tests/a.t"])
        self.assertEqual(self.last_summary(text), counts(files=1))

    def test_us8_one_of_two_same_named_tests_removed_is_listed_once(self):
        self.base_commit({"tests/c.t": "test one\n"})
        self.set_setting()
        self.commit(write={"tests/c.t": "nothing\n"})
        self.assertEqual(self.changes(self.gate_record()),
                         ["- modified: tests/c.t", "- removed test: one"])

    def test_us8_a_rename_is_a_delete_and_crlf_and_other_files_do_not_count(self):
        self.set_setting()
        self.commit(write={"src/app.t": "skip\n"}, rename=[("tests/b.t", "tests/moved.t")])
        text = self.gate_record()
        self.assertEqual(self.changes(text), ["- deleted: tests/b.t"])
        self.reset()
        self.commit(write={"tests/b.t": "test three\r\n  assert x\r\n"})
        self.assertEqual(self.changes(self.gate_record()), ["- modified: tests/b.t"])

    def test_us8_only_added_test_files_give_none(self):
        self.set_setting()
        self.commit(write={"tests/new.t": "test five\n  skip\n"})
        text = self.gate_record()
        self.assertEqual(self.changes(text), ["None."])
        self.assertEqual(self.last_summary(text), counts())

    def test_us8_reads_git_objects_not_the_working_tree(self):
        self.set_setting()
        self.commit(write={"tests/b.t": "test three\n  assert x\n  more\n"})
        (self.workspace / "tests" / "b.t").write_bytes(b"skip\n")
        self.assertEqual(self.changes(self.gate_record()), ["- modified: tests/b.t"])

    def test_us8_an_absent_setting_is_not_configured(self):
        self.commit(**CHANGED)
        text = self.gate_record()
        self.assertEqual(self.changes(text), ["Not configured."])
        self.assertNotIn("Test changes:", self.section(text, "## Summary"))

    def test_us8_a_malformed_setting_exits_2_and_writes_nothing(self):
        ran = self.dir / "ran"
        self.set_checks(f"#!/bin/sh\ntouch '{ran.as_posix()}'\nexit 0\n")
        self.commit(**CHANGED)
        missing = {key: value for key, value in SETTING.items() if key != "skip"}
        cases = [None, "tests", [], {}, missing, {**SETTING, "extra": "x"},
                 {**SETTING, "paths": "tests/*"}, {**SETTING, "paths": [1]},
                 {**SETTING, "test": 1}, {**SETTING, "test": "("},
                 {**SETTING, "skip": "["}, {**SETTING, "assertion": "*"},
                 {**SETTING, "assertion": None}, {**SETTING, "test": r"^test \w+"}]
        for value in cases:
            with self.subTest(value=value):
                self.set_setting(value)
                self.assert_refused("test_changes")
                with self.assertRaisesRegex(factory_gate.GateError, "test_changes"):
                    self.merge()
                self.assertEqual(list((self.job_dir / "round-1").iterdir()), [])
        self.assertFalse(ran.exists())

    def test_us8_the_verdict_exit_code_and_line_do_not_change(self):
        for status in (0, 1):
            with self.subTest(status=status):
                self.set_checks(f"#!/bin/sh\necho checks\nexit {status}\n")
                self.reset()
                self.commit(**CHANGED)
                self.local.unlink(missing_ok=True)
                without = self.run_gate()
                self.set_setting()
                configured = self.run_gate()
                self.assertEqual(configured, without)
                self.assertEqual(configured[0], status)
                self.assertEqual(self.changes(self.record_text()), LISTED)

    def merge(self):
        config = factory_config.load("factory_gate", self.shipped, self.local,
                                     factory_config.HostRegistry(self.hosts))
        return factory_gate.merge_run(self.jobs, JOB, config, self.hosts, self.main, os.environ)

    def test_us8_the_merge_time_run_writes_the_same_section(self):
        self.set_setting()
        self.commit(**CHANGED)
        self.assertEqual(self.merge()[0], "PASS")
        text = (self.job_dir / "round-1" / "merge-checks.md").read_bytes().decode("utf-8")
        self.assertEqual(self.changes(text), LISTED)
        self.assertEqual(self.last_summary(text), counts(3, 2, 1, 1))

    def reset(self):
        """Put the job branch back on origin/main."""
        git(self.workspace, "reset", "-q", "--hard", "origin/main")
