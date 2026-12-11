"""Tests for job workspaces: the reset, the ignore entry and cleanup (spec 004).

Every test gets a temporary bare origin, a main checkout cloned from it with
factory/jobs/ inside, a configuration and a hosts folder, and creates jobs with
a fake forge. The repositories are built once per class and copied into each
test's folder (tests/repo_template.py). An unremovable workspace is simulated by substituting the
Ledger's git runner. Nothing touches the product's jobs folder, the real forge
or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_forge
import factory_ledger
from tests.repo_template import from_template, no_maintenance
from tests.test_ledger_create import (AUTHOR, CONFIG, HOST, OPERATOR, STRANGER, STRANGER_TEXT,
                                      FakeForge, comment, git)

ROUTED = {"code": {"tier": "medium", "model": "model-b"}}
BUSY = "fatal: cannot remove the worktree: Device or resource busy"


def git_code(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True).returncode


def failing_git(*names):
    """The Ledger's git runner, except that commands starting with names fail."""
    real = factory_ledger.git

    def run(workspace, *args, check=True):
        if args[:len(names)] == names:
            error = factory_ledger.Refusal(f"git {args[0]} failed in {workspace}: {BUSY}")
            error.detail = BUSY
            raise error
        return real(workspace, *args, check=check)

    return run


