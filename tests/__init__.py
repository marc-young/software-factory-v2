"""The test suite.

Discovery calls `load_tests`, which runs every test module in its own
process, several at a time (see `tests/parallel.py`).
"""

import sys

sys.dont_write_bytecode = True

from pathlib import Path

from tests.parallel import load_package_tests


def load_tests(loader, tests, pattern):
    return load_package_tests(loader, pattern, Path(__file__).resolve().parent)
