"""Tests for the shipped model tiers and the Claude Code short-name rule (spec 024 US3).

They read the shipped config.json and adapter.json, write nothing and read no
host data.
"""

import sys

sys.dont_write_bytecode = True

import tempfile
import unittest
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ADAPTER_DIR.parent.parent / "bin"))

import factory_config
import factory_hosts


class ShippedTiersTest(unittest.TestCase):
    def test_us3_1_shipped_tiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = factory_config.load(
                "test-tool", local_path=Path(tmp) / "config.local.json"
            )
        self.assertEqual(factory_config.resolve_tier(config, "small"), "haiku")
        self.assertEqual(factory_config.resolve_tier(config, "medium"), "sonnet")
        self.assertEqual(factory_config.resolve_tier(config, "large"), "sonnet")


class ShortNameTest(unittest.TestCase):
    def test_us3_4_short_names(self):
        adapter = factory_hosts.load_adapter(ADAPTER_DIR.name)
        for model_id, short in (
            ("claude-opus-5-5", "opus"),
            ("claude-haiku-5-5", "haiku"),
            ("claude-sonnet-5-5", "sonnet"),
            ("claude-sonnet-5-6", "sonnet"),
            ("claude-fable-5-2", "fable"),
        ):
            with self.subTest(model_id=model_id):
                self.assertEqual(factory_hosts.short_name(adapter, model_id), short)


if __name__ == "__main__":
    unittest.main()
