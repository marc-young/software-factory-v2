"""Tests for the install copy (spec 022 US1.1, US1.2 and the Independent Test).

Every test gets, in a temporary folder, a source repository whose commits
are made through its index (so modes and odd paths are exact), a project
repository, a hosts folder with a fake adapter and a temporary shipped config.
The two repositories are built once per class and copied into each test's
folder (tests/repo_template.py).
The project fetches the source by path. Nothing touches this checkout's
files, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_install
from tests.repo_template import from_template, no_maintenance, stage_index
from tests.test_ledger_create import CONFIG, HOST, git

HOST_FOLDER = ".fake-host"
PERMS_PATH = f"{HOST_FOLDER}/perms.json"
PIN = "factory/UPSTREAM"
CHECKS = "factory/checks.sh"
GITKEEP = "factory/local/.gitkeep"
MANIFEST = "factory/manifest.txt"
SHIPPED_PERMS = '{\n  "permissions": {\n    "allow": [\n      "a",\n      "b"\n    ]\n  }\n}\n'
FILES = {
    "factory/bin/tool.py": "print('tool')\n",
    "factory/bin/run.sh": ("#!/bin/sh\necho run\n", "100755"),
    "factory/a dir/file name.txt": "spaced\r\nkept as CRLF\r\n",
    f"{HOST_FOLDER}/agents/a.md": "# A\n",
}
MANIFEST_TEXT = (
    "# The shipping manifest.\n"
    "\n"
    "factory/bin/tool.py\n"
    "   \n"
    "# A comment line.\n"
    "factory/bin/run.sh\n"
    "factory/a dir/file name.txt\n"
    f"{HOST_FOLDER}/agents/a.md\n"
    f"{MANIFEST}\n"
)


def configure(repo):
    for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    no_maintenance(repo)


def text_and_mode(value):
    text, mode = value if isinstance(value, tuple) else (value, "100644")
    return (text if isinstance(text, bytes) else text.encode()), mode


class InstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(json.dumps({
            "name": HOST, "usage_categories": ["input"],
            "render": {"host_folder": HOST_FOLDER, "permissions_path": "perms.json"},
        }), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        from_template(self, self.make_repos)

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
        """The source, and the project with a first commit."""
        self.source = self.make_repo("source")
        self.project = self.make_repo("project")
        (self.project / "README.md").write_text("project\n", encoding="utf-8")
        git(self.project, "add", "README.md")
        git(self.project, "commit", "-q", "-m", "Start")

    def make_repo(self, name):
        repo = self.dir / name
        git(self.dir, "init", "-q", "-b", "main", str(repo))
        configure(repo)
        return repo

    def source_commit(self, files=None, manifest=MANIFEST_TEXT):
        """Commit {path: text or (text, mode)} and the manifest text through the index."""
        files = dict(FILES if files is None else files)
        if manifest is not None:
            files[MANIFEST] = manifest
        stage_index(self.source, {name: text_and_mode(value) for name, value in files.items()})
        git(self.source, "commit", "-q", "--allow-empty", "-m", "Source")
        return git(self.source, "rev-parse", "HEAD")

    def run_install(self, *args, cwd=None, source=True):
        argv = list(args)
        if source and not any(a == "--from" or a.startswith("--from=") for a in argv):
            argv += ["--from", str(self.source)]
        out, err = io.StringIO(), io.StringIO()
        code = factory_install.main(argv, cwd=self.project if cwd is None else cwd,
                                    shipped_path=self.shipped, hosts_dir=self.hosts,
                                    out=out, err=err)
        self.assertNotIn("Traceback", err.getvalue())
        return code, out.getvalue().splitlines(), err.getvalue()

    def snapshot(self):
        """(status, {path: bytes}) of the project's working tree, .git aside."""
        files = {}
        for dirpath, dirnames, filenames in os.walk(self.project):
            dirnames[:] = [d for d in dirnames if d != ".git"]
            for name in filenames:
                path = Path(dirpath) / name
                files[path.relative_to(self.project).as_posix()] = path.read_bytes()
        status = git(self.project, "status", "--porcelain", "--untracked-files=all")
        return status, files

    def staged_mode(self, path):
        return git(self.project, "ls-files", "-s", "--", path).split(" ")[0]

    def assert_refused(self, code, lines, err, before, text=None):
        self.assertEqual(2, code)
        self.assertEqual(1, len(err.strip().splitlines()), err)
        if text is not None:
            self.assertIn(text, err)
        self.assertEqual([], [line for line in lines if line.startswith("added ")])
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.project / PIN).exists())

    # ---- US1.2 Copy ------------------------------------------------------

    def test_us1_2_copies_every_listed_file_unchanged_from_one_commit(self):
        commit = self.source_commit()
        head = git(self.project, "rev-parse", "HEAD")
        code, lines, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertEqual("", err)
        self.assertEqual([
            "added factory/bin/tool.py",
            "added factory/bin/run.sh",
            "added factory/a dir/file name.txt",
            f"added {HOST_FOLDER}/agents/a.md",
            f"added {MANIFEST}",
            f"added {CHECKS}",
            f"added {GITKEEP}",
            f"added {PIN}",
            f"installed {commit[:7]} from {self.source}",
        ], lines)
        for path, value in FILES.items():
            with self.subTest(path=path):
                self.assertEqual(text_and_mode(value)[0], (self.project / path).read_bytes())
        self.assertEqual(MANIFEST_TEXT.encode(), (self.project / MANIFEST).read_bytes())
        self.assertEqual(head, git(self.project, "rev-parse", "HEAD"), "it never commits")

    def test_us1_2_keeps_the_executable_bit_of_an_executable_blob(self):
        self.source_commit()
        code, _, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertEqual("100755", self.staged_mode("factory/bin/run.sh"))
        self.assertEqual("100644", self.staged_mode("factory/bin/tool.py"))
        if os.name != "nt":
            self.assertTrue(os.access(self.project / "factory/bin/run.sh", os.X_OK))
            self.assertFalse(os.access(self.project / "factory/bin/tool.py", os.X_OK))

    def test_us1_2_never_uses_the_source_working_tree_or_a_later_commit(self):
        commit = self.source_commit()
        git(self.source, "checkout", "-q", "-b", "later")
        self.source_commit({"factory/bin/tool.py": "print('later')\n"})
        git(self.source, "checkout", "-q", "main")
        (self.source / "factory" / "bin").mkdir(parents=True, exist_ok=True)
        (self.source / "factory/bin/tool.py").write_text("print('uncommitted')\n",
                                                         encoding="utf-8")
        code, _, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertEqual(b"print('tool')\n", (self.project / "factory/bin/tool.py").read_bytes())
        self.assertEqual(f"{commit}\n", (self.project / PIN).read_text(encoding="utf-8"))

    def test_us1_2_ref_selects_the_commit(self):
        self.source_commit()
        git(self.source, "checkout", "-q", "-b", "later")
        later = self.source_commit({"factory/bin/tool.py": "print('later')\n"})
        code, _, err = self.run_install("--ref", "later")
        self.assertEqual(0, code, err)
        self.assertEqual(b"print('later')\n",
                         (self.project / "factory/bin/tool.py").read_bytes())
        self.assertEqual(f"{later}\n", (self.project / PIN).read_text(encoding="utf-8"))

    def test_us1_2_checks_script_is_a_failing_placeholder(self):
        self.source_commit()
        code, _, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertEqual("100755", self.staged_mode(CHECKS))
        text = (self.project / CHECKS).read_bytes()
        self.assertTrue(text.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", text)
        shell = shutil.which("sh")
        if shell is None:
            self.skipTest("no POSIX sh on PATH")
        done = subprocess.run([shell, CHECKS], cwd=self.project, capture_output=True)
        self.assertNotEqual(0, done.returncode)
        self.assertIn(b"placeholder", done.stderr)

    def test_us1_2_pin_is_the_full_sha_of_the_fetched_commit(self):
        commit = self.source_commit()
        code, _, err = self.run_install()
        self.assertEqual(0, code, err)
        pin = (self.project / PIN).read_bytes().decode("ascii")
        self.assertRegex(pin, r"\A[0-9a-f]{40}\n\Z")
        self.assertEqual(f"{commit}\n", pin)
        self.assertEqual("100644", self.staged_mode(PIN))

    def test_us1_2_creates_and_stages_an_empty_local_gitkeep_before_the_pin(self):
        self.source_commit()
        code, lines, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertEqual(b"", (self.project / GITKEEP).read_bytes())
        self.assertEqual("100644", self.staged_mode(GITKEEP))
        self.assertLess(lines.index(f"added {GITKEEP}"), lines.index(f"added {PIN}"))

    def test_us1_2_an_existing_local_gitkeep_is_kept_and_is_no_clash(self):
        self.source_commit()
        (self.project / "factory" / "local").mkdir(parents=True)
        (self.project / GITKEEP).write_bytes(b"mine\n")
        code, lines, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertEqual(b"mine\n", (self.project / GITKEEP).read_bytes())
        self.assertFalse([line for line in lines if GITKEEP in line], lines)
        self.assertEqual("", self.staged_mode(GITKEEP))

    def test_us1_2_a_file_at_factory_local_refuses_and_writes_nothing(self):
        self.source_commit()
        (self.project / "factory").mkdir()
        (self.project / "factory" / "local").write_text("mine\n", encoding="utf-8")
        before = self.snapshot()
        code, lines, err = self.run_install()
        self.assert_refused(code, lines, err, before, "factory/local")

    def test_us1_2_each_unsafe_entry_refuses_and_writes_nothing(self):
        self.source_commit()
        before = self.snapshot()
        unsafe = {
            "outside both folders": "docs/readme.md",
            "absolute": "/factory/bin/tool.py",
            "backslash": "factory\\bin\\tool.py",
            "drive letter": "C:/factory/bin/tool.py",
            "dot-dot": "factory/../factory/bin/tool.py",
            "empty component": "factory//bin/tool.py",
            ".git": "factory/.git/config",
            "8.3 short name": "factory/PROGRA~1/tool.py",
            "project-owned checks": CHECKS,
            "project-owned pin": PIN,
            "not a regular file": "factory/bin/missing.py",
            "a symlink": "factory/bin/link.py",
        }
        for name, entry in unsafe.items():
            with self.subTest(name=name):
                self.source_commit({"factory/bin/link.py": ("factory/bin/tool.py", "120000")},
                                   manifest=MANIFEST_TEXT + entry + "\n")
                code, lines, err = self.run_install()
                self.assert_refused(code, lines, err, before, "unsafe manifest entry")

    def test_us1_2_missing_manifest_refuses(self):
        self.source_commit(manifest=None)
        before = self.snapshot()
        code, lines, err = self.run_install()
        self.assert_refused(code, lines, err, before, MANIFEST)

    def test_us1_2_non_utf8_manifest_refuses(self):
        self.source_commit(manifest=b"factory/bin/tool.py\n\xff\xfe\n")
        before = self.snapshot()
        code, lines, err = self.run_install()
        self.assert_refused(code, lines, err, before, "not UTF-8")

    def test_us1_2_failed_fetch_refuses(self):
        before = self.snapshot()
        code, lines, err = self.run_install("--from", str(self.dir / "nowhere"))
        self.assert_refused(code, lines, err, before, "cannot fetch")

    # ---- US1.1 Check: clashes and the settings merge ----------------------

    def test_us1_1_existing_paths_clash_and_change_nothing(self):
        self.source_commit()
        (self.project / "factory" / "bin").mkdir(parents=True)
        (self.project / "factory/bin/tool.py").write_text("mine\n", encoding="utf-8")
        (self.project / CHECKS).write_text("#!/bin/sh\nmake test\n", encoding="utf-8")
        git(self.project, "add", "factory/bin/tool.py")
        git(self.project, "commit", "-q", "-m", "Mine")
        (self.project / PIN).write_text("abc\n", encoding="utf-8")
        before = self.snapshot()
        code, lines, err = self.run_install()
        self.assertEqual(1, code)
        self.assertEqual(["clash factory/bin/tool.py", f"clash {CHECKS}", f"clash {PIN}"], lines)
        self.assertEqual(1, len(err.strip().splitlines()), err)
        self.assertEqual(before, self.snapshot())

    def test_us1_1_each_clash_alone_exits_1(self):
        self.source_commit()
        for path in ("factory/a dir/file name.txt", CHECKS, PIN):
            with self.subTest(path=path):
                target = self.project / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("mine\n", encoding="utf-8")
                before = self.snapshot()
                code, lines, _ = self.run_install()
                self.assertEqual(1, code)
                self.assertEqual([f"clash {path}"], lines)
                self.assertEqual(before, self.snapshot())
                target.unlink()

    def test_us1_1_existing_settings_gain_only_the_missing_entries(self):
        files = dict(FILES)
        files[PERMS_PATH] = SHIPPED_PERMS
        self.source_commit(files, MANIFEST_TEXT + PERMS_PATH + "\n")
        own = ('{\n  "model": "x",\n  "permissions": {\n    "allow": ["b", "own"],\n'
               '    "deny": ["z"]\n  }\n}\n')
        (self.project / HOST_FOLDER).mkdir()
        (self.project / PERMS_PATH).write_bytes(own.encode())
        code, lines, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertIn(f"merged {PERMS_PATH}", lines)
        self.assertNotIn(f"added {PERMS_PATH}", lines)
        self.assertEqual(own.replace('"own"]', '"own", "a"]').encode(),
                         (self.project / PERMS_PATH).read_bytes())

    def test_us1_1_settings_with_every_entry_stay_byte_for_byte(self):
        files = dict(FILES)
        files[PERMS_PATH] = SHIPPED_PERMS
        self.source_commit(files, MANIFEST_TEXT + PERMS_PATH + "\n")
        own = b'{"permissions": {"allow": ["a", "b"]}, "extra": 1}\r\n'
        (self.project / HOST_FOLDER).mkdir()
        (self.project / PERMS_PATH).write_bytes(own)
        code, lines, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertIn(f"merged {PERMS_PATH}", lines)
        self.assertEqual(own, (self.project / PERMS_PATH).read_bytes())

    def test_us1_1_absent_settings_are_added(self):
        files = dict(FILES)
        files[PERMS_PATH] = SHIPPED_PERMS
        self.source_commit(files, MANIFEST_TEXT + PERMS_PATH + "\n")
        code, lines, err = self.run_install()
        self.assertEqual(0, code, err)
        self.assertIn(f"added {PERMS_PATH}", lines)
        self.assertEqual(SHIPPED_PERMS.encode(), (self.project / PERMS_PATH).read_bytes())

    def test_us1_1_settings_add_allow_cannot_append_to_refuse(self):
        files = dict(FILES)
        files[PERMS_PATH] = SHIPPED_PERMS
        self.source_commit(files, MANIFEST_TEXT + PERMS_PATH + "\n")
        (self.project / HOST_FOLDER).mkdir()
        for text in ("not json", "[]", '{"permissions": []}', '{"permissions": {"allow": {}}}',
                     b'{"permissions": {}}\xff'):
            with self.subTest(text=text):
                data = text if isinstance(text, bytes) else text.encode()
                (self.project / PERMS_PATH).write_bytes(data)
                before = self.snapshot()
                code, lines, err = self.run_install()
                self.assert_refused(code, lines, err, before, PERMS_PATH)

    # ---- tool hygiene ----------------------------------------------------

    def test_option_value_starting_with_dash_refuses(self):
        self.source_commit()
        before = self.snapshot()
        for args in (["--ref=-x"], ["--from=-x"], ["--ref", "-x"]):
            with self.subTest(args=args):
                code, lines, err = self.run_install(*args, source=False)
                self.assert_refused(code, lines, err, before)

    def test_bad_ref_refuses(self):
        self.source_commit()
        before = self.snapshot()
        for ref in ("main:main", "bad..ref", "+main"):
            with self.subTest(ref=ref):
                code, lines, err = self.run_install(f"--ref={ref}")
                self.assert_refused(code, lines, err, before, "--ref")

    def test_refuses_outside_a_git_repository(self):
        outside = self.dir / "outside"
        outside.mkdir()
        code, lines, err = self.run_install(cwd=outside)
        self.assertEqual(2, code)
        self.assertIn("not inside a git repository", err)
        self.assertEqual([], list(outside.iterdir()))

    def test_credentials_in_from_are_never_printed(self):
        # Port 0 fails at once; a closed port takes seconds to refuse on some systems.
        code, lines, err = self.run_install(
            "--from", "https://someone:s3cret-token@127.0.0.1:0/factory.git")
        self.assertEqual(2, code)
        self.assertNotIn("s3cret-token", err + "\n".join(lines))
        self.assertNotIn("someone", err + "\n".join(lines))
        self.assertIn("https://127.0.0.1:0/factory.git", err)

    def test_the_command_line_writes_no_bytecode_and_no_traceback(self):
        caches = [path for path in (BIN_DIR / "__pycache__",) if path.exists()]
        done = subprocess.run([sys.executable, str(BIN_DIR / "factory_install.py"), "--ref=-x"],
                              cwd=self.project, capture_output=True, text=True)
        self.assertEqual(2, done.returncode)
        self.assertEqual(1, len(done.stderr.strip().splitlines()), done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(caches, [path for path in (BIN_DIR / "__pycache__",) if path.exists()])

    def test_pin_and_short_sha_format(self):
        commit = self.source_commit()
        code, lines, _ = self.run_install()
        self.assertEqual(0, code)
        self.assertTrue(re.fullmatch(r"installed [0-9a-f]{7} from .+", lines[-1]))
        self.assertTrue(lines[-1].startswith(f"installed {commit[:7]} "))


if __name__ == "__main__":
    unittest.main()
