"""Tests for the shared configuration loader (spec 001, US1 and US2).

Every test writes its config files and hosts folder into a temporary directory
and passes explicit paths and a fake adapter registry. Only
test_shipped_config_has_every_setting reads the product's shipped config, as
plain JSON.
"""

import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PRODUCT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT_DIR / "factory" / "bin"))

import factory_config

TOOL = "test-tool"
MISSING = object()

SHIPPED = {
    "concurrency": 1,
    "max_rounds": 3,
    "base_branch": "main",
    "enabled": False,
    "labels": {"queue": "queue-label"},
    "host": "fake-host",
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "routing": {
        "low": {"code": "small"},
        "medium": {"code": "medium"},
        "high": {"code": "medium"},
    },
    "protected_paths": ["a/settings.json", "b/checks.sh"],
    "ports": {"base": 5100, "step": 10},
    "prices_usd_per_mtok": {
        "model-a-1": {"input": 1.0, "output": 2.0},
        "model-b-1": {"input": 3.0, "output": 4.0},
    },
}


class FakeRegistry:
    """Stands in for the installed host adapters."""

    def __init__(self, adapters):
        self.adapters = adapters

    def installed(self):
        return sorted(self.adapters)

    def usage_categories(self, name):
        return list(self.adapters[name])


REGISTRY = FakeRegistry({"fake-host": ["input", "output"]})


class ConfigTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.shipped_path = self.dir / "config.json"
        self.local_path = self.dir / "config.local.json"

    def write(self, path, content):
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(json.dumps(content), encoding="utf-8")

    def prepare(self, local=MISSING, shipped=SHIPPED):
        """Write the files; a MISSING one is removed (a directory stays)."""
        for path, content in ((self.shipped_path, shipped), (self.local_path, local)):
            if content is not MISSING:
                self.write(path, content)
            elif path.is_file():
                path.unlink()

    def load(self, local=MISSING, shipped=SHIPPED, registry=REGISTRY):
        self.prepare(local, shipped)
        return factory_config.load(
            TOOL,
            shipped_path=self.shipped_path,
            local_path=self.local_path,
            registry=registry,
        )

    def exit_line(self, local=MISSING, shipped=SHIPPED, registry=REGISTRY):
        """Load through the exit function; return the single stderr line."""
        self.prepare(local, shipped)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                factory_config.load_or_exit(
                    TOOL,
                    shipped_path=self.shipped_path,
                    local_path=self.local_path,
                    registry=registry,
                )
        self.assertNotEqual(cm.exception.code, 0)
        self.assertNotIn(cm.exception.code, (None, False))
        return self.assert_one_line(err.getvalue())

    def assert_one_line(self, text):
        self.assertTrue(text.endswith("\n"), repr(text))
        lines = text.splitlines()
        self.assertEqual(len(lines), 1, repr(text))
        self.assertTrue(lines[0].startswith(TOOL + ": "), lines[0])
        self.assertNotIn("Traceback", text)
        return lines[0]

    def error_line(self, local=MISSING, shipped=SHIPPED, registry=REGISTRY):
        """Load; return the configuration error's single line."""
        with self.assertRaises(factory_config.ConfigError) as cm:
            self.load(local, shipped, registry)
        message = str(cm.exception)
        self.assertNotIn("\n", message)
        self.assertNotIn("Traceback", message)
        self.assertTrue(message.startswith(TOOL + ": "), message)
        return message


def with_(**changes):
    shipped = copy.deepcopy(SHIPPED)
    shipped.update(changes)
    return shipped


def without(*keys, base=SHIPPED):
    shipped = copy.deepcopy(base)
    for key in keys:
        shipped.pop(key)
    return shipped


