"""Tests for the Job Ledger's sync operation (spec 002, User Story 4).

Every test builds its job folders, configuration and hosts folder in a
temporary directory and sets the routed reviewers straight in the fixture
record. The hosts folder's adapter has no run records (H8), so sync never
reads a host home. Nothing touches the product's jobs folder, the product's
configuration, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_ledger

JOB = "004-dark-mode"
ISSUE = 12
SHA = "0123456789abcdef0123456789abcdef01234567"
ROUTED = {"code": {"tier": "large", "model": "model-c"},
          "ux": {"tier": "medium", "model": "model-b"}}
INTAKE = "DECISION: ACCEPT\nRISK: medium\nSURFACES: ui, security\nRESCOPED: no\n\n## Summary\n"
HOST = "fake-host"
CONFIG = {"host": HOST, "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
          "protected_paths": []}


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8"
        )
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage, job=JOB, jobs=None, files=None, **fields):
        folder = (jobs or self.jobs) / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "round": 1, "cost_usd": 1.5}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        for name, data in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return folder

    def record_bytes(self, job=JOB, jobs=None):
        return ((jobs or self.jobs) / job / "job.json").read_bytes()

    def record(self, job=JOB):
        return json.loads(self.record_bytes(job))

    def run_main(self, *argv, jobs=None, shipped=None, hosts=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=jobs or self.jobs, shipped_path=shipped or self.shipped,
            local_path=self.local, hosts_dir=hosts or self.hosts, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def sync(self, job=JOB):
        code, out, err = self.run_main("sync", job)
        self.assertEqual((code, err), (0, ""))
        return out

    # ---- intake fields: scenarios 1 and 2 ----------------------------------

    def test_intake_header_fills_the_intake_fields(self):
        self.make_job("build", files={"intake.md": INTAKE})
        self.sync()
        self.assertEqual(self.record()["intake"], {
            "decision": "ACCEPT", "risk": "medium", "surfaces": ["ui", "security"],
            "rescoped": False,
        })

    def test_surfaces_none_is_an_empty_list(self):
        self.make_job("build", files={
            "intake.md": "DECISION: ACCEPT\nRISK: high\nSURFACES: none\nRESCOPED: yes\n",
        })
        self.sync()
        intake = self.record()["intake"]
        self.assertEqual(intake["surfaces"], [])
        self.assertIs(intake["rescoped"], True)

    def test_surfaces_are_trimmed_and_empty_items_dropped(self):
        self.make_job("build", files={"intake.md": "SURFACES:  ui ,, data ,\n"})
        self.sync()
        self.assertEqual(self.record()["intake"]["surfaces"], ["ui", "data"])

    def test_no_intake_file_gives_null_fields(self):
        self.make_job("build")
        self.sync()
        self.assertEqual(self.record()["intake"], {
            "decision": None, "risk": None, "surfaces": None, "rescoped": None,
        })

    def test_keys_are_case_insensitive_and_a_missing_key_is_null(self):
        self.make_job("build", files={
            "intake.md": "decision: ACCEPT\nRisk: low\nrescoped: NO\n",
        })
        self.sync()
        self.assertEqual(self.record()["intake"], {
            "decision": "ACCEPT", "risk": "low", "surfaces": None, "rescoped": False,
        })

    def test_rescoped_other_than_yes_or_no_is_null(self):
        self.make_job("build", files={"intake.md": "RESCOPED: maybe\n"})
        self.sync()
        self.assertIsNone(self.record()["intake"]["rescoped"])

    # ---- gate verdict ------------------------------------------------------

    def test_gate_verdict_comes_from_the_current_round(self):
        self.make_job("gate", round=2, files={
            "round-1/checks.md": f"GATE: FAIL\nCOMMIT: {SHA}\n",
            "round-2/checks.md": f"GATE: PASS\nCOMMIT: {SHA}\n\nchecks output\n",
        })
        out = self.sync()
        self.assertEqual(self.record()["gate"], "PASS")
        self.assertEqual(out, f"{JOB}: gate (round 2) gate:PASS\n")

    def test_no_gate_record_is_empty(self):
        self.make_job("build", round=2, gate="FAIL",
                      files={"round-1/checks.md": f"GATE: FAIL\nCOMMIT: {SHA}\n"})
        out = self.sync()
        self.assertEqual(self.record()["gate"], "")
        self.assertEqual(out, f"{JOB}: build (round 2) gate:-\n")

    def test_no_round_means_no_gate(self):
        self.make_job("spec", round=0, files={"round-0/checks.md": "GATE: PASS\n"})
        out = self.sync()
        self.assertEqual(self.record()["gate"], "")
        self.assertEqual(out, f"{JOB}: spec (round 0) gate:-\n")

    # ---- review verdicts: scenario 3 ---------------------------------------

    def test_missing_and_garbage_reviews_are_pending_and_invalid(self):
        self.make_job("review", routed=ROUTED, files={
            "round-1/review-ux.md": "LGTM, ship it\n\nVERDICT: PASS\n",
        })
        self.sync()
        self.assertEqual(self.record()["reviews"], {"code": "pending", "ux": "invalid"})

    def test_verdict_lines_give_pass_and_changes(self):
        self.make_job("review", routed=ROUTED, files={
            "round-1/review-code.md": "VERDICT: PASS\n\nfine\n",
            "round-1/review-ux.md": "VERDICT: CHANGES\n\n1. fix it\n",
        })
        out = self.sync()
        self.assertEqual(self.record()["reviews"], {"code": "PASS", "ux": "CHANGES"})
        self.assertEqual(out, f"{JOB}: review (round 1) gate:- code:PASS ux:CHANGES\n")

    def test_empty_non_utf8_and_inexact_reviews_are_invalid(self):
        routed = {name: {"tier": "small", "model": "model-a"}
                  for name in ("empty", "binary", "lower", "spaced")}
        self.make_job("review", routed=routed, files={
            "round-1/review-empty.md": "",
            "round-1/review-binary.md": b"VERDICT: PASS\n\xff\xfe\n",
            "round-1/review-lower.md": "verdict: pass\n",
            "round-1/review-spaced.md": "VERDICT: PASS \n",
        })
        self.sync()
        self.assertEqual(self.record()["reviews"], dict.fromkeys(routed, "invalid"))

    def test_reviews_are_rebuilt_from_routed_in_its_order(self):
        routed = {"ux": ROUTED["ux"], "code": ROUTED["code"]}
        self.make_job("approve", routed=routed, reviews={"old": "PASS", "code": "CHANGES"},
                      files={"round-1/review-code.md": "VERDICT: PASS\n"})
        out = self.sync()
        reviews = self.record()["reviews"]
        self.assertEqual(reviews, {"ux": "pending", "code": "PASS"})
        self.assertEqual(list(reviews), ["ux", "code"])
        self.assertEqual(out, f"{JOB}: approve (round 1) gate:- ux:pending code:PASS\n")

    def test_every_stage_from_review_onward_reads_reviews(self):
        for stage in ("review", "approve", "merging", "needs-human", "merged", "rejected"):
            with self.subTest(stage=stage):
                jobs = self.dir / f"jobs-{stage}"
                self.make_job(stage, jobs=jobs, routed=ROUTED, reviews={"code": "PASS"})
                code, _, err = self.run_main("sync", JOB, jobs=jobs)
                self.assertEqual((code, err), (0, ""))
                reviews = json.loads(self.record_bytes(jobs=jobs))["reviews"]
                self.assertEqual(reviews, {"code": "pending", "ux": "pending"})

    def test_reviews_before_review_are_unchanged(self):
        for stage in ("intake", "needs-info", "spec", "build", "gate"):
            with self.subTest(stage=stage):
                jobs = self.dir / f"jobs-{stage}"
                self.make_job(stage, jobs=jobs, routed=ROUTED,
                              reviews={"code": "CHANGES", "ux": "PASS"},
                              files={"round-1/review-code.md": "VERDICT: PASS\n"})
                code, out, err = self.run_main("sync", JOB, jobs=jobs)
                self.assertEqual((code, err), (0, ""))
                reviews = json.loads(self.record_bytes(jobs=jobs))["reviews"]
                self.assertEqual(reviews, {"code": "CHANGES", "ux": "PASS"})
                self.assertEqual(out, f"{JOB}: {stage} (round 1) gate:- code:CHANGES ux:PASS\n")

    def test_review_stage_without_a_round_fails_and_writes_nothing(self):
        for value in (0, None, "2", True):
            with self.subTest(round=value):
                jobs = self.dir / f"jobs-{value}"
                self.make_job("review", jobs=jobs, round=value, routed=ROUTED,
                              files={"intake.md": INTAKE})
                before = self.record_bytes(jobs=jobs)
                code, out, err = self.run_main("sync", JOB, jobs=jobs)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("round", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.record_bytes(jobs=jobs), before)

    # ---- the output line (FR-012) ------------------------------------------

    def test_output_line(self):
        self.make_job("review", round=2, routed=ROUTED, files={
            "round-2/checks.md": f"GATE: PASS\nCOMMIT: {SHA}\n",
            "round-2/review-code.md": "VERDICT: PASS\n",
        })
        code, out, err = self.run_main("sync", JOB)
        self.assertEqual((code, out, err),
                         (0, f"{JOB}: review (round 2) gate:PASS code:PASS ux:pending\n", ""))

    def test_reviewer_with_no_state_prints_a_dash(self):
        self.make_job("build", routed=ROUTED, reviews={"code": "PASS"})
        self.assertEqual(self.sync(), f"{JOB}: build (round 1) gate:- code:PASS ux:-\n")

    def test_missing_or_non_object_routed_prints_no_reviewer(self):
        for routed in (None, ["code", "ux"]):
            with self.subTest(routed=routed):
                jobs = self.dir / f"jobs-{type(routed).__name__}"
                fields = {} if routed is None else {"routed": routed}
                self.make_job("review", jobs=jobs, reviews={"code": "PASS"}, **fields)
                code, out, err = self.run_main("sync", JOB, jobs=jobs)
                self.assertEqual((code, out, err), (0, f"{JOB}: review (round 1) gate:-\n", ""))
                self.assertEqual(json.loads(self.record_bytes(jobs=jobs))["reviews"], {})

    # ---- the rest of the record --------------------------------------------

    def test_other_fields_are_kept_and_the_record_ends_in_lf(self):
        self.make_job("review", round=2, routed=ROUTED, cost_usd=3.25, pr=42,
                      files={"intake.md": INTAKE})
        before = self.record()
        self.sync()
        data = self.record_bytes()
        after = json.loads(data)
        for field in ("id", "issue", "title", "stage", "round", "routed", "pr"):
            self.assertEqual(after[field], before[field], field)
        self.assertTrue(data.endswith(b"}\n"))
        self.assertNotIn(b"\r\n", data)

    def test_sync_fails_on_a_configuration_or_adapter_error(self):
        missing = self.dir / "missing"
        broken = self.dir / "broken-hosts"
        (broken / HOST).mkdir(parents=True)
        (broken / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"], "short_name": "("}),
            encoding="utf-8",
        )
        cases = (
            ("missing config", {"shipped": missing / "config.json"}, "config.json"),
            ("adapter cannot load", {"hosts": broken}, "short_name"),
        )
        self.make_job("build", files={"intake.md": INTAKE})
        before = self.record_bytes()
        for name, kwargs, phrase in cases:
            with self.subTest(name):
                code, out, err = self.run_main("sync", JOB, **kwargs)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertTrue(err.startswith("factory_ledger: "), err)
                self.assertIn(phrase, err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.record_bytes(), before)

    # ---- naming a job, the command line ------------------------------------

    def test_issue_number_names_the_job(self):
        results = []
        for form in (JOB, str(ISSUE)):
            jobs = self.dir / f"jobs-{len(results)}"
            self.make_job("review", jobs=jobs, routed=ROUTED, files={"intake.md": INTAKE})
            self.make_job("review", job="005-other", jobs=jobs, issue=99)
            code, out, err = self.run_main("sync", form, jobs=jobs)
            results.append((code, out, err, self.record_bytes(jobs=jobs)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][:3],
                         (0, f"{JOB}: review (round 1) gate:- code:pending ux:pending\n", ""))

    def test_command_line_errors(self):
        self.make_job("build")
        cases = (
            (["sync", "999-nothing"], "no job 999-nothing"),
            (["sync", "77"], "no job for issue 77"),
            (["sync"], "job"),
            (["refresh", JOB], "refresh"),
        )
        for argv, phrase in cases:
            with self.subTest(argv=argv):
                code, out, err = self.run_main(*argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(phrase, err)
                self.assertNotIn("Traceback", err)
        for argv in (["--help"], ["sync", "-h"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_main(*argv)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("usage:", out)
                self.assertIn("sync", out)

    def test_bad_record_is_one_line(self):
        folder = self.jobs / JOB
        folder.mkdir()
        (folder / "job.json").write_text("{not json", encoding="utf-8")
        code, out, err = self.run_main("sync", JOB)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("not a valid job record", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((folder / "job.json").read_bytes(), b"{not json")

    # ---- the lock ----------------------------------------------------------

    def test_a_sync_waits_for_the_lock(self):
        folder = self.make_job("build", files={"intake.md": INTAKE})
        before = self.record_bytes()
        results = []
        thread = threading.Thread(target=lambda: results.append(self.run_main("sync", JOB)))
        with factory_ledger.job_lock(folder):
            thread.start()
            time.sleep(0.5)
            self.assertTrue(thread.is_alive())
            self.assertEqual(self.record_bytes(), before)
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results[0][0], 0)
        self.assertEqual(self.record()["intake"]["decision"], "ACCEPT")


class DecisionRecordTest(unittest.TestCase):
    def test_adr_covers_the_sync_choices(self):
        path = PRODUCT_DIR / "docs" / "decisions" / "0012-job-ledger-sync.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("`null`", "`rescoped`", '`""`', "`gate:-`", "`<name>:-`",
                       "`needs-human`", "`routed`", "UTF-8", "configuration"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
