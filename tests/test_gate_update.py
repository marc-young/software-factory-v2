"""Tests for the Gate's applied-step allowance for an update branch (spec 005 User Story 6).

Split from test_gate, whose fixture they use: a temporary bare origin, a main
checkout cloned from it with a fixture factory/checks.sh and factory/jobs/
inside, the job's workspace on factory/<id>, a hosts folder with a fake adapter
and temporary configs, plus a temporary upstream repository reached through
upstream_url in the local config. Nothing touches the product's jobs folder,
the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_changelog
import factory_config
import factory_gate
import factory_ledger
import factory_update
from tests.repo_template import from_template
from tests.test_gate import HOST_FOLDER, JOB, PERMISSIONS, GateFixture
from tests.test_ledger_create import git
from tests.test_update import changelog, entry

# The permission settings path of the fake adapter and the upstream pin.
PERMS = f"{HOST_FOLDER}/{PERMISSIONS}"
PIN = "factory/UPSTREAM"
BASE_PERMS = {"permissions": {"allow": ["Old(a)", "Old(b)"], "deny": []},
              "flag": True, "level": 1}


class GateUpdateTest(GateFixture):
    def upstream_commit(self, files, repo=None):
        """Commit {path: text or bytes} in the temporary upstream; return its SHA."""
        repo = self.upstream if repo is None else repo
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        if files:
            git(repo, "add", "--", *files)
        git(repo, "commit", "-q", "--allow-empty", "-m", "Upstream")
        return git(repo, "rev-parse", "HEAD")

    def make_upstream(self, old_log=None, new_log=None, base_perms=BASE_PERMS, url=True):
        """An upstream whose main moves old pin -> new pin, and a base pinned to the old one.

        The new commit's changelog adds #2, whose applied steps allow New(x) and
        New(y). The base's permission settings are base_perms (JSON, or text).
        The upstream is built once per class for each old_log and new_log, and
        copied into the test's folder.
        """
        if old_log is None:
            old_log = changelog(entry(1, applied=[("allow", "Old(a)")]))
        if new_log is None:
            new_log = changelog(entry(2, applied=[("allow", "New(x)"), ("gitignore", "tmp/"),
                                                  ("allow", "New(y)")]),
                                entry(1, applied=[("allow", "Old(a)")]))
        from_template(self, lambda: self.build_upstream(old_log, new_log),
                      key=("upstream", old_log, new_log))
        if url:
            self.local.write_text(json.dumps({"upstream_url": str(self.upstream)}),
                                  encoding="utf-8")
        if not isinstance(base_perms, (str, bytes)):
            base_perms = json.dumps(base_perms, indent=2) + "\n"
        self.base_commit({PIN: f"{self.old_pin}\n", PERMS: base_perms})

    def build_upstream(self, old_log, new_log):
        """The upstream repository with the old pin and the new pin on main."""
        self.upstream = self.dir / "upstream"
        git(self.dir, "init", "-q", "-b", "main", str(self.upstream))
        self.configure(self.upstream)
        self.old_pin = self.upstream_commit({"CHANGELOG.md": old_log} if old_log else {})
        self.new_pin = self.upstream_commit({"CHANGELOG.md": new_log} if new_log else {})

    def settings(self, allow=None, **changes):
        """BASE_PERMS with permissions.allow replaced and top-level keys changed, as text."""
        data = json.loads(json.dumps(BASE_PERMS))
        if allow is not None:
            data["permissions"]["allow"] = allow
        data.update(changes)
        return json.dumps(data, indent=2) + "\n"

    def update_branch(self, perms, pin=None, write=()):
        """Commit the updater's output shape: the new pin and the permission settings."""
        files = {PIN: f"{self.new_pin if pin is None else pin}\n"}
        if perms is not None:
            files[PERMS] = perms
        files.update(dict(write))
        return self.commit(message="Update factory", write=files)

    def allowed(self, *entries):
        names = ", ".join(f"`{e}`" for e in entries)
        return f"allowed: {PERMS} adds {names} (applied steps from upstream {self.new_pin[:7]})"

    def assert_update_allowed(self, *entries):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("GATE: PASS"), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: PASS\n"))
        self.assertEqual(self.section(text, "## Protected paths"), self.allowed(*entries))
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(summary[1], "- Protected paths changed: none.")
        self.assertEqual(summary[2], f"- {PERMS} only adds upstream's applied steps "
                                     f"(upstream {self.new_pin[:7]}).")
        self.assertIn(git(self.workspace, "rev-parse", "--short=7", "HEAD"), summary[3])
        return text

    def assert_no_allowance(self, *reasons, status="M"):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        self.assertIn(f"protected paths changed: {PERMS}", out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        hits = self.section(text, "## Protected paths")
        prefix = f"- {status} {PERMS}: factory-owned (no applied-step allowance: "
        self.assertTrue(hits.startswith(prefix) and hits.endswith(")"), hits)
        self.assertEqual(len(hits.split("\n")), 1, hits)
        for reason in reasons:
            self.assertIn(reason, hits)
        self.assertEqual(self.section(text, "## Summary").split("\n")[1],
                         f"- Protected paths changed: {PERMS} (factory-owned).")
        self.assertNotIn("only adds upstream's applied steps", text)
        return hits

    def recorded_git(self):
        """Patch the Ledger's git to record each call's arguments; return the list."""
        calls = []
        real = factory_ledger.git

        def recording(workspace, *args, **kwargs):
            calls.append(args)
            return real(workspace, *args, **kwargs)

        patcher = mock.patch.object(factory_ledger, "git", recording)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    # US6.1

    def test_us6_1_appending_upstreams_applied_steps_passes(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)", "New(y)"]))
        self.assert_update_allowed("New(x)", "New(y)")

    def test_us6_1_creating_permissions_and_allow_from_an_empty_object_passes(self):
        self.make_upstream(base_perms="{}\n")
        self.update_branch('{\n  "permissions": {\n    "allow": ["New(y)", "New(x)"]\n  }\n}\n')
        self.assert_update_allowed("New(y)", "New(x)")

    def test_us6_1_creating_allow_inside_existing_permissions_passes(self):
        self.make_upstream(base_perms='{"permissions": {"deny": []}}\n')
        self.update_branch('{"permissions": {"deny": [], "allow": ["New(x)"]}}\n')
        self.assert_update_allowed("New(x)")

    def test_us6_1_appending_only_the_listed_values_not_yet_present_passes(self):
        self.make_upstream(base_perms=self.settings(["Old(a)", "New(x)"]))
        self.update_branch(self.settings(["Old(a)", "New(x)", "New(y)"]))
        self.assert_update_allowed("New(y)")

    def test_us6_1_a_missing_changelog_at_the_old_pin_makes_every_entry_new(self):
        self.make_upstream(old_log="")
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_update_allowed("New(x)")

    def test_us6_1_entries_already_at_the_old_pin_are_not_allowed(self):
        self.make_upstream(base_perms="{}\n")
        self.update_branch('{"permissions": {"allow": ["Old(a)"]}}\n')
        self.assert_no_allowance("adds `Old(a)`, which upstream's applied steps don't list")

    # US6.2

    def test_us6_2_the_branchs_own_changelog_is_never_read(self):
        self.make_upstream()
        own = changelog(entry(3, applied=[("allow", "Evil(*)")]))
        self.update_branch(self.settings(["Old(a)", "Old(b)", "Evil(*)"]),
                           write={"CHANGELOG.md": own})
        self.assert_no_allowance("adds `Evil(*)`, which upstream's applied steps don't list")

    def test_us6_2_without_upstream_url_the_updaters_default_is_fetched(self):
        self.make_upstream(url=False)
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        calls = self.recorded_git()
        with mock.patch.object(factory_update, "DEFAULT_UPSTREAM", str(self.upstream)):
            self.assert_update_allowed("New(x)")
        fetches = [args for args in calls if args[0] == "fetch"]
        self.assertEqual(fetches, [("fetch", "--no-tags", "--quiet", str(self.upstream), "main")])

    def test_us6_2_the_main_checkouts_upstream_url_is_fetched(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        calls = self.recorded_git()
        with mock.patch.object(factory_update, "DEFAULT_UPSTREAM", str(self.dir / "nowhere")):
            self.assert_update_allowed("New(x)")
        self.assertIn(("fetch", "--no-tags", "--quiet", str(self.upstream), "main"), calls)

    def test_us6_2_a_short_or_non_hex_new_pin_gets_no_allowance(self):
        self.make_upstream()
        start = git(self.workspace, "rev-parse", "HEAD")
        perms = self.settings(["Old(a)", "Old(b)", "New(x)"])
        for pin in (self.new_pin[:12], "g" * 40, self.new_pin + "0"):
            with self.subTest(pin=pin):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.update_branch(perms, pin=pin)
                self.assert_no_allowance(f'new pin "{pin}" is not a full 40-character SHA')

    def test_us6_2_a_new_pin_upstream_main_lacks_gets_no_allowance(self):
        self.make_upstream()
        git(self.upstream, "checkout", "-q", "-b", "other")
        other = self.upstream_commit({"CHANGELOG.md": changelog(
            entry(5, applied=[("allow", "New(x)")]))})
        git(self.upstream, "checkout", "-q", "main")
        start = git(self.workspace, "rev-parse", "HEAD")
        perms = self.settings(["Old(a)", "Old(b)", "New(x)"])
        for pin in (other, start):
            with self.subTest(pin=pin):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.update_branch(perms, pin=pin)
                self.assert_no_allowance(f"new pin {pin} is not on upstream main from "
                                         f"{self.upstream}")

    def test_us6_2_an_old_pin_that_does_not_resolve_gets_no_allowance(self):
        self.make_upstream()
        for old, reason in (("abcdef1234", "old pin abcdef1234 is not a commit after fetching"),
                            ("not-a-sha", 'old pin "not-a-sha" is not hex')):
            with self.subTest(old=old):
                self.base_commit({PIN: f"{old}\n"})
                self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
                self.assert_no_allowance(reason)

    def test_us6_2_a_missing_old_pin_gets_no_allowance(self):
        self.make_upstream()
        self.base_commit({}, remove=[PIN])
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_no_allowance(f"no {PIN} at the merge base")

    def test_us6_2_the_updaters_parser_decides_the_allowed_list(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "Patched(z)"]))
        self.assert_no_allowance("adds `Patched(z)`")
        real = factory_changelog.parse

        def patched(text):
            entries = real(text)
            for item in entries:
                item.applied = [("allow", "Patched(z)")]
            return entries

        with mock.patch.object(factory_changelog, "parse", side_effect=patched) as parse:
            self.assert_update_allowed("Patched(z)")
        self.assertEqual(parse.call_count, 2)

    # US6.3

    def test_us6_3_changes_beyond_appending_listed_entries_fail_with_the_reason(self):
        self.make_upstream()
        start = git(self.workspace, "rev-parse", "HEAD")
        cases = [
            ("unlisted", self.settings(["Old(a)", "Old(b)", "New(x)", "Other(q)"]),
             "adds `Other(q)`, which upstream's applied steps don't list"),
            ("twice", self.settings(["Old(a)", "Old(b)", "New(x)", "New(x)"]),
             "adds `New(x)` twice"),
            ("present", self.settings(["Old(a)", "Old(b)", "Old(a)"]),
             "adds `Old(a)`, which is already present"),
            ("changed", self.settings(["Old(a)", "Old(c)", "New(x)"]),
             "changes the existing entry `Old(b)` to `Old(c)`"),
            ("reordered", self.settings(["Old(b)", "Old(a)", "New(x)"]),
             "reorders the existing entry `Old(a)`"),
            ("removed", self.settings(["Old(a)"]),
             "removes the existing entry `Old(b)`"),
            ("true to 1", self.settings(["Old(a)", "Old(b)", "New(x)"], flag=1),
             "changes flag besides permissions.allow"),
            ("1 to 1.0", self.settings(["Old(a)", "Old(b)", "New(x)"], level=1.0),
             "changes level besides permissions.allow"),
            ("deny", self.settings(["Old(a)", "Old(b)", "New(x)"],
                                   permissions={"allow": ["Old(a)", "Old(b)", "New(x)"],
                                                "deny": ["X"]}),
             "changes permissions.deny besides permissions.allow"),
            ("new key", self.settings(["Old(a)", "Old(b)", "New(x)"], extra=None),
             f"{PERMS} changes extra besides permissions.allow"),
            ("no entry", json.dumps(BASE_PERMS) + "\n", f"{PERMS} adds no entry"),
        ]
        for name, perms, reason in cases:
            with self.subTest(case=name):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.update_branch(perms)
                self.assert_no_allowance(reason)

    def test_us6_3_a_whitespace_and_key_order_reformat_with_listed_additions_passes(self):
        self.make_upstream()
        self.update_branch('{"level":1,"flag":true,\r\n"permissions":{"deny":[],"allow":'
                           '["Old(a)","Old(b)","New(x)"]}}')
        self.assert_update_allowed("New(x)")

    # US6.4

    def test_us6_4_a_bad_file_at_the_base_or_head_gets_no_allowance(self):
        self.make_upstream()
        good = self.settings(["Old(a)", "Old(b)", "New(x)"])
        cases = [
            ("array", "[]\n", f"{PERMS} at {{where}} is not a JSON object"),
            ("duplicate", '{"permissions": {"allow": []}, "a": {"b": 1, "b": 2}}\n',
             f'{PERMS} at {{where}} has a duplicate key "b"'),
            ("not utf-8", b'{"x": "\xff"}\n', f"{PERMS} at {{where}} is not UTF-8"),
            ("not json", "{not json\n", f"{PERMS} at {{where}} is not valid JSON"),
            ("permissions", '{"permissions": []}\n',
             f"{PERMS} at {{where}}: permissions is not an object"),
            ("allow", '{"permissions": {"allow": {}}}\n',
             f"{PERMS} at {{where}}: permissions.allow is not a list"),
        ]
        for name, bad, reason in cases:
            with self.subTest(case=name, at="base"):
                self.base_commit({PERMS: bad})
                self.update_branch(good)
                self.assert_no_allowance(reason.format(where="the merge base"))
            with self.subTest(case=name, at="HEAD"):
                self.base_commit({PERMS: self.settings()})
                self.update_branch(bad)
                self.assert_no_allowance(reason.format(where="HEAD"))

    def test_us6_4_a_symlink_at_the_base_or_head_gets_no_allowance(self):
        self.make_upstream()
        good = self.settings(["Old(a)", "Old(b)", "New(x)"])
        self.base_commit({PERMS: "other.json"}, modes={PERMS: "120000"})
        self.commit(stage={PIN: f"{self.new_pin}\n", PERMS: good})
        self.assert_no_allowance(f"{PERMS} at the merge base is not a regular file", status="T")
        self.base_commit({PERMS: self.settings()})
        self.commit(stage={PIN: f"{self.new_pin}\n"})
        self.stage(self.workspace, PERMS, "other.json", "120000")
        git(self.workspace, "commit", "-q", "-m", "Link")
        self.assert_no_allowance(f"{PERMS} at HEAD is not a regular file", status="T")

    def test_us6_4_a_file_missing_at_the_base_gets_no_allowance(self):
        self.make_upstream()
        self.base_commit({}, remove=[PERMS])
        self.update_branch('{"permissions": {"allow": ["New(x)"]}}\n')
        self.assert_no_allowance(f"{PERMS} is missing at the merge base", status="A")

    def test_us6_4_an_unreachable_or_invalid_upstream_url_gets_no_allowance(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        nowhere = str(self.dir / "nowhere")
        for value, reason in ((nowhere, f"cannot fetch main from {nowhere}"),
                              ("-oProxyCommand=x", "upstream_url -oProxyCommand=x starts with -"),
                              ("", 'upstream_url must be a non-empty string, found ""')):
            with self.subTest(url=value):
                self.local.write_text(json.dumps({"upstream_url": value}), encoding="utf-8")
                calls = self.recorded_git()
                self.assert_no_allowance(reason)
                fetched = any(args[0] == "fetch" for args in calls)
                self.assertEqual(fetched, value == nowhere)

    def test_us6_4_a_non_utf8_upstream_changelog_gets_no_allowance(self):
        self.make_upstream(new_log=b"# Changelog\n\n## #2: x\n\xff\n")
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_no_allowance(f"CHANGELOG.md at upstream {self.new_pin[:7]} is not UTF-8")

    def test_us6_4_a_malformed_applied_step_gets_no_allowance(self):
        self.make_upstream(new_log=changelog(entry(2, applied=["- allow New(x)\n"])))
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_no_allowance(f"malformed applied step in #2 at upstream "
                                 f'{self.new_pin[:7]}: "- allow New(x)"')

    def test_us6_4_a_git_that_cannot_start_gets_no_allowance(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        real = factory_ledger.git

        def broken(workspace, *args, **kwargs):
            if args[0] == "fetch":
                raise factory_ledger.Refusal("cannot run git: gone")
            return real(workspace, *args, **kwargs)

        with mock.patch.object(factory_ledger, "git", broken):
            self.assert_no_allowance("cannot run git: gone")

    # US6.5

    def test_us6_5_without_a_pin_move_nothing_is_fetched_and_us2_applies(self):
        self.make_upstream()
        self.commit(write={PERMS: self.settings(["Old(a)", "Old(b)", "New(x)"])})
        calls = self.recorded_git()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"),
                         f"- M {PERMS}: factory-owned")
        self.assertEqual([args for args in calls if args[0] == "fetch"], [])

    def test_us6_5_a_pin_move_without_the_permission_file_fetches_nothing(self):
        self.make_upstream()
        self.update_branch(None)
        calls = self.recorded_git()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"), "None.")
        self.assertEqual(len(self.section(self.record_text(), "## Summary").split("\n")), 3)
        self.assertEqual([args for args in calls if args[0] == "fetch"], [])

    # FR-003, SC-001: the allowance hides no other hit

    def test_us6_fr_003_an_allowed_file_does_not_hide_other_hits(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]),
                           write={"factory/checks.sh": "#!/bin/sh\nexit 0\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn("protected paths changed: factory/checks.sh", out)
        self.assertNotIn(PERMS, out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        self.assertEqual(self.section(text, "## Protected paths").split("\n"),
                         ["- M factory/checks.sh: factory-owned", self.allowed("New(x)")])
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(summary[1], "- Protected paths changed: factory/checks.sh "
                                     "(factory-owned).")
        self.assertEqual(summary[2], f"- {PERMS} only adds upstream's applied steps "
                                     f"(upstream {self.new_pin[:7]}).")

    # Case: the exact permission path only

    def test_us6_another_case_of_the_permission_path_gets_no_allowance(self):
        self.make_upstream()
        other = PERMS.upper()
        calls = self.recorded_git()
        self.commit(stage={PIN: f"{self.new_pin}\n",
                           other: self.settings(["Old(a)", "Old(b)", "New(x)"])})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"),
                         f"- A {other}: factory-owned")
        self.assertEqual([args for args in calls if args[0] == "fetch"], [])

    # FR-006, FR-007: the merge-time run

    def test_us6_the_merge_time_run_applies_the_allowance(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        config = factory_config.load("factory_gate", self.shipped, self.local,
                                     factory_config.HostRegistry(self.hosts))
        verdict, head, path, reasons = factory_gate.merge_run(
            self.jobs, JOB, config, self.hosts, self.main, os.environ)
        self.assertEqual((verdict, reasons), ("PASS", []))
        self.assertEqual(path, f"{JOB}/round-1/merge-checks.md")
        text = (self.job_dir / "round-1" / "merge-checks.md").read_bytes().decode("utf-8")
        self.assertTrue(text.startswith("GATE: PASS\n"))
        self.assertEqual(self.section(text, "## Protected paths"), self.allowed("New(x)"))
        self.assertIn(f"- {PERMS} only adds upstream's applied steps "
                      f"(upstream {self.new_pin[:7]}).", self.section(text, "## Summary"))
        self.assertFalse((self.job_dir / "round-1" / "checks.md").exists())


if __name__ == "__main__":
    unittest.main()