class WorkspacesTest(unittest.TestCase):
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
        self.local = self.dir / "config.local.json"
        from_template(self, self.make_repos)
        self.jobs = self.main / "factory" / "jobs"
        self.jobs.mkdir(parents=True)

    # ---- fixtures --------------------------------------------------------

    def configure(self, repo):
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(repo, "config", key, value)
        no_maintenance(repo)

    def make_repos(self):
        """A bare origin with one commit on main, and the main checkout cloned from it."""
        self.origin = self.dir / "origin.git"
        seed = self.dir / "seed"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        no_maintenance(self.origin)
        git(self.dir, "init", "-q", "-b", "main", str(seed))
        self.configure(seed)
        (seed / "README.md").write_bytes(b"base\n")
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "Base")
        git(seed, "remote", "add", "origin", str(self.origin))
        git(seed, "push", "-q", "origin", "main")
        self.seed = seed
        self.main = self.dir / "main"
        # The checkout's line endings must match the commit before status is compared.
        git(self.dir, "clone", "-q", "-c", "core.autocrlf=false", str(self.origin),
            str(self.main))
        self.configure(self.main)

    def push_to_origin(self, name):
        """Push a new commit to the origin's main; return it."""
        (self.seed / name).write_bytes(b"new\n")
        git(self.seed, "add", name)
        git(self.seed, "commit", "-q", "-m", f"Add {name}")
        git(self.seed, "push", "-q", "origin", "main")
        return git(self.origin, "rev-parse", "main")

    def run_main(self, *argv, jobs=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs if jobs is None else jobs,
            shipped_path=self.shipped, local_path=self.local, hosts_dir=self.hosts,
            forge=self.forge, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def create(self, issue=12, title="Add a dark mode toggle!"):
        self.forge = FakeForge(issue={"title": title})
        code, out, err = self.run_main("create", str(issue))
        self.assertEqual((code, err), (0, ""))
        return out.split(":")[0]

    def record(self, job):
        return json.loads((self.jobs / job / "job.json").read_bytes())

    def set_stage(self, job, stage, **fields):
        record = dict(self.record(job), stage=stage, **fields)
        (self.jobs / job / "job.json").write_text(json.dumps(record), encoding="utf-8")

    def write_intake(self, job, decision):
        (self.jobs / job / "intake.md").write_bytes(f"DECISION: {decision}\n\nbody\n".encode())

    def workspace(self, job):
        return self.main / ".worktrees" / job

    def worktree_paths(self):
        out = git(self.main, "worktree", "list", "--porcelain")
        return [Path(line[len("worktree "):]).resolve() for line in out.splitlines()
                if line.startswith("worktree ")]

    def has_branch(self, branch):
        return git_code(self.main, "rev-parse", "-q", "--verify", f"refs/heads/{branch}") == 0

    def exclude(self):
        return self.main / ".git" / "info" / "exclude"

    # ---- story 1 scenario 2: the reset -------------------------------------

    def test_reset_moves(self):
        self.assertIn(("intake", "spec"), factory_ledger.RESET_MOVES)
        self.assertIn(("needs-info", "intake"), factory_ledger.RESET_MOVES)
        self.assertEqual(len(factory_ledger.RESET_MOVES), 2)

    def test_intake_to_spec_resets_the_workspace_to_the_fresh_origin_base(self):
        job = self.create()
        local_main = git(self.main, "rev-parse", "main")
        fresh = self.push_to_origin("new.txt")
        self.write_intake(job, "ACCEPT")
        factory_ledger.record_routing(self.jobs, job, ROUTED)
        code, out, err = self.run_main("move", job, "spec")
        self.assertEqual((code, out, err), (0, f"{job}: spec (round 0)\n", ""))
        workspace = self.workspace(job)
        self.assertEqual(git(workspace, "rev-parse", "HEAD"), fresh)
        self.assertEqual(git(workspace, "symbolic-ref", "--short", "HEAD"), f"factory/{job}")
        self.assertEqual(git(self.main, "rev-parse", "main"), local_main)
        self.assertEqual(self.record(job)["stage"], "spec")

    # ---- 002 FR-004 and 003 US3-2: needs-info -> intake ------------------------

    def needs_info_job(self, job=None, body="Which toggle?"):
        job = job or self.create()
        (self.jobs / job / "intake.md").write_bytes(
            f"DECISION: NEEDS-INFO\nRISK: low\n\n## Questions\n{body}\n".encode())
        code, out, err = self.run_main("move", job, "needs-info")
        self.assertEqual((code, out, err), (0, f"{job}: needs-info (round 0)\n", ""))
        self.assertEqual(self.forge.writes[-1], ("add_label", 12, "factory:needs-info"))
        return job

    def returned(self, job):
        code, out, err = self.run_main("move", job, "intake")
        self.assertEqual((code, out, err), (0, f"{job}: intake (round 0)\n", ""))
        self.assertEqual(self.forge.writes, [("remove_label", 12, "factory:needs-info")])
        self.assertEqual(self.record(job)["stage"], "intake")

    def test_needs_info_returns_to_intake_with_a_fresh_snapshot_and_workspace(self):
        job = self.needs_info_job()
        first = (self.jobs / job / "intake.md").read_bytes()
        fresh = self.push_to_origin("new.txt")
        factory = f"{factory_forge.MARKER}\n### Factory intake: NEEDS-INFO\n\nWhich toggle?"
        self.forge = FakeForge(issue={"title": "Add a dark mode toggle!"}, comments=[
            comment(OPERATOR, factory, "2026-11-30T10:00:00Z"),
            comment(AUTHOR, "The dark one, please.", "2026-11-30T11:00:00Z"),
            comment(STRANGER, STRANGER_TEXT, "2026-11-30T12:00:00Z"),
        ])
        self.returned(job)
        folder = self.jobs / job
        self.assertFalse((folder / "intake.md").exists())
        self.assertEqual((folder / "intake-1.md").read_bytes(), first)
        snapshot = (folder / "issue.md").read_text(encoding="utf-8")
        self.assertIn("### @dana at 2026-11-30T11:00:00Z", snapshot)
        self.assertIn("> The dark one, please.", snapshot)
        self.assertIn("### factory at 2026-11-30T10:00:00Z", snapshot)
        self.assertIn("> ### Factory intake: NEEDS-INFO", snapshot)
        self.assertNotIn(STRANGER_TEXT, snapshot)
        self.assertNotIn(STRANGER, snapshot)
        self.assertNotIn(factory_forge.MARKER, snapshot)
        self.assertEqual(git(self.workspace(job), "rev-parse", "HEAD"), fresh)
        self.assertEqual(git(self.workspace(job), "symbolic-ref", "--short", "HEAD"),
                         f"factory/{job}")

        self.needs_info_job(job, body="Light or dark?")
        second = (folder / "intake.md").read_bytes()
        self.forge = FakeForge()
        self.returned(job)
        self.assertEqual((folder / "intake-1.md").read_bytes(), first)
        self.assertEqual((folder / "intake-2.md").read_bytes(), second)
        self.assertFalse((folder / "intake.md").exists())

    def assert_return_refused(self, job, *phrases):
        folder = self.jobs / job
        before = {name: (folder / name).read_bytes() for name in ("intake.md", "issue.md")}
        head = git(self.workspace(job), "rev-parse", "HEAD")
        remote = git(self.main, "rev-parse", "refs/remotes/origin/main")
        self.push_to_origin(f"new-{len(list(self.seed.iterdir()))}.txt")
        self.assert_refused(job, "intake", *phrases)
        for name, data in before.items():
            self.assertEqual((folder / name).read_bytes(), data)
        self.assertFalse((folder / "intake-1.md").exists())
        self.assertEqual(self.forge.writes, [])
        self.assertEqual(git(self.workspace(job), "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.main, "rev-parse", "refs/remotes/origin/main"), remote)

    def test_needs_info_return_needs_a_free_slot(self):
        job = self.needs_info_job()
        self.shipped.write_text(json.dumps(dict(CONFIG, concurrency=1)), encoding="utf-8")
        busy = self.jobs / "009-busy"
        busy.mkdir()
        (busy / "job.json").write_text(json.dumps({"id": "009-busy", "issue": 13,
                                                   "stage": "build"}), encoding="utf-8")
        self.forge = FakeForge()
        self.assert_return_refused(job, "no free slot", "1 running", "concurrency 1")
        self.assertEqual(self.forge.calls, [])

    def test_needs_info_return_refuses_on_a_forge_read_error(self):
        job = self.needs_info_job()
        for name in ("issue", "operator", "issue_comments"):
            with self.subTest(name=name):
                self.forge = FakeForge(fail=name)
                self.assert_return_refused(job, f"{name} broke")

    def assert_refused(self, job, stage, *phrases):
        before = (self.jobs / job / "job.json").read_bytes()
        code, out, err = self.run_main("move", job, stage)
        self.assertEqual((code, out), (1, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual((self.jobs / job / "job.json").read_bytes(), before)
        return err

    def accepted_job(self):
        job = self.create()
        self.write_intake(job, "ACCEPT")
        factory_ledger.record_routing(self.jobs, job, ROUTED)
        return job

    def test_reset_refuses_when_the_fetch_fails(self):
        job = self.accepted_job()
        self.push_to_origin("new.txt")
        head = git(self.workspace(job), "rev-parse", "HEAD")
        git(self.main, "remote", "set-url", "origin", str(self.dir / "missing.git"))
        self.assert_refused(job, "spec", "fetch")
        self.assertEqual(git(self.workspace(job), "rev-parse", "HEAD"), head)

    def test_reset_refuses_when_the_workspace_is_missing(self):
        job = self.accepted_job()
        shutil.rmtree(self.workspace(job))
        err = self.assert_refused(job, "spec", "does not exist", self.workspace(job).as_posix())
        self.assertNotIn("\\", err)

    def test_reset_refuses_another_branch_and_leaves_it(self):
        job = self.accepted_job()
        git(self.workspace(job), "checkout", "-q", "-b", "other")
        other = git(self.main, "rev-parse", "other")
        self.push_to_origin("new.txt")
        err = self.assert_refused(job, "spec", "branch other", f"must be on factory/{job}")
        self.assertNotIn("\\", err)
        self.assertEqual(git(self.main, "rev-parse", "other"), other)
        self.assertEqual(git(self.workspace(job), "rev-parse", "HEAD"), other)

    # ---- story 1 scenario 4: the workspace folder is ignored ---------------

    def test_create_makes_git_ignore_the_workspace_folder(self):
        job = self.create()
        status = git(self.main, "status", "--porcelain", "--untracked-files=all")
        self.assertNotIn(".worktrees", status)
        self.assertEqual(git_code(self.main, "check-ignore", "-q", f".worktrees/{job}"), 0)
        self.assertNotIn("\\", self.record(job)["workspace"])
        self.set_stage(job, "rejected")
        self.create(13, "Second job")
        lines = self.exclude().read_bytes().split(b"\n")
        self.assertEqual(lines.count(b"/.worktrees/"), 1)
        self.assertNotIn(b"\r", self.exclude().read_bytes())

    def test_exclude_without_a_final_newline_gets_one(self):
        self.exclude().write_bytes(b"# local\n*.tmp")
        self.create()
        self.assertEqual(self.exclude().read_bytes(), b"# local\n*.tmp\n/.worktrees/\n")

    def test_a_tracked_ignore_entry_leaves_the_exclude_file_alone(self):
        (self.main / ".gitignore").write_bytes(b"/.worktrees/\n")
        git(self.main, "add", ".gitignore")
        git(self.main, "commit", "-q", "-m", "Ignore workspaces")
        before = self.exclude().read_bytes()
        self.create()
        self.assertEqual(self.exclude().read_bytes(), before)
        self.assertEqual(git(self.main, "status", "--porcelain", "--untracked-files=no"), "")

    def test_a_failed_ignore_step_leaves_nothing(self):
        for names in (("check-ignore",), ("rev-parse", "--git-path")):
            with self.subTest(names=names):
                self.forge = FakeForge()
                with mock.patch.object(factory_ledger, "git", failing_git(*names)):
                    code, out, err = self.run_main("create", "12")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(list(self.jobs.iterdir()), [])
                self.assertEqual(git(self.main, "branch", "--list", "factory/*"), "")
                self.assertEqual(len(self.worktree_paths()), 1)

    # ---- story 2 scenario 1: cleanup of a registered workspace --------------

    def test_cleanup_force_removes_the_workspace_and_deletes_the_branch(self):
        job = self.create()
        (self.workspace(job) / "draft.txt").write_bytes(b"uncommitted\n")
        self.set_stage(job, "rejected")
        self.assertIsNone(factory_ledger.cleanup(self.main, job))
        self.assertFalse(self.workspace(job).exists())
        self.assertEqual(self.worktree_paths(), [self.main])
        self.assertFalse(self.has_branch(f"factory/{job}"))

    def test_cleanup_prunes_a_stale_registration(self):
        job = self.create()
        shutil.rmtree(self.workspace(job))
        self.assertIsNone(factory_ledger.cleanup(self.main, job))
        self.assertEqual(self.worktree_paths(), [self.main])
        self.assertFalse(self.has_branch(f"factory/{job}"))

    def test_cleanup_touches_only_the_jobs_own_worktree_and_branch(self):
        job = self.create()
        self.set_stage(job, "rejected", workspace=self.main.as_posix())
        other = self.create(13, "Other job")
        other_head = git(self.workspace(other), "rev-parse", "HEAD")
        (self.workspace(other) / "work.txt").write_bytes(b"work\n")
        main_head = git(self.main, "rev-parse", "main")
        main_status = git(self.main, "status", "--porcelain", "--untracked-files=all")
        self.assertIsNone(factory_ledger.cleanup(self.main, job))
        self.assertFalse(self.workspace(job).exists())
        self.assertEqual((self.workspace(other) / "work.txt").read_bytes(), b"work\n")
        self.assertEqual(self.worktree_paths(), [self.main, self.workspace(other)])
        self.assertEqual(git(self.main, "rev-parse", f"factory/{other}"), other_head)
        self.assertEqual(git(self.main, "rev-parse", "main"), main_head)
        self.assertEqual(git(self.main, "status", "--porcelain", "--untracked-files=all"),
                         main_status)
        self.assertTrue((self.main / "README.md").is_file())

    # ---- story 2 scenario 2: an unremovable workspace never blocks -----------

    def test_unremovable_workspace_warns_and_the_next_run_retries(self):
        job = self.create()
        self.write_intake(job, "REJECT")
        path = self.workspace(job).as_posix()
        with mock.patch.object(factory_ledger, "git", failing_git("worktree", "remove")):
            code, out, err = self.run_main("move", job, "rejected")
        self.assertEqual((code, out), (0, f"{job}: rejected (round 0)\n"))
        record = self.record(job)
        self.assertEqual(record["stage"], "rejected")
        self.assertIsNotNone(record["ended_at"])
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_ledger: "), err)
        self.assertIn(f"couldn't remove worktree {path} ({BUSY})", err)
        for word in ("terminal", "editor", "file browser"):
            self.assertIn(word, err)
        self.assertNotIn("\\", err)

        with mock.patch.object(factory_ledger, "git", failing_git("worktree", "remove")):
            code, out, again = self.run_main("cleanup")
        self.assertEqual((code, out, again), (0, "", err))
        self.assertTrue(self.workspace(job).is_dir())
        self.assertTrue(self.has_branch(f"factory/{job}"))

        code, out, err = self.run_main("cleanup")
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertFalse(self.workspace(job).exists())
        self.assertFalse(self.has_branch(f"factory/{job}"))

    # ---- FR-003: cleanup never raises ----------------------------------------

    def test_cleanup_never_raises(self):
        job = self.create()
        self.write_intake(job, "REJECT")
        for error in (OSError(5, "Input/output error"), factory_ledger.Refusal("broken")):
            with self.subTest(error=error):
                with mock.patch.object(factory_ledger, "git", side_effect=error):
                    warning = factory_ledger.cleanup(self.main, job)
                self.assertIsInstance(warning, str)
                self.assertEqual(len(warning.splitlines()), 1)
        with mock.patch.object(factory_ledger, "git", side_effect=OSError(5, "I/O error")):
            code, out, err = self.run_main("move", job, "rejected")
        self.assertEqual((code, out), (0, f"{job}: rejected (round 0)\n"))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.record(job)["stage"], "rejected")

    # ---- story 2 scenario 3: an unregistered folder ----------------------------

    def test_an_empty_unregistered_folder_is_deleted_quietly(self):
        path = self.workspace("005-gone")
        path.mkdir(parents=True)
        self.assertIsNone(factory_ledger.cleanup(self.main, "005-gone"))
        self.assertFalse(path.exists())

    def test_a_non_empty_unregistered_folder_is_kept_with_a_warning(self):
        path = self.workspace("005-kept")
        path.mkdir(parents=True)
        (path / "keep.txt").write_bytes(b"keep\n")
        warning = factory_ledger.cleanup(self.main, "005-kept")
        self.assertEqual(len(warning.splitlines()), 1)
        self.assertIn(path.as_posix(), warning)
        self.assertIn("not a registered worktree", warning)
        self.assertIn("not empty", warning)
        self.assertNotIn("\\", warning)
        self.assertEqual(sorted(p.name for p in path.iterdir()), ["keep.txt"])
        self.assertEqual((path / "keep.txt").read_bytes(), b"keep\n")

    def test_nothing_to_clean_up_does_nothing(self):
        self.assertIsNone(factory_ledger.cleanup(self.main, "005-none"))
        plain = self.dir / "plain"
        plain.mkdir()
        self.assertIsNone(factory_ledger.cleanup(plain, "005-none"))
        self.assertEqual(list(plain.iterdir()), [])

    # ---- FR-004 and SC-001: the sweep ------------------------------------------

    def test_sweep_cleans_every_terminal_job_and_nothing_else(self):
        merged = self.create(12, "Merged job")
        self.set_stage(merged, "merged")
        rejected = self.create(13, "Rejected job")
        self.set_stage(rejected, "rejected")
        running = self.create(14, "Running job")
        self.set_stage(running, "spec")
        head = git(self.workspace(running), "rev-parse", "HEAD")
        broken = self.jobs / "009-broken"
        broken.mkdir()
        (broken / "job.json").write_bytes(b"{not json")

        code, out, err = self.run_main("cleanup")
        self.assertEqual((code, out, err), (0, "", ""))
        for job in (merged, rejected):
            self.assertFalse(self.workspace(job).exists())
            self.assertFalse(self.has_branch(f"factory/{job}"))
        self.assertEqual(git(self.workspace(running), "rev-parse", "HEAD"), head)
        self.assertEqual(self.worktree_paths(), [self.main, self.workspace(running)])
        self.assertTrue(self.has_branch(f"factory/{running}"))

    def test_sweep_without_a_jobs_folder_and_its_usage(self):
        self.forge = FakeForge()
        code, out, err = self.run_main("cleanup", jobs=self.dir / "none" / "factory" / "jobs")
        self.assertEqual((code, out, err), (0, "", ""))
        code, out, err = self.run_main("cleanup", "x")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(self.forge.calls, [])


class DocsTest(unittest.TestCase):
    def test_agents_md_docstring_and_adr(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("factory_ledger.py cleanup", agents)
        self.assertIn("cleanup", factory_ledger.__doc__)
        path = ROOT / "docs" / "decisions" / "0018-job-workspaces.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in (".worktrees/", "info/exclude", "couldn't remove worktree"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
