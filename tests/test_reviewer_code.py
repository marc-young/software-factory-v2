"""Core tests for the code reviewer agent definition (spec 014 US1, US2).

They read the real portable definition and assert that its instructions state
each rule of spec 014 for the code lens. Phrases are compared with whitespace
normalized, so rewrapping the text does not break them. The contract rules
themselves are checked by tests.test_contract, and the rendered file by the
host adapter's render tests.
"""

import sys

sys.dont_write_bytecode = True

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_contract
import factory_render

DEFINITION = factory_render.DEFINITIONS_DIR / "reviewer-code.md"


class ReviewerCodeTest(unittest.TestCase):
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
            "Your required file is `<job folder>/round-<N>/review-code.md`.",
            "never with any file tool or shell redirect",
            "Your one reply line is exactly the line the Ledger printed: "
            "`<absolute path>: VERDICT: <verdict>`.",
            "You have no write or edit tool, and you change no file.",
            "Use the shell only to read and to save the review.",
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
            "`<job folder>/round-<k>/review-code.md` for the highest `k` below `<N>` "
            "where that file exists",
            "Check each of that review's findings to see whether it was fixed.",
        )

    def test_us1_3_saves_through_the_main_checkouts_ledger(self):
        self.assert_states(
            "cd <worktree> && python3 -B <main checkout>/factory/bin/factory_ledger.py "
            "review <job id> code <<'REVIEW'",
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

    def test_us2_1_checklist(self):
        self.assert_states(
            "correctness against the spec's requirements: edge cases, missing awaits, "
            "unhandled errors, off-by-one or wrong-path bugs",
            "simplicity: no speculative options, fallbacks, hidden defaults or swallowed errors",
            "reuse of existing helpers",
            "the repository's conventions and comment density",
            "doc updates",
            "tests for new behavior",
            "no existing test was weakened, skipped or special-cased to pass",
            "short commit messages",
            "nothing stray committed",
        )

    def test_us2_2_never_asks_for_trailers_or_attribution(self):
        self.assert_states(
            "Never ask for commit trailers or attribution to change: "
            "the builder runs on another model."
        )

    def test_us2_3_gamed_fixes(self):
        self.assert_states(
            "When the diff makes a method, its parameter list, its nesting or its branch "
            "count smaller, check that the cause went away and not just the number.",
            "Ask for CHANGES when",
            "helpers that mean nothing on their own (one caller each, passing the same "
            "long state along)",
            "conditions are merged or folded into nested conditional expressions only to "
            "cut the branch count",
            "parameters are bundled into a type named after the method instead of a "
            "domain concept",
            "behavior changes or a test is weakened in the name of a cleanup",
            "a new inline suppression, or loosened linter or analyzer configuration, appears",
            "A gamed fix is a convention break or a spec gap, not taste, so it goes under "
            "Findings.",
        )

    def test_us2_4_judges_reasons_for_unfixed_findings(self):
        self.assert_states(
            "When the build report explains why a finding was left unfixed, judge whether "
            "the reason holds, and say so in the review."
        )

    def test_us2_5_out_of_date_spec_is_a_gap(self):
        self.assert_states(
            "an out-of-date spec is a spec gap to fix (CHANGES), like a missing doc update"
        )

    def test_us2_6_save_block_runs_alone(self):
        self.assert_states(
            "Run the save block as one shell call on its own: the `cd`, the Ledger command "
            "and the heredoc, and nothing else before or after it in that call.",
            "Never test the Ledger, Python or heredocs first.",
            "The block works as written on every host the factory supports.",
            "The Ledger reads standard input until it ends, so a `review` call without "
            "the heredoc waits forever.",
        )

    def test_us2_7_reads_the_gate_record_when_found(self):
        self.assert_states(
            "The round's gate record, `<job folder>/round-<N>/checks.md`. Find it with the "
            "file-search tool and read it only when the search finds it."
        )

    def test_us2_8_failed_base_tests_are_checked_against_the_spec(self):
        self.assert_states(
            "When the gate record has a `## Base tests` section that shows a non-zero exit, "
            "find each old test that failed (from the named tests, the output tail or "
            "`round-<N>/base-tests.log`) and check it against the spec.",
            "A failure that a behavior change in the spec explains is expected; a behavior "
            "change that the user's feedback asks for counts, as above.",
            "Any other failure is a finding under `## Findings` that names the test and its "
            "file, and the verdict is CHANGES.",
            "A missing section, or a `Not run:` line, is not a finding.",
        )

    def test_us2_7_changed_tests_need_a_reason(self):
        self.assert_states(
            "An existing test is a test present at the base.",
            "needs one of two reasons, and no other: the spec changes the behavior the test "
            "checks, or a refactor moves what the test calls.",
            "A behavior change that the user's feedback asks for counts as one the spec "
            "makes.",
            "A new test needs no reason.",
            "A change to a helper, fixture or set-up counts only when it changes what an "
            "existing test checks, and then it counts for each such test.",
            "Compare the build report's `## Changed tests` with the diff and the gate "
            "record's `## Test changes`.",
            "A missing line, or a reason that the spec doesn't support, is a finding under "
            "`## Findings` that names the test and its file, and the verdict is CHANGES.",
            "When the record or its `## Test changes` section is absent, or the section says "
            "`Not configured.`, use the diff alone. The absence is not a finding.",
            "A `modified:` entry in `## Test changes` for a file where no existing test was "
            "changed, removed or skipped needs no line.",
            "When a line gives a feedback file as its reason, read that file in the job "
            "folder.",
        )

    def test_fr001_review_format(self):
        self.assert_states(
            "The first line is exactly `VERDICT: PASS` or `VERDICT: CHANGES`.",
            "The code lens writes no `LOOKED AT` line.",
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

    def test_fr002_changes_only_for_blocking_problems(self):
        self.assert_states(
            "Use CHANGES only for blocking problems in this change's scope: bugs, spec gaps, "
            "weakened tests and clear convention breaks.",
            "Taste goes under Notes and does not block.",
        )

    def test_fr003_no_write_or_edit_tools(self):
        tools = [t.strip() for t in self.metadata["tools"].split(",")]
        self.assertEqual(tools, ["read", "search", "shell"])
        self.assertNotIn("write", tools)
        self.assertNotIn("edit", tools)

    def test_fr004_local_additions_hold_code_conventions(self):
        self.assertIn("factory/local/reviewer-code.md", self.text)
        self.assert_states(
            "The project's local additions for this reviewer hold its code conventions.",
            "Check the change against them",
        )

    def test_fr005_never_mentions_evals(self):
        text = DEFINITION.read_text(encoding="utf-8").lower()
        self.assertNotIn("eval", text)

    def test_fr006_metadata_and_fallback_tier(self):
        self.assertEqual(self.metadata["name"], "reviewer-code")
        self.assertEqual(self.metadata["tier"], "medium")
        self.assertNotIn("hooks", self.metadata)
        description = self.metadata["description"]
        self.assertTrue(description)
        self.assertNotIn(description[0], "\"'")
        self.assertNotIn(": ", description)


if __name__ == "__main__":
    unittest.main()
