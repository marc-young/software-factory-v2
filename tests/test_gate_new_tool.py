"""Tests for the Gate's new-tool allowance (spec 005 User Story 7).

They use test_gate's fixture: a temporary bare origin, a main checkout cloned
from it with a fixture factory/checks.sh and factory/jobs/ inside, the job's
workspace on factory/<id>, a hosts folder with a fake adapter whose render
declares permissions_tool_entries, and temporary configs. Nothing touches the
product's jobs folder, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_config
import factory_gate
from tests.test_gate import HOST_FOLDER, JOB, PERMISSIONS, GateFixture
from tests.test_ledger_create import HOST, git

PERMS = f"{HOST_FOLDER}/{PERMISSIONS}"
PIN = "factory/UPSTREAM"
TEMPLATES = ["Run(a {path})", "Run(b {path})"]
TOOL = "factory/bin/factory_x.py"
OLD_TOOL = "factory/bin/factory_old.py"
BASE_PERMS = {"permissions": {"allow": ["Old(a)", "Old(b)"], "deny": []},
              "flag": True, "level": 1}


def entries(tool):
    return [template.replace("{path}", tool) for template in TEMPLATES]


class GateNewToolTest(GateFixture):
    def setUp(self):
        super().setUp()
        self.write_adapter({"host_folder": HOST_FOLDER, "permissions_path": PERMISSIONS,
                            "permissions_tool_entries": TEMPLATES})
        self.base_commit({PERMS: self.settings(), OLD_TOOL: "print('old')\n"})
        self.start = git(self.workspace, "rev-parse", "HEAD")

    def settings(self, allow=None, **changes):
        """BASE_PERMS with permissions.allow replaced and top-level keys changed, as text."""
        data = json.loads(json.dumps(BASE_PERMS))
        if allow is not None:
            data["permissions"]["allow"] = allow
        data.update(changes)
        return json.dumps(data, indent=2) + "\n"

    def tool_branch(self, perms, tools=(TOOL,), write=(), **changes):
        """Commit the added tools and the permission settings on the job branch."""
        files = {tool: "print('tool')\n" for tool in tools}
        if perms is not None:
            files[PERMS] = perms
        files.update(dict(write))
        return self.commit(message="Add a tool", write=files, **changes)

    def reset(self):
        git(self.workspace, "reset", "-q", "--hard", self.start)

    def allowed(self, added, tools=(TOOL,)):
        names = ", ".join(f"`{e}`" for e in added)
        paths = ", ".join(f"`{t}`" for t in tools)
        return f"allowed: {PERMS} adds {names} (entries for the new tools {paths})"

    def summary_line(self, tools=(TOOL,)):
        paths = ", ".join(f"`{t}`" for t in tools)
        return f"- {PERMS} only adds the allowlist entries for the new tools {paths}."

    def assert_allowed(self, added, tools=(TOOL,)):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("GATE: PASS"), out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: PASS\n"))
        self.assertEqual(self.section(text, "## Protected paths"), self.allowed(added, tools))
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(summary[1], "- Protected paths changed: none.")
        self.assertEqual(summary[2], self.summary_line(tools))
        return text

    def assert_no_allowance(self, reason, status="M"):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        self.assertIn(f"protected paths changed: {PERMS}", out)
        text = self.record_text()
        hits = self.section(text, "## Protected paths")
        prefix = f"- {status} {PERMS}: factory-owned (no new-tool allowance: "
        self.assertTrue(hits.startswith(prefix) and hits.endswith(")"), hits)
        self.assertEqual(len(hits.split("\n")), 1, hits)
        self.assertIn(reason, hits)
        self.assertNotIn("only adds the allowlist entries", text)
        return hits

    def assert_plain_hit(self, path=PERMS, status="M"):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        text = self.record_text()
        self.assertEqual(self.section(text, "## Protected paths"),
                         f"- {status} {path}: factory-owned")
        self.assertNotIn("new-tool allowance", text)
        self.assertNotIn("entries for the new tools", text)

    # US7.1: the allowance applies

    def test_us7_1_adding_a_tool_and_its_entries_passes(self):
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)))
        self.assert_allowed(entries(TOOL))

    def test_us7_1_entries_in_any_order_for_two_tools_pass(self):
        other = "factory/bin/factory_y.py"
        added = list(reversed(entries(other))) + entries(TOOL)
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + added), tools=(TOOL, other))
        self.assert_allowed(added, tools=(TOOL, other))

    def test_us7_1_a_configured_pattern_for_the_file_is_no_hit(self):
        self.protect(PERMS, f"{HOST_FOLDER}/*")
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)))
        self.assert_allowed(entries(TOOL))

    def test_us7_1_creating_permissions_and_allow_passes(self):
        self.base_commit({PERMS: '{"flag": true}\n'})
        self.tool_branch(json.dumps({"flag": True, "permissions": {"allow": entries(TOOL)}}))
        self.assert_allowed(entries(TOOL))

    # US7.2: no allowance, and the hit names the reason

    def test_us7_2_changes_beyond_the_tools_entries_fail_with_the_reason(self):
        base = ["Old(a)", "Old(b)"]
        cases = [
            ("a tool not added", self.settings(base + entries(TOOL) + entries("factory/bin/factory_y.py")),
             {}, "adds `Run(a factory/bin/factory_y.py)`, which is not an entry for a new tool"),
            ("a modified tool", self.settings(base + entries(TOOL) + entries(OLD_TOOL)),
             {"write": {OLD_TOOL: "print('changed')\n"}},
             f"adds `Run(a {OLD_TOOL})`, which is not an entry for a new tool"),
            ("missing launcher form", self.settings(base + entries(TOOL)[:1]), {},
             f"does not add `Run(b {TOOL})`"),
            ("extra", self.settings(base + entries(TOOL) + ["Other(q)"]), {},
             "adds `Other(q)`, which is not an entry for a new tool"),
            ("twice", self.settings(base + entries(TOOL) + entries(TOOL)[:1]), {},
             f"adds `Run(a {TOOL})` twice"),
            ("changed", self.settings(["Old(a)", "Old(c)"] + entries(TOOL)), {},
             "changes the existing entry `Old(b)` to `Old(c)`"),
            ("reordered", self.settings(["Old(b)", "Old(a)"] + entries(TOOL)), {},
             "reorders the existing entry `Old(a)`"),
            ("removed", self.settings(["Old(a)"]), {},
             "removes the existing entry `Old(b)`"),
            ("another key", self.settings(base + entries(TOOL), extra=None), {},
             f"{PERMS} changes extra besides permissions.allow"),
            ("true to 1", self.settings(base + entries(TOOL), flag=1), {},
             "changes flag besides permissions.allow"),
            ("no entry", self.settings(level=2), {},
             f"{PERMS} changes level besides permissions.allow"),
        ]
        for name, perms, changes, reason in cases:
            with self.subTest(case=name):
                self.reset()
                self.tool_branch(perms, **changes)
                self.assert_no_allowance(reason)

    def test_us7_2_an_entry_already_present_fails(self):
        self.base_commit({PERMS: self.settings(["Old(a)", entries(TOOL)[0]])})
        self.tool_branch(self.settings(["Old(a)", entries(TOOL)[0]] + entries(TOOL)))
        self.assert_no_allowance(f"adds `Run(a {TOOL})`, which is already present")

    def test_us7_2_a_renamed_or_deleted_tool_fails(self):
        new = "factory/bin/factory_new.py"
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(new)), tools=(),
                         rename=[(OLD_TOOL, new)])
        self.assert_no_allowance(f"the branch deletes the factory tool {OLD_TOOL}")
        self.reset()
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)), remove=[OLD_TOOL])
        self.assert_no_allowance(f"the branch deletes the factory tool {OLD_TOOL}")

    def test_us7_2_a_bad_file_at_the_base_or_head_fails(self):
        good = self.settings(["Old(a)", "Old(b)"] + entries(TOOL))
        cases = [
            ("array", "[]\n", f"{PERMS} at {{where}} is not a JSON object"),
            ("duplicate", '{"permissions": {"allow": []}, "a": {"b": 1, "b": 2}}\n',
             f'{PERMS} at {{where}} has a duplicate key "b"'),
            ("not utf-8", b'{"x": "\xff"}\n', f"{PERMS} at {{where}} is not UTF-8"),
        ]
        for name, bad, reason in cases:
            with self.subTest(case=name, at="base"):
                self.base_commit({PERMS: bad})
                self.tool_branch(good)
                self.assert_no_allowance(reason.format(where="the merge base"))
            with self.subTest(case=name, at="HEAD"):
                self.base_commit({PERMS: self.settings()})
                self.tool_branch(bad)
                self.assert_no_allowance(reason.format(where="HEAD"))

    def test_us7_2_a_symlink_at_the_base_or_head_fails(self):
        good = self.settings(["Old(a)", "Old(b)"] + entries(TOOL))
        self.base_commit({PERMS: "other.json"}, modes={PERMS: "120000"})
        self.commit(stage={TOOL: "print('tool')\n", PERMS: good})
        self.assert_no_allowance(f"{PERMS} at the merge base is not a regular file", status="T")
        self.base_commit({PERMS: self.settings()})
        self.commit(stage={TOOL: "print('tool')\n"})
        self.stage(self.workspace, PERMS, "other.json", "120000")
        git(self.workspace, "commit", "-q", "-m", "Link")
        self.assert_no_allowance(f"{PERMS} at HEAD is not a regular file", status="T")

    def test_us7_2_an_adapter_without_a_valid_declaration_fails(self):
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)))
        for value in (None, [], ["Run(a)"], ["Run({path} {path})"], TEMPLATES + TEMPLATES[:1]):
            with self.subTest(value=value):
                render = {"host_folder": HOST_FOLDER, "permissions_path": PERMISSIONS}
                if value is not None:
                    render["permissions_tool_entries"] = value
                self.write_adapter(render)
                self.assert_no_allowance(f"host adapter {HOST} has no valid "
                                         f"render.permissions_tool_entries")

    # US7.3: judged as in US2 (or US6)

    def test_us7_3_a_settings_change_without_a_new_tool_is_judged_as_in_us2(self):
        self.commit(write={PERMS: self.settings(["Old(a)", "Old(b)"] + entries(TOOL))})
        self.assert_plain_hit()

    def test_us7_3_a_tool_path_in_another_case_is_no_tool(self):
        other = "factory/bin/Factory_x.py"
        self.commit(stage={other: "print('tool')\n",
                           PERMS: self.settings(["Old(a)", "Old(b)"] + entries(other))})
        self.assert_plain_hit()

    def test_us7_3_a_tool_name_outside_letters_digits_and_underscores_is_no_tool(self):
        for name in ("factory/bin/factory_*.py", "factory/bin/factory_a b.py",
                     "factory/bin/factory_a:b.py", "factory/bin/factory_a\nb.py",
                     "factory/bin/factory_.py"):
            with self.subTest(name=name):
                git(self.workspace, "reset", "-q", "--hard", self.start)
                self.commit(stage={name: "print('tool')\n",
                                   PERMS: self.settings(["Old(a)", "Old(b)"] + entries(name))})
                self.assert_plain_hit()

    def test_us7_3_an_unsafe_name_beside_a_real_tool_gets_no_allowance(self):
        unsafe = "factory/bin/factory_*.py"
        self.commit(stage={TOOL: "print('tool')\n", unsafe: "print('tool')\n",
                           PERMS: self.settings(["Old(a)", "Old(b)"] + entries(TOOL)
                                                + entries(unsafe))})
        self.assert_no_allowance(f"adds `Run(a {unsafe})`, which is not an entry for a new tool")

    def test_us7_3_the_settings_under_another_case_are_judged_as_in_us2(self):
        other = PERMS.upper()
        self.commit(stage={TOOL: "print('tool')\n",
                           other: self.settings(["Old(a)", "Old(b)"] + entries(TOOL))})
        self.assert_plain_hit(path=other, status="A")

    def test_us7_3_a_branch_that_changes_the_pin_is_judged_by_us6(self):
        self.local.write_text(json.dumps({"upstream_url": str(self.dir / "nowhere")}),
                              encoding="utf-8")
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)),
                         write={PIN: "0" * 40 + "\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        text = self.record_text()
        hits = self.section(text, "## Protected paths")
        self.assertTrue(hits.startswith(f"- M {PERMS}: factory-owned (no applied-step allowance: "),
                        hits)
        self.assertNotIn("new-tool allowance", text)

    # FR-003: the allowance hides no other hit

    def test_us7_an_allowed_file_does_not_hide_other_hits(self):
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)),
                         write={"factory/local/x.md": "Rule.\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn("protected paths changed: factory/local/x.md", out)
        self.assertNotIn(PERMS, out)
        text = self.record_text()
        self.assertEqual(self.section(text, "## Protected paths").split("\n"),
                         ["- A factory/local/x.md: factory-owned", self.allowed(entries(TOOL))])
        self.assertIn(self.summary_line(), self.section(text, "## Summary").split("\n"))

    # FR-007: the merge-time run

    def test_us7_the_merge_time_run_applies_the_allowance(self):
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)))
        config = factory_config.load("factory_gate", self.shipped, self.local,
                                     factory_config.HostRegistry(self.hosts))
        verdict, _, path, reasons = factory_gate.merge_run(
            self.jobs, JOB, config, self.hosts, self.main, os.environ)
        self.assertEqual((verdict, reasons), ("PASS", []))
        self.assertEqual(path, f"{JOB}/round-1/merge-checks.md")
        text = (self.job_dir / "round-1" / "merge-checks.md").read_bytes().decode("utf-8")
        self.assertEqual(self.section(text, "## Protected paths"), self.allowed(entries(TOOL)))
        self.assertIn(self.summary_line(), self.section(text, "## Summary").split("\n"))

    # The entries come from the main checkout's adapter

    def test_us7_a_workspace_copy_of_the_adapter_changes_nothing(self):
        copy = {"name": HOST, "usage_categories": ["input"],
                "render": {"host_folder": HOST_FOLDER, "permissions_path": PERMISSIONS,
                           "permissions_tool_entries": ["Evil({path})"]}}
        adapter = {f"factory/hosts/{HOST}/adapter.json": json.dumps(copy)}
        self.tool_branch(self.settings(["Old(a)", "Old(b)"] + entries(TOOL)), write=adapter)
        self.assert_allowed(entries(TOOL))
        self.reset()
        self.tool_branch(self.settings(["Old(a)", "Old(b)", f"Evil({TOOL})"]), write=adapter)
        self.assert_no_allowance(f"adds `Evil({TOOL})`, which is not an entry for a new tool")

    # AGENTS.md, the docstring and the decision record

    def test_us7_agents_md_docstring_and_adr(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("lets a branch that adds a `factory/bin/factory_*.py` tool append that "
                      "tool's allowlist entries to the permission settings (spec 005 US7)", agents)
        for phrase in ("User Story 7", "new-tool allowance", "permissions_tool_entries",
                       "factory-owned (no new-tool allowance: <reason>)",
                       "entries for the new tools"):
            self.assertIn(phrase, factory_gate.__doc__)
        text = (ROOT / "docs" / "decisions" / "0172-gate-new-tool-allowance.md").read_text(
            encoding="utf-8")
        for phrase in ("## Context", "## Decision", "## Consequences", "ADR 0044",
                       "permissions_tool_entries"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
