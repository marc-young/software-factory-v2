"""Tests for the Job Ledger's summary command (spec 002, User Story 5).

Every test builds its job folders in a temporary directory. Nothing touches
the product's jobs folder, the configuration, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_ledger

TOTAL = "(API-equivalent cost, factory agents only)"
HEADER = ["job", "issue", "stage", "round", "pr", "cost", "time"]
START = "2026-01-01T00:00:00Z"


class SummaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)

    # ---- fixtures --------------------------------------------------------

    def make_job(self, job, issue, stage="build", files=None, **fields):
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": issue, "stage": stage, "round": 1}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        for name, data in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data.encode("utf-8"))
        return folder

    def make_three(self):
        self.make_job("003-gamma", 30, stage="review", round=2, pr=41, cost_usd=2.5,
                      started_at=START, ended_at="2026-01-01T00:10:00Z")
        self.make_job("001-alpha", 10, stage="intake")
        self.make_job("002-beta", 20, stage="gate", pr=40, cost_usd=1.25,
                      started_at=START, ended_at="2026-01-01T01:02:03Z")

    def run_main(self, *argv, jobs=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(list(argv), jobs_dir=jobs or self.jobs, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def summary(self, *names):
        code, out, err = self.run_main("summary", *names)
        self.assertEqual((code, err), (0, ""))
        return [line.split() for line in out.splitlines()]

    def snapshot(self):
        return {str(p.relative_to(self.jobs)): p.read_bytes()
                for p in sorted(self.jobs.rglob("*")) if p.is_file()}

    # ---- scenario 1: one row per job, then the total ------------------------

    def test_one_row_per_job_then_the_total(self):
        self.make_three()
        lines = self.summary()
        self.assertEqual(lines[0], HEADER)
        self.assertEqual(lines[1:4], [
            ["001-alpha", "10", "intake", "1", "-", "-", "-"],
            ["002-beta", "20", "gate", "1", "#40", "$1.25", "1:02:03"],
            ["003-gamma", "30", "review", "2", "#41", "$2.50", "0:10:00"],
        ])
        self.assertEqual(len(lines), 5)
        self.assertEqual(" ".join(lines[4]), f"total: $3.75 {TOTAL}")

    def test_columns_line_up(self):
        self.make_three()
        code, out, _ = self.run_main("summary")
        self.assertEqual(code, 0)
        rows = out.splitlines()[:4]
        for name in HEADER[1:]:
            column = rows[0].index(name)
            for row in rows[1:]:
                self.assertEqual(row[column - 1], " ", (name, row))
                self.assertNotEqual(row[column], " ", (name, row))

    # ---- scenario 2: named jobs only, display only --------------------------

    def test_named_jobs_by_id_and_issue_number(self):
        self.make_three()
        lines = self.summary("003-gamma", "10")
        self.assertEqual([line[0] for line in lines[1:-1]], ["003-gamma", "001-alpha"])
        self.assertEqual(" ".join(lines[-1]), f"total: $2.50 {TOTAL}")

    def test_a_job_named_twice_is_listed_once(self):
        self.make_three()
        lines = self.summary("002-beta", "20", "002-beta")
        self.assertEqual([line[0] for line in lines[1:-1]], ["002-beta"])

    def test_summary_saves_nothing(self):
        self.make_three()
        self.make_job("004-delta", 50, stage="review", round=1,
                      routed={"code": {}}, intake={"decision": "OLD"},
                      files={"intake.md": "DECISION: ACCEPT\n",
                             "round-1/checks.md": "GATE: PASS\n"})
        before = self.snapshot()
        self.summary()
        self.summary("004-delta", "10")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.jobs.rglob("job.lock")), [])

    def test_refresh_is_for_display_only(self):
        self.make_job("001-alpha", 10, intake={"decision": "NEEDS-INFO"},
                      files={"intake.md": "DECISION: ACCEPT\nRISK: low\n"})
        rows = factory_ledger.summary(self.jobs, [])
        self.assertEqual([job_id for job_id, _ in rows], ["001-alpha"])
        self.assertEqual(rows[0][1]["intake"]["decision"], "ACCEPT")
        stored = json.loads((self.jobs / "001-alpha" / "job.json").read_bytes())
        self.assertEqual(stored["intake"], {"decision": "NEEDS-INFO"})

    # ---- placeholders ----------------------------------------------------------

    def test_missing_values_show_a_placeholder(self):
        self.make_job("001-alpha", 10, cost_usd=0.5)
        self.make_job("002-beta", 20)
        self.make_job("003-gamma", "x", stage=None, round=True, pr="7", cost_usd=True,
                      started_at="yesterday")
        lines = self.summary()
        self.assertEqual(lines[2], ["002-beta", "20", "build", "1", "-", "-", "-"])
        self.assertEqual(lines[3], ["003-gamma", "-", "-", "-", "-", "-", "-"])
        self.assertEqual(" ".join(lines[-1]), f"total: $0.50 {TOTAL}")

    # ---- time --------------------------------------------------------------------

    def test_closed_job_time(self):
        self.make_job("001-alpha", 10, started_at=START, ended_at="2026-01-01T01:02:03Z")
        self.assertEqual(self.summary()[1][-1], "1:02:03")

    def test_open_job_time_runs_to_now(self):
        self.make_job("001-alpha", 10, started_at=START, ended_at=None)
        self.make_job("002-beta", 20, started_at=START)
        now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        lines = factory_ledger.summary_lines(factory_ledger.summary(self.jobs, []), now)
        self.assertEqual([line.split()[-1] for line in lines[1:3]], ["27:04:05", "27:04:05"])

    def test_bad_times_show_a_placeholder(self):
        self.make_job("001-alpha", 10, started_at=START, ended_at="not a time")
        self.make_job("002-beta", 20, started_at="2026-01-02T00:00:00Z", ended_at=START)
        self.make_job("003-gamma", 30, started_at=5, ended_at=START)
        lines = self.summary()
        self.assertEqual([line[-1] for line in lines[1:4]], ["-", "-", "-"])

    # ---- edge cases --------------------------------------------------------------

    def test_command_line_errors(self):
        self.make_three()
        cases = (
            (["summary", "999-nothing"], "no job 999-nothing"),
            (["summary", "77"], "no job for issue 77"),
            (["summary", "001-alpha", "77"], "no job for issue 77"),
            (["tabulate"], "tabulate"),
        )
        for argv, phrase in cases:
            with self.subTest(argv=argv):
                code, out, err = self.run_main(*argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(phrase, err)
                self.assertNotIn("Traceback", err)
        for argv in (["--help"], ["summary", "-h"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_main(*argv)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("usage:", out)
                self.assertIn("summary", out)

    def test_ambiguous_issue_number_is_a_usage_error(self):
        self.make_job("001-alpha", 10)
        self.make_job("002-beta", 10)
        code, out, err = self.run_main("summary", "10")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("more than one job", err)

    def test_bad_record_is_one_line(self):
        self.make_job("001-alpha", 10)
        folder = self.jobs / "002-beta"
        folder.mkdir()
        (folder / "job.json").write_text("{not json", encoding="utf-8")
        code, out, err = self.run_main("summary")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("not a valid job record", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((folder / "job.json").read_bytes(), b"{not json")

    def test_refresh_refusal_is_one_line(self):
        self.make_job("001-alpha", 10, stage="review", round=None)
        code, out, err = self.run_main("summary")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("001-alpha: the record has no round number", err)

    def test_folders_without_a_record_are_not_jobs(self):
        self.make_job("001-alpha", 10)
        (self.jobs / "002-empty").mkdir()
        (self.jobs / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual([line[0] for line in self.summary()[1:-1]], ["001-alpha"])

    def test_no_jobs(self):
        for jobs in (self.jobs, self.dir / "missing"):
            with self.subTest(jobs=jobs):
                code, out, err = self.run_main("summary", jobs=jobs)
                self.assertEqual((code, err), (0, ""))
                lines = out.splitlines()
                self.assertEqual(lines[0].split(), HEADER)
                self.assertEqual(lines[1:], [f"total: $0.00 {TOTAL}"])
        self.assertFalse((self.dir / "missing").exists())


if __name__ == "__main__":
    unittest.main()