class MergeTests(ConfigTestCase):
    def test_us1_1_nested_object_merges_key_by_key(self):
        config = self.load({"ports": {"base": 6100}})
        self.assertEqual(config["ports"], {"base": 6100, "step": 10})

    def test_us1_2_local_list_replaces_whole(self):
        config = self.load({"protected_paths": ["only/this"]})
        self.assertEqual(config["protected_paths"], ["only/this"])

    def test_us1_3_local_scalar_and_null_replace(self):
        config = self.load(
            {
                "base_branch": "develop",
                "max_rounds": 5,
                "enabled": True,
                "concurrency": None,
                "labels": None,
            }
        )
        self.assertEqual(config["base_branch"], "develop")
        self.assertEqual(config["max_rounds"], 5)
        self.assertIs(config["enabled"], True)
        self.assertIsNone(config["concurrency"])
        self.assertIsNone(config["labels"])

    def test_us1_4_local_only_key_is_added(self):
        config = self.load({"extra": "x", "ports": {"spare": 7}})
        self.assertEqual(config["extra"], "x")
        self.assertEqual(config["ports"], {"base": 5100, "step": 10, "spare": 7})

    def test_us1_5_no_local_file_equals_shipped(self):
        self.assertEqual(self.load(), SHIPPED)

    def test_us1_6_routing_override_comes_through_loader(self):
        config = self.load(
            {"routing": {"high": {"code": "large", "security": "large"}}}
        )
        self.assertEqual(
            config["routing"],
            {
                "low": {"code": "small"},
                "medium": {"code": "medium"},
                "high": {"code": "large", "security": "large"},
            },
        )

    def test_edge_merge_does_not_mutate_and_is_repeatable(self):
        shipped = copy.deepcopy(SHIPPED)
        local = {"ports": {"base": 6100}, "protected_paths": ["x"], "new": {"a": [1]}}
        shipped_before = copy.deepcopy(shipped)
        local_before = copy.deepcopy(local)
        merged = factory_config.merge(shipped, local)
        self.assertEqual(shipped, shipped_before)
        self.assertEqual(local, local_before)
        merged["new"]["a"].append(2)
        merged["ports"]["step"] = 99
        self.assertEqual(shipped, shipped_before)
        self.assertEqual(local, local_before)

        first = self.load(local)
        second = factory_config.load(
            TOOL,
            shipped_path=self.shipped_path,
            local_path=self.local_path,
            registry=REGISTRY,
        )
        self.assertEqual(first, second)


class FileFailureTests(ConfigTestCase):
    def test_us2_1_invalid_json(self):
        line = self.exit_line(b'{"ports": ')
        self.assertIn(str(self.local_path), line)
        self.assertIn("invalid JSON", line)

    def test_us2_1_not_utf8(self):
        line = self.exit_line(b"\xff\xfe{}")
        self.assertIn(str(self.local_path), line)
        self.assertIn("UTF-8", line)

    def test_us2_1_unreadable(self):
        self.local_path.mkdir()
        line = self.exit_line()
        self.assertIn(str(self.local_path), line)
        self.assertIn("cannot read", line)

    def test_edge_empty_local_file(self):
        line = self.exit_line(b"")
        self.assertIn(str(self.local_path), line)
        self.assertIn("invalid JSON", line)

    def test_us2_2_local_not_object_names_type(self):
        cases = {"[]": "array", '"x"': "string", "3": "number",
                 "true": "boolean", "null": "null"}
        for text, kind in cases.items():
            with self.subTest(text=text):
                line = self.error_line(text.encode("utf-8"))
                self.assertIn(str(self.local_path), line)
                self.assertTrue(line.endswith(kind), line)

    def test_missing_shipped_file_fails(self):
        line = self.error_line(shipped=MISSING)
        self.assertIn(str(self.shipped_path), line)
        self.assertIn("cannot read", line)


