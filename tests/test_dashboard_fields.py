"""Tests for the dashboard's job record field contract (spec 017 FR-008, ADR 0216).

The list of fields is spec 017's Job record fields table, read at run time. It
is checked three ways: every listed field is in a record the Ledger writes,
every job-record read in the page's main script is a `yes` row, and every field
of the fixture records is listed. The Ledger's records come from its own
operations (create, the next-action save, the routing save, moves and sync) in
a temporary main checkout, with the fake forges of the create and move tests
and the fake adapter of the run tests. No real job folder, host run record or
forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_jobs
import factory_ledger
from tests import test_ledger, test_ledger_create
from tests.repo_template import no_maintenance
from tests.test_dashboard import MAIN_SCRIPT, PAGE, fixture_records
from tests.test_ledger_metrics import HOOKS, NEEDS_BASH, sh_quote
from tests.test_ledger_runs import CATEGORIES, CONFIG, HOST, FakeAdapter, agent, call, prompt, run

SPEC = ROOT / "specs" / "017-dashboard" / "spec.md"
SPEC_NAME = "specs/017-dashboard/spec.md"
HEADING = "### Job record fields"
TABLE_HEAD = ["| Field | Defined by | Read |", "|---|---|---|"]
ROW = re.compile(r"^\| `([^`]+)` \| (\d{3} (?:FR-\d{3}|US\d+|Key Entities)) \| (yes|no) \|$")
# Dotted keys, `[]` after a list of objects, `*` last for a map keyed by data.
FIELD_PATH = re.compile(r"^(?:[a-z_]+(?:\[\])?\.)*[a-z_]+(?:\.\*)?$")

# The page's job-record reads that the scan finds through other names. Each page function maps
# its variables to the field path they hold ("" for the record itself); within that function's
# body, the variable's property reads are reads below that path. Other variables (round rows,
# Done groups, the limits snapshot) are not job-record data and are not scanned.
METRIC_GROUP = "metrics.groups[]"
SCOPED = {
    "trendTables": {"r": ""},
    "weekly": {"r": ""},
    "runningAgents": {"snapshot": "running_agents", "limits": "running_agents.stuck_after",
                      "entry": "running_agents.runs[]"},
    "metricGroups": {"metrics": "metrics", "g": METRIC_GROUP},
    "metricChips": {"g": METRIC_GROUP, "group": METRIC_GROUP},
    "groupsByName": {"group": METRIC_GROUP},
    "metricKinds": {"group": METRIC_GROUP},
    "sumGroup": {"group": METRIC_GROUP},
    "timeline": {"group": METRIC_GROUP},
    "keySum": {"group": METRIC_GROUP},
    "drawerView": {"g": METRIC_GROUP},
}
# Regular-expression match arrays the page reads as <name>[1].<x>: not [id, record] entry pairs.
NOT_ENTRY_PAIRS = ("match", "heading")
ENTRY_PAIR_READ = re.compile(r"([\w$]+|\))\[1\]((?:\.[A-Za-z_$][\w$]*)+)(\s*\()?")

# (fixture id, field path) -> why the fixture carries a field the table does not list.
DELIBERATELY_INVALID = {}

ISSUE = test_ledger_create.ISSUE
INTAKE = "RISK: low\nDECISION: ACCEPT\nSURFACES: ui\nRESCOPED: no\n\n## Summary\n- ok\n"
ROUTED = {"code": {"tier": "medium", "model": "model-b"}}


class TableError(Exception):
    """Spec 017's Job record fields table is missing or malformed."""


def parents(path):
    """The parent paths of a field path, outermost first: a, a.b for a.b[].c."""
    names = path.split(".")
    return [".".join(names[:i])[:-2] if names[i - 1].endswith("[]") else ".".join(names[:i])
            for i in range(1, len(names))]


