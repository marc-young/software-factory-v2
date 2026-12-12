"""Tests for the Job Ledger's cost per job (spec 008, User Story 1).

Every test builds its job folders, configuration and hosts folder in a
temporary directory, and passes a fake adapter that returns fixture neutral
run records (spec 024 FR-006), with generic model ids. No host-format fixture,
real host home, product jobs folder or forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_ledger

JOB = "001-a"
OTHER = "001-ab"
ISSUE = 1
HOST = "fake-host"
CATEGORIES = ["in", "out", "write-short", "write-long", "read"]
RATES = {"in": 1.0, "out": 2.0, "write-short": 3.0, "write-long": 4.0, "read": 0.5}
CONFIG = {
    "max_rounds": 3,
    "base_branch": "main",
    "labels": {"queue": "factory", "needs_info": "factory:needs-info",
               "needs_human": "factory:needs-human"},
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
    "prices_usd_per_mtok": {"model-b": RATES, "model-c": {"in": 10.0, "out": 20.0}},
}
CACHE_CATEGORIES = ["input", "output", "cache_read"]
CACHE_RATES = {"input": 1.0, "output": 2.0, "cache_read": 0.1}
HELLO_BLOB = "ce013625030ba8dba906f756967f9e9ca394464a"  # git hash-object of b"hello\n"
SPEC = "# A job\n\n## Summary\n- spec text\n"
NO_RUN_RECORDS = "agent runs: the host provides no run records"


class FakeAdapter:
    """A neutral adapter: declarations, capabilities and a run-log translator."""

    def __init__(self, records=(), capabilities=("H8",), categories=CATEGORIES, fail=False):
        self.declarations = {"name": HOST, "usage_categories": list(categories)}
        self.capabilities = frozenset(capabilities)
        self.records = list(records)
        self.fail = fail
        self.calls = []

    def read_run_log(self, project_root, env=None):
        self.calls.append(project_root)
        if self.fail:
            raise AssertionError("the run log was read")
        return self.records, []


def prompt(text, n=1):
    return {"id": f"p{n}", "time": "2026-11-30T10:00:00.000Z", "role": "prompt", "text": text}


def agent(usage, model="model-b", n=1):
    message = {"id": f"a{n}", "time": "2026-11-30T10:01:00.000Z", "role": "agent",
               "usage": usage, "text": "", "tool_calls": []}
    if model is not None:
        message["model"] = model
    return message


def run(run_id, messages, agent_type="builder"):
    return {"id": run_id, "agent": agent_type, "finished": True,
            "start": "2026-11-30T10:00:00.000Z", "end": "2026-11-30T10:05:00.000Z",
            "messages": messages}


class CostTest(unittest.TestCase):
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

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage="build", job=JOB, files=None, **fields):
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "A job", "stage": stage,
                  "round": 1, "cost_usd": 9.99, "metrics_error": "stale"}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        for name, text in (files or {}).items():
            (folder / name).write_bytes(text.encode("utf-8"))
        return folder

    def header(self, job=JOB):
        return f"Job: {job}. Job folder: {(self.jobs / job).resolve().as_posix()}/ Build round 1."

    def record_bytes(self):
        return (self.jobs / JOB / "job.json").read_bytes()

    def record(self):
        return json.loads(self.record_bytes())

    def run_main(self, *argv, adapter, jobs=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=jobs or self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, adapter=adapter, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def sync(self, records, jobs=None, adapter=None):
        adapter = FakeAdapter(records) if adapter is None else adapter
        code, out, err = self.run_main("sync", JOB, adapter=adapter, jobs=jobs)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: build (round 1) gate:-\n")
        return self.record()

    def runs_path(self):
        return self.jobs / JOB / "agent-runs.json"

    def rows(self):
        return json.loads(self.runs_path().read_bytes())["runs"]

    def rows_by_id(self):
        return {row["id"]: row for row in self.rows()}

    def assert_fails(self, records, *phrases):
        before = self.record_bytes()
        code, out, err = self.run_main("sync", JOB, adapter=FakeAdapter(records))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_ledger: "), err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual(self.record_bytes(), before)

    # ---- US1.1: the Job folder tie -----------------------------------------

    def test_us1_1_tied_runs_from_any_session_count(self):
        self.make_job()
        records = [
            run("session-1-run", [prompt(self.header()), agent({"in": 1_000_000})]),
            run("session-2-run", [prompt(self.header()), agent({"out": 1_000_000})]),
        ]
        record = self.sync(records)
        self.assertEqual(record["cost_usd"], 3.0)
        self.assertEqual(record["metrics_error"], "")

    def test_us1_1_other_job_folders_and_later_prompts_do_not_count(self):
        self.make_job()
        self.make_job(job=OTHER)
        records = [
            run("mine", [prompt(self.header()), agent({"in": 1_000_000})]),
            run("prefix", [prompt(self.header(OTHER)), agent({"in": 5_000_000})]),
            run("later", [prompt("Job: none."), agent({"in": 7_000_000}, n=1),
                          prompt(self.header(), n=2), agent({"in": 7_000_000}, n=2)]),
        ]
        self.assertEqual(self.sync(records)["cost_usd"], 1.0)

    def test_us1_1_the_tie_uses_forward_slashes_for_an_os_path(self):
        self.make_job()
        os_jobs = str(self.jobs)
        records = [run("mine", [prompt(self.header()), agent({"in": 2_000_000})])]
        self.assertEqual(self.sync(records, jobs=os_jobs)["cost_usd"], 2.0)
        backslash = self.header().replace("/", "\\")
        records = [run("os-form", [prompt(backslash), agent({"in": 2_000_000})])]
        # The untied run adds no row; the earlier row of the expired run keeps counting.
        self.assertEqual(self.sync(records, jobs=os_jobs)["cost_usd"], 2.0)
        self.assertEqual([row["id"] for row in self.rows()], ["mine"])

    # ---- US1.2: each declared category at its own rate ----------------------

    def test_us1_2_each_declared_category_has_its_own_rate(self):
        self.make_job()
        usage = {"in": 1_000_000, "out": 100_000, "write-short": 10_000,
                 "write-long": 1_000_000, "read": 2_000_000}
        records = [run("mine", [prompt(self.header()), agent(usage)])]
        # 1.0 + 0.2 + 0.03 + 4.0 + 1.0
        self.assertEqual(self.sync(records)["cost_usd"], 6.23)

    def test_us1_2_an_undeclared_category_is_ignored(self):
        self.make_job()
        records = [run("mine", [prompt(self.header()),
                                agent({"in": 1_000_000, "undeclared": 9_000_000})])]
        self.assertEqual(self.sync(records)["cost_usd"], 1.0)

    # ---- FR-002: rounding, synthetic messages, no tied runs ------------------

    def test_fr_002_total_is_rounded_to_cents_once(self):
        self.make_job()
        records = [run("mine", [prompt(self.header()),
                                agent({"in": 1_234_560}, n=1),
                                agent({"in": 3_333}, n=2),
                                agent({"in": 3_333}, n=3)])]
        # 1.23456 + 0.003333 + 0.003333 = 1.241226; per-message rounding would give 1.23
        self.assertEqual(self.sync(records)["cost_usd"], 1.24)
        self.assertIn(b'"cost_usd": 1.24,', self.record_bytes())

    def test_fr_002_synthetic_messages_add_nothing(self):
        self.make_job()
        records = [run("mine", [prompt(self.header()), agent({"in": 1_000_000}, n=1),
                                agent({"in": 9_000_000}, model=None, n=2)])]
        self.assertEqual(self.sync(records)["cost_usd"], 1.0)

    def test_fr_002_no_tied_runs_costs_zero(self):
        self.make_job()
        records = [run("other", [prompt("Job: none."), agent({"in": 1_000_000})])]
        record = self.sync(records)
        self.assertEqual(record["cost_usd"], 0)
        self.assertEqual(record["metrics_error"], "")

    # ---- US1.3: a model without a price ------------------------------------

    def test_us1_3_a_model_with_tokens_and_no_price_fails(self):
        self.make_job()
        records = [run("mine", [prompt(self.header()),
                                agent({"in": 10}, model="model-unpriced")])]
        self.assert_fails(records, "model-unpriced", "prices_usd_per_mtok", JOB)

    def test_us1_3_a_model_with_only_zero_tokens_needs_no_price(self):
        self.make_job()
        records = [run("mine", [prompt(self.header()), agent({"in": 1_000_000}, n=1),
                                agent({"in": 0, "out": 0}, model="model-unpriced", n=2)])]
        self.assertEqual(self.sync(records)["cost_usd"], 1.0)

    def test_us1_3_a_row_without_a_rate_for_used_tokens_fails(self):
        self.make_job()
        records = [run("mine", [prompt(self.header()),
                                agent({"in": 10, "read": 5}, model="model-c")])]
        self.assert_fails(records, "model-c", "read")

    # ---- US1.4: no run records ---------------------------------------------

    def test_us1_4_without_run_records_cost_is_n_a(self):
        self.make_job()
        adapter = FakeAdapter(capabilities=("H1", "H2"), fail=True)
        code, out, err = self.run_main("sync", JOB, adapter=adapter)
        self.assertEqual((code, out, err), (0, f"{JOB}: build (round 1) gate:-\n", ""))
        record = self.record()
        self.assertEqual(record["cost_usd"], "n/a")
        self.assertEqual(record["metrics_error"], NO_RUN_RECORDS)
        self.assertEqual(adapter.calls, [])

    def test_the_run_log_is_read_for_the_project_root(self):
        self.make_job()
        adapter = FakeAdapter()
        code, _, err = self.run_main("sync", JOB, adapter=adapter)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([Path(p) for p in adapter.calls], [self.dir])

    # ---- FR-009: moves never read run records ------------------------------

    def test_fr_009_a_move_reads_no_run_records(self):
        self.make_job("spec", round=0, files={"spec.md": SPEC})
        adapter = FakeAdapter(fail=True)
        code, out, err = self.run_main("move", JOB, "build", adapter=adapter)
        self.assertEqual((code, out, err), (0, f"{JOB}: build (round 1)\n", ""))
        self.assertEqual(self.record()["cost_usd"], 9.99)
        self.assertEqual(adapter.calls, [])

    # ---- requirement 10: summary loads no adapter ---------------------------

    def test_summary_shows_a_n_a_cost_without_an_adapter(self):
        self.make_job(cost_usd="n/a")
        out, err = io.StringIO(), io.StringIO()
        missing = self.dir / "missing"
        code = factory_ledger.main(
            ["summary", JOB], jobs_dir=self.jobs, shipped_path=missing / "config.json",
            local_path=missing / "config.local.json", hosts_dir=missing, out=out, err=err,
        )
        self.assertEqual((code, err.getvalue()), (0, ""))
        lines = out.getvalue().splitlines()
        # A non-numeric cost keeps the summary's placeholder and adds nothing to the total.
        self.assertEqual(lines[1].split(), [JOB, str(ISSUE), "build", "1", "-", "-", "-"])
        self.assertTrue(lines[2].startswith("total: $0.00 "), lines[2])

    # ---- FR-012: each row's usage, cost and version (issue #153) -------------

    def test_fr_012_rows_record_usage_and_cost_that_sum_to_the_job_cost(self):
        self.make_job()
        records = [
            run("b1", [prompt(self.header()),
                       agent({"in": 1_000_000, "out": 500_000, "read": 200_000}, n=1),
                       agent({"write-short": 100_000, "in": 0}, n=2),
                       agent({"in": 9_000_000}, model=None, n=3)]),
            run("i1", [prompt(self.header()),
                       agent({"in": 123_456, "out": 7_890}, model="model-c")], "intake"),
        ]
        record = self.sync(records)
        rows = self.rows_by_id()
        builder, intake = rows["b1"], rows["i1"]
        self.assertEqual(builder["usage"], {"in": 1_000_000, "out": 500_000,
                                            "write-short": 100_000, "write-long": 0,
                                            "read": 200_000})
        # 1.0 + 1.0 + 0.3 + 0.1; the synthetic message adds nothing
        self.assertEqual(builder["cost_usd"], 2.4)
        self.assertEqual((builder["turns"], builder["model"]), (2, "model-b"))
        self.assertEqual(intake["usage"], {"in": 123_456, "out": 7_890, "write-short": 0,
                                           "write-long": 0, "read": 0})
        # 1.23456 + 0.1578, kept to 6 decimals
        self.assertEqual(intake["cost_usd"], 1.39236)
        self.assertEqual((intake["turns"], intake["model"]), (1, "model-c"))
        self.assertEqual(record["cost_usd"], round(builder["cost_usd"] + intake["cost_usd"], 2))
        self.assertEqual(record["cost_usd"], 3.79)

    def test_fr_012_the_row_of_an_expired_run_keeps_counting(self):
        self.make_job()
        records = [run("gone", [prompt(self.header()), agent({"in": 1_500_000})])]
        self.assertEqual(self.sync(records)["cost_usd"], 1.5)
        before = self.runs_path().read_bytes()
        record = self.sync([])
        self.assertEqual(self.runs_path().read_bytes(), before)
        self.assertEqual([row["id"] for row in self.rows()], ["gone"])
        self.assertEqual(record["cost_usd"], 1.5)

    def test_fr_012_an_old_row_without_the_new_fields(self):
        old = {"id": "old", "agent": "builder", "model": "model-b",
               "start": "2026-11-29T10:00:00.000Z", "end_kind": "handback"}
        self.make_job(files={"agent-runs.json": json.dumps({"runs": [old]})})
        fresh = [run("fresh", [prompt(self.header()), agent({"in": 1_000_000})])]
        record = self.sync(fresh)
        rows = self.rows_by_id()
        self.assertEqual(rows["old"], old)
        self.assertEqual(record["cost_usd"], 1.0)
        refilled = [run("old", [prompt(self.header()), agent({"out": 1_000_000})])]
        record = self.sync(refilled)
        row = self.rows_by_id()["old"]
        self.assertEqual((row["cost_usd"], row["turns"]), (2.0, 1))
        self.assertEqual(row["usage"]["out"], 1_000_000)
        for key in ("cache_read_ratio", "definition", "upstream"):
            self.assertIn(key, row)
        self.assertEqual(record["cost_usd"], 3.0)

    def test_fr_012_a_missing_price_fails_with_one_line_and_saves_nothing(self):
        kept = {"id": "kept", "agent": "builder", "cost_usd": 1.0}
        self.make_job(files={"agent-runs.json": json.dumps({"runs": [kept]})})
        runs_before, record_before = self.runs_path().read_bytes(), self.record_bytes()
        records = [run("mine", [prompt(self.header()),
                                agent({"in": 10}, model="model-unpriced")])]
        code, out, err = self.run_main("sync", JOB, adapter=FakeAdapter(records))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, f"factory_ledger: {JOB}: no price for model model-unpriced "
                              f"in prices_usd_per_mtok\n")
        self.assertEqual(self.runs_path().read_bytes(), runs_before)
        self.assertEqual(self.record_bytes(), record_before)

    def declare_cache_categories(self):
        """The hosts folder's adapter also declares input, output and cache_read (model-d)."""
        (self.hosts / HOST / "adapter.json").write_text(json.dumps(
            {"name": HOST, "usage_categories": CATEGORIES + CACHE_CATEGORIES}), encoding="utf-8")
        prices = dict(CONFIG["prices_usd_per_mtok"], **{"model-d": CACHE_RATES})
        self.shipped.write_text(json.dumps(dict(CONFIG, prices_usd_per_mtok=prices)),
                                encoding="utf-8")

    def test_fr_012_the_cache_read_ratio(self):
        self.declare_cache_categories()
        self.make_job()
        usage = {"input": 300_000, "output": 50_000, "cache_read": 700_000}
        records = [run("r1", [prompt(self.header()), agent(usage, model="model-d")])]
        self.sync(records, adapter=FakeAdapter(records, categories=CACHE_CATEGORIES))
        row = self.rows_by_id()["r1"]
        self.assertEqual(row["cache_read_ratio"], 0.7)
        # 0.3 + 0.1 + 0.07
        self.assertEqual(row["cost_usd"], 0.47)

    def test_fr_012_the_cache_read_ratio_null_cases(self):
        self.declare_cache_categories()
        self.make_job()
        records = [run("neutral", [prompt(self.header()), agent({"in": 1_000, "read": 1_000})]),
                   run("no-input", [prompt(self.header()),
                                    agent({"input": 0, "output": 100}, model="model-d")])]
        self.sync(records[:1])
        self.assertIsNone(self.rows_by_id()["neutral"]["cache_read_ratio"])
        self.sync(records[1:], adapter=FakeAdapter(records[1:], categories=CACHE_CATEGORIES))
        self.assertIsNone(self.rows_by_id()["no-input"]["cache_read_ratio"])

    def make_workspace(self, pin="  abc123 upstream\n"):
        workspace = self.dir / "workspace"
        (workspace / "factory" / "agents").mkdir(parents=True)
        (workspace / "factory" / "agents" / "builder.md").write_bytes(b"hello\n")
        if pin is not None:
            (workspace / "factory" / "UPSTREAM").write_bytes(pin.encode("utf-8"))
        return workspace

    def version_runs(self):
        return [run("b1", [prompt(self.header()), agent({})]),
                run("i1", [prompt(self.header()), agent({})], "intake")]

    def test_fr_012_definition_and_upstream_come_from_the_workspace(self):
        workspace = self.make_workspace()
        self.make_job(workspace=workspace.as_posix())
        self.sync(self.version_runs())
        rows = self.rows_by_id()
        self.assertEqual(rows["b1"]["definition"], HELLO_BLOB)
        self.assertEqual(rows["b1"]["upstream"], "abc123 upstream")
        self.assertIsNone(rows["i1"]["definition"])
        self.assertEqual(rows["i1"]["upstream"], "abc123 upstream")

    def test_fr_012_no_pin_is_a_null_upstream(self):
        for pin in (None, " \n"):
            with self.subTest(pin=pin):
                self.setUp()
                workspace = self.make_workspace(pin=pin)
                self.make_job(workspace=workspace.as_posix())
                self.sync(self.version_runs())
                row = self.rows_by_id()["b1"]
                self.assertEqual(row["definition"], HELLO_BLOB)
                self.assertIsNone(row["upstream"])

    def test_fr_012_no_workspace_is_a_null_definition_and_upstream(self):
        for fields in ({}, {"workspace": ""}, {"workspace": "relative/path"},
                       {"workspace": (self.dir / "missing").as_posix()}):
            with self.subTest(fields=fields):
                self.setUp()
                self.make_job(**fields)
                self.sync(self.version_runs())
                row = self.rows_by_id()["b1"]
                self.assertEqual((row["definition"], row["upstream"]), (None, None))

    def test_fr_012_definition_and_upstream_are_sticky(self):
        workspace = self.make_workspace()
        self.make_job(workspace=workspace.as_posix())
        self.sync(self.version_runs())
        shutil.rmtree(workspace)
        self.sync(self.version_runs())
        row = self.rows_by_id()["b1"]
        self.assertEqual((row["definition"], row["upstream"]), (HELLO_BLOB, "abc123 upstream"))

    def test_fr_012_without_run_records_the_cost_is_n_a(self):
        kept = {"id": "kept", "agent": "builder", "cost_usd": 1.0}
        self.make_job(files={"agent-runs.json": json.dumps({"runs": [kept]})})
        adapter = FakeAdapter(capabilities=("H1", "H2"), fail=True)
        record = self.sync([], adapter=adapter)
        self.assertEqual(record["cost_usd"], "n/a")
        self.assertEqual(record["metrics_error"], NO_RUN_RECORDS)


class DecisionRecordTest(unittest.TestCase):
    def test_adr_0153_covers_the_row_cost_choices(self):
        path = ROOT / "docs" / "decisions" / "0153-run-row-cost.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("cache_read", "output", "6 decimals", "workspace", "sticky"):
            self.assertIn(phrase, text)

    def test_adr_covers_the_cost_choices(self):
        path = ROOT / "docs" / "decisions" / "0027-job-cost.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("ADR 0012", "point 10", "n/a", "metrics_error", "round(",
                       "Job folder:", "warnings", "summary", "adapter="):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
