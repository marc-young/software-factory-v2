"""Run the test modules in parallel, each in its own process.

The `tests` package's `load_tests` calls `load_package_tests` here, so the
standard discovery command (`python3 -B -m unittest discover -s tests -t .`)
runs every `tests/test_*.py` module as `python -B -m unittest tests.<module>`,
at most `FACTORY_TEST_WORKERS` at a time (default: the CPU count). A worker
count of 1 runs the ordinary in-process suite. See ADR 0142.
"""

import sys

sys.dont_write_bytecode = True

import atexit
import os
import re
import subprocess
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

WORKERS_ENV = "FACTORY_TEST_WORKERS"

# The slowest modules, started first. Keep it in line with the `ok` lines'
# seconds when a module becomes one of the slowest or stops being one.
SLOW_MODULES = ("test_update", "test_gate", "test_next", "test_ledger_merge")

RAN = re.compile(r"^Ran (\d+) tests?\b", re.MULTILINE)


class WorkerCountError(Exception):
    pass


def worker_count(environ):
    """Return the worker count that `environ` sets, or raise WorkerCountError."""
    value = environ.get(WORKERS_ENV, "")
    if value == "":
        return os.cpu_count() or 1
    if not (value.isascii() and value.isdigit()) or int(value) < 1:
        raise WorkerCountError(f"{WORKERS_ENV} must be a positive integer, not {value!r}")
    return int(value)


def module_names(package_dir):
    """Return the package's `test_*` module names, the slow ones first."""
    names = sorted(path.stem for path in Path(package_dir).glob("test_*.py"))
    slow = [name for name in SLOW_MODULES if name in names]
    return slow + [name for name in names if name not in slow]


def run_module(package, name, cwd):
    """Run one test module in its own process; return (output, code, tests, seconds)."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    start = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", f"{package}.{name}"],
        cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace")
    seconds = time.monotonic() - start
    ran = RAN.findall(done.stdout)
    return done.stdout, done.returncode, int(ran[-1]) if ran else 0, seconds


class ModuleFailure(unittest.TestCase):
    """One failing module, reported to unittest as one failure."""

    def __init__(self, module, output, tests):
        super().__init__()
        self.module = module
        self.output = output
        self.tests = tests

    def __str__(self):
        return self.module

    def shortDescription(self):
        return None

    def runTest(self):
        self.fail(self.output)

    def run(self, result=None):
        super().run(result)
        # The message is the module's own output, unchanged.
        for index, (test, _) in enumerate(result.failures):
            if test is self:
                result.failures[index] = (self, self.output)
        result.testsRun += self.tests - 1
        return result


class ParallelSuite(unittest.TestSuite):
    """Runs every test module of a package in its own process."""

    def __init__(self, package_dir, workers):
        super().__init__()
        self.package_dir = Path(package_dir)
        self.workers = workers

    def run(self, result, debug=False):
        package = self.package_dir.name
        names = module_names(self.package_dir)
        cwd = self.package_dir.parent
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = [pool.submit(run_module, package, name, cwd) for name in names]
            runs = [future.result() for future in futures]
        failing = []
        for name, (output, code, tests, seconds) in zip(names, runs):
            module = f"{package}.{name}"
            if code != 0 or tests == 0:
                failing.append(ModuleFailure(module, output, tests))
                continue
            sys.stderr.write(f"ok {module} ({tests} tests, {seconds:.1f}s)\n")
            result.testsRun += tests
        sys.stderr.flush()
        for failure in failing:
            failure.run(result)
        if failing:
            atexit.register(report_failing, [failure.module for failure in failing])
        return result


def report_failing(modules):
    sys.stderr.write("tests: failing modules: " + ", ".join(modules) + "\n")
    sys.stderr.flush()


def load_package_tests(loader, pattern, package_dir):
    """The package's `load_tests`: the parallel suite, or the ordinary one."""
    try:
        workers = worker_count(os.environ)
    except WorkerCountError as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(2)
    if workers == 1:
        return loader.discover(start_dir=str(package_dir), pattern=pattern)
    return ParallelSuite(package_dir, workers)
