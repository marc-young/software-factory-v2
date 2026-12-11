"""Tests for the updater's steps from the changelog (spec 021 User Story 2): the
manual steps, the local-rule reminders and the refusals.

The settings and .gitignore edits that applied steps make are in
test_update_applied. Split from test_update, whose fixture they use: an
upstream repository whose commits are made through its index, a project
repository with a bare origin, a hosts folder with a fake adapter and temporary
configs. Nothing touches this checkout's files, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import unittest

from tests.test_update import (CHANGELOG, GITIGNORE, MANIFEST, PERMS_PATH, UpdateFixture,
                               changelog, entry)


class StepsTest(UpdateFixture):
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


if __name__ == "__main__":
    unittest.main()
