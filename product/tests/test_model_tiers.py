"""Tests for model tiers and short model names (spec 024 US3).

Configurations and adapter folders are written into a temporary directory and
use neutral model names, a fake registry and fake adapters.
"""

import sys

sys.dont_write_bytecode = True

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

PRODUCT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT_DIR / "factory" / "bin"))

import factory_config
import factory_hosts

TOOL = "test-tool"

SHIPPED = {
    "host": "fake-host",
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
}


class FakeRegistry:
    """Stands in for the installed host adapters."""

    def installed(self):
        return ["fake-host"]

    def usage_categories(self, name):
        return ["input", "output"]


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class ResolveTierTest(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.shipped_path = self.dir / "config.json"
        self.local_path = self.dir / "config.local.json"

    def load(self, local=None, shipped=SHIPPED):
        self.shipped_path.write_text(json.dumps(shipped), encoding="utf-8")
        if local is not None:
            self.local_path.write_text(json.dumps(local), encoding="utf-8")
        return factory_config.load(
            TOOL,
            shipped_path=self.shipped_path,
            local_path=self.local_path,
            registry=FakeRegistry(),
        )

    def test_us3_1_resolves_each_tier(self):
        config = self.load()
        self.assertEqual(factory_config.resolve_tier(config, "small"), "model-a")
        self.assertEqual(factory_config.resolve_tier(config, "medium"), "model-b")
        self.assertEqual(factory_config.resolve_tier(config, "large"), "model-c")

    def test_us3_1_unknown_tier_fails_with_one_line(self):
        config = self.load()
        for bad in ("huge", "Large", "", None):
            with self.subTest(tier=bad):
                with self.assertRaises(factory_config.TierError) as cm:
                    factory_config.resolve_tier(config, bad)
                message = str(cm.exception)
                self.assertNotIn("\n", message)
                self.assertIn(json.dumps(bad), message)
                self.assertIn("small, medium, large", message)

    def test_us3_2_local_override_changes_one_tier(self):
        config = self.load({"models": {"medium": "model-z"}})
        self.assertEqual(factory_config.resolve_tier(config, "medium"), "model-z")
        self.assertEqual(factory_config.resolve_tier(config, "small"), "model-a")
        self.assertEqual(factory_config.resolve_tier(config, "large"), "model-c")

    def error_line(self, local=None, shipped=SHIPPED):
        with self.assertRaises(factory_config.ConfigError) as cm:
            self.load(local, shipped)
        message = str(cm.exception)
        self.assertNotIn("\n", message)
        return message

    def test_us3_3_missing_tier_in_shipped_file(self):
        for tier in factory_config.TIERS:
            with self.subTest(tier=tier):
                shipped = copy.deepcopy(SHIPPED)
                del shipped["models"][tier]
                line = self.error_line(shipped=shipped)
                self.assertIn(f"tier {tier}", line)
                self.assertIn(str(self.shipped_path), line)

    def test_us3_3_tier_removed_by_local_override(self):
        for tier in factory_config.TIERS:
            with self.subTest(tier=tier):
                line = self.error_line({"models": {tier: None}})
                self.assertIn(f"tier {tier}", line)
                self.assertIn(str(self.local_path), line)


class ShortNameTest(TempDirTestCase):
    ADAPTER = SimpleNamespace(declarations={"short_name": "^vendor-([^-]+)"})

    def test_us3_4_rule_gives_short_name(self):
        self.assertEqual(factory_hosts.short_name(self.ADAPTER, "vendor-big-2-0"), "big")
        self.assertEqual(factory_hosts.short_name(self.ADAPTER, "vendor-small"), "small")

    def test_unmatched_id_is_unchanged(self):
        self.assertEqual(
            factory_hosts.short_name(self.ADAPTER, "other-model-1"), "other-model-1"
        )

    def test_no_rule_leaves_id_unchanged(self):
        adapter = SimpleNamespace(declarations={})
        self.assertEqual(
            factory_hosts.short_name(adapter, "vendor-big-2-0"), "vendor-big-2-0"
        )

    def test_absent_id_is_unchanged(self):
        self.assertIsNone(factory_hosts.short_name(self.ADAPTER, None))

    def write_adapter(self, short_name):
        folder = self.dir / "fake-host"
        folder.mkdir(exist_ok=True)
        declarations = {"name": "fake-host", "capabilities": [], "short_name": short_name}
        (folder / "adapter.json").write_text(json.dumps(declarations), encoding="utf-8")
        return folder / "adapter.json"

    def test_valid_rule_loads(self):
        self.write_adapter("^vendor-([^-]+)")
        adapter = factory_hosts.load_adapter("fake-host", self.dir)
        self.assertEqual(factory_hosts.short_name(adapter, "vendor-big-2-0"), "big")

    def test_malformed_rule_fails_loading(self):
        for rule in (42, "(unclosed", "no-group", "^(a)-(b)"):
            with self.subTest(rule=rule):
                path = self.write_adapter(rule)
                with self.assertRaises(factory_hosts.HostError) as cm:
                    factory_hosts.load_adapter("fake-host", self.dir)
                message = str(cm.exception)
                self.assertNotIn("\n", message)
                self.assertIn(str(path), message)
                self.assertIn("short_name", message)


if __name__ == "__main__":
    unittest.main()
