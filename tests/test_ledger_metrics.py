"""Tests for the Job Ledger's project metrics hook (spec 009, User Story 1).

Every test builds its job folders, configuration, hosts folder and fixture
factory/metrics.sh in a temporary directory, and passes a fake adapter with
neutral run records. No real job folder, metrics script, host home or forge is
touched. Tests that run a script skip when there is no bash on PATH.
"""

import sys

sys.dont_write_bytecode = True

import ast
import inspect
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_config
import factory_gate
import factory_jobs
import factory_ledger
import factory_runs

JOB = "001-a"
ISSUE = 1
HOST = "fake-host"
CATEGORIES = ["in", "out"]
CONFIG = {
    "max_rounds": 3,
    "base_branch": "main",
    "labels": {"queue": "factory", "needs_info": "factory:needs-info",
               "needs_human": "factory:needs-human"},
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
    "prices_usd_per_mtok": {},
}
SPEC = "# A job\n\n## Summary\n- spec text\n"
NO_RUN_RECORDS = "agent runs: the host provides no run records"
HOOKS = ('{"groups":[{"name":"Hooks","metrics":{"caught":7,"genuine":[5,6]},'
         '"card":["genuine"],"breakdown":{"S3776":3}}]}')
VALID = '{"groups":[{"name":"Hooks","metrics":{"caught":7}}]}'
BASH = factory_config.find_shell(os.environ.get("PATH", ""), os.name == "nt",
                                 os.environ.get("SystemRoot"))
NEEDS_BASH = unittest.skipIf(BASH is None, "no bash on PATH to run fixture metrics scripts")


class FakeAdapter:
    """A neutral adapter: declarations, capabilities and a run-log translator."""

    def __init__(self, records=(), capabilities=("H8",), warnings=()):
        self.declarations = {"name": HOST, "usage_categories": CATEGORIES,
                             "denial_phrases": [], "short_name": "^model-([^-]+)"}
        self.capabilities = frozenset(capabilities)
        self.records = list(records)
        self.warnings = list(warnings)

    def read_run_log(self, project_root, env=None):
        return self.records, self.warnings


def sh_quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


def group(name, n_metrics=1, n_breakdown=0):
    value = {"name": name, "metrics": {f"m{i}": i for i in range(n_metrics)}}
    if n_breakdown:
        value["breakdown"] = {f"b{i}": i for i in range(n_breakdown)}
    return value


def doc(*groups):
    return json.dumps({"groups": list(groups)})


class MetricsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": CATEGORIES}), encoding="utf-8"
        )
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        self.marker = self.dir / "marker"

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage="build", **fields):
        folder = self.jobs / JOB
        folder.mkdir(parents=True)
        record = {"id": JOB, "issue": ISSUE, "title": "A job", "stage": stage,
                  "round": 1, "metrics_error": "stale"}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        return folder

    def script(self, body):
        """Write <tmp>/factory/metrics.sh, LF line endings."""
        (self.dir / "factory" / "metrics.sh").write_bytes(body.encode("utf-8"))

    def printing(self, output):
        self.script(f"printf '%s\\n' {sh_quote(output)}\n")

    def record(self):
        return json.loads((self.jobs / JOB / "job.json").read_bytes())

    def run_main(self, *argv, adapter=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts,
            adapter=FakeAdapter() if adapter is None else adapter, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def sync(self, adapter=None):
        code, out, err = self.run_main("sync", JOB, adapter=adapter)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(f"{JOB}: build (round 1) gate:"), out)
        return self.record()

    def names(self, record):
        return [g["name"] for g in record["metrics"]["groups"]]

    # ---- US1.1: valid output ----------------------------------------------

    @NEEDS_BASH
    def test_us1_1_the_groups_come_before_the_factory_group(self):
        self.make_job()
        self.printing(HOOKS)
        record = self.sync()
        self.assertEqual(record["metrics"]["groups"][0], json.loads(HOOKS)["groups"][0])
        self.assertEqual(list(record["metrics"]["groups"][0]),
                         ["name", "metrics", "card", "breakdown"])
        self.assertEqual(self.names(record), ["Hooks", "Factory"])
        self.assertEqual(record["metrics_error"], "")

    # ---- US1.2: working directory and argument ----------------------------

    @NEEDS_BASH
    def test_us1_2_runs_in_the_main_checkout_with_the_job_folder_only(self):
        self.make_job()
        seen = self.dir / "seen"
        self.script(
            f"{{ pwd -W 2>/dev/null || pwd -P; echo \"$#\"; echo \"$1\"; }} > "
            f"{sh_quote(seen.as_posix())}\n"
            f"printf '%s\\n' {sh_quote(VALID)}\n"
        )
        record = self.sync()
        cwd, count, arg = seen.read_text(encoding="utf-8").splitlines()
        self.assertEqual(Path(cwd).resolve(), self.dir.resolve())
        self.assertEqual(count, "1")
        self.assertEqual(arg, (self.jobs / JOB).resolve().as_posix())
        self.assertEqual(record["metrics_error"], "")

    # ---- US1.3: no script ---------------------------------------------------

    def test_us1_3_no_script_only_the_factory_group(self):
        self.make_job(metrics={"groups": [{"name": "Hooks", "metrics": {"x": 1}}]})
        record = self.sync()
        self.assertEqual(self.names(record), ["Factory"])
        self.assertEqual(record["metrics_error"], "")

    # ---- US1.4: non-zero exit ----------------------------------------------

    @NEEDS_BASH
    def test_us1_4_a_non_zero_exit_names_the_last_stderr_line(self):
        self.make_job()
        self.script("echo first >&2\necho '  second line  ' >&2\necho >&2\n"
                    f"printf '%s\\n' {sh_quote(VALID)}\nexit 3\n")
        record = self.sync()
        self.assertEqual(record["metrics_error"], "metrics.sh exited 3: second line")
        self.assertEqual(self.names(record), ["Factory"])

    @NEEDS_BASH
    def test_us1_4_a_non_zero_exit_without_stderr(self):
        self.make_job()
        self.script("exit 3\n")
        record = self.sync()
        self.assertEqual(record["metrics_error"], "metrics.sh exited 3")
        self.assertEqual(self.names(record), ["Factory"])

    # ---- US1.5: timeout -------------------------------------------------------

    @NEEDS_BASH
    def test_us1_5_a_hanging_script_and_its_children_are_killed(self):
        self.make_job()
        self.script(f"(sleep 3; echo late > {sh_quote(self.marker.as_posix())}) &\nsleep 30\n")
        with mock.patch.object(factory_jobs, "METRICS_TIMEOUT_SECONDS", 1):
            start = time.monotonic()
            record = self.sync()
            took = time.monotonic() - start
        self.assertLess(took, 10)
        self.assertEqual(record["metrics_error"], "metrics.sh did not exit within 1 s")
        self.assertEqual(self.names(record), ["Factory"])
        time.sleep(4)
        self.assertFalse(self.marker.exists())

    # ---- US1.6: invalid output ----------------------------------------------

    INVALID = {
        "not json": ("{groups", "not JSON"),
        "nan": ('{"groups":[{"name":"A","metrics":{"x":NaN}}]}', "NaN"),
        "float": (doc({"name": "A", "metrics": {"x": 1.5}}),
                  "groups[0].metrics.x: 1.5 is not a count"),
        "whole float": ('{"groups":[{"name":"A","metrics":{"x":5.0}}]}',
                        "groups[0].metrics.x: 5.0 is not a count"),
        "boolean": (doc({"name": "A", "metrics": {"x": True}}),
                    "groups[0].metrics.x: true is not a count"),
        "top-level key": ('{"groups":[],"extra":1}', 'unknown top-level key "extra"'),
        "group key": (doc({"name": "A", "metrics": {}, "colour": "red"}),
                      'groups[0]: unknown key "colour"'),
        "duplicate name": (doc(group("A"), group("A")), 'groups[1].name "A" is a duplicate'),
        "reserved name": (doc(group("Factory")), 'groups[0].name "Factory" is reserved'),
        "6 groups": (doc(*[group(f"G{i}") for i in range(6)]), "6 groups, at most 5"),
        "13 metrics": (doc(group("A", 13)), "groups[0].metrics: 13 entries, at most 12"),
        "21 breakdown keys": (doc(group("A", 1, 21)),
                              "groups[0].breakdown: 21 entries, at most 20"),
        "41-character name": (doc(group("n" * 41)), "groups[0].name: 41 characters"),
        "empty name": (doc(group("")), "groups[0].name: 0 characters"),
        "41-character key": (doc({"name": "A", "metrics": {"k" * 41: 1}}),
                             "groups[0].metrics: a key of 41 characters"),
        "negative count": (doc({"name": "A", "metrics": {"x": -1}}),
                           "groups[0].metrics.x: -1 is not a count"),
        "num > den": (doc({"name": "A", "metrics": {"x": [3, 2]}}),
                      "groups[0].metrics.x: [3, 2] has num > den"),
        "ratio length": (doc({"name": "A", "metrics": {"x": [1, 2, 3]}}),
                         "groups[0].metrics.x: [1, 2, 3] is not a count"),
        "card key": (doc({"name": "A", "metrics": {"x": 1}, "card": ["y"]}),
                     'groups[0].card: "y" is not a metrics key'),
        "duplicate card key": (doc({"name": "A", "metrics": {"x": 1}, "card": ["x", "x"]}),
                               'groups[0].card: "x" is a duplicate'),
        "duplicate json key": ('{"groups":[{"name":"A","metrics":{"x":1,"x":2}}]}',
                               'duplicate key "x"'),
        "not utf-8": (None, "not UTF-8"),
    }

    @NEEDS_BASH
    def test_us1_6_invalid_output_drops_the_groups_and_names_the_rule(self):
        for case, (output, rule) in self.INVALID.items():
            with self.subTest(case=case):
                self.setUp()
                self.make_job(metrics={"groups": [group("Old")]})
                if output is None:
                    self.script("printf '\\377\\376'\n")
                else:
                    self.printing(output)
                record = self.sync()
                self.assertEqual(self.names(record), ["Factory"])
                error = record["metrics_error"]
                self.assertTrue(error.startswith("metrics.sh output: "), error)
                self.assertIn(rule, error)

    @NEEDS_BASH
    def test_us1_6_only_the_first_broken_rule_is_named(self):
        self.make_job()
        self.printing(doc(group("A"), {"name": "B", "metrics": {"x": 1.5}}, group("Factory")))
        record = self.sync()
        self.assertEqual(record["metrics_error"],
                         "metrics.sh output: groups[1].metrics.x: 1.5 is not a count or a "
                         "[num, den] ratio of counts")

    # ---- limits are inclusive ------------------------------------------------

    @NEEDS_BASH
    def test_limits_are_inclusive(self):
        widest = {"name": "n" * 40, "metrics": {"k" * 40: 1, "zero": [0, 0], "full": [3, 3]},
                  "card": [], "breakdown": {"b" * 40: 0}}
        output = doc(group("G0", 12), group("G1", 1, 20), widest, group("G3"), group("G4"))
        for case, text in (("full", output), ("empty", '{"groups": []}')):
            with self.subTest(case=case):
                self.setUp()
                self.make_job()
                self.printing(text)
                record = self.sync()
                self.assertEqual(record["metrics_error"], "")
                self.assertEqual(record["metrics"]["groups"][:-1], json.loads(text)["groups"])
                self.assertEqual(self.names(record)[-1], "Factory")

    # ---- US1.7: a later success clears the error -----------------------------

    @NEEDS_BASH
    def test_us1_7_a_later_success_clears_the_error(self):
        self.make_job()
        self.script("exit 3\n")
        self.assertEqual(self.sync()["metrics_error"], "metrics.sh exited 3")
        self.printing(VALID)
        record = self.sync()
        self.assertEqual(record["metrics_error"], "")
        self.assertEqual(self.names(record), ["Hooks", "Factory"])

    # ---- 008 notes kept --------------------------------------------------------

    @NEEDS_BASH
    def test_the_project_message_comes_before_the_run_record_notes(self):
        self.make_job()
        self.script("echo boom >&2\nexit 2\n")
        adapter = FakeAdapter(warnings=["bad-run: cannot parse"])
        self.assertEqual(self.sync(adapter)["metrics_error"],
                         "metrics.sh exited 2: boom; agent runs: 1 run record(s) could not "
                         "be read: bad-run: cannot parse")
        record = self.sync(FakeAdapter(capabilities=("H1",)))
        self.assertEqual(record["metrics_error"], f"metrics.sh exited 2: boom; {NO_RUN_RECORDS}")

    @NEEDS_BASH
    def test_the_error_is_one_line_of_at_most_200_characters(self):
        self.make_job()
        self.script(f"echo {'x' * 500} >&2\nexit 2\n")
        error = self.sync(FakeAdapter(capabilities=("H1",)))["metrics_error"]
        self.assertEqual(len(error), 200)
        self.assertNotIn("\n", error)
        self.assertTrue(error.startswith("metrics.sh exited 2: xxx"))

    # ---- no bash, cannot start, internal trouble -----------------------------

    def test_no_bash_is_a_metrics_failure(self):
        self.make_job()
        self.script("exit 0\n")
        with mock.patch.object(factory_config, "find_shell", return_value=None):
            record = self.sync()
        self.assertEqual(record["metrics_error"], "metrics.sh: no bash found on PATH")
        self.assertEqual(self.names(record), ["Factory"])

    def test_a_script_that_cannot_start_is_a_metrics_failure(self):
        self.make_job()
        self.script("exit 0\n")
        with mock.patch.object(factory_config, "find_shell", return_value="bash"), \
                mock.patch.object(factory_jobs.subprocess, "Popen",
                                  side_effect=OSError(13, "denied")):
            record = self.sync()
        self.assertEqual(record["metrics_error"], "metrics.sh: cannot start: denied")

    def test_the_metrics_runner_does_not_import_the_gate(self):
        source = inspect.getsource(factory_jobs.run_metrics_script)
        found = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                found += [a.name for a in node.names if a.name == "factory_gate"]
            elif isinstance(node, ast.ImportFrom) and node.module == "factory_gate":
                found.append(node.module)
        self.assertEqual(found, [])

    @NEEDS_BASH
    def test_an_exception_while_validating_never_fails_the_sync(self):
        self.make_job()
        self.printing(VALID)
        with mock.patch.object(factory_jobs, "metrics_groups",
                               side_effect=RuntimeError("odd")):
            record = self.sync()
        self.assertEqual(record["metrics_error"], "metrics.sh: RuntimeError: odd")
        self.assertEqual(self.names(record), ["Factory"])

    # ---- FR-002: only sync runs it --------------------------------------------

    def test_fr_002_a_move_and_a_summary_never_run_the_script(self):
        self.make_job("spec", round=0)
        (self.jobs / JOB / "spec.md").write_text(SPEC, encoding="utf-8", newline="\n")
        self.script(f"echo ran > {sh_quote(self.marker.as_posix())}\nsleep 30\nexit 1\n")
        start = time.monotonic()
        code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, out, err), (0, f"{JOB}: build (round 1)\n", ""))
        code, out, err = self.run_main("summary")
        self.assertEqual((code, err), (0, ""))
        self.assertLess(time.monotonic() - start, 10)
        self.assertFalse(self.marker.exists())

    def test_fr_002_the_script_runs_before_the_job_lock_is_taken(self):
        self.make_job()
        events = []
        real_lock = factory_jobs.job_lock

        def lock(job_dir):
            events.append("lock")
            return real_lock(job_dir)

        def metrics(project_root, job_dir):
            events.append("script")
            return None, None

        with mock.patch.object(factory_runs, "project_metrics", side_effect=metrics), \
                mock.patch.object(factory_runs, "job_lock", side_effect=lock):
            self.sync()
        self.assertEqual(events, ["script", "lock"])

    # ---- FR-005: the Gate protects the script ---------------------------------

    def test_fr_005_the_gate_owns_the_metrics_script(self):
        self.assertIn("factory/metrics.sh", factory_gate.FACTORY_OWNED)


class DecisionRecordTest(unittest.TestCase):
    WARNING = ("written by agents", "never be executed, sourced or evaluated")

    def test_adr_records_the_metrics_choices(self):
        path = ROOT / "docs" / "decisions" / "0031-project-metrics-hook.md"
        text = " ".join(path.read_text(encoding="utf-8").split())
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        phrases = ("metrics.sh", "METRICS_TIMEOUT_SECONDS", "ADR 0030", "ADR 0029")
        for phrase in phrases + self.WARNING:
            self.assertIn(phrase, text)

    def test_the_ledger_docstring_warns_about_the_job_folder(self):
        text = " ".join(factory_jobs.__doc__.split())
        self.assertIn("factory/metrics.sh", text)
        self.assertIn("written by agents", text)
        self.assertIn("never execute, source or evaluate them", text)

    def test_agents_md_sync_line_names_the_metrics_script(self):
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if "factory_ledger.py sync" in line)
        self.assertIn("factory/metrics.sh", line)
        self.assertIn("never execute, source or evaluate", line)


if __name__ == "__main__":
    unittest.main()
