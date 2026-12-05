"""Conformance tests for the Claude Code install notes (spec 022 US1.5, 024 FR-009).

notes/install.md holds this adapter's specifics for the install guide
factory/INSTALL.md. The tests only read the notes, the adapter's declarations
and its limits recorder's file name.
"""

import sys

sys.dont_write_bytecode = True

import json
import unittest
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent.parent
DECLARATIONS = json.loads((ADAPTER_DIR / "adapter.json").read_text(encoding="utf-8"))
NOTES = ADAPTER_DIR / "notes" / "install.md"
RENDER = DECLARATIONS["render"]
PERMISSIONS = f"{RENDER['host_folder']}/{RENDER['permissions_path']}"
SKIP_FLAGS = ("--dangerously-skip-permissions", "--permission-mode", "bypassPermissions",
              "skip-permissions")


class InstallNotesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = NOTES.read_text(encoding="utf-8")

    def test_us1_5_names_the_limits_recorder_as_the_status_line(self):
        self.assertTrue((ADAPTER_DIR / "limits_status.py").is_file())
        self.assertIn("python3 -B factory/hosts/claude-code/limits_status.py", self.text)
        self.assertIn("status line", self.text)
        self.assertIn("statusLine", self.text)
        self.assertIn("never edit their settings for them", self.text)

    def test_us1_5_names_the_declared_headless_command(self):
        command = " ".join('"/factory run"' if arg == "{prompt}" else arg
                           for arg in DECLARATIONS["headless"])
        self.assertIn(command, self.text)

    def test_us1_5_names_no_permission_skipping_flag(self):
        for flag in SKIP_FLAGS:
            with self.subTest(flag=flag):
                self.assertNotIn(flag, self.text)

    def test_us1_1_names_the_permission_settings_and_the_merge(self):
        self.assertIn(PERMISSIONS, self.text)
        self.assertIn("merges", self.text)
        self.assertIn("by hand", self.text)

    def test_us1_3_names_the_agent_guide_files_the_host_reads(self):
        for name in ("CLAUDE.md", "AGENTS.md"):
            with self.subTest(name=name):
                self.assertIn(name, self.text)

    def test_is_never_rendered_into_a_definition(self):
        roles = {path.stem for path in (ADAPTER_DIR.parents[1] / "agents").glob("*.md")}
        self.assertNotIn("install", roles)


if __name__ == "__main__":
    unittest.main()
