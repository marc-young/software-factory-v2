"""Tests for the agent-run row's field contract (spec 008 FR-034, ADR 0230).

The list of keys is spec 008's Agent-run row fields table, read at run time. It
is checked two ways: a row the run tool writes has exactly the table's keys,
and every row key that health (019) or the OpenTelemetry export (027) reads is
in the table. The rows come from a sync through the Ledger with the run tests'
fake adapter and fixture runs, in a temporary jobs folder. The reads come from
a function-scoped `ast` scan of the two modules' source. No real job folder,
host run record or forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

from tests.test_ledger_runs import FakeAdapter, RunsFixture

SPEC = ROOT / "specs" / "008-cost-and-agent-runs" / "spec.md"
SPEC_NAME = "specs/008-cost-and-agent-runs/spec.md"
HEADING = "### Agent-run row fields"
TABLE_HEAD = ["| Key | Type | Null when | Meaning | Read by |", "|---|---|---|---|---|"]
KEY_CELL = re.compile(r"^`([a-z_]+)`$")
TYPES = ("string", "integer", "number", "boolean", "object")
READ_BY = re.compile(r"^(?:none|\d{3}(?:, \d{3})*)$")

# The reader functions of each module, and the variables in each that hold an agent-run row.
# A nested function is covered by its enclosing function's body. Other variables in these
# functions (events, records, health's report rows) are not rows and are not scanned.
SCOPED = {
    "factory_health.py": {
        "who_of": {"row"},
        "latest": {"row"},
        "job_events": {"row", "r", "builder"},
        "resumed_rows": {"r", "limit"},
        "exposed": {"row"},
    },
    "factory_otel.py": {
        "kept_runs": {"row"},
        "run_attributes": {"row"},
        "spans": {"row"},
    },
}


class TableError(Exception):
    """Spec 008's Agent-run row fields table is missing or malformed."""


def read_table(text):
    """The keys of the Agent-run row fields table in spec 008's text, in table order."""
    lines = text.splitlines()
    if HEADING not in lines:
        raise TableError(f"{SPEC_NAME} has no '{HEADING}' table")
    rows = []
    for line in lines[lines.index(HEADING) + 1:]:
        if line.startswith("|"):
            rows.append(line)
        elif rows or line.startswith("#"):
            break
    if rows[:2] != TABLE_HEAD:
        raise TableError(f"{SPEC_NAME}: the '{HEADING}' table does not start with "
                         f"'{TABLE_HEAD[0]}'")
    keys = []
    for line in rows[2:]:
        cells = [cell.strip() for cell in line.strip()[1:-1].split("|")]
        if not line.rstrip().endswith("|") or len(cells) != len(TABLE_HEAD[0].split("|")) - 2:
            raise TableError(f"{SPEC_NAME}: malformed '{HEADING}' row: {line}")
        if "" in cells:
            raise TableError(f"{SPEC_NAME}: '{HEADING}' row has an empty cell: {line}")
        key, kind, _, _, read_by = cells
        match = KEY_CELL.match(key)
        if match is None or kind not in TYPES or not READ_BY.match(read_by):
            raise TableError(f"{SPEC_NAME}: malformed '{HEADING}' row: {line}")
        if match.group(1) in keys:
            raise TableError(f"{SPEC_NAME}: '{HEADING}' lists {match.group(1)} twice")
        keys.append(match.group(1))
    return keys


def row_problems(rows, keys):
    """One line per written row key the table lacks and per table key a written row lacks."""
    problems = []
    for row in rows:
        problems += [f"row {row.get('id')} has key {key}, which {SPEC_NAME}'s '{HEADING}' "
                     f"does not list" for key in row if key not in keys]
        problems += [f"row {row.get('id')} lacks key {key}, which {SPEC_NAME}'s '{HEADING}' "
                     f"lists" for key in keys if key not in row]
    return problems


def constant_strings(node):
    """The strings of a tuple or list of string constants, else None."""
    if isinstance(node, (ast.Tuple, ast.List)) and all(
            isinstance(item, ast.Constant) and isinstance(item.value, str) for item in node.elts):
        return [item.value for item in node.elts]
    return None


def scan(node, variables, bound, reads, unresolved):
    """Collect the keys of each <var>.get(<key>) and <var>[<key>] on a row variable."""
    strings = constant_strings(node.iter) if isinstance(node, ast.For) else None
    if strings is not None and isinstance(node.target, ast.Name):
        scan(node.iter, variables, bound, reads, unresolved)
        inner = dict(bound, **{node.target.id: strings})
        for child in node.body:
            scan(child, variables, inner, reads, unresolved)
        for child in node.orelse:
            scan(child, variables, bound, reads, unresolved)
        return
    key = None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
            and node.func.value.id in variables):
        key = node.args[0] if node.args else node
    elif (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
            and node.value.id in variables):
        key = node.slice
    if key is not None:
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            reads.add(key.value)
        elif isinstance(key, ast.Name) and key.id in bound:
            reads.update(bound[key.id])
        else:
            unresolved.append(ast.unparse(node))
    for child in ast.iter_child_nodes(node):
        scan(child, variables, bound, reads, unresolved)


