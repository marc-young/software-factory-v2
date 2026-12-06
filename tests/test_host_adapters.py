"""Runs every host adapter's own tests (factory/hosts/*/tests/test_*.py).

Adapter folders are named after their host and aren't importable packages, so
each test module is loaded from its file and handed to unittest through the
load_tests protocol. The standard discovery command then runs them.
"""

import sys

sys.dont_write_bytecode = True

import importlib.util
import re
from pathlib import Path

HOSTS_DIR = Path(__file__).resolve().parent.parent / "factory" / "hosts"


def load_tests(loader, tests, pattern):
    for test_file in sorted(HOSTS_DIR.glob("*/tests/test_*.py")):
        adapter = test_file.parent.parent.name
        name = "host_tests_" + re.sub(r"\W", "_", f"{adapter}_{test_file.stem}")
        spec = importlib.util.spec_from_file_location(name, test_file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        tests.addTests(loader.loadTestsFromModule(module))
    return tests
