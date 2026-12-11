"""Tests for the edits the updater's applied steps make (spec 021 User Story 2):
allow entries in the permission settings and .gitignore lines.

The manual steps, local-rule reminders and refusals are in test_update_steps.
Split from test_update, whose fixture they use: an upstream repository whose
commits are made through its index, a project repository with a bare origin,
a hosts folder with a fake adapter and temporary configs. Nothing touches this
checkout's files, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import json
import unittest

from tests.test_ledger_create import git
from tests.test_update import GITIGNORE, PERMS_PATH, PIN, UpdateFixture, entry


class AppliedTest(UpdateFixture):
    def test_allow_steps_insert_in_the_lists_own_style(self):
        cases = [
            ("multi-line list",
             '{\n    "permissions": {\n        "allow": [\n            "a",\n'
             '            "b"\n        ],\n        "deny": []\n    },\n    "other": 1\n}\n',
             '{\n    "permissions": {\n        "allow": [\n            "a",\n'
             '            "b",\n            "c",\n            "d"\n        ],\n'
             '        "deny": []\n    },\n    "other": 1\n}\n'),
            ("one-line list",
             '{"permissions": {"allow": ["a", "b"]}}\n',
             '{"permissions": {"allow": ["a", "b", "c", "d"]}}\n'),
            ("compact list",
             '{"permissions":{"allow":["a","b"]}}',
             '{"permissions":{"allow":["a","b","c","d"]}}'),
            ("one element on its own line",
             '{\n  "permissions": {\n    "allow": [\n      "a"\n    ]\n  }\n}\n',
             '{\n  "permissions": {\n    "allow": [\n      "a",\n      "c",\n      "d"\n'
             '    ]\n  }\n}\n'),
            ("one element inline",
             '{"permissions": {"allow": ["a"]}}\n',
             '{"permissions": {"allow": ["a", "c", "d"]}}\n'),
            ("empty list",
             '{"permissions": {"allow": []}, "x": [1]}\n',
             '{"permissions": {"allow": ["c", "d"]}, "x": [1]}\n'),
            ("no allow",
             '{\n  "permissions": {\n    "deny": ["x"]\n  },\n  "k": 2\n}\n',
             '{\n  "permissions": {\n    "deny": ["x"],\n    "allow": ["c", "d"]\n  },\n'
             '  "k": 2\n}\n'),
            ("no permissions",
             '{\n  "k": 2,\n  "j": {"n": null}\n}\n',
             '{\n  "k": 2,\n  "j": {"n": null},\n  "permissions": {"allow": ["c", "d"]}\n}\n'),
            ("empty object", '{}', '{"permissions": {"allow": ["c", "d"]}}'),
            ("crlf",
             '{\r\n  "permissions": {\r\n    "allow": [\r\n      "a",\r\n      "b"\r\n'
             '    ]\r\n  }\r\n}\r\n',
             '{\r\n  "permissions": {\r\n    "allow": [\r\n      "a",\r\n      "b",\r\n'
             '      "c",\r\n      "d"\r\n    ]\r\n  }\r\n}\r\n'),
        ]
        for name, before, after in cases:
            with self.subTest(name):
                self.setUp()
                new, (code, lines, err) = self.run_applied(
                    before, [entry(3, applied=[("allow", "d")]),
                             entry(2, applied=[("allow", "c")])])
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(lines, [f"applied step #2: added `c` to {PERMS_PATH}",
                                         f"applied step #3: added `d` to {PERMS_PATH}",
                                         self.committed_line(new)])
                self.assertEqual(self.show(PERMS_PATH), after.encode())
                self.assertEqual((self.project / PERMS_PATH).read_bytes(), after.encode())
                self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_allow_values_are_json_strings(self):
        value = 'Bash(echo "é\\")'
        _, (code, lines, err) = self.run_applied('{"permissions": {"allow": []}}\n',
                                                 [entry(1, applied=[("allow", value)])])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.show(PERMS_PATH),
                         '{"permissions": {"allow": ["Bash(echo \\"é\\\\\\")"]}}\n'.encode())
        self.assertEqual(json.loads(self.show(PERMS_PATH))["permissions"]["allow"], [value])

    def test_gitignore_steps_keep_line_endings(self):
        cases = [
            ("lf", "x\n", b"x\nz\n"),
            ("crlf", "x\r\ny\r\n", b"x\r\ny\r\nz\r\n"),
            ("no final newline", "x", b"x\nz\n"),
            ("crlf without final newline", "x\r\ny", b"x\r\ny\r\nz\r\n"),
            ("empty", "", b"z\n"),
            ("absent", None, b"z\n"),
        ]
        for name, before, after in cases:
            with self.subTest(name):
                self.setUp()
                new, (code, lines, err) = self.run_applied(
                    None, [entry(1, applied=[("gitignore", "z")])], gitignore=before)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(lines, [f"applied step #1: added `z` to {GITIGNORE}",
                                         self.committed_line(new)])
                self.assertEqual(self.show(GITIGNORE), after)
                self.assertEqual((self.project / GITIGNORE).read_bytes(), after)
                self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_only_missing_values_added_oldest_first_in_the_one_commit(self):
        new, (code, lines, err) = self.run_applied(
            '{"permissions": {"allow": ["a"]}}\n',
            [entry(3, applied=[("allow", "a"), ("gitignore", "x"), ("allow", "n")]),
             entry(2, applied=[("allow", "n"), ("gitignore", "y")])],
            gitignore="x\n", new_files={"factory/a.txt": "b\n"})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [
            "updated factory/a.txt",
            f"applied step #2: added `n` to {PERMS_PATH}",
            f"applied step #2: added `y` to {GITIGNORE}",
            f"applied step #3: `a` already in {PERMS_PATH}",
            f"applied step #3: `x` already in {GITIGNORE}",
            f"applied step #3: `n` already in {PERMS_PATH}",
            self.committed_line(new),
        ])
        self.assertFalse(any(line.startswith("manual ") for line in lines))
        self.assertEqual(self.show(PERMS_PATH), b'{"permissions": {"allow": ["a", "n"]}}\n')
        self.assertEqual(self.show(GITIGNORE), b"x\ny\n")
        self.assertEqual(git(self.project, "rev-list", "--count", f"{self.old_head}..HEAD"), "1")
        self.assertEqual(git(self.project, "log", "-1", "--format=%s"),
                         f"Update factory to {new[:7]}")
        self.assertEqual(sorted(git(self.project, "show", "--name-only", "--format=",
                                    "HEAD").splitlines()),
                         sorted([GITIGNORE, PERMS_PATH, PIN, "factory/a.txt"]))
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_present_values_change_no_file(self):
        new, (code, lines, err) = self.run_applied(
            '{"permissions": {"allow": ["a"]}}\n',
            [entry(1, applied=[("allow", "a"), ("gitignore", "x")])], gitignore="x\r\n")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [f"applied step #1: `a` already in {PERMS_PATH}",
                                 f"applied step #1: `x` already in {GITIGNORE}",
                                 self.committed_line(new)])
        self.assertEqual(git(self.project, "show", "--name-only", "--format=", "HEAD"), PIN)

    def test_settings_diff_is_only_the_appended_entries(self):
        before = ('{\n  "env": {"A": "1"},\n  "permissions": {\n    "allow": [\n'
                  '      "a"\n    ],\n    "deny": ["z"]\n  },\n  "hooks": []\n}\n')
        _, (code, _, err) = self.run_applied(
            before, [entry(2, applied=[("allow", "c"), ("allow", "a")])])
        self.assertEqual((code, err), (0, ""))
        old = json.loads(self.show(PERMS_PATH, self.old_head))
        new = json.loads(self.show(PERMS_PATH))
        self.assertEqual(new["permissions"].pop("allow"), old["permissions"].pop("allow") + ["c"])
        self.assertEqual(new, old)
        diff = git(self.project, "diff", "--unified=0", self.old_head, "HEAD", "--", PERMS_PATH)
        changed = [line for line in diff.splitlines()
                   if line[:1] in "+-" and not line.startswith(("+++", "---"))]
        self.assertEqual(changed, ['-      "a"', '+      "a",', '+      "c"'])


if __name__ == "__main__":
    unittest.main()
