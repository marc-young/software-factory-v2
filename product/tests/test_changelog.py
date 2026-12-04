"""Tests for the changelog parser (spec 021 FR-008, FR-009).

Every test parses literal text in memory: nothing touches a file but the
module's own source, a job folder, a host run record, the forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import re
import unittest
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_changelog
from factory_changelog import Entry, new_entries, parse

CHANGELOG = """# Changelog

## #12: Newest change

Some prose that is not a step.

### Manual steps
- Run the render
  again with the new models.
- Read the notes.
    Four spaces is not a continuation.

### Applied steps
- allow `Bash(git fetch:*)`
- gitignore `.cache/`

## #7

### Applied steps
- allow `Read`
- allow ``
- deny `x`
  - allow `y`

### Notes
- not a step
"""


class ParseTest(unittest.TestCase):
    def test_entries_steps_and_malformed_lines(self):
        self.assertEqual(parse(CHANGELOG), [
            Entry(12, manual=["Run the render again with the new models.", "Read the notes."],
                  applied=[("allow", "Bash(git fetch:*)"), ("gitignore", ".cache/")]),
            Entry(7, applied=[("allow", "Read")],
                  malformed=["- allow ``", "- deny `x`", "  - allow `y`"]),
        ])

    def test_crlf_text(self):
        text = "## #3: T\r\n### Manual steps\r\n- one\r\n  two\r\n### Applied steps\r\n- allow `a`\r\n"
        self.assertEqual(parse(text), [Entry(3, manual=["one two"], applied=[("allow", "a")])])

    def test_invalid_values_are_malformed(self):
        cases = {
            "bad kind": "- permit `a`",
            "empty value": "- allow ``",
            "backtick": "- allow `a`b`",
            "leading space": "- allow ` a`",
            "trailing space": "- allow `a `",
            "tab": "- allow `a\tb`",
            "other control character": "- gitignore `a\x07b`",
            "continuation line": "  more text",
            "text after the value": "- allow `a` # note",
            "no bullet": "allow `a`",
        }
        for name, line in cases.items():
            with self.subTest(name):
                entries = parse(f"## #1: T\n### Applied steps\n{line}\n")
                self.assertEqual(entries, [Entry(1, malformed=[line])])

    def test_prnum_heading_yields_no_entry_and_ends_the_previous(self):
        text = ("## #PRNUM: Not numbered yet\n### Manual steps\n- hidden\n"
                "### Applied steps\n- bad\n"
                "## #5: Five\n### Manual steps\n- five\n"
                "## #PRNUM: Another\n### Applied steps\n- allow `x`\n- bad\n")
        self.assertEqual(parse(text), [Entry(5, manual=["five"])])

    def test_entry_heading_forms(self):
        self.assertEqual([e.pr for e in parse("## #4\n## #5: x\n## #6x\n## #7 x\n## #08:\n")],
                         [4, 5, 8])

    def test_other_headings(self):
        text = ("## #2: Two\n### Manual steps\n- a\n## Other\n### Manual steps\n- b\n"
                "## #1: One\n### Manual steps\n- c\n#### Detail\n- d\n")
        self.assertEqual(parse(text), [Entry(2, manual=["a"]), Entry(1, manual=["c"])])

    def test_no_entries(self):
        self.assertEqual(parse(""), [])
        self.assertEqual(parse("# Changelog\n\n- loose\n"), [])


class NewEntriesTest(unittest.TestCase):
    def test_base_none_counts_every_entry(self):
        entries = parse(CHANGELOG)
        self.assertEqual(new_entries(entries, None), entries)

    def test_only_entries_the_base_lacks(self):
        entries = parse(CHANGELOG)
        base = parse("## #7: Old\n")
        self.assertEqual([e.pr for e in new_entries(entries, base)], [12])
        self.assertEqual(new_entries(entries, entries), [])
        self.assertEqual([e.pr for e in new_entries(entries, [])], [12, 7])


class PurityTest(unittest.TestCase):
    def test_module_does_no_io(self):
        source = Path(factory_changelog.__file__).read_text(encoding="utf-8")
        imports = re.findall(r"^\s*(?:import|from)\s+([\w.]+)", source, re.MULTILINE)
        for name in ("os", "subprocess", "pathlib", "io", "shutil"):
            self.assertNotIn(name, imports)
        self.assertNotRegex(source, r"\bopen\(")
        self.assertIn("sys.dont_write_bytecode = True", source)


if __name__ == "__main__":
    unittest.main()
