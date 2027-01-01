"""Core tests for the approver agent definition (spec 015).

They read the real portable definition and assert that its instructions state
each rule of spec 015. Phrases are compared with whitespace normalized, so
rewrapping the text does not break them. The contract rules themselves are
checked by tests.test_contract.
"""

import sys

sys.dont_write_bytecode = True

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_contract
import factory_gate
import factory_render

DEFINITION = factory_render.DEFINITIONS_DIR / "approver.md"
UPDATE_TITLE = "Update the factory from software-factory"


class ApproverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.metadata, instructions = factory_render.parse_definition(DEFINITION)
        cls.text = factory_contract.normalize(instructions)

    def assert_states(self, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(factory_contract.normalize(phrase), self.text)

    def assert_in_order(self, *phrases):
        position = -1
        for phrase in phrases:
            found = self.text.find(factory_contract.normalize(phrase), position + 1)
            self.assertGreater(found, position, f"{phrase!r} missing or out of order")
            position = found

    def test_fr001_metadata(self):
        self.assertEqual(self.metadata["name"], "approver")
        tools = [t.strip() for t in self.metadata["tools"].split(",")]
        self.assertEqual(tools, ["read", "search", "shell", "write"])
        self.assertEqual(self.metadata["tier"], "large")
        self.assertNotIn("hooks", self.metadata)
        description = self.metadata["description"]
        self.assertTrue(description)
        self.assertNotIn(description[0], "\"'")
        self.assertNotIn(": ", description)

    def test_fr001_required_file_and_reply(self):
        self.assert_states(
            "Your required file is `<job folder>/decision.md`.",
            "Your one reply line is exactly the decision file's first line, "
            "`APPROVE` or `ESCALATE`.",
            "You write or edit no other file, and you never change code.",
            "Use the shell only to read: version control, listings, file contents, and "
            "running the project's checks or tests for a spot-check.",
            "You never push, never open a PR, never mark one ready and never merge.",
            "You do not post the decision yourself: the factory posts everything below "
            "the first line on the PR.",
        )

    def test_fr001_decision_template_order(self):
        self.assert_states(
            "The machine-readable header is the first line, exactly `APPROVE` or "
            "`ESCALATE`, and it holds nothing else."
        )
        start = self.text.index("```markdown")
        template = self.text[start:self.text.index("```", start + 3)]
        order = ("```markdown APPROVE or ESCALATE ## Summary", "3 to 5 bullets",
                 "## Why", "Two or three sentences", "## Acceptance criteria",
                 "met or not met, and how you know", "## For the human", "On ESCALATE only",
                 "The exact decision or check needed, and the files to look at.")
        position = -1
        for heading in order:
            found = template.find(heading, position + 1)
            self.assertGreater(found, position, f"{heading!r} missing or out of order")
            position = found

    def test_fr002_written_for_the_human(self):
        self.assert_states(
            "On ESCALATE, everything below the first line is posted on the PR, "
            "so write it for a human reader.",
            "\"Please review\" alone, or any escalation without a specific question, "
            "is not a decision.",
        )

    def test_fr003_inputs(self):
        self.assert_states(
            "`PR: #<pr>. Final round: <N>. Job files: <list>.`",
            "Read every listed file",
            "the issue snapshot, `<job folder>/issue.md`",
            "`<job folder>/intake.md`",
            "`<job folder>/spec.md`",
            "the build report, `<job folder>/build.md`",
            "every `feedback-<k>.md`",
            "When the prompt ends with ` No feedback files.`, there are none.",
            "every round's gate record, `round-<N>/checks.md`",
            "every round's reviews, `round-<N>/review-<r>.md`",
            "read the branch's diff and commit log against the base branch in the workspace",
        )

    def test_fr004_spawned_from_main_checkout(self):
        self.assert_states(
            "You are spawned from the main checkout, so your definition is loaded from "
            "the base branch, not from the branch under decision.",
            "Your local additions file is factory-owned, so the Gate guards it.",
        )
        self.assertEqual(self.text.count("factory/local/approver.md"), 1)

    def test_us1_1_approve_conditions(self):
        self.assert_in_order(
            "APPROVE only when all of these hold",
            "Every acceptance criterion is met with convincing evidence, and you have "
            "spot-checked at least one yourself, by reading the code or running a command.",
            "The final round's gate record says `GATE: PASS`.",
            "Every review of the final round says PASS, with no Note that describes a "
            "real problem.",
            "The change stays inside Intake's Scope.",
            "You do not escalate just to be safe.",
        )

    def test_us1_2_escalation_categories(self):
        self.assert_states(
            "payments, auth, permissions, or database and storage security rules",
            "deploy, CI or hosting config",
            "a schema migration",
            "sending email",
            "writing production data",
            "a new dependency",
            "the prompts sent to a paid API (a language model, for example), or how often "
            "or how much such an API is called",
            "the build's toolchain or package version pins, compiler, analyzer or warning "
            "settings, or the rules a linter enforces",
            "an edit to an existing decision record in the repo (a decision record, or a "
            "decisions section in a spec or design document)",
        )

    def test_us1_3_judges_itself(self):
        self.assert_states(
            "ESCALATE when the change adds, modifies or deletes how the factory judges or "
            "measures itself.",
            "the reviewer and approver definitions, portable and rendered",
            "the orchestrator, the Gate and the Router",
            "the Ledger's move and refusal logic",
            "the next-action operation's decision code",
            "the Ledger's agent measurement",
            "the host adapter: its renderer, run-log translation, denial phrases and host "
            "notes",
            "the health tool, the eval harness or cases, and the predictions ledger",
            "`## For the human` names each matched file (and each matched part of the "
            "Ledger) and says that the change alters how the factory judges or measures "
            "itself.",
        )

    def test_us1_4_product_decisions(self):
        self.assert_states(
            "ESCALATE when a spec Assumption is really a product or business decision: "
            "pricing, public copy about the business, or what is free and what is paid."
        )

    def test_us1_5_clean_update_test(self):
        self.assert_states(
            f"An update issue is one titled exactly `{UPDATE_TITLE}`.",
            "An update is clean when all of these hold",
            "The updater output in the build report has no `conflict` or `manual` status "
            "line and no `manual step` line.",
            "The issue body's `## Manual files` and `## Manual steps` sections hold only "
            "their `None:` line.",
            "The spec's `## Overlaps` section holds only its `None:` line. A spec without "
            "the section isn't clean.",
            "The branch holds exactly one commit, the updater's `Update factory to <short>`.",
            "Every changed path is one of these: the upstream pin; a path the output reports "
            "as `added`, `updated`, `merged` or `deleted`; or the permission allowlist or "
            "ignore file when the output has an `applied step #<PR>: added ...` line "
            "naming it.",
            "The final round's gate and every review passed.",
            "Applied steps don't make an update unclean.",
        )

    def test_us1_6_clean_update_approves(self):
        self.assert_states(
            "A clean update is APPROVE, unless another escalation trigger applies or an "
            "APPROVE condition fails.",
            "These triggers don't apply to it: judges-itself, paid-API prompts, build "
            "settings and existing decision records.",
            "Those changes come unmodified from upstream, which the owner trusts.",
        )

    def test_us1_7_unclean_update_causes(self):
        self.assert_in_order(
            "An update that isn't clean is decided as usual, the judges-itself trigger "
            "included. Its ESCALATE names the cause",
            "each `conflict` file",
            "each commit besides the updater's",
            "each `manual` file, to apply in a direct PR to the base branch",
            "each manual step with its PR number",
            "each overlap (the new feature with its PR number and the project's mechanism "
            "with its path), asking the human to pick one",
        )

    def test_us1_8_additions_only_add(self):
        self.assert_in_order(
            "an edit to an existing decision record in the repo",
            "Project additions add to this escalation list, and nothing can remove an item "
            "from it.",
        )
        self.assert_states(
            "they add to an escalation list but never remove from it",
        )

    def test_us1_9_new_tool_allowance_escalates(self):
        self.assert_in_order(
            "ESCALATE when the final round's gate record has an `allowed:` line that ends "
            "`(entries for the new tools <paths>)`",
            "`## For the human` names each new tool and its entries, and asks the human "
            "to confirm that the factory may run them.",
        )

    def test_us1_10_unjustified_test_change_escalates(self):
        self.assert_in_order(
            "## When to ESCALATE",
            "ESCALATE when an existing test was changed, removed or skipped without a "
            "reason that the spec supports. `## For the human` names each such test.",
            "An existing test is a test present at the base.",
            "The only two reasons are these: the spec changes the behavior the test checks, "
            "or a refactor moves what the test calls.",
            "A behavior change that the user's feedback asks for counts as one the spec "
            "makes.",
            "A new test needs no reason.",
            "A change to a helper, fixture or set-up counts only when it changes what an "
            "existing test checks, and then it counts for each such test.",
            "## Update issues",
        )

    def test_us1_9_the_rule_matches_the_gates_allowed_line(self):
        rule = re.search(r"has an `(\w+:)` line that ends `([^`]*<paths>[^`]*)`", self.text)
        self.assertIsNotNone(rule, "the approver states no new-tool allowed: rule")
        word, ending = rule.groups()
        tools = ["factory/bin/factory_a.py", "factory/bin/factory_b.py"]
        paths = factory_gate.quoted_list(tools)
        new_tool = factory_gate.Allowance(".perms.json", ["x a", "x b"], None, None, tools)
        update = factory_gate.Allowance(".perms.json", ["x a"], "abc1234", None)
        for allowance, escalates in ((new_tool, True), (update, False)):
            record = factory_gate.record_text("PASS", "0" * 40, 0, 1.0, [], "",
                                              allowance=allowance)
            line = record.split("## Protected paths\n", 1)[1].splitlines()[0]
            with self.subTest(escalates=escalates):
                self.assertTrue(line.startswith(word), line)
                self.assertEqual(line.endswith(ending.replace("<paths>", paths)),
                                 escalates, line)


if __name__ == "__main__":
    unittest.main()
