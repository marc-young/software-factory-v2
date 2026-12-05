"""Tests for the Ledger's answer and request commands (spec 016 User Story 3).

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

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_forge
import factory_ledger
from tests import test_ledger
from tests.test_ledger import CONFIG, HOST, ISSUE, JOB

OPERATOR = "factory-bot"
AUTHOR = "dana"
ANSWER = "Use the system theme.\n$(rm -rf /) `id` --flag\n"
TITLE = "Add a dark theme"
BODY = "I'd like a dark theme.\n\n$(rm -rf /) `id` 'q' \"d\"; echo pwned\n-flag --other\n"
NEW_ISSUE = 77


class FakeForge(test_ledger.FakeForge):
    """The Ledger tests' fake forge, plus reply and create_issue.

    A write named in fail raises ForgeError.
    """

    def reply(self, cwd, number, body):
        self._write("reply", number, body)

    def create_issue(self, cwd, title, body):
        self._write("create_issue", title, body)
        return {"number": NEW_ISSUE, "url": f"https://forge.example/issues/{NEW_ISSUE}"}


class AnswerRequestTest(unittest.TestCase):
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

    def make_job(self, stage, job=JOB):
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "round": 0, "ended_at": "2026-01-01T00:00:00Z"}
        (folder / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                         encoding="utf-8", newline="\n")
        (folder / "intake.md").write_bytes(b"NEEDS-INFO\n\n## Questions\n- Which theme?\n")
        return folder

    def state(self, job=JOB):
        """The job folder's file names and every file's bytes."""
        folder = self.jobs / job
        return sorted((p.name, p.read_bytes()) for p in folder.iterdir())

    def run_main(self, *argv, data=b""):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped, local_path=self.local,
            hosts_dir=self.hosts, forge=self.forge, out=out, err=err, inp=io.BytesIO(data),
        )
        return code, out.getvalue(), err.getvalue()

    def assert_refused(self, argv, data, *phrases):
        code, out, err = self.run_main(*argv, data=data)
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_ledger: "), err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual(self.forge.writes, [])
        return err

    # ---- answer (US3.5) ----------------------------------------------------

    def test_answer_posts_the_exact_words_without_the_marker(self):
        self.make_job("needs-info")
        code, out, err = self.run_main("answer", JOB, data=ANSWER.encode())
        self.assertEqual((code, out, err), (0, f"{JOB}: answered issue #{ISSUE}\n", ""))
        self.assertEqual(self.forge.writes, [("reply", ISSUE, ANSWER)])
        self.assertNotIn(factory_forge.MARKER, self.forge.writes[0][2])

    def test_answer_by_issue_number_and_crlf_becomes_lf(self):
        self.make_job("needs-info")
        code, out, _ = self.run_main("answer", str(ISSUE), data=b"one\r\ntwo\rthree\r\n")
        self.assertEqual((code, out), (0, f"{JOB}: answered issue #{ISSUE}\n"))
        self.assertEqual(self.forge.writes, [("reply", ISSUE, "one\ntwo\nthree\n")])

    def test_answer_changes_no_job_file(self):
        self.make_job("needs-info")
        before = self.state()
        self.assertEqual(self.run_main("answer", JOB, data=ANSWER.encode())[0], 0)
        self.assertEqual(self.state(), before)

    def test_answer_outside_needs_info_is_refused(self):
        for n, stage in enumerate(("intake", "spec", "build", "needs-human", "merged",
                                   "rejected"), start=1):
            with self.subTest(stage=stage):
                job = f"00{n}-{stage}"
                self.make_job(stage, job=job)
                before = self.state(job)
                err = self.assert_refused(["answer", job], ANSWER.encode(), stage,
                                          "needs-info")
                self.assertTrue(err.startswith(f"factory_ledger: {job}:"), err)
                self.assertEqual(self.state(job), before)

    def test_answer_with_empty_text_is_refused(self):
        self.make_job("needs-info")
        before = self.state()
        for data in (b"", b" \r\n\t\n"):
            with self.subTest(data=data):
                self.assert_refused(["answer", JOB], data, "empty")
        self.assert_refused(["answer", JOB], b"caf\xe9\n", "not UTF-8")
        self.assertEqual(self.state(), before)

    def test_answer_starting_with_the_marker_is_refused(self):
        self.make_job("needs-info")
        before = self.state()
        for data in (f"{factory_forge.MARKER}\nan answer\n", f"  {factory_forge.MARKER} \r\nx"):
            with self.subTest(data=data):
                self.assert_refused(["answer", JOB], data.encode(), "marker")
        self.assertEqual(self.state(), before)

    def test_answer_forge_failure_is_one_line(self):
        self.make_job("needs-info")
        self.forge.fail = {"reply"}
        code, out, err = self.run_main("answer", JOB, data=ANSWER.encode())
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("reply broke", err)

    def test_answer_unknown_job_is_a_usage_error(self):
        code, _, err = self.run_main("answer", "999-nothing", data=ANSWER.encode())
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(self.forge.writes, [])

    def test_answer_counts_as_the_authors_reply(self):
        """FR-005: the posted answer, returned by the forge, is a reply after the cutoff."""
        self.make_job("needs-info")
        self.assertEqual(self.run_main("answer", JOB, data=ANSWER.encode())[0], 0)
        posted = self.forge.writes[0][2]
        record = factory_ledger.read_record(self.jobs / JOB)
        comments = [
            {"author": OPERATOR, "created_at": "2026-01-01T00:00:05Z",
             "body": f"{factory_forge.MARKER}\n### Factory intake: NEEDS-INFO\n"},
            {"author": OPERATOR, "created_at": "2026-01-02T00:00:00Z", "body": posted},
        ]
        self.assertTrue(factory_ledger.author_replied(record, comments, AUTHOR, OPERATOR))
        marked = [comments[0], dict(comments[1], body=f"{factory_forge.MARKER}\n{posted}")]
        self.assertFalse(factory_ledger.author_replied(record, marked, AUTHOR, OPERATOR))

    # ---- request (US3.6) ---------------------------------------------------

    def test_request_creates_a_labeled_issue_and_prints_its_number(self):
        code, out, err = self.run_main("request", data=f"{TITLE}\n{BODY}".encode())
        self.assertEqual((code, out, err), (0, f"{NEW_ISSUE}\n", ""))
        self.assertEqual(self.forge.writes, [
            ("create_issue", TITLE, BODY),
            ("add_label", NEW_ISSUE, CONFIG["labels"]["queue"]),
        ])

    def test_request_title_is_stripped_and_crlf_becomes_lf(self):
        code, out, _ = self.run_main("request", data=b"  Add it  \r\nline one\r\nline two\r\n")
        self.assertEqual((code, out), (0, f"{NEW_ISSUE}\n"))
        self.assertEqual(self.forge.writes[0], ("create_issue", "Add it", "line one\nline two\n"))

    def test_request_refuses_an_empty_title_or_body(self):
        for data, phrase in ((b"", "title"), (b"  \nbody text\n", "title"),
                             (f"{TITLE}".encode(), "body"), (f"{TITLE}\n".encode(), "body"),
                             (f"{TITLE}\n \n\t\n".encode(), "body"),
                             (b"caf\xe9\nbody\n", "not UTF-8")):
            with self.subTest(data=data):
                self.assert_refused(["request"], data, phrase)

    def test_request_label_failure_names_the_issue(self):
        self.forge.fail = {"add_label"}
        code, out, err = self.run_main("request", data=f"{TITLE}\n{BODY}".encode())
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(f"#{NEW_ISSUE}", err)
        self.assertIn("by hand", err)
        self.assertEqual([w[0] for w in self.forge.writes], ["create_issue", "add_label"])

    def test_request_create_failure_is_one_line(self):
        self.forge.fail = {"create_issue"}
        code, out, err = self.run_main("request", data=f"{TITLE}\n{BODY}".encode())
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual([w[0] for w in self.forge.writes], ["create_issue"])

    def test_help_lists_both_commands(self):
        code, out, _ = self.run_main("--help")
        self.assertEqual(code, 0)
        self.assertIn("answer", out)
        self.assertIn("request", out)
        for command in ("answer", "request"):
            with self.subTest(command=command):
                code, out, _ = self.run_main(command, "--help")
                self.assertEqual(code, 0)
                self.assertIn("standard input", out)


class ForgeClientTest(unittest.TestCase):
    def runner(self, replies):
        calls = []

        def run(args, cwd, stdin=None):
            calls.append((args, cwd, stdin))
            return replies.pop(0)

        return run, calls

    def test_reply_sends_the_body_unchanged_on_stdin(self):
        run, calls = self.runner([(0, "{}", "")])
        factory_forge.Forge(run).reply("/work", ISSUE, BODY)
        args, cwd, stdin = calls[0]
        self.assertEqual(args, ["gh", "api", "repos/{owner}/{repo}/issues/12/comments",
                                "--method", "POST", "-F", "body=@-"])
        self.assertEqual(cwd, "/work")
        self.assertEqual(stdin, BODY)
        for arg in args:
            for piece in ("rm -rf", "pwned", "--other", "dark theme"):
                self.assertNotIn(piece, arg)

    def test_create_issue_sends_the_body_on_stdin(self):
        run, calls = self.runner([(0, "https://f/owner/repo/issues/77\n", "")])
        issue = factory_forge.Forge(run).create_issue("/work", TITLE, BODY)
        self.assertEqual(issue["number"], 77)
        args, _, stdin = calls[0]
        self.assertEqual(args, ["gh", "issue", "create", "--title", TITLE, "--body-file", "-"])
        self.assertEqual(stdin, BODY)

    def test_comment_still_adds_the_marker(self):
        run, calls = self.runner([(0, "{}", "")])
        factory_forge.Forge(run).comment("/work", ISSUE, "text")
        self.assertEqual(calls[0][2], f"{factory_forge.MARKER}\ntext")


class DocsTest(unittest.TestCase):
    def test_agents_md_lists_both_commands(self):
        agents = (PRODUCT_DIR.parent / "AGENTS.md").read_text(encoding="utf-8")
        for command in ("factory_ledger.py answer <job>", "factory_ledger.py request"):
            with self.subTest(command=command):
                lines = [line for line in agents.splitlines() if command in line]
                self.assertEqual(len(lines), 1, command)
                self.assertIn("standard input", lines[0])

    def test_adr_0045_records_the_choices(self):
        path = PRODUCT_DIR / "docs" / "decisions" / "0045-orchestrator-talk.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("answer <job>", "request", "marker", "first line", "by hand",
                       "diagnose", "eval reviewers", "standard input"):
            self.assertIn(phrase, text)

    def test_adr_0036_points_to_0045(self):
        path = PRODUCT_DIR / "docs" / "decisions" / "0036-orchestrator.md"
        self.assertIn("ADR 0045", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
