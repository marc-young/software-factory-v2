"""Tests for the resume planner (spec 018 User Story 2).

Every test passes a fixed current time and a snapshot path in a temporary
directory to the planner, so the product snapshot is never read. Expected
local fields are computed from the same aware datetime, so the tests pass in
any machine time zone.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import re
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_resume

NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
CRON = re.compile(r"^\d{1,2} \d{1,2} \d{1,2} \d{1,2} \*$")


def iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def win(name, used, resets):
    return {"name": name, "used_percentage": used, "resets_at": iso(resets)}


def expected(target):
    """The cron and local time for a target with whole seconds already zero."""
    local = target.astimezone()
    cron = f"{local.minute} {local.hour} {local.day} {local.month} *"
    return cron, local.strftime("%Y-%m-%d %H:%M")


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "limits.json"

    def save(self, short=None, long=None):
        snapshot = {"updated_at": iso(NOW - timedelta(minutes=5)), "short": short, "long": long}
        self.write(json.dumps(snapshot, indent=2) + "\n")

    def write(self, text):
        self.path.write_bytes(text.encode("utf-8"))

    def run_main(self, argv=(), now=NOW):
        out, err = io.StringIO(), io.StringIO()
        code = factory_resume.main(list(argv), path=self.path, now=now, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def plan(self, now=NOW):
        code, out, err = self.run_main(now=now)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertTrue(out.endswith("\n"))
        self.assertEqual(out.count("\n"), 1)
        fields = out[:-1].split("\t")
        self.assertEqual(len(fields), 3)
        self.assertRegex(fields[0], CRON)
        return fields

    def assert_plan(self, target, first_word, now=NOW):
        cron, local_time, reason = self.plan(now)
        self.assertEqual((cron, local_time), expected(target))
        self.assertEqual(reason.split()[0], first_word)

    def test_us2_1_long_window_at_95_or_more_wins(self):
        long_reset = NOW + timedelta(days=2, hours=3)
        for used in (95.0, 99):
            with self.subTest(used=used):
                self.save(short=win("five-hour", 40, NOW + timedelta(minutes=30)),
                          long=win("weekly", used, long_reset))
                self.assert_plan(long_reset + timedelta(minutes=3), "long")

    def test_us2_2_long_window_under_95_takes_the_short_reset(self):
        short_reset = NOW + timedelta(hours=4, minutes=10)
        self.save(short=win("five-hour", 80, short_reset),
                  long=win("weekly", 94.9, NOW + timedelta(days=2)))
        self.assert_plan(short_reset + timedelta(minutes=3), "short")

    def test_us2_2_long_window_reset_in_the_past_takes_the_short_reset(self):
        short_reset = NOW + timedelta(hours=1)
        self.save(short=win("five-hour", 80, short_reset),
                  long=win("weekly", 99, NOW - timedelta(minutes=1)))
        self.assert_plan(short_reset + timedelta(minutes=3), "short")

    def test_long_under_95_without_a_future_short_reset_falls_back(self):
        self.save(short=None, long=win("weekly", 50, NOW + timedelta(days=2)))
        self.assert_plan(NOW + timedelta(hours=5), "fallback")

    def test_us2_3_no_usable_snapshot_falls_back_to_5_hours(self):
        malformed = {"name": "", "used_percentage": True, "resets_at": "2026-06-01 13:00"}
        cases = {
            "missing": None,
            "invalid JSON": "{not json",
            "JSON array": "[1, 2]",
            "both null": json.dumps({"short": None, "long": None}),
            "both malformed": json.dumps({"short": malformed, "long": malformed}),
            "resets passed": json.dumps({
                "short": win("five-hour", 100, NOW - timedelta(minutes=1)),
                "long": win("weekly", 99, NOW),
            }),
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                if text is None:
                    if self.path.exists():
                        self.path.unlink()
                else:
                    self.write(text)
                self.assert_plan(NOW + timedelta(hours=5), "fallback")

    def test_us2_4_any_argument_is_a_usage_error(self):
        for argv in (["x"], ["--help"], ["-h"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_main(argv)
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertEqual(err.count("\n"), 1)
                self.assertTrue(err.startswith("usage:"))

    def test_us2_4_subprocess_usage_error_has_no_stack_trace(self):
        result = subprocess.run(
            [sys.executable, "-B", "factory/bin/factory_resume.py", "extra"], cwd=PRODUCT_DIR,
            capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertEqual(result.stderr.strip().count(b"\n"), 0)

    def test_fr001_seconds_round_up_to_the_next_minute(self):
        short_reset = datetime(2026, 6, 1, 14, 20, 30, tzinfo=timezone.utc)
        self.save(short=win("five-hour", 80, short_reset))
        self.assert_plan(datetime(2026, 6, 1, 14, 24, tzinfo=timezone.utc), "short")

    def test_fr001_whole_minute_is_not_rounded(self):
        short_reset = datetime(2026, 6, 1, 14, 20, tzinfo=timezone.utc)
        self.save(short=win("five-hour", 80, short_reset))
        self.assert_plan(datetime(2026, 6, 1, 14, 23, tzinfo=timezone.utc), "short")

    def test_fr001_crosses_midnight_and_month_end(self):
        # The resets sit 3 minutes before local midnight, so the target crosses it
        # in the machine's own zone.
        for local_reset in (datetime(2026, 6, 15, 23, 58), datetime(2026, 6, 30, 23, 58),
                            datetime(2026, 12, 31, 23, 59)):
            with self.subTest(reset=local_reset):
                reset = local_reset.astimezone()
                now = reset - timedelta(hours=1)
                self.save(short=win("five-hour", 80, reset))
                target = reset + timedelta(minutes=3)
                cron, local_time, reason = self.plan(now)
                self.assertEqual((cron, local_time), expected(target))
                local = target.astimezone()
                self.assertEqual(local.day, 1 if local_reset.day >= 30 else local_reset.day + 1)
                self.assertEqual(cron.split()[2], str(local.day))
                self.assertEqual(cron.split()[3], str(local.month))

    def test_fr001_cron_has_no_padding(self):
        short_reset = datetime(2026, 1, 2, 3, 1).astimezone()
        self.save(short=win("five-hour", 80, short_reset))
        cron, _, _ = self.plan(short_reset - timedelta(hours=1))
        self.assertEqual(cron, "4 3 2 1 *")


if __name__ == "__main__":
    unittest.main()