class SettingFailureTests(ConfigTestCase):
    def test_us2_3_protected_paths_not_list_of_strings(self):
        for value in (None, "a/b", 3, {"a": "b"}, ["a", 1]):
            with self.subTest(value=value):
                line = self.error_line({"protected_paths": value})
                self.assertIn(str(self.local_path), line)
                self.assertIn("protected_paths", line)
        line = self.error_line(shipped=without("protected_paths"))
        self.assertIn(str(self.shipped_path), line)
        self.assertIn("protected_paths", line)

    def test_us2_4_merge_gate_values(self):
        self.assertNotIn("merge_gate", self.load())
        for value in ("changed", "always"):
            self.assertEqual(self.load({"merge_gate": value})["merge_gate"], value)
        line = self.error_line({"merge_gate": "sometimes"})
        self.assertIn('"sometimes"', line)
        self.assertIn(str(self.local_path), line)
        line = self.error_line({"merge_gate": None})
        self.assertIn("merge_gate", line)
        self.assertIn("null", line)
        line = self.error_line(shipped=with_(merge_gate=["changed"]))
        self.assertIn(str(self.shipped_path), line)

    def test_us2_4_gate_checks_mode_values(self):
        self.assertNotIn("gate_checks_mode", self.load())
        for value in ("full", "auto"):
            config = self.load({"gate_checks_mode": value})
            self.assertEqual(config["gate_checks_mode"], value)
        for value, quoted in (("fast", '"fast"'), (None, "null"), (3, "3")):
            with self.subTest(value=value):
                line = self.error_line({"gate_checks_mode": value})
                self.assertIn("gate_checks_mode", line)
                self.assertIn(quoted, line)

    def test_us2_5_unknown_host_lists_installed(self):
        two = FakeRegistry({"alpha-host": ["input"], "beta-host": ["input"]})
        line = self.error_line({"host": "gamma-host"}, registry=two)
        self.assertIn('"gamma-host"', line)
        self.assertIn("alpha-host, beta-host", line)
        self.assertIn(str(self.local_path), line)
        line = self.error_line(registry=FakeRegistry({}))
        self.assertIn('"fake-host"', line)
        self.assertTrue(line.endswith("installed: none"), line)
        for value in (None, 3):
            with self.subTest(value=value):
                line = self.error_line({"host": value})
                self.assertIn("installed: fake-host", line)

    def test_us2_6_models_missing_tier(self):
        line = self.error_line({"models": {"medium": None}})
        self.assertIn("medium", line)
        self.assertNotIn("small", line)
        self.assertIn(str(self.local_path), line)
        shipped = copy.deepcopy(SHIPPED)
        del shipped["models"]["large"]
        line = self.error_line(shipped=shipped)
        self.assertIn("large", line)
        self.assertIn(str(self.shipped_path), line)
        line = self.error_line({"models": ["model-a"]})
        self.assertIn("models", line)

    def test_us2_6_price_field_not_usage_category(self):
        local = {"prices_usd_per_mtok": {"model-b-1": {"cache_hits": 0.5}}}
        line = self.error_line(local)
        self.assertIn('"cache_hits"', line)
        self.assertIn('"model-b-1"', line)
        self.assertIn(str(self.local_path), line)
        for value in (None, [], {"model-a-1": 3}):
            with self.subTest(value=value):
                line = self.error_line({"prices_usd_per_mtok": value})
                self.assertIn("prices_usd_per_mtok", line)
        self.assertNotIn("prices_usd_per_mtok",
                         self.load(shipped=without("prices_usd_per_mtok")))

    def test_sc002_every_failure_is_one_line(self):
        shipped_no_large = copy.deepcopy(SHIPPED)
        del shipped_no_large["models"]["large"]
        fixtures = [
            (b"{", SHIPPED, REGISTRY),
            (b"", SHIPPED, REGISTRY),
            (b"\xff\xfe{}", SHIPPED, REGISTRY),
            (b"[]", SHIPPED, REGISTRY),
            (b"null", SHIPPED, REGISTRY),
            (MISSING, MISSING, REGISTRY),
            (MISSING, b"{\n\n", REGISTRY),
            (MISSING, b"3", REGISTRY),
            ({"protected_paths": None}, SHIPPED, REGISTRY),
            ({"protected_paths": ["a", None]}, SHIPPED, REGISTRY),
            ({"merge_gate": "sometimes"}, SHIPPED, REGISTRY),
            ({"merge_gate": {"a": 1}}, SHIPPED, REGISTRY),
            ({"gate_checks_mode": "fast"}, SHIPPED, REGISTRY),
            ({"host": "nope"}, SHIPPED, REGISTRY),
            ({"host": ["x"]}, SHIPPED, REGISTRY),
            (MISSING, without("host"), REGISTRY),
            (MISSING, SHIPPED, FakeRegistry({})),
            ({"models": None}, SHIPPED, REGISTRY),
            ({"models": {"small": 1}}, SHIPPED, REGISTRY),
            (MISSING, shipped_no_large, REGISTRY),
            ({"prices_usd_per_mtok": "x"}, SHIPPED, REGISTRY),
            ({"prices_usd_per_mtok": {"m": None}}, SHIPPED, REGISTRY),
            ({"prices_usd_per_mtok": {"m": {"bad": 1}}}, SHIPPED, REGISTRY),
        ]
        for index, (local, shipped, registry) in enumerate(fixtures):
            with self.subTest(index=index):
                self.exit_line(local, shipped, registry)
        self.local_path.unlink()
        self.local_path.mkdir()
        self.exit_line()


