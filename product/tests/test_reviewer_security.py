"""Core tests for the security reviewer agent definition (spec 014 US1, US3).

They read the real portable definition and assert that its instructions state
each rule of spec 014 for the security lens. Phrases are compared with
whitespace normalized, so rewrapping the text does not break them. The contract
rules themselves are checked by tests.test_contract, and the rendered file by
the host adapter's render tests.
"""

import sys

sys.dont_write_bytecode = True

import unittest
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_contract
import factory_render

DEFINITION = factory_render.DEFINITIONS_DIR / "reviewer-security.md"


class ReviewerSecurityTest(unittest.TestCase):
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

    def test_step_required_file_and_reply(self):
        self.assert_states(
            "Your step text after the job header is `Review round <N>.`",
            "Your required file is `<job folder>/round-<N>/review-security.md`.",
            "never with any file tool or shell redirect",
            "Your one reply line is exactly the line the Ledger printed: "
            "`<absolute path>: VERDICT: <verdict>`.",
            "You have no write or edit tool, and you change no file.",
            "Use the shell only to read and to save the review.",
        )

    def test_us1_1_reads_spec_build_report_log_diff_and_files(self):
        self.assert_in_order(
            self.text,
            "Read the project's agent guide first",
            "`<job folder>/spec.md`",
            "`<job folder>/build.md`",
            "commit log and the diff from the merge base with `origin/<base>`",
            "changed files in full wherever the diff isn't enough",
        )

    def test_us1_2_later_rounds_check_each_earlier_finding(self):
        self.assert_states(
            "From round 2 on",
            "your own review from the last earlier round that had reviews: "
            "`<job folder>/round-<k>/review-security.md` for the highest `k` below `<N>` "
            "where that file exists",
            "Check each of that review's findings to see whether it was fixed.",
            "When the build report explains why a finding was left unfixed, judge whether "
            "the reason holds, and say so in the review.",
        )

    def test_us1_3_saves_through_the_main_checkouts_ledger(self):
        self.assert_states(
            "cd <worktree> && python3 -B <main checkout>/factory/bin/factory_ledger.py "
            "review <job id> security <<'REVIEW'",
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

    def test_us3_1_checklist(self):
        self.assert_states(
            "access control on every new or changed endpoint, handler, query and storage rule",
            "input validation and escaping into SQL, shells, paths and templates",
            "XSS through raw HTML, markdown, the DOM, URLs and meta tags",
            "data exposure in responses, logs and errors",
            "payments and identity (webhook signatures, privilege grants)",
            "abuse (rate limits on public endpoints)",
            "secrets in commits",
            "new dependencies",
        )

    def test_us3_2_pre_existing_issues_go_under_notes(self):
        self.assert_states(
            "A pre-existing issue that the change didn't make worse goes under Notes and "
            "does not block."
        )

    def test_fr001_review_format(self):
        self.assert_states(
            "The first line is exactly `VERDICT: PASS` or `VERDICT: CHANGES`.",
            "The security lens writes no `LOOKED AT` line.",
        )
        start = self.text.index("```markdown")
        template = self.text[start:self.text.index("```", start + 3)]
        self.assert_in_order(
            template,
            "VERDICT: <PASS or CHANGES>",
            "## Summary",
            "3 to 5 bullets",
            "## Findings",
            "1. <path:line> <problem and the fix wanted>",
            "None.",
            "## Notes",
            "optional",
        )

    def test_fr002_changes_only_for_real_security_problems(self):
        self.assert_states(
            "Use CHANGES only for real security problems in this change.",
            "Taste goes under Notes and does not block.",
        )

    def test_fr003_no_write_or_edit_tools(self):
        tools = [t.strip() for t in self.metadata["tools"].split(",")]
        self.assertEqual(tools, ["read", "search", "shell"])
        self.assertNotIn("write", tools)
        self.assertNotIn("edit", tools)

    def test_fr004_local_additions_hold_security_hot_spots(self):
        self.assertIn("factory/local/reviewer-security.md", self.text)
        self.assert_states(
            "The project's local additions for this reviewer hold its security hot spots.",
            "Check the change against them",
        )

    def test_fr005_never_mentions_evals(self):
        text = DEFINITION.read_text(encoding="utf-8").lower()
        self.assertNotIn("eval", text)

    def test_fr006_metadata_and_fallback_tier(self):
        self.assertEqual(self.metadata["name"], "reviewer-security")
        self.assertEqual(self.metadata["tier"], "large")
        self.assertNotIn("hooks", self.metadata)
        self.assertNotIn("routing", self.text.lower())
        description = self.metadata["description"]
        self.assertTrue(description)
        self.assertNotIn(description[0], "\"'")
        self.assertNotIn(": ", description)


if __name__ == "__main__":
    unittest.main()