def reader_problems(module, source, keys):
    """One line per SCOPED function the module lacks, unresolvable read and unlisted key."""
    functions = {node.name: node for node in ast.parse(source).body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    problems = []
    for name, variables in SCOPED[module].items():
        function = functions.get(name)
        if function is None:
            problems.append(f"{module} has no function {name}, which SCOPED names")
            continue
        reads, unresolved = set(), []
        for statement in function.body:
            scan(statement, variables, {}, reads, unresolved)
        problems += [f"{module}: {name} reads {read}, whose key the scan cannot resolve"
                     for read in unresolved]
        problems += [f"{module}: {name} reads row key {key}, which {SPEC_NAME}'s '{HEADING}' "
                     f"does not list" for key in sorted(reads) if key not in keys]
    return problems


def module_source(module):
    return (BIN_DIR / module).read_text(encoding="utf-8")


def changed(source, anchor, added):
    """The source with the added line put before the anchor line, which must be there once."""
    if source.count(anchor) != 1:
        raise AssertionError(f"the anchor {anchor!r} is not in the source exactly once")
    return source.replace(anchor, added + anchor)


class TableTest(unittest.TestCase):
    def test_the_table_reads(self):
        self.assertIn("resumes", read_table(SPEC.read_text(encoding="utf-8")))

    def test_a_missing_table_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace(HEADING, "### Other fields")
        with self.assertRaisesRegex(TableError, re.escape(f"no '{HEADING}' table")):
            read_table(text)

    def test_a_changed_header_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace(TABLE_HEAD[0], "| Key | Type |")
        with self.assertRaisesRegex(TableError, "does not start with"):
            read_table(text)

    def test_a_malformed_row_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace("| `resumes` | integer |",
                                                        "| `resumes` | count |")
        with self.assertRaisesRegex(TableError, "malformed .* row: \\| `resumes`"):
            read_table(text)

    def test_an_empty_cell_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace("| `resumes` | integer |",
                                                        "| `resumes` |  |")
        with self.assertRaisesRegex(TableError, "empty cell: \\| `resumes`"):
            read_table(text)

    def test_a_key_listed_twice_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace("| `resumes` |", "| `turns` |")
        with self.assertRaisesRegex(TableError, "lists turns twice"):
            read_table(text)


class FieldTestCase(unittest.TestCase):
    def keys(self):
        try:
            return read_table(SPEC.read_text(encoding="utf-8"))
        except TableError as e:
            self.fail(str(e))


class WriterSideTest(RunsFixture, FieldTestCase):
    """A row the run tool writes has exactly the table's keys."""

    def written_rows(self):
        self.make_job()
        self.sync(adapter=FakeAdapter([self.saving_builder(), self.reviewer()]))
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        return rows

    def test_a_written_row_has_exactly_the_listed_keys(self):
        problems = row_problems(self.written_rows(), self.keys())
        self.assertEqual(problems, [], "\n".join(problems))

    def test_an_extra_key_is_reported(self):
        rows = self.written_rows()
        rows[0]["extra_key"] = None
        self.assertEqual(row_problems(rows, self.keys()),
                         [f"row b1 has key extra_key, which {SPEC_NAME}'s '{HEADING}' "
                          f"does not list"])

    def test_a_missing_key_is_reported(self):
        rows = self.written_rows()
        del rows[1]["resumes"]
        self.assertEqual(row_problems(rows, self.keys()),
                         [f"row rv1 lacks key resumes, which {SPEC_NAME}'s '{HEADING}' lists"])


class ReaderSideTest(FieldTestCase):
    """Every row key that health and the OpenTelemetry export read is in the table."""

    def test_every_read_key_is_listed(self):
        for module in SCOPED:
            with self.subTest(module=module):
                problems = reader_problems(module, module_source(module), self.keys())
                self.assertEqual(problems, [], "\n".join(problems))

    def test_the_scan_finds_the_reads(self):
        keys = self.keys()
        reads = set()
        for module in SCOPED:
            for name, variables in SCOPED[module].items():
                function = next(node for node in ast.parse(module_source(module)).body
                                if isinstance(node, ast.FunctionDef) and node.name == name)
                scan(function, variables, {}, reads, [])
        self.assertTrue({"end_kind", "turns", "tool_calls", "page_opens"} <= reads)
        self.assertTrue(reads <= set(keys))

    def test_an_unlisted_health_read_is_reported(self):
        source = changed(module_source("factory_health.py"),
                         '        required = row.get("required_file")\n',
                         '        row.get("bogus_key")\n')
        self.assertIn(f"factory_health.py: job_events reads row key bogus_key, which "
                      f"{SPEC_NAME}'s '{HEADING}' does not list",
                      reader_problems("factory_health.py", source, self.keys()))

    def test_an_unlisted_otel_read_is_reported(self):
        source = changed(module_source("factory_otel.py"),
                         '    usage = row.get("usage")\n', '    row.get("bogus_key")\n')
        self.assertIn(f"factory_otel.py: run_attributes reads row key bogus_key, which "
                      f"{SPEC_NAME}'s '{HEADING}' does not list",
                      reader_problems("factory_otel.py", source, self.keys()))

    def test_an_unresolvable_key_is_reported(self):
        source = changed(module_source("factory_otel.py"),
                         '    usage = row.get("usage")\n', '    row.get(provider + "x")\n')
        self.assertIn("factory_otel.py: run_attributes reads row.get(provider + 'x'), whose "
                      "key the scan cannot resolve",
                      reader_problems("factory_otel.py", source, self.keys()))

    def test_a_missing_scoped_function_is_reported(self):
        source = module_source("factory_health.py").replace("def exposed(", "def exposed_now(")
        self.assertIn("factory_health.py has no function exposed, which SCOPED names",
                      reader_problems("factory_health.py", source, self.keys()))


if __name__ == "__main__":
    unittest.main()
