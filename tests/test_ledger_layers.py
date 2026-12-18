"""Tests for the Ledger's layers: the job core sits below the Gate and next (ADR 0214),
the agent-run layer sits between the core and the Ledger's command line (ADR 0215), the
moves layer sits between the core and the Ledger's command line, the Gate and next
(ADR 0227), and for the rule that no tool imports upward from inside a function (ADR 0223).

The tests parse the source with ast and import none of the tools they check.
factory_ledger.py, factory_jobs.py, factory_runs.py and factory_moves.py hold no
import of factory_gate or factory_next inside a function or method, and
factory_jobs.py imports neither anywhere. factory_runs.py never imports
factory_ledger, factory_gate, factory_next or factory_route, and no function,
method or lambda in it imports any factory_* module. factory_jobs.py never
imports factory_runs or factory_moves, at the top or in a function.
factory_moves.py never imports factory_ledger, factory_gate or factory_next. In
factory_jobs.py and factory_moves.py no section uses a name a later section
defines (ADR 0224). No function, method or lambda in any *.py file directly in
factory/bin/ imports a factory_* module: each tool imports what it needs at the
top, so a dependency can only point down.
"""

import sys

sys.dont_write_bytecode = True

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
UPWARD = ("factory_gate", "factory_next")
ABOVE_RUNS = ("factory_ledger", "factory_gate", "factory_next", "factory_route")
RUNS_LAYER = ("factory_runs",)
ABOVE_MOVES = ("factory_ledger", "factory_gate", "factory_next")
MOVES_LAYER = ("factory_moves",)
FACTORY_PREFIX = "factory_"
SECTION_PREFIX = "# ---- "


