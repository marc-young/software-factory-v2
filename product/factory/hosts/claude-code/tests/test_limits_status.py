"""Conformance tests for the Claude Code limits recorder (spec 024 US4.2, 018 US1).

fixtures/limits-status/ holds status-line inputs as the host sends them. The
tests run the recorder with a snapshot in a temporary folder and a fixed
current time. They never touch the real factory/limits.json.
"""

import sys

sys.dont_write_bytecode = True

import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "limits-status"
SCRIPT = ADAPTER_DIR / "limits_status.py"

_spec = importlib.util.spec_from_file_location("claude_code_limits_status", SCRIPT)
limits_status = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(limits_status)

NOW = datetime(2025, 12, 1, 9, 30, tzinfo=timezone.utc)
SHORT = {"name": "5h", "used_percentage": 42.0, "resets_at": "2025-12-01T12:00:00Z"}
LONG = {"name": "wk", "used_percentage": 17.6, "resets_at": "2025-12-06T08:00:00Z"}


class LimitsStatusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.snapshot = Path(tmp.name) / "limits.json"

    def run_recorder(self, stdin):
        out = io.StringIO()
        code = limits_status.main(path=self.snapshot, now=NOW, stdin=io.StringIO(stdin), out=out)
        return code, out.getvalue()

    def fixture(self, name):
        return (FIXTURES / f"{name}.json").read_text(encoding="utf-8")

    def saved(self):
        return json.loads(self.snapshot.read_text(encoding="utf-8"))

    def test_us4_2_host_windows_become_short_and_long(self):
        code, out = self.run_recorder(self.fixture("full"))
        self.assertEqual((code, out), (0, "5h 42% · wk 18%\n"))
        self.assertEqual(self.saved(), {"updated_at": "2025-12-01T09:30:00Z", "short": SHORT, "long": LONG})

    def test_missing_window_is_empty(self):
        code, out = self.run_recorder(self.fixture("short-only"))
        self.assertEqual((code, out), (0, "5h 42% · long --\n"))
        self.assertEqual(self.saved(), {"updated_at": "2025-12-01T09:30:00Z", "short": SHORT, "long": None})

    def test_no_valid_window_prints_empty_figures_and_keeps_the_snapshot(self):
        cases = {
            "no rate_limits": self.fixture("no-rate-limits"),
            "non-numeric percentage": self.fixture("bad-percentage"),
            "invalid JSON": "{not json",
            "empty stdin": "",
            "not an object": "[1, 2]",
            "rate_limits not an object": json.dumps({"rate_limits": [42]}),
            "reset not a number": json.dumps(
                {"rate_limits": {"five_hour": {"used_percentage": 42, "resets_at": "2025-12-01T12:00:00Z"}}}),
            "reset out of range": json.dumps(
                {"rate_limits": {"five_hour": {"used_percentage": 42, "resets_at": 1e300}}}),
        }
        for label, stdin in cases.items():
            with self.subTest(case=label):
                self.snapshot.write_text("existing\n", encoding="utf-8")
                code, out = self.run_recorder(stdin)
                self.assertEqual((code, out), (0, "short -- · long --\n"))
                self.assertEqual(self.snapshot.read_text(encoding="utf-8"), "existing\n")

    def test_translate_gives_neutral_windows(self):
        self.assertEqual(limits_status.translate(self.fixture("full")), {"short": SHORT, "long": LONG})

    def test_script_always_exits_0_without_stderr(self):
        # No valid window, so the core neither reads nor writes the real snapshot.
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for stdin in ("", "{not json", self.fixture("no-rate-limits")):
            with self.subTest(stdin=stdin):
                result = subprocess.run([sys.executable, "-B", str(SCRIPT)], input=stdin.encode("utf-8"),
                                        capture_output=True, env=env)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, b"")
                self.assertEqual(result.stdout.decode("utf-8"), "short -- · long --\n")


if __name__ == "__main__":
    unittest.main()
