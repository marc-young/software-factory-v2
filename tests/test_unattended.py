"""Tests for the unattended runner: one locked, logged, headless run (spec 026 User Story 1).

Every test gets, in a temporary folder, a project repository with a bare
origin (built once per class and copied into each test's folder, see
tests/repo_template.py), a hosts folder with a fake adapter that declares its
own headless command, temporary configs and a fake host CLI, which the runner starts
through FACTORY_HOST_CLI. The fake records its arguments, its working
directory, what it read on standard input and the lock's content, prints to
both streams and exits with a chosen code. Nothing touches this checkout's
files, the real forge, the real host or its CLI.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_hosts
import factory_unattended
from tests.repo_template import from_template, no_maintenance
from tests.test_ledger_create import CONFIG, HOST, git

HEADLESS = ["fake-cli", "--once", "{prompt}", "--plain"]
PROMPT = "/factory run"
LOG_NAME = re.compile(r"unattended-(\d{8}-\d{6})\.log")
NOW = datetime(2026, 12, 4, 9, 5, 7).astimezone()
LATER = datetime(2026, 12, 4, 10, 5, 7).astimezone()
STARTED = "2026-12-04T08:00:00Z"
FAKE_OUT = "fake host says hello on stdout"
FAKE_ERR = "fake host says hello on stderr"

FAKE_CLI = f"""import json
import os
import sys

lock = os.path.join("factory", "logs", "unattended.lock")
with open(lock, encoding="utf-8") as f:
    lock_text = f.read()
record = {{"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": sys.stdin.read(),
          "lock": lock_text}}
with open(os.environ["FAKE_RECORD"], "w", encoding="utf-8") as f:
    json.dump(record, f)
