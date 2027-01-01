"""Core tests for the builder agent definition (spec 013 US1, US2).

They read the real portable definition and assert that its instructions state
each rule of spec 013. Phrases are compared with whitespace normalized, so
rewrapping the text does not break them. The contract rules themselves are
checked by tests.test_contract, and the rendered file by the adapter's
freshness test.
"""

import sys

sys.dont_write_bytecode = True

import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_config
import factory_contract
import factory_hosts
import factory_jobs
import factory_render
import factory_runs

DEFINITION = factory_render.DEFINITIONS_DIR / "builder.md"
UPDATE_TITLE = "Update the factory from software-factory"


class BuilderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.metadata, instructions = factory_render.parse_definition(DEFINITION)
        cls.text = factory_contract.normalize(instructions)

    def assert_states(self, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(factory_contract.normalize(phrase), self.text)

    def assert_in_order(self, text, *phrases):
        position = -1
        for phrase in phrases:
            found = text.find(factory_contract.normalize(phrase), position + 1)
            self.assertGreater(found, position, f"{phrase!r} missing or out of order")
            position = found

    def template(self):
        start = self.text.index("```markdown")
        return self.text[start:self.text.index("```", start + 3)]

    def test_fr005_metadata(self):
        self.assertEqual(sorted(self.metadata),
                         ["description", "hooks", "name", "tier", "tools"])
        self.assertEqual(self.metadata["name"], "builder")
        tools = [t.strip() for t in self.metadata["tools"].split(",")]
        self.assertEqual(tools, ["read", "search", "shell", "edit", "write"])
        self.assertEqual(self.metadata["tier"], "large")
        self.assertEqual(self.metadata["hooks"], "finish")
        description = self.metadata["description"]
        self.assertTrue(description)
        self.assertNotIn(description[0], "\"'")
        self.assertNotIn(": ", description)

    def test_fr005_declares_the_finish_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = factory_config.load(
                "test_builder", None, Path(tmp) / "config.local.json",
                factory_config.HostRegistry(factory_hosts.HOSTS_DIR),
            )
        fields = factory_render.validate(DEFINITION, self.metadata, config)
        self.assertEqual(fields["hooks"], ["finish"])

    def test_required_file_and_reply(self):
        self.assert_states(
            "Your required file is `<job folder>/build.md`.",
            "Your code changes in the workspace are the only other edits allowed.",
            "Your one reply line is exactly the first line of `build.md`.",
        )
        self.assertIn("`<job folder>/" + factory_runs.REQUIRED_FILES["builder"] + "`",
                      self.text)

    def test_step_text_gives_round_and_port(self):
        self.assert_states(
            "Your step text after the job header is `Build round <N>. Port: <port>.`, "
            "plus what the round is for. Take `<N>` and `<port>` from it."
        )

    def test_resume_reads_report_and_commit_log(self):
        self.assert_states(
            "When your step text says `You are resuming:`",
            "Read `<job folder>/build.md` and the commit log, then finish the round.",
        )

    def test_us1_1_checks_branch_then_runs_setup(self):
        self.assert_in_order(
            self.text,
            "In round 1, first check that the workspace is on the branch from the job header",
            "When it prints another branch, stop and write a BLOCKED report.",
            "Then run the fresh-checkout setup that the agent guide gives.",
        )

    def test_us1_2_fast_checks_then_evidence(self):
        self.assert_in_order(
            self.text,
            "Run the main checkout's project checks in the workspace in fast mode",
            "`cd <worktree> && FACTORY_CHECKS=fast <shell> <main checkout>/factory/checks.sh`",
            "Make them pass.",
            "Then verify each acceptance criterion with evidence: the command and its result, "
            "or what the page showed.",
            "Under `## Validation`, say that you ran the checks in fast mode and left the "
            "full suite to the Gate.",
        )
        self.assert_states(
            "a full-suite failure there comes back as the next round's work"
        )

    def test_us1_3_commits(self):
        self.assert_states(
            "short one-line messages, one commit per distinct piece of work",
            "Stage only explicit paths, never all files.",
            "Leave the tree clean at the end",
        )

    def test_us1_4_and_fr004_never_publishes(self):
        self.assert_states(
            "Never push, never open a PR, never mark a PR ready and never merge.",
            "When you add a changelog entry before the PR exists, head it "
            "`## #PRNUM: <title>`; the Ledger numbers it.",
        )

    def test_us1_5_later_rounds(self):
        self.assert_states(
            "the last round's failing gate record and log",
            "`<job folder>/round-<k>/checks.md` and `<job folder>/round-<k>/checks.log`",
            "every review whose first line is `VERDICT: CHANGES` in the last round's folder",
            "the named `<job folder>/feedback-<k>.md`",
            "the last round's results and the newest feedback file, if any; find the "
            "feedback files with the file-search tool.",
            "For history, also read `<job folder>/decision.md`, every "
            "`<job folder>/decision-<k>.md` and every round folder that exists; find them "
            "with the file-search tool.",
            "Address every finding",
            "Feedback wins over reviews and the spec where they disagree.",
        )

    def test_us1_6_blocked(self):
        self.assert_states(
            "it contradicts itself",
            "it needs a decision only a human can make",
            "the environment fails",
            "it would need a protected file",
            "the report's first line is `STATUS: BLOCKED (round <N>)`",
            "Its `## Blocked` section says exactly why.",
        )

    def test_us1_7_update_issues(self):
        self.assert_states(
            f"titled exactly `{UPDATE_TITLE}`",
            "Run the updater once.",
            "Skip it when the job branch already has the updater's update commit",
            "Fast-forward the job branch onto the updater's local update branch, then "
            "delete that local branch. Never push it.",
            "Resolve every conflict: keep the project's tailoring and take upstream's changes.",
            "Never touch gate-protected or project-owned files beyond what the conflicts need.",
            "Leave the updater's applied-step changes to the permission allowlist and the "
            "ignore file exactly as it wrote them.",
            "Paste the updater's full output into the report",
            "its `applied step` and `manual step` lines included",
        )

    def test_us1_8_updates_affected_specs(self):
        self.assert_states(
            "update that spec in the same branch",
            "List each updated spec under `## Changes`",
        )

    def test_us2_1_edits_only_with_edit_and_write_tools(self):
        self.assert_states(
            "Change files only with the edit and write tools.",
            "Never change a file with a shell script, a heredoc or an in-place stream editor.",
        )

    def test_us2_2_formatters_only_on_changed_lines(self):
        self.assert_states(
            "Run only the formatters and linters the repo configures, and only on the lines "
            "you changed.",
            "Never reformat a whole file, and never run a repo-wide auto-fix.",
        )

    def test_us2_3_page_checks_on_own_port_and_session(self):
        self.assert_in_order(
            self.text,
            "Start the dev server that the agent guide documents, on the port from "
            "`Port: <port>.` in your step text.",
            "Look at the page only through the factory's browser tool, run from the main "
            "checkout as the Ledger is: "
            "`cd <worktree> && python3 -B <main checkout>/factory/bin/factory_browse.py "
            "<job id> builder <command>`.",
            "The tool names your session `<job id>-builder` and opens only `localhost` on "
            "your port. Never call a browser program yourself. The commands are:",
            "- `open <path> <width> <height>`",
            "- `wait <ms>`",
            "- `screenshot <name>`: prints the file path to read",
            "- `eval <expression>`",
            "- `click <selector>`",
            "- `focus <selector>`",
            "- `press <key>`",
            "- `close`.",
            "close your session with the tool's `close` command and stop only the server "
            "on your own port, by its PID.",
            "Never stop a process by its name",
        )
        self.assertNotIn("browser CLI", self.text)

    def test_us2_4_never_silences_a_check(self):
        self.assert_states(
            "Fix the cause of a failing check.",
            "Never make a check pass by silencing it",
            "no inline suppression (such as a lint-disable comment, a type-ignore comment "
            "or a warning pragma)",
            "no change to a linter's, analyzer's, type checker's or formatter's configuration "
            "that turns a rule off, lowers its severity or excludes files",
            "When the cause can't be fixed within the spec's scope, the report is BLOCKED and "
            "names the check and the finding under `## Blocked`.",
            "Never hand back a READY build you know will fail the Gate.",
        )

    def test_us2_5_changes_an_existing_test_only_for_two_reasons(self):
        self.assert_states(
            "Never delete, skip, loosen or special-case an existing test to make it pass.",
            "An existing test is a test present at the base.",
            "Change, remove or skip one only for one of two reasons: the spec changes the "
            "behavior the test checks, or a refactor moves what the test calls.",
            "A behavior change that the user's feedback asks for counts as one the spec "
            "makes.",
            "A new test needs no reason.",
            "A change to a helper, fixture or set-up counts only when it changes what an "
            "existing test checks, and then it counts for each such test.",
        )

    def test_fr001_report_lists_changed_tests(self):
        self.assert_in_order(
            self.template(),
            "## Changes",
            "## Changed tests",
            "One line for each existing test that was modified, removed or skipped: the "
            "test, what changed, and the spec requirement or reason (for a change that "
            "feedback asks for, the `feedback-<k>.md` file).",
            "Write None. when there are none.",
            "New tests need no line.",
            "Cover the whole branch against the base, not only the latest round.",
            "## Acceptance criteria",
        )

    def test_fr001_status_line_matches_the_ledger(self):
        self.assert_states(
            "`STATUS: READY (round <N>)` or `STATUS: BLOCKED (round <N>)`",
            "Rewrite `build.md` at the end of every round.",
            "Keep the Log's entries from earlier rounds",
        )
        line = re.search(r"`(STATUS: READY \(round <N>\))`", self.text).group(1)
        self.assertRegex(line.replace("<N>", "3"), factory_jobs.READY_LINE)

    def test_fr001_report_template_order(self):
        self.assert_in_order(
            self.template(),
            "STATUS: READY (round <N>) or STATUS: BLOCKED (round <N>)",
            "# Build: <spec title>",
            "## Summary",
            "## Changes",
            "## Acceptance criteria",
            "1. [x] <criterion>: <evidence>",
            "## Validation",
            "## Log",
            "### Round <N>",
            "Earlier rounds' entries stay.",
            "## Blocked",
            "(BLOCKED only)",
        )

    def test_fr002_simplest_change(self):
        self.assert_states(
            "Make the simplest change that fully meets the spec",
            "Match the surrounding code's idioms, formatting, naming, imports and comment "
            "density.",
        )

    def test_fr003_protected_files(self):
        self.assert_states(
            "Never modify, delete or add a protected file.",
            "`protected_paths` in the merged configuration",
            "the host permission settings",
            "There are two exceptions. The first is what an update issue's conflict "
            "resolution needs",
            "The second: a job may append to the host permission settings exactly the "
            "allowlist entries that the permission conformance rule (022) requires for each "
            "`factory/bin/factory_*.py` file the job adds, and nothing else.",
        )
        for path in ("factory/checks.sh", "factory/config.json", "factory/config.local.json",
                     "factory/local/*", "factory/metrics.sh", "factory/rerun.sh"):
            with self.subTest(path=path):
                self.assertIn(f"`{path}`", self.text)

    def test_fr006_local_additions_only_through_the_contract(self):
        self.assertEqual(self.text.count("factory/local/builder.md"), 1)

    def test_fr007_optional_paths(self):
        self.assert_in_order(
            self.text,
            "Never probe for it from the shell; when it is missing, go on without it.",
            "Check whether any file or folder that may be missing exists with the "
            "file-search tool, never from the shell. A shell command that lists a missing "
            "path fails the call, even with its error output hidden.",
        )


if __name__ == "__main__":
    unittest.main()
