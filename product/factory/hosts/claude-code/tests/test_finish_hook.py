"""Conformance tests for the Claude Code finish hook (spec 024 US4.1, 005 US3).

fixtures/finish-hook/ holds a host hook input (stop.json, with {host_home} in
its paths) and subagent transcripts under home/. The tests copy the home into a
temporary host home and run the hook with a fake nudge, a script in a
temporary folder that records its arguments and exits as told. They never read
the real host home, a real job folder or the real nudge.
"""

import sys

sys.dont_write_bytecode = True

import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "finish-hook"
HOOK = ADAPTER_DIR / "finish_hook.py"
sys.path.insert(0, str(ADAPTER_DIR))

_spec = importlib.util.spec_from_file_location("claude_code_finish_hook", HOOK)
finish_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(finish_hook)

BLOCK_TEXT = "NUDGE: BLOCK: the project checks exited 1\nFix the failure and finish again.\n"


class TestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.home = self.dir / "home"
        shutil.copytree(FIXTURES / "home", self.home)
        self.env = {"CLAUDE_CONFIG_DIR": str(self.home)}
        self.calls = self.dir / "calls.json"

    def hook_input(self, agent="f1", again=False):
        value = json.loads((FIXTURES / "stop.json").read_text(encoding="utf-8"))
        for key, item in value.items():
            if isinstance(item, str):
                value[key] = item.replace("{host_home}", self.home.as_posix())
        value["agent_transcript_path"] = value["agent_transcript_path"].replace("agent-f1", f"agent-{agent}")
        value["stop_hook_active"] = again
        return json.dumps(value)

    def fake_nudge(self, code, stdout="", stderr=""):
        script = self.dir / "fake_nudge.py"
        script.write_text(
            "import json, sys\n"
            f"with open({str(self.calls)!r}, 'w', encoding='utf-8') as f:\n"
            "    json.dump(sys.argv[1:], f)\n"
            f"sys.stdout.write({stdout!r})\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.exit({code})\n",
            encoding="utf-8",
        )
        return [sys.executable, "-B", str(script)]

    def run_hook(self, stdin, nudge):
        out, err = io.StringIO(), io.StringIO()
        code = finish_hook.main(stdin=io.StringIO(stdin), out=out, err=err, env=self.env, nudge=nudge)
        return code, out.getvalue(), err.getvalue()

    def nudge_args(self):
        if not self.calls.exists():
            return None
        return json.loads(self.calls.read_text(encoding="utf-8"))

    def assert_allowed_quietly(self, code, out, err):
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertLessEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)


class FinishHookTest(TestCase):
    def test_us4_1a_nudge_gets_the_job_id(self):
        code, out, err = self.run_hook(self.hook_input(), self.fake_nudge(0, "NUDGE: ALLOW: ok\n"))
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertEqual(self.nudge_args(), ["007-fix-thing"])

    def test_us4_1a_stop_after_a_block_adds_again(self):
        self.run_hook(self.hook_input(again=True), self.fake_nudge(0, "NUDGE: ALLOW: again\n"))
        self.assertEqual(self.nudge_args(), ["007-fix-thing", "--again"])

    def test_us4_1b_nudge_exit_1_blocks_with_its_stdout_as_the_reason(self):
        code, out, err = self.run_hook(self.hook_input(), self.fake_nudge(1, BLOCK_TEXT))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertEqual(json.loads(out), {"decision": "block", "reason": BLOCK_TEXT})

    def test_us4_1c_nudge_exit_0_allows_with_empty_stdout(self):
        code, out, err = self.run_hook(self.hook_input(), self.fake_nudge(0, "NUDGE: ALLOW: ok\n"))
        self.assertEqual((code, out, err), (0, "", ""))

    def test_us4_1d_wrapped_first_prompt_still_gives_the_id(self):
        self.run_hook(self.hook_input(agent="f2"), self.fake_nudge(0))
        self.assertEqual(self.nudge_args(), ["012-wrapped"])

    def test_us4_1e_id_comes_from_the_first_prompt_not_a_later_one(self):
        self.run_hook(self.hook_input(), self.fake_nudge(0))
        self.assertNotIn("999-other-job", self.nudge_args())
        self.assertEqual(self.nudge_args(), ["007-fix-thing"])


class AllowTest(TestCase):
    def test_no_job_line_on_the_first_line_allows_without_the_nudge(self):
        result = self.run_hook(self.hook_input(agent="f3"), self.fake_nudge(1, BLOCK_TEXT))
        self.assert_allowed_quietly(*result)
        self.assertIsNone(self.nudge_args())

    def test_unparseable_transcript_allows_without_the_nudge(self):
        result = self.run_hook(self.hook_input(agent="f4"), self.fake_nudge(1, BLOCK_TEXT))
        self.assert_allowed_quietly(*result)
        self.assertIsNone(self.nudge_args())

    def test_missing_transcript_allows_without_the_nudge(self):
        result = self.run_hook(self.hook_input(agent="gone"), self.fake_nudge(1, BLOCK_TEXT))
        self.assert_allowed_quietly(*result)
        self.assertIn("agent-gone", result[2])
        self.assertIsNone(self.nudge_args())

    def test_transcript_outside_the_host_home_allows_without_the_nudge(self):
        outside = self.dir / "agent-f1.jsonl"
        shutil.copy(self.home / "projects" / "project" / "sess-8" / "subagents" / "agent-f1.jsonl", outside)
        value = json.loads(self.hook_input())
        value["agent_transcript_path"] = str(outside)
        result = self.run_hook(json.dumps(value), self.fake_nudge(1, BLOCK_TEXT))
        self.assert_allowed_quietly(*result)
        self.assertIsNone(self.nudge_args())

    def test_bad_hook_input_allows_without_the_nudge(self):
        for stdin in ("", "not json", "[1, 2]", json.dumps({"stop_hook_active": False})):
            with self.subTest(stdin=stdin):
                result = self.run_hook(stdin, self.fake_nudge(1, BLOCK_TEXT))
                self.assert_allowed_quietly(*result)
                self.assertIsNone(self.nudge_args())

    def test_nudge_usage_error_or_other_exit_allows(self):
        for code in (2, 3):
            with self.subTest(code=code):
                result = self.run_hook(
                    self.hook_input(), self.fake_nudge(code, "", "factory_nudge: no job 007-fix-thing\nmore\n"))
                self.assert_allowed_quietly(*result)
                self.assertIn(f"exited {code}", result[2])
                self.assertEqual(self.nudge_args(), ["007-fix-thing"])

    def test_nudge_that_cannot_start_allows(self):
        result = self.run_hook(self.hook_input(), [str(self.dir / "no-such-program")])
        self.assert_allowed_quietly(*result)

    def test_script_with_bad_input_shows_no_traceback(self):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.home), PYTHONDONTWRITEBYTECODE="1")
        for stdin in ("not json", self.hook_input(agent="gone")):
            with self.subTest(stdin=stdin):
                result = subprocess.run([sys.executable, "-B", str(HOOK)], input=stdin, capture_output=True,
                                        text=True, env=env, cwd=self.dir)
                self.assert_allowed_quietly(result.returncode, result.stdout, result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
