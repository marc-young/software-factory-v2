"""Tests for the Job Ledger's per-job event log (spec 002 FR-016).

Every test builds its job folders, configuration and hosts folder in a
temporary directory; moves that need a workspace or a main checkout get
temporary git repositories, and the forge is a fake client. Nothing touches
the product's jobs folder, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_jobs
import factory_ledger
import factory_moves
from tests.repo_template import no_maintenance

HOST = "fake-host"
CONFIG = {
    "concurrency": 2,
    "max_rounds": 3,
    "base_branch": "main",
    "labels": {"queue": "factory", "needs_info": "factory:needs-info",
               "needs_human": "factory:needs-human"},
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
}
JOB = "004-dark-mode"
ISSUE = 12
PR = 42
TIME = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$"
SPEC = "# Dark mode\n\n## Summary\n- spec text\n"
BLOCKED_REPORT = ("STATUS: BLOCKED (round 2)\n\n# Build: dark mode\n\n## Summary\n- x\n\n"
                  "## Blocked\nThe spec asks for a protected file.\nIt is factory/checks.sh.\n\n"
                  "## Log\nx\n")
NO_SPACE = OSError(28, "No space left on device")


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout.decode().strip()


def configure(repo):
    for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    no_maintenance(repo)


class FakeForge:
    """Stands in for the forge client; records every write as (name, number)."""

    def __init__(self, merged=False, issue=None):
        self.merged = merged
        self.writes = []
        self.issue_data = dict(number=ISSUE, title="Add a dark mode toggle", state="open",
                               author="dana", url="https://forge.example/i/12",
                               labels=["factory"], body="Please.", is_pull_request=False)
        self.issue_data.update(issue or {})

    def comment(self, cwd, number, body):
        self.writes.append(("comment", number))

    def add_label(self, cwd, number, label):
        self.writes.append(("add_label", number))

    def remove_label(self, cwd, number, label):
        self.writes.append(("remove_label", number))

    def mark_ready(self, cwd, number):
        self.writes.append(("mark_ready", number))

    def close_pr(self, cwd, number):
        self.writes.append(("close_pr", number))

    def delete_branch(self, cwd, branch):
        self.writes.append(("delete_branch", branch))

    def pr_merged(self, cwd, number):
        return self.merged

    def operator(self, cwd):
        return "factory-bot"

    def issue(self, cwd, number):
        return dict(self.issue_data, number=number)

    def issue_comments(self, cwd, number):
        return []

    def open_issues(self, cwd, label):
        return []


class EventsTest(unittest.TestCase):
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
        self.forge = FakeForge()

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage, files=None, **fields):
        folder = self.jobs / JOB
        folder.mkdir(parents=True)
        record = {"id": JOB, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "round": 1, "round_limit": 3}
        record.update(fields)
        (folder / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")
        for name, text in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        return folder

    def make_workspace(self):
        """A git repo with one commit; return (path, HEAD)."""
        work = self.dir / "work"
        git(self.dir, "init", "-q", "-b", "main", str(work))
        configure(work)
        (work / "README.md").write_bytes(b"base\n")
        git(work, "add", ".")
        git(work, "commit", "-q", "-m", "Base")
        return work, git(work, "rev-parse", "HEAD")

    def gate_job(self, verdict, round_=1):
        work, head = self.make_workspace()
        return self.make_job("gate", round=round_, workspace=str(work),
                             files={f"round-{round_}/checks.md":
                                    f"GATE: {verdict}\nCOMMIT: {head}\n\nlog\n"})

    def run_main(self, *argv, data=b""):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, forge=self.forge, out=out, err=err,
            inp=io.BytesIO(data),
        )
        return code, out.getvalue(), err.getvalue()

    def events(self):
        events, warnings = factory_jobs.read_events(self.jobs / JOB)
        self.assertEqual(warnings, [])
        return events

    def log_bytes(self):
        return (self.jobs / JOB / factory_jobs.EVENTS).read_bytes()

    def other_files(self):
        """Every file in the job folder but the event log and the lock, with its bytes."""
        folder = self.jobs / JOB
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
                if p.is_file() and p.name not in (factory_jobs.EVENTS, factory_jobs.LOCK)}

    def assert_moved(self, *argv, data=b""):
        code, out, err = self.run_main(*argv, data=data)
        self.assertEqual(code, 0, err)
        return out, err

    # ---- 1: a plain move appends one event ---------------------------------

    def test_a_plain_move_appends_one_event(self):
        self.make_job("intake", round=0, files={"intake.md": "DECISION: NEEDS-INFO\n"})
        self.assert_moved("move", JOB, "needs-info")
        data = self.log_bytes()
        self.assertTrue(data.endswith(b"\n"))
        self.assertNotIn(b"\r", data)
        lines = data.decode("utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        event = json.loads(lines[0])
        self.assertRegex(event.pop("time"), TIME)
        self.assertEqual(event, {"kind": "move", "job": JOB, "round": None, "from": "intake",
                                 "to": "needs-info", "cause": "move", "reason": None})

    # ---- 2: rounds and gate verdicts ---------------------------------------

    def test_spec_to_build_carries_round_one(self):
        self.make_job("spec", round=0, files={"spec.md": SPEC})
        self.assert_moved("move", JOB, "build")
        [event] = self.events()
        self.assertEqual((event["from"], event["to"], event["round"]), ("spec", "build", 1))
        self.assertNotIn("gate", event)

    def test_gate_failure_to_build_carries_the_verdict_and_the_new_round(self):
        self.gate_job("FAIL")
        self.assert_moved("move", JOB, "build")
        [event] = self.events()
        self.assertEqual((event["from"], event["to"], event["gate"], event["round"]),
                         ("gate", "build", "FAIL", 2))

    def test_gate_pass_to_review_carries_pass(self):
        self.gate_job("PASS")
        self.assert_moved("move", JOB, "review")
        [event] = self.events()
        self.assertEqual((event["to"], event["gate"], event["round"]), ("review", "PASS", 1))

    # ---- 3: an escalation carries the reason the Ledger wrote --------------

    def test_blocked_build_logs_the_written_reason(self):
        folder = self.make_job("build", round=2, files={"build.md": BLOCKED_REPORT})
        self.assert_moved("move", JOB, "needs-human")
        decision = (folder / "decision.md").read_text(encoding="utf-8")
        why = decision.split("## Why\n", 1)[1].rstrip("\n")
        [event] = self.events()
        self.assertEqual((event["to"], event["round"]), ("needs-human", 2))
        self.assertEqual(event["reason"], why)

    # ---- 4: a move to merged carries the PR and its cause -------------------

    def test_merge_logs_cause_merge_and_the_pr(self):
        work, _ = self.make_workspace()
        self.make_job("approve", pr=PR, workspace=str(work))
        self.forge.merged = True
        out, _ = self.assert_moved("merge", JOB)
        self.assertEqual(out, f"{JOB}: merged PR #{PR}\n")
        [event] = self.events()
        self.assertEqual((event["from"], event["to"], event["cause"], event["pr"]),
                         ("approve", "merged", "merge", PR))

    def test_queue_logs_cause_queue(self):
        self.make_job("review", pr=PR)
        self.forge.merged = True
        factory_moves.queue(self.jobs, CONFIG, self.forge, io.StringIO(), self.dir)
        self.assertEqual(json.loads((self.jobs / JOB / "job.json").read_bytes())["stage"],
                         "merged")
        [event] = self.events()
        self.assertEqual((event["to"], event["cause"], event["pr"]), ("merged", "queue", PR))

    # ---- 5: feedback and reject log their cause -----------------------------

    def test_feedback_logs_cause_feedback(self):
        folder = self.make_job("needs-human", files={"decision.md": "ESCALATE\n\n## Why\nx\n"})
        past = time.time() - 60
        os.utime(folder / "decision.md", (past, past))
        self.assert_moved("feedback", JOB, data=b"Use the blue theme.\n")
        [event] = self.events()
        self.assertEqual((event["from"], event["to"], event["cause"], event["round"]),
                         ("needs-human", "build", "feedback", 2))

    def test_reject_logs_cause_reject(self):
        self.make_job("needs-info")
        self.assert_moved("reject", JOB, data=b"Out of scope.\n")
        [event] = self.events()
        self.assertEqual((event["from"], event["to"], event["cause"]),
                         ("needs-info", "rejected", "reject"))
        self.assertNotIn("reason", event)

    # ---- 6: a refusal appends one event and changes nothing else ------------

    def test_a_refused_move_appends_one_refused_event(self):
        self.make_job("intake", round=0, files={"intake.md": "DECISION: ACCEPT\n"})
        before = self.other_files()
        code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(self.other_files(), before)
        [event] = self.events()
        self.assertRegex(event.pop("time"), TIME)
        self.assertEqual(event, {"kind": "refused", "job": JOB, "round": None,
                                 "operation": "move", "from": "intake", "to": "build",
                                 "reason": err.rstrip("\n")})

    def test_a_refused_feedback_appends_operation_feedback(self):
        self.make_job("build")
        before = self.other_files()
        code, _, err = self.run_main("feedback", JOB, data=b"Use the blue theme.\n")
        self.assertEqual(code, 1, err)
        self.assertEqual(self.other_files(), before)
        self.assertFalse((self.jobs / JOB / "feedback-1.md").exists())
        [event] = self.events()
        self.assertEqual((event["kind"], event["operation"], event["from"], event["to"]),
                         ("refused", "feedback", "build", "build"))
        self.assertEqual(event["reason"], err.rstrip("\n"))

    def test_a_refused_merge_appends_one_refused_event(self):
        self.make_job("review", pr=PR)
        before = self.other_files()
        code, _, err = self.run_main("merge", JOB)
        self.assertEqual(code, 1, err)
        self.assertEqual(self.other_files(), before)
        [event] = self.events()
        self.assertEqual((event["kind"], event["operation"], event["from"], event["to"]),
                         ("refused", "merge", "review", None))
        self.assertEqual(event["reason"], err.rstrip("\n"))

    def test_a_refused_move_through_merge_is_logged_once(self):
        work, _ = self.make_workspace()
        self.make_job("approve", pr=PR, workspace=str(work),
                      files={"decision.md": "ESCALATE\n"})
        code, _, err = self.run_main("merge", JOB)
        self.assertEqual(code, 1, err)
        [event] = self.events()
        self.assertEqual((event["operation"], event["from"], event["to"]),
                         ("merge", "approve", "merging"))

    def test_review_and_unknown_jobs_append_nothing(self):
        self.make_job("build")
        code, _, _ = self.run_main("review", JOB, "code", data=b"VERDICT: PASS\n")
        self.assertEqual(code, 1)
        code, _, _ = self.run_main("move", "999-none", "build")
        self.assertEqual(code, 2)
        self.assertFalse((self.jobs / JOB / factory_jobs.EVENTS).exists())

    # ---- 7: append-only and robust ------------------------------------------

    def test_two_moves_keep_the_first_line(self):
        self.make_job("spec", round=0, files={"spec.md": SPEC,
                                              "build.md": BLOCKED_REPORT.replace("2)", "1)")})
        self.assert_moved("move", JOB, "build")
        first = self.log_bytes()
        self.assert_moved("move", JOB, "needs-human")
        data = self.log_bytes()
        self.assertTrue(data.startswith(first))
        self.assertEqual(len(data.splitlines()), 2)

    def test_a_broken_last_line_is_kept_and_skipped(self):
        folder = self.make_job("intake", round=0, files={"intake.md": "DECISION: NEEDS-INFO\n"})
        (folder / factory_jobs.EVENTS).write_bytes(b'{"broken')
        self.assert_moved("move", JOB, "needs-info")
        data = self.log_bytes()
        self.assertTrue(data.startswith(b'{"broken\n'))
        self.assertEqual(json.loads(data.splitlines()[1])["to"], "needs-info")
        events, warnings = factory_jobs.read_events(folder)
        self.assertEqual([e["to"] for e in events], ["needs-info"])
        self.assertEqual(len(warnings), 1)
        self.assertIn(factory_jobs.EVENTS, warnings[0])
        self.assertIn("line 1", warnings[0])

    def test_read_events_skips_bad_lines_and_empty_lines(self):
        folder = self.make_job("intake")
        (folder / factory_jobs.EVENTS).write_bytes(
            b'{"kind": "a"}\n\n[1, 2]\n\xff\xfe\n{"kind": "b"}\n')
        events, warnings = factory_jobs.read_events(folder)
        self.assertEqual(events, [{"kind": "a"}, {"kind": "b"}])
        self.assertEqual(len(warnings), 2)
        self.assertIn("line 3", warnings[0])
        self.assertIn("line 4", warnings[1])

    def test_read_events_without_a_log(self):
        folder = self.make_job("intake")
        self.assertEqual(factory_jobs.read_events(folder), ([], []))

    # ---- 8: a failed append warns and never fails the move -------------------

    def test_a_failed_append_warns_and_keeps_the_move(self):
        self.make_job("intake", round=0, files={"intake.md": "DECISION: NEEDS-INFO\n"})
        with mock.patch.object(factory_moves, "append_event", side_effect=NO_SPACE):
            code, out, err = self.run_main("move", JOB, "needs-info")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, f"{JOB}: needs-info (round 0)\n")
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(factory_jobs.EVENTS, err)
        record = json.loads((self.jobs / JOB / "job.json").read_bytes())
        self.assertEqual(record["stage"], "needs-info")
        self.assertEqual(self.forge.writes, [("comment", ISSUE), ("add_label", ISSUE)])

    def test_a_failed_append_on_a_refusal_adds_nothing(self):
        self.make_job("intake", round=0)
        code, out, plain = self.run_main("move", JOB, "build")
        (self.jobs / JOB / factory_jobs.EVENTS).unlink()
        with mock.patch.object(factory_jobs, "append_event", side_effect=NO_SPACE):
            code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, out, err), (1, "", plain))
        self.assertEqual(len(err.splitlines()), 1)

    # ---- 9: a job without a log still works ---------------------------------

    def test_a_job_without_a_log_syncs_summarizes_and_moves(self):
        self.make_job("spec", round=0, files={"spec.md": SPEC})
        log = self.jobs / JOB / factory_jobs.EVENTS
        code, _, err = self.run_main("sync", JOB)
        self.assertEqual((code, err), (0, ""))
        code, _, err = self.run_main("summary")
        self.assertEqual((code, err), (0, ""))
        self.assertFalse(log.exists())
        self.assert_moved("move", JOB, "build")
        self.assertEqual(len(log.read_bytes().splitlines()), 1)


class CreateEventsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8"
        )
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        origin = self.dir / "origin.git"
        seed = self.dir / "seed"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(origin))
        no_maintenance(origin)
        git(self.dir, "init", "-q", "-b", "main", str(seed))
        configure(seed)
        (seed / "README.md").write_bytes(b"base\n")
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "Base")
        git(seed, "remote", "add", "origin", str(origin))
        git(seed, "push", "-q", "origin", "main")
        main = self.dir / "main"
        git(self.dir, "clone", "-q", str(origin), str(main))
        configure(main)
        self.jobs = main / "factory" / "jobs"
        self.jobs.mkdir(parents=True)

    def create(self, forge):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            ["create", str(ISSUE)], jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.dir / "config.local.json", hosts_dir=self.hosts, forge=forge,
            out=out, err=err,
        )
        return code, err.getvalue()

    def test_create_logs_created(self):
        code, err = self.create(FakeForge())
        self.assertEqual((code, err), (0, ""))
        [folder] = list(self.jobs.iterdir())
        lines = (folder / factory_jobs.EVENTS).read_bytes().splitlines()
        self.assertEqual(len(lines), 1)
        event = json.loads(lines[0])
        self.assertRegex(event.pop("time"), TIME)
        self.assertEqual(event, {"kind": "created", "job": folder.name, "round": None,
                                 "issue": ISSUE})

    def test_a_refused_create_leaves_no_job_folder(self):
        code, err = self.create(FakeForge(issue={"state": "closed"}))
        self.assertEqual(code, 1, err)
        self.assertEqual(list(self.jobs.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
