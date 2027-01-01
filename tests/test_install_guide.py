"""Tests for the install guide's required content (spec 022 US1, US2, US3, FR-002 to FR-007).

The guide is factory/INSTALL.md, shipped at the same path. The
tests read only the guide, the shipped config and the configured adapter's
declarations. The one test that runs the New project path's checks-script
skeleton (US3) writes only to a temporary folder, and skips when there is no
bash on PATH.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FACTORY_DIR = ROOT / "factory"
sys.path.insert(0, str(FACTORY_DIR / "bin"))

import factory_config

GUIDE = FACTORY_DIR / "INSTALL.md"
CONFIG = json.loads((FACTORY_DIR / "config.json").read_text(encoding="utf-8"))
ADAPTER = json.loads((FACTORY_DIR / "hosts" / CONFIG["host"] / "adapter.json")
                     .read_text(encoding="utf-8"))
STEPS = ("Check", "Copy", "Adapt", "Verify", "Hand over")
IGNORE_LINES = ("/factory/jobs/", "/.worktrees/", "/factory/limits.json", "/factory/resume.off",
                "/factory/health/diagnoses/", "/factory/logs/")
NEW_PROJECT = "New project"
BASH = factory_config.find_shell(os.environ.get("PATH", ""), os.name == "nt",
                                 os.environ.get("SystemRoot"))


def sections(text):
    """{title: body} of every `## ` section, in order."""
    found = {}
    title = None
    for line in text.split("\n"):
        if line.startswith("## "):
            title = line[3:].strip()
            found[title] = ""
        elif title is not None:
            found[title] += line + "\n"
    return found


def flat(text):
    """text with every run of whitespace collapsed to one space."""
    return " ".join(text.split())


def fenced_blocks(text):
    """[(language, dedented body)] of every fenced code block in text."""
    blocks = []
    language = None
    lines = []
    for line in text.split("\n"):
        fence = line.strip()
        if language is None and fence.startswith("```"):
            language = fence[3:].strip()
            lines = []
        elif language is not None and fence == "```":
            blocks.append((language, textwrap.dedent("\n".join(lines)) + "\n"))
            language = None
        elif language is not None:
            lines.append(line)
    return blocks


class InstallGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = GUIDE.read_text(encoding="utf-8")
        cls.text = flat(cls.raw)
        cls.raw_sections = sections(cls.raw)
        cls.sections = {title: flat(body) for title, body in cls.raw_sections.items()}

    def assert_names(self, section, *phrases):
        body = self.sections[section]
        for phrase in phrases:
            with self.subTest(section=section, phrase=phrase):
                self.assertIn(phrase, body)

    def test_has_the_five_steps_in_order(self):
        titles = [title for title in self.sections if title in STEPS]
        self.assertEqual(list(STEPS), titles)

    def test_points_to_the_adapter_install_notes(self):
        self.assertIn("factory/hosts/<host>/install.md", self.text)

    def test_us1_1_check_names_each_prerequisite(self):
        self.assert_names(
            "Check",
            "git repository whose `origin` is on the forge",
            "forge CLI is signed in as a user who can push and manage labels",
            "default branch exists on `origin`",
            "shipped adapter", "`factory/hosts/`",
            "Python 3.10",
            "`factory/manifest.txt`", "`factory/checks.sh`", "`factory/UPSTREAM`",
            "show the user the clash and ask",
            "merged into it, not overwritten",
        )

    def test_us1_1_check_names_the_browser_backend_for_page_facing_projects(self):
        self.assert_names(
            "Check",
            "When the project's changes show up on a page: the browser backend "
            "`agent-browser` is on `PATH`.",
        )

    def test_us1_2_copy_creates_and_stages_the_local_gitkeep(self):
        self.assert_names(
            "Copy",
            "It creates and stages an empty `factory/local/.gitkeep` when that file is missing",
            "The file is created, not shipped",
        )

    def test_us1_4_verify_checks_the_browser_backend_and_what_degrades(self):
        self.assert_names(
            "Verify",
            "`agent-browser --version`",
            "Without it the builder can't check a criterion on a page, and the UI and UX "
            "reviewers can't look at pages: they write `LOOKED AT: nothing (<reason>)` and "
            "ask for CHANGES on every page-facing change.",
        )

    def test_us1_2_copy_names_the_copy_tool(self):
        self.assert_names(
            "Copy",
            "factory_install.py", "--from URL", "--ref REF", "one commit",
            "`#` comments", "40-character", "clash <path>", "no pin",
        )

    def test_us1_3_adapt_names_every_project_owned_file(self):
        self.assert_names(
            "Adapt",
            *IGNORE_LINES, "!/factory/bin/",
            *CONFIG["labels"].values(),
            "`factory/checks.sh`", "`factory/config.local.json`", "`factory/local/",
            "`factory/rerun.sh`", "`.worktrees/`",
            "install, lint, typecheck, test and build", "non-interactively", "rewrites nothing",
            "`host` and `models`", "fresh render",
            "fresh-checkout setup", "dev server", "validation commands", "Software factory",
            "can rerun tests by name",
        )
        self.assertEqual(3, len(CONFIG["labels"]))

    def test_us1_3_ignore_lines_are_one_per_line(self):
        lines = {line.strip() for line in self.raw.split("\n")}
        for line in IGNORE_LINES:
            with self.subTest(line=line):
                self.assertIn(line, lines)

    def test_us1_4_verify_names_each_check(self):
        self.assert_names(
            "Verify",
            "checks pass on the current branch",
            "python3 -B factory/bin/factory_ledger.py queue",
            "factory_contract.py", "factory_render.py --check",
            "valid JSON",
            "git diff --exit-code", "factory/agents",
            "git check-ignore",
            "committable",
            "`factory/UPSTREAM`", "40-character hex SHA",
        )

    def test_us1_5_hand_over_names_each_item(self):
        self.assert_names(
            "Hand over",
            "current branch", "show the user the diff", "ask before pushing",
            "remote base branch",
            "`/factory run`",
            "Approver", "Humans approve by merging",
            "concurrency 1",
            "limits recorder", "Never edit their host settings for them",
            "restart", "`factory/resume.off`",
            "factory_unattended.py", "H13",
            "`capabilities`",
        )
        for capability in range(6, 14):
            with self.subTest(capability=capability):
                self.assertIn(f"H{capability} (", self.sections["Hand over"])

    def test_us2_1_lists_the_allowlist_classes(self):
        for phrase in ("version control", "issue, PR and label commands", "every factory tool",
                       "project checks", "`cat`, `head` and `ls`",
                       "`read`, `search`, `edit`, `write`, `agent` and `message`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_us2_2_other_commands_still_prompt_and_permissions_are_never_skipped(self):
        self.assertIn("Any other command still prompts", self.text)
        self.assertIn("raw API, secrets, deleting repositories", self.text)
        self.assertIn("The factory never skips permissions", self.text)

    def test_us2_3_warns_every_session_and_not_a_sandbox(self):
        self.assertIn("the allowlist applies to every session in the repository", self.text)
        self.assertIn("It is not a sandbox", self.text)

    def test_us2_4_no_allowlist_means_unattended_runs_stop(self):
        self.assertIn("On a host without a permission allowlist (H11), unattended runs stop on "
                      "permission prompts", self.text)

    def test_fr_002_shipped_and_project_owned(self):
        for phrase in ("**Shipped files**", "replaces them on update",
                       "**Project-owned files** are never touched by an update",
                       "stay one file, which a human merges by hand",
                       "generated from the portable definitions", "nobody edits them by hand"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_fr_003_local_files_are_a_human_direct_commit_and_tests_not_protected(self):
        self.assertIn("change the factory just by existing", self.text)
        self.assertIn("Only a human creates or edits them, in a direct commit to the base branch",
                      self.text)
        self.assertIn("must not be added to `protected_paths`", self.text)

    def test_fr_004_changelog_entry(self):
        for phrase in ("### Applied steps", "- allow `<entry>`", "- gitignore `<line>`",
                       "### Manual steps", "## #PRNUM:"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_fr_005_lf_line_endings(self):
        self.assertIn("keep LF line endings on every platform", self.text)
        self.assertIn("`.gitattributes`", self.text)

    def test_fr_006_checks_script_contract(self):
        for phrase in ("`FACTORY_CHECKS` as `fast` or `full`", "When it is unset",
                       "treats it as `full`", "skips only the slowest checks",
                       '`gate_checks_mode: "auto"`', "owns the risk of its skip rule",
                       "`FACTORY_FAILED_TESTS`", "reads as empty when unset",
                       "only when every other step ran and passed",
                       "keeps that path and removes the variable",
                       "before running project code", "`test_changes.run_base_tests`",
                       "must work from a clean checkout"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_fr_007_rerun_script_contract(self):
        for phrase in ("`factory/rerun.sh`", "test names as arguments",
                       "its own `FACTORY_FAILED_TESTS` file", "still fail",
                       "exits non-zero when any does", "gate-protected",
                       "direct commit to the base branch"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_us3_new_project_comes_directly_before_check(self):
        titles = list(self.sections)
        self.assertIn(NEW_PROJECT, titles)
        self.assertEqual("Check", titles[titles.index(NEW_PROJECT) + 1])

    def test_us3_opening_paragraph_says_when_to_follow_new_project(self):
        opening = flat(self.raw.split("\n## ", 1)[0])
        self.assertIn("When the project folder is empty or its repository has no commits", opening)
        self.assertIn("first follows the New project path", opening)

    def test_us3_names_each_question_to_the_user(self):
        self.assert_names(
            NEW_PROJECT,
            "Ask the user only these questions",
            "a short description of the app",
            "the stack, or approval of a stack you propose from the description",
            "the repository name and visibility",
            "approval before the push",
            "agreement before filing the first issues",
            "stop-and-ask points of the other steps",
        )

    def test_us3_names_the_bootstrap_steps(self):
        self.assert_names(
            NEW_PROJECT,
            "forge CLI is signed in", "before you create anything",
            "`git init`", "git repository with no commits",
            "`base_branch` in `factory/config.json`", f"`git init -b {CONFIG['base_branch']}`",
            f"`git symbolic-ref HEAD refs/heads/{CONFIG['base_branch']}`",
            "create the repository on the forge with the forge CLI", "set `origin` to it",
            "the first push in Hand over creates it",
        )

    def test_us3_names_each_starter_file(self):
        self.assert_names(
            NEW_PROJECT,
            "in Adapt, never in a job", "project-owned",
            "`factory/checks.sh`", "replacing the placeholder that Copy wrote",
            "only when that step's config file exists",
            "one smoke test",
            "`AGENTS.md`", "fresh-checkout setup", "validation commands",
            "Software factory section", "dev-server command", "adapter's install notes",
            "`factory/local/intake.md`", "what the app is for and what does not belong",
            "`.gitignore`", "`.gitattributes`",
        )

    def test_us3_names_each_after_the_push_step(self):
        self.assert_names(
            NEW_PROJECT,
            f"`git ls-remote origin refs/heads/{CONFIG['base_branch']}`", "`git rev-parse HEAD`",
            "`bash factory/checks.sh`", "clean working tree",
            "`python3 -B factory/bin/factory_ledger.py queue`",
            "`python3 -B factory/bin/factory_ledger.py request`",
            "Seed the queue", "one PR and useful on its own",
            "File them only when the user agrees",
        )

    def test_us3_check_says_the_hand_over_push_creates_the_default_branch(self):
        self.assert_names("Check", "For a new project it doesn't exist yet: the Hand over push "
                                   "creates it.")

    def test_us3_skeleton_has_the_contract_lines(self):
        blocks = fenced_blocks(self.raw_sections[NEW_PROJECT])
        self.assertEqual(["sh"], [language for language, _ in blocks])
        skeleton = blocks[0][1]
        self.assertTrue(skeleton.startswith("#!/usr/bin/env bash\n"))
        for phrase in ("set -euo pipefail", "${FACTORY_CHECKS:-full}", "unset FACTORY_FAILED_TESTS"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, skeleton)

    @unittest.skipUnless(BASH, "no bash on PATH to run the checks-script skeleton")
    def test_us3_skeleton_runs_in_an_empty_folder(self):
        skeleton = fenced_blocks(self.raw_sections[NEW_PROJECT])[0][1]
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "checks.sh"
            with open(script, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(skeleton)
            project = Path(temp) / "project"
            project.mkdir()
            failed = project / "failed-tests.txt"
            env = {k: v for k, v in os.environ.items()
                   if k not in ("FACTORY_CHECKS", "FACTORY_FAILED_TESTS")}
            runs = (("unset", env),
                    ("fast", dict(env, FACTORY_CHECKS="fast", FACTORY_FAILED_TESTS=str(failed))))
            for name, run_env in runs:
                with self.subTest(run=name):
                    done = subprocess.run([BASH, str(script)], cwd=project, env=run_env,
                                          capture_output=True, text=True,
                                          stdin=subprocess.DEVNULL, timeout=60)
                    self.assertEqual(0, done.returncode, done.stderr)
                    self.assertLessEqual({p.name for p in project.iterdir()}, {failed.name})
                    if failed.exists():
                        self.assertEqual("", failed.read_text(encoding="utf-8"))

    def test_names_no_host(self):
        render = ADAPTER["render"]
        names = [ADAPTER["name"], render["host_folder"], *ADAPTER["tool_classes"]]
        for name in names:
            with self.subTest(name=name):
                self.assertIsNone(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", self.raw),
                                  f"{name} in {GUIDE.name}")


if __name__ == "__main__":
    unittest.main()
