"""Tests for the updater's own update issue and PR (spec 021 User Story 3).

Split from test_update, whose fixture they use: an upstream repository whose
commits are made through its index, a project repository with a bare origin,
a hosts folder with a fake adapter and temporary configs. The update issue and
PR go to a fake forge. Nothing touches this checkout's files, the real forge or
the network.
"""

import sys

sys.dont_write_bytecode = True

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_update
from tests.test_ledger_create import git
from tests.test_update import PERMS_PATH, PIN, FakeForge, UpdateFixture, changelog, entry


class RequestForge(FakeForge):
    """FakeForge that keeps the issues it creates and can label them.

    A listed issue may name its author and labels; the listing carries neither.
    """

    OPERATOR = "operator"

    def issues(self, cwd, state):
        self._call("issues", state)
        return [{key: issue[key] for key in ("number", "title", "state", "body")}
                for issue in self.listed]

    def create_issue(self, cwd, title, body):
        filed = super().create_issue(cwd, title, body)
        self.listed.append({"number": filed["number"], "title": title, "state": "open",
                            "body": body})
        return filed

    def found(self, number):
        return next(issue for issue in self.listed if issue["number"] == number)

    def issue(self, cwd, number):
        self._call("issue", number)
        issue = self.found(number)
        return dict(issue, author=issue.get("author", self.OPERATOR),
                    labels=list(issue.get("labels", [])))

    def operator(self, cwd):
        self._call("operator")
        return self.OPERATOR

    def add_label(self, cwd, number, label):
        self._call("add_label", number, label)
        self.found(number).setdefault("labels", []).append(label)

    def writes(self):
        return [call for call in self.calls if call[0] in ("create_issue", "add_label")]


