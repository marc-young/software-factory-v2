"""Tests for the updater's steps from the changelog (spec 021 User Story 2).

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
from tests.test_update import (CHANGELOG, GITIGNORE, MANIFEST, PERMS_PATH, PIN, UpdateFixture,
                               changelog, entry)


class StepsTest(UpdateFixture):
    def run_applied(self, settings, entries, gitignore=None, **kwargs):
        """The project's settings (None: none) and .gitignore; upstream adds entries."""
        project = {}
        if settings is not None:
            project[PERMS_PATH] = settings
        if gitignore is not None:
            project[GITIGNORE] = gitignore
        _, new = self.log_scenario(kwargs.pop("base_log", None), changelog(*entries),
                                   project=project, **kwargs)
        self.old_head = git(self.project, "rev-parse", "HEAD")
        return new, self.run_update()

    def assert_refused(self, code, lines, err, before, expected):
        self.assertEqual((code, lines), (2, []), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(expected, err)
        self.assertEqual(git(self.project, "for-each-ref", "refs/heads/factory-update"), "")
        self.assertEqual(self.state(), before)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_manual_steps_of_new_entries_after_the_commit(self):
        old = entry(1, manual=["Old step."])
        _, new = self.log_scenario(changelog(old), changelog(
            "## #2: Two\n\n### Manual steps\n- Render the definitions\n  again.\n\n", old))
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [self.committed_line(new),
                                 "manual step #2: Render the definitions again."])

    def test_base_without_changelog_counts_every_entry(self):
        _, new = self.log_scenario(None, changelog(
            entry(3, manual=["Three."]), entry(2), entry(1, manual=["One a.", "One b."])))
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [self.committed_line(new), "manual step #3: Three.",
                                 "manual step #1: One a.", "manual step #1: One b."])

    def test_no_new_entry_prints_no_manual_step(self):
        log = changelog(entry(1, manual=["One."]))
        _, new = self.log_scenario(log, log, new_files={"factory/a.txt": "b\n"})
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["updated factory/a.txt", self.committed_line(new)])

    def test_manual_steps_keep_the_conflict_exit_code(self):
        _, new = self.log_scenario(None, changelog(entry(1, manual=["One."])),
                                   project={"factory/a.txt": "p\n"},
                                   new_files={"factory/a.txt": "u\n"})
        code, lines, _ = self.run_update()
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["conflict factory/a.txt", self.committed_line(new),
                                 "manual step #1: One."])

    def test_non_utf8_changelog_or_manifest_refuses(self):
        bad_log = b"## #1: \xff\n"
        bad_manifest = b"factory/a.txt\n\xff\n"
        cases = [
            ("changelog at new", {"base_log": None, "new_log": bad_log},
             f"{CHANGELOG} at "),
            ("changelog at base", {"base_log": bad_log, "new_log": "## #1: x\n"},
             f"{CHANGELOG} at "),
            ("manifest at new", {"base_log": None, "new_log": None,
                                 "new_files": {MANIFEST: bad_manifest}}, f"{MANIFEST} at "),
            ("manifest at base", {"base_log": None, "new_log": None,
                                  "base_files": {"factory/a.txt": "a\n", MANIFEST: bad_manifest},
                                  "new_files": {MANIFEST: "factory/a.txt\n"}}, f"{MANIFEST} at "),
        ]
        for name, kwargs, expected in cases:
            with self.subTest(name):
                self.setUp()
                self.log_scenario(**kwargs)
                before = self.state()
                code, lines, err = self.run_update()
                self.assert_refused(code, lines, err, before, expected)
                self.assertIn("is not UTF-8", err)

    def test_local_rules_of_changed_agents(self):
        local = "Intro.\n<!-- factory-rule: r1 -->\nA rule.\n<!-- factory-rule: r2 -->\n"
        other = "<!-- factory-rule: i1 -->\n"
        _, new = self.log_scenario(
            None, changelog(entry(5, manual=["Five."])),
            base_files={"factory/agents/builder.md": "b1\n", "factory/agents/intake.md": "i1\n"},
            project={"factory/local/builder.md": local, "factory/local/intake.md": other},
            new_files={"factory/agents/builder.md": "b2\n"})
        code, lines, err = self.run_update()
        self.assertEqual((code, err), (0, ""))
        rule = "in factory/local/builder.md: factory/agents/builder.md changed upstream; " \
               "check it still applies"
        self.assertEqual(lines, ["updated factory/agents/builder.md", self.committed_line(new),
                                 "manual step #5: Five.", f"local rule r1 {rule}",
                                 f"local rule r2 {rule}"])
        for path, text in (("factory/local/builder.md", local),
                           ("factory/local/intake.md", other)):
            self.assertEqual(self.show(path), text.encode())
            self.assertEqual((self.project / path).read_bytes(), text.encode())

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

    def test_settings_changed_upstream_is_still_manual(self):
        settings = '{"permissions": {"allow": ["a"]}}\n'
        new, (code, lines, err) = self.run_applied(
            None, [entry(2, applied=[("allow", "c")])],
            base_files={"factory/a.txt": "a\n", PERMS_PATH: settings},
            new_files={PERMS_PATH: '{"permissions": {"allow": ["a", "up"]}}\n'})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [f"manual {PERMS_PATH}",
                                 f"applied step #2: added `c` to {PERMS_PATH}",
                                 self.committed_line(new)])
        self.assertEqual(self.show(PERMS_PATH), b'{"permissions": {"allow": ["a", "c"]}}\n')

    def test_bad_applied_step_or_settings_refuses(self):
        valid = '{"permissions": {"allow": []}}\n'
        cases = [
            ("bad kind", "- deny `x`\n", valid, "#4"),
            ("empty value", "- allow ``\n", valid, "#4"),
            ("backtick", "- allow `a`b`\n", valid, "#4"),
            ("leading space", "- allow ` a`\n", valid, "#4"),
            ("trailing space", "- allow `a `\n", valid, "#4"),
            ("tab", "- allow `a\tb`\n", valid, "#4"),
            ("control character", "- gitignore `a\x01b`\n", valid, "#4"),
            ("continuation line", "- allow `a`\n  more\n", valid, "#4"),
            ("settings an array", ("allow", "c"), "[]\n", "not a JSON object"),
            ("permissions a list", ("allow", "c"), '{"permissions": []}\n',
             "permissions is not an object"),
            ("allow an object", ("allow", "c"), '{"permissions": {"allow": {}}}\n',
             "permissions.allow is not a list"),
            ("invalid JSON", ("allow", "c"), '{"permissions": \n', "not valid JSON"),
            ("duplicate key", ("allow", "c"), '{"a": 1, "a": 2}\n', 'duplicate key "a"'),
            ("nested duplicate key", ("allow", "c"),
             '{"permissions": {"allow": [], "allow": []}}\n', 'duplicate key "allow"'),
            ("settings not UTF-8", ("allow", "c"), b'{"x": "\xff"}\n', "not UTF-8"),
            ("missing settings", ("allow", "c"), None, "missing or not a regular file"),
            ("gitignore a folder", ("gitignore", "c"), valid, "not a regular file"),
        ]
        for name, step, settings, expected in cases:
            with self.subTest(name):
                self.setUp()
                project = {PERMS_PATH: settings} if settings is not None else {}
                if name == "gitignore a folder":
                    project[f"{GITIGNORE}/x"] = "x\n"
                self.log_scenario(None, changelog(entry(4, applied=[step]), entry(3)),
                                  project=project)
                before = self.state()
                code, lines, err = self.run_update()
                self.assert_refused(code, lines, err, before, expected)
                if isinstance(step, str):
                    self.assertIn("malformed applied step", err)

    def test_malformed_step_the_base_had_is_ignored(self):
        old = entry(1, applied=["- allow `bad \n", "  continued\n"])
        new, (code, lines, err) = self.run_applied(
            '{"permissions": {"allow": []}}\n',
            [entry(2, applied=[("allow", "c")]), old], base_log=changelog(old))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [f"applied step #2: added `c` to {PERMS_PATH}",
                                 self.committed_line(new)])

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
