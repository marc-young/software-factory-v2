"""Tests for the updater: merge a newer upstream on a branch (spec 021 User Story 1).

Every test gets, in a temporary folder, an upstream repository whose commits
are made through its index (so modes and odd paths are exact), a project
repository with a bare origin, a hosts folder with a fake adapter and
temporary configs. The empty repositories are built once per class and
copied into each test's folder (tests/repo_template.py). The project fetches
the upstream by path. The update issue and PR go to a fake forge. Nothing
touches this checkout's files, the real forge or the network.

UpdateFixture holds the fixture; test_update_steps and test_update_applied
(User Story 2) and test_update_check (User Story 3) use it too.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_forge
import factory_gate
import factory_hosts
import factory_update
from tests.repo_template import from_template, no_maintenance, stage_index
from tests.test_ledger_create import CONFIG, HOST, git

HOST_FOLDER = ".fake-host"
PERMISSIONS = "perms.json"
PERMS_PATH = f"{HOST_FOLDER}/{PERMISSIONS}"
PIN = "factory/UPSTREAM"
MANIFEST = "factory/manifest.txt"
CHANGELOG = "CHANGELOG.md"
GITIGNORE = ".gitignore"
CLI = factory_forge.FORGE_CLI


def entry(pr, manual=(), applied=()):
    """A changelog entry; applied is [(kind, value)] or raw lines."""
    text = f"## #{pr}: Change {pr}\n"
    if manual:
        text += "\n### Manual steps\n" + "".join(f"- {step}\n" for step in manual)
    if applied:
        text += "\n### Applied steps\n" + "".join(
            step if isinstance(step, str) else f"- {step[0]} `{step[1]}`\n" for step in applied)
    return text + "\n"


def changelog(*entries):
    return "# Changelog\n\n" + "".join(entries)


def git_bytes(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout


def configure(repo):
    for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    no_maintenance(repo)


class FakeForge:
    """Stands in for the forge client: records every call, never sets a label."""

    def __init__(self, issues=(), fail=None):
        self.listed = [dict(issue) for issue in issues]
        self.fail = fail
        self.calls = []
        self.created = []
        self.prs = []

    def _call(self, name, *args):
        self.calls.append((name,) + args)
        if self.fail == name:
            raise factory_forge.ForgeError(f"{name} failed: broke")

    def issues(self, cwd, state):
        self._call("issues", state)
        return [dict(issue) for issue in self.listed]

    def create_issue(self, cwd, title, body):
        self._call("create_issue", title)
        self.created.append((title, body))
        return {"number": 77, "url": "https://forge.example/o/r/issues/77"}

    def create_pr(self, cwd, base, head, title, body):
        self._call("create_pr", base, head, title)
        self.prs.append({"base": base, "head": head, "title": title, "body": body})
        return {"number": 88, "url": "https://forge.example/o/r/pull/88"}


def text_and_mode(value):
    text, mode = value if isinstance(value, tuple) else (value, "100644")
    return (text if isinstance(text, bytes) else text.encode()), mode


class UpdateFixture(unittest.TestCase):
    """The updater tests' fixture and helpers; it holds no test."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(json.dumps({
            "name": HOST, "usage_categories": ["input"],
            "render": {"host_folder": HOST_FOLDER, "permissions_path": PERMISSIONS},
        }), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        from_template(self, self.make_repos)

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
        """The upstream, a bare origin and the project with origin as its remote."""
        self.upstream = self.make_repo("upstream")
        self.origin = self.dir / "origin.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        no_maintenance(self.origin)
        self.project = self.make_repo("project")
        git(self.project, "remote", "add", "origin", str(self.origin))

    def make_repo(self, name):
        repo = self.dir / name
        git(self.dir, "init", "-q", "-b", "main", str(repo))
        configure(repo)
        return repo

    def commit_index(self, repo, files=None, manifest=None, remove=(), message="Upstream"):
        """Commit {path: text or (text, mode)} and the manifest through the index only."""
        files = dict(files or {})
        if manifest is not None:
            files["factory/manifest.txt"] = "".join(f"{entry}\n" for entry in manifest)
        stage_index(repo, {name: text_and_mode(value) for name, value in files.items()})
        if remove:
            git(repo, "update-index", "--force-remove", "--", *remove)
        git(repo, "commit", "-q", "--allow-empty", "-m", message)
        return git(repo, "rev-parse", "HEAD")

    def upstream_commit(self, files=None, manifest=None, remove=()):
        return self.commit_index(self.upstream, files, manifest, remove)

    def project_commit(self, files=None, remove=(), message="Project"):
        """Write {path: text or (text, mode)} into the project's tree and commit it."""
        chmod = {"+x": [], "-x": []}
        for name, value in dict(files or {}).items():
            text, mode = text_and_mode(value)
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text)
            if os.name != "nt":
                os.chmod(path, 0o755 if mode == "100755" else 0o644)
            chmod["+x" if mode == "100755" else "-x"].append(name)
        for flag, names in chmod.items():
            if names:
                git(self.project, "add", f"--chmod={flag}", "--", *names)
        for name in remove:
            git(self.project, "rm", "-q", "--", name)
        git(self.project, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.project, "rev-parse", "HEAD")

    def scenario(self, base_files, base_manifest, new_files=None, new_manifest=None,
                 project=None, project_remove=(), new_remove=()):
        """Base upstream commit, the project installed from it and tailored, the new commit."""
        base = self.upstream_commit(base_files, base_manifest)
        files = dict(base_files)
        files[PIN] = f"{base}\n"
        files.update(project or {})
        for name in project_remove:
            files.pop(name, None)
        self.project_commit(files, message="Install")
        git(self.project, "push", "-q", "origin", "main")
        new = self.upstream_commit(new_files, new_manifest, new_remove)
        return base, new

    def log_scenario(self, base_log, new_log, project=None, base_files=None, new_files=None,
                     project_remove=()):
        """Base upstream with base_log (None: no changelog), the project installed from it
        and tailored, then the new upstream commit with new_log and new_files."""
        base_files = dict(base_files or {"factory/a.txt": "a\n"})
        manifest = None if MANIFEST in base_files else list(base_files)
        upstream = dict(base_files)
        if base_log is not None:
            upstream[CHANGELOG] = base_log
        base = self.upstream_commit(upstream, manifest)
        files = dict(base_files)
        files[PIN] = f"{base}\n"
        files.update(project or {})
        for name in project_remove:
            files.pop(name, None)
        self.project_commit(files, message="Install")
        git(self.project, "push", "-q", "origin", "main")
        new = dict(new_files or {})
        if new_log is not None:
            new[CHANGELOG] = new_log
        return base, self.upstream_commit(new)

    def run_applied(self, settings, entries, gitignore=None, **kwargs):
        """The project's settings (None: none) and .gitignore; upstream adds entries."""
        project = {}
        if settings is not None:
            project[PERMS_PATH] = settings
        if gitignore is not None:
            project[GITIGNORE] = gitignore
        _, new = self.log_scenario(kwargs.pop("base_log", None), changelog(*entries),
                                   project=project, **kwargs)
        self.old_head = git(self.project, "rev-parse", "HEAD")
        return new, self.run_update()

    def assert_refused(self, code, lines, err, before, expected):
        self.assertEqual((code, lines), (2, []), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(expected, err)
        self.assertEqual(git(self.project, "for-each-ref", "refs/heads/factory-update"), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def run_update(self, *args, cwd=None, forge=None, upstream=True):
        """(exit code, stdout lines, stderr text); --from is the upstream unless given.

        With upstream false, no --from is added, so the configuration decides.
        """
        argv = list(args)
        if upstream and not any(a == "--from" or a.startswith("--from=") for a in argv):
            argv += ["--from", str(self.upstream)]
        old_head = git(self.project, "rev-parse", "HEAD")
        out, err = io.StringIO(), io.StringIO()
        code = factory_update.main(argv, cwd=self.project if cwd is None else cwd,
                                   shipped_path=self.shipped, local_path=self.local,
                                   hosts_dir=self.hosts, out=out, err=err, forge=forge)
        lines = out.getvalue().splitlines()
        if any(line.startswith("committed ") for line in lines):
            self.assert_protected_untouched(old_head, lines)
        return code, lines, err.getvalue()

    def assert_protected_untouched(self, old_head, lines):
        """FR-001: no gate-protected path, and no project-owned path but the pin, changed.

        The permission settings may change only when an applied step added to them.
        """
        appended = any(line.startswith("applied step #") and line.endswith(f" to {PERMS_PATH}")
                       for line in lines)
        out = git(self.project, "diff", "--name-status", "--no-renames", old_head, "HEAD")
        for line in out.splitlines():
            path = line.split("\t", 1)[1]
            if path == PERMS_PATH and appended:
                continue
            self.assertFalse(factory_gate.is_factory_owned(path, PERMS_PATH), path)
            if path != PIN:
                self.assertFalse(factory_update.is_project_owned(path, PERMS_PATH), path)

    def show(self, path, ref="HEAD"):
        return git_bytes(self.project, "show", f"{ref}:{path}")

    def state(self):
        return (git(self.project, "for-each-ref", "refs/heads"),
                git(self.project, "rev-parse", "HEAD"),
                git(self.project, "status", "--porcelain"))

    def committed_line(self, new):
        short = git(self.project, "rev-parse", "--short=7", "HEAD")
        return f"committed {short} on factory-update/{new[:7]}"

    def reset_project(self):
        """Back on main, the update branch deleted."""
        branch = git(self.project, "rev-parse", "--abbrev-ref", "HEAD")
        git(self.project, "checkout", "-q", "main")
        if branch != "main":
            git(self.project, "branch", "-q", "-D", branch)


class UpdateTest(UpdateFixture):
    # ---- US1.1: the status per file -------------------------------------------

    def status_scenario(self):
        base_files = {
            "factory/updated.txt": "a\n",
            "factory/merged.txt": "1\n2\n3\n4\n5\n",
            "factory/conflict.txt": "x\n",
            "factory/config.json": "{}\n",
            "factory/same.txt": "same\n",
            f"{HOST_FOLDER}/agents/agent.md": "agent\n",
        }
        manifest = ["factory/added.txt", "factory/updated.txt", "factory/merged.txt",
                    "factory/conflict.txt", "factory/config.json", "factory/same.txt",
                    f"{HOST_FOLDER}/agents/agent.md"]
        return self.scenario(
            base_files, manifest[1:],
            new_files={"factory/added.txt": "new\n", "factory/updated.txt": "b\n",
                       "factory/merged.txt": "1\n2\n3\n4\n5x\n",
                       "factory/conflict.txt": "u\n", "factory/config.json": '{"a": 1}\n'},
            new_manifest=manifest,
            project={"factory/merged.txt": "1x\n2\n3\n4\n5\n", "factory/conflict.txt": "p\n"},
        )

    def test_status_per_file(self):
        _, new = self.status_scenario()
        config_before = (self.project / "factory/config.json").read_bytes()
        code, lines, err = self.run_update()
        self.assertEqual(err, "")
        self.assertEqual(lines, [
            "added factory/added.txt",
            "updated factory/updated.txt",
            "merged factory/merged.txt",
            "conflict factory/conflict.txt",
            "manual factory/config.json",
            self.committed_line(new),
        ])
        self.assertEqual(code, 1)
        self.assertEqual(self.show("factory/added.txt"), b"new\n")
        self.assertEqual(self.show("factory/updated.txt"), b"b\n")
        self.assertEqual(self.show("factory/merged.txt"), b"1x\n2\n3\n4\n5x\n")
        conflict = self.show("factory/conflict.txt").decode()
        self.assertIn("<<<<<<< project\np\n", conflict)
        self.assertIn(f"=======\nu\n>>>>>>> upstream {new[:7]}\n", conflict)
        self.assertEqual(self.show("factory/config.json"), b"{}\n")
        self.assertEqual((self.project / "factory/config.json").read_bytes(), config_before)
        self.assertEqual(self.show("factory/same.txt"), b"same\n")

    # ---- US1.2: files the new manifest dropped ---------------------------------

    def test_dropped_files_deleted_kept_or_manual(self):
        base_files = {"factory/gone.txt": "g\n", "factory/kept.txt": "k\n",
                      PERMS_PATH: "{}\n", "factory/absent.txt": "a\n",
                      "factory/stay.txt": "s\n"}
        self.scenario(base_files, list(base_files), new_manifest=["factory/stay.txt"],
                      project={"factory/kept.txt": "k2\n"},
                      project_remove=["factory/absent.txt"])
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[:-1], ["deleted factory/gone.txt", "kept factory/kept.txt",
                                      f"manual {PERMS_PATH}"])
        tracked = git(self.project, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
        self.assertNotIn("factory/gone.txt", tracked)
        self.assertFalse((self.project / "factory/gone.txt").exists())
        self.assertEqual(self.show("factory/kept.txt"), b"k2\n")
        self.assertEqual(self.show(PERMS_PATH), b"{}\n")
        self.assertEqual((self.project / PERMS_PATH).read_bytes(), b"{}\n")

    # ---- US1.3: exit codes ---------------------------------------------------------

    def test_conflict_exits_1_and_commits_markers(self):
        _, new = self.scenario({"factory/a.txt": "x\n"}, ["factory/a.txt"],
                               new_files={"factory/a.txt": "u\n"},
                               new_manifest=["factory/a.txt"],
                               project={"factory/a.txt": "p\n"})
        code, lines, _ = self.run_update()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["conflict factory/a.txt", self.committed_line(new)])
        self.assertEqual(git(self.project, "log", "-1", "--format=%s"),
                         f"Update factory to {new[:7]}")
        self.assertIn(b"<<<<<<< project", self.show("factory/a.txt"))
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_manual_and_updated_exit_0(self):
        self.scenario({"factory/a.txt": "a\n", "factory/config.json": "{}\n"},
                      ["factory/a.txt", "factory/config.json"],
                      new_files={"factory/a.txt": "b\n", "factory/config.json": "{\"x\": 1}\n"},
                      new_manifest=["factory/a.txt", "factory/config.json"])
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[:-1], ["updated factory/a.txt", "manual factory/config.json"])

    def test_error_exits_2(self):
        self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                      new_files={"factory/a.txt": "b\n"}, new_manifest=["factory/a.txt"])
        before = self.state()
        code, lines, err = self.run_update("--from", str(self.dir / "no-such-repo"))
        self.assertEqual(code, 2)
        self.assertEqual(lines, [])
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith("factory_update: cannot fetch main from "), err)
        self.assertEqual(self.state(), before)

    # ---- US1.4: modes and CRLF -----------------------------------------------------

    def test_executable_bit_follows_upstream(self):
        self.scenario({"factory/run.sh": "echo\n", "factory/tool.sh": ("x\n", "100755")},
                      ["factory/run.sh", "factory/tool.sh"],
                      new_files={"factory/run.sh": ("echo\n", "100755"),
                                 "factory/tool.sh": ("x\n", "100644")},
                      new_manifest=["factory/run.sh", "factory/tool.sh"])
        code, lines, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(lines[:-1], ["updated factory/run.sh", "updated factory/tool.sh"])
        self.assertTrue(git(self.project, "ls-files", "-s", "factory/run.sh").startswith("100755 "))
        self.assertTrue(git(self.project, "ls-files", "-s", "factory/tool.sh").startswith("100644 "))
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_crlf_project_copy_merges(self):
        self.scenario({"factory/doc.txt": "1\n2\n3\n4\n5\n"}, ["factory/doc.txt"],
                      new_files={"factory/doc.txt": "one\n2\n3\n4\n5\n"},
                      new_manifest=["factory/doc.txt"],
                      project={"factory/doc.txt": "1\r\n2\r\n3\r\n4\r\nfive\r\n"})
        self.assertIn(b"\r\n", self.show("factory/doc.txt"))
        code, lines, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "merged factory/doc.txt")
        self.assertEqual(self.show("factory/doc.txt"), b"one\n2\n3\n4\nfive\n")

    # ---- US1.5: refusals and already up to date -----------------------------------

    def test_refusals(self):
        _, new = self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                               new_files={"factory/a.txt": "b\n"},
                               new_manifest=["factory/a.txt"])
        cases = [
            ("dirty tree", ["notes.txt"], [], "not clean"),
            ("branch exists", [], [], "already exists"),
            ("non-hex base", [], ["--base", "zzzz"], "not 4 to 40 hex"),
            ("dash ref", [], ["--ref=-x"], "starts with -"),
            ("dash from", [], ["--from=-x"], "starts with -"),
            ("dash base", [], ["--base=-abc"], "starts with -"),
            ("refspec colon", [], ["--ref", "main:main"], "refspec"),
            ("refspec plus", [], ["--ref", "+main"], "refspec"),
            ("refspec star", [], ["--ref", "ma*n"], "refspec"),
            ("bad ref name", [], ["--ref", "bad..name"], "not a valid ref"),
        ]
        for name, untracked, args, expected in cases:
            with self.subTest(name):
                for path in untracked:
                    (self.project / path).write_bytes(b"draft\n")
                if name == "branch exists":
                    git(self.project, "branch", f"factory-update/{new[:7]}")
                before = self.state()
                code, lines, err = self.run_update(*args)
                self.assertEqual(code, 2)
                self.assertEqual(lines, [])
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(expected, err)
                self.assertEqual(self.state(), before)
                for path in untracked:
                    (self.project / path).unlink()
                if name == "branch exists":
                    git(self.project, "branch", "-q", "-D", f"factory-update/{new[:7]}")

    def test_missing_pin_refuses(self):
        self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                      new_files={"factory/a.txt": "b\n"}, new_manifest=["factory/a.txt"],
                      project_remove=[PIN])
        before = self.state()
        code, lines, err = self.run_update()
        self.assertEqual((code, lines), (2, []))
        self.assertEqual(err, f"factory_update: no upstream pin {PIN}; pass --base\n")
        self.assertEqual(self.state(), before)

    def test_already_up_to_date(self):
        base, _ = self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"])
        git(self.upstream, "reset", "-q", "--soft", base)
        before = self.state()
        code, lines, err = self.run_update("--base", base)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [f"already up to date at {base[:7]}"])
        self.assertEqual(self.state(), before)

    # ---- US1.6: unsafe manifest entries ---------------------------------------------

    def test_unsafe_new_manifest_entry_refuses(self):
        base, _ = self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"])
        cases = [
            ("absolute", "/factory/a.txt", "absolute"),
            ("backslash", "factory\\a.txt", "backslash"),
            ("drive letter", "C:/factory/a.txt", "drive letter"),
            ("empty component", "factory//a.txt", "empty, . or .. component"),
            ("dot component", "factory/./a.txt", "empty, . or .. component"),
            ("dotdot component", "factory/../a.txt", "empty, . or .. component"),
            ("inside .git", "factory/.Git/config", "inside .git"),
            ("8.3 short name", "factory/PROGRA~1/a.txt", "8.3 short name"),
            ("outside", "docs/a.txt", "outside"),
            ("project-owned", "Factory/Checks.sh", "project-owned"),
            ("project-owned pin", "factory/upstream", "project-owned"),
            ("project-owned local", "factory/local/rules.md", "project-owned"),
            ("a folder", "factory/sub", "not a regular file"),
            ("a symlink", "factory/link", "not a regular file"),
            ("missing", "factory/missing.txt", "not a regular file"),
        ]
        self.upstream_commit({"factory/sub/f.txt": "f\n", "factory/link": ("a.txt", "120000"),
                              "docs/a.txt": "d\n"})
        for name, entry, expected in cases:
            with self.subTest(name):
                self.upstream_commit(manifest=["factory/a.txt", entry])
                before = self.state()
                code, lines, err = self.run_update("--base", base)
                self.assertEqual((code, lines), (2, []))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(f"unsafe manifest entry {entry} ", err)
                self.assertIn(expected, err)
                self.assertEqual(self.state(), before)

    def test_unsafe_base_manifest_entry_is_skipped(self):
        self.scenario({"factory/a.txt": "a\n", "docs/old.txt": "d\n"},
                      ["factory/a.txt", "docs/old.txt"],
                      new_files={"factory/a.txt": "b\n"}, new_manifest=["factory/a.txt"])
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[:-1], [
            f"warning: skipped unsafe base manifest entry docs/old.txt: it is outside "
            f"{HOST_FOLDER}/ and factory/",
            "updated factory/a.txt",
        ])
        self.assertTrue(lines[-1].startswith("committed "))
        self.assertEqual(self.show("docs/old.txt"), b"d\n")

    # ---- US1.7: no manifest at base ---------------------------------------------------

    def test_no_base_manifest_deletes_nothing(self):
        base, _ = self.scenario({"factory/old.txt": "o\n"}, None,
                                new_files={"factory/new.txt": "n\n"},
                                new_manifest=["factory/new.txt"])
        code, lines, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(lines[:-1], ["added factory/new.txt",
                                      f"no manifest at base {base[:7]}: nothing deleted"])
        self.assertEqual(self.show("factory/old.txt"), b"o\n")

    # ---- FR-001, FR-002: gate-protected and project-owned files ------------------------

    def test_never_changes_protected_or_project_owned_files(self):
        protected = {path: "old\n" for path in
                     ("factory/checks.sh", "factory/config.json", "factory/config.local.json",
                      "factory/metrics.sh", "factory/rerun.sh", "factory/local/rules.md",
                      PERMS_PATH)}
        protected["factory/a.txt"] = "a\n"
        old_head = None
        self.scenario(protected, ["factory/a.txt", "factory/config.json", PERMS_PATH],
                      new_files={path: "new\n" for path in protected},
                      new_manifest=["factory/a.txt", "factory/config.json", PERMS_PATH])
        old_head = git(self.project, "rev-parse", "HEAD")
        code, lines, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(lines[:-1], ["updated factory/a.txt", "manual factory/config.json",
                                      f"manual {PERMS_PATH}"])
        changed = git(self.project, "diff", "--name-status", "--no-renames", old_head, "HEAD")
        self.assertEqual(changed.splitlines(), [f"M\t{PIN}", "M\tfactory/a.txt"])
        for path in protected:
            if path != "factory/a.txt":
                self.assertEqual((self.project / path).read_bytes(), b"old\n", path)

    def test_gate_protected_set_is_the_gates(self):
        adapter = factory_hosts.load_adapter(HOST, self.hosts)
        permissions = factory_gate.permission_settings(adapter)
        self.assertEqual(permissions, PERMS_PATH)
        self.assertEqual(factory_update.gate_protected(permissions),
                         factory_gate.factory_owned_paths(permissions))
        files, folders = factory_gate.factory_owned_paths(permissions)
        paths = list(files) + [f"{folder}/rules.md" for folder in folders]
        base_files = {path: "old\n" for path in paths}
        base_files["factory/same.txt"] = "s\n"
        base, _ = self.scenario(base_files, ["factory/same.txt"])
        for path in paths:
            with self.subTest(path):
                new = self.upstream_commit({path: f"new {path}\n"}, ["factory/same.txt", path])
                code, lines, err = self.run_update("--base", base)
                if factory_update.is_project_owned(path, permissions):
                    self.assertEqual(code, 2)
                    self.assertIn("project-owned", err)
                else:
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(lines, [f"manual {path}", self.committed_line(new)])
                self.assertEqual(self.show(path), b"old\n")
                self.assertEqual((self.project / path).read_bytes(), b"old\n")
                self.reset_project()

    def test_gate_list_is_reused_not_copied(self):
        extra = "factory/extra.txt"
        self.assertFalse(factory_update.is_gate_protected(extra, PERMS_PATH))
        with mock.patch.object(factory_gate, "FACTORY_OWNED",
                               factory_gate.FACTORY_OWNED + (extra,)):
            self.assertTrue(factory_update.is_gate_protected(extra, PERMS_PATH))
            self.scenario({extra: "a\n"}, [extra], new_files={extra: "b\n"},
                          new_manifest=[extra])
            code, lines, err = self.run_update()
            self.assertEqual((code, lines), (2, []))
            self.assertIn(f"unsafe manifest entry {extra} ", err)
            self.assertIn("project-owned", err)
            self.assertEqual(self.show(extra), b"a\n")

    # ---- FR-003: the upstream and the ref ----------------------------------------------

    def test_upstream_from_over_config_over_default(self):
        self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                      new_files={"factory/a.txt": "b\n"}, new_manifest=["factory/a.txt"])
        repo_b = self.upstream
        new_b = git(repo_b, "rev-parse", "HEAD")
        repo_a = self.dir / "upstream-a"
        git(self.dir, "clone", "-q", str(repo_b), str(repo_a))
        configure(repo_a)
        new_a = self.commit_index(repo_a, {"factory/a.txt": "from a\n"})
        self.local.write_text(json.dumps({"upstream_url": str(repo_a)}), encoding="utf-8")

        code, _, _ = self.run_update("--from", str(repo_b))
        self.assertEqual(code, 0)
        self.assertEqual(self.show(PIN), f"{new_b}\n".encode())
        self.reset_project()
        argv = []
        out, err = io.StringIO(), io.StringIO()
        code = factory_update.main(argv, cwd=self.project, shipped_path=self.shipped,
                                   local_path=self.local, hosts_dir=self.hosts,
                                   out=out, err=err)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual(self.show(PIN), f"{new_a}\n".encode())
        self.assertEqual(self.show("factory/a.txt"), b"from a\n")

        self.assertEqual(factory_update.upstream_url(None, {}), factory_update.DEFAULT_UPSTREAM)
        self.assertEqual(factory_update.upstream_url(None, {"upstream_url": "a"}), "a")
        self.assertEqual(factory_update.upstream_url("b", {"upstream_url": "a"}), "b")

    def test_ref_defaults_to_main(self):
        base, new_main = self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                                       new_files={"factory/a.txt": "b\n"},
                                       new_manifest=["factory/a.txt"])
        git(self.upstream, "branch", "other", base)
        git(self.upstream, "symbolic-ref", "HEAD", "refs/heads/other")
        git(self.upstream, "read-tree", "other")
        new_other = self.upstream_commit({"factory/a.txt": "other\n"})
        self.assertEqual(self.run_update()[0], 0)
        self.assertEqual(self.show(PIN), f"{new_main}\n".encode())
        self.reset_project()
        self.assertEqual(self.run_update("--ref", "other")[0], 0)
        self.assertEqual(self.show(PIN), f"{new_other}\n".encode())
        self.assertEqual(self.show("factory/a.txt"), b"other\n")

    # ---- FR-004: line-ending rules -----------------------------------------------------

    def test_written_files_follow_line_ending_rules(self):
        base = self.upstream_commit({"factory/doc.txt": "a\nb\n"}, ["factory/doc.txt"])
        self.project_commit({".gitattributes": "* text eol=crlf\n",
                             "factory/doc.txt": "a\nb\n", PIN: f"{base}\n"})
        git(self.project, "push", "-q", "origin", "main")
        self.upstream_commit({"factory/doc.txt": "c\nd\n"})
        self.assertEqual(git(self.project, "status", "--porcelain"), "")
        code, lines, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "updated factory/doc.txt")
        self.assertEqual((self.project / "factory/doc.txt").read_bytes(), b"c\r\nd\r\n")
        self.assertEqual(self.show("factory/doc.txt"), b"c\nd\n")
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    # ---- the commit ---------------------------------------------------------------------

    def test_commit_branch_pin_and_nothing_pushed(self):
        _, new = self.scenario({"factory/a.txt": "a\n"}, ["factory/a.txt"],
                               new_files={"factory/a.txt": "b\n"},
                               new_manifest=["factory/a.txt"])
        old_head = git(self.project, "rev-parse", "HEAD")
        origin_refs = git(self.origin, "for-each-ref")
        code, lines, _ = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(git(self.project, "rev-parse", "--abbrev-ref", "HEAD"),
                         f"factory-update/{new[:7]}")
        self.assertEqual(git(self.project, "log", "-1", "--format=%s"),
                         f"Update factory to {new[:7]}")
        self.assertEqual(git(self.project, "rev-list", "--count", f"{old_head}..HEAD"), "1")
        self.assertEqual(self.show(PIN), f"{new}\n".encode())
        self.assertEqual(len(new), 40)
        self.assertEqual(git(self.origin, "for-each-ref"), origin_refs)
        self.assertEqual(lines[-1], self.committed_line(new))
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    # ---- docs ------------------------------------------------------------------------------

    def test_agents_md_names_the_self_update_options(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        updater = [line for line in agents.splitlines()
                   if "factory/bin/factory_update.py" in line]
        self.assertEqual(len(updater), 1)
        for option in ("--check", "--force", "--pr"):
            self.assertIn(option, updater[0])
        record = (ROOT / "docs" / "decisions" /
                  "0043-self-update-files-its-own-update.md").read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, record)

    def test_agents_md_and_changelog_decision_record(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        updater = [line for line in agents.splitlines()
                   if "factory/bin/factory_update.py" in line]
        self.assertEqual(len(updater), 1)
        self.assertIn("changelog", updater[0])
        self.assertIn("`factory/bin/factory_changelog.py`", agents)
        record = (ROOT / "docs" / "decisions" /
                  "0038-self-update-changelog-steps.md").read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, record)

    def test_agents_md_and_decision_record(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("python3 -B factory/bin/factory_update.py", agents)
        record = (ROOT / "docs" / "decisions" / "0034-self-update-merge.md").read_text(
            encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, record)


class ForgeUpdateMethodsTest(unittest.TestCase):
    """The forge methods the updater adds, through a fake runner."""

    def runner(self, stdout, code=0):
        calls = []

        def run(args, cwd, stdin=None):
            calls.append((list(args), stdin))
            return code, stdout, ""

        return run, calls

    def test_issues_reads_every_page_without_pull_requests(self):
        first = [{"number": 1, "title": "A", "state": "OPEN", "body": "x"},
                 {"number": 2, "title": "P", "state": "open", "body": "", "pull_request": {}}]
        second = [{"number": 3, "title": "B", "state": "closed", "body": None}]
        run, calls = self.runner(json.dumps(first) + "\n" + json.dumps(second) + "\n")
        issues = factory_forge.Forge(runner=run).issues("/repo", "all")
        self.assertEqual(issues, [
            {"number": 1, "title": "A", "state": "open", "body": "x"},
            {"number": 3, "title": "B", "state": "closed", "body": ""},
        ])
        self.assertEqual(calls, [([CLI, "api", "repos/{owner}/{repo}/issues?state=all"
                                   "&per_page=100", "--paginate"], None)])

    def test_issues_refuses_an_unknown_state_and_malformed_output(self):
        run, calls = self.runner("[]")
        with self.assertRaises(factory_forge.ForgeError):
            factory_forge.Forge(runner=run).issues("/repo", "everything&x=1")
        self.assertEqual(calls, [])
        for stdout in ("", "not json", "{}", "[1]", '[{"number": "1", "title": "t", '
                       '"state": "open", "body": ""}]'):
            with self.subTest(stdout=stdout):
                run, _ = self.runner(stdout)
                with self.assertRaises(factory_forge.ForgeError) as caught:
                    factory_forge.Forge(runner=run).issues("/repo", "open")
                self.assertEqual(len(str(caught.exception).splitlines()), 1)

    def test_create_issue_sends_the_body_on_stdin(self):
        run, calls = self.runner("https://forge.example/o/r/issues/12\n")
        created = factory_forge.Forge(runner=run).create_issue("/repo", "Title", "Body `x`\n")
        self.assertEqual(created, {"number": 12, "url": "https://forge.example/o/r/issues/12"})
        self.assertEqual(calls, [([CLI, "issue", "create", "--title", "Title",
                                   "--body-file", "-"], "Body `x`\n")])
        self.assertFalse(any("label" in arg for arg in calls[0][0]))

    def test_create_pr_is_not_a_draft(self):
        run, calls = self.runner("https://forge.example/o/r/pull/9\n")
        created = factory_forge.Forge(runner=run).create_pr("/repo", "work", "head", "T", "B")
        self.assertEqual(created, {"number": 9, "url": "https://forge.example/o/r/pull/9"})
        self.assertEqual(calls, [([CLI, "pr", "create", "--base", "work", "--head", "head",
                                   "--title", "T", "--body-file", "-"], "B")])

    def test_create_without_a_url_is_one_line(self):
        for method, args in (("create_issue", ("/repo", "T", "B")),
                             ("create_pr", ("/repo", "a", "b", "T", "B"))):
            with self.subTest(method):
                run, _ = self.runner("no\nurl here\n")
                with self.assertRaises(factory_forge.ForgeError) as caught:
                    getattr(factory_forge.Forge(runner=run), method)(*args)
                self.assertEqual(len(str(caught.exception).splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
