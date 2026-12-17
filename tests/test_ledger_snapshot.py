"""Tests for the Ledger's snapshot command (spec 002 FR-017, spec 003 User Story 2).

Every test builds its job folders and configuration in a temporary directory,
and the forge is a fake client. Nothing touches the product's jobs folder, the
real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_health
import factory_jobs
import factory_ledger
from tests.test_ledger import CONFIG, HOST
from tests.test_ledger_create import (AUTHOR, ISSUE, OPERATOR, STRANGER, STRANGER_TEXT,
                                      FakeForge, comment)

JOB = "021-fix-the-limit-resume"
OLD_BODY = "Resume the builder after a usage limit.\n"
MARKER_LINE = "<!-- factory-exposure: usage-limit -->"
NEW_BODY = OLD_BODY + MARKER_LINE + "\n"
AUTHOR_TEXT = "AUTHOR-NOTE-91c2 the marker is in the body now"


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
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
        self.forge = FakeForge(issue={"body": NEW_BODY, "state": "closed"})

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage, job=JOB, body=OLD_BODY):
        """A job folder as the Ledger leaves it: record, lock, events and issue.md."""
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Fix the limit resume", "stage": stage,
                  "round": 2, "started_at": "2026-11-01T00:00:00Z",
                  "ended_at": "2026-11-02T00:00:00Z"}
        (folder / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")
        (folder / "job.lock").write_bytes(b"")
        (folder / "events.jsonl").write_bytes(
            b'{"time": "2026-11-01T00:00:00Z", "kind": "created", "job": "' + job.encode()
            + b'", "round": null, "issue": 12}\n')
        issue = dict(self.forge.issue_data, number=ISSUE, body=body)
        (folder / "issue.md").write_bytes(
            factory_jobs.snapshot(issue, [], OPERATOR).encode("utf-8"))
        return folder

    def state(self, job=JOB):
        """The job folder's file names and every file's bytes."""
        return sorted((p.name, p.read_bytes()) for p in (self.jobs / job).iterdir())

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped, local_path=self.local,
            hosts_dir=self.hosts, forge=self.forge, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def expected(self):
        """issue.md as snapshot() builds it from what the fake forge returns."""
        issue = dict(self.forge.issue_data, number=ISSUE)
        return factory_jobs.snapshot(issue, self.forge.comments, OPERATOR)

    def assert_refused(self, job, *phrases):
        before = self.state(job) if (self.jobs / job).is_dir() else None
        code, out, err = self.run_main("snapshot", job)
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_ledger: "), err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual(self.forge.writes, [])
        if before is not None:
            self.assertEqual(self.state(job), before)
        return err

    def assert_refreshed(self, folder):
        record_before = (folder / "job.json").read_bytes()
        events_before = (folder / "events.jsonl").read_bytes().splitlines()
        code, out, err = self.run_main("snapshot", JOB)
        self.assertEqual((code, out, err), (0, f"{JOB}: snapshot refreshed\n", ""))
        text = (folder / "issue.md").read_bytes().decode("utf-8")
        self.assertEqual(text, self.expected())
        self.assertIn(f"> {MARKER_LINE}", text.splitlines())
        self.assertEqual((folder / "job.json").read_bytes(), record_before)
        events = (folder / "events.jsonl").read_bytes().splitlines()
        self.assertEqual(events[:-1], events_before)
        self.assertEqual(len(events), len(events_before) + 1)
        event = json.loads(events[-1])
        self.assertEqual(sorted(event), ["job", "kind", "round", "time"])
        self.assertEqual((event["kind"], event["job"], event["round"]), ("snapshot", JOB, 2))
        self.assertEqual(self.forge.writes, [])
        self.assertEqual(sorted(self.forge.calls), ["issue", "issue_comments", "operator"])
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["events.jsonl", "issue.md", "job.json", "job.lock"])

    # ---- refreshed ---------------------------------------------------------

    def test_merged_job_gets_the_new_marker_and_health_reads_it(self):
        folder = self.make_job("merged")
        before = factory_health.merged_fixes(self.jobs)
        self.assertEqual([(f.job, f.exposure) for f in before], [(JOB, None)])
        self.assert_refreshed(folder)
        after = factory_health.merged_fixes(self.jobs)
        self.assertEqual([(f.job, f.exposure) for f in after], [(JOB, "usage-limit")])

    def test_rejected_job_is_refreshed_the_same_way(self):
        self.assert_refreshed(self.make_job("rejected"))

    def test_by_issue_number(self):
        self.make_job("merged")
        code, out, _ = self.run_main("snapshot", str(ISSUE))
        self.assertEqual((code, out), (0, f"{JOB}: snapshot refreshed\n"))

    def test_missing_snapshot_is_written(self):
        folder = self.make_job("merged")
        (folder / "issue.md").unlink()
        code, out, _ = self.run_main("snapshot", JOB)
        self.assertEqual((code, out), (0, f"{JOB}: snapshot refreshed\n"))
        self.assertEqual((folder / "issue.md").read_bytes().decode("utf-8"), self.expected())

    def test_only_the_authors_comment_is_kept(self):
        self.forge.comments = [comment(STRANGER, STRANGER_TEXT),
                               comment(AUTHOR, AUTHOR_TEXT, "2026-12-01T10:00:00Z")]
        folder = self.make_job("merged")
        code, out, _ = self.run_main("snapshot", JOB)
        self.assertEqual((code, out), (0, f"{JOB}: snapshot refreshed\n"))
        text = (folder / "issue.md").read_bytes().decode("utf-8")
        self.assertNotIn(STRANGER_TEXT, text)
        self.assertNotIn(STRANGER, text)
        self.assertIn(f"> {AUTHOR_TEXT}", text)
        self.assertEqual(text, self.expected())

    def test_failed_event_append_warns_and_succeeds(self):
        folder = self.make_job("merged")
        (folder / "events.jsonl").unlink()
        (folder / "events.jsonl").mkdir()
        code, out, err = self.run_main("snapshot", JOB)
        self.assertEqual((code, out), (0, f"{JOB}: snapshot refreshed\n"))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("events.jsonl", err)
        self.assertEqual((folder / "issue.md").read_bytes().decode("utf-8"), self.expected())

    # ---- unchanged ---------------------------------------------------------

    def test_unchanged_issue_writes_nothing(self):
        self.make_job("merged", body=NEW_BODY)
        before = self.state()
        code, out, err = self.run_main("snapshot", JOB)
        self.assertEqual((code, out, err), (0, f"{JOB}: snapshot unchanged\n", ""))
        self.assertEqual(self.state(), before)
        self.assertEqual(self.forge.writes, [])

    # ---- refused -----------------------------------------------------------

    def test_every_non_terminal_stage_is_refused(self):
        stages = [s for s in factory_jobs.STAGES if s not in factory_jobs.TERMINAL]
        self.assertIn("build", stages)
        self.assertIn("needs-human", stages)
        for n, stage in enumerate(stages, start=1):
            with self.subTest(stage=stage):
                job = f"{n:03d}-{stage}"
                self.make_job(stage, job=job)
                self.forge.calls = []
                err = self.assert_refused(job, stage, "merged or rejected")
                self.assertTrue(err.startswith(f"factory_ledger: {job}:"), err)
                self.assertEqual(self.forge.calls, [])

    def test_unknown_job_is_refused_with_exit_1(self):
        self.make_job("merged")
        before = self.state()
        self.assert_refused("999-nothing", "999-nothing")
        self.assert_refused("99", "99")
        self.assertEqual(self.forge.calls, [])
        self.assertEqual(self.state(), before)

    def test_forge_error_is_refused_and_writes_nothing(self):
        for n, name in enumerate(("issue", "operator", "issue_comments"), start=1):
            with self.subTest(call=name):
                job = f"{n:03d}-{name.replace('_', '-')}"
                self.make_job("merged", job=job)
                self.forge.fail = name
                self.assert_refused(job, f"{name} broke")

    def test_help(self):
        code, out, _ = self.run_main("snapshot", "--help")
        self.assertEqual(code, 0)
        self.assertIn("snapshot", out)
        self.assertIn("merged or rejected", out)


class DocsTest(unittest.TestCase):
    def test_agents_md_names_the_command(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        lines = [line for line in agents.splitlines()
                 if "factory_ledger.py snapshot <job>" in line]
        self.assertEqual(len(lines), 1)
        self.assertIn("snapshot unchanged", lines[0])


if __name__ == "__main__":
    unittest.main()