def read_table(text):
    """{field path: read} from the Job record fields table in spec 017's text."""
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
    fields = {}
    for line in rows[2:]:
        match = ROW.match(line)
        if match is None or not FIELD_PATH.match(match.group(1)):
            raise TableError(f"{SPEC_NAME}: malformed '{HEADING}' row: {line}")
        if match.group(1) in fields:
            raise TableError(f"{SPEC_NAME}: '{HEADING}' lists {match.group(1)} twice")
        fields[match.group(1)] = match.group(3) == "yes"
    for path in fields:
        for parent in parents(path):
            if parent not in fields:
                raise TableError(f"{SPEC_NAME}: '{HEADING}' lists {path} but not its parent "
                                 f"{parent}")
    return fields


def map_paths(fields):
    """The paths the table lists as maps keyed by data (a `<path>.*` row)."""
    return {path[:-2] for path in fields if path.endswith(".*")}


def field_paths(record, maps):
    """Every field path of a record: a `*` path when the map is non-empty, `[]` per object item."""
    paths = set()

    def walk(value, path):
        if path in maps:
            if isinstance(value, dict) and value:
                paths.add(f"{path}.*")
        elif isinstance(value, dict):
            for key, item in value.items():
                child = f"{path}.{key}" if path else key
                paths.add(child)
                walk(item, child)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    walk(item, f"{path}[]")

    walk(record, "")
    return paths


def missing_from_ledger(fields, records):
    """The listed paths that no Ledger-written record has, in table order."""
    maps = map_paths(fields)
    written = set().union(*(field_paths(record, maps) for record in records))
    return [path for path in fields if path not in written]


def chains(text, variable):
    """Each property chain read from the variable (a.b for variable.a.b), less a method call."""
    pattern = re.compile(rf"(?<![\w$.]){re.escape(variable)}((?:\.[A-Za-z_$][\w$]*)+)(\s*\()?")
    for match in pattern.finditer(text):
        names = match.group(1)[1:].split(".")
        if match.group(2):
            names = names[:-1]
        if names:
            yield ".".join(names)


def joined(prefix, chain):
    return f"{prefix}.{chain}" if prefix else chain


def function_body(script, name):
    """The text of the page's top-level function, or None."""
    match = re.search(rf"^(?:async )?function {re.escape(name)}\(.*?^\}}$", script, re.M | re.S)
    return match.group(0) if match else None


def page_reads(script):
    """(the job-record field paths the script reads, the SCOPED functions it lacks)."""
    reads = set(chains(script, "record"))
    for match in ENTRY_PAIR_READ.finditer(script):
        names = match.group(2)[1:].split(".")
        if match.group(3):
            names = names[:-1]
        if match.group(1) not in NOT_ENTRY_PAIRS and names:
            reads.add(".".join(names))
    missing = []
    for name, variables in SCOPED.items():
        body = function_body(script, name)
        if body is None:
            missing.append(name)
            continue
        for variable, prefix in variables.items():
            reads.update(joined(prefix, chain) for chain in chains(body, variable))
    return reads, missing


def page_problems(script, fields):
    """One line per SCOPED function the page lacks and per read that is not a `yes` row."""
    reads, missing = page_reads(script)
    return ([f"the page has no function {name}, which SCOPED names" for name in missing]
            + [f"the page reads {path}, which is not a yes row of {SPEC_NAME}'s '{HEADING}'"
               for path in sorted(reads) if not fields.get(path)])


def unlisted_fixture_fields(records, fields, invalid):
    """(fixture id, path) for each fixture field the table does not list and invalid lacks."""
    maps = map_paths(fields)
    return [(job, path) for job, record in sorted(records.items()) if isinstance(record, dict)
            for path in sorted(field_paths(record, maps))
            if path not in fields and (job, path) not in invalid]


def main_script():
    return MAIN_SCRIPT.search(PAGE.read_text(encoding="utf-8")).group(1)


class Forge(test_ledger_create.FakeForge):
    """The create tests' fake forge, publishing through the move tests' fake forge."""

    def __init__(self):
        super().__init__()
        self.publisher = test_ledger.FakeForge()

    def open_prs(self, cwd, head):
        return self.publisher.open_prs(cwd, head)

    def create_draft_pr(self, cwd, base, head, title, body):
        return self.publisher.create_draft_pr(cwd, base, head, title, body)


