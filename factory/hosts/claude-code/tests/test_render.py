"""Conformance tests for rendering with the Claude Code adapter (spec 024 US1).

They render the shared neutral fixture definitions (tests/fixtures/
definitions/) with the shipped adapter and the neutral models the conformance
suite uses (model-small, model-medium, model-large) into a temporary target.
The byte-for-byte comparison with fixtures/render/ is the conformance suite's
(tests/test_host_conformance.py, ADR 0056). They never touch the real
.claude/ folder.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent.parent
HOSTS_DIR = ADAPTER_DIR.parent
EXPECTED = Path(__file__).resolve().parent / "fixtures" / "render"
ROOT = ADAPTER_DIR.parents[2]
DEFINITIONS = ROOT / "tests" / "fixtures" / "definitions"
sys.path.insert(0, str(HOSTS_DIR.parent / "bin"))

import factory_render

NEUTRAL_MODELS = {"small": "model-small", "medium": "model-medium", "large": "model-large"}
AGENT_KEYS = ["name", "description", "tools", "model", "hooks"]
SKILL_KEYS = ["name", "description"]


def frontmatter_keys(text):
    lines = text.split("\n")
    keys = []
    for line in lines[1:lines.index("---", 1)]:
        if line[:1].isalpha():
            keys.append(line.split(":", 1)[0])
    return keys


class TestCase(unittest.TestCase):
    def enter(self, cm):
        # Like TestCase.enterContext, which needs Python 3.11; the stack allows 3.10.
        result = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        return result

    def render(self, hosts_dir=HOSTS_DIR, check=False, target=None):
        tmp = Path(self.enter(tempfile.TemporaryDirectory()))
        target = tmp / "target" if target is None else target
        project = tmp / "project"
        project.mkdir()
        local = tmp / "config.local.json"
        local.write_text(json.dumps({"models": NEUTRAL_MODELS}), encoding="utf-8", newline="\n")
        err = io.StringIO()
        code = factory_render.render(
            definitions_dir=DEFINITIONS,
            target=target,
            check=check,
            local_path=local,
            hosts_dir=hosts_dir,
            project_root=project,
            out=io.StringIO(),
            err=err,
        )
        self.assertEqual(list(project.iterdir()), [])
        return code, err.getvalue(), target


class RenderTest(TestCase):
    def test_us1_1_reviewer_code(self):
        _, _, target = self.render()
        text = (target / "agents" / "reviewer-code.md").read_text(encoding="utf-8")
        self.assertIn("\nname: reviewer-code\n", text)
        self.assertIn("\ntools: Read, Grep, Glob, Bash\n", text)
        self.assertIn("\nmodel: model-medium\n", text)
        source = (DEFINITIONS / "reviewer-code.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith(source.split("---\n", 2)[2]))

    def test_us1_1_host_notes_follow_the_instructions(self):
        hosts = Path(self.enter(tempfile.TemporaryDirectory()))
        shutil.copytree(ADAPTER_DIR, hosts / ADAPTER_DIR.name, ignore=shutil.ignore_patterns("tests"))
        notes = hosts / ADAPTER_DIR.name / "notes"
        notes.mkdir(exist_ok=True)
        (notes / "reviewer-code.md").write_text("Run the checks with the Bash tool.\n", encoding="utf-8")
        code, err, target = self.render(hosts_dir=hosts)
        self.assertEqual((code, err), (0, ""))
        text = (target / "agents" / "reviewer-code.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("with your verdict.\n\nRun the checks with the Bash tool.\n"))

    def test_us1_2_finish_hook_is_a_stop_command_hook(self):
        text = (EXPECTED / "agents" / "builder.md").read_text(encoding="utf-8")
        self.assertIn(
            "\nhooks:\n  Stop:\n    - hooks:\n        - type: command\n          command: ",
            text,
        )

    def test_permission_settings_are_declared(self):
        # 024 FR-004: the Gate protects <host_folder>/<permissions_path> (005 FR-003).
        adapter = json.loads((ADAPTER_DIR / "adapter.json").read_text(encoding="utf-8"))
        self.assertEqual(adapter["render"]["host_folder"], ".claude")
        self.assertEqual(adapter["render"]["permissions_path"], "settings.json")

    def test_us4_3_orchestrator_gets_the_scheduling_notes(self):
        _, _, target = self.render()
        text = (target / "skills" / "factory" / "SKILL.md").read_text(encoding="utf-8")
        notes = (ADAPTER_DIR / "notes" / "factory.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n\n" + notes))
        for phrase in ("**Book**: call `CronCreate`", "**List**: call `CronList`", "call `CronDelete`",
                       "leave it alone", "when the queue drains", "off-switch file", "/factory run",
                       "one-shot", "`recurring` set to\n  `false`", "five\n  fields, local time",
                       "On a host without scheduled prompts (no H10), book nothing, and say once per\nrun: "
                       "\"Automatic restart is unavailable"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_builder_gets_the_read_before_editing_notes(self):
        _, _, target = self.render()
        text = (target / "agents" / "builder.md").read_text(encoding="utf-8")
        notes = (ADAPTER_DIR / "notes" / "builder.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n\n" + notes))
        for phrase in ("## Host notes: reading before editing, and waiting", "does not carry over",
                       "even when it is empty", "run_in_background"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_intake_gets_the_finding_files_notes(self):
        # The neutral fixtures have no intake definition, so this reads the real rendered file.
        text = (ROOT / ".claude" / "agents" / "intake.md").read_text(encoding="utf-8")
        notes = (ADAPTER_DIR / "notes" / "intake.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n\n" + notes))
        for phrase in ("## Host notes: finding files in the worktree", "files_with_matches",
                       "`**/specs/*/spec.md`", ".worktrees/", "specs/README.md"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_us1_1_orchestrator_gets_the_spawn_message_and_stop_notes(self):
        # Spec 016 US2: the host terms for carrying out next actions live in the notes.
        _, _, target = self.render()
        text = (target / "skills" / "factory" / "SKILL.md").read_text(encoding="utf-8")
        notes = (ADAPTER_DIR / "notes" / "factory.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n\n" + notes))
        for phrase in ("## Host notes: spawning, messaging and stopping agents",
                       "call the `Agent` tool\n  with `subagent_type` set to `<agent>`, `name` set to `<name>`",
                       "`run_in_background` set to `true`",
                       "**Message a live agent**: for a `RESUME <name>` line, call `SendMessage`",
                       "`message` set to the message line verbatim",
                       "**Stop a running agent**: call `TaskStop`",
                       "**Usage-limit end**"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_us3_orchestrator_gets_the_standard_input_notes(self):
        # Spec 016 US3: how this host puts the user's words on a tool's standard input.
        _, _, target = self.render()
        text = (target / "skills" / "factory" / "SKILL.md").read_text(encoding="utf-8")
        notes = (ADAPTER_DIR / "notes" / "factory.md").read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n\n" + notes))
        for phrase in ("## Host notes: passing the user's words on standard input",
                       "Call the `Write` tool to write the text",
                       "a new file outside the checkout",
                       "Call the `Bash` tool to run the Ledger command with standard input\n"
                       "   redirected from that file",
                       "Never put the words in the command text, a heredoc or an `echo`."):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        rendered = (ROOT / ".claude" / "skills" / "factory" / "SKILL.md")
        self.assertIn("## Host notes: passing the user's words on standard input",
                      rendered.read_text(encoding="utf-8"))

    def test_us4_4_render_copies_the_permission_settings(self):
        _, _, target = self.render()
        self.assertEqual((target / "settings.json").read_bytes(), (ADAPTER_DIR / "settings.json").read_bytes())

    def test_us1_5_entry_point_is_a_skill(self):
        _, _, target = self.render()
        text = (target / "skills" / "factory" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(frontmatter_keys(text), SKILL_KEYS)

    def test_expected_files_pass_the_metadata_rule(self):
        declared = json.loads((ADAPTER_DIR / "adapter.json").read_text(encoding="utf-8"))["render"]
        self.assertEqual(list(declared["agent_metadata"]), AGENT_KEYS)
        self.assertEqual(list(declared["entry_point_metadata"]), SKILL_KEYS)
        for path in sorted(EXPECTED.rglob("*.md")):
            with self.subTest(file=str(path.relative_to(EXPECTED))):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(text.split("\n", 1)[0], "---")
                if path.name == "SKILL.md":
                    allowed, name = SKILL_KEYS, path.parent.name
                else:
                    allowed, name = AGENT_KEYS, path.stem
                keys = frontmatter_keys(text)
                # hooks is the one optional key.
                self.assertEqual(keys, [k for k in allowed if k != "hooks" or "hooks" in keys])
                self.assertIn(f"\nname: {name}\n", text)

    def test_us1_4_check_passes_on_the_expected_files(self):
        code, err, _ = self.render(check=True, target=EXPECTED)
        self.assertEqual((code, err), (0, ""))


class FreshnessTest(unittest.TestCase):
    """The product's rendered files in .claude/ are current (US1.4, US1.5).

    It lives here, not in the core tests, because the target folder is named
    after this host. It renders the real definitions with the shipped
    configuration and writes nothing.
    """

    def test_rendered_files_are_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            code = factory_render.render(
                target=ROOT / ".claude",
                check=True,
                local_path=Path(tmp) / "config.local.json",
                out=io.StringIO(),
                err=err,
            )
        self.assertEqual(code, 0, f"stale rendered files; render again:\n{err.getvalue()}")

    def test_rendered_reviewer_has_no_write_or_edit_tool(self):
        # Spec 014 FR-003, on every reviewer file the host loads.
        tool_classes = json.loads((ADAPTER_DIR / "adapter.json").read_text(encoding="utf-8"))["tool_classes"]
        for name in ("reviewer-code.md", "reviewer-security.md", "reviewer-ux.md", "reviewer-ui.md"):
            with self.subTest(reviewer=name):
                text = (ROOT / ".claude" / "agents" / name).read_text(encoding="utf-8")
                lines = text.split("\n")
                tools_line = next(line for line in lines[1:lines.index("---", 1)] if line.startswith("tools:"))
                tools = [t.strip() for t in tools_line.split(":", 1)[1].split(",")]
                classes = {tool_classes[t] for t in tools}
                self.assertEqual(classes, {"read", "search", "shell"})


if __name__ == "__main__":
    unittest.main()