class DefaultRegistryTests(ConfigTestCase):
    def test_default_registry_reads_adapter_json(self):
        hosts = self.dir / "hosts"
        (hosts / "fake-host").mkdir(parents=True)
        (hosts / "other").mkdir()
        adapter = hosts / "fake-host" / "adapter.json"
        self.write(adapter, {"usage_categories": ["input", "output"]})
        registry = factory_config.HostRegistry(hosts)
        self.assertEqual(registry.installed(), ["fake-host"])
        self.assertEqual(registry.usage_categories("fake-host"), ["input", "output"])
        self.assertEqual(self.load(registry=registry), SHIPPED)

        self.assertEqual(factory_config.HostRegistry(self.dir / "none").installed(), [])

        for content in (b"{", b"[]", b'{"usage_categories": "input"}',
                        b'{"usage_categories": ["input", 1]}', b"{}"):
            with self.subTest(content=content):
                adapter.write_bytes(content)
                line = self.error_line(registry=registry)
                self.assertIn(str(adapter), line)
                line = self.exit_line(registry=registry)
                self.assertIn(str(adapter), line)


class ShippedConfigTests(unittest.TestCase):
    def test_shipped_config_has_every_setting(self):
        path = PRODUCT_DIR / "factory" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(config["concurrency"], 1)
        self.assertEqual(config["max_rounds"], 3)
        self.assertEqual(config["base_branch"], "main")
        self.assertEqual(config["merge_method"], "merge")
        self.assertEqual(
            config["labels"],
            {"queue": "factory", "needs_info": "factory:needs-info",
             "needs_human": "factory:needs-human"},
        )
        self.assertEqual(
            config["routing"],
            {"low": {"code": "small"}, "medium": {"code": "medium"},
             "high": {"code": "medium"}},
        )
        self.assertEqual(
            config["surface_reviewers"],
            {"ui": {"ux": "medium", "ui": "small"},
             "security": {"security": "large"}},
        )
        self.assertEqual(config["ports"], {"base": 5100, "step": 10})
        self.assertIsInstance(config["protected_paths"], list)
        self.assertEqual(len(config["protected_paths"]), 3)
        self.assertTrue(all(isinstance(p, str) for p in config["protected_paths"]))
        self.assertIn("factory/checks.sh", config["protected_paths"])
        self.assertIn("factory/config.json", config["protected_paths"])

        self.assertIsInstance(config["host"], str)
        self.assertTrue(config["host"])
        self.assertEqual(sorted(config["models"]), ["large", "medium", "small"])
        self.assertTrue(all(isinstance(m, str) for m in config["models"].values()))

        rows = config["prices_usd_per_mtok"]
        self.assertTrue(rows)
        fields = [sorted(row) for row in rows.values()]
        self.assertEqual(len(fields[0]), 5)
        self.assertTrue(all(f == fields[0] for f in fields))

        for key in ("merge_gate", "gate_checks_mode", "health", "upstream_url"):
            self.assertNotIn(key, config)


if __name__ == "__main__":
    unittest.main()