class LedgerJob:
    """One job taken through the Ledger's operations in a temporary main checkout."""

    def __init__(self, root):
        self.root = root
        self.hosts = root / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": CATEGORIES}), encoding="utf-8")
        self.shipped = root / "config.json"
        self.shipped.write_text(json.dumps(dict(CONFIG, concurrency=2)), encoding="utf-8")
        self.local = root / "config.local.json"
        self.forge = Forge()
        self.main = self.make_repos()
        self.jobs = self.main / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        (self.main / "factory" / "metrics.sh").write_bytes(
            f"printf '%s\\n' {sh_quote(HOOKS)}\n".encode("utf-8"))

    def make_repos(self):
        """A bare origin with one commit on main, and the main checkout cloned from it."""
        git = test_ledger_create.git
        origin, seed, main = self.root / "origin.git", self.root / "seed", self.root / "main"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(origin))
        no_maintenance(origin)
        git(self.root, "init", "-q", "-b", "main", str(seed))
        self.configure(seed)
        (seed / "README.md").write_bytes(b"base\n")
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "Base")
        git(seed, "remote", "add", "origin", str(origin))
        git(seed, "push", "-q", "origin", "main")
        git(self.root, "clone", "-q", str(origin), str(main))
        self.configure(main)
        return main

    def configure(self, repo):
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            test_ledger_create.git(repo, "config", key, value)
        no_maintenance(repo)

    def ledger(self, *argv, adapter=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped, local_path=self.local,
            hosts_dir=self.hosts, forge=self.forge, adapter=adapter, out=out, err=err,
        )
        if code != 0:
            raise AssertionError(f"ledger {' '.join(argv)} exited {code}: {err.getvalue()}")
        return out.getvalue()

    def record(self, job):
        return json.loads((self.jobs / job / "job.json").read_bytes())

    def records(self):
        """The records saved in intake (with an agent running) and in review (with a PR)."""
        job = self.ledger("create", str(ISSUE)).split(":")[0]
        folder = self.jobs / job
        self.ledger("next", job, adapter=FakeAdapter())
        (folder / "intake.md").write_bytes(INTAKE.encode("utf-8"))
        factory_jobs.record_routing(self.jobs, job, ROUTED)
        header = f"Job: {job}. Job folder: {folder.resolve().as_posix()}/"
        messages = [prompt(header), agent(1, calls=[call("c1", "read")])]
        running = FakeAdapter([run("i1", "intake", messages, finished=False)])
        self.ledger("sync", job, adapter=running)
        in_intake = self.record(job)
        self.ledger("move", job, "spec")
        (folder / "spec.md").write_bytes(test_ledger.SPEC.encode("utf-8"))
        self.ledger("move", job, "build")
        workspace = Path(self.record(job)["workspace"])
        (workspace / "feature.txt").write_bytes(b"feature\n")
        test_ledger_create.git(workspace, "add", "feature.txt")
        test_ledger_create.git(workspace, "commit", "-q", "-m", "Add the feature")
        (folder / "build.md").write_bytes(test_ledger.build_report().encode("utf-8"))
        self.ledger("move", job, "gate")
        head = test_ledger_create.git(workspace, "rev-parse", "HEAD")
        (folder / "round-1" / "checks.md").write_bytes(f"GATE: PASS\nCOMMIT: {head}\n".encode())
        self.ledger("move", job, "review")
        self.ledger("sync", job, adapter=running)
        return [in_intake, self.record(job)]


