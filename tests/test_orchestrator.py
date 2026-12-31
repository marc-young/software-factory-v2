"""Core tests for the orchestrator definition (spec 016 US1, US2 and US3).

They read the real portable definition and assert that its instructions state
each rule of spec 016 that the orchestrator carries out. Phrases are compared
with whitespace normalized, so rewrapping the text does not break them. The
orchestrator is exempt from the agent contract (tests.test_contract).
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
import factory_render

DEFINITION = factory_render.DEFINITIONS_DIR / "factory.md"
LEDGER = "python3 -B factory/bin/factory_ledger.py"
DIAGNOSIS = "python3 -B factory/bin/factory_diagnosis.py"
PREPARE = "python3 -B evals/bin/eval_prepare.py"
UNAVAILABLE = "print one line saying the {} is unavailable, and go on"


def rendered_orchestrator():
    """The committed rendered orchestrator: the host folder, the entry point."""
    with tempfile.TemporaryDirectory() as tmp:
        config = factory_config.load(
            "test_orchestrator", None, Path(tmp) / "config.local.json",
            factory_config.HostRegistry(factory_hosts.HOSTS_DIR),
        )
    render = factory_hosts.load_adapter(config["host"]).declarations["render"]
    path = (ROOT / render["host_folder"]
            / render["entry_point_path"].format(name=factory_render.ORCHESTRATOR))
    return path.read_text(encoding="utf-8")


class OrchestratorTest(unittest.TestCase):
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

    def test_us1_1_update_check_once_at_run_start(self):
        self.assert_states(
            "Run the update check (021) once, unless the update off-switch file "
            "`factory/update.off` exists",
            "Relay its result in one line.",
            "When the check fails, report the failure in one line, and the run goes on.",
            "Neither `/factory run <n>` nor a later queue refresh runs the update check.",
            "A refresh never runs the update check.",
        )
        self.assertEqual(self.text.count("python3 -B factory/bin/factory_update.py --check"), 1)

    def test_us1_2_starts_resume_and_new_rows_only(self):
        self.assert_states(
            f"`{LEDGER} queue`",
            "Start every `resume` and `new` row, and nothing else: never start a `hold`, "
            "`wait` or `skip` row.",
            "You never judge an issue yourself: every new issue goes to Intake.",
            f"For a `new` row, first create the job: `{LEDGER} create <issue>`.",
            "Start each job, new or resumed, with the next-action start call: "
            f"`{LEDGER} next <job>`, with no name.",
        )

    def test_us1_3_refresh_after_a_job_finishes(self):
        self.assert_states(
            "When a job finishes for this run (`DONE` or `STOP`), read the queue again.",
            "Start the `resume` and `new` rows you aren't already running",
        )

    def test_us1_4_end_of_run_report(self):
        self.assert_in_order(
            "When nothing is queued or running, print, in this order:",
            f"The summary for the jobs this run touched: `{LEDGER} summary <job> ...`.",
            "The health report (019): `python3 -B factory/bin/factory_health.py`. "
            "Relay its output.",
            "The rules report (020), only when a local rule marker",
            "What waits on a human, taken from the queue's `wait` rows: PRs to review "
            "(merge to approve, or give feedback), and questions waiting on authors.",
        )
        self.assert_states(
            "only when a local rule marker (`<!-- factory-rule: <id> -->`) exists in "
            f"`factory/local/*.md`: `{DIAGNOSIS} rules`. Relay its output. When it fails, "
            "report the failure in one line, and the run goes on.",
            "When health printed a `PATTERN` line, offer `/factory diagnose` in one line.",
            "Never run it unasked.",
        )
        self.assertNotIn("rules report is unavailable", self.text)
        self.assertNotIn("rules-report tool", self.text)
        end = self.section("## End of run")
        self.assertNotIn("factory_diagnosis.py apply", end)
        self.assertNotIn("factory_diagnosis.py propose-upstream", end)

    def test_us1_5_headless_run(self):
        self.assert_states(
            "A headless run started by the unattended runner (026) behaves the same, "
            "and ends when nothing is queued or running."
        )

    def test_run_n_starts_one_issue_without_update_check(self):
        self.assert_states(
            "`/factory run <n>`: start only issue `<n>`, now.",
            f"When the issue has no job yet, create it with `{LEDGER} create <n>`.",
            f"Then make the next-action start call, `{LEDGER} next <job>`",
            "There is no update check.",
        )

    RUN_START = (f"**Run start.** Run `{LEDGER} run-start` as one shell call on its own, with "
                 "nothing before or after it, and keep the run id from its `RUN <id>` line in this "
                 "conversation. When it fails, report the failure in one line, and the run goes on "
                 "without a summary.")
    RUN_END = (f"The run summary: `{LEDGER} run-end <id>`, with the run id from `run-start`. "
               "Relay its line. When it fails, or the run id was lost, report that in one line.")

    def test_008_us5_run_starts_with_run_start(self):
        run = self.section("## `/factory run`")
        self.assertTrue(run.startswith(factory_contract.normalize(f"## `/factory run` 1. {self.RUN_START}")),
                        run[:200])
        self.assertLess(run.index("run-start"), run.index("**Resume booking.**"))
        self.assertLess(run.index("**Resume booking.**"), run.index("**Update check.**"))

    def test_008_us5_end_of_run_ends_with_run_end(self):
        end = self.section("## End of run")
        self.assertIn(factory_contract.normalize(f"5. {self.RUN_END}"), end)
        self.assertLess(end.index("What waits on a human"), end.index("run-end <id>"))
        self.assertNotIn("6. ", end)

    def test_008_us5_run_n_brackets_with_run_start_and_run_end(self):
        run_n = self.section("## `/factory run <n>`")
        self.assert_in_order(
            f"Start only issue `<n>`. First run `{LEDGER} run-start` and keep the run id, as "
            "in step 1 of `/factory run`.",
            f"When the issue has no job yet, create it with `{LEDGER} create <n>`.",
            "When that job finishes for this run, print its summary and the end-of-run report, "
            f"then run `{LEDGER} run-end <id>` with that run id and relay its line, as in step 5 "
            "of the end of run.",
        )
        self.assertLess(run_n.index("run-start"), run_n.index(" create <n>"))
        self.assertLess(run_n.index("end-of-run report"), run_n.index("run-end <id>"))

    def test_008_us5_rendered_skill_has_the_run_summary_steps(self):
        rendered = factory_contract.normalize(rendered_orchestrator())
        for heading in ("## `/factory run`", "## End of run", "## `/factory run <n>`"):
            with self.subTest(section=heading):
                self.assertIn(self.section(heading), rendered)
        self.assertIn(factory_contract.normalize(self.RUN_START), rendered)
        self.assertIn(factory_contract.normalize(self.RUN_END), rendered)

    REQUEST = "python3 -B factory/bin/factory_update.py --request"

    def test_update_is_a_command(self):
        commands = self.section("## Commands")
        self.assertIn(factory_contract.normalize(
            "`/factory update`: check upstream for a newer factory and run the update issue; "
            "see `/factory update`."), commands)
        self.assertLess(commands.index("`/factory update`"), commands.index("Any other words"))

    def test_update_runs_only_the_returned_issue(self):
        update = self.section("## `/factory update`")
        position = -1
        for phrase in (
            f"Run `{self.REQUEST}`, and relay its result in one line.",
            "Its last line is `UPDATE <n>` or `UPDATE none <reason>`.",
            "Act on that last line alone; never compare commits, search issues or parse "
            "other output.",
            "On `UPDATE none <reason>` or a failure, stop.",
            "On `UPDATE <n>`, do `/factory run <n>` with that number unchanged (run start, "
            "job creation, next actions, end-of-run report, run end), and start no other "
            "queued issue.",
            "Only a person's `/factory update` runs this mode: `/factory run`, a queue "
            "refresh, a resume booking and the unattended runner never do.",
        ):
            with self.subTest(phrase=phrase):
                found = update.find(factory_contract.normalize(phrase), position + 1)
                self.assertGreater(found, position, f"{phrase!r} missing or out of order")
                position = found
        self.assertEqual(self.text.count(self.REQUEST), 1)
        self.assertIn(update, factory_contract.normalize(rendered_orchestrator()))

    def test_run_does_not_use_request(self):
        for heading in ("## `/factory run`", "## Refresh", "## `/factory run <n>`"):
            with self.subTest(section=heading):
                self.assertNotIn("--request", self.section(heading))

    def test_eval_is_a_command(self):
        commands = self.section("## Commands")
        self.assertIn(factory_contract.normalize(
            "`/factory eval reviewers [<reviewer>]`: run the reviewers on the eval cases "
            "(023); see `/factory eval reviewers`."), commands)
        self.assertLess(commands.index("`/factory eval reviewers"),
                        commands.index("Any other words"))
        self.assertNotIn("not available yet", self.text)
        self.assertNotIn("only `/factory run` and `/factory run <n>` are available", self.text)
        self.assertNotIn("`/factory diagnose`: say in one line", self.text)

    def test_023_us2_4_eval_reviewers(self):
        evals = self.section("## `/factory eval reviewers`")
        phrases = (
            "When `evals/bin/eval_prepare.py` doesn't exist in the main checkout, say in one "
            "line that the eval tools are not installed, and stop.",
            f"Run `{PREPARE} --list`.",
            f"Then, for each case in that order, run `{PREPARE} <case> [<reviewer>]`, passing "
            "the user's `<reviewer>` when one was given.",
            "Relay each `skip:` line and each failure line in one line, and go on with the "
            "next case.",
            "After every case is prepared, spawn every printed reviewer in one message, in the "
            "background: an agent of type `reviewer-<r>` with model `<model>`, named uniquely "
            "per case and reviewer.",
            "Its prompt is the case's printed header line plus ` Review round 1.`, and for ux "
            "and ui also ` Port: <p>.` with the printed port.",
            "Then end the turn.",
            "Wait for all of them.",
            "When a reviewer returns, check only whether `<job folder>/round-1/review-<r>.md` "
            "exists",
            "When it doesn't, report in one line that the reviewer saved nothing.",
            "Never resume it, never spawn it again, and never write or save a review for it.",
            "When every reviewer has returned, grade the cases.",
            "When `evals/bin/eval_grade.py` exists in the main checkout, run "
            "`python3 -B evals/bin/eval_grade.py` and relay its output unchanged.",
            "When it doesn't exist, print one line saying grading is unavailable, and go on.",
            f"Clean up: run `{PREPARE} --clean`, and relay its line.",
            "Never run a Job Ledger command on it, and never call the next-action operation "
            "for it.",
        )
        position = -1
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                found = evals.find(factory_contract.normalize(phrase), position + 1)
                self.assertGreater(found, position, f"{phrase!r} missing or out of order")
                position = found
        self.assertNotIn("factory_ledger.py", evals)
        self.assertNotIn(" next <job>", evals)
        self.assertNotIn("--save", evals)

    def test_023_us2_4_rendered_skill_has_the_eval_section(self):
        rendered = factory_contract.normalize(rendered_orchestrator())
        self.assertIn(self.section("## `/factory eval reviewers`"), rendered)

    def test_diagnose_is_a_command(self):
        commands = self.section("## Commands")
        self.assertIn("`/factory diagnose`: diagnose the patterns health flagged (019).", commands)
        self.assertLess(commands.index("`/factory diagnose`:"), commands.index("Any other words"))

    def section(self, heading):
        """The normalized text from heading to the next ## heading."""
        start = self.text.index(factory_contract.normalize(heading))
        end = self.text.find(" ## ", start + len(heading))
        return self.text[start:] if end == -1 else self.text[start:end]

    def test_us2_lead_in_spawns_one_diagnostician_per_row(self):
        diagnose = self.section("## `/factory diagnose`")
        for phrase in (
            "Run `python3 -B factory/bin/factory_health.py --diagnose`.",
            "Relay `HEALTH: OK`, each `SKIP` line and any failure line, each in one line.",
            "For each `DIAGNOSE <name> <path>` line, spawn, in the background, an agent of "
            "type `diagnostician` with model `-`, so its own tier applies, named `<name>`, "
            "with the next line as the prompt, verbatim.",
            "Carry it out as the line `SPAWN diagnostician - <name>` with that prompt line.",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(factory_contract.normalize(phrase), diagnose)

    def test_us2_7_single_resume_then_report_and_go_on(self):
        diagnose = self.section("## `/factory diagnose`")
        self.assert_in_order(
            "When a diagnostician returns, check that its `<path>` exists, without reading "
            "past its first line.",
            "When the file is missing, give it the single resume:",
            "on a host that can message a live agent, send `<name>` the message "
            "`Your file <path> is missing. It is required: write it, then reply.`",
            "otherwise spawn it again with ` You are resuming: ` plus that message appended "
            "to the prompt.",
            "If the file is still missing after that, report `<name> returned again without "
            "<path> after its one resume` in one line, and go on.",
            "Never write a diagnosis yourself.",
            "When every diagnostician has returned,",
        )
        self.assertIn("Never write a diagnosis yourself.", diagnose)
        self.assertNotIn("end by listing the diagnosis paths", diagnose)

    def test_sc001_diagnose_files_and_labels_nothing(self):
        # US3.7: the section runs only health --diagnose, propose and mode; apply and
        # propose-upstream appear only as text reported to a human.
        diagnose = self.section("## `/factory diagnose`")
        run = re.findall(r"\b[Rr]un `(python3 -B factory/bin/[^`]*)`", diagnose)
        self.assertEqual(sorted(set(run)), [
            "python3 -B factory/bin/factory_diagnosis.py mode <path>",
            "python3 -B factory/bin/factory_diagnosis.py propose <path>",
            "python3 -B factory/bin/factory_health.py --diagnose",
        ])
        commands = re.findall(r"`(python3 -B factory/bin/[^`]*)`", diagnose)
        for command in commands:
            with self.subTest(command=command):
                self.assertIn(command, run + [DIAGNOSIS + " apply <path>"])
        self.assertIn(factory_contract.normalize(
            f"report the command `{DIAGNOSIS} apply <path>` for a human to run."), diagnose)
        self.assertNotIn("factory_diagnosis.py propose-upstream", diagnose)
        for sentence in re.split(r"(?<=[.:])\s", diagnose):
            if re.search(r"\blabels?\b", sentence, re.IGNORECASE):
                with self.subTest(sentence=sentence):
                    self.assertTrue(sentence.lstrip("0123456789. ").startswith("Never"), sentence)
        self.assertIsNone(re.search(r"\bqueue\b", diagnose, re.IGNORECASE))
        self.assert_states(
            "Never add a label, and never run `apply` or `propose-upstream` yourself: only a "
            "human does.",
            "Never add the queue label to a proposal, and never run the human-only "
            "commands `apply` or `propose upstream`.",
            "Never run it unasked.",
        )

    def test_us3_9_diagnose_files_or_reports_each_diagnosis(self):
        diagnose = self.section("## `/factory diagnose`")
        for phrase in (
            "When every diagnostician has returned, read only the header lines of each "
            "written diagnosis, up to its first blank line,",
            "(a missing `SCOPE` means factory)",
            "`FIX: none`: report its path;",
            f"`SCOPE: project`: run `{DIAGNOSIS} mode <path>`.",
            f"When it prints `APPLY`, report the command `{DIAGNOSIS} apply <path>` for a "
            "human to run.",
            "When it prints `MANUAL`, report a fix for a human to make by hand, as the "
            "`## Fix` section of `<path>` describes.",
            "When it fails, relay its error line and the path.",
            f"Otherwise (`FIX: yes`, factory scope): run `{DIAGNOSIS} propose <path>`, and "
            "relay its line or its error line.",
            "When the line names the `propose-upstream` command, tell the user they may file "
            "the fix upstream themselves with that command.",
            "End with one line per pattern: what was filed, which fix waits for a human to "
            "apply, which waits for a human to make by hand, or why nothing was (FIX: none, a "
            "refusal, a `SKIP` line, or a missing file).",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(factory_contract.normalize(phrase), diagnose)
        self.assert_states("In `/factory diagnose`, read a diagnosis's header lines too, up "
                           "to its first blank line.")

    def test_us3_7_rendered_orchestrator_runs_no_human_only_command(self):
        rendered = factory_contract.normalize(rendered_orchestrator())
        for text in (self.text, rendered):
            self.assertNotIn("factory_diagnosis.py propose-upstream", text)
            self.assertIsNone(re.search(r"\b[Rr]un `[^`]*factory_diagnosis\.py apply", text))
            self.assertIsNone(re.search(r"\b[Aa]dd (the|a) [a-z ]*label\b(?! to a proposal)",
                                        text.replace("Never add", "")))
            self.assertIn(factory_contract.normalize(
                "Never add the queue label to a proposal, and never run the human-only "
                "commands `apply` or `propose upstream`."), text)

    def test_us3_1_question(self):
        self.assert_states(
            "**A question** (status, cost, why a job escalated, what a reviewer said): "
            f"answer from `{LEDGER} summary <job> ...`, the job record and the job's files.",
            "Reading a whole file is allowed here, and only here.",
        )

    def test_us3_2_what_needs_me(self):
        self.assert_in_order(
            "**What needs me**: read the queue.",
            "For each `wait` row, show the question:",
            "from the job's `decision.md` for a needs-human job,",
            "and from the job's `intake.md` for a needs-info job.",
        )

    def test_us3_3_feedback(self):
        self.assert_in_order(
            "**Feedback on a needs-human job**: pass the user's words verbatim on standard "
            f"input to `{LEDGER} feedback <job>`.",
            f"Then make the next-action start call, `{LEDGER} next <job>`, and carry out what "
            "it prints.",
        )

    def test_us3_4_reject(self):
        self.assert_in_order(
            "**Reject or bench a waiting job**: pass the user's reason verbatim on standard "
            f"input to `{LEDGER} reject <job>`.",
            "Tell the user that the issue stays open, and that to bring the job back they "
            "delete the job folder and label the issue again.",
        )

    def test_us3_5_answer(self):
        self.assert_in_order(
            "**An answer to a needs-info question**: pass the user's words verbatim on "
            f"standard input to `{LEDGER} answer <job>`.",
            f"Then make the next-action start call, `{LEDGER} next <job>`, which moves the "
            "job to intake and spawns Intake (025 US1.6), and carry out what it prints.",
        )

    def test_us3_6_new_feature(self):
        self.assert_in_order(
            "**A new feature**: write a short imperative title.",
            "Pass the title on the first line, then the user's words verbatim, on standard "
            f"input to `{LEDGER} request`.",
            "It prints the new issue number `<n>`.",
            "Then do `/factory run <n>`.",
            "When `request` is refused, relay its line and don't run `/factory run <n>`.",
        )

    def test_us3_7_unclear(self):
        self.assert_states(
            "**Unclear** which job is meant, or whether the words are feedback or a new "
            "feature: ask the user, and do nothing else."
        )

    def test_us3_words_are_data(self):
        self.assert_states(
            "The user's words reach the Ledger only on standard input: never as a command "
            "argument, and never inside a command line a shell would interpret.",
            "You write no job file and no job record yourself.",
        )

    def test_us2_1_carries_out_every_action(self):
        self.assert_in_order(
            "Relay each `MOVED` line as one short status line,",
            "then carry out every action, all in one message:",
        )
        self.assert_states(
            "`SPAWN <agent> <model> <name>`, then a prompt line: spawn the agent of type "
            "`<agent>` in the background, with model `<model>` unless it is `-`, and the "
            "prompt line verbatim.",
            "Name it `<name>` when the host supports names; otherwise note `<name>` with "
            "the agent id the host returned.",
            "`RESUME <name>`, then a message line: send the message line verbatim to that agent.",
            "`WAIT`: end the turn.",
            "`DONE <stage>`: finish the job for this run.",
            "`STOP <reason>`: finish the job for this run, and tell the user the reason.",
        )

    def test_us2_2_agent_reply_calls_next_with_its_name(self):
        self.assert_states(
            f"**It replied.** Call `{LEDGER} next <job> <name>` with that agent's name, "
            "and carry out the result."
        )

    def test_us2_3_usage_limit_is_not_a_failure(self):
        self.assert_in_order(
            "It ended with a usage-limit error instead of its reply.",
            "That is not a failure.",
            "Refresh the resume booking (018),",
            f"then call `{LEDGER} next <job> <name> --limit`",
        )

    def test_us2_4_hand_merged_pr(self):
        self.assert_states(
            "When the queue moves a job you are running to merged",
            "or a later next-action call for it prints `DONE merged`",
            "stop any agents still running for that job",
            "relay any workspace-cleanup warning the Ledger printed",
        )

    def test_us2_5_missing_file(self):
        self.assert_states(
            "**It returned without its file.** Never write the file for it, and never "
            "save a review for a reviewer.",
            "Call the next-action operation as usual: it decides the one resume or the stop.",
        )

    def test_fr001_spawns_in_the_background(self):
        self.assert_states(
            "Every agent is spawned in the background, exactly as the `SPAWN` line says."
        )

    def test_fr002_verbatim_and_never_builds_prompts(self):
        self.assert_states(
            "Prompts and messages are passed verbatim.",
            "You never build a job prompt yourself",
        )

    def test_fr004_addresses_agents_by_name_or_id(self):
        self.assert_states(
            "Address agents by the name the `SPAWN` line gave, or by the agent id you "
            "noted for that name when the host has no names."
        )

    def test_fr005_never_polls_or_sleeps(self):
        self.assert_states(
            "Never poll or sleep while agents run. End your turn with a one-line status;"
        )

    def test_fr006_first_line_only(self):
        self.assert_states(
            "Read agents' files only by their first line, except when answering a user's "
            "question (`/factory <anything>`)."
        )

    def test_fr007_no_issue_text_in_prompts(self):
        self.assert_states("Never paste issue text into a prompt.")

    def test_fr008_no_queue_label_and_no_human_only_commands(self):
        self.assert_states(
            "Never add the queue label to a proposal, and never run the human-only "
            "commands `apply` or `propose upstream`."
        )

    def test_fr009_main_checkout(self):
        self.assert_states(
            "You work from the main checkout, so agents load their definitions from it.",
            "as `python3 -B factory/bin/<tool> ...`",
        )

    def test_fr010_refreshes_the_resume_booking(self):
        self.assert_in_order(
            "## `/factory run`",
            "**Resume booking.** Refresh the resume booking (018).",
            "**Update check.**",
        )
        self.assert_states(
            "After every next-action call that printed a `MOVED` line, refresh the "
            "resume booking (018)."
        )
        self.assertNotIn("no resume-booking tool yet", self.text)
        self.assertNotIn("no resume planner", self.text)

    def test_018_us2_5_keeps_one_booking_at_the_planners_cron(self):
        self.assert_in_order(
            "## Resume booking",
            "Every step that refreshes the resume booking does this:",
            "run the resume planner: `python3 -B factory/bin/factory_resume.py`.",
            "It prints one line, `<cron>\\t<local time>\\t<reason>`.",
            "Keep exactly one one-shot `/factory run` booking at its `<cron>`, as the host "
            "notes below say.",
            "Leave an identical booking alone.",
            "Otherwise delete every `/factory run` booking and book the new one.",
        )

    def test_018_us2_6_end_of_run_deletes_the_booking(self):
        end = self.text.index(factory_contract.normalize("## End of run"))
        after = self.text.index(factory_contract.normalize("## `/factory run <n>`"))
        self.assertIn(factory_contract.normalize(
            "The queue has drained, so delete every `/factory run` booking."),
            self.text[end:after])

    def test_018_us2_7_off_switch_books_nothing(self):
        self.assert_states(
            "When the restart off-switch file `factory/resume.off` exists, delete every "
            "`/factory run` booking and book nothing."
        )

    def test_018_us2_8_a_fired_booking_is_an_ordinary_run(self):
        self.assert_states(
            "A booked `/factory run` that fires is an ordinary `/factory run`: it starts "
            "only the `resume` and `new` rows not already running, and then books again."
        )

    def test_018_us2_9_host_without_scheduled_prompts(self):
        self.assert_states(
            "When the host can't schedule a prompt, book nothing, and say once per run "
            "that automatic restart is unavailable."
        )

    def test_018_planner_failure_is_one_line(self):
        self.assert_states(
            "When the planner fails, report the failure in one line, and the run goes on."
        )

    def test_018_fr004_booking_lives_only_in_this_session(self):
        self.assert_states(
            "The booking lives only in this session: closing the session means nothing "
            "restarts.",
            "The unattended runner (026) covers that case: its next scheduled start "
            "restarts the factory.",
            "A booking made in a headless run dies with that run.",
        )

    def test_overview_rules(self):
        self.assert_states(
            "You never write code, specs, reviews or decisions, never edit a job record, "
            "never decide a job's next step yourself, and never work around a tool's "
            "refusal: you fix the cause, or stop and tell the user."
        )

    def test_unbuilt_steps_print_one_line_and_go_on(self):
        self.assert_states(
            "One step belongs to a tool that a later spec builds: the update check (021).",
            "When the factory has no tool for a step yet, print one line saying the step "
            "is unavailable, and go on.",
            "When the factory has no update-check tool yet (the updater has no `--check`), "
            + UNAVAILABLE.format("update check"),
        )
        steps = self.section("## Steps that later specs build")
        self.assertNotIn("rules report", steps)
        self.assertNotIn("no health tool yet", self.text)
        self.assertNotIn("the health report (019) and", self.text)

    def test_sc002_no_decision_logic(self):
        # A diagnosis has no job, so /factory diagnose gives its one resume itself (ADR 0049).
        jobs = self.text.replace(self.section("## `/factory diagnose`"), "")
        for term in ("round_limit", "last round", "is missing. It is required", "GATE: PASS",
                     "VERDICT:", "DECISION:", "→ spec", "-> build", "-> review"):
            with self.subTest(term=term):
                self.assertNotIn(term, jobs)
        for term in ("round_limit", "last round", "GATE: PASS", "VERDICT:", "DECISION:"):
            with self.subTest(term=term):
                self.assertNotIn(term, self.section("## `/factory diagnose`"))

    def test_metadata(self):
        self.assertEqual(sorted(self.metadata), ["description", "name"])
        self.assertEqual(self.metadata["name"], "factory")
        description = self.metadata["description"]
        self.assertTrue(description.strip())
        self.assertNotIn("\n", description)

    def test_no_host_terms(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = factory_config.load(
                "test_orchestrator", None, Path(tmp) / "config.local.json",
                factory_config.HostRegistry(factory_hosts.HOSTS_DIR),
            )
        adapter = factory_hosts.load_adapter(config["host"])
        text = DEFINITION.read_text(encoding="utf-8")
        self.assertNotIn(adapter.name, text)
        for model in config["models"].values():
            with self.subTest(model=model):
                self.assertIsNone(re.search(rf"\b{re.escape(model)}\b", text, re.IGNORECASE))
        for tool in adapter.declarations["tool_classes"]:
            with self.subTest(tool=tool):
                self.assertNotIn(f"`{tool}`", text)
                self.assertNotIn(f"{tool} tool", text)

    def test_sc001_starts_only_queued_rows(self):
        self.assert_states("Start every `resume` and `new` row, and nothing else")


if __name__ == "__main__":
    unittest.main()
