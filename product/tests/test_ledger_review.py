"""Tests for the Job Ledger's review operation (spec 002, User Story 3).

Every test builds its job folders in a temporary directory, sets the routed
reviewers straight in the fixture record and feeds the review text through an
injected input stream. The sync test gets a temporary configuration and hosts
folder whose adapter has no run records. Nothing touches the product's jobs
folder, the real standard input, the product's configuration, the real forge
or the network.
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
ROUTED = {"code": {"tier": "large", "model": "model-c"},
          "ux": {"tier": "medium", "model": "model-b"}}
PASS = b"VERDICT: PASS\n\nThe change is fine.\n"
CHANGES = b"VERDICT: CHANGES\n\n1. Fix the lock.\n"
NEEDED = "VERDICT: PASS or VERDICT: CHANGES"
HOST = "fake-host"
CONFIG = {"host": HOST, "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
          "protected_paths": []}


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage="review", job=JOB, jobs=None, rounds=(1,), **fields):
        folder = (jobs or self.jobs) / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "round": 1, "routed": ROUTED, "reviews": {}}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        for number in rounds:
            (folder / f"round-{number}").mkdir()
        return folder

    def record_bytes(self, job=JOB):
        return (self.jobs / job / "job.json").read_bytes()

    def run_main(self, *argv, data=b"", jobs=None, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(list(argv), jobs_dir=jobs or self.jobs, out=out, err=err,
                                   inp=io.BytesIO(data), **kwargs)
        return code, out.getvalue(), err.getvalue()

    def review(self, data, reviewer="code", job=JOB):
        return self.run_main("review", job, reviewer, data=data)

    def assert_saved(self, path, data, verdict, result):
        code, out, err = result
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{path.resolve()}: VERDICT: {verdict}\n")
        self.assertEqual(path.read_bytes(), data)

    def assert_refused(self, result, *phrases):
        code, out, err = result
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_ledger: "), err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)

    # ---- scenario 1: a valid review is saved -------------------------------

    def test_pass_review_is_saved_in_the_current_round(self):
        folder = self.make_job(round=2, rounds=(1, 2))
        result = self.review(PASS)
        self.assert_saved(folder / "round-2" / "review-code.md", PASS, "PASS", result)
        self.assertFalse((folder / "round-1" / "review-code.md").exists())

    def test_changes_review_is_saved_in_the_current_round(self):
        folder = self.make_job(round=2, rounds=(1, 2))
        result = self.review(CHANGES)
        self.assert_saved(folder / "round-2" / "review-code.md", CHANGES, "CHANGES", result)

    def test_a_missing_round_folder_is_created(self):
        folder = self.make_job(round=3, rounds=())
        result = self.review(PASS)
        self.assert_saved(folder / "round-3" / "review-code.md", PASS, "PASS", result)

    def test_save_leaves_the_record_unchanged(self):
        self.make_job()
        before = self.record_bytes()
        self.assertEqual(self.review(PASS)[0], 0)
        self.assertEqual(self.record_bytes(), before)

    # ---- scenario 2: refusals write nothing ---------------------------------

    def test_a_job_not_in_review_is_refused(self):
        for stage in ("gate", "approve", "build", "needs-human"):
            with self.subTest(stage=stage):
                jobs = self.dir / f"jobs-{stage}"
                folder = self.make_job(stage, jobs=jobs)
                before = (folder / "job.json").read_bytes()
                result = self.run_main("review", JOB, "code", data=PASS, jobs=jobs)
                self.assert_refused(result, JOB, stage, "review")
                self.assertFalse((folder / "round-1" / "review-code.md").exists())
                self.assertEqual((folder / "job.json").read_bytes(), before)

    def test_a_reviewer_that_is_not_routed_is_refused(self):
        folder = self.make_job()
        self.assert_refused(self.review(PASS, reviewer="security"), JOB, "security",
                            "code, ux")
        self.assertEqual(list((folder / "round-1").iterdir()), [])

    def test_a_record_with_no_routed_object_is_refused(self):
        folder = self.make_job(routed=["code"])
        self.assert_refused(self.review(PASS), JOB, "code")
        self.assertEqual(list((folder / "round-1").iterdir()), [])

    def test_a_bad_first_line_is_refused(self):
        cases = (
            (b"VERDICT: pass\nbody\n", "'VERDICT: pass'"),
            (b"VERDICT: PASS \nbody\n", "'VERDICT: PASS '"),
            (b"VERDICT: APPROVE\nbody\n", "'VERDICT: APPROVE'"),
            (b"\nVERDICT: PASS\n", "empty"),
            (b"", "empty"),
        )
        folder = self.make_job()
        for data, found in cases:
            with self.subTest(data=data):
                self.assert_refused(self.review(data), JOB, found, NEEDED)
                self.assertEqual(list((folder / "round-1").iterdir()), [])

    def test_an_earlier_valid_review_stays(self):
        folder = self.make_job()
        self.assertEqual(self.review(PASS)[0], 0)
        for data in (b"VERDICT: APPROVE\n", b"VERDICT: PASS\n\xff\xfe\n"):
            with self.subTest(data=data):
                self.assertEqual(self.review(data)[0], 1)
                self.assertEqual((folder / "round-1" / "review-code.md").read_bytes(), PASS)
                self.assertEqual([p.name for p in (folder / "round-1").iterdir()],
                                 ["review-code.md"])

    def test_a_record_in_review_without_a_round_is_refused(self):
        for value in ("missing", 0, "2", True):
            with self.subTest(round=value):
                jobs = self.dir / f"jobs-{value}"
                folder = self.make_job(jobs=jobs, rounds=(), round=value)
                if value == "missing":
                    record = json.loads((folder / "job.json").read_text(encoding="utf-8"))
                    del record["round"]
                    (folder / "job.json").write_text(json.dumps(record), encoding="utf-8")
                result = self.run_main("review", JOB, "code", data=PASS, jobs=jobs)
                self.assert_refused(result, JOB, "round")
                self.assertEqual(sorted(p.name for p in folder.iterdir()),
                                 ["job.json", "job.lock"])

    # ---- scenario 3: a second save replaces the first -----------------------

    def test_a_second_save_replaces_the_first(self):
        folder = self.make_job()
        path = folder / "round-1" / "review-code.md"
        self.assert_saved(path, PASS, "PASS", self.review(PASS))
        self.assert_saved(path, CHANGES, "CHANGES", self.review(CHANGES))
        self.assertEqual([p.name for p in (folder / "round-1").iterdir()], ["review-code.md"])

    # ---- scenario 4: sync shows the saved verdict ---------------------------

    def test_sync_shows_the_saved_verdict(self):
        self.make_job()
        self.assertEqual(self.review(CHANGES)[0], 0)
        hosts = self.dir / "hosts"
        (hosts / HOST).mkdir(parents=True)
        (hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8"
        )
        shipped = self.dir / "config.json"
        shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        code, out, err = self.run_main("sync", JOB, shipped_path=shipped,
                                       local_path=self.dir / "config.local.json",
                                       hosts_dir=hosts)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(self.record_bytes())["reviews"],
                         {"code": "CHANGES", "ux": "pending"})
        self.assertIn("code:CHANGES ux:pending", out)

    # ---- the text is data -----------------------------------------------------

    def test_text_as_an_argument_is_a_usage_error(self):
        folder = self.make_job()
        code, out, err = self.run_main("review", JOB, "code", "VERDICT: PASS", data=PASS)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(list((folder / "round-1").iterdir()), [])

    def test_shell_characters_are_saved_unchanged(self):
        folder = self.make_job()
        data = b"VERDICT: PASS\n\n$HOME and `whoami` and $(date)\nREVIEW\n'quoted' \"too\"\n"
        result = self.review(data)
        self.assert_saved(folder / "round-1" / "review-code.md", data, "PASS", result)

    def test_line_endings_become_lf(self):
        folder = self.make_job()
        path = folder / "round-1" / "review-code.md"
        result = self.review(b"VERDICT: PASS\r\n\r\nbody\r\n")
        self.assert_saved(path, b"VERDICT: PASS\n\nbody\n", "PASS", result)
        result = self.review(b"VERDICT: CHANGES\rone\r\ntwo\r")
        self.assert_saved(path, b"VERDICT: CHANGES\none\ntwo\n", "CHANGES", result)

    def test_non_utf8_text_is_refused(self):
        folder = self.make_job()
        self.assert_refused(self.review(b"VERDICT: PASS\n\xff\xfe body\n"), JOB, "UTF-8")
        self.assertEqual(list((folder / "round-1").iterdir()), [])

    def test_a_bom_is_allowed_and_kept(self):
        folder = self.make_job()
        data = b"\xef\xbb\xbfVERDICT: PASS\nbody\n"
        result = self.review(data)
        self.assert_saved(folder / "round-1" / "review-code.md", data, "PASS", result)

    # ---- naming a job, the command line ------------------------------------

    def test_issue_number_names_the_job(self):
        folder = self.make_job()
        self.make_job(job="005-other", issue=99)
        result = self.review(PASS, job=str(ISSUE))
        self.assert_saved(folder / "round-1" / "review-code.md", PASS, "PASS", result)
        self.assertFalse((self.jobs / "005-other" / "round-1" / "review-code.md").exists())

    def test_an_unknown_job_is_a_usage_error(self):
        self.make_job()
        for job, phrase in (("999-nothing", "no job 999-nothing"), ("77", "no job for issue 77")):
            with self.subTest(job=job):
                code, out, err = self.review(PASS, job=job)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(phrase, err)
                self.assertNotIn("Traceback", err)

    def test_a_missing_reviewer_is_a_usage_error(self):
        folder = self.make_job()
        code, out, err = self.run_main("review", JOB, data=PASS)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("reviewer", err)
        self.assertEqual(list((folder / "round-1").iterdir()), [])

    def test_help_prints_usage(self):
        code, out, err = self.run_main("review", "--help")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("usage:", out)
        self.assertIn("review", out)
        code, out, err = self.run_main("--help")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("review", out)

    def test_review_needs_no_configuration(self):
        folder = self.make_job()
        missing = self.dir / "missing"
        result = self.run_main(
            "review", JOB, "code", data=PASS, shipped_path=missing / "config.json",
            local_path=missing / "config.local.json", hosts_dir=missing,
        )
        self.assert_saved(folder / "round-1" / "review-code.md", PASS, "PASS", result)

    # ---- the lock ----------------------------------------------------------

    def test_a_review_waits_for_the_lock(self):
        folder = self.make_job()
        path = folder / "round-1" / "review-code.md"
        results = []
        thread = threading.Thread(target=lambda: results.append(self.review(PASS)))
        with factory_ledger.job_lock(folder):
            thread.start()
            time.sleep(0.5)
            self.assertTrue(thread.is_alive())
            self.assertFalse(path.exists())
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assert_saved(path, PASS, "PASS", results[0])


class DecisionRecordTest(unittest.TestCase):
    def test_adr_covers_the_review_choices(self):
        path = PRODUCT_DIR / "docs" / "decisions" / "0015-job-ledger-review.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("`job.json`", "standard input", "UTF-8", "LF", "`os.replace`",
                       "trailing", "`round-<N>/`"):
            self.assertIn(phrase, text)

    def test_agents_md_names_the_review_command(self):
        text = (PRODUCT_DIR.parent / "AGENTS.md").read_text(encoding="utf-8")
        validation = text.split("## Validation", 1)[1].split("\n## ", 1)[0]
        self.assertIn("python3 -B product/factory/bin/factory_ledger.py review <job> <reviewer>",
                      validation)


if __name__ == "__main__":
    unittest.main()