class CheckTest(UpdateFixture):
    TITLE = "Update the factory from software-factory"

    def simple_scenario(self, project=None, project_remove=()):
        """(base, new): factory/a.txt changes upstream."""
        return self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                             new_files={"factory/a.txt": "b\n"},
                             new_manifest=["factory/a.txt"], project=project,
                             project_remove=project_remove)

    def push_to_origin_only(self, files=None):
        """Commit files on main, push it, then drop the commit locally: origin is ahead."""
        self.project_commit(files, message="On origin")
        git(self.project, "push", "-q", "origin", "main")
        git(self.project, "reset", "-q", "--hard", "HEAD~1")

    def sections(self, body):
        """{heading: [lines]} of the body's ## sections, blank lines dropped."""
        found, current = {}, None
        for line in body.split("\n"):
            if line.startswith("## "):
                current = found.setdefault(line[3:], [])
            elif current is not None and line:
                current.append(line)
        return found

    def test_check_files_the_issue_and_changes_nothing(self):
        base, _ = self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"])
        new = self.commit_index(self.upstream, {"factory/a.txt": "b\n"},
                                message="Quote ```` in a subject")
        (self.project / "factory/a.txt").write_bytes(b"dirty\n")
        (self.project / "notes.txt").write_bytes(b"draft\n")
        before = self.state()
        forge = FakeForge()
        code, lines, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["filed issue #77: https://forge.example/o/r/issues/77"])
        self.assertEqual([call[0] for call in forge.calls], ["issues", "create_issue"])
        self.assertEqual(len(forge.created), 1)
        title, body = forge.created[0]
        self.assertEqual(title, self.TITLE)
        body_lines = body.split("\n")
        self.assertIn(f"- Upstream: {self.upstream}", body_lines)
        self.assertIn(f"- Base: {base[:7]}", body_lines)
        self.assertIn(f"- New: {new[:7]}", body_lines)
        self.assertIn("python3 -B factory/bin/factory_update.py", body)
        self.assertIn("builds this issue by running the updater", body)
        fence_at = body_lines.index("`````")
        self.assertEqual(body_lines.count("`````"), 2)
        log = body_lines[fence_at + 1:body_lines.index("`````", fence_at + 1)]
        self.assertEqual([line.split(" ", 1)[1] for line in log],
                         ["Quote ```` in a subject", "Upstream"])
        sections = self.sections(body)
        self.assertEqual(list(sections), ["Manual files", "Applied steps", "Manual steps"])
        for heading, content in sections.items():
            self.assertEqual(len(content), 1, heading)
            self.assertTrue(content[0].startswith("None:"), heading)
        self.assertEqual(self.state(), before)
        self.assertEqual((self.project / "factory/a.txt").read_bytes(), b"dirty\n")
        self.assertEqual((self.project / "notes.txt").read_bytes(), b"draft\n")
        self.assertFalse((self.project / "factory/update.off").exists())

    def test_check_body_lists_manual_files_and_steps(self):
        self.log_scenario(
            None, changelog(entry(2, manual=["Do two."],
                                  applied=[("allow", "c"), ("gitignore", "g")]),
                            entry(1, applied=[("allow", "a")])),
            base_files={"factory/a.txt": "a\n", "factory/config.json": "{}\n"},
            project={PERMS_PATH: '{"permissions": {"allow": ["a"]}}\n'},
            new_files={"factory/config.json": '{"x": 1}\n'})
        forge = FakeForge()
        code, _, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        sections = self.sections(forge.created[0][1])
        self.assertEqual(sections["Manual files"], ["- factory/config.json"])
        self.assertEqual(sections["Applied steps"],
                         ["- #1: allow `a`", "- #2: allow `c`", "- #2: gitignore `g`"])
        self.assertEqual(sections["Manual steps"], ["- #2: Do two."])
        self.assertNotIn("Conflicts", sections)

    def test_check_open_issue_files_nothing(self):
        self.simple_scenario()
        forge = FakeForge([{"number": 5, "title": self.TITLE, "state": "open", "body": ""}])
        code, lines, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 1)
        self.assertIn("#5", lines[0])
        self.assertEqual(forge.created, [])

    def test_check_closed_issue_for_the_same_new_files_nothing(self):
        _, new = self.simple_scenario()
        forge = FakeForge([{"number": 6, "title": self.TITLE, "state": "closed",
                            "body": f"Text.\r\n- New: {new[:7]}\r\n"}])
        code, lines, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 1)
        self.assertIn("#6", lines[0])
        self.assertEqual(forge.created, [])

    def test_check_closed_issue_for_another_new_still_files(self):
        self.simple_scenario()
        forge = FakeForge([
            {"number": 6, "title": self.TITLE, "state": "closed", "body": "- New: 0000000\n"},
            {"number": 7, "title": "Something else", "state": "open", "body": ""},
        ])
        code, lines, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["filed issue #77: https://forge.example/o/r/issues/77"])
        self.assertEqual(len(forge.created), 1)

    def test_pr_pushes_and_opens_a_pr_to_the_start_branch(self):
        _, new = self.simple_scenario()
        git(self.project, "checkout", "-q", "-b", "work")
        forge = FakeForge()
        code, lines, err = self.run_update("--pr", forge=forge)
        self.assertEqual((code, err), (0, ""))
        branch = f"factory-update/{new[:7]}"
        self.assertEqual(git(self.origin, "rev-parse", f"refs/heads/{branch}"),
                         git(self.project, "rev-parse", "HEAD"))
        self.assertEqual(forge.calls, [("create_pr", "work", branch,
                                        f"Update factory to {new[:7]}")])
        sections = self.sections(forge.prs[0]["body"])
        self.assertEqual(list(sections),
                         ["Manual files", "Applied steps", "Manual steps", "Conflicts"])
        self.assertTrue(sections["Conflicts"][0].startswith("None:"))
        self.assertIn(f"- New: {new[:7]}", forge.prs[0]["body"].split("\n"))
        self.assertEqual(lines[-2:], [self.committed_line(new),
                                      "opened PR #88: https://forge.example/o/r/pull/88"])

    def test_pr_with_a_conflict_still_opens(self):
        _, new = self.scenario({"factory/a.txt": "x\n"}, ["factory/a.txt"],
                               new_files={"factory/a.txt": "u\n"},
                               new_manifest=["factory/a.txt"],
                               project={"factory/a.txt": "p\n"})
        forge = FakeForge()
        code, lines, _ = self.run_update("--pr", forge=forge)
        self.assertEqual(code, 1)
        self.assertEqual(len(forge.prs), 1)
        self.assertEqual(self.sections(forge.prs[0]["body"])["Conflicts"], ["- factory/a.txt"])
        self.assertTrue(lines[-1].startswith("opened PR #88: "))
        self.assertTrue(git(self.origin, "rev-parse", f"refs/heads/factory-update/{new[:7]}"))

    def test_pr_lists_the_applied_steps_the_commit_added(self):
        self.log_scenario(None, changelog(entry(2, applied=[("allow", "a"), ("allow", "c")])),
                          project={PERMS_PATH: '{"permissions": {"allow": ["a"]}}\n'})
        forge = FakeForge()
        code, _, err = self.run_update("--pr", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.sections(forge.prs[0]["body"])["Applied steps"],
                         ["- #2: allow `c`"])

    def test_pr_failure_after_the_commit_exits_2_and_keeps_the_branch(self):
        _, new = self.simple_scenario()
        forge = FakeForge(fail="create_pr")
        code, _, err = self.run_update("--pr", forge=forge)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(f"factory-update/{new[:7]}", err)
        self.assertEqual(git(self.project, "rev-parse", "--abbrev-ref", "HEAD"),
                         f"factory-update/{new[:7]}")

    def test_pr_refuses_a_detached_head(self):
        self.simple_scenario()
        git(self.project, "checkout", "-q", "--detach")
        before = self.state()
        forge = FakeForge()
        code, lines, err = self.run_update("--pr", forge=forge)
        self.assertEqual((code, lines), (2, []))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("detached", err)
        self.assertEqual(self.state(), before)
        self.assertEqual(forge.calls, [])

    def test_usage_errors(self):
        self.simple_scenario()
        for args in (["--pr", "--check"], ["--force"], ["--request", "--check"],
                     ["--request", "--pr"], ["--request", "--force"]):
            with self.subTest(args):
                forge = FakeForge()
                before = self.state()
                code, lines, err = self.run_update(*args, forge=forge)
                self.assertEqual((code, lines), (2, []))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertEqual(forge.calls, [])
                self.assertEqual(self.state(), before)

    # ---- --request (US3.8 to US3.15) -----------------------------------------

    def open_issue(self, **fields):
        return dict({"number": 5, "title": self.TITLE, "state": "open", "body": ""}, **fields)

    def request(self, forge, *args):
        """(exit code, stdout lines, stderr); the project's files and branches are unchanged."""
        before = self.state()
        result = self.run_update("--request", *args, forge=forge)
        self.assertEqual(self.state(), before)
        return result

    def assert_request_refused(self, forge, *expected):
        code, lines, err = self.request(forge)
        self.assertEqual((code, lines), (2, []), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        for text in expected:
            self.assertIn(text, err)

    def add_job(self, issue):
        folder = self.project / "factory/jobs/001-update"
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps({"issue": issue}), encoding="utf-8")
        # Job folders are gitignored in a project.
        (self.project / ".git/info/exclude").write_text("factory/jobs/\n", encoding="utf-8")

    def test_request_up_to_date(self):
        _, new = self.simple_scenario()
        forge = RequestForge([self.open_issue()])
        code, lines, err = self.request(forge, "--base", new)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[-1], f"UPDATE none already up to date at {new[:7]}")
        self.assertEqual(forge.calls, [])

    def test_request_files_and_labels_a_new_issue(self):
        _, new = self.simple_scenario()
        forge = RequestForge([
            {"number": 6, "title": self.TITLE, "state": "closed", "body": "- New: 0000000\n"}])
        code, lines, err = self.request(forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["UPDATE 77"])
        self.assertEqual(forge.writes(), [("create_issue", self.TITLE),
                                          ("add_label", 77, "factory")])
        self.assertIn(f"- New: {new[:7]}", forge.created[0][1].split("\n"))

    def test_request_returns_the_open_issue_that_has_a_job(self):
        self.simple_scenario()
        self.add_job(5)
        forge = RequestForge([self.open_issue(author="stranger")])
        code, lines, err = self.request(forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["UPDATE 5"])
        self.assertEqual(forge.writes(), [])

    def test_request_returns_the_open_labeled_issue(self):
        self.simple_scenario()
        self.add_job(4)
        forge = RequestForge([self.open_issue(author="stranger", labels=["factory"])])
        code, lines, err = self.request(forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["UPDATE 5"])
        self.assertEqual(forge.writes(), [])

    def test_request_labels_the_operators_open_issue(self):
        self.simple_scenario()
        forge = RequestForge([self.open_issue()])
        code, lines, err = self.request(forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["UPDATE 5"])
        self.assertEqual(forge.writes(), [("add_label", 5, "factory")])

    def test_request_ignores_another_authors_unlabeled_issue(self):
        _, new = self.simple_scenario()
        for state, body in (("open", ""), ("closed", f"- New: {new[:7]}\n")):
            with self.subTest(state):
                forge = RequestForge([
                    self.open_issue(author="stranger", state=state, body=body)])
                self.assertEqual(self.request(forge), (0, ["UPDATE 77"], ""))
                self.assertEqual(forge.writes(), [("create_issue", self.TITLE),
                                                  ("add_label", 77, "factory")])

    def test_request_passes_over_a_strangers_issue_to_the_operators(self):
        self.simple_scenario()
        forge = RequestForge([self.open_issue(number=9, author="stranger"), self.open_issue()])
        self.assertEqual(self.request(forge), (0, ["UPDATE 5"], ""))
        self.assertEqual(forge.writes(), [("add_label", 5, "factory")])

    def test_request_counts_a_closed_labeled_or_job_backed_issue(self):
        _, new = self.simple_scenario()
        self.add_job(5)
        for number, labels in ((5, []), (6, ["factory"])):
            with self.subTest(number=number):
                forge = RequestForge([self.open_issue(
                    number=number, author="stranger", labels=labels, state="closed",
                    body=f"- New: {new[:7]}\n")])
                code, lines, err = self.request(forge)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(
                    lines,
                    [f"UPDATE none closed update issue #{number} already proposed {new[:7]}"])
                self.assertEqual(forge.writes(), [])

    def test_check_still_counts_another_authors_issue(self):
        self.simple_scenario()
        forge = RequestForge([self.open_issue(author="stranger")])
        code, lines, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("#5", lines[0])
        self.assertEqual(forge.writes(), [])

    def test_request_closed_issue_for_the_same_new(self):
        _, new = self.simple_scenario()
        forge = RequestForge([{"number": 6, "title": self.TITLE, "state": "closed",
                               "body": f"Text.\r\n- New: {new[:7]}\r\n"}])
        code, lines, err = self.request(forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("UPDATE none "), lines)
        self.assertIn("#6", lines[0])
        self.assertEqual(forge.writes(), [])

    def test_request_twice_files_one_issue(self):
        self.simple_scenario()
        forge = RequestForge()
        first = self.request(forge)
        second = self.request(forge)
        self.assertEqual(first, (0, ["UPDATE 77"], ""))
        self.assertEqual(second, first)
        self.assertEqual(len(forge.created), 1)
        self.assertEqual(forge.writes(), [("create_issue", self.TITLE),
                                          ("add_label", 77, "factory")])

    def test_request_label_failure_names_the_issue_and_a_rerun_recovers(self):
        self.simple_scenario()
        forge = RequestForge(fail="add_label")
        self.assert_request_refused(forge, "#77", "the label factory")
        self.assertEqual(len(forge.created), 1)
        self.assert_request_refused(forge, "#77", "the label factory")
        forge.fail = None
        forge.calls.clear()
        self.assertEqual(self.request(forge), (0, ["UPDATE 77"], ""))
        self.assertEqual(forge.writes(), [("add_label", 77, "factory")])

    def test_request_forge_failures(self):
        self.simple_scenario()
        for name, issues in (("issues", []), ("create_issue", []),
                             ("issue", [self.open_issue()]),
                             ("operator", [self.open_issue()])):
            with self.subTest(name):
                forge = RequestForge(issues, fail=name)
                self.assert_request_refused(forge, f"{name} failed")
                self.assertNotIn("add_label", [call[0] for call in forge.calls])

    def test_request_failed_fetch_or_refusal(self):
        self.simple_scenario()
        forge = RequestForge()
        code, lines, err = self.request(forge, "--from", str(self.dir / "no-such-repo"))
        self.assertEqual((code, lines), (2, []), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("cannot fetch", err)
        self.assertEqual(forge.calls, [])
        self.local.write_text(json.dumps({"labels": {"queue": "-x"}}), encoding="utf-8")
        self.assert_request_refused(forge, "labels.queue")
        self.assertEqual(forge.calls, [])

    def test_request_uses_the_configured_label(self):
        self.simple_scenario()
        self.local.write_text(json.dumps({"labels": {"queue": "build-me"}}), encoding="utf-8")
        forge = RequestForge()
        self.assertEqual(self.request(forge), (0, ["UPDATE 77"], ""))
        self.assertEqual(forge.writes()[-1], ("add_label", 77, "build-me"))

    def test_request_ignores_the_off_switch_and_check_does_not(self):
        self.simple_scenario()
        (self.project / "factory/update.off").write_bytes(b"")
        forge = RequestForge()
        code, lines, _ = self.run_update("--check", forge=forge)
        self.assertEqual(code, 0)
        self.assertIn("factory/update.off", lines[0])
        self.assertEqual(forge.calls, [])
        self.assertEqual(self.request(forge), (0, ["UPDATE 77"], ""))

    def test_check_writes_no_label(self):
        self.simple_scenario()
        for issues in ([], [self.open_issue()]):
            with self.subTest(issues=issues):
                forge = RequestForge(issues)
                code, _, err = self.run_update("--check", forge=forge)
                self.assertEqual((code, err), (0, ""))
                self.assertNotIn("add_label", [call[0] for call in forge.calls])

    def test_redact(self):
        self.assertEqual(factory_update.redact("https://u:p@h/x"), "https://h/x")
        self.assertEqual(factory_update.redact("https://tok@h/x"), "https://h/x")
        self.assertEqual(factory_update.redact("https://h/x and git@h:x"),
                         "https://h/x and git@h:x")
        self.assertEqual(factory_update.redact("see ssh://a:b@c@h/x."), "see ssh://h/x.")

    def test_credentials_never_printed(self):
        self.simple_scenario()
        # Port 0 fails at once; a closed port takes seconds to refuse on some systems.
        code, lines, err = self.run_update("--from", "https://user:s3cret@127.0.0.1:0/x.git")
        self.assertEqual((code, lines), (2, []))
        self.assertNotIn("s3cret", err)
        self.assertNotIn("user:", err)
        self.assertIn("https://127.0.0.1:0/x.git", err)

    def test_check_body_shows_the_configured_url_without_credentials(self):
        self.simple_scenario()
        secret = "https://user:s3cret@example.invalid/up.git"
        # The project's git fetches the credentialed URL from the local upstream.
        git(self.project, "config", f"url.{self.upstream.as_posix()}.insteadOf", secret)
        self.local.write_text(json.dumps({"upstream_url": secret}), encoding="utf-8")
        forge = FakeForge()
        code, lines, err = self.run_update("--check", forge=forge, upstream=False)
        self.assertEqual((code, err), (0, ""))
        body = forge.created[0][1]
        self.assertIn("- Upstream: https://example.invalid/up.git", body.split("\n"))
        self.assertNotIn("s3cret", body + "\n".join(lines))
        self.assertNotIn("user:", body)

    def test_check_reads_the_pin_committed_on_origin(self):
        _, new = self.simple_scenario()
        self.push_to_origin_only({PIN: f"{new}\n"})
        forge = FakeForge()
        code, lines, err = self.run_update("--check", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [f"already up to date at {new[:7]}"])
        self.assertEqual(forge.calls, [])

    def test_check_base_option_wins(self):
        base, new = self.simple_scenario()
        self.push_to_origin_only({PIN: f"{new}\n"})
        forge = FakeForge()
        code, _, err = self.run_update("--check", "--base", base, forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"- Base: {base[:7]}", forge.created[0][1].split("\n"))

    def test_check_missing_or_empty_pin_on_origin_refuses(self):
        for name, kwargs in (("missing", {"project_remove": [PIN]}),
                             ("empty", {"project": {PIN: ""}})):
            with self.subTest(name):
                self.setUp()
                self.simple_scenario(**kwargs)
                forge = FakeForge()
                code, lines, err = self.run_update("--check", forge=forge)
                self.assertEqual((code, lines), (2, []))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("--base", err)
                self.assertIn("origin/main", err)
                self.assertEqual(forge.calls, [])

    def test_off_switch_skips_check_from_a_subdirectory(self):
        self.simple_scenario()
        (self.project / "factory/update.off").write_bytes(b"")
        origin_refs = git(self.project, "for-each-ref", "refs/remotes")
        forge = FakeForge()
        code, lines, err = self.run_update("--check", "--from", str(self.dir / "no-such-repo"),
                                           cwd=self.project / "factory", forge=forge)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 1)
        self.assertIn("factory/update.off", lines[0])
        self.assertEqual(forge.calls, [])
        self.assertEqual(git(self.project, "for-each-ref", "refs/remotes"), origin_refs)

    def test_force_runs_check_despite_the_off_switch(self):
        self.simple_scenario()
        (self.project / "factory/update.off").write_bytes(b"")
        forge = FakeForge()
        code, lines, err = self.run_update("--check", "--force", forge=forge,
                                           cwd=self.project / "factory")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["filed issue #77: https://forge.example/o/r/issues/77"])
        self.assertEqual(len(forge.created), 1)

    def test_plain_and_pr_refuse_when_origin_is_ahead(self):
        self.simple_scenario()
        self.push_to_origin_only()
        for args in ([], ["--pr"]):
            with self.subTest(args):
                before = self.state()
                forge = FakeForge()
                code, lines, err = self.run_update(*args, forge=forge)
                self.assertEqual((code, lines), (2, []))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("pull first", err)
                self.assertEqual(self.state(), before)
                self.assertEqual(forge.calls, [])

    def test_plain_run_needs_origin(self):
        self.simple_scenario()
        git(self.project, "remote", "remove", "origin")
        before = self.state()
        code, lines, err = self.run_update()
        self.assertEqual((code, lines), (2, []))
        self.assertIn("cannot fetch main from origin", err)
        self.assertEqual(self.state(), before)

    def test_plain_run_ignores_the_off_switch(self):
        _, new = self.simple_scenario(project={"factory/update.off": ""})
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[-1], self.committed_line(new))


if __name__ == "__main__":
    unittest.main()
