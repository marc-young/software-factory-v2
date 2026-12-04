"""Core tests for rendering portable definitions (spec 024 US1).

They render the neutral fixture definitions with a fake adapter written to a
temporary hosts folder, a temporary configuration with neutral model names and
a temporary target folder.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "definitions"
sys.path.insert(0, str(BIN_DIR))

import factory_render

HOST = "fake-host"
CONFIG = {
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
}
RENDER = {
    "host_folder": ".fake-host",
    "agent_path": "roles/{name}.md",
    "entry_point_path": "commands/{name}/ENTRY.md",
    "agent_metadata": {
        "id": "name", "summary": "description", "allowed": "tools", "engine": "model", "events": "hooks",
    },
    "entry_point_metadata": {"id": "name", "summary": "description"},
    "tools": {
        "read": ["view"],
        "search": ["find-text", "find-files"],
        "shell": ["run"],
        "edit": ["patch"],
        "write": ["create"],
        "agent": ["spawn"],
        "message": ["send"],
    },
    "list_separator": ", ",
    "hooks": {"finish": ["  on-done:", "    command: check-it"]},
    "provenance": "# made by {generator} from {source}; do not edit",
    "notes": "notes/{role}.md",
}


class RenderTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.hosts = self.dir / "hosts"
        self.definitions = self.dir / "definitions"
        self.project = self.dir / "project"
        self.target = self.dir / "target"
        self.project.mkdir()
        self.shipped = self.dir / "config.json"
        self.local = self.dir / "config.local.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        shutil.copytree(FIXTURES, self.definitions)
        self.write_adapter(["H1", "H4", "H7"])

    def write_adapter(self, capabilities, render=RENDER):
        folder = self.hosts / HOST
        folder.mkdir(parents=True, exist_ok=True)
        declarations = {
            "name": HOST,
            "capabilities": capabilities,
            "usage_categories": ["input", "output"],
            "render": render,
        }
        (folder / "adapter.json").write_text(json.dumps(declarations), encoding="utf-8")

    def write_definition(self, name, text):
        (self.definitions / f"{name}.md").write_text(text, encoding="utf-8", newline="\n")

    def render(self, target="default", check=False):
        target = self.target if target == "default" else target
        out, err = io.StringIO(), io.StringIO()
        code = factory_render.render(
            definitions_dir=self.definitions,
            target=target,
            check=check,
            shipped_path=self.shipped,
            local_path=self.local,
            hosts_dir=self.hosts,
            project_root=self.project,
            out=out,
            err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def rendered(self, relative, root=None):
        return ((root or self.target) / relative).read_text(encoding="utf-8")

    def tree(self, root):
        return {
            str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
        }


class RenderAgentTest(RenderTestCase):
    def test_us1_1_agent_gets_host_keys_tools_model_and_instructions(self):
        code, _, err = self.render()
        self.assertEqual((code, err), (0, ""))
        text = self.rendered("roles/reviewer-code.md")
        self.assertEqual(
            text,
            "---\n"
            "# made by factory/bin/factory_render.py from factory/agents/reviewer-code.md; do not edit\n"
            "id: reviewer-code\n"
            "summary: Reviews a job's code changes against its spec. A fixture definition.\n"
            "allowed: view, find-text, find-files, run\n"
            "engine: model-b\n"
            "---\n"
            + (FIXTURES / "reviewer-code.md").read_text(encoding="utf-8").split("---\n", 2)[2],
        )

    def test_us1_1_tool_names_follow_definition_order_without_duplicates(self):
        self.render()
        self.assertIn(
            "\nallowed: view, find-text, find-files, run, patch, create\n",
            self.rendered("roles/builder.md"),
        )

    def test_us1_1_host_notes_follow_the_instructions(self):
        notes = self.hosts / HOST / "notes"
        notes.mkdir()
        (notes / "reviewer-code.md").write_text("Host note for reviewers.\n", encoding="utf-8")
        code, _, _ = self.render()
        self.assertEqual(code, 0)
        text = self.rendered("roles/reviewer-code.md")
        self.assertTrue(text.endswith("with your verdict.\n\nHost note for reviewers.\n"))
        self.assertNotIn("Host note", self.rendered("roles/builder.md"))

    def test_us3_2_models_override_changes_the_rendered_model(self):
        self.render()
        self.assertIn("\nengine: model-b\n", self.rendered("roles/reviewer-code.md"))
        self.local.write_text(json.dumps({"models": {"medium": "model-z"}}), encoding="utf-8")
        code, _, _ = self.render()
        self.assertEqual(code, 0)
        self.assertIn("\nengine: model-z\n", self.rendered("roles/reviewer-code.md"))
        self.assertIn("\nengine: model-c\n", self.rendered("roles/builder.md"))


class FinishHookTest(RenderTestCase):
    def test_us1_2_without_finish_capability_the_hook_is_left_out(self):
        self.write_adapter(["H1", "H4"])
        code, _, err = self.render()
        self.assertEqual(code, 0)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("builder", err)
        text = self.rendered("roles/builder.md")
        self.assertNotIn("events:", text)
        self.assertNotIn("on-done", text)

    def test_with_finish_capability_the_hook_is_rendered(self):
        code, _, err = self.render()
        self.assertEqual((code, err), (0, ""))
        self.assertIn(
            "\nengine: model-c\nevents:\n  on-done:\n    command: check-it\n---\n",
            self.rendered("roles/builder.md"),
        )
        self.assertNotIn("events:", self.rendered("roles/reviewer-code.md"))


VALID_AGENT = "---\nname: {name}\ndescription: d\ntools: read\ntier: small\n{extra}---\nBody.\n"


class ValidationTest(RenderTestCase):
    CASES = (
        # (file name, definition text, text the error line must contain)
        ("bad-key", VALID_AGENT.format(name="bad-key", extra="colour: red\n"), "colour"),
        ("bad-missing", "---\nname: bad-missing\ndescription: d\ntools: read\n---\nBody.\n", "tier"),
        ("bad-class", VALID_AGENT.format(name="bad-class", extra="").replace("tools: read", "tools: read, teleport"), "teleport"),
        ("bad-tier", VALID_AGENT.format(name="bad-tier", extra="").replace("tier: small", "tier: huge"), "huge"),
        ("bad-name", VALID_AGENT.format(name="other-name", extra=""), "other-name"),
        ("factory", "---\nname: factory\ndescription: d\ntier: small\n---\nBody.\n", "tier"),
        ("bad-hook", VALID_AGENT.format(name="bad-hook", extra="hooks: start\n"), "start"),
        ("bad-block", "name: bad-block\n", "line 1"),
        ("bad-open", "---\nname: bad-open\n", "not closed"),
    )

    def test_us1_3_one_line_naming_file_and_problem_and_nothing_written(self):
        for name, text, offending in self.CASES:
            with self.subTest(name=name):
                shutil.rmtree(self.definitions)
                shutil.copytree(FIXTURES, self.definitions)
                self.write_definition(name, text)
                code, out, err = self.render()
                self.assertNotEqual(code, 0)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(f"{name}.md", err)
                self.assertIn(offending, err)
                self.assertNotIn("Traceback", err)
                self.assertFalse(self.target.exists() and any(self.target.iterdir()))
                self.assertEqual(list(self.project.iterdir()), [])

    def test_config_error_is_one_line(self):
        self.shipped.write_text(json.dumps(dict(CONFIG, host="nowhere")), encoding="utf-8")
        code, _, err = self.render()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("nowhere", err)
        self.assertFalse(self.target.exists())

    def test_adapter_without_render_declarations_is_one_line(self):
        self.write_adapter(["H1"], render=None)
        code, _, err = self.render()
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("render", err)
        self.assertFalse(self.target.exists())


class CheckTest(RenderTestCase):
    def test_us1_4_check_names_each_stale_file_and_writes_nothing(self):
        self.render()
        self.assertEqual(self.render(check=True), (0, "", ""))
        edited = self.target / "roles" / "builder.md"
        deleted = self.target / "commands" / "factory" / "ENTRY.md"
        edited.write_text("hand edit\n", encoding="utf-8")
        deleted.unlink()
        before = self.tree(self.target)
        code, _, err = self.render(check=True)
        self.assertNotEqual(code, 0)
        lines = err.splitlines()
        self.assertEqual(len(lines), 2, err)
        self.assertTrue(any(str(edited) in line for line in lines))
        self.assertTrue(any(str(deleted) in line for line in lines))
        self.assertEqual(self.tree(self.target), before)

    def test_check_without_definitions_passes(self):
        shutil.rmtree(self.definitions)
        self.assertEqual(self.render(check=True), (0, "", ""))
        self.assertFalse(self.target.exists())


class TargetTest(RenderTestCase):
    def test_us1_5_target_holds_the_files_and_the_host_folder_is_untouched(self):
        code, _, _ = self.render()
        self.assertEqual(code, 0)
        self.assertEqual(
            sorted(self.tree(self.target)),
            sorted(str(Path(p)) for p in (
                "roles/builder.md", "roles/reviewer-code.md", "commands/factory/ENTRY.md",
            )),
        )
        self.assertEqual(list(self.project.iterdir()), [])

    def test_us1_5_orchestrator_has_entry_point_keys_only(self):
        self.render()
        self.assertEqual(
            self.rendered("commands/factory/ENTRY.md"),
            "---\n"
            "# made by factory/bin/factory_render.py from factory/agents/factory.md; do not edit\n"
            "id: factory\n"
            "summary: Runs the factory. A fixture definition.\n"
            "---\n"
            "\n# Factory\n\nStart agents with the agent tool and answer them with the message tool.\n",
        )

    def test_without_target_files_go_to_the_host_folder_under_the_project_root(self):
        code, _, _ = self.render(target=None)
        self.assertEqual(code, 0)
        host_folder = self.project / ".fake-host"
        self.assertTrue((host_folder / "roles" / "reviewer-code.md").is_file())
        self.assertTrue((host_folder / "commands" / "factory" / "ENTRY.md").is_file())
        self.assertFalse(self.target.exists())
        self.assertEqual(self.render(target=None, check=True), (0, "", ""))


class DeterminismTest(RenderTestCase):
    def test_fr005_same_inputs_give_identical_lf_files_with_provenance(self):
        other = self.dir / "other"
        self.render()
        self.render(target=other)
        first = self.tree(self.target)
        self.assertEqual(first, self.tree(other))
        for relative, data in first.items():
            with self.subTest(file=relative):
                self.assertNotIn(b"\r", data)
                name = Path(relative).stem if Path(relative).parent.name == "roles" else "factory"
                self.assertIn(f"from factory/agents/{name}.md".encode(), data.split(b"\n")[1])

    def test_crlf_definitions_render_with_lf(self):
        source = (FIXTURES / "reviewer-code.md").read_text(encoding="utf-8")
        (self.definitions / "reviewer-code.md").write_bytes(source.replace("\n", "\r\n").encode())
        self.render()
        self.assertNotIn(b"\r", (self.target / "roles" / "reviewer-code.md").read_bytes())


PERMISSIONS_RENDER = dict(RENDER, permissions_path="perms/allow.json", permissions_source="allow-source.json")
PERMISSIONS_SOURCE = b'{\n  "allow": ["view", "run(ls)"]\n}\n'


class PermissionsTest(RenderTestCase):
    def setUp(self):
        super().setUp()
        self.write_adapter(["H1", "H4", "H7", "H11"], render=PERMISSIONS_RENDER)
        self.source = self.hosts / HOST / "allow-source.json"
        self.source.write_bytes(PERMISSIONS_SOURCE)
        self.rendered_path = self.target / "perms" / "allow.json"

    def test_us4_4_declared_source_is_copied_byte_for_byte(self):
        code, out, err = self.render()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.rendered_path.read_bytes(), PERMISSIONS_SOURCE)
        self.assertIn("perms/allow.json", out)
        self.assertEqual(self.render(check=True), (0, "", ""))

    def test_us4_4_without_target_it_goes_under_the_host_folder(self):
        code, _, _ = self.render(target=None)
        self.assertEqual(code, 0)
        self.assertEqual((self.project / ".fake-host" / "perms" / "allow.json").read_bytes(), PERMISSIONS_SOURCE)

    def test_us4_4_check_names_a_missing_or_edited_settings_file(self):
        self.render()
        self.rendered_path.unlink()
        code, _, err = self.render(check=True)
        self.assertEqual(code, 1)
        self.assertEqual(err, f"{self.rendered_path}: missing; render again\n")
        self.render()
        self.rendered_path.write_bytes(b'{"allow": ["*"]}\n')
        code, _, err = self.render(check=True)
        self.assertEqual(code, 1)
        self.assertEqual(err, f"{self.rendered_path}: out of date; render again\n")
        self.assertEqual(self.rendered_path.read_bytes(), b'{"allow": ["*"]}\n')

    def test_us4_4_without_the_capability_no_settings_file(self):
        self.write_adapter(["H1", "H4", "H7"], render=PERMISSIONS_RENDER)
        code, _, err = self.render()
        self.assertEqual((code, err), (0, ""))
        self.assertFalse((self.target / "perms").exists())
        self.assertEqual(self.render(check=True), (0, "", ""))

    def test_us4_4_without_the_declaration_no_settings_file(self):
        render = {k: v for k, v in PERMISSIONS_RENDER.items() if k != "permissions_source"}
        self.write_adapter(["H1", "H4", "H7", "H11"], render=render)
        code, _, err = self.render()
        self.assertEqual((code, err), (0, ""))
        self.assertFalse((self.target / "perms").exists())

    def test_us4_4_missing_source_is_one_line_and_nothing_written(self):
        self.source.unlink()
        for kind in ("missing", "folder"):
            with self.subTest(kind=kind):
                if kind == "folder":
                    self.source.mkdir()
                code, _, err = self.render()
                self.assertEqual(code, 1)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("allow-source.json", err)
                self.assertNotIn("Traceback", err)
                self.assertFalse(self.target.exists())


class CommandLineTest(unittest.TestCase):
    def run_tool(self, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(
            [sys.executable, "-B", str(BIN_DIR / "factory_render.py"), *args],
            capture_output=True, text=True, env=env,
        )

    def test_unknown_option_is_one_line(self):
        result = self.run_tool("--bogus")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
        self.assertIn("--bogus", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_check_with_a_target_writes_nothing(self):
        # The real definitions are missing from the empty target, so the check
        # reports each one as missing and fails, but writes nothing.
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_tool("--target", tmp, "--check")
            # The real definitions are not rendered into the empty target.
            self.assertEqual(result.returncode, 1, result.stderr)
            lines = result.stderr.splitlines()
            self.assertTrue(lines)
            for line in lines:
                self.assertTrue(line.endswith(": missing; render again"), line)
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