class TableTest(unittest.TestCase):
    def test_the_table_reads(self):
        fields = read_table(SPEC.read_text(encoding="utf-8"))
        self.assertTrue(any(fields.values()))

    def test_a_missing_table_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace(HEADING, "### Other fields")
        with self.assertRaisesRegex(TableError, re.escape(f"no '{HEADING}' table")):
            read_table(text)

    def test_a_malformed_row_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace("| `title` | 002 Key Entities | yes |",
                                                        "| `title` | 002 | maybe |")
        with self.assertRaisesRegex(TableError, "malformed .* row: \\| `title`"):
            read_table(text)

    def test_a_row_without_its_parent_is_named(self):
        text = SPEC.read_text(encoding="utf-8").replace("| `intake` | 002 FR-011 | yes |\n", "")
        with self.assertRaisesRegex(TableError, "lists intake.risk but not its parent intake"):
            read_table(text)


class FieldTestCase(unittest.TestCase):
    def fields(self):
        try:
            return read_table(SPEC.read_text(encoding="utf-8"))
        except TableError as e:
            self.fail(str(e))


@NEEDS_BASH
class LedgerSideTest(FieldTestCase):
    """Every listed field is in a record the Ledger writes."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.records = LedgerJob(Path(tmp.name).resolve()).records()

    def test_every_listed_field_is_written(self):
        missing = missing_from_ledger(self.fields(), self.records)
        self.assertEqual(missing, [], f"{SPEC_NAME} lists fields that no Ledger-written record "
                                      f"has: {', '.join(missing)}")

    def test_a_renamed_field_is_reported(self):
        records = [json.loads(json.dumps(record)) for record in self.records]
        for record in records:
            if "metrics_error" in record:
                record["metrics_errors"] = record.pop("metrics_error")
        self.assertEqual(missing_from_ledger(self.fields(), records), ["metrics_error"])


class PageSideTest(FieldTestCase):
    """Every job-record read in the page's main script is a `yes` row."""

    def test_every_read_is_a_yes_row(self):
        problems = page_problems(main_script(), self.fields())
        self.assertEqual(problems, [], "\n".join(problems))

    def test_an_unlisted_record_read_is_reported(self):
        script = main_script() + "\nfunction extra(record) {\n  return record.title_x;\n}\n"
        self.assertIn(f"the page reads title_x, which is not a yes row of {SPEC_NAME}'s "
                      f"'{HEADING}'", page_problems(script, self.fields()))

    def test_an_unlisted_running_agent_read_is_reported(self):
        anchor = "  for (const entry of snapshot.runs) {\n"
        script = main_script()
        self.assertIn(anchor, function_body(script, "runningAgents"))
        script = script.replace(anchor, anchor + "    const calls = entry.calls;\n")
        self.assertIn(f"the page reads running_agents.runs[].calls, which is not a yes row of "
                      f"{SPEC_NAME}'s '{HEADING}'", page_problems(script, self.fields()))

    def test_a_missing_scoped_function_is_reported(self):
        script = main_script().replace("function keySum(", "function sumKey(")
        self.assertIn("the page has no function keySum, which SCOPED names",
                      page_problems(script, self.fields()))


class FixtureSideTest(FieldTestCase):
    """Every field of the fixture records is listed, or deliberately invalid."""

    def test_every_fixture_field_is_listed(self):
        unlisted = unlisted_fixture_fields(fixture_records(), self.fields(), DELIBERATELY_INVALID)
        self.assertEqual(unlisted, [], "fields in no row of the table: " + ", ".join(
            f"{job}: {path}" for job, path in unlisted))

    def test_an_unlisted_fixture_field_is_reported(self):
        records = {"001-add-the-intake-form": {"stage": "build", "bogus": 1}}
        self.assertEqual(unlisted_fixture_fields(records, self.fields(), {}),
                         [("001-add-the-intake-form", "bogus")])

    def test_every_deliberately_invalid_entry_has_a_reason_and_is_needed(self):
        unlisted = unlisted_fixture_fields(fixture_records(), self.fields(), {})
        for key, reason in DELIBERATELY_INVALID.items():
            with self.subTest(entry=key):
                self.assertTrue(isinstance(reason, str) and reason.strip())
                self.assertIn(key, unlisted)


if __name__ == "__main__":
    unittest.main()
