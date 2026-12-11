"""Tests for the parallel run of the test modules (tests/parallel.py).

They never run the real suite: each run uses a fake `tests` package in a
temporary folder, with the real `__init__.py` and `parallel.py` copied in.
"""

import sys

sys.dont_write_bytecode = True

import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from tests import parallel

TESTS_DIR = Path(__file__).resolve().parent

PASSING = """
import unittest

class PassTest(unittest.TestCase):
{methods}
"""

MODULES = {
    "test_a_pass": PASSING.format(methods="    def test_one(self):\n        pass\n\n"
                                          "    def test_two(self):\n        pass\n"),
    "test_b_fail": """
import unittest

class FailTest(unittest.TestCase):
    def test_passes(self):
        pass

    def test_fails(self):
        self.fail("demo")
""",
    "test_c_crash": 'raise RuntimeError("boom")\n',
    "test_d_empty": """
import unittest

class EmptyTest(unittest.TestCase):
    pass
""",
    "test_gate": PASSING.format(methods="    def test_one(self):\n        pass\n"),
    "test_next": PASSING.format(methods="    def test_one(self):\n        pass\n"),
}

OK_LINE = re.compile(r"^ok (tests\.\w+) \((\d+) tests, \d+\.\ds\)$", re.MULTILINE)


class FakeSuite:
    """A temporary folder holding a fake `tests` package."""

    def __init__(self, modules):
        self.root = Path(tempfile.mkdtemp())
        package = self.root / "tests"
        package.mkdir()
        shutil.copyfile(TESTS_DIR / "__init__.py", package / "__init__.py")
        shutil.copyfile(TESTS_DIR / "parallel.py", package / "parallel.py")
        for name, body in modules.items():
            (package / f"{name}.py").write_text(textwrap.dedent(body), encoding="utf-8")

    def run(self, workers):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop(parallel.WORKERS_ENV, None)
        if workers is not None:
            env[parallel.WORKERS_ENV] = workers
        return subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
            cwd=self.root, env=env, capture_output=True, text=True, errors="replace")

    def bytecode(self):
        return [path for path in self.root.rglob("*")
                if path.name == "__pycache__" or path.suffix == ".pyc"]

    def remove(self):
        shutil.rmtree(self.root, ignore_errors=True)


class WorkerCountTest(unittest.TestCase):
    def test_unset_is_the_cpu_count(self):
        with mock.patch.object(os, "cpu_count", return_value=6):
            self.assertEqual(parallel.worker_count({}), 6)

    def test_unset_is_one_without_a_cpu_count(self):
        with mock.patch.object(os, "cpu_count", return_value=None):
            self.assertEqual(parallel.worker_count({}), 1)

    def test_empty_is_the_cpu_count(self):
        with mock.patch.object(os, "cpu_count", return_value=6):
            self.assertEqual(parallel.worker_count({parallel.WORKERS_ENV: ""}), 6)

    def test_a_positive_integer_is_the_count(self):
        self.assertEqual(parallel.worker_count({parallel.WORKERS_ENV: "3"}), 3)
        self.assertEqual(parallel.worker_count({parallel.WORKERS_ENV: "1"}), 1)

    def test_other_values_are_refused(self):
        for value in ("0", "-2", "abc", "1.5", "+3", " 2"):
            with self.subTest(value=value):
                with self.assertRaises(parallel.WorkerCountError) as caught:
                    parallel.worker_count({parallel.WORKERS_ENV: value})
                self.assertIn(parallel.WORKERS_ENV, str(caught.exception))
                self.assertIn(repr(value), str(caught.exception))


class ModuleNamesTest(unittest.TestCase):
    def test_slow_modules_first_then_name_order(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("test_b", "test_next", "test_a", "test_gate", "helper", "test_ledger_merge"):
                Path(folder, f"{name}.py").write_text("", encoding="utf-8")
            self.assertEqual(parallel.module_names(folder),
                             ["test_gate", "test_next", "test_ledger_merge", "test_a", "test_b"])


class ParallelRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = FakeSuite(MODULES)
        cls.done = cls.suite.run("4")
        cls.output = cls.done.stderr

    @classmethod
    def tearDownClass(cls):
        cls.suite.remove()

    def test_the_run_fails(self):
        self.assertNotEqual(self.done.returncode, 0)

    def test_passing_modules_get_ok_lines_in_the_fixed_order(self):
        self.assertEqual(OK_LINE.findall(self.output),
                         [("tests.test_gate", "1"), ("tests.test_next", "1"),
                          ("tests.test_a_pass", "2")])

    def test_failing_crashing_and_empty_modules_fail(self):
        headers = re.findall(r"^FAIL: (tests\.\w+)$", self.output, re.MULTILINE)
        self.assertEqual(headers, ["tests.test_b_fail", "tests.test_c_crash", "tests.test_d_empty"])

    def test_a_failing_module_keeps_its_own_fail_line(self):
        self.assertRegex(self.output, re.compile(
            r"^FAIL: test_fails \(tests\.test_b_fail\.", re.MULTILINE))
        self.assertIn("AssertionError: demo", self.output)
        self.assertIn("RuntimeError: boom", self.output)

    def test_ran_counts_the_modules_tests(self):
        # 1 + 1 + 2 passing and 2 in test_b_fail; test_c_crash stops before
        # its `Ran` line and test_d_empty ran none.
        self.assertRegex(self.output, re.compile(r"^Ran 6 tests in ", re.MULTILINE))

    def test_the_last_line_names_the_failing_modules(self):
        self.assertEqual(self.output.splitlines()[-1],
                         "tests: failing modules: tests.test_b_fail, tests.test_c_crash, "
                         "tests.test_d_empty")

    def test_no_bytecode_is_written(self):
        self.assertEqual(self.suite.bytecode(), [])


class OtherRunsTest(unittest.TestCase):
    def setUp(self):
        self.suite = None

    def tearDown(self):
        if self.suite:
            self.suite.remove()

    def test_a_passing_suite_passes(self):
        self.suite = FakeSuite({name: MODULES[name] for name in ("test_a_pass", "test_gate")})
        done = self.suite.run("2")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(OK_LINE.findall(done.stderr)), 2)
        self.assertRegex(done.stderr, re.compile(r"^Ran 3 tests in ", re.MULTILINE))
        self.assertNotIn("failing modules", done.stderr)

    def test_one_worker_runs_the_ordinary_suite(self):
        self.suite = FakeSuite(MODULES)
        done = self.suite.run("1")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("ok tests.", done.stderr)
        self.assertNotIn("failing modules", done.stderr)
        self.assertRegex(done.stderr, re.compile(r"^Ran 7 tests in ", re.MULTILINE))
        self.assertEqual(self.suite.bytecode(), [])

    def test_a_bad_worker_count_stops_before_any_test(self):
        self.suite = FakeSuite(MODULES)
        for value in ("0", "-2", "abc"):
            with self.subTest(value=value):
                done = self.suite.run(value)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
                self.assertEqual(done.stderr.splitlines(),
                                 [f"{parallel.WORKERS_ENV} must be a positive integer, not {value!r}"])


if __name__ == "__main__":
    unittest.main()
