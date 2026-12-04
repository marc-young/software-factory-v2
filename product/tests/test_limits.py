"""Tests for the limits recorder's core (spec 018 User Story 1, spec 024 FR-007).

Every test feeds neutral windows with generic display names, uses a fixed
current time and writes its snapshot in a temporary directory. No host-format
data, real host home or product snapshot is touched.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_limits

NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def win(name, used, resets):
    return {"name": name, "used_percentage": used, "resets_at": iso(resets)}


def saved_win(name, used, resets):
    return {"name": name, "used_percentage": float(used), "resets_at": iso(resets)}


class LimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "limits.json"

    def run_main(self, data, path=None, now=NOW):
        text = data if isinstance(data, str) else json.dumps(data)
        out, err = io.StringIO(), io.StringIO()
        code = factory_limits.main(path=self.path if path is None else path, now=now,
                                   stdin=io.StringIO(text), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def save(self, short=None, long=None, updated=NOW - timedelta(minutes=5)):
        snapshot = {"updated_at": iso(updated), "short": short, "long": long}
        self.path.write_bytes((json.dumps(snapshot, indent=2) + "\n").encode("utf-8"))
        return self.path.read_bytes()

    def snapshot(self):
        return json.loads(self.path.read_bytes().decode("utf-8"))


class BothWindowsTest(LimitsTest):
    def test_us1_1_saves_both_windows_and_prints_them_rounded(self):
        offset = timezone(timedelta(hours=2))
        short_reset = (NOW + timedelta(hours=2)).astimezone(offset)
        data = {"short": {"name": "s5", "used_percentage": 42.4,
                          "resets_at": short_reset.isoformat()},
                "long": win("w7", 17.5, NOW + timedelta(days=3))}
        self.assertIn("+02:00", data["short"]["resets_at"])
        code, out, err = self.run_main(data)
        self.assertEqual(code, 0)
        self.assertEqual(out, "s5 42% · w7 18%\n")
        self.assertEqual(err, "")
        self.assertEqual(self.snapshot(), {
            "updated_at": "2026-06-01T12:00:00Z",
            "short": {"name": "s5", "used_percentage": 42.4,
                      "resets_at": "2026-06-01T14:00:00Z"},
            "long": {"name": "w7", "used_percentage": 17.5,
                     "resets_at": "2026-06-04T12:00:00Z"},
        })

    def test_us1_1_snapshot_uses_lf_line_endings(self):
        self.run_main({"short": win("s5", 1, NOW + timedelta(hours=1))})
        self.assertNotIn(b"\r", self.path.read_bytes())


class NoDataTest(LimitsTest):
    def test_us1_2_no_rate_limit_data_keeps_the_snapshot_and_prints_dashes(self):
        before = self.save(short=saved_win("s5", 40, NOW + timedelta(hours=1)),
                           long=saved_win("w7", 10, NOW + timedelta(days=1)))
        mtime = os.stat(self.path).st_mtime_ns
        for data in ({}, {"short": None, "long": None}):
            with self.subTest(data=data):
                code, out, err = self.run_main(data)
                self.assertEqual(code, 0)
                self.assertEqual(out, "short -- · long --\n")
                self.assertEqual(err, "")
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(os.stat(self.path).st_mtime_ns, mtime)


class OneWindowTest(LimitsTest):
    def test_us1_3_one_valid_window_writes_the_other_empty(self):
        data = {"short": win("s5", 30, NOW + timedelta(hours=3)),
                "long": {"name": "w7", "used_percentage": "x",
                         "resets_at": iso(NOW + timedelta(days=2))}}
        code, out, _ = self.run_main(data)
        self.assertEqual(code, 0)
        self.assertEqual(out, "s5 30% · long --\n")
        snapshot = self.snapshot()
        self.assertIsNone(snapshot["long"])
        self.assertEqual(snapshot["short"]["used_percentage"], 30.0)


class NeverFailsTest(LimitsTest):
    def assert_one_line(self, code, out, err):
        self.assertEqual(code, 0)
        self.assertEqual(out.count("\n"), 1)
        self.assertTrue(out.endswith("\n"))
        self.assertEqual(err, "")

    def test_us1_4_invalid_or_empty_input_prints_a_line(self):
        bool_window = {"short": {"name": "s5", "used_percentage": True,
                                 "resets_at": iso(NOW + timedelta(hours=1))}}
        for data in ("", "not json", "[1]", '{"short": 5}', json.dumps(bool_window)):
            with self.subTest(data=data):
                code, out, err = self.run_main(data)
                self.assert_one_line(code, out, err)
                self.assertEqual(out, "short -- · long --\n")
                self.assertFalse(self.path.exists())

    def test_us1_4_unwritable_folder_prints_the_merged_line(self):
        path = self.dir / "missing" / "limits.json"
        code, out, err = self.run_main({"short": win("s5", 12, NOW + timedelta(hours=1))},
                                       path=path)
        self.assert_one_line(code, out, err)
        self.assertEqual(out, "s5 12% · long --\n")
        self.assertFalse(path.parent.exists())

    def test_us1_4_subprocess_never_prints_a_stack_trace(self):
        product_snapshot = PRODUCT_DIR / "factory" / "limits.json"
        existed = product_snapshot.exists()
        before = product_snapshot.read_bytes() if existed else None
        result = subprocess.run(
            [sys.executable, "-B", "factory/bin/factory_limits.py"], cwd=PRODUCT_DIR,
            input=b"not json", capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode("utf-8"), "short -- · long --\n")
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(product_snapshot.exists(), existed)
        if existed:
            self.assertEqual(product_snapshot.read_bytes(), before)


class AtomicTest(LimitsTest):
    def test_us1_5_a_write_leaves_only_the_snapshot(self):
        self.run_main({"short": win("s5", 12, NOW + timedelta(hours=1))})
        self.assertEqual(os.listdir(self.dir), ["limits.json"])

    def test_us1_5_a_failed_replace_leaves_no_temp_file(self):
        before = self.save(short=saved_win("s5", 10, NOW + timedelta(hours=1)))
        with mock.patch.object(factory_limits.os, "replace", side_effect=OSError("boom")):
            code, out, err = self.run_main(
                {"short": win("s5", 20, NOW + timedelta(hours=1))})
        self.assertEqual(code, 0)
        self.assertEqual(out, "s5 20% · long --\n")
        self.assertEqual(err, "")
        self.assertEqual(os.listdir(self.dir), ["limits.json"])
        self.assertEqual(self.path.read_bytes(), before)


class MergeTest(LimitsTest):
    """US1.6: one test per branch of the merge rule."""

    def check(self, saved_short, incoming_short, expected, written):
        before = self.save(short=saved_short)
        code, out, _ = self.run_main({"short": incoming_short})
        self.assertEqual(code, 0)
        if written:
            self.assertNotEqual(self.path.read_bytes(), before)
            self.assertEqual(self.snapshot()["updated_at"], iso(NOW))
            self.assertEqual(self.snapshot()["short"], expected)
        else:
            self.assertEqual(self.path.read_bytes(), before)
        merged, won = factory_limits.merge({"short": incoming_short},
                                           {"short": saved_short}, NOW)
        self.assertEqual(merged["short"], expected)
        self.assertEqual(won, written)
        return out

    def test_us1_6_saved_window_has_reset_so_incoming_wins(self):
        incoming = win("s5", 5, NOW + timedelta(hours=5))
        self.check(saved_win("s5", 90, NOW - timedelta(minutes=1)), incoming,
                   saved_win("s5", 5, NOW + timedelta(hours=5)), True)

    def test_us1_6_saved_window_missing_so_incoming_wins(self):
        incoming = win("s5", 5, NOW + timedelta(hours=5))
        self.check(None, incoming, saved_win("s5", 5, NOW + timedelta(hours=5)), True)

    def test_us1_6_same_window_lower_incoming_use_keeps_saved(self):
        saved = saved_win("s5", 50, NOW + timedelta(hours=2))
        incoming = win("s5", 40, NOW + timedelta(hours=2, minutes=30))
        out = self.check(saved, incoming, saved, False)
        self.assertEqual(out, "s5 50% · long --\n")

    def test_us1_6_same_window_higher_incoming_use_wins(self):
        saved = saved_win("s5", 50, NOW + timedelta(hours=2))
        incoming = win("s5", 60, NOW + timedelta(hours=2, minutes=30))
        self.check(saved, incoming,
                   saved_win("s5", 60, NOW + timedelta(hours=2, minutes=30)), True)

    def test_us1_6_resets_far_apart_later_reset_wins(self):
        saved = saved_win("s5", 80, NOW + timedelta(hours=1))
        incoming = win("s5", 3, NOW + timedelta(hours=6))
        self.check(saved, incoming, saved_win("s5", 3, NOW + timedelta(hours=6)), True)

    def test_us1_6_earlier_future_reset_loses(self):
        saved = saved_win("s5", 3, NOW + timedelta(hours=6))
        incoming = win("s5", 80, NOW + timedelta(hours=1))
        self.check(saved, incoming, saved, False)


class MissingWindowTest(LimitsTest):
    def test_us1_7_saved_window_not_reset_stays(self):
        saved_long = saved_win("w7", 25, NOW + timedelta(days=2))
        self.save(short=saved_win("s5", 10, NOW + timedelta(hours=1)), long=saved_long)
        code, out, _ = self.run_main({"short": win("s5", 20, NOW + timedelta(hours=1))})
        self.assertEqual(code, 0)
        self.assertEqual(out, "s5 20% · w7 25%\n")
        snapshot = self.snapshot()
        self.assertEqual(snapshot["long"], saved_long)
        self.assertEqual(snapshot["updated_at"], iso(NOW))

    def test_us1_7_saved_window_reset_is_cleared(self):
        self.save(short=saved_win("s5", 10, NOW + timedelta(hours=1)),
                  long=saved_win("w7", 25, NOW - timedelta(hours=1)))
        code, out, _ = self.run_main({"short": win("s5", 20, NOW + timedelta(hours=1))})
        self.assertEqual(code, 0)
        self.assertEqual(out, "s5 20% · w7 --\n")
        self.assertIsNone(self.snapshot()["long"])


class NoWinnerTest(LimitsTest):
    def test_us1_8_no_winner_writes_nothing_and_prints_merged_figures(self):
        before = self.save(short=saved_win("s5", 70, NOW + timedelta(hours=2)),
                           long=saved_win("w7", 15, NOW + timedelta(days=2)))
        code, out, _ = self.run_main({"short": win("s5", 65, NOW + timedelta(hours=2))})
        self.assertEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(out, "s5 70% · w7 15%\n")


class PureMergeTest(unittest.TestCase):
    def test_fr_002_merge_depends_on_the_injected_now(self):
        saved = {"short": saved_win("s5", 90, NOW + timedelta(hours=1))}
        incoming = {"short": win("s5", 10, NOW + timedelta(hours=1, minutes=30))}
        before, before_won = factory_limits.merge(incoming, saved, NOW)
        self.assertEqual(before, {"short": saved["short"], "long": None})
        self.assertFalse(before_won)
        # The saved window resets at NOW+1h, so at NOW+2h it has reset.
        after, after_won = factory_limits.merge(incoming, saved, NOW + timedelta(hours=2))
        later_short = saved_win("s5", 10, NOW + timedelta(hours=1, minutes=30))
        self.assertEqual(after, {"short": later_short, "long": None})
        self.assertTrue(after_won)
        self.assertEqual(factory_limits.merge(incoming, saved, NOW), (before, before_won))


class LineTest(unittest.TestCase):
    def test_rounding_is_half_up(self):
        merged = {"short": saved_win("s5", 42.5, NOW), "long": saved_win("w7", 0.4, NOW)}
        line = factory_limits.format_line(merged, {"short": "s5", "long": "w7"})
        self.assertEqual(line, "s5 43% · w7 0%")


class IgnoredTest(unittest.TestCase):
    def test_fr_005_snapshot_is_ignored_by_version_control(self):
        git = shutil.which("git")
        if git is None:
            self.skipTest("git is not on PATH")
        inside = subprocess.run([git, "rev-parse", "--is-inside-work-tree"], cwd=PRODUCT_DIR,
                                capture_output=True, timeout=60)
        if inside.returncode != 0 or inside.stdout.strip() != b"true":
            self.skipTest("product/ is not in a git work tree")
        result = subprocess.run([git, "check-ignore", "-q", "factory/limits.json"],
                                cwd=PRODUCT_DIR, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