def imported_modules(node):
    """The top-level module names an import or from-import node names."""
    if isinstance(node, ast.Import):
        return [alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and not node.level:
        return [node.module.split(".")[0]]
    return []


def matching_imports(source, in_functions_only, matches):
    """(line, module) for each import whose module matches; only inside functions when asked."""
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
                if matches(module):
                    found.add((node.lineno, module))
    return sorted(found)


def upward_imports(source, in_functions_only, modules=UPWARD):
    """(line, module) for each import of one of the modules; only inside functions when asked."""
    return matching_imports(source, in_functions_only, lambda module: module in modules)


def factory_imports_in_functions(source):
    """(line, module) for each import of a factory_* module inside a function or lambda."""
    return matching_imports(source, True, lambda module: module.startswith(FACTORY_PREFIX))


def section_name(line):
    """The name in a section comment line: `# ---- <name> ----`."""
    return line.strip("#- ")


def section_starts(source):
    """(line, name) for each section comment line, in file order."""
    return [(number, section_name(line))
            for number, line in enumerate(source.splitlines(), start=1)
            if line.startswith(SECTION_PREFIX)]


def defined_names(node):
    """The top-level names a module-level statement defines."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return [n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name)]
    return []


def bound_names(node):
    """The names a top-level function or class binds itself, inside its own body."""
    bound = set()
    for inner in ast.walk(node):
        if isinstance(inner, ast.Name) and not isinstance(inner.ctx, ast.Load):
            bound.add(inner.id)
        elif isinstance(inner, ast.arg):
            bound.add(inner.arg)
        elif isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if inner is not node:
                bound.add(inner.name)
        elif isinstance(inner, (ast.Import, ast.ImportFrom)):
            bound.update((alias.asname or alias.name).split(".")[0] for alias in inner.names)
        elif isinstance(inner, ast.ExceptHandler) and inner.name:
            bound.add(inner.name)
        elif isinstance(inner, (ast.Global, ast.Nonlocal)):
            bound.update(inner.names)
    return bound


def forward_links(source):
    """(from section, to section, name) for each top-level function or class that uses a name
    a later section defines; names above the first section comment are in section ""."""
    starts = section_starts(source)
    names = [""] + [name for _, name in starts]

    def section_of(line):
        return sum(1 for start, _ in starts if start < line)

    tree = ast.parse(source)
    defined = {}
    for node in tree.body:
        for name in defined_names(node):
            defined.setdefault(name, section_of(node.lineno))
    found = set()
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        own = section_of(node.lineno)
        bound = bound_names(node)
        for inner in ast.walk(node):
            if (isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Load)
                    and inner.id not in bound and defined.get(inner.id, own) > own):
                found.add((names[own], names[defined[inner.id]], inner.id))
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

    def test_it_finds_every_module_above_the_run_layer(self):
        source = ("import json\nimport factory_ledger\nfrom factory_gate import GateError\n"
                  "import factory_next as nxt\n\n\ndef f():\n    from factory_route import route\n")
        self.assertEqual(upward_imports(source, False, ABOVE_RUNS),
                         [(2, "factory_ledger"), (3, "factory_gate"), (4, "factory_next"),
                          (8, "factory_route")])

    def test_the_run_layer_may_import_the_core(self):
        source = "import factory_config\nimport factory_hosts\nfrom factory_jobs import TOOL\n"
        self.assertEqual(upward_imports(source, False, ABOVE_RUNS), [])

    def test_it_finds_an_import_of_the_run_layer(self):
        source = ("import json\nfrom factory_runs import read_runs\n\n\ndef f():\n"
                  "    import factory_runs\n")
        self.assertEqual(upward_imports(source, False, RUNS_LAYER),
                         [(2, "factory_runs"), (6, "factory_runs")])

    def test_it_finds_an_import_of_the_moves_layer(self):
        source = ("import json\nfrom factory_moves import move\n\n\ndef f():\n"
                  "    import factory_moves\n")
        self.assertEqual(upward_imports(source, False, MOVES_LAYER),
                         [(2, "factory_moves"), (6, "factory_moves")])
        self.assertEqual(upward_imports(source, True, MOVES_LAYER), [(6, "factory_moves")])

    def test_it_finds_every_module_above_the_moves_layer(self):
        source = ("import json\nimport factory_ledger\nfrom factory_gate import GateError\n"
                  "\n\ndef f():\n    import factory_next as nxt\n")
        self.assertEqual(upward_imports(source, False, ABOVE_MOVES),
                         [(2, "factory_ledger"), (3, "factory_gate"), (7, "factory_next")])

    def test_the_moves_layer_may_import_the_core(self):
        source = "import factory_forge\nfrom factory_jobs import TOOL, git\n"
        self.assertEqual(upward_imports(source, False, ABOVE_MOVES), [])

    def test_it_finds_any_factory_import_in_a_function_or_method(self):
        source = ("import factory_config\n\n\ndef f():\n    import factory_jobs\n"
                  "    from factory_hosts import run_log\n    import json\n\n\n"
                  "class A:\n    def run(self):\n        from factory_config import load\n")
        self.assertEqual(factory_imports_in_functions(source),
                         [(5, "factory_jobs"), (6, "factory_hosts"), (12, "factory_config")])

    def test_a_top_level_factory_import_is_not_an_in_function_import(self):
        source = ("import factory_jobs\nfrom factory_hosts import run_log\n\n\ndef f():\n"
                  "    return factory_jobs, run_log\n")
        self.assertEqual(factory_imports_in_functions(source), [])

    def test_it_finds_a_use_of_a_later_section(self):
        source = ("# ---- first ----\n\ndef f():\n    return g() + LIMIT\n\n\n"
                  "# ---- second ----\n\nLIMIT = 3\n\n\ndef g():\n    return 1\n")
        self.assertEqual(forward_links(source),
                         [("first", "second", "LIMIT"), ("first", "second", "g")])

    def test_a_use_of_an_earlier_or_the_same_section_is_not_found(self):
        source = ("# ---- first ----\n\ndef f():\n    return 1\n\n\n"
                  "def h():\n    return f()\n\n\n"
                  "# ---- second ----\n\nclass G:\n    def run(self):\n        return f() + h()\n")
        self.assertEqual(forward_links(source), [])

    def test_a_name_the_function_binds_itself_is_not_found(self):
        source = ("# ---- first ----\n\ndef f(g):\n    LIMIT = 2\n    return g + LIMIT\n\n\n"
                  "# ---- second ----\n\nLIMIT = 3\n\n\ndef g():\n    return 1\n")
        self.assertEqual(forward_links(source), [])

    def test_a_name_above_the_first_section_is_not_found(self):
        source = ("LIMIT = 3\n\n\ndef base():\n    return LIMIT\n\n\n"
                  "# ---- first ----\n\ndef f():\n    return base() + LIMIT\n")
        self.assertEqual(forward_links(source), [])


class LayersTest(unittest.TestCase):
    def test_no_in_function_import_of_the_gate_or_next(self):
        for name in ("factory_ledger.py", "factory_jobs.py", "factory_runs.py",
                     "factory_moves.py"):
            with self.subTest(file=name):
                self.assertEqual(upward_imports(tool_source(name), True), [])

    def test_the_job_core_never_imports_the_gate_or_next(self):
        self.assertEqual(upward_imports(tool_source("factory_jobs.py"), False), [])

    def test_the_run_layer_never_imports_the_ledger_the_gate_next_or_the_router(self):
        self.assertEqual(upward_imports(tool_source("factory_runs.py"), False, ABOVE_RUNS), [])

    def test_the_run_layer_has_no_factory_import_in_a_function(self):
        self.assertEqual(factory_imports_in_functions(tool_source("factory_runs.py")), [])

    def test_the_job_core_never_imports_the_run_layer(self):
        self.assertEqual(upward_imports(tool_source("factory_jobs.py"), False, RUNS_LAYER), [])

    def test_the_job_core_never_imports_the_moves_layer(self):
        self.assertEqual(upward_imports(tool_source("factory_jobs.py"), False, MOVES_LAYER), [])

    def test_the_moves_layer_never_imports_the_ledger_the_gate_or_next(self):
        self.assertEqual(upward_imports(tool_source("factory_moves.py"), False, ABOVE_MOVES), [])

    def test_no_section_of_the_core_or_the_moves_layer_uses_a_later_section(self):
        for name in ("factory_jobs.py", "factory_moves.py"):
            with self.subTest(file=name):
                self.assertEqual(forward_links(tool_source(name)), [])

    def test_no_tool_imports_a_factory_module_in_a_function(self):
        paths = sorted(BIN_DIR.glob("*.py"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(file=path.name):
                self.assertEqual(factory_imports_in_functions(tool_source(path.name)), [])


if __name__ == "__main__":
    unittest.main()
