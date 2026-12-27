"""Tests for the builder's and the reviewers' browser tool (spec 014 US5).

Every backend call goes to a fake runner that records it; no test starts a
browser. The configuration is a temporary file over the fixture adapter in
tests/fixtures/hosts/neutral-host, and screenshots go under a temporary temp
root. One test runs the real default runner with a program name that does not
exist. Nothing touches the product's jobs folder or configuration.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_browse

HOSTS = ROOT / "tests" / "fixtures" / "hosts"
CONFIG = {
    "host": "neutral-host",
    "models": {"small": "nh-small-1", "medium": "nh-medium-1", "large": "nh-large-1"},
    "protected_paths": [],
    "ports": {"base": 5100, "step": 10},
}
JOB = "004-x"
CLI = "agent-browser"


class FakeRunner:
    """Records each call; answers from a list of (code, stdout, stderr), else success."""

    def __init__(self, answers=None):
        self.calls = []
        self.answers = list(answers or [])

    def __call__(self, args):
        self.calls.append(list(args))
        return self.answers.pop(0) if self.answers else (0, "", "")


class FakeClock:
    """A clock that only sleep moves; records each sleep."""

    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class BrowseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        self.temp_root = self.dir / "temp"
        self.runner = FakeRunner()
        self.clock = FakeClock()

    def run_main(self, *argv, runner=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_browse.main(list(argv), shipped_path=self.shipped,
                                   local_path=self.local, hosts_dir=HOSTS,
                                   runner=self.runner if runner is None else runner,
                                   temp_root=self.temp_root, out=out, err=err,
                                   clock=self.clock, sleep=self.clock.sleep)
        return code, out.getvalue(), err.getvalue()

    def session(self, lens="ui"):
        return [CLI, "--session", f"{JOB}-reviewer-{lens}"]

    def assert_one_line_error(self, code, out, err, exit_code):
        self.assertEqual(code, exit_code)
        self.assertEqual(out, "")
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_browse: "), err)
        self.assertNotIn("Traceback", err)

    def assert_refused(self, *argv):
        code, out, err = self.run_main(*argv)
        self.assert_one_line_error(code, out, err, 2)
        self.assertEqual(self.runner.calls, [])

    # ---- commands ---------------------------------------------------------

    def test_open_sets_the_viewport_then_opens_localhost_on_the_ui_port(self):
        code, out, err = self.run_main(JOB, "ui", "open", "/dashboard.html", "1280", "900")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.runner.calls, [
            [CLI, "--session", "004-x-reviewer-ui", "set", "viewport", "1280", "900"],
            [CLI, "--session", "004-x-reviewer-ui", "open", "http://localhost:5142/dashboard.html"],
        ])
        self.assertEqual(out, "OPENED http://localhost:5142/dashboard.html 1280x900\n")

    def test_open_for_the_ux_lens_uses_its_own_session_and_port(self):
        code, out, err = self.run_main(JOB, "ux", "open", "/dashboard.html", "1280", "900")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.runner.calls, [
            [CLI, "--session", "004-x-reviewer-ux", "set", "viewport", "1280", "900"],
            [CLI, "--session", "004-x-reviewer-ux", "open", "http://localhost:5141/dashboard.html"],
        ])
        self.assertEqual(out, "OPENED http://localhost:5141/dashboard.html 1280x900\n")

    def test_port_follows_the_merged_config_and_the_job_number(self):
        self.local.write_text(json.dumps({"ports": {"base": 6000, "step": 3}}), encoding="utf-8")
        code, out, err = self.run_main("123-some-job", "ui", "open", "/", "375", "812")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.runner.calls[1][-1], "http://localhost:6371/")
        self.assertEqual(self.runner.calls[1][2], "123-some-job-reviewer-ui")
        self.assertEqual(out, "OPENED http://localhost:6371/ 375x812\n")

    def test_wait(self):
        code, out, err = self.run_main(JOB, "ui", "wait", "500")
        self.assertEqual((code, out, err), (0, "WAITED 500\n", ""))
        self.assertEqual(self.runner.calls, [self.session() + ["wait", "500"]])

    def test_screenshot_saves_under_the_temp_root_and_prints_the_path(self):
        code, out, err = self.run_main(JOB, "ui", "screenshot", "home")
        self.assertEqual((code, err), (0, ""))
        expected = self.temp_root.resolve() / "factory-browse" / "004-x-reviewer-ui" / "home.png"
        self.assertEqual(Path(out.rstrip("\n")), expected)
        self.assertTrue(out.rstrip("\n").replace("\\", "/").endswith(
            "factory-browse/004-x-reviewer-ui/home.png"))
        self.assertTrue(expected.parent.is_dir())
        self.assertEqual(self.runner.calls, [self.session() + ["screenshot", str(expected)]])

    def test_eval_prints_the_backend_output_unchanged(self):
        runner = FakeRunner([(0, "\"Factory\"\n  two\n", "")])
        code, out, err = self.run_main(JOB, "ux", "eval", "document.title", runner=runner)
        self.assertEqual((code, out, err), (0, "\"Factory\"\n  two\n", ""))
        self.assertEqual(runner.calls, [self.session("ux") + ["eval", "{\ndocument.title\n}"]])

    def test_eval_runs_the_expression_in_its_own_block(self):
        runner = FakeRunner([(0, "1\n", "")])
        code, out, err = self.run_main(JOB, "ui", "eval", "const a=1; a", runner=runner)
        self.assertEqual((code, out, err), (0, "1\n", ""))
        self.assertEqual(runner.calls, [self.session() + ["eval", "{\nconst a=1; a\n}"]])

    def test_click(self):
        code, out, err = self.run_main(JOB, "ui", "click", ".card")
        self.assertEqual((code, out, err), (0, "CLICKED .card\n", ""))
        self.assertEqual(self.runner.calls, [self.session() + ["click", ".card"]])

    def test_focus(self):
        code, out, err = self.run_main(JOB, "ui", "focus", ".card")
        self.assertEqual((code, out, err), (0, "FOCUSED .card\n", ""))
        self.assertEqual(self.runner.calls, [self.session() + ["focus", ".card"]])

    def test_press(self):
        code, out, err = self.run_main(JOB, "ux", "press", "Shift+Tab")
        self.assertEqual((code, out, err), (0, "PRESSED Shift+Tab\n", ""))
        self.assertEqual(self.runner.calls, [self.session("ux") + ["press", "Shift+Tab"]])

    def test_builder_lens_uses_its_own_session_and_port(self):
        code, out, err = self.run_main(JOB, "builder", "open", "dashboard.html", "1280", "900")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.runner.calls, [
            [CLI, "--session", "004-x-builder", "set", "viewport", "1280", "900"],
            [CLI, "--session", "004-x-builder", "open", "http://localhost:5140/dashboard.html"],
        ])
        self.assertEqual(out, "OPENED http://localhost:5140/dashboard.html 1280x900\n")

    def test_builder_screenshot_and_close_follow_its_session(self):
        code, out, err = self.run_main(JOB, "builder", "screenshot", "home")
        self.assertEqual((code, err), (0, ""))
        expected = self.temp_root.resolve() / "factory-browse" / "004-x-builder" / "home.png"
        self.assertEqual(Path(out.rstrip("\n")), expected)
        code, out, err = self.run_main(JOB, "builder", "close")
        self.assertEqual((code, out, err), (0, "CLOSED 004-x-builder\n", ""))

    def test_close(self):
        code, out, err = self.run_main(JOB, "ux", "close")
        self.assertEqual((code, out, err), (0, "CLOSED 004-x-reviewer-ux\n", ""))
        self.assertEqual(self.runner.calls, [self.session("ux") + ["close"]])

    # ---- refusals: exit 2, one line, no backend call ------------------------

    def test_bad_paths_are_refused(self):
        for path in ("/a b", "/a\tb", "/a\x01b", "a b"):
            with self.subTest(path=path):
                self.assert_refused(JOB, "ui", "open", path, "1280", "900")

    def test_path_without_a_leading_slash_is_taken_from_the_root(self):
        code, out, err = self.run_main(JOB, "ui", "open", "dashboard.html", "1280", "900")
        self.assertEqual((code, err), (0, ""))
        calls = self.runner.calls
        self.runner = FakeRunner()
        code, out2, err = self.run_main(JOB, "ui", "open", "/dashboard.html", "1280", "900")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(calls, self.runner.calls)
        self.assertEqual(calls, [
            self.session() + ["set", "viewport", "1280", "900"],
            self.session() + ["open", "http://localhost:5142/dashboard.html"],
        ])
        self.assertEqual(out, out2)

    def test_scheme_and_at_paths_stay_on_localhost(self):
        for path, url in (("http://x", "http://localhost:5142/http://x"),
                          ("@evil.com/", "http://localhost:5142/@evil.com/")):
            with self.subTest(path=path):
                self.runner = FakeRunner()
                code, out, err = self.run_main(JOB, "ui", "open", path, "1280", "900")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.runner.calls[1], self.session() + ["open", url])

    def msys_root(self):
        """A temporary MSYS root with a space in its name, written with `/` and
        ending in one. Where the system has no drive paths, a made-up drive
        path whose file check is substituted."""
        folder = self.dir / "Fake Git"
        (folder / "usr" / "bin").mkdir(parents=True)
        (folder / "usr" / "bin" / "msys-2.0.dll").write_text("", encoding="utf-8")
        if self.dir.drive:
            return folder.as_posix() + "/"
        root = "C:/Fake Git/"
        check = mock.patch.object(factory_browse, "is_msys_root",
                                  side_effect=lambda found: found == root)
        check.start()
        self.addCleanup(check.stop)
        return root

    def assert_opens(self, path, url_path):
        self.runner = FakeRunner()
        code, out, err = self.run_main(JOB, "ui", "open", path, "1280", "900")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.runner.calls[1],
                         self.session() + ["open", "http://localhost:5142" + url_path])

    def test_empty_path_and_slash_open_the_root_page(self):
        for path in ("", "/"):
            with self.subTest(path=path):
                self.assert_opens(path, "/")

    def test_rewritten_msys_paths_are_restored(self):
        root = self.msys_root()
        for path, url_path in ((root, "/"), (root + "runs/x", "/runs/x"),
                               ("#" + root + "runs/x", "/#/runs/x"),
                               ("#/runs/x", "/#/runs/x")):
            with self.subTest(path=path):
                self.assert_opens(path, url_path)

    def test_restored_path_with_a_space_is_refused(self):
        self.assert_refused(JOB, "ui", "open", self.msys_root() + "a b", "1280", "900")

    def test_drive_path_is_refused_with_a_hint(self):
        root = self.msys_root()
        outside = root.replace("Fake Git", "other") + "dashboard.html"
        no_slash = root.rstrip("/")
        for path in (outside, "#" + outside, no_slash, "c:dashboard.html", "#C:/x"):
            with self.subTest(path=path):
                code, out, err = self.run_main(JOB, "ui", "open", path, "1280", "900")
                self.assert_one_line_error(code, out, err, 2)
                self.assertIn("without the leading /", err)
                self.assertIn("open dashboard.html <width> <height>", err)
                self.assertEqual(self.runner.calls, [])

    def test_bad_lens_is_refused(self):
        self.assert_refused(JOB, "code", "close")

    def test_bad_lens_message_names_every_lens(self):
        code, out, err = self.run_main(JOB, "x", "close")
        self.assert_one_line_error(code, out, err, 2)
        for lens in ("builder", "ui", "ux"):
            self.assertIn(lens, err)
        self.assertEqual(self.runner.calls, [])

    def test_bad_job_ids_are_refused(self):
        for job in ("x", "04-x", "004", "004-X", "004-x-", "../004-x"):
            with self.subTest(job=job):
                self.assert_refused(job, "ui", "close")

    def test_bad_command_is_refused(self):
        self.assert_refused(JOB, "ui", "viewport", "1280", "900")

    def test_wrong_argument_counts_are_refused(self):
        for argv in ([], [JOB], [JOB, "ui"], [JOB, "ui", "open", "/", "1280"],
                     [JOB, "ui", "close", "now"], [JOB, "ui", "wait"]):
            with self.subTest(argv=argv):
                self.assert_refused(*argv)

    def test_bad_numbers_are_refused(self):
        for width, height in (("50", "900"), ("1280", "4001"), ("+500", "900"),
                              ("1e3", "900"), ("1280", "")):
            with self.subTest(size=(width, height)):
                self.assert_refused(JOB, "ui", "open", "/", width, height)
        for ms in ("0", "60001", "-1", "1.5"):
            with self.subTest(ms=ms):
                self.assert_refused(JOB, "ui", "wait", ms)

    def test_bad_screenshot_names_are_refused(self):
        for name in ("../x", "a/b", "-x", "", "a.png", "_x"):
            with self.subTest(name=name):
                self.assert_refused(JOB, "ui", "screenshot", name)
        self.assertFalse(self.temp_root.exists())

    def test_expression_starting_with_a_dash_is_refused(self):
        self.assert_refused(JOB, "ui", "eval", "--help")
        self.assert_refused(JOB, "ui", "eval", "")

    def test_selector_starting_with_a_dash_is_refused(self):
        self.assert_refused(JOB, "ui", "click", "-x")
        self.assert_refused(JOB, "ui", "click", "")
        self.assert_refused(JOB, "ui", "focus", "--x")
        self.assert_refused(JOB, "ui", "focus", "")

    def test_bad_keys_are_refused(self):
        for key in ("", "-x", "a b", "Shift+", "+Tab", "a;b"):
            with self.subTest(key=key):
                self.assert_refused(JOB, "builder", "press", key)

    def test_missing_config_is_refused(self):
        self.shipped.unlink()
        self.assert_refused(JOB, "ui", "close")

    def test_invalid_config_is_refused(self):
        self.shipped.write_text("{not json", encoding="utf-8")
        self.assert_refused(JOB, "ui", "close")

    def test_missing_or_bad_ports_are_refused(self):
        for ports in (None, {"base": 5100}, {"base": "5100", "step": 10},
                      {"base": 5100, "step": True}):
            with self.subTest(ports=ports):
                config = dict(CONFIG)
                if ports is None:
                    del config["ports"]
                else:
                    config["ports"] = ports
                self.shipped.write_text(json.dumps(config), encoding="utf-8")
                self.assert_refused(JOB, "ui", "close")

    # ---- backend failures: exit 1 ------------------------------------------

    def test_failing_viewport_makes_no_open_call(self):
        runner = FakeRunner([(1, "", "Unknown command\nmore\n")])
        code, out, err = self.run_main(JOB, "ui", "open", "/", "1280", "900", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        self.assertIn("agent-browser", err)
        self.assertIn("set viewport failed: Unknown command more", err)
        self.assertEqual(runner.calls, [self.session() + ["set", "viewport", "1280", "900"]])

    def test_failure_detail_falls_back_to_stdout_then_the_exit_code(self):
        for answer, detail in (((3, "out text\n", "  \n"), "out text"), ((3, "", ""), "exit 3")):
            with self.subTest(answer=answer):
                code, out, err = self.run_main(JOB, "ui", "close", runner=FakeRunner([answer]))
                self.assert_one_line_error(code, out, err, 1)
                self.assertEqual(err, f"factory_browse: agent-browser close failed: {detail}\n")

    def test_runner_error_is_one_line(self):
        def runner(args):
            raise factory_browse.BrowseError("cannot run agent-browser: gone")

        code, out, err = self.run_main(JOB, "ui", "close", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        self.assertEqual(err, "factory_browse: cannot run agent-browser: gone\n")

    # ---- open retries a refused connection ----------------------------------

    REFUSAL = (1, "", "page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:5142/\n")
    OPEN = ["open", "http://localhost:5142/"]

    def test_open_retries_while_the_connection_is_refused(self):
        refused_on_stdout = (1, "net::ERR_CONNECTION_REFUSED\n", "")
        runner = FakeRunner([(0, "", ""), self.REFUSAL, refused_on_stdout])
        code, out, err = self.run_main(JOB, "ui", "open", "/", "1280", "900", runner=runner)
        self.assertEqual((code, out, err), (0, "OPENED http://localhost:5142/ 1280x900\n", ""))
        self.assertEqual(runner.calls, [self.session() + ["set", "viewport", "1280", "900"]]
                         + [self.session() + self.OPEN] * 3)
        self.assertEqual(self.clock.sleeps, [0.5, 0.5])

    def test_open_gives_up_at_the_limit_with_the_last_error(self):
        calls = []

        def runner(args):
            calls.append(args[3])
            self.clock.now += 1  # each call takes time too
            if args[3] == "set":
                return 0, "", ""
            return 1, "", f"net::ERR_CONNECTION_REFUSED attempt {calls.count('open')}"

        start = self.clock.now
        code, out, err = self.run_main(JOB, "ui", "open", "/", "1280", "900", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        attempts = calls.count("open")
        self.assertGreater(attempts, 1)
        self.assertEqual(err, f"factory_browse: agent-browser open failed: "
                              f"net::ERR_CONNECTION_REFUSED attempt {attempts}\n")
        self.assertLessEqual(sum(self.clock.sleeps), 10)
        self.assertEqual(len(self.clock.sleeps), attempts - 1)
        # the last call starts within 10 seconds of the first one
        self.assertLessEqual(self.clock.now - 1 - (start + 1), 10)

    def test_open_does_not_retry_another_error(self):
        runner = FakeRunner([(0, "", ""), (1, "", "net::ERR_NAME_NOT_RESOLVED")])
        code, out, err = self.run_main(JOB, "ui", "open", "/", "1280", "900", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        self.assertEqual(runner.calls[1:], [self.session() + self.OPEN])
        self.assertEqual(self.clock.sleeps, [])

    def test_refused_viewport_is_not_retried(self):
        runner = FakeRunner([self.REFUSAL])
        code, out, err = self.run_main(JOB, "ui", "open", "/", "1280", "900", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        self.assertEqual(runner.calls, [self.session() + ["set", "viewport", "1280", "900"]])
        self.assertEqual(self.clock.sleeps, [])

    # ---- eval accepts a top-level return ------------------------------------

    ILLEGAL = (1, "", "SyntaxError: Illegal return statement\n")

    def test_eval_with_a_return_runs_again_as_a_function(self):
        for first in (self.ILLEGAL, (1, self.ILLEGAL[2], "")):
            with self.subTest(first=first):
                runner = FakeRunner([first, (0, "1\n", "")])
                code, out, err = self.run_main(JOB, "ui", "eval", "return 1", runner=runner)
                self.assertEqual((code, out, err), (0, "1\n", ""))
                self.assertEqual(runner.calls, [
                    self.session() + ["eval", "{\nreturn 1\n}"],
                    self.session() + ["eval", "(() => {\nreturn 1\n})()"],
                ])

    def test_eval_does_not_run_again_after_another_error(self):
        runner = FakeRunner([(1, "", "ReferenceError: x is not defined")])
        code, out, err = self.run_main(JOB, "ui", "eval", "x", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        self.assertEqual(len(runner.calls), 1)

    def test_eval_reports_the_second_calls_error(self):
        runner = FakeRunner([self.ILLEGAL, self.ILLEGAL[:2] + ("second: Illegal return statement",)])
        code, out, err = self.run_main(JOB, "ui", "eval", "return 1", runner=runner)
        self.assert_one_line_error(code, out, err, 1)
        self.assertEqual(err, "factory_browse: agent-browser eval failed: "
                              "second: Illegal return statement\n")
        self.assertEqual(len(runner.calls), 2)

    # ---- the default runner and a batch-file backend -------------------------

    def run_default_runner(self, resolved, *argv, node=None):
        """Run main with the default runner, the backend resolving to resolved
        and node to node."""
        done = mock.Mock(returncode=0, stdout=b"ok\n", stderr=b"")
        which = {CLI: resolved, "node": node}.get
        with mock.patch.object(factory_browse.shutil, "which", side_effect=which), \
                mock.patch.object(factory_browse.subprocess, "run", return_value=done) as run:
            code, out, err = self.run_main(*argv, runner=factory_browse.run_command)
        return code, out, err, run

    def write_shim(self, target, node_exe=False, create=True):
        """An npm cmd-shim in a new folder that runs target (relative, with \\),
        creating the target file unless not create; return the shim's path and
        its folder."""
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        shim = folder / "agent-browser.cmd"
        shim.write_text(
            "@ECHO off\r\nGOTO start\r\n:find_dp0\r\nSET dp0=%~dp0\r\nEXIT /b\r\n"
            ":start\r\nSETLOCAL\r\nCALL :find_dp0\r\n\r\n"
            "IF EXIST \"%dp0%\\node.exe\" (\r\n  SET \"_prog=%dp0%\\node.exe\"\r\n"
            ") ELSE (\r\n  SET \"_prog=node\"\r\n  SET PATHEXT=%PATHEXT:;.JS;=;%\r\n)\r\n\r\n"
            "endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & \"%_prog%\"  "
            f"\"%dp0%\\{target}\" %*\r\n", encoding="utf-8", newline="")
        if create:
            path = folder / target.replace("\\", "/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        if node_exe:
            (folder / "node.exe").write_text("", encoding="utf-8")
        return str(shim), folder

    def unparsable_shim(self):
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        shim = folder / "agent-browser.CMD"
        shim.write_text("@ECHO off\r\n\"C:\\tools\\run.exe\" %*\r\n", encoding="utf-8",
                        newline="")
        return str(shim)

    def test_tilde_dp0_shim_runs_its_target_directly(self):
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        shim = folder / "agent-browser.CMD"
        shim.write_text("@ECHO off\r\n\"%~dp0\\node_modules\\agent-browser\\bin\\ab.exe\" %*\r\n",
                        encoding="utf-8", newline="")
        exe = folder / "node_modules" / "agent-browser" / "bin" / "ab.exe"
        exe.parent.mkdir(parents=True)
        exe.write_text("", encoding="utf-8")
        code, out, err, run = self.run_default_runner(str(shim), JOB, "ui", "eval", self.UNSAFE)
        self.assertEqual((code, out, err), (0, "ok\n", ""))
        self.assertEqual(run.call_args.args[0], [
            str(exe), "--session", "004-x-reviewer-ui", "eval", self.BLOCK])

    UNSAFE = 'a" & b | c < d > e ^ f % g ! h'
    BLOCK = "{\n" + UNSAFE + "\n}"

    def test_js_shim_runs_through_node_on_path_with_arguments_unchanged(self):
        shim, folder = self.write_shim("node_modules\\agent-browser\\bin\\agent-browser.js")
        node = str(self.dir / "bin" / "node")
        code, out, err, run = self.run_default_runner(
            shim, JOB, "ui", "eval", self.UNSAFE, node=node)
        self.assertEqual((code, out, err), (0, "ok\n", ""))
        script = folder / "node_modules" / "agent-browser" / "bin" / "agent-browser.js"
        self.assertEqual(run.call_args.args[0], [
            node, str(script), "--session", "004-x-reviewer-ui", "eval", self.BLOCK])

    def test_js_shim_prefers_the_node_exe_beside_it(self):
        shim, folder = self.write_shim("node_modules\\agent-browser\\bin\\agent-browser.js",
                                       node_exe=True)
        code, out, err, run = self.run_default_runner(
            shim, JOB, "ui", "eval", self.UNSAFE, node=str(self.dir / "bin" / "node"))
        self.assertEqual((code, out, err), (0, "ok\n", ""))
        script = folder / "node_modules" / "agent-browser" / "bin" / "agent-browser.js"
        self.assertEqual(run.call_args.args[0], [
            str(folder / "node.exe"), str(script), "--session", "004-x-reviewer-ui",
            "eval", self.BLOCK])

    def test_exe_shim_runs_its_target_directly(self):
        shim, folder = self.write_shim("node_modules\\agent-browser\\bin\\agent-browser.EXE")
        code, out, err, run = self.run_default_runner(shim, JOB, "ux", "eval", self.UNSAFE)
        self.assertEqual((code, out, err), (0, "ok\n", ""))
        exe = folder / "node_modules" / "agent-browser" / "bin" / "agent-browser.EXE"
        self.assertEqual(run.call_args.args[0], [
            str(exe), "--session", "004-x-reviewer-ux", "eval", self.BLOCK])

    def test_shim_target_may_climb_out_of_its_folder(self):
        shim, folder = self.write_shim("..\\pkg\\cli.js")
        node = str(self.dir / "bin" / "node")
        code, out, err, run = self.run_default_runner(shim, JOB, "ui", "close", node=node)
        self.assertEqual((code, out, err), (0, "CLOSED 004-x-reviewer-ui\n", ""))
        self.assertEqual(run.call_args.args[0][:2], [node, str(folder / ".." / "pkg" / "cli.js")])

    def test_shim_whose_target_is_missing_or_unsuitable_falls_back(self):
        for target, create in (("node_modules\\x\\cli.js", False),
                               ("node_modules\\x\\cli.sh", True),
                               ("node_modules\\%X%\\cli.js", True)):
            with self.subTest(target=target):
                shim, folder = self.write_shim(target, create=create)
                code, out, err, run = self.run_default_runner(
                    shim, JOB, "ui", "eval", "a&b", node="/usr/bin/node")
                self.assert_one_line_error(code, out, err, 2)
                self.assertIn("batch file", err)
                run.assert_not_called()

    def test_unparsable_shim_refuses_metacharacters_before_any_call(self):
        shim = self.unparsable_shim()
        code, out, err, run = self.run_default_runner(
            shim, JOB, "ui", "eval", "a & b", node="/usr/bin/node")
        self.assert_one_line_error(code, out, err, 2)
        self.assertIn("batch file", err)
        run.assert_not_called()

    def test_js_shim_with_no_node_cannot_run(self):
        shim, folder = self.write_shim("node_modules\\agent-browser\\bin\\agent-browser.js")
        code, out, err, run = self.run_default_runner(shim, JOB, "ui", "close", node=None)
        self.assert_one_line_error(code, out, err, 1)
        self.assertIn("cannot run", err)
        run.assert_not_called()

    def test_js_shim_whose_node_is_a_batch_file_refuses_metacharacters(self):
        shim, folder = self.write_shim("node_modules\\agent-browser\\bin\\agent-browser.js")
        node = str(self.dir / "nodejs" / "node.cmd")
        code, out, err, run = self.run_default_runner(
            shim, JOB, "ui", "eval", "a & b", node=node)
        self.assert_one_line_error(code, out, err, 2)
        self.assertIn("batch file", err)
        run.assert_not_called()
        code, out, err, run = self.run_default_runner(
            shim, JOB, "ui", "click", "a b", node=node)
        self.assertEqual((code, out, err), (0, "CLICKED a b\n", ""))
        self.assertEqual(run.call_args.args[0][:2], [node, str(
            folder / "node_modules" / "agent-browser" / "bin" / "agent-browser.js")])

    def test_batch_backend_refuses_interpreter_metacharacters_before_any_call(self):
        shim = self.unparsable_shim()
        for argv in ([JOB, "ui", "eval", 'a" & echo INJECTED & "b'],
                     [JOB, "ui", "eval", "a && b"],
                     [JOB, "ui", "click", "a|b"],
                     [JOB, "ui", "eval", "%PATH%"],
                     [JOB, "ui", "eval", "a^b"],
                     [JOB, "ui", "eval", "a!b"],
                     [JOB, "ui", "eval", "a\nb"],
                     [JOB, "ui", "open", "/x&calc", "1280", "900"],
                     [JOB, "ui", "open", "/x?a=1<2", "1280", "900"]):
            with self.subTest(argv=argv):
                code, out, err, run = self.run_default_runner(shim, *argv)
                self.assert_one_line_error(code, out, err, 2)
                self.assertIn("batch file", err)
                run.assert_not_called()

    def test_batch_backend_runs_arguments_without_metacharacters(self):
        shim = self.unparsable_shim()
        code, out, err, run = self.run_default_runner(shim, JOB, "ui", "click", "#x b")
        self.assertEqual((code, out, err), (0, "CLICKED #x b\n", ""))
        self.assertEqual(run.call_args.args[0], [
            shim, "--session", "004-x-reviewer-ui", "click", "#x b"])

    def test_batch_backend_refuses_every_eval(self):
        shim = self.unparsable_shim()
        code, out, err, run = self.run_default_runner(shim, JOB, "ui", "eval", "document.title")
        self.assert_one_line_error(code, out, err, 2)
        self.assertIn("batch file", err)
        run.assert_not_called()

    def test_non_batch_backend_passes_metacharacters_as_data(self):
        program = "/usr/local/bin/agent-browser"
        code, out, err, run = self.run_default_runner(program, JOB, "ux", "eval", "a && b")
        self.assertEqual((code, out, err), (0, "ok\n", ""))
        self.assertEqual(run.call_args.args[0],
                         [program, "--session", "004-x-reviewer-ux", "eval", "{\na && b\n}"])

    def test_run_command_itself_refuses_a_batch_metacharacter(self):
        with mock.patch.object(factory_browse.shutil, "which",
                               return_value=self.unparsable_shim()), \
                mock.patch.object(factory_browse.subprocess, "run") as run:
            with self.assertRaises(factory_browse.UsageError):
                factory_browse.run_command(["b", "eval", "a&b"])
        run.assert_not_called()

    def test_real_runner_with_a_missing_program_exits_1(self):
        missing = "factory-browse-no-such-program-0175"
        with mock.patch.object(factory_browse, "BROWSER_CLI", missing):
            code, out, err = self.run_main(JOB, "ui", "close",
                                           runner=factory_browse.run_command)
        self.assert_one_line_error(code, out, err, 1)
        self.assertIn(f"cannot run {missing}", err)


if __name__ == "__main__":
    unittest.main()
