"""Tests for the Ledger's layers: the job core sits below the Gate and next (ADR 0214).

The tests parse the source with ast and import none of the tools they check.
factory_ledger.py and factory_jobs.py hold no import of factory_gate or
factory_next inside a function or method, and factory_jobs.py imports neither
anywhere.
"""

import sys

sys.dont_write_bytecode = True

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
UPWARD = ("factory_gate", "factory_next")


def imported_modules(node):
    """The top-level module names an import or from-import node names."""
    if isinstance(node, ast.Import):
        return [alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and not node.level:
        return [node.module.split(".")[0]]
    return []


def upward_imports(source, in_functions_only):
    """(line, module) for each import of an UPWARD module; only inside functions when asked."""
    tree = ast.parse(source)
    if in_functions_only:
        scopes = [n for n in ast.walk(tree)
                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))]
    else:
        scopes = [tree]
    found = set()
    for scope in scopes:
        for node in ast.walk(scope):
            for module in imported_modules(node):
                if module in UPWARD:
                    found.add((node.lineno, module))
    return sorted(found)


def tool_source(name):
    return (BIN_DIR / name).read_text(encoding="utf-8")


class CheckerTest(unittest.TestCase):
    def test_it_finds_an_import_inside_a_function(self):
        source = "import os\n\n\ndef f():\n    import factory_gate\n    return os\n"
        self.assertEqual(upward_imports(source, True), [(5, "factory_gate")])

    def test_it_finds_a_from_import_inside_a_method(self):
        source = ("class A:\n    def run(self):\n"
                  "        from factory_next import run_next\n        return run_next\n")
        self.assertEqual(upward_imports(source, True), [(3, "factory_next")])

    def test_it_finds_a_top_level_import_in_the_core(self):
        source = "import json\nimport factory_gate\nfrom factory_next import run_next\n"
        self.assertEqual(upward_imports(source, False),
                         [(2, "factory_gate"), (3, "factory_next")])

    def test_a_top_level_import_is_not_an_in_function_import(self):
        source = "import factory_gate\n\n\ndef f():\n    return factory_gate\n"
        self.assertEqual(upward_imports(source, True), [])

    def test_other_modules_are_not_flagged(self):
        source = "import factory_config\n\n\ndef f():\n    import factory_forge\n"
        self.assertEqual(upward_imports(source, False), [])


class LayersTest(unittest.TestCase):
    def test_no_in_function_import_of_the_gate_or_next(self):
        for name in ("factory_ledger.py", "factory_jobs.py"):
            with self.subTest(file=name):
                self.assertEqual(upward_imports(tool_source(name), True), [])

    def test_the_job_core_never_imports_the_gate_or_next(self):
        self.assertEqual(upward_imports(tool_source("factory_jobs.py"), False), [])


if __name__ == "__main__":
    unittest.main()
