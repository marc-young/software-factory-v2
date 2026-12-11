"""Tests for the shared git fixture helpers in tests/repo_template.py.

Each test gets a copy of a bare origin, a clone of it and a linked worktree,
built once for the class; the tests check that a copy reaches only its own
repositories and keeps git's automatic maintenance off. Everything is in
temporary folders.
"""

import sys

sys.dont_write_bytecode = True

import tempfile
import unittest
from pathlib import Path

from tests.repo_template import from_template, no_maintenance, run_git, stage_index
from tests.test_ledger_create import git


class RepoTemplateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        from_template(self, self.make_repos)

    def make_repos(self):
        self.origin = self.dir / "origin.git"
        self.main = self.dir / "main"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        no_maintenance(self.origin)
        git(self.dir, "clone", "-q", "-c", "core.autocrlf=false", str(self.origin),
            str(self.main))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("commit.gpgsign", "false")):
            git(self.main, "config", key, value)
        no_maintenance(self.main)
        git(self.main, "commit", "-q", "--allow-empty", "-m", "Base")
        git(self.main, "push", "-q", "origin", "main")
        self.workspace = self.main / ".worktrees" / "job"
        git(self.main, "worktree", "add", "-q", "-b", "job", str(self.workspace), "origin/main")
        self.base = git(self.main, "rev-parse", "HEAD")

    def template(self):
        return type(self)._repo_templates[()][0]

    def test_paths_and_attributes_point_at_the_tests_folder(self):
        self.assertNotEqual(self.template(), self.dir)
        for path in (self.origin, self.main, self.workspace):
            self.assertTrue(path.is_relative_to(self.dir), path)
            self.assertTrue(path.is_dir(), path)
        self.assertEqual(git(self.main, "remote", "get-url", "origin"), str(self.origin))
        common = Path(git(self.workspace, "rev-parse", "--path-format=absolute",
                          "--git-common-dir")).resolve()
        self.assertEqual(common, (self.main / ".git").resolve())
        listed = git(self.main, "worktree", "list", "--porcelain")
        self.assertIn(f"worktree {self.workspace.as_posix()}", listed)
        self.assertEqual(git(self.workspace, "rev-parse", "HEAD"), self.base)
        self.assertEqual(git(self.workspace, "status", "--porcelain"), "")

    def test_a_change_in_the_copy_leaves_the_template_alone(self):
        (self.workspace / "feature.txt").write_bytes(b"feature\n")
        git(self.workspace, "add", "feature.txt")
        git(self.workspace, "commit", "-q", "-m", "Feature")
        git(self.workspace, "push", "-q", "origin", "job")
        self.assertEqual(git(self.origin, "for-each-ref", "--format=%(refname)"),
                         "refs/heads/job\nrefs/heads/main")
        template = self.template()
        self.assertEqual(git(template / "origin.git", "for-each-ref", "--format=%(refname)"),
                         "refs/heads/main")
        self.assertFalse((template / "main" / ".worktrees" / "job" / "feature.txt").exists())

    def test_the_copies_run_no_automatic_maintenance(self):
        for repo in (self.origin, self.main, self.workspace):
            self.assertEqual(git(repo, "config", "--get", "maintenance.auto"), "false", repo)
            self.assertEqual(git(repo, "config", "--get", "receive.autogc"), "false", repo)

    def test_stage_index_records_paths_and_modes_as_given(self):
        files = {"run.sh": (b"#!/bin/sh\n", "100755"), "a dir/x.txt": (b"x\r\n", "100644"),
                 "link": (b"run.sh", "120000")}
        stage_index(self.main, files)
        staged = git(self.main, "ls-files", "-s").splitlines()
        self.assertEqual(sorted(line.split(" ")[0] + " " + line.split("\t")[1]
                                for line in staged),
                         ["100644 a dir/x.txt", "100755 run.sh", "120000 link"])
        for line in staged:
            sha, name = line.split(" ")[1], line.split("\t")[1]
            self.assertEqual(run_git(self.main, ["cat-file", "blob", sha], None), files[name][0])


if __name__ == "__main__":
    unittest.main()
