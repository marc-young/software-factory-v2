"""Tests for the Job Ledger's run summaries (spec 008 User Story 5).

run-start and run-end bracket one orchestrator run and write
factory/logs/runs/<run id>.json. Every test builds its jobs folder, logs folder,
configuration and hosts folder in a temporary directory and passes a fake
adapter whose session read returns a fixture neutral record (spec 024 FR-006),
with generic model ids. No host-format fixture, real host home, product jobs
folder or forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_hosts
import factory_jobs
import factory_ledger
import factory_runs

HOST = "fake-host"
CATEGORIES = ["input", "output", "cache_write", "cache_read"]
CONFIG = {
    "max_rounds": 3,
    "base_branch": "main",
    "labels": {"queue": "factory", "needs_info": "factory:needs-info",
               "needs_human": "factory:needs-human"},
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
    "prices_usd_per_mtok": {
        "model-b": {"input": 3.0, "output": 15.0, "cache_write": 3.75, "cache_read": 0.3},
        "model-c": {"input": 15.0, "output": 75.0, "cache_write": 18.75, "cache_read": 1.5},
    },
}
KEYS = ["id", "start", "end", "usage", "cost_usd", "turns", "peak_context", "note"]
START = "2026-11-30T10:00:00Z"
RUN_ID = "20261130-100000"
MARKER = f"RUN {RUN_ID}"
TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
NA_LINE = f"RUN {RUN_ID}: cost n/a USD, peak context n/a tokens\n"


def usage(input=0, output=0, cache_write=0, cache_read=0):
    return {"input": input, "output": output, "cache_write": cache_write, "cache_read": cache_read}


def agent(n, time, model, tokens):
    message = {"id": f"a{n}", "time": time, "role": "agent", "text": "", "tool_calls": []}
    if model is not None:
        message.update(model=model, usage=tokens)
    return message


def session(messages):
    return {"id": "session-1", "agent": None, "finished": True,
            "start": "2026-11-30T09:59:00.000Z", "end": "2026-11-30T10:05:00.000Z",
            "messages": messages}


# Two priced models, every category, one synthetic message, one before start and one after end.
PRICED = session([
    {"id": "p1", "time": "2026-11-30T09:59:00.000Z", "role": "prompt", "text": "/factory run"},
    agent(0, "2026-11-30T09:59:59.000Z", "model-b", usage(input=1_000_000)),
    agent(1, "2026-11-30T10:01:00.000Z", "model-b",
          usage(input=10, output=200, cache_write=1000, cache_read=5000)),
    {"id": "t1", "time": "2026-11-30T10:01:30.000Z", "role": "tool", "call_id": "c1", "ok": True,
     "first_line": MARKER},
    agent(2, "2026-11-30T10:02:00.000Z", "model-c", usage(input=20, output=400, cache_read=8000)),
    dict(agent(3, "2026-11-30T10:03:00.000Z", None, None), usage=usage(input=999_999)),
    agent(4, "2999-01-01T00:00:00.000Z", "model-b", usage(output=1_000_000)),
])
# By hand: message 1 costs (10*3 + 200*15 + 1000*3.75 + 5000*0.3) / 1e6 = 0.00828 and has
# 10 + 1000 + 5000 = 6010 input-side tokens; message 2 costs (20*15 + 400*75 + 8000*1.5) / 1e6
# = 0.0423 and has 20 + 8000 = 8020. Messages 0 (before start), 3 (synthetic) and 4 (after end)
# are left out.
PRICED_USAGE = {"input": 30, "output": 600, "cache_write": 1000, "cache_read": 13000}
PRICED_COST = 0.05058
PRICED_PEAK = 8020


def fake_adapter(record=None, warnings=(), capabilities=("H8",), error=None):
    """A neutral factory_hosts.Adapter whose session read returns the fixture record."""
    calls = []

    def read_session(project_root, marker, env=None):
        calls.append((project_root, marker))
        if error is not None:
            raise error
        return record, list(warnings)

    adapter = factory_hosts.Adapter(HOST, {"name": HOST, "usage_categories": CATEGORIES},
                                    frozenset(capabilities), read_session=read_session)
    adapter.calls = calls
    return adapter


class RunSummaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        self.runs = self.dir / "factory" / "logs" / "runs"
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": CATEGORIES}), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"

    def run_main(self, *argv, adapter=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(list(argv), jobs_dir=self.jobs, shipped_path=self.shipped,
                                   local_path=self.local, hosts_dir=self.hosts, adapter=adapter,
                                   out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def started(self, run_id=RUN_ID, start=START):
        """A saved run summary as run-start writes it, with a fixed start."""
        self.runs.mkdir(parents=True, exist_ok=True)
        summary = dict.fromkeys(KEYS)
        summary.update(id=run_id, start=start)
        (self.runs / f"{run_id}.json").write_text(json.dumps(summary, indent=2) + "\n",
                                                  encoding="utf-8", newline="\n")

    def saved(self, run_id=RUN_ID):
        return json.loads((self.runs / f"{run_id}.json").read_text(encoding="utf-8"))

    def end(self, adapter, run_id=RUN_ID):
        code, out, err = self.run_main("run-end", run_id, adapter=adapter)
        self.assertEqual((code, err), (0, ""))
        return out, self.saved(run_id)

    def assert_null_counts(self, summary, note):
        self.assertEqual(list(summary), KEYS)
        self.assertEqual((summary["usage"], summary["turns"], summary["cost_usd"],
                          summary["peak_context"]), (None, None, None, None))
        self.assertEqual(summary["note"], note)
        self.assertRegex(summary["end"], TIME)

    # ---- run-start (requirement 6) ----------------------------------------

    def test_run_start_writes_the_summary_and_prints_the_run_id(self):
        code, out, err = self.run_main("run-start")
        self.assertEqual((code, err), (0, ""))
        match = re.fullmatch(r"RUN (\d{8}-\d{6}(?:-\d+)?)\n", out)
        self.assertIsNotNone(match, out)
        run_id = match.group(1)
        path = self.runs / f"{run_id}.json"
        raw = path.read_bytes()
        self.assertTrue(raw.endswith(b"}\n"))
        self.assertNotIn(b"\r\n", raw)
        self.assertIn(b'\n  "id": ', raw)
        summary = json.loads(raw)
        self.assertEqual(list(summary), KEYS)
        self.assertEqual(summary["id"], run_id)
        self.assertRegex(summary["start"], TIME)
        self.assertEqual(datetime.strptime(summary["start"], "%Y-%m-%dT%H:%M:%SZ").strftime(
            "%Y%m%d-%H%M%S"), run_id)
        for key in KEYS[2:]:
            self.assertIsNone(summary[key], key)
        self.assertEqual(sorted(p.name for p in self.runs.iterdir()), [path.name])

    def test_run_start_needs_no_configuration_and_writes_no_job_file(self):
        self.shipped.unlink()
        code, out, err = self.run_main("run-start")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("RUN "))
        self.assertEqual(list(self.jobs.iterdir()), [])

    def test_run_start_takes_the_smallest_free_suffix(self):
        now = datetime(2026, 11, 30, 10, 0, 0, tzinfo=timezone.utc)
        ids = [factory_runs.run_start(self.jobs, now) for _ in range(3)]
        self.assertEqual(ids, [RUN_ID, f"{RUN_ID}-2", f"{RUN_ID}-3"])
        for run_id in ids:
            self.assertEqual(self.saved(run_id)["id"], run_id)
            self.assertEqual(self.saved(run_id)["start"], START)

    # ---- run-end (requirement 7) ------------------------------------------

    def test_run_end_sums_the_priced_record_within_the_window(self):
        self.started()
        adapter = fake_adapter(PRICED)
        out, summary = self.end(adapter)
        self.assertEqual(list(summary), KEYS)
        self.assertEqual((summary["id"], summary["start"]), (RUN_ID, START))
        self.assertRegex(summary["end"], TIME)
        self.assertEqual(summary["usage"], PRICED_USAGE)
        self.assertEqual(summary["turns"], 2)
        self.assertEqual(summary["peak_context"], PRICED_PEAK)
        self.assertEqual(summary["cost_usd"], PRICED_COST)
        self.assertIsNone(summary["note"])
        self.assertEqual(out, f"RUN {RUN_ID}: cost 0.05 USD, peak context {PRICED_PEAK} tokens\n")
        self.assertEqual(adapter.calls, [(self.dir, MARKER)])

    def test_run_end_leaves_out_messages_outside_the_window(self):
        self.started(start="2026-11-30T10:01:30Z")
        _, summary = self.end(fake_adapter(PRICED))
        self.assertEqual(summary["usage"], usage(input=20, output=400, cache_read=8000))
        self.assertEqual(summary["turns"], 1)
        self.assertEqual(summary["peak_context"], 8020)
        self.assertEqual(summary["cost_usd"], 0.0423)

    def test_run_end_leaves_out_synthetic_messages(self):
        self.started()
        record = session([dict(agent(1, "2026-11-30T10:01:00.000Z", None, None),
                               usage=usage(input=5))])
        out, summary = self.end(fake_adapter(record))
        self.assertEqual(summary["usage"], usage())
        self.assertEqual((summary["turns"], summary["peak_context"], summary["cost_usd"]), (0, 0, 0.0))
        self.assertIsNone(summary["note"])
        self.assertEqual(out, f"RUN {RUN_ID}: cost 0.00 USD, peak context 0 tokens\n")

    def test_run_end_with_an_unpriced_model_keeps_the_counts(self):
        self.started()
        record = session([agent(1, "2026-11-30T10:01:00.000Z", "model-b", usage(input=10, output=20)),
                          agent(2, "2026-11-30T10:02:00.000Z", "model-z", usage(input=7, cache_read=3))])
        out, summary = self.end(fake_adapter(record))
        self.assertEqual(summary["usage"], usage(input=17, output=20, cache_read=3))
        self.assertEqual((summary["turns"], summary["peak_context"]), (2, 10))
        self.assertIsNone(summary["cost_usd"])
        self.assertEqual(summary["note"], f"{RUN_ID}: no price for model model-z in prices_usd_per_mtok")
        self.assertEqual(out, f"RUN {RUN_ID}: cost n/a USD, peak context 10 tokens\n")

    def test_run_end_without_run_records(self):
        self.started()
        adapter = fake_adapter(PRICED, capabilities=())
        out, summary = self.end(adapter)
        self.assert_null_counts(summary, "the host provides no run records")
        self.assertEqual(out, NA_LINE)
        self.assertEqual(adapter.calls, [])

    def test_run_end_with_no_record(self):
        self.started()
        out, summary = self.end(fake_adapter(None))
        self.assert_null_counts(summary, "orchestrator record: not found")
        self.assertEqual(out, NA_LINE)

    def test_run_end_with_a_warning_names_the_first_warning(self):
        self.started()
        out, summary = self.end(fake_adapter(None, warnings=["s.jsonl: cannot parse run record: line 3",
                                                             "second"]))
        self.assert_null_counts(summary, "orchestrator record: s.jsonl: cannot parse run record: line 3")
        self.assertEqual(out, NA_LINE)

    def test_run_end_with_a_raising_read(self):
        self.started()
        out, summary = self.end(fake_adapter(error=ValueError("bad\nhost data")))
        self.assert_null_counts(summary, "orchestrator record: ValueError: bad host data")
        self.assertEqual(out, NA_LINE)

    def test_run_end_note_is_cut_to_200_characters(self):
        self.started()
        _, summary = self.end(fake_adapter(None, warnings=["w" * 500]))
        self.assertEqual(summary["note"], ("orchestrator record: " + "w" * 500)[:200])

    def test_run_end_again_recomputes_with_a_new_end(self):
        self.started()
        self.end(fake_adapter(None))
        path = self.runs / f"{RUN_ID}.json"
        summary = self.saved()
        summary["end"] = "2026-11-30T10:00:01Z"
        path.write_text(json.dumps(summary), encoding="utf-8", newline="\n")
        _, again = self.end(fake_adapter(PRICED))
        self.assertNotEqual(again["end"], "2026-11-30T10:00:01Z")
        self.assertEqual((again["start"], again["cost_usd"], again["note"]), (START, PRICED_COST, None))

    def test_run_end_writes_the_summary_format(self):
        self.started()
        self.end(fake_adapter(PRICED))
        raw = (self.runs / f"{RUN_ID}.json").read_bytes()
        self.assertTrue(raw.endswith(b"}\n"))
        self.assertNotIn(b"\r\n", raw)
        self.assertIn(b'\n  "usage": {\n    "input": 30,', raw)
        self.assertEqual([p.name for p in self.runs.iterdir()], [f"{RUN_ID}.json"])

    def test_run_end_malformed_id_is_a_usage_error(self):
        for run_id in ("..", ".", "a/b", "a b", "run\\x", ""):
            with self.subTest(run_id=run_id):
                code, out, err = self.run_main("run-end", run_id, adapter=fake_adapter(PRICED))
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(err.count("\n"), 1, err)
        self.assertFalse(self.runs.exists())

    def test_run_end_unknown_id_names_it_and_writes_nothing(self):
        code, out, err = self.run_main("run-end", "20261130-999999", adapter=fake_adapter(PRICED))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.count("\n"), 1, err)
        self.assertIn("20261130-999999", err)
        self.assertFalse(self.runs.exists())

    def test_run_end_file_without_a_start_names_it_and_writes_nothing(self):
        self.runs.mkdir(parents=True)
        for text in ("[]", "{not json", json.dumps({"id": RUN_ID, "start": None})):
            with self.subTest(text=text):
                path = self.runs / f"{RUN_ID}.json"
                path.write_text(text, encoding="utf-8")
                code, out, err = self.run_main("run-end", RUN_ID, adapter=fake_adapter(PRICED))
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.count("\n"), 1, err)
                self.assertIn(RUN_ID, err)
                self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_run_end_configuration_failure_is_one_line(self):
        self.started()
        self.shipped.write_text("{not json", encoding="utf-8")
        code, out, err = self.run_main("run-end", RUN_ID, adapter=fake_adapter(PRICED))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.count("\n"), 1, err)
        self.assertIsNone(self.saved()["end"])

    # ---- kept apart (requirement 8) ---------------------------------------

    def test_run_summary_changes_no_job_and_no_total(self):
        folder = self.jobs / "001-a"
        folder.mkdir()
        record = {"id": "001-a", "issue": 1, "title": "A job", "stage": "merged", "round": 1,
                  "cost_usd": 1.25, "started_at": "2026-11-30T09:00:00Z",
                  "ended_at": "2026-11-30T09:30:00Z"}
        (folder / "job.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8",
                                         newline="\n")
        (folder / "agent-runs.json").write_text(json.dumps([{"run": "r1", "cost_usd": 1.25}]) + "\n",
                                                encoding="utf-8", newline="\n")
        before = {p.relative_to(self.jobs).as_posix(): p.read_bytes()
                  for p in self.jobs.rglob("*") if p.is_file()}
        code, summary_before, err = self.run_main("summary")
        self.assertEqual((code, err), (0, ""))

        code, out, err = self.run_main("run-start")
        self.assertEqual((code, err), (0, ""))
        run_id = out.split()[1]
        self.started(run_id=run_id, start=START)
        code, out, err = self.run_main("run-end", run_id, adapter=fake_adapter(PRICED))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.saved(run_id)["cost_usd"], PRICED_COST)

        after = {p.relative_to(self.jobs).as_posix(): p.read_bytes()
                 for p in self.jobs.rglob("*") if p.is_file()}
        self.assertEqual(after, before)
        code, summary_after, err = self.run_main("summary")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(summary_after, summary_before)
        self.assertIn("total: $1.25", summary_after)

    def test_summaries_live_outside_the_jobs_folder(self):
        self.assertEqual(factory_runs.run_summaries_dir(self.jobs), self.runs)
        self.assertEqual(factory_runs.run_summaries_dir(factory_jobs.JOBS_DIR),
                         factory_jobs.JOBS_DIR.parent / "logs" / "runs")


if __name__ == "__main__":
    unittest.main()
