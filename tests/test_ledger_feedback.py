"""Tests for the Ledger's feedback and reject commands (spec 003 User Story 4).

Every test builds its job folders, configuration and hosts folder in a
temporary directory, and the forge is a fake client. The cleanup test uses a
temporary git repository with a registered worktree. Nothing touches the
product's jobs folder, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_forge
import factory_jobs
import factory_ledger
from tests import test_ledger
from tests.test_ledger import CONFIG, HOST, ISSUE, JOB, git

OPERATOR = "factory-bot"
BRANCH = f"factory/{JOB}"
FEEDBACK = "Split the PR in two.\nKeep the tests.\n"
REASON = "Out of scope for this project.\n"
HOSTILE = "$(rm -rf /) `id` 'single' \"double\"; echo pwned\n-flag --other\n"


class FakeForge(test_ledger.FakeForge):
    """The Ledger tests' fake forge, plus the operator, close_pr and delete_branch.

    A write named in fail raises ForgeError; so does operator when "operator" is.
    """

    def __init__(self, fail=()):
        super().__init__(fail=fail)

    def operator(self, cwd):
        self.calls.append(("operator",))
        if "operator" in self.fail:
            raise factory_forge.ForgeError("gh api user failed: HTTP 401")
        return OPERATOR

    def close_pr(self, cwd, number):
        self._write("close_pr", number)

    def delete_branch(self, cwd, branch):
        self._write("delete_branch", None, branch)


class FeedbackRejectTest(unittest.TestCase):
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

    def make_job(self, stage, job=JOB, **fields):
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "round": 3, "round_limit": 3, "ended_at": "2026-01-01T00:00:00Z"}
        record.update(fields)
        (folder / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")
        return folder

    def escalated_job(self, job=JOB, decision=True, **fields):
        """A needs-human job in round 3 of 3 with decision.md and feedback-1.md."""
        folder = self.make_job("needs-human", job=job, **fields)
        moment = time.time() - 1000
        if decision:
            (folder / "decision.md").write_bytes(b"ESCALATE\n\n## Why\nx\n")
            os.utime(folder / "decision.md", (moment - 10, moment - 10))
        (folder / "feedback-1.md").write_bytes(b"BY: someone\n\nearlier\n")
        os.utime(folder / "feedback-1.md", (moment, moment))
        return folder

    def record_bytes(self, job=JOB):
        return (self.jobs / job / "job.json").read_bytes()

    def record(self, job=JOB):
        return json.loads(self.record_bytes(job))

    def files(self, job=JOB):
        """The job folder's files, without the lock file and the event log."""
        return sorted(p.name for p in (self.jobs / job).iterdir()
                      if p.name not in (factory_jobs.LOCK, factory_jobs.EVENTS))

    def run_main(self, *argv, data=b""):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped, local_path=self.local,
            hosts_dir=self.hosts, forge=self.forge, out=out, err=err, inp=io.BytesIO(data),
        )
        return code, out.getvalue(), err.getvalue()

    def assert_refused(self, argv, data, *phrases, job=JOB):
        before, files = self.record_bytes(job), self.files(job)
        code, out, err = self.run_main(*argv, data=data)
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith(f"factory_ledger: {job}:"), err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual(self.record_bytes(job), before)
        self.assertEqual(self.files(job), files)
        self.assertEqual(self.forge.writes, [])
        return err

    # ---- US4.1: feedback -------------------------------------------------

    def test_us4_1_feedback_is_saved_and_the_job_goes_back_to_build(self):
        folder = self.escalated_job()
        code, out, err = self.run_main("feedback", JOB, data=FEEDBACK.encode())
        self.assertEqual((code, out, err), (0, f"{JOB}: feedback-2.md, round 4\n", ""))
        self.assertEqual((folder / "feedback-2.md").read_bytes(),
                         f"BY: {OPERATOR}\n\n{FEEDBACK}".encode())
        record = self.record()
        self.assertEqual(record["stage"], "build")
        self.assertEqual(record["round"], 4)
        self.assertEqual(record["round_limit"], 3 + CONFIG["max_rounds"])
        self.assertEqual(record["next"]["cause"], "feedback-2")
        self.assertIsNone(record["ended_at"])
        self.assertTrue((folder / "round-4").is_dir())
        self.assertEqual(self.forge.writes, [("remove_label", ISSUE, "factory:needs-human")])

    def test_us4_1_the_first_feedback_is_feedback_1(self):
        folder = self.escalated_job()
        (folder / "feedback-1.md").unlink()
        code, out, err = self.run_main("feedback", str(ISSUE), data=FEEDBACK.encode())
        self.assertEqual((code, out, err), (0, f"{JOB}: feedback-1.md, round 4\n", ""))
        self.assertEqual(self.record()["next"]["cause"], "feedback-1")

    def test_us4_1_feedback_text_is_data(self):
        folder = self.escalated_job()
        code, out, _ = self.run_main("feedback", JOB, data=HOSTILE.encode())
        self.assertEqual((code, out), (0, f"{JOB}: feedback-2.md, round 4\n"))
        self.assertEqual((folder / "feedback-2.md").read_bytes(),
                         f"BY: {OPERATOR}\n\n{HOSTILE}".encode())
        seen = repr(self.forge.calls) + repr(self.forge.writes)
        for piece in ("rm -rf", "`id`", "pwned", "-flag"):
            self.assertNotIn(piece, seen)

    def test_us4_1_crlf_becomes_lf(self):
        folder = self.escalated_job()
        self.assertEqual(self.run_main("feedback", JOB, data=b"one\r\ntwo\rthree\r\n")[0], 0)
        self.assertEqual((folder / "feedback-2.md").read_bytes(),
                         f"BY: {OPERATOR}\n\none\ntwo\nthree\n".encode())

    # ---- US4.2: refused feedback ---------------------------------------------

    def test_us4_2_feedback_outside_needs_human_is_refused(self):
        for n, stage in enumerate(("intake", "needs-info", "build", "gate", "review",
                                   "merged", "rejected"), start=1):
            with self.subTest(stage=stage):
                job = f"00{n}-{stage}"
                self.make_job(stage, job=job)
                self.assert_refused(["feedback", job], FEEDBACK.encode(), stage, "needs-human",
                                    job=job)

    def test_us4_2_empty_or_non_utf8_feedback_is_refused(self):
        for n, (data, phrase) in enumerate(((b"", "empty"), (b" \r\n\t\n", "empty"),
                                            (b"caf\xe9\n", "not UTF-8")), start=1):
            with self.subTest(data=data):
                job = f"00{n}-needs-human"
                self.escalated_job(job=job)
                self.assert_refused(["feedback", job], data, phrase, job=job)

    def test_feedback_refused_by_the_move_leaves_no_file(self):
        self.escalated_job(decision=False)
        self.assert_refused(["feedback", JOB], FEEDBACK.encode(), "decision.md")
        self.assertFalse((self.jobs / JOB / "round-4").exists())

    def test_feedback_with_a_bad_label_leaves_no_file(self):
        labels = dict(CONFIG["labels"], needs_human="two words")
        self.shipped.write_text(json.dumps(dict(CONFIG, labels=labels)), encoding="utf-8")
        self.escalated_job()
        self.assert_refused(["feedback", JOB], FEEDBACK.encode(), "labels.needs_human")

    def test_feedback_forge_failure_keeps_the_move(self):
        self.forge = FakeForge(fail={"remove_label"})
        self.escalated_job()
        code, out, err = self.run_main("feedback", JOB, data=FEEDBACK.encode())
        self.assertEqual((code, out), (0, f"{JOB}: feedback-2.md, round 4\n"))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("couldn't remove the label factory:needs-human", err)
        self.assertTrue(err.rstrip("\n").endswith("do it by hand"), err)
        self.assertEqual(self.record()["stage"], "build")

    # ---- US4.1: the old decision is kept as decision-<k>.md --------------------

    def test_feedback_keeps_the_decision_as_decision_k(self):
        folder = self.escalated_job()
        old = (folder / "decision.md").read_bytes()
        code, out, err = self.run_main("feedback", JOB, data=FEEDBACK.encode())
        self.assertEqual((code, out, err), (0, f"{JOB}: feedback-2.md, round 4\n", ""))
        self.assertFalse((folder / "decision.md").exists())
        self.assertEqual((folder / "decision-2.md").read_bytes(), old)
        self.assertEqual([name for name in self.files() if name.startswith("decision")],
                         ["decision-2.md"])

    def test_plain_move_to_build_keeps_the_decision_as_decision_k(self):
        folder = self.escalated_job()
        old = (folder / "decision.md").read_bytes()
        (folder / "feedback-2.md").write_bytes(b"BY: someone\n\nnewer\n")
        code, _, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.record()["stage"], "build")
        self.assertFalse((folder / "decision.md").exists())
        self.assertEqual((folder / "decision-2.md").read_bytes(), old)
        self.assertFalse((folder / "decision-1.md").exists())

    def test_refused_feedback_leaves_the_decision_alone(self):
        folder = self.escalated_job()
        future = time.time() + 1000
        os.utime(folder / "decision.md", (future, future))
        old = (folder / "decision.md").read_bytes()
        self.assert_refused(["feedback", JOB], FEEDBACK.encode(), "not newer than decision.md")
        self.assertEqual((folder / "decision.md").read_bytes(), old)
        self.assertEqual([name for name in self.files()
                          if factory_jobs.DECISION_FILE.match(name)], [])

    def test_failed_decision_rename_keeps_the_move(self):
        folder = self.escalated_job()
        (folder / "decision-2.md").mkdir()
        code, out, err = self.run_main("feedback", JOB, data=FEEDBACK.encode())
        self.assertEqual((code, out), (0, f"{JOB}: feedback-2.md, round 4\n"))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("couldn't rename decision.md to decision-2.md", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.record()["stage"], "build")
        self.assertTrue((folder / "decision.md").is_file())

    # ---- US4.3: reject -----------------------------------------------------

    def assert_rejected(self, stage, waiting_label, pr=None):
        folder = self.make_job(stage, pr=pr) if pr else self.make_job(stage)
        code, out, err = self.run_main("reject", JOB, data=REASON.encode())
        self.assertEqual((code, out, err), (0, f"{JOB}: rejected (round 3)\n", ""))
        self.assertEqual((folder / "rejection.md").read_bytes(),
                         f"REJECTED\nBY: {OPERATOR}\nFROM: {stage}\n\n{REASON}".encode())
        expected = [
            ("comment", ISSUE, f"{factory_forge.MARKER}\n### Factory: rejected\n\n{REASON}"),
            ("remove_label", ISSUE, "factory"),
            ("remove_label", ISSUE, waiting_label),
        ]
        if pr:
            expected += [("close_pr", pr, None), ("delete_branch", None, BRANCH)]
        self.assertEqual(self.forge.writes, expected)
        self.assertTrue(self.forge.writes[0][2].startswith(f"{factory_forge.MARKER}\n"))
        record = self.record()
        self.assertEqual(record["stage"], "rejected")
        self.assertRegex(record["ended_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotEqual(record["ended_at"], "2026-01-01T00:00:00Z")

    def test_us4_3_reject_from_needs_info_without_a_pr(self):
        self.assert_rejected("needs-info", "factory:needs-info")

    def test_us4_3_reject_from_needs_human_with_a_pr(self):
        self.assert_rejected("needs-human", "factory:needs-human", pr=42)

    def test_us4_3_reject_reason_is_data(self):
        folder = self.make_job("needs-info")
        code, out, _ = self.run_main("reject", JOB, data=HOSTILE.encode())
        self.assertEqual((code, out), (0, f"{JOB}: rejected (round 3)\n"))
        self.assertTrue((folder / "rejection.md").read_bytes().endswith(
            f"\n\n{HOSTILE}".encode()))
        self.assertEqual(self.forge.writes[0][2],
                         f"{factory_forge.MARKER}\n### Factory: rejected\n\n{HOSTILE}")
        args = repr(self.forge.calls) + repr(self.forge.writes[1:])
        self.assertNotIn("pwned", args)

    def test_us4_3_reject_cleans_up_the_workspace(self):
        main = self.dir / "main"
        main.mkdir()
        git(main, "init", "-q", "-b", "main")
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("commit.gpgsign", "false")):
            git(main, "config", key, value)
        (main / "README.md").write_bytes(b"base\n")
        git(main, "add", "README.md")
        git(main, "commit", "-q", "-m", "Base")
        workspace = main / ".worktrees" / JOB
        git(main, "worktree", "add", "-q", "-b", BRANCH, workspace.as_posix())
        self.jobs = main / "factory" / "jobs"
        self.make_job("needs-human", pr=42, workspace=workspace.as_posix())
        code, out, err = self.run_main("reject", JOB, data=REASON.encode())
        self.assertEqual((code, out, err), (0, f"{JOB}: rejected (round 3)\n", ""))
        self.assertFalse(workspace.exists())
        self.assertNotIn(BRANCH, git(main, "branch", "--list", BRANCH))
        self.assertNotIn(JOB, git(main, "worktree", "list", "--porcelain"))

    # ---- US4.4: refused reject -----------------------------------------------

    def test_us4_4_reject_in_a_running_or_terminal_stage_is_refused(self):
        stages = factory_jobs.RUNNING + ("merged", "rejected")
        for n, stage in enumerate(stages, start=1):
            with self.subTest(stage=stage):
                job = f"{n:03d}-{stage}"
                self.make_job(stage, job=job, pr=42)
                self.assert_refused(["reject", job], REASON.encode(), stage, job=job)
                self.assertFalse((self.jobs / job / "rejection.md").exists())

    def test_us4_4_empty_or_non_utf8_reason_is_refused(self):
        for n, (data, phrase) in enumerate(((b"", "empty"), (b"\n \n", "empty"),
                                            (b"\xff\xfe", "not UTF-8")), start=1):
            with self.subTest(data=data):
                job = f"00{n}-needs-human"
                self.make_job("needs-human", job=job)
                self.assert_refused(["reject", job], data, phrase, job=job)

    def test_reject_with_a_bad_label_keeps_the_old_rejection_file(self):
        labels = dict(CONFIG["labels"])
        del labels["queue"]
        self.shipped.write_text(json.dumps(dict(CONFIG, labels=labels)), encoding="utf-8")
        folder = self.make_job("needs-info")
        (folder / "rejection.md").write_bytes(b"REJECTED\nBY: x\n\nold\n")
        self.assert_refused(["reject", JOB], REASON.encode(), "labels.queue")
        self.assertEqual((folder / "rejection.md").read_bytes(), b"REJECTED\nBY: x\n\nold\n")

    def test_reject_without_an_issue_number_is_refused(self):
        self.make_job("needs-info", issue=None)
        self.assert_refused(["reject", JOB], REASON.encode(), "issue number")

    # ---- forge failures (ADR 0021) ---------------------------------------------

    def test_reject_forge_failures_keep_the_move(self):
        for failing in ("close_pr", "comment"):
            with self.subTest(failing=failing):
                job = f"00{1 if failing == 'close_pr' else 2}-reject"
                self.forge = FakeForge(fail={failing})
                self.make_job("needs-human", job=job, pr=42)
                code, out, err = self.run_main("reject", job, data=REASON.encode())
                self.assertEqual((code, out), (0, f"{job}: rejected (round 3)\n"))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("couldn't", err)
                self.assertTrue(err.rstrip("\n").endswith("do it by hand"), err)
                self.assertNotIn("Traceback", err)
                self.assertEqual([w[0] for w in self.forge.writes],
                                 ["comment", "remove_label", "remove_label", "close_pr",
                                  "delete_branch"])
                self.assertEqual(self.record(job)["stage"], "rejected")

    def test_operator_failure_refuses_before_any_write(self):
        self.forge = FakeForge(fail={"operator"})
        self.escalated_job(job="001-feedback")
        self.assert_refused(["feedback", "001-feedback"], FEEDBACK.encode(), "HTTP 401",
                            job="001-feedback")
        self.make_job("needs-human", job="002-reject", pr=42)
        self.assert_refused(["reject", "002-reject"], REASON.encode(), "HTTP 401",
                            job="002-reject")

    def test_unknown_job_is_a_usage_error(self):
        for command in ("feedback", "reject"):
            with self.subTest(command=command):
                code, out, err = self.run_main(command, "999-nothing", data=REASON.encode())
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(self.forge.writes, [])

    # ---- 002 FR-004: the plain move to rejected ------------------------------

    def test_plain_move_to_rejected_needs_a_rejection_file(self):
        cases = (
            ("001-none", None, "rejection.md"),
            ("002-wrong", b"Rejected\nBY: x\n\nreason\n", "REJECTED"),
        )
        for job, text, phrase in cases:
            with self.subTest(job=job):
                folder = self.make_job("needs-human", job=job)
                if text is not None:
                    (folder / "rejection.md").write_bytes(text)
                self.assert_refused(["move", job, "rejected"], b"", phrase, job=job)

    def test_plain_move_to_rejected_with_a_valid_file(self):
        folder = self.make_job("needs-human", pr=42)
        text = f"REJECTED\nBY: {OPERATOR}\nFROM: needs-human\n\n{REASON}"
        (folder / "rejection.md").write_bytes(text.encode())
        code, out, err = self.run_main("move", JOB, "rejected")
        self.assertEqual((code, out, err), (0, f"{JOB}: rejected (round 3)\n", ""))
        self.assertEqual(self.forge.writes, [
            ("comment", ISSUE, f"{factory_forge.MARKER}\n### Factory: rejected\n\n{REASON}"),
            ("remove_label", ISSUE, "factory"),
            ("remove_label", ISSUE, "factory:needs-human"),
            ("close_pr", 42, None),
            ("delete_branch", None, BRANCH),
        ])
        self.assertEqual(self.forge.calls, [])


class ForgeClientTest(unittest.TestCase):
    def runner(self, replies):
        calls = []

        def run(args, cwd, stdin=None):
            calls.append((args, cwd, stdin))
            return replies.pop(0)

        return run, calls

    def test_close_pr(self):
        run, calls = self.runner([(0, "", "")])
        factory_forge.Forge(run).close_pr("/work", 42)
        self.assertEqual(calls, [(["gh", "pr", "close", "42"], "/work", None)])

    def test_delete_branch_deletes_only_the_remote_ref(self):
        run, calls = self.runner([(0, "", "")])
        factory_forge.Forge(run).delete_branch("/work", BRANCH)
        self.assertEqual(calls, [(
            ["gh", "api", f"repos/{{owner}}/{{repo}}/git/refs/heads/{BRANCH}",
             "--method", "DELETE"], "/work", None,
        )])

    def test_failures_are_one_line(self):
        failure = (1, "", "error:\nHTTP 422\nReference does not exist\n")
        for method, args in (("close_pr", ("/work", 42)), ("delete_branch", ("/work", BRANCH))):
            with self.subTest(method=method):
                run, _ = self.runner([failure])
                with self.assertRaises(factory_forge.ForgeError) as caught:
                    getattr(factory_forge.Forge(run), method)(*args)
                self.assertEqual(len(str(caught.exception).splitlines()), 1)
                self.assertIn("HTTP 422", str(caught.exception))


class DocsTest(unittest.TestCase):
    def test_agents_md_lists_both_commands(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for command in ("feedback", "reject"):
            lines = [line for line in agents.splitlines()
                     if f"factory_ledger.py {command} <job>" in line]
            self.assertEqual(len(lines), 1, command)
            self.assertIn("standard input", lines[0])

    def test_adr_0023_records_the_choices(self):
        path = ROOT / "docs" / "decisions" / "0023-ledger-feedback-and-reject.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("feedback-<k>.md", "rejection.md", "REJECTED", "BY:", "FROM:",
                       "standard input", "empty", "### Factory: rejected", "gh pr close",
                       "git/refs/heads"):
            self.assertIn(phrase, text)

    def test_docstrings_name_the_commands_and_operations(self):
        for usage in ("factory_ledger.py feedback <job>", "factory_ledger.py reject <job>"):
            self.assertIn(usage, factory_ledger.__doc__)
        for phrase in ("close", "delete"):
            self.assertIn(phrase, factory_forge.__doc__)


if __name__ == "__main__":
    unittest.main()
