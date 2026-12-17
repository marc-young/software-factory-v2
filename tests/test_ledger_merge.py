"""Tests for the Ledger's merge command (spec 007 User Story 1).

Every test gets a temporary bare origin, a main checkout cloned from it with
its own fixture factory/checks.sh and factory/jobs/ inside, and the job's
workspace on factory/<id> at a published commit, as test_gate does, built once
per class and copied into each test's folder (tests/repo_template.py). The forge
is a fake client that records its calls; the forge client's own PR merge runs
through a fake runner. Nothing touches the product's jobs folder, the real
forge or the network.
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

import factory_forge
import factory_gate
import factory_jobs
import factory_ledger
from tests import test_ledger
from tests.repo_template import from_template, no_maintenance
from tests.test_ledger_create import CONFIG, HOST, git

JOB = "009-merge-me"
BRANCH = f"factory/{JOB}"
ISSUE = 29
PR = 42
SHA = "0123456789abcdef0123456789abcdef01234567"
PASSING = '#!/bin/sh\necho "mode=${FACTORY_CHECKS-unset} dir=$(pwd)"\necho checks ran\nexit 0\n'
FAILING = "#!/bin/sh\necho checks ran and failed\nexit 1\n"
# Fails, and leaves output in a log, if it ever runs: the skip tests use it.
MUST_NOT_RUN = "#!/bin/sh\necho THE CHECKS RAN\nexit 1\n"


class MergeForge(test_ledger.FakeForge):
    """The Ledger tests' fake forge, plus pr_merged, merge_pr and delete_branch.

    merge_pr records origin's job branch head at the time of the call, and
    marks the PR merged. delete_branch removes the branch from the bare
    origin (unless delete is false) before it fails when named in fail.
    """

    def __init__(self, origin, merged=False, fail=(), delete=True):
        super().__init__(fail=fail)
        self.origin = origin
        self.merged = merged
        self.delete = delete
        self.merges = []

    def pr_merged(self, cwd, number):
        self.calls.append(("pr_merged", number))
        return self.merged

    def merge_pr(self, cwd, number, method, head):
        remote = origin_branch(self.origin)
        self.merges.append((number, method, head, remote))
        self._write("merge_pr", number, (method, head))
        self.merged = True

    def delete_branch(self, cwd, branch):
        if self.delete and origin_branch(self.origin, branch):
            git(self.origin, "update-ref", "-d", f"refs/heads/{branch}")
        self._write("delete_branch", None, branch)


def origin_branch(origin, branch=BRANCH):
    """The commit of a branch in the bare origin, or "" when it has none."""
    return git(origin, "for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}")


class MergeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(json.dumps({
            "name": HOST, "usage_categories": ["input"],
            "render": {"host_folder": ".fake-host", "permissions_path": "perms.json"},
        }), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(dict(CONFIG, merge_method="merge")),
                                encoding="utf-8")
        self.local = self.dir / "config.local.json"
        from_template(self, self.make_repos)
        self.jobs = self.main / "factory" / "jobs"
        self.job_dir = self.jobs / JOB
        (self.job_dir / "round-1").mkdir(parents=True)
        self.write_record("approve")
        (self.job_dir / "decision.md").write_bytes(b"APPROVE\n\n## Why\nGood.\n")
        self.forge = MergeForge(self.origin)
        self.main_before = self.main_state()

    # ---- fixtures --------------------------------------------------------

    def configure(self, repo):
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(repo, "config", key, value)
        no_maintenance(repo)

    def make_repos(self):
        """A bare origin, the main checkout, and the workspace at a published commit."""
        self.origin = self.dir / "origin.git"
        self.seed = self.dir / "seed"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        no_maintenance(self.origin)
        git(self.dir, "init", "-q", "-b", "main", str(self.seed))
        self.configure(self.seed)
        for name, text in (("README.md", "base\n"), ("notes.txt", "notes\n"),
                           ("factory/checks.sh", "#!/bin/sh\necho ORIGIN-COPY\nexit 0\n")):
            (self.seed / name).parent.mkdir(parents=True, exist_ok=True)
            (self.seed / name).write_bytes(text.encode())
        git(self.seed, "add", ".")
        git(self.seed, "commit", "-q", "-m", "Base")
        git(self.seed, "remote", "add", "origin", str(self.origin))
        git(self.seed, "push", "-q", "origin", "main")
        self.main = self.dir / "main"
        git(self.dir, "clone", "-q", "-c", "core.autocrlf=false", str(self.origin),
            str(self.main))
        self.configure(self.main)
        (self.main / ".git" / "info" / "exclude").write_bytes(b"/.worktrees/\n/factory/jobs/\n")
        self.set_checks(PASSING)
        self.workspace = self.main / ".worktrees" / JOB
        git(self.main, "worktree", "add", "-q", "-b", BRANCH, str(self.workspace),
            "origin/main")
        self.commit({"feature.txt": "feature\n"})
        git(self.workspace, "push", "-q", "origin", f"{BRANCH}:{BRANCH}")

    def set_checks(self, script):
        """Commit the main checkout's own factory/checks.sh (never pushed)."""
        (self.main / "factory" / "checks.sh").write_bytes(script.encode())
        git(self.main, "add", "factory/checks.sh")
        git(self.main, "commit", "-q", "-m", "Set the checks")

    def commit(self, files, repo=None, message="Change"):
        repo = self.workspace if repo is None else repo
        for name, text in files.items():
            (repo / name).write_bytes(text.encode())
            git(repo, "add", name)
        git(repo, "commit", "-q", "-m", message)
        return git(repo, "rev-parse", "HEAD")

    def move_base(self, files=None):
        """Push a new commit to origin's main; return it."""
        head = self.commit(files or {"base-news.txt": "news\n"}, repo=self.seed,
                           message="Base moved")
        git(self.seed, "push", "-q", "origin", "main")
        return head

    def head(self):
        return git(self.workspace, "rev-parse", "HEAD")

    def write_record(self, stage, **fields):
        record = {"id": JOB, "issue": ISSUE, "title": "Merge", "stage": stage, "round": 1,
                  "round_limit": 3, "pr": PR, "branch": BRANCH,
                  "workspace": f".worktrees/{JOB}", "ended_at": None}
        record.update(fields)
        (self.job_dir / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                               encoding="utf-8", newline="\n")

    def write_checks(self, commit=None, verdict="PASS"):
        commit = self.head() if commit is None else commit
        (self.job_dir / "round-1" / "checks.md").write_bytes(
            f"GATE: {verdict}\nCOMMIT: {commit}\n\n## Summary\n- Checks passed.\n".encode())

    def set_local(self, **values):
        self.local.write_text(json.dumps(values), encoding="utf-8")

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv) or ["merge", JOB], jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, forge=self.forge, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def record(self):
        return json.loads((self.job_dir / "job.json").read_bytes())

    def text(self, name):
        return (self.job_dir / name).read_bytes().decode("utf-8")

    def main_state(self):
        return (git(self.main, "rev-parse", "HEAD"),
                git(self.main, "symbolic-ref", "--short", "HEAD"),
                git(self.main, "status", "--porcelain", "--untracked-files=all"))

    def job_files(self):
        return sorted(p.relative_to(self.job_dir).as_posix() for p in self.job_dir.rglob("*")
                      if p.name not in (factory_jobs.LOCK, factory_jobs.EVENTS))

    def section(self, text, heading):
        lines = text.split("\n")
        body = []
        for line in lines[lines.index(heading) + 1:]:
            if line.startswith("## "):
                break
            body.append(line)
        return "\n".join(body).strip()

    # ---- assertions ------------------------------------------------------

    def assert_main_untouched(self):
        """FR-002: the main checkout's HEAD, branch and status are as they were."""
        self.assertEqual(self.main_state(), self.main_before)

    def assert_merged(self, code, out, err):
        self.assertEqual((code, out, err), (0, f"{JOB}: merged PR #{PR}\n", ""))
        record = self.record()
        self.assertEqual(record["stage"], "merged")
        self.assertIsNotNone(record["ended_at"])
        self.assertFalse(self.workspace.exists())
        self.assertEqual(git(self.main, "branch", "--list", BRANCH), "")
        self.assert_main_untouched()

    def assert_sc001(self):
        """SC-001: merge_pr's head is merge-checks.md's COMMIT and origin's branch."""
        self.assertEqual(len(self.forge.merges), 1)
        number, method, head, remote = self.forge.merges[0]
        commit = factory_jobs.header(self.text("round-1/merge-checks.md"))["COMMIT"]
        self.assertEqual((number, method, head, remote), (PR, "merge", commit, commit))
        return head

    def assert_escalated(self, code, out, err, *phrases, merge_called=False):
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(out.startswith(f"{JOB}: needs-human: "), out)
        reason = out.strip()[len(f"{JOB}: needs-human: "):]
        record = self.record()
        self.assertEqual(record["stage"], "needs-human")
        self.assertIsNotNone(record["ended_at"])
        decision = self.text("decision.md")
        self.assertTrue(decision.startswith("ESCALATE\n\n## Why\n"), decision)
        self.assertIn(reason, decision)
        for phrase in phrases:
            self.assertIn(phrase, reason)
        names = [w[0] for w in self.forge.writes]
        self.assertEqual("merge_pr" in names, merge_called)
        self.assertNotIn("delete_branch", names)
        self.assertEqual(self.forge.writes[-3:], [
            ("mark_ready", PR, None),
            ("comment", PR, f"{factory_forge.MARKER}\n### Factory: needs a human\n\n"
                            f"{factory_jobs.decision_body(decision)}"),
            ("add_label", ISSUE, "factory:needs-human"),
        ])
        self.assertTrue(self.workspace.is_dir())
        self.assert_main_untouched()
        return reason, decision

    # ---- scenario 1: the Gate is skipped -----------------------------------

    def test_s1_nothing_changed_and_a_pass_for_head_skips_the_gate(self):
        for setting in (None, "changed"):
            with self.subTest(merge_gate=setting):
                if setting is not None:
                    self.setUp()
                    self.set_local(merge_gate=setting)
                self.set_checks(MUST_NOT_RUN)
                self.main_before = self.main_state()
                head = self.head()
                self.write_checks()
                code, out, err = self.run_main()
                self.assert_merged(code, out, err)
                self.assertFalse((self.job_dir / "round-1" / "merge-checks.log").exists())
                text = self.text("round-1/merge-checks.md")
                self.assertTrue(text.startswith(f"GATE: PASS\nCOMMIT: {head}\n\n## Summary\n"),
                                text)
                summary = self.section(text, "## Summary")
                for phrase in ("skipped", "changed nothing", "round-1/checks.md", "PASS",
                               "merge_gate", "changed"):
                    self.assertIn(phrase, summary)
                self.assertNotIn("THE CHECKS RAN", text)
                self.assertEqual(self.assert_sc001(), head)
                self.assertEqual(self.forge.merges[0][1], "merge")

    # ---- scenario 2: the base moved ----------------------------------------

    def test_s2_a_moved_base_runs_the_gate_again_before_merging(self):
        old = self.head()
        self.write_checks()
        checks_before = self.text("round-1/checks.md")
        news = self.move_base()
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        head = self.assert_sc001()
        self.assertNotEqual(head, old)
        parents = git(self.main, "rev-list", "--parents", "-n", "1", head).split()
        self.assertEqual(parents[1:], [old, news])
        log = self.text("round-1/merge-checks.log")
        self.assertIn("mode=full", log)
        self.assertIn(JOB, log)
        text = self.text("round-1/merge-checks.md")
        self.assertTrue(text.startswith(f"GATE: PASS\nCOMMIT: {head}\n"), text)
        self.assertIn("- Synced with origin/main before the merge.",
                      self.section(text, "## Summary"))
        self.assertIn("## checks.sh", text)
        self.assertEqual(self.text("round-1/checks.md"), checks_before)
        self.assertFalse((self.job_dir / "round-1" / "checks.log").exists())

    # ---- scenario 3: the gate record names an older commit -----------------

    def test_s3_a_gate_record_for_an_older_commit_runs_the_gate_again(self):
        older = self.head()
        self.commit({"more.txt": "more\n"})
        self.write_checks(commit=older)
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        self.assertIn("checks ran", self.text("round-1/merge-checks.log"))
        text = self.text("round-1/merge-checks.md")
        self.assertIn("## checks.sh", text)
        head = self.assert_sc001()
        self.assertNotEqual(head, older)
        self.assertTrue(text.startswith(f"GATE: PASS\nCOMMIT: {head}\n"), text)

    def test_s3_a_failed_gate_record_for_head_runs_the_gate_again(self):
        self.write_checks(verdict="FAIL")
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        self.assertIn("## checks.sh", self.text("round-1/merge-checks.md"))

    # ---- scenario 4: merge_gate always -------------------------------------

    def test_s4_merge_gate_always_runs_the_gate_again(self):
        self.set_local(merge_gate="always")
        head = self.head()
        self.write_checks()
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        self.assertIn("checks ran", self.text("round-1/merge-checks.log"))
        text = self.text("round-1/merge-checks.md")
        self.assertIn("## checks.sh", text)
        self.assertEqual(self.assert_sc001(), head)

    # ---- scenario 5: the sync conflicts ------------------------------------

    def test_s5_a_conflicting_sync_is_aborted_and_escalates(self):
        head = self.commit({"notes.txt": "the branch's notes\n"})
        self.write_checks()
        self.move_base({"notes.txt": "the base's notes\n"})
        code, out, err = self.run_main()
        reason, decision = self.assert_escalated(code, out, err, "notes.txt", "aborted")
        self.assertIn("CONFLICT", decision)
        self.assertIn("notes.txt", self.section(decision, "## Why"))
        self.assertEqual(self.head(), head)
        code, _ = factory_jobs.git(self.workspace, "rev-parse", "-q", "--verify",
                                   "MERGE_HEAD", check=False)
        self.assertNotEqual(code, 0)
        self.assertEqual(git(self.workspace, "status", "--porcelain"), "")
        self.assertEqual(self.forge.merges, [])
        self.assertFalse((self.job_dir / "round-1" / "merge-checks.md").exists())

    # ---- scenario 6: the Gate, the push or the forge merge fails -----------

    def test_s6_a_failing_merge_time_gate_escalates(self):
        self.set_checks(FAILING)
        self.main_before = self.main_state()
        self.write_checks(commit=SHA)
        before = origin_branch(self.origin)
        code, out, err = self.run_main()
        self.assert_escalated(code, out, err, "Gate failed", "checks exited 1",
                              "merge-checks.md")
        self.assertTrue(self.text("round-1/merge-checks.md").startswith("GATE: FAIL\n"))
        self.assertEqual(origin_branch(self.origin), before)
        self.assertEqual(self.forge.merges, [])

    def test_s6_a_rejected_push_escalates(self):
        self.commit({"elsewhere.txt": "pushed from elsewhere\n"})
        git(self.workspace, "push", "-q", "origin", f"{BRANCH}:{BRANCH}")
        git(self.workspace, "reset", "-q", "--hard", "HEAD~1")
        self.write_checks()
        code, out, err = self.run_main()
        self.assert_escalated(code, out, err, "pushing", BRANCH)
        self.assertEqual(self.forge.merges, [])

    def test_s6_a_failed_forge_merge_escalates(self):
        self.forge = MergeForge(self.origin, fail={"merge_pr"})
        self.write_checks()
        code, out, err = self.run_main()
        self.assert_escalated(code, out, err, f"PR #{PR}", "merge_pr broke", merge_called=True)
        self.assertEqual(len(self.forge.merges), 1)
        self.assertEqual(self.forge.merges[0][2], self.forge.merges[0][3])

    def test_a_failed_mark_ready_escalates_before_the_merge(self):
        self.forge = MergeForge(self.origin, fail={"mark_ready"})
        self.write_checks()
        code, out, err = self.run_main()
        # The needs-human move marks the PR ready again; that failure is its warning.
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(f"{JOB}: needs-human: couldn't mark PR #{PR} ready"),
                        out)
        self.assertIn("mark PR #42 ready", err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(self.forge.merges, [])
        self.assertEqual(self.record()["stage"], "needs-human")

    # ---- scenario 7: success -------------------------------------------------

    def test_s7_success_deletes_the_remote_branch_and_cleans_up(self):
        self.write_checks()
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        self.assertEqual(self.forge.writes, [
            ("mark_ready", PR, None),
            ("merge_pr", PR, ("merge", self.forge.merges[0][2])),
            ("delete_branch", None, BRANCH),
        ])
        self.assertEqual(origin_branch(self.origin), "")
        self.assert_sc001()

    def test_s7_a_branch_the_forge_already_deleted_is_no_warning(self):
        self.forge = MergeForge(self.origin, fail={"delete_branch"})
        self.write_checks()
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        self.assertIn(("delete_branch", None, BRANCH), self.forge.writes)

    def test_a_branch_left_after_a_failed_deletion_is_a_warning(self):
        self.forge = MergeForge(self.origin, fail={"delete_branch"}, delete=False)
        self.write_checks()
        code, out, err = self.run_main()
        self.assertEqual((code, out), (0, f"{JOB}: merged PR #{PR}\n"))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(f"couldn't delete the remote branch {BRANCH}", err)
        self.assertEqual(self.record()["stage"], "merged")

    # ---- scenario 8: the PR is already merged --------------------------------

    def test_s8_an_already_merged_pr_moves_straight_to_merged(self):
        for stage in ("approve", "merging"):
            with self.subTest(stage=stage):
                if stage == "merging":
                    self.setUp()
                    self.write_record("merging")
                self.forge = MergeForge(self.origin, merged=True)
                base = git(self.main, "rev-parse", "refs/remotes/origin/main")
                self.move_base()
                code, out, err = self.run_main()
                self.assert_merged(code, out, err)
                self.assertEqual(git(self.main, "rev-parse", "refs/remotes/origin/main"), base)
                self.assertEqual(self.forge.merges, [])
                self.assertEqual(self.forge.writes, [])
                self.assertEqual([p for p in self.job_files() if "merge-checks" in p], [])
                self.assertNotEqual(origin_branch(self.origin), "")

    # ---- edge cases ----------------------------------------------------------

    def test_merge_refuses_a_job_in_any_other_stage(self):
        for stage in ("build", "gate", "review", "needs-human", "merged"):
            with self.subTest(stage=stage):
                self.write_record(stage)
                self.write_checks()
                before, files = self.text("job.json"), self.job_files()
                code, out, err = self.run_main()
                self.assertEqual((code, out), (1, ""), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertTrue(err.startswith(f"factory_ledger: {JOB}: "), err)
                self.assertIn(stage, err)
                self.assertEqual(self.text("job.json"), before)
                self.assertEqual(self.job_files(), files)
                self.assertEqual((self.forge.calls, self.forge.writes), ([], []))
                self.assert_main_untouched()

    def test_merge_refuses_an_approve_job_whose_decision_is_not_approve(self):
        (self.job_dir / "decision.md").write_bytes(b"ESCALATE\n\n## Why\nNo.\n")
        self.write_checks()
        before = self.text("job.json")
        code, out, err = self.run_main()
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("APPROVE", err)
        self.assertEqual(self.text("job.json"), before)
        self.assertEqual(self.record()["stage"], "approve")
        self.assertEqual(self.forge.writes, [])

    def test_merge_resumes_a_merging_job(self):
        self.write_record("merging")
        self.set_checks(MUST_NOT_RUN)
        self.main_before = self.main_state()
        self.write_checks()
        code, out, err = self.run_main()
        self.assert_merged(code, out, err)
        self.assert_sc001()

    def test_merge_by_issue_number(self):
        self.write_checks()
        code, out, err = self.run_main("merge", str(ISSUE))
        self.assert_merged(code, out, err)

    def test_an_invalid_merge_method_is_refused_before_merging(self):
        self.set_local(merge_method="fast-forward")
        self.write_checks()
        before, files = self.text("job.json"), self.job_files()
        code, out, err = self.run_main()
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("merge_method", err)
        self.assertIn("fast-forward", err)
        self.assertEqual((self.text("job.json"), self.job_files()), (before, files))
        self.assertEqual((self.forge.calls, self.forge.writes), ([], []))

    def test_other_refusals_before_merging(self):
        cases = (
            ("no PR", lambda: self.write_record("approve", pr=None), "PR"),
            ("no label", lambda: self.set_local(labels={"needs_human": ""}), "needs_human"),
            ("no workspace", lambda: self.write_record("approve", workspace="nowhere"),
             "does not exist"),
        )
        for name, prepare, phrase in cases:
            with self.subTest(case=name):
                self.write_record("approve")
                self.local.unlink(missing_ok=True)
                prepare()
                before = self.text("job.json")
                code, out, err = self.run_main()
                self.assertEqual((code, out), (1, ""), err)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(phrase, err)
                self.assertEqual(self.text("job.json"), before)
                self.assertEqual((self.forge.calls, self.forge.writes), ([], []))

    def test_an_unknown_job_is_a_usage_error(self):
        code, out, err = self.run_main("merge", "999-nobody")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_other_methods_reach_the_forge(self):
        for method in ("squash", "rebase"):
            with self.subTest(method=method):
                self.setUp()
                self.set_local(merge_method=method)
                self.write_checks()
                code, out, err = self.run_main()
                self.assert_merged(code, out, err)
                self.assertEqual(self.forge.merges[0][1], method)

    # ---- plain moves ---------------------------------------------------------

    def test_plain_move_to_merging_names_merge(self):
        before = self.text("job.json")
        code, out, err = self.run_main("move", JOB, "merging")
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("factory_ledger.py merge", err)
        self.assertEqual(self.text("job.json"), before)

    def test_plain_move_from_merging_to_needs_human_names_merge(self):
        self.write_record("merging")
        before = self.text("job.json")
        code, out, err = self.run_main("move", JOB, "needs-human")
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn("factory_ledger.py merge", err)
        self.assertEqual(self.text("job.json"), before)
        self.assertFalse((self.job_dir / "decision.md").read_bytes().startswith(b"ESCALATE"))
        self.assertEqual(self.forge.writes, [])


class MergePrTest(unittest.TestCase):
    """Forge.merge_pr through a fake runner (SC-001)."""

    def runner(self, replies):
        calls = []

        def run(args, cwd, stdin=None):
            calls.append((args, cwd, stdin))
            return replies.pop(0)

        return run, calls

    def test_merge_pr_arguments(self):
        for method, flag in (("merge", "--merge"), ("squash", "--squash"),
                             ("rebase", "--rebase")):
            with self.subTest(method=method):
                run, calls = self.runner([(0, "", "")])
                factory_forge.Forge(run).merge_pr("/work", PR, method, SHA)
                self.assertEqual(calls, [(["gh", "pr", "merge", str(PR), flag,
                                           "--match-head-commit", SHA], "/work", None)])
                self.assertFalse(any("delete" in arg for arg in calls[0][0]))

    def test_a_failed_merge_is_one_line(self):
        run, _ = self.runner([(1, "", "X Pull request is not mergeable:\nthe head moved\n")])
        with self.assertRaises(factory_forge.ForgeError) as caught:
            factory_forge.Forge(run).merge_pr("/work", PR, "merge", SHA)
        self.assertEqual(len(str(caught.exception).splitlines()), 1)
        self.assertIn("not mergeable", str(caught.exception))

    def test_bad_method_or_head_never_reaches_the_runner(self):
        for method, head in (("fast-forward", SHA), ("merge", "--delete-branch"),
                             ("merge", "HEAD")):
            with self.subTest(method=method, head=head):
                run, calls = self.runner([])
                with self.assertRaises(factory_forge.ForgeError):
                    factory_forge.Forge(run).merge_pr("/work", PR, method, head)
                self.assertEqual(calls, [])


class DocsTest(unittest.TestCase):
    def test_agents_md_lists_the_merge_command(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("factory_ledger.py merge <job>", agents)

    def test_docstrings_describe_merge(self):
        for phrase in ("merge", "merge-checks.md", "factory_ledger.py merge <job>"):
            self.assertIn(phrase, factory_ledger.__doc__)
        self.assertIn("merge-checks.md", factory_gate.__doc__)
        self.assertIn("match-head-commit", factory_forge.__doc__)

    def test_adr_0029_records_the_choices(self):
        path = ROOT / "docs" / "decisions" / "0029-merge.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("merge-checks.md", "exit", "skip", "--match-head-commit",
                       "delete", "import", "lock"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
