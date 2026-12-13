"""Conformance tests for the Claude Code permission allowlist (spec 024 US4.4, 022 US2).

The adapter's settings.json is the allowlist source; the render copies it to
.claude/settings.json. The tests only read those two files, the
adapter's declarations and the names of the factory tools.
"""

import sys

sys.dont_write_bytecode = True

import json
import unittest
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent.parent
ROOT = ADAPTER_DIR.parents[2]
BIN_DIR = ROOT / "factory" / "bin"
DECLARATIONS = json.loads((ADAPTER_DIR / "adapter.json").read_text(encoding="utf-8"))
SOURCE = ADAPTER_DIR / DECLARATIONS["render"]["permissions_source"]
RENDERED = ROOT / ".claude" / DECLARATIONS["render"]["permissions_path"]

FIXED = [
    "Bash(git:*)",
    "Bash(gh issue:*)",
    "Bash(gh pr:*)",
    "Bash(gh label:*)",
    "Bash(bash factory/checks.sh:*)",
    "Bash(cat:*)",
    "Bash(head:*)",
    "Bash(ls:*)",
]
TOOL_CLASSES = ("read", "search", "edit", "write", "agent", "message")
FORBIDDEN_PREFIXES = ("Bash(gh api", "Bash(gh secret", "Bash(gh repo")
FORBIDDEN = ("Bash", "Bash(*)", "Bash(gh:*)", "Bash(python:*)", "Bash(python3:*)")


def expected_allow():
    entries = list(FIXED)
    for tool in sorted(BIN_DIR.glob("factory_*.py")):
        entries.extend(template.replace("{path}", f"factory/bin/{tool.name}")
                       for template in DECLARATIONS["render"]["permissions_tool_entries"])
    for tool_class in TOOL_CLASSES:
        entries.extend(DECLARATIONS["render"]["tools"][tool_class])
    return entries


class PermissionsTest(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads(SOURCE.read_text(encoding="utf-8"))

    def test_us4_4_rendered_settings_are_the_source_byte_for_byte(self):
        self.assertEqual(RENDERED.read_bytes(), SOURCE.read_bytes())

    def test_us4_4_only_permissions_allow_a_list_of_strings(self):
        self.assertIsInstance(self.settings, dict)
        self.assertEqual(list(self.settings), ["permissions"])
        self.assertEqual(list(self.settings["permissions"]), ["allow"])
        allow = self.settings["permissions"]["allow"]
        self.assertIsInstance(allow, list)
        self.assertTrue(all(isinstance(entry, str) for entry in allow))

    def test_us4_4_allow_is_exactly_the_022_set(self):
        allow = self.settings["permissions"]["allow"]
        self.assertEqual(len(allow), len(set(allow)), "duplicate entries")
        self.assertEqual(sorted(allow), sorted(expected_allow()))

    def test_us4_4_no_raw_api_secrets_repo_or_wildcard_entries(self):
        for entry in self.settings["permissions"]["allow"]:
            with self.subTest(entry=entry):
                self.assertFalse(entry.startswith(FORBIDDEN_PREFIXES))
                self.assertNotIn(entry, FORBIDDEN)

    def test_no_permission_mode_status_line_or_hooks(self):
        text = SOURCE.read_text(encoding="utf-8")
        for key in ("defaultMode", "statusLine", "hooks", "bypassPermissions", "deny"):
            with self.subTest(key=key):
                self.assertNotIn(key, text)


if __name__ == "__main__":
    unittest.main()
