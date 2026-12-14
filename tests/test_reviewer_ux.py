"""Core tests for the UX reviewer agent definition (spec 014 US1, US4).

They read the real portable definition and assert that its instructions state
each rule of spec 014 for the ux lens. Phrases are compared with whitespace
normalized, so rewrapping the text does not break them. LensTests holds the
checks the ux and ui lenses share; tests.test_reviewer_ui imports it. The
contract rules themselves are checked by tests.test_contract, and the rendered
files by the host adapter's render tests.
"""

import sys

sys.dont_write_bytecode = True

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_contract
import factory_render

CONFIG = ROOT / "factory" / "config.json"
# The browser tool's eval command, the one allowed use of the word (spec 014 FR-005).
BROWSER_EVAL = "`eval <expression>`"


class LensTests:
    """Checks shared by the page lenses. Subclasses set LENS and TIER."""

    LENS = None
    TIER = None

    @classmethod
    def setUpClass(cls):
        cls.definition = factory_render.DEFINITIONS_DIR / f"reviewer-{cls.LENS}.md"
        cls.metadata, instructions = factory_render.parse_definition(cls.definition)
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

    def test_step_required_file_and_reply(self):
        self.assert_states(
            "Your step text after the job header is `Review round <N>. Port: <port>.` "
            "Take `<N>` and `<port>` from it.",
            f"Your required file is `<job folder>/round-<N>/review-{self.LENS}.md`.",
            "never with any file tool or shell redirect",
            "Your one reply line is exactly the line the Ledger printed: "
            "`<absolute path>: VERDICT: <verdict>`.",
            "You have no write or edit tool, and you change no file.",
        )

    def test_us1_1_reads_spec_build_report_log_diff_and_files(self):
        self.assert_in_order(
            self.text,
            "`<job folder>/spec.md`",
            "`<job folder>/build.md`",
            "commit log and the diff from the merge base with `origin/<base>`",
            "changed files in full wherever the diff isn't enough",
        )

    def test_us1_2_later_rounds_check_each_earlier_finding(self):
        self.assert_states(
            "From round 2 on",
            "your own review from the last earlier round that had reviews: "
            f"`<job folder>/round-<k>/review-{self.LENS}.md` for the highest `k` below `<N>` "
            "where that file exists",
            "Check each of that review's findings to see whether it was fixed.",
        )

    def test_us1_3_saves_through_the_main_checkouts_ledger(self):
        self.assert_states(
            "cd <worktree> && python3 -B <main checkout>/factory/bin/factory_ledger.py "
            f"review <job id> {self.LENS} <<'REVIEW'",
            "Pass the review text as data on standard input, never as a command-line argument",
            "Never use the workspace's copy of the Ledger: the workspace is the branch "
            "under review.",
            "Reply with exactly the line the Ledger printed.",
        )

    def test_us1_4_refusals(self):
        self.assert_states(
            "When the Ledger refuses because of the verdict line, fix the review and save again.",
            "On any other refusal, reply with the Ledger's error line as your one reply line, "
            "and never write the review file another way.",
        )

    def test_us1_5_delimiter(self):
        self.assert_states(
            "When a line of the review equals `REVIEW`, pick another delimiter that no line "
            "of the review equals, so the review reaches the Ledger unchanged."
        )

    def test_us1_6_read_only_commands_and_no_test_suite(self):
        self.assert_states(
            "Never use a mode that rewrites files",
            "a formatter's or linter's fix or write mode",
            "a snapshot update",
            "a version-control command that changes the tree or history",
            "Never re-run the test suite: the gate already passed it.",
        )

    def test_us4_1_starts_the_server_and_looks_in_its_own_session(self):
        self.assert_in_order(
            self.text,
            "Start the dev server that the agent guide documents, on the port from "
            "`Port: <port>.` in your step text.",
            "Start every server as a background task the host tracks, holding only the "
            "server command",
            "Never use `&`, `nohup`, subshells or chained commands for it.",
            "In a separate call, check that the port answers.",
            "Look at the page only through the factory's browser tool, run from the main "
            "checkout as the Ledger is: "
            "`cd <worktree> && python3 -B <main checkout>/factory/bin/factory_browse.py "
            f"<job id> {self.LENS} <command>`.",
            f"The tool names your session `<job id>-reviewer-{self.LENS}` and opens only "
            "`localhost` on your port. Never call a browser program yourself.",
        )

    def test_us4_1_lists_the_browser_tool_commands_and_no_browser_cli(self):
        start = self.text.index(factory_contract.normalize("The commands are:"))
        self.assert_in_order(
            self.text[start:],
            "- `open <path> <width> <height>`",
            "- `wait <ms>`",
            "- `screenshot <name>`: prints the file path to read",
            "- `eval <expression>`",
            "- `click <selector>`",
            "- `focus <selector>`",
            "- `press <key>`",
            "- `close`.",
        )
        self.assertNotIn("browser CLI", self.definition.read_text(encoding="utf-8"))

    def test_us4_1_stops_only_its_own_server_and_keeps_fixtures_apart(self):
        self.assert_states(
            "Use only that port.",
            "close your session with the tool's `close` command and stop only the server "
            "on your own port, by its PID.",
            "Never stop a process by its name",
            "Put any fixture data you make in your own temp folder, never in the main "
            "checkout or the workspace.",
        )

    def test_us4_2_fallbacks_when_no_dev_server_is_documented(self):
        self.assert_in_order(
            self.text,
            "When no dev server is documented",
            "the project's other documented way to view the change",
            "a static file server for the changed HTML",
        )
        self.assert_states(
            "on your port and started the same way",
            "A missing dev server is never by itself a reason to skip looking.",
        )

    def test_us4_3_could_not_look_means_changes(self):
        self.assert_states(
            "When the change shows up on a page and you could not look at it, write "
            "`LOOKED AT: nothing (<reason>)`.",
            "The verdict must then be CHANGES, with a finding that says what the builder "
            "or project must provide so a reviewer can look.",
        )

    def test_us4_3_a_browser_tool_failure_means_could_not_look(self):
        self.assert_in_order(
            self.text,
            "When the change shows up on a page and you could not look at it, write "
            "`LOOKED AT: nothing (<reason>)`. The verdict must then be CHANGES",
            "A failure line from the browser tool counts as not being able to look",
        )

    def test_us4_4_no_page_change_may_pass(self):
        self.assert_states(
            "When the change has no user-facing part, you may PASS with "
            "`LOOKED AT: nothing (no page change)`."
        )

    def test_us4_7_never_signs_in_or_submits_forms(self):
        self.assert_states(
            "Never sign in and never submit forms, because the dev server may talk to "
            "real services."
        )

    def test_fr001_review_format(self):
        self.assert_states(
            "The first line is exactly `VERDICT: PASS` or `VERDICT: CHANGES`.",
            "The `LOOKED AT` line comes right after it:",
            "`LOOKED AT: <pages, states and widths checked>` or "
            "`LOOKED AT: nothing (<reason>)`",
        )
        start = self.text.index("```markdown")
        template = self.text[start:self.text.index("```", start + 3)]
        self.assert_in_order(
            template,
            "VERDICT: <PASS or CHANGES>",
            "LOOKED AT:",
            "## Summary",
            "3 to 5 bullets",
            "## Findings",
            "1. <path:line or page> <problem and the fix wanted>",
            "None.",
            "## Notes",
            "optional",
        )

    def test_fr002_taste_goes_under_notes(self):
        self.assert_states("Taste goes under Notes and does not block.")

    def test_fr003_no_write_or_edit_tools(self):
        tools = [t.strip() for t in self.metadata["tools"].split(",")]
        self.assertEqual(tools, ["read", "search", "shell"])
        self.assertNotIn("write", tools)
        self.assertNotIn("edit", tools)

    def test_fr004_local_additions(self):
        self.assertIn(f"factory/local/reviewer-{self.LENS}.md", self.text)
        self.assert_states("Check the change against them")

    def test_fr005_never_mentions_evals(self):
        # The browser tool's command form is no mention of the eval harness (ADR 0175).
        text = self.definition.read_text(encoding="utf-8")
        self.assertEqual(text.count(BROWSER_EVAL), 1)
        self.assertNotIn("eval", text.replace(BROWSER_EVAL, "").lower())

    def test_fr006_metadata_and_fallback_tier(self):
        self.assertEqual(self.metadata["name"], f"reviewer-{self.LENS}")
        self.assertEqual(self.metadata["tier"], self.TIER)
        routed = json.loads(CONFIG.read_text(encoding="utf-8"))["surface_reviewers"]["ui"]
        self.assertEqual(self.metadata["tier"], routed[self.LENS])
        self.assertNotIn("hooks", self.metadata)
        description = self.metadata["description"]
        self.assertTrue(description)
        self.assertNotIn(description[0], "\"'")
        self.assertNotIn(": ", description)
        self.assertNotIn("routing", self.text.lower())


class ReviewerUxTest(LensTests, unittest.TestCase):
    LENS = "ux"
    TIER = "medium"

    def test_us4_5_ux_checks(self):
        self.assert_states(
            "the flow keeps the spec's promise, with no dead ends",
            "loading, empty and error states",
            "each kind of user affected (signed out, signed in, roles)",
            "short, plain, consistent copy",
            "accessibility: real buttons and links, labels, focus order, keyboard, alt text",
            "phone width",
        )

    def test_fr002_changes_only_for_problems_a_visitor_would_hit(self):
        self.assert_states(
            "Use CHANGES only for problems a visitor would actually hit in this change's scope."
        )

    def test_fr004_local_additions_hold_the_kinds_of_users(self):
        self.assert_states(
            "The project's local additions for this reviewer hold the kinds of users."
        )


if __name__ == "__main__":
    unittest.main()
