"""Core tests for the neutral run log entry point (spec 024 US2.7).

They use fake, neutral adapters only: no host-format fixture (SC-001).
"""

import sys

sys.dont_write_bytecode = True

import json
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "factory" / "bin"))

import factory_hosts

RECORD = {
    "id": "run-1",
    "agent": "builder",
    "finished": True,
    "start": "2026-11-30T10:00:00.000Z",
    "end": "2026-11-30T10:05:00.000Z",
    "messages": [{"id": "p1", "time": "2026-11-30T10:00:00.000Z", "role": "prompt", "text": "Job: 001-x."}],
}


class FakeAdapter:
    def __init__(self, capabilities, records=(), warnings=()):
        self.name = "fake"
        self.capabilities = frozenset(capabilities)
        self.records = list(records)
        self.warnings = list(warnings)
        self.calls = []

    def read_run_log(self, project_root, env=None):
        self.calls.append((project_root, env))
        return self.records, self.warnings


class RunLogTest(unittest.TestCase):
    def test_without_run_records_capability_measurement_is_unavailable(self):
        adapter = FakeAdapter({"H1", "H2", "H5"})

        def fail(*args, **kwargs):
            raise AssertionError("the translator must not be called without H8")

        adapter.read_run_log = fail
        result = factory_hosts.run_log(adapter, "/project")
        self.assertFalse(result.available)
        self.assertEqual(result.records, [])
        self.assertEqual(result.warnings, [])

    def test_with_run_records_capability_records_pass_through(self):
        adapter = FakeAdapter({"H8"}, records=[RECORD], warnings=["bad-run: cannot parse run record"])
        env = {"SOME_HOME": "/elsewhere"}
        result = factory_hosts.run_log(adapter, "/project", env)
        self.assertTrue(result.available)
        self.assertEqual(result.records, [RECORD])
        self.assertEqual(result.warnings, ["bad-run: cannot parse run record"])
        self.assertEqual(adapter.calls, [("/project", env)])

    def test_run_records_location_is_none_without_run_records_capability(self):
        adapter = FakeAdapter({"H1", "H2", "H5"})

        def fail(*args, **kwargs):
            raise AssertionError("the adapter must not be asked without H8")

        adapter.run_records_dir = fail
        self.assertIsNone(factory_hosts.run_records_location(adapter, "/project", {}))

    def test_run_records_location_comes_from_the_adapter(self):
        adapter = FakeAdapter({"H8"})
        adapter.run_records_dir = lambda project_root, env=None: f"{env['HOME_DIR']}/{project_root}"
        location = factory_hosts.run_records_location(adapter, "project", {"HOME_DIR": "/home"})
        self.assertEqual(location, Path("/home/project"))


class LoadAdapterTest(unittest.TestCase):
    def test_loads_declarations_and_translator_from_the_adapter_folder(self):
        with tempfile.TemporaryDirectory() as hosts:
            folder = Path(hosts) / "fake-host"
            folder.mkdir()
            (folder / "adapter.json").write_text(
                json.dumps({"name": "fake-host", "capabilities": ["H8"]}), encoding="utf-8"
            )
            (folder / "run_log.py").write_text(
                "def read_run_log(project_root, env=None):\n    return [{'id': project_root}], []\n"
                "\n\ndef run_records_dir(project_root, env=None):\n"
                "    return env['HOME_DIR'] + '/records'\n",
                encoding="utf-8",
            )
            adapter = factory_hosts.load_adapter("fake-host", hosts)
            self.assertEqual(adapter.name, "fake-host")
            self.assertEqual(adapter.capabilities, frozenset({"H8"}))
            result = factory_hosts.run_log(adapter, "/project", {})
            self.assertTrue(result.available)
            self.assertEqual(result.records, [{"id": "/project"}])
            location = factory_hosts.run_records_location(adapter, "/project", {"HOME_DIR": "/home"})
            self.assertEqual(location, Path("/home/records"))
            self.assertFalse((folder / "__pycache__").exists())

    def test_unknown_adapter_fails_with_one_line(self):
        with tempfile.TemporaryDirectory() as hosts:
            with self.assertRaises(factory_hosts.HostError) as raised:
                factory_hosts.load_adapter("missing", hosts)
            message = str(raised.exception)
            self.assertIn("missing", message)
            self.assertNotIn("\n", message)


if __name__ == "__main__":
    unittest.main()