if os.environ.get("FAKE_OVERWRITE_LOCK"):
    with open(lock, "w", encoding="utf-8") as f:
        json.dump({{"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}}, f)
print({FAKE_OUT!r})
print({FAKE_ERR!r}, file=sys.stderr)
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


def configure(repo):
    for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                       ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    no_maintenance(repo)


def sleeping_child():
    return subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(120)"],
                            stdin=subprocess.DEVNULL)


def dead_pid():
    """The PID of a child that has exited and been waited for."""
    child = subprocess.Popen([sys.executable, "-B", "-c", "pass"], stdin=subprocess.DEVNULL)
    child.wait()
    return child.pid


class RunnerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        self.write_adapter({"name": HOST, "usage_categories": ["input"],
                            "capabilities": ["H8", "H13"], "headless": HEADLESS})
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        from_template(self, self.make_repos)
        self.record = self.dir / "record.json"
        self.cli = self.make_fake_cli()
        self.env = dict(os.environ, FACTORY_HOST_CLI=str(self.cli),
                        FAKE_RECORD=str(self.record), FAKE_EXIT="0")
        self.env.pop("FAKE_OVERWRITE_LOCK", None)
        self.logs = self.root / "factory" / "logs"
        self.lock = self.logs / "unattended.lock"

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
        """A bare origin, and the project with one commit pushed to it."""
        self.origin = self.dir / "origin.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        no_maintenance(self.origin)
        self.root = self.dir / "project"
        git(self.dir, "init", "-q", "-b", "main", str(self.root))
        configure(self.root)
        (self.root / "README.md").write_text("project\n", encoding="utf-8")
        git(self.root, "add", "README.md")
        git(self.root, "commit", "-q", "-m", "Start")
        git(self.root, "remote", "add", "origin", str(self.origin))
        git(self.root, "push", "-q", "-u", "origin", "main")

    def write_adapter(self, declarations):
        folder = self.hosts / HOST
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "adapter.json").write_text(json.dumps(declarations), encoding="utf-8")

    def make_fake_cli(self):
        script = self.dir / "fake_cli.py"
        script.write_text(FAKE_CLI, encoding="utf-8", newline="\n")
        if os.name == "nt":
            wrapper = self.dir / "fake-cli.cmd"
            wrapper.write_text(f'@"{sys.executable}" -B "{script}" %*\r\n', encoding="utf-8",
                               newline="")
        else:
            wrapper = self.dir / "fake-cli"
            wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B "{script}" "$@"\n',
                               encoding="utf-8", newline="\n")
            wrapper.chmod(0o755)
        return wrapper

    def run_main(self, argv=(), now=NOW):
        out, err = io.StringIO(), io.StringIO()
        code = factory_unattended.main(
            list(argv), root=self.root, env=self.env, now=now, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def logs_written(self):
        if not self.logs.is_dir():
            return []
        return sorted(p for p in self.logs.iterdir() if LOG_NAME.fullmatch(p.name))

    def only_log(self):
        logs = self.logs_written()
        self.assertEqual(len(logs), 1, logs)
        return logs[0].read_text(encoding="utf-8")

    def fake_record(self):
        return json.loads(self.record.read_text(encoding="utf-8"))

    def write_lock(self, content):
        self.logs.mkdir(parents=True, exist_ok=True)
        data = content if isinstance(content, bytes) else content.encode("utf-8")
        self.lock.write_bytes(data)
        return data

    def push_from_clone(self, name, text):
        """Commit a file in a fresh clone of origin and push it: origin is one commit ahead."""
        clone = self.dir / f"clone-{name}"
        git(self.dir, "clone", "-q", str(self.origin), str(clone))
        configure(clone)
        (clone / name).write_text(text, encoding="utf-8")
        git(clone, "add", name)
        git(clone, "commit", "-q", "-m", f"Add {name}")
        git(clone, "push", "-q", "origin", "main")
        return git(clone, "rev-parse", "HEAD")

    # ---- US1.1: lock, then a new log with the runner's lines and the run's output

    def test_us1_1_lock_holds_the_runner_pid_and_utc_start_while_running(self):
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        lock = json.loads(self.fake_record()["lock"])
        self.assertEqual(lock["pid"], os.getpid())
        self.assertEqual(datetime.strptime(lock["started"], "%Y-%m-%dT%H:%M:%SZ"),
                         NOW.astimezone(timezone.utc).replace(tzinfo=None))

    def test_us1_1_one_new_log_stamped_in_local_time(self):
        self.run_main()
        logs = self.logs_written()
        self.assertEqual(len(logs), 1, logs)
        self.assertEqual(LOG_NAME.fullmatch(logs[0].name).group(1), "20261204-090507")

    def test_us1_1_log_has_runner_lines_and_the_run_full_output(self):
        self.run_main()
        log = self.only_log()
        self.assertIn("factory_unattended: started", log)
        self.assertIn("factory_unattended: running", log)
        self.assertIn("factory_unattended: the run exited 0", log)
        self.assertIn(FAKE_OUT, log)
        self.assertIn(FAKE_ERR, log)
        self.assertLess(log.index("factory_unattended: running"), log.index(FAKE_OUT))
        self.assertLess(log.index(FAKE_OUT), log.index("factory_unattended: the run exited 0"))

    def test_us1_1_creates_the_logs_folder(self):
        self.assertFalse(self.logs.exists())
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertTrue(self.logs.is_dir())

    # ---- US1.2: a live holder

    def test_us1_2_live_lock_prints_holder_and_exits_1_without_log(self):
        child = sleeping_child()
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        before = self.write_lock(json.dumps({"pid": child.pid, "started": STARTED}))
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(str(child.pid), err)
        self.assertIn(STARTED, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(self.logs_written(), [])
        self.assertEqual(self.lock.read_bytes(), before)
        self.assertFalse(self.record.exists())

    # ---- Edge case: the liveness check never ends the checked process

    def test_edge_liveness_check_leaves_the_holder_running(self):
        child = sleeping_child()
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.write_lock(json.dumps({"pid": child.pid, "started": STARTED}))
        self.run_main()
        self.assertTrue(factory_unattended.alive(child.pid))
        self.assertIsNone(child.poll())

    def test_alive_is_false_for_a_finished_process(self):
        self.assertFalse(factory_unattended.alive(dead_pid()))
        self.assertTrue(factory_unattended.alive(os.getpid()))
        self.assertFalse(factory_unattended.alive(0))

    # ---- US1.3: a stale lock is replaced, and the log says so

    def assert_stale_replaced(self, content, note):
        self.write_lock(content)
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.fake_record()["lock"])["pid"], os.getpid())
        log = self.only_log()
        self.assertIn("replaced a stale lock", log)
        self.assertIn(note, log)

    def test_us1_3_dead_pid_is_stale(self):
        pid = dead_pid()
        self.assert_stale_replaced(json.dumps({"pid": pid, "started": STARTED}),
                                   f"pid {pid}")

    def test_us1_3_invalid_json_is_stale(self):
        self.assert_stale_replaced("{not json", "can't be parsed")

    def test_us1_3_non_object_json_is_stale(self):
        self.assert_stale_replaced("[1, 2]", "can't be parsed")

    def test_us1_3_missing_pid_is_stale(self):
        self.assert_stale_replaced(json.dumps({"started": STARTED}), "can't be parsed")

    def test_us1_3_non_int_pid_is_stale(self):
        for pid in ("123", True, 1.5):
            with self.subTest(pid=pid):
                self.setUp()
                self.assert_stale_replaced(json.dumps({"pid": pid, "started": STARTED}),
                                           "can't be parsed")

    # ---- US1.4: the restart off-switch

    def test_us1_4_off_switch_logs_and_exits_0_without_a_run(self):
        (self.root / "factory").mkdir()
        (self.root / "factory" / "resume.off").write_text("", encoding="utf-8")
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertIn("factory/resume.off", self.only_log())
        self.assertFalse(self.record.exists())
        self.assertFalse(self.lock.exists())

    # ---- US1.5: pre-flight

    def test_us1_5_other_branch_exits_1_and_stays_on_it(self):
        git(self.root, "checkout", "-q", "-b", "feature")
        code, _, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertFalse(self.record.exists())
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature")
        self.assertIn("not on base_branch main", self.only_log())
        self.assertFalse(self.lock.exists())

    def test_us1_5_detached_head_is_not_on_base_branch(self):
        git(self.root, "checkout", "-q", "--detach")
        code, _, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertFalse(self.record.exists())
        self.assertEqual(git(self.root, "branch", "--show-current"), "")
        self.assertIn("not on base_branch main", self.only_log())

    def test_us1_5_diverged_pull_fails_with_reason_in_log(self):
        self.push_from_clone("theirs.txt", "theirs\n")
        (self.root / "ours.txt").write_text("ours\n", encoding="utf-8")
        git(self.root, "add", "ours.txt")
        git(self.root, "commit", "-q", "-m", "Ours")
        code, _, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertFalse(self.record.exists())
        log = self.only_log()
        self.assertIn("the fast-forward-only pull of main from origin failed", log)
        self.assertEqual(git(self.root, "branch", "--show-current"), "main")
        self.assertFalse(self.lock.exists())

    def test_us1_5_unreachable_origin_fails_with_reason_in_log(self):
        git(self.root, "remote", "set-url", "origin", str(self.dir / "missing.git"))
        code, _, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertFalse(self.record.exists())
        self.assertIn("the fast-forward-only pull of main from origin failed", self.only_log())

    def test_us1_5_pull_brings_origin_commit(self):
        ahead = self.push_from_clone("new.txt", "new\n")
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertEqual(git(self.root, "rev-parse", "main"), ahead)
        self.assertTrue(self.record.exists())

    # ---- US1.6: the headless command

    def test_us1_6_runs_exactly_the_declared_command_for_factory_run(self):
        self.run_main()
        expected = [PROMPT if word == "{prompt}" else word for word in HEADLESS]
        self.assertEqual(self.fake_record()["argv"], expected[1:])
        self.assertIn(f"running: {json.dumps([str(self.cli)] + expected[1:])}", self.only_log())

    def test_us1_6_runs_from_the_repo_root_with_empty_stdin(self):
        self.run_main()
        record = self.fake_record()
        self.assertTrue(os.path.samefile(record["cwd"], self.root))
        self.assertEqual(record["stdin"], "")

    def test_us1_6_exits_with_the_run_exit_code(self):
        for chosen in (0, 7):
            with self.subTest(code=chosen):
                self.env["FAKE_EXIT"] = str(chosen)
                code, _, _ = self.run_main(now=NOW if chosen == 0 else LATER)
                self.assertEqual(code, chosen)

    def test_us1_6_missing_cli_exits_1_logs_it_and_removes_the_lock(self):
        self.env["FACTORY_HOST_CLI"] = str(self.dir / "no-such-cli")
        code, _, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("the host CLI was not found", self.only_log())
        self.assertFalse(self.lock.exists())

    def test_us1_6_without_the_seam_the_declared_program_runs_from_path(self):
        del self.env["FACTORY_HOST_CLI"]
        self.env["PATH"] = str(self.dir) + os.pathsep + self.env.get("PATH", "")
        self.env["FAKE_EXIT"] = "3"
        code, _, _ = self.run_main()
        self.assertEqual(code, 3)
        self.assertEqual(self.fake_record()["argv"], ["--once", PROMPT, "--plain"])
        self.assertIn(f"running: {json.dumps(['fake-cli', '--once', PROMPT, '--plain'])}",
                      self.only_log())

    def test_us1_6_declared_program_missing_from_path_exits_1(self):
        del self.env["FACTORY_HOST_CLI"]
        self.write_adapter({"name": HOST, "usage_categories": ["input"],
                            "capabilities": ["H13"], "headless": ["no-such-cli", "{prompt}"]})
        code, _, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("the host CLI was not found: no-such-cli", self.only_log())
        self.assertFalse(self.lock.exists())

    # ---- US1.7: the lock goes only when it is still the runner's

    def test_us1_7_lock_removed_after_a_successful_run(self):
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertFalse(self.lock.exists())

    def test_us1_7_lock_of_another_pid_is_left_in_place(self):
        self.env["FAKE_OVERWRITE_LOCK"] = "1"
        code, _, err = self.run_main()
        self.assertEqual(code, 0, err)
        self.assertTrue(self.lock.exists())
        self.assertNotEqual(json.loads(self.lock.read_text(encoding="utf-8"))["pid"],
                            os.getpid())

    # ---- US1.8: any argument

    def test_us1_8_any_argument_prints_usage_and_exits_non_zero(self):
        code, _, err = self.run_main(["x"])
        self.assertEqual(code, 2)
        self.assertIn("usage", err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertFalse(self.logs.exists())
        self.assertFalse(self.record.exists())

    # ---- FR-005: a host without headless runs

    def test_fr005_host_without_headless_runs_exits_1_with_one_line(self):
        self.write_adapter({"name": HOST, "usage_categories": ["input"],
                            "capabilities": ["H8"], "headless": HEADLESS})
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("has no headless runs", err)
        self.assertFalse(self.logs.exists())
        self.assertFalse(self.record.exists())

    def test_malformed_headless_declaration_exits_1_with_one_line(self):
        self.write_adapter({"name": HOST, "usage_categories": ["input"],
                            "capabilities": ["H13"], "headless": "fake-cli {prompt}"})
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("headless must be", err)
        self.assertFalse(self.logs.exists())

    def test_config_error_exits_1_with_one_line(self):
        self.local.write_text("{bad", encoding="utf-8")
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_unattended: "), err)
        self.assertFalse(self.logs.exists())

    # ---- FR-001: logs are kept

    def test_fr001_old_logs_are_kept(self):
        self.logs.mkdir(parents=True)
        old = self.logs / "unattended-20260101-000000.log"
        old.write_text("old run\n", encoding="utf-8")
        self.assertEqual(self.run_main(now=NOW)[0], 0)
        self.assertEqual(self.run_main(now=LATER)[0], 0)
        self.assertEqual([p.name for p in self.logs_written()],
                         ["unattended-20260101-000000.log", "unattended-20261204-090507.log",
                          "unattended-20261204-100507.log"])
        self.assertEqual(old.read_text(encoding="utf-8"), "old run\n")

    def test_existing_log_name_is_never_overwritten(self):
        self.logs.mkdir(parents=True)
        taken = self.logs / "unattended-20261204-090507.log"
        taken.write_text("earlier\n", encoding="utf-8")
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(taken.name, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertEqual(taken.read_text(encoding="utf-8"), "earlier\n")
        self.assertFalse(self.record.exists())
        self.assertFalse(self.lock.exists())


class HeadlessCommandTest(unittest.TestCase):
    def adapter(self, capabilities, declarations):
        return factory_hosts.Adapter("fake-host", declarations, frozenset(capabilities))

    def test_substitutes_the_prompt(self):
        adapter = self.adapter(["H13"], {"headless": ["cli", "--x", "{prompt}", "--y={prompt}"]})
        self.assertEqual(factory_hosts.headless_command(adapter, PROMPT),
                         ["cli", "--x", PROMPT, f"--y={PROMPT}"])

    def test_without_h13_is_a_host_error(self):
        adapter = self.adapter(["H8"], {"headless": ["cli", "{prompt}"]})
        with self.assertRaises(factory_hosts.HostError) as raised:
            factory_hosts.headless_command(adapter, PROMPT)
        self.assertEqual(str(raised.exception), "host fake-host has no headless runs (H13)")

    def test_missing_or_malformed_declaration_is_a_one_line_host_error(self):
        for declarations in ({}, {"headless": None}, {"headless": []},
                             {"headless": "cli {prompt}"}, {"headless": ["cli", 3]},
                             {"headless": ["cli", ""]}, {"headless": ["cli", "--x"]},
                             {"headless": ["cli\n", "{prompt}\n", ""]}):
            with self.subTest(declarations=declarations):
                with self.assertRaises(factory_hosts.HostError) as raised:
                    factory_hosts.headless_command(self.adapter(["H13"], declarations), PROMPT)
                self.assertEqual(len(str(raised.exception).splitlines()), 1)
                self.assertIn("headless must be", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
