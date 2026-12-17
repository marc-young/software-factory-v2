"""Tests for the Job Ledger's agent-run rows and Factory group (spec 008, User Story 2).

Every test builds its job folders, configuration and hosts folder in a
temporary directory, and passes a fake adapter that returns fixture neutral
run records (spec 024 FR-006), with generic model ids, its own denial phrases
and its own short-name rule. No host-format fixture, real host home, product
jobs folder or forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_config
import factory_jobs
import factory_ledger
import factory_runs

JOB = "001-a"
OTHER = "001-ab"
ISSUE = 1
HOST = "fake-host"
CATEGORIES = ["in", "out"]
PHRASE = "denied by the fake policy"
CONFIG = {
    "max_rounds": 3,
    "base_branch": "main",
    "labels": {"queue": "factory", "needs_info": "factory:needs-info",
               "needs_human": "factory:needs-human"},
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
    "prices_usd_per_mtok": {},
}
SPEC = "# A job\n\n## Summary\n- spec text\n"
NO_RUN_RECORDS = "agent runs: the host provides no run records"
ROW_KEYS = {"id", "agent", "model", "round", "start", "end", "tool_calls", "resumes",
            "required_file", "file_first_try", "recovered", "end_kind", "reply_verdict",
            "tool_errors", "denials", "loop_repeats", "looked_at", "page_opens",
            "machine_seconds", "usage",
            "cost_usd",
            "cache_read_ratio", "turns", "definition", "upstream"}
PHASES = {"intake", "spec", "build", "gate", "review", "approve"}


class FakeAdapter:
    """A neutral adapter: declarations, capabilities and a run-log translator."""

    def __init__(self, records=(), capabilities=("H8",), warnings=(), fail=False):
        self.declarations = {"name": HOST, "usage_categories": CATEGORIES,
                             "denial_phrases": [PHRASE], "short_name": "^model-([^-]+)"}
        self.capabilities = frozenset(capabilities)
        self.records = list(records)
        self.warnings = list(warnings)
        self.fail = fail
        self.calls = []

    def read_run_log(self, project_root, env=None):
        self.calls.append(project_root)
        if self.fail:
            raise AssertionError("the run log was read")
        return self.records, self.warnings


def t(minute):
    return f"2026-11-30T10:{minute:02d}:00.000Z"


def epoch(minute):
    return int(datetime(2026, 11, 30, 10, minute, tzinfo=timezone.utc).timestamp())


def prompt(text, minute=0):
    return {"id": f"p{minute}", "time": t(minute), "role": "prompt", "text": text}


def agent(minute, text="", calls=(), model="model-b", error=None):
    message = {"id": f"a{minute}", "time": t(minute), "role": "agent", "usage": {},
               "text": text, "tool_calls": list(calls)}
    if model is not None:
        message["model"] = model
    if error is not None:
        message["error"] = error
    return message


def call(call_id, kind, path=None, command=None):
    item = {"id": call_id, "class": kind, "name": f"tool-{kind}"}
    if path is not None:
        item["path"] = path
    if command is not None:
        item["command"] = command
    return item


def result(call_id, minute, ok=True, line="done"):
    return {"id": f"r-{call_id}", "time": t(minute), "role": "tool", "call_id": call_id,
            "ok": ok, "first_line": line}


def run(run_id, agent_type, messages, finished=True, start=0, end=5):
    return {"id": run_id, "agent": agent_type, "finished": finished,
            "start": t(start), "end": t(end), "messages": messages}


class RunsFixture(unittest.TestCase):
    """A temporary jobs folder, configuration and hosts folder, and run-record builders."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": CATEGORIES}), encoding="utf-8"
        )
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage="build", job=JOB, files=None, **fields):
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "A job", "stage": stage,
                  "round": 1, "cost_usd": 9.99, "metrics_error": "stale"}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        for name, text in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        return folder

    @property
    def folder(self):
        return (self.jobs / JOB).resolve().as_posix()

    def header(self, job=JOB):
        return f"Job: {job}. Job folder: {(self.jobs / job).resolve().as_posix()}/"

    def spawn(self, step="Build round 1.", job=JOB):
        return prompt(f"{self.header(job)} {step}", 0)

    def path(self, name):
        return f"{self.folder}/{name}"

    def record(self):
        return json.loads((self.jobs / JOB / "job.json").read_bytes())

    def run_main(self, *argv, adapter):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, adapter=adapter, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def sync(self, records=(), adapter=None):
        adapter = FakeAdapter(records) if adapter is None else adapter
        code, out, err = self.run_main("sync", JOB, adapter=adapter)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith(f"{JOB}: build (round 1) gate:"), out)
        return self.record()

    def rows(self):
        return json.loads((self.jobs / JOB / "agent-runs.json").read_bytes())["runs"]

    def row(self, records, run_id=None):
        self.sync(records)
        rows = {row["id"]: row for row in self.rows()}
        return rows[run_id or records[0]["id"]]

    def group(self, record):
        group = record["metrics"]["groups"][-1]
        self.assertEqual(group["name"], "Factory")
        return group

    def set_mtime(self, name, minute):
        os.utime(self.jobs / JOB / name, ns=(epoch(minute) * 10**9, epoch(minute) * 10**9))

    def saving_builder(self, kind="write", ok=True, name="build.md"):
        return run("b1", "builder", [
            self.spawn(),
            agent(1, calls=[call("c1", kind, path=self.path(name))]),
            result("c1", 1, ok=ok),
            agent(2, text="done"),
        ])

    def reviewer(self, run_id="rv1", reviewer="code", command=None, reply="", step=None):
        """A reviewer that hands back, is resumed, then runs a command."""
        command = command or f"python3 -B factory/bin/factory_ledger.py review {JOB} {reviewer}"
        return run(run_id, f"reviewer-{reviewer}", [
            self.spawn(step or "Review round 1."),
            agent(1, text="handing back"),
            prompt(f"{self.header()} Save your review.", 2),
            agent(3, calls=[call("s1", "shell", command=command)]),
            result("s1", 3),
            agent(4, text=reply),
        ])


class RunsTest(RunsFixture):
    # ---- US2.1: saved before the first hand-back ---------------------------

    def test_us2_1_write_before_the_first_handback_is_first_try(self):
        self.make_job()
        row = self.row([self.saving_builder("write")])
        self.assertEqual(row["required_file"], "build.md")
        self.assertIs(row["file_first_try"], True)
        self.assertIs(row["recovered"], False)

    def test_us2_1_edit_before_the_first_handback_is_first_try(self):
        self.make_job()
        self.assertIs(self.row([self.saving_builder("edit")])["file_first_try"], True)

    def test_us2_1_a_failed_write_is_no_first_try(self):
        self.make_job()
        row = self.row([self.saving_builder("write", ok=False)])
        self.assertIs(row["file_first_try"], False)
        self.assertIs(row["recovered"], False)

    def test_us2_1_a_write_to_another_file_is_no_first_try(self):
        self.make_job()
        self.assertIs(self.row([self.saving_builder(name="notes.md")])["file_first_try"], False)

    # ---- US2.2: resumed, then saved ----------------------------------------

    def test_us2_2_reviewer_saved_after_a_resume_is_recovered(self):
        self.make_job()
        row = self.row([self.reviewer()])
        self.assertEqual(row["required_file"], "round-1/review-code.md")
        self.assertIs(row["file_first_try"], False)
        self.assertIs(row["recovered"], True)
        self.assertEqual(row["resumes"], 1)

    def test_us2_2_a_review_command_for_another_job_or_reviewer_is_no_evidence(self):
        self.make_job()
        commands = [f"python3 -B factory_ledger.py review {OTHER} code",
                    f"python3 -B factory_ledger.py review {JOB} codex",
                    f"python3 -B factory_ledger.py review {JOB} security"]
        records = [self.reviewer(f"rv{i}", command=c) for i, c in enumerate(commands)]
        self.sync(records)
        for row in self.rows():
            self.assertEqual((row["file_first_try"], row["recovered"]), (False, False), row)

    # ---- US2.3: the file already existed ------------------------------------

    def handback_only(self):
        return run("b1", "builder", [self.spawn(), agent(1, text="done")])

    def test_us2_3_a_file_at_or_before_the_handback_is_first_try(self):
        for minute in (0, 1):
            with self.subTest(minute=minute):
                self.setUp()
                self.make_job(files={"build.md": "STATUS: READY (round 1)\n"})
                self.set_mtime("build.md", minute)
                self.assertIs(self.row([self.handback_only()])["file_first_try"], True)

    def test_us2_3_a_file_after_the_handback_is_no_first_try(self):
        self.make_job(files={"build.md": "STATUS: READY (round 1)\n"})
        self.set_mtime("build.md", 3)
        row = self.row([self.handback_only()])
        self.assertIs(row["file_first_try"], False)
        self.assertIs(row["recovered"], True)

    # ---- US2.4: how the run ended -------------------------------------------

    def end_kind(self, messages, finished=True):
        self.make_job()
        return self.row([run("e1", "builder", [self.spawn()] + messages, finished)])["end_kind"]

    def test_us2_4_a_limit_error_ends_with_limit(self):
        self.assertEqual(self.end_kind([agent(1, error="limit")], finished=False), "limit")

    def test_us2_4_an_api_error_ends_with_api_error(self):
        self.assertEqual(self.end_kind([agent(1, error="api-error")]), "api-error")

    def test_us2_4_an_unfinished_run_is_interrupted(self):
        self.assertEqual(self.end_kind([agent(1, text="working")], finished=False),
                         "interrupted")

    def test_us2_4_a_resume_after_the_last_handback_is_interrupted(self):
        messages = [agent(1, text="done"), prompt(f"{self.header()} Continue.", 2)]
        self.assertEqual(self.end_kind(messages), "interrupted")

    def test_us2_4_otherwise_the_end_is_handback(self):
        self.assertEqual(self.end_kind([agent(1, text="done")]), "handback")

    # ---- US2.5: reply verdict against the saved file --------------------------

    def test_us2_5_a_reply_that_differs_from_the_saved_verdict_is_a_mismatch(self):
        self.make_job(files={"round-1/review-code.md": "VERDICT: CHANGES\n\nFix it.\n"})
        record = self.sync([self.reviewer(reply=f"{self.folder}/round-1/review-code.md: "
                                                f"VERDICT: PASS")])
        self.assertEqual(self.rows()[0]["reply_verdict"], "PASS")
        group = self.group(record)
        self.assertEqual(group["metrics"]["verdict mismatch"], 1)
        self.assertEqual(group["breakdown"]["mismatch reviewer-code/b"], 1)

    def test_us2_5_matching_verdicts_are_no_mismatch(self):
        self.make_job(files={"round-1/review-code.md": "VERDICT: CHANGES\n\nFix it.\n"})
        record = self.sync([self.reviewer(reply="x: VERDICT: PASS, then VERDICT: CHANGES")])
        self.assertEqual(self.rows()[0]["reply_verdict"], "CHANGES")
        self.assertEqual(self.group(record)["metrics"]["verdict mismatch"], 0)

    def test_us2_5_only_reviewers_have_a_reply_verdict(self):
        self.make_job()
        records = [run("b1", "builder", [self.spawn(), agent(1, text="VERDICT: PASS")])]
        self.assertIsNone(self.row(records)["reply_verdict"])

    # ---- US2.6: denials ---------------------------------------------------

    def test_us2_6_denials_and_tool_errors(self):
        self.make_job()
        cases = {
            "plain": (False, f"Tool use {PHRASE}.", 1, 1),
            "prefixed": (False, f"Error: {PHRASE}", 1, 1),
            "quoted": (True, f"The docs say: {PHRASE}", 0, 0),
            "failed": (False, "Error: exit code 1", 0, 1),
        }
        records = [run(name, "builder", [
            self.spawn(), agent(1, calls=[call("c1", "shell", command="x")]),
            result("c1", 1, ok=ok, line=line), agent(2, text="done")])
            for name, (ok, line, _, _) in cases.items()]
        self.sync(records)
        rows = {row["id"]: row for row in self.rows()}
        for name, (_, _, denials, errors) in cases.items():
            with self.subTest(case=name):
                self.assertEqual((rows[name]["denials"], rows[name]["tool_errors"]),
                                 (denials, errors))

    def test_us2_6_an_adapter_without_phrases_has_no_denials(self):
        self.make_job()
        adapter = FakeAdapter([run("plain", "builder", [
            self.spawn(), agent(1, calls=[call("c1", "shell", command="x")]),
            result("c1", 1, ok=False, line=PHRASE), agent(2, text="done")])])
        del adapter.declarations["denial_phrases"]
        self.sync(adapter=adapter)
        self.assertEqual((self.rows()[0]["denials"], self.rows()[0]["tool_errors"]), (0, 1))

    # ---- US2.7: looked at nothing -------------------------------------------

    def test_us2_7_a_ux_review_that_looked_at_nothing_counts(self):
        self.make_job(files={
            "round-1/review-ux.md": "VERDICT: CHANGES\nLOOKED AT: nothing (no page change)\n\nx\n",
            "round-1/review-ui.md": "VERDICT: PASS\nLOOKED AT: /home at 1280px\n\nx\n",
        })
        record = self.sync([self.reviewer(reviewer="ux")])
        self.assertEqual(self.group(record)["metrics"]["looked at nothing"], 1)
        self.assertEqual(self.rows()[0]["looked_at"], "nothing (no page change)")

    def test_us2_7_other_rows_have_no_looked_at(self):
        self.make_job(files={"round-1/review-code.md": "VERDICT: PASS\nLOOKED AT: x\n\nx\n"})
        self.assertIsNone(self.row([self.reviewer()])["looked_at"])

    # ---- US2.13: builder page opens -----------------------------------------

    def browsing(self, commands_and_results):
        """A builder run: one shell call per (command, ok) pair, each with its result."""
        pairs = [(call(f"c{i}", "shell", command=command), ok)
                 for i, (command, ok) in enumerate(commands_and_results)]
        return self.looping("b1", pairs)

    def test_us2_13_successful_builder_page_opens_count(self):
        self.make_job()
        tool = "python3 -B C:/repo/factory/bin/factory_browse.py"
        records = [self.browsing([
            (f"cd /w && {tool} {JOB} builder open dashboard.html 1280 900", True),
            (f"cd /w && {tool} {JOB} builder open", True),
            (f"cd /w && {tool} {JOB} builder open dashboard.html 390 800", False)])]
        self.assertEqual(self.row(records)["page_opens"], 2)

    def test_us2_13_other_lenses_jobs_commands_and_programs_do_not_count(self):
        self.make_job()
        tool = "python3 -B factory/bin/factory_browse.py"
        records = [self.browsing([
            (f"{tool} {JOB} ui open dashboard.html 1280 900", True),
            (f"{tool} {OTHER} builder open dashboard.html 1280 900", True),
            (f"{tool} {JOB} builder eval document.title", True),
            (f"{tool} {JOB} builder click #card", True),
            (f"{tool} {JOB} builder screenshot board", True),
            (f"python3 -B xfactory_browse.py {JOB} builder open x 1 1", True),
            ("agent-browser open http://localhost:8000/", True)])]
        self.assertEqual(self.row(records)["page_opens"], 0)

    def test_us2_13_a_builder_run_without_browser_calls_counts_zero(self):
        self.make_job()
        self.assertEqual(self.row([self.saving_builder()])["page_opens"], 0)

    def test_us2_13_one_call_counts_once(self):
        self.make_job()
        opening = call("c1", "shell", command=f"factory_browse.py {JOB} builder open a 1 1 && "
                                              f"factory_browse.py {JOB} builder open b 1 1")
        records = [run("b1", "builder", [
            self.spawn(), agent(1, calls=[opening]), agent(2, calls=[opening]),
            result("c1", 2), result("c1", 2), agent(3, text="done")])]
        self.assertEqual(self.row(records)["page_opens"], 1)

    def test_us2_13_other_agents_have_no_page_opens(self):
        self.make_job(files={
            "round-1/review-ux.md": "VERDICT: PASS\nLOOKED AT: /home at 1280px\n\nx\n"})
        command = f"factory_browse.py {JOB} builder open dashboard.html 1280 900"
        records = [run("rv1", "reviewer-ux", [
            self.spawn("Review round 1."),
            agent(1, calls=[call("o1", "shell", command=command)]), result("o1", 1),
            agent(2, calls=[call("s1", "shell",
                                 command=f"factory_ledger.py review {JOB} ux")]),
            result("s1", 2), agent(3, text="done")])]
        row = self.row(records)
        self.assertIsNone(row["page_opens"])
        self.assertEqual(row["looked_at"], "/home at 1280px")

    # ---- US2.12: loop count (FR-023) ----------------------------------------

    def looping(self, run_id, calls_and_results):
        """A builder run: one agent message per (call, ok) pair, each with its result."""
        messages = [self.spawn()]
        for i, (item, ok) in enumerate(calls_and_results, start=1):
            messages += [agent(i, calls=[item]), result(item["id"], i, ok=ok)]
        messages.append(agent(len(calls_and_results) + 1, text="done"))
        return run(run_id, "builder", messages)

    def test_us2_12_one_call_failing_three_times_counts_three(self):
        self.make_job()
        pairs = [(call(f"c{i}", "shell", command="pytest -q"), False) for i in range(3)]
        pairs.append((call("other", "shell", command="make"), False))
        pairs.append((call("ok", "shell", command="pytest -q"), True))
        self.assertEqual(self.row([self.looping("r1", pairs)])["loop_repeats"], 3)

    def test_us2_12_identical_calls_that_succeed_count_zero(self):
        self.make_job()
        pairs = [(call(f"c{i}", "read", path="x"), True) for i in range(4)]
        self.assertEqual(self.row([self.looping("r1", pairs)])["loop_repeats"], 0)

    def test_us2_12_different_failing_calls_count_one(self):
        self.make_job()
        pairs = [(call("c1", "shell", command="a"), False),
                 (call("c2", "shell", command="b"), False),
                 (call("c3", "read", path="a"), False), (call("c4", "edit", path="a"), False),
                 (dict(call("c5", "shell", command="a"), name="other-name"), False)]
        self.assertEqual(self.row([self.looping("r1", pairs)])["loop_repeats"], 1)

    def test_us2_12_a_clean_run_counts_zero(self):
        self.make_job()
        self.assertEqual(self.row([self.saving_builder()])["loop_repeats"], 0)

    def test_us2_12_each_call_id_counts_once_and_needs_an_id(self):
        self.make_job()
        repeated = call("c1", "shell", command="x")
        no_id = {"class": "shell", "name": "tool-shell", "command": "x"}
        records = [run("r1", "builder", [
            self.spawn(),
            agent(1, calls=[repeated, repeated, no_id]),
            agent(2, calls=[repeated]),
            result("c1", 2, ok=False), result("c1", 2, ok=False),
            {"id": "r-none", "time": t(2), "role": "tool", "ok": False, "first_line": "x"},
            agent(3, text="done")])]
        self.assertEqual(self.row(records)["loop_repeats"], 1)

    def test_us2_12_non_string_values_count_as_absent(self):
        self.make_job()
        pairs = [(dict(call("c1", "shell"), command=None), False),
                 (dict(call("c2", "shell"), command=7), False),
                 (call("c3", "shell"), False)]
        self.assertEqual(self.row([self.looping("r1", pairs)])["loop_repeats"], 3)

    # ---- US2.8: sticky successes --------------------------------------------

    def test_us2_8_first_try_stays_after_the_file_is_rewritten(self):
        self.make_job(files={"build.md": "STATUS: READY (round 1)\n"})
        self.set_mtime("build.md", 0)
        self.assertIs(self.row([self.handback_only()])["file_first_try"], True)
        self.set_mtime("build.md", 9)
        row = self.row([self.handback_only()])
        self.assertEqual((row["file_first_try"], row["recovered"]), (True, False))

    def test_us2_8_recovered_stays_after_the_file_is_rewritten(self):
        self.make_job(files={"build.md": "STATUS: READY (round 1)\n"})
        self.set_mtime("build.md", 3)
        self.assertIs(self.row([self.handback_only()])["recovered"], True)
        self.set_mtime("build.md", 9)
        row = self.row([self.handback_only()])
        self.assertEqual((row["file_first_try"], row["recovered"]), (False, True))

    # ---- US2.9: trouble is a note, never a failure ---------------------------

    def test_us2_9_an_unreadable_log_is_a_note_and_left_unchanged(self):
        self.make_job(files={"agent-runs.json": "{not json"})
        before = (self.jobs / JOB / "agent-runs.json").read_bytes()
        adapter = FakeAdapter([self.handback_only()])
        code, out, err = self.run_main("sync", JOB, adapter=adapter)
        self.assertEqual((code, out, err), (0, f"{JOB}: build (round 1) gate:-\n", ""))
        record = self.record()
        self.assertTrue(record["metrics_error"].startswith("agent runs: agent-runs.json: "),
                        record["metrics_error"])
        self.assertEqual(record["cost_usd"], 0)
        self.assertEqual(self.group(record)["metrics"]["no-result"], [1, 1])
        self.assertEqual((self.jobs / JOB / "agent-runs.json").read_bytes(), before)

    def test_us2_9_a_log_of_the_wrong_shape_is_a_note(self):
        self.make_job(files={"agent-runs.json": '{"runs": [1]}'})
        record = self.sync([self.handback_only()])
        self.assertTrue(record["metrics_error"].startswith("agent runs: agent-runs.json: "))

    def test_us2_9_adapter_warnings_are_a_note(self):
        self.make_job()
        warnings = ["bad-run: cannot parse run record", "worse-run: no meta file"]
        record = self.sync(adapter=FakeAdapter([self.handback_only()], warnings=warnings))
        self.assertEqual(record["metrics_error"], "agent runs: 2 run record(s) could not be "
                                                  "read: bad-run: cannot parse run record")

    def test_us2_9_notes_are_one_line_of_at_most_200_characters(self):
        self.make_job(files={"agent-runs.json": "[]"})
        record = self.sync(adapter=FakeAdapter(warnings=["a\nlong " + "x" * 300]))
        error = record["metrics_error"]
        self.assertEqual(len(error), 200)
        self.assertNotIn("\n", error)
        self.assertTrue(error.startswith("agent runs: 1 run record(s) could not be read: a long"))

    def test_us2_9_a_log_that_cannot_be_written_is_a_note(self):
        self.make_job()
        refusal = factory_jobs.Refusal("agent-runs.json: cannot write: denied")
        with mock.patch.object(factory_runs, "write_text", side_effect=refusal):
            record = self.sync([self.handback_only()])
        self.assertEqual(record["metrics_error"],
                         "agent runs: agent-runs.json: cannot write: denied")
        self.assertEqual(self.group(record)["metrics"]["no-result"], [1, 1])

    # ---- US2.10: no run records ---------------------------------------------

    def test_us2_10_no_records_write_no_log(self):
        self.make_job()
        record = self.sync([])
        self.assertFalse((self.jobs / JOB / "agent-runs.json").exists())
        self.assertEqual(record["metrics_error"], "")
        self.assertEqual(self.group(record)["metrics"]["no-result"], [0, 0])

    def test_us2_10_untied_records_write_no_log(self):
        self.make_job()
        self.sync([run("other", "builder", [prompt("Job: none."), agent(1)])])
        self.assertFalse((self.jobs / JOB / "agent-runs.json").exists())

    def test_us2_10_without_h8_no_log_and_the_us1_note(self):
        self.make_job()
        adapter = FakeAdapter(capabilities=("H1",), fail=True)
        record = self.sync(adapter=adapter)
        self.assertFalse((self.jobs / JOB / "agent-runs.json").exists())
        self.assertEqual(record["metrics_error"], NO_RUN_RECORDS)
        self.assertEqual(record["cost_usd"], "n/a")
        self.assertEqual(self.group(record)["name"], "Factory")
        self.assertEqual(adapter.calls, [])

    def test_us2_10_without_h8_the_group_reads_the_existing_rows(self):
        old = {"id": "old", "agent": "builder", "model": None, "start": t(0),
               "required_file": "build.md", "file_first_try": False, "recovered": False,
               "end_kind": "handback", "denials": 0, "tool_errors": 2}
        log = json.dumps({"runs": [old]})
        self.make_job(files={"agent-runs.json": log})
        record = self.sync(adapter=FakeAdapter(capabilities=("H1",)))
        group = self.group(record)
        self.assertEqual(group["metrics"]["no-result"], [1, 1])
        self.assertEqual(group["breakdown"]["tool error builder/-"], 2)
        self.assertEqual((self.jobs / JOB / "agent-runs.json").read_text(encoding="utf-8"), log)

    # ---- US2.11: flaky passes ---------------------------------------------

    def test_us2_11_a_flaky_gate_record_counts_once_per_distinct_test(self):
        self.make_job(files={
            "round-1/checks.md": 'GATE: PASS\nCOMMIT: abc\nFLAKY: ["t1", "t1", "t2"]\n\nx\n',
        })
        group = self.group(self.sync())
        self.assertEqual(group["metrics"]["flaky passes"], 1)
        self.assertEqual((group["breakdown"]["flaky t1"], group["breakdown"]["flaky t2"]), (1, 1))

    def test_us2_11_a_flaky_merge_gate_record_adds_one(self):
        self.make_job(files={
            "round-1/checks.md": 'GATE: PASS\nCOMMIT: abc\nFLAKY: ["t1"]\n\nx\n',
            "round-2/merge-checks.md": 'GATE: PASS\nCOMMIT: def\nFLAKY: ["t1"]\n\nx\n',
        })
        group = self.group(self.sync())
        self.assertEqual(group["metrics"]["flaky passes"], 2)
        self.assertEqual(group["breakdown"]["flaky t1"], 2)
        self.assertEqual(group["metrics"]["gate fails"], [0, 1])

    def test_us2_11_other_flaky_headers_are_ignored(self):
        self.make_job(files={
            "round-1/checks.md": "GATE: PASS\nFLAKY: []\n\nx\n",
            "round-2/checks.md": "GATE: PASS\nFLAKY: not json\n\nx\n",
            "round-3/checks.md": "GATE: PASS\nFLAKY: [1]\n\nx\n",
        })
        group = self.group(self.sync())
        self.assertEqual(group["metrics"]["flaky passes"], 0)
        self.assertFalse([k for k in group["breakdown"] if k.startswith("flaky")])

    # ---- edge cases -------------------------------------------------------

    def test_edge_forward_slash_tie_and_sibling_folders(self):
        self.make_job()
        records = [
            run("mine", "builder", [self.spawn(), agent(1, text="done"),
                                    prompt(f"Please go on. {self.header()}", 2),
                                    prompt(f"{self.header(OTHER)} Go on.", 3),
                                    prompt(f"{self.header()} Go on.", 4), agent(5)]),
            run("sibling", "builder", [self.spawn(job=OTHER), agent(1)]),
            run("backslash", "builder", [prompt(self.spawn()["text"].replace("/", "\\")),
                                         agent(1)]),
        ]
        self.sync(records)
        rows = self.rows()
        self.assertEqual([row["id"] for row in rows], ["mine"])
        self.assertEqual(rows[0]["resumes"], 1)

    def test_edge_the_model_is_the_one_most_messages_used(self):
        self.make_job()
        messages = [self.spawn(), agent(1, model="model-c"), agent(2, model=None),
                    agent(3), agent(4), agent(5, model=None), agent(6)]
        self.assertEqual(self.row([run("m", "builder", messages)])["model"], "model-b")

    def test_edge_a_tie_goes_to_the_model_seen_first(self):
        self.make_job()
        messages = [self.spawn(), agent(1, model="model-c"), agent(2)]
        self.assertEqual(self.row([run("m", "builder", messages)])["model"], "model-c")

    def test_edge_no_model_is_null(self):
        self.make_job()
        messages = [self.spawn(), agent(1, model=None), agent(2, model=None)]
        self.assertIsNone(self.row([run("m", "builder", messages)])["model"])

    # ---- merge by run id ----------------------------------------------------

    def test_merge_keeps_rows_of_expired_runs_and_sorts_by_start(self):
        gone = {"id": "gone", "agent": "intake", "start": t(9), "custom": [1, 2]}
        replaced = {"id": "b1", "agent": "builder", "start": t(0), "tool_calls": 99}
        self.make_job(files={"agent-runs.json": json.dumps({"runs": [gone, replaced]})})
        later = run("a-later", "builder", [self.spawn(), agent(1)], start=3)
        self.sync([self.handback_only(), later])
        data = (self.jobs / JOB / "agent-runs.json").read_bytes()
        self.assertNotIn(b"\r\n", data)
        rows = json.loads(data)["runs"]
        self.assertEqual([row["id"] for row in rows], ["b1", "a-later", "gone"])
        self.assertEqual(rows[2], gone)
        self.assertEqual(rows[0]["tool_calls"], 0)

    # ---- FR-003 / FR-004: row fields ---------------------------------------

    def test_fr_003_row_fields(self):
        self.make_job()
        records = [
            run("builder", "builder", [
                self.spawn("Build round 3."),
                agent(1, calls=[call("c1", "read", path="x"), call("c2", "read", path="y")]),
                agent(2, calls=[call("c1", "read", path="x")]),
                agent(3, text="done")], start=1, end=4),
            run("intake", "intake", [prompt(f"{self.header()} Intake."), agent(1)]),
            run("spec", "spec-writer", [prompt(f"{self.header()} Spec."), agent(1)]),
            run("approver", "approver", [self.spawn("Final round: 2"), agent(1)]),
            run("reviewer", "reviewer-security", [self.spawn("Review round 2."), agent(1)]),
            run("no-round", "reviewer-code", [prompt(f"{self.header()} Review."), agent(1)]),
            run("other", "router", [self.spawn(), agent(1)]),
        ]
        self.sync(records)
        rows = {row["id"]: row for row in self.rows()}
        builder = rows["builder"]
        self.assertEqual(set(builder), ROW_KEYS)
        self.assertEqual((builder["agent"], builder["round"], builder["start"], builder["end"],
                          builder["tool_calls"], builder["required_file"]),
                         ("builder", 3, t(1), t(4), 2, "build.md"))
        expected = {"intake": (None, "intake.md"), "spec": (None, "spec.md"),
                    "approver": (2, "decision.md"),
                    "reviewer": (2, "round-2/review-security.md"),
                    "no-round": (None, None), "other": (1, None)}
        for run_id, (number, required) in expected.items():
            with self.subTest(run=run_id):
                self.assertEqual((rows[run_id]["round"], rows[run_id]["required_file"]),
                                 (number, required))
        for run_id in ("no-round", "other"):
            self.assertEqual((rows[run_id]["file_first_try"], rows[run_id]["recovered"]),
                             (None, None))

    # ---- machine time (issue #132) ------------------------------------------

    def test_machine_seconds_of_a_run_without_a_limit_error(self):
        self.make_job()
        self.assertEqual(self.row([self.saving_builder()])["machine_seconds"], 300.0)

    def test_machine_seconds_leave_out_a_mid_run_limit_wait(self):
        self.make_job()
        messages = [self.spawn(), agent(1, error="limit"),
                    prompt(f"{self.header()} Continue.", 3), agent(4, text="done")]
        row = self.row([run("w1", "builder", messages, start=0, end=5)])
        self.assertEqual(row["machine_seconds"], (5 - 0) * 60 - (3 - 1) * 60)

    def test_machine_seconds_keep_a_limit_error_with_no_later_message(self):
        self.make_job()
        messages = [self.spawn(), agent(1, text="working"), agent(2, error="limit")]
        row = self.row([run("w1", "builder", messages, finished=False, start=0, end=5)])
        self.assertEqual(row["machine_seconds"], 300.0)

    def test_machine_seconds_of_a_run_without_an_end_are_zero(self):
        self.make_job()
        record = run("w1", "builder", [self.spawn(), agent(1, text="done")])
        del record["end"]
        self.assertEqual(self.row([record])["machine_seconds"], 0)

    def test_sync_sets_the_machine_time_per_phase(self):
        older = {"id": "old", "agent": "builder", "start": t(10), "end": t(12)}
        checks = ("GATE: FAIL\nCOMMIT: abc\n\n## Summary\n"
                  "- Checks failed: exit 1 after 12.5 seconds.\n- Commit abc.\n\n"
                  "Attempts:\n- Rerun 1: exit 1 after 3.2 seconds: tests.t1\n"
                  "- Rerun 2: exit 0 after 1.1 seconds: tests.t1\n\n## checks.sh\n```\n"
                  "- Checks passed: exit 0 after 99.0 seconds.\n```\n")
        merge = ("GATE: PASS\nCOMMIT: def\n\n## Summary\n"
                 "- Checks passed: exit 0 after 10.0 seconds.\n")
        self.make_job(files={
            "agent-runs.json": json.dumps({"runs": [older]}),
            "round-1/checks.md": checks,
            "round-2/merge-checks.md": merge,
            "round-2/checks.md": "GATE: PASS\n\n- Checks passed: exit 0 after soon seconds.\n",
        })
        (self.jobs / JOB / "round-3").mkdir()
        (self.jobs / JOB / "round-3" / "checks.md").write_bytes(b"\xff\xfe not text")
        records = [
            run("in", "intake", [prompt(f"{self.header()} Intake."), agent(1)], start=0, end=1),
            run("sp", "spec-writer", [prompt(f"{self.header()} Spec."), agent(1)], start=1, end=3),
            self.reviewer("rv1", "code"),
            run("rv2", "reviewer-security", [self.spawn("Review round 1."), agent(2)],
                start=1, end=4),
            run("ap", "approver", [self.spawn("Final round: 1"), agent(1)], start=6, end=7),
            run("other", "router", [self.spawn(), agent(1)], start=0, end=1),
        ]
        record = self.sync(records)
        phases = record["machine_phases"]
        self.assertEqual(set(phases), PHASES)
        self.assertEqual(phases, {"intake": 60.0, "spec": 120.0, "build": 120.0,
                                  "gate": 26.8, "review": 480.0, "approve": 60.0})
        self.assertEqual(record["machine_seconds"], round(sum(phases.values()) + 60.0, 1))
        self.assertEqual(record["machine_seconds"], 926.8)

    def test_sync_with_no_runs_or_round_files_sets_zero(self):
        self.make_job()
        record = self.sync([])
        self.assertEqual(record["machine_seconds"], 0)
        self.assertEqual(record["machine_phases"], dict.fromkeys(PHASES, 0))

    def test_sync_without_run_records_reads_the_existing_rows(self):
        old = {"id": "old", "agent": "reviewer-code", "start": t(0), "end": t(5),
               "machine_seconds": 90.5}
        self.make_job(files={"agent-runs.json": json.dumps({"runs": [old]})})
        record = self.sync(adapter=FakeAdapter(capabilities=("H1",)))
        self.assertEqual(record["machine_seconds"], 90.5)
        self.assertEqual(record["machine_phases"]["review"], 90.5)

    # ---- FR-006: the Factory group ----------------------------------------

    def test_fr_006_every_metric_of_the_factory_group(self):
        self.make_job(files={
            "round-1/review-code.md": "VERDICT: CHANGES\n\nx\n",
            "round-1/review-security.md": "VERDICT: PASS\n\nx\n",
            "round-1/review-broken.md": "no verdict\n",
            "round-2/review-code.md": "VERDICT: PASS\n\nx\n",
            "round-1/checks.md": "GATE: FAIL\nCOMMIT: abc\n\nx\n",
            "round-2/checks.md": "GATE: PASS\nCOMMIT: def\n\nx\n",
            "feedback-1.md": "BY: someone\n\nx\n",
            "feedback-2.md": "BY: someone\n\nx\n",
        })
        records = [
            self.saving_builder(),
            self.reviewer(),
            run("in1", "intake", [prompt(f"{self.header()} Intake."), agent(1, error="limit")],
                finished=False),
        ]
        group = self.group(self.sync(records))
        self.assertEqual(group["metrics"], {
            "no-result": [2, 3],
            "recovered": [1, 2],
            "abnormal ends": 1,
            "changes asked": [1, 3],
            "verdict mismatch": 0,
            "denials": 0,
            "tool errors": 0,
            "looked at nothing": 0,
            "gate fails": [1, 2],
            "flaky passes": 0,
            "escapes": 2,
        })
        self.assertEqual(group["card"], ["no-result"])
        self.assertEqual(group["breakdown"], {
            "changes code": 1,
            "end limit": 1,
            "no-result intake/b": 1,
            "no-result reviewer-code/b": 1,
            "recovered reviewer-code/b": 1,
        })

    def test_fr_006_breakdown_keeps_the_top_20_keys_of_at_most_40_characters(self):
        long_name = "x" * 32
        files = {f"round-1/review-r{i:02d}.md": "VERDICT: CHANGES\n\nx\n" for i in range(25)}
        files["round-1/review-" + long_name + "A.md"] = "VERDICT: CHANGES\n\nx\n"
        files["round-1/review-" + long_name + "B.md"] = "VERDICT: CHANGES\n\nx\n"
        self.make_job(files=files)
        breakdown = self.group(self.sync())["breakdown"]
        expected = {"changes " + long_name: 2}
        expected.update({f"changes r{i:02d}": 1 for i in range(19)})
        self.assertEqual(breakdown, expected)
        self.assertEqual(list(breakdown)[0], "changes " + long_name)
        self.assertTrue(all(len(key) <= 40 for key in breakdown))

    # ---- FR-007: placement ------------------------------------------------

    def test_fr_007_the_factory_group_comes_after_the_project_groups(self):
        if factory_config.find_shell(os.environ.get("PATH", ""), os.name == "nt",
                                     os.environ.get("SystemRoot")) is None:
            self.skipTest("no bash on PATH to run the fixture metrics script")
        hooks = {"name": "Hooks", "metrics": {"runs": 3}}
        stale = {"name": "Factory", "metrics": {"stale": 1}}
        (self.dir / "factory" / "metrics.sh").write_bytes(
            f"printf '%s\\n' '{json.dumps({'groups': [hooks]})}'\n".encode("utf-8"))
        self.make_job(metrics={"groups": [stale]})
        groups = self.sync()["metrics"]["groups"]
        self.assertEqual([g["name"] for g in groups], ["Hooks", "Factory"])
        self.assertEqual(groups[0], hooks)
        self.assertNotIn("stale", groups[1]["metrics"])

    def test_fr_007_a_malformed_metrics_value_has_no_project_groups(self):
        self.make_job(metrics="broken")
        groups = self.sync()["metrics"]["groups"]
        self.assertEqual([g["name"] for g in groups], ["Factory"])

    # ---- FR-009: moves never read run records -------------------------------

    def test_fr_009_a_move_reads_no_run_records(self):
        self.make_job("spec", round=0, files={"spec.md": SPEC})
        adapter = FakeAdapter(fail=True)
        code, out, err = self.run_main("move", JOB, "build", adapter=adapter)
        self.assertEqual((code, out, err), (0, f"{JOB}: build (round 1)\n", ""))
        self.assertEqual(adapter.calls, [])
        self.assertNotIn("metrics", self.record())
        self.assertFalse((self.jobs / JOB / "agent-runs.json").exists())


class RunCopiesTest(RunsFixture):
    """Spec 008 User Story 4: trimmed copies of failing finished runs in runs/."""

    def copy_path(self, run_id):
        return self.jobs / JOB / "runs" / f"{run_id}.json"

    def saved(self, run_id):
        return json.loads(self.copy_path(run_id).read_bytes())

    def set_copies(self, value):
        self.local.write_text(json.dumps({"run_copies": value}), encoding="utf-8")

    def builder(self, run_id, start=0):
        return run(run_id, "builder", [
            self.spawn(),
            agent(1, calls=[call("c1", "write", path=self.path("build.md"))]),
            result("c1", 1),
            agent(2, text="done"),
        ], start=start, end=start + 2)

    def tool_error(self, run_id, finished=True, line="Error: exit code 1"):
        return run(run_id, "router", [
            self.spawn(),
            agent(1, calls=[call("c1", "shell", command="x")]),
            result("c1", 1, ok=False, line=line),
            agent(2, text="done"),
        ], finished=finished)

    def saving_reviewer(self, run_id, reviewer, reply):
        command = f"python3 -B factory/bin/factory_ledger.py review {JOB} {reviewer}"
        return run(run_id, f"reviewer-{reviewer}", [
            self.spawn("Review round 1."),
            agent(1, calls=[call("s1", "shell", command=command)]),
            result("s1", 1),
            agent(2, text=reply),
        ])

    def test_a_failing_finished_run_is_saved_and_a_clean_one_is_not(self):
        self.make_job()
        record = self.sync([self.builder("clean"), self.tool_error("broken")])
        self.assertEqual(record["metrics_error"], "")
        self.assertTrue(self.copy_path("broken").is_file())
        self.assertFalse(self.copy_path("clean").exists())
        self.assertEqual(sorted(p.name for p in (self.jobs / JOB / "runs").iterdir()),
                         ["broken.json"])

    def test_each_per_run_kind_is_saved(self):
        self.make_job(files={
            "round-1/checks.md": "GATE: FAIL\nCOMMIT: abc\n\nx\n",
            "round-1/review-code.md": "VERDICT: CHANGES\n\nx\n",
            "round-1/review-ux.md": "VERDICT: PASS\nLOOKED AT: nothing (no page)\n\nx\n",
        })
        records = [
            run("no-result", "intake", [prompt(f"{self.header()} Intake."), agent(1)]),
            run("abnormal", "router", [self.spawn(), agent(1, error="api-error")]),
            self.saving_reviewer("mismatch", "code", "VERDICT: PASS"),
            self.tool_error("denial", line=f"Error: {PHRASE}"),
            self.saving_reviewer("nothing", "ux", "VERDICT: PASS"),
            self.builder("b-early", start=0),
            self.builder("b-late", start=3),
            self.tool_error("unfinished", finished=False),
        ]
        self.sync(records)
        rows = {row["id"]: row for row in self.rows()}
        self.assertEqual(rows["denial"]["denials"], 1)
        self.assertIs(rows["mismatch"]["file_first_try"], True)
        self.assertIs(rows["nothing"]["file_first_try"], True)
        for run_id in ("no-result", "abnormal", "mismatch", "denial", "nothing", "b-late"):
            with self.subTest(run=run_id):
                self.assertTrue(self.copy_path(run_id).is_file())
        for run_id in ("b-early", "unfinished"):
            with self.subTest(run=run_id):
                self.assertFalse(self.copy_path(run_id).exists())

    def test_a_run_that_ends_on_a_usage_limit_only_is_not_saved(self):
        self.make_job()
        self.sync([run("limit", "router", [self.spawn(), agent(1, error="limit")]),
                   run("abnormal", "router", [self.spawn(), agent(1, error="api-error")])])
        rows = {row["id"]: row for row in self.rows()}
        self.assertEqual(rows["limit"]["end_kind"], "limit")
        self.assertFalse(self.copy_path("limit").exists())
        self.assertTrue(self.copy_path("abnormal").is_file())

    def test_a_copy_holds_only_the_listed_keys(self):
        self.make_job()
        spawn = dict(self.spawn(), extra="no")
        speaking = dict(agent(1, calls=[dict(call("c1", "shell", command="x"), input="no")]),
                        thinking="no", error="api-error")
        failed = dict(result("c1", 1, ok=False), output="FULL OUTPUT", is_error=True)
        self.sync([run("r1", "router", [spawn, speaking, failed, {"role": "other", "id": "o"}],
                       start=0, end=5)])
        data = self.copy_path("r1").read_bytes()
        self.assertNotIn(b"\r\n", data)
        self.assertNotIn(b"FULL OUTPUT", data)
        copy = json.loads(data)
        self.assertEqual(data.decode("utf-8"),
                         json.dumps(copy, indent=2, ensure_ascii=False) + "\n")
        self.assertEqual(list(copy), ["id", "agent", "start", "end", "finished",
                                      "cut_messages", "messages"])
        self.assertEqual((copy["id"], copy["agent"], copy["start"], copy["end"],
                          copy["finished"], copy["cut_messages"]),
                         ("r1", "router", t(0), t(5), True, 0))
        prompt_copy, agent_copy, tool_copy = copy["messages"]
        self.assertEqual(set(prompt_copy), {"id", "time", "role", "text"})
        self.assertEqual(set(agent_copy), {"id", "time", "role", "model", "usage", "error",
                                           "text", "tool_calls"})
        self.assertEqual(agent_copy["tool_calls"],
                         [{"id": "c1", "class": "shell", "name": "tool-shell", "command": "x"}])
        self.assertEqual(set(tool_copy), {"id", "time", "role", "call_id", "ok", "first_line"})

    def test_long_strings_are_cut_with_the_marker(self):
        self.make_job()
        self.set_copies({"prompt_chars": 10, "text_chars": 6})
        self.sync([run("r1", "router", [
            self.spawn(),
            agent(1, text="abcdefghij", calls=[call("c1", "shell", command="pytest -q")]),
            result("c1", 1, ok=False, line="Error: it broke"),
            agent(2, text="short"),
        ])])
        messages = self.saved("r1")["messages"]
        self.assertEqual(messages[0]["text"], self.spawn()["text"][:10] + " [cut]")
        self.assertEqual(messages[1]["text"], "abcdef [cut]")
        self.assertEqual(messages[1]["tool_calls"][0]["command"], "pytest [cut]")
        self.assertEqual(messages[1]["tool_calls"][0]["id"], "c1")
        self.assertEqual(messages[2]["first_line"], "Error: [cut]")
        self.assertEqual(messages[3]["text"], "short")

    def long_run(self):
        messages = [self.spawn(), agent(1, calls=[call("c1", "shell", command="x")]),
                    result("c1", 1, ok=False)]
        messages += [agent(2, text="y" * 100) for _ in range(30)]
        return run("long", "router", messages)

    def test_a_copy_over_the_file_cap_drops_trailing_messages(self):
        self.make_job()
        self.set_copies({"file_bytes": 1500})
        self.sync([self.long_run()])
        self.assertLessEqual(self.copy_path("long").stat().st_size, 1500)
        copy = self.saved("long")
        self.assertGreater(copy["cut_messages"], 0)
        self.assertGreater(len(copy["messages"]), 0)
        self.assertEqual(len(copy["messages"]) + copy["cut_messages"], 33)

    def test_a_copy_that_cannot_fit_is_not_saved(self):
        self.make_job()
        self.set_copies({"file_bytes": 50})
        record = self.sync([self.long_run()])
        self.assertFalse(self.copy_path("long").exists())
        self.assertEqual(record["metrics_error"],
                         "runs: long: not saved, over the file cap of 50 bytes")

    def test_a_copy_over_the_job_cap_is_not_saved(self):
        self.make_job(files={"runs/old.json": "x" * 1500, "runs/notes.txt": "y" * 2000})
        self.set_copies({"job_bytes": 2500})
        record = self.sync([self.tool_error("r1")])
        self.assertFalse(self.copy_path("r1").exists())
        self.assertEqual(record["metrics_error"],
                         "runs: r1: not saved, over the job cap of 2500 bytes")
        self.copy_path("old").unlink()
        record = self.sync([self.tool_error("r1")])
        self.assertTrue(self.copy_path("r1").is_file())
        self.assertEqual(record["metrics_error"], "")

    def test_a_saved_copy_is_never_rewritten(self):
        self.make_job()
        self.sync([self.tool_error("r1")])
        before = self.copy_path("r1").read_bytes()
        changed = self.tool_error("r1")
        changed["messages"].append(agent(3, text="later"))
        changed["end"] = t(9)
        self.sync([changed])
        self.assertEqual(self.copy_path("r1").read_bytes(), before)
        record = self.sync([])
        self.assertEqual(self.copy_path("r1").read_bytes(), before)
        self.assertEqual(record["metrics_error"], "")

    def test_a_write_failure_is_a_note_and_never_blocks_a_move(self):
        self.make_job("spec", round=0, files={"spec.md": SPEC, "runs": "a file"})
        code, out, err = self.run_main("sync", JOB,
                                       adapter=FakeAdapter([self.tool_error("r1")]))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(self.record()["metrics_error"].startswith("runs: r1: "),
                        self.record()["metrics_error"])
        code, out, err = self.run_main("move", JOB, "build", adapter=FakeAdapter(fail=True))
        self.assertEqual((code, out, err), (0, f"{JOB}: build (round 1)\n", ""))

    def test_a_failed_replace_leaves_no_partial_file(self):
        self.make_job()
        real = os.replace

        def replace(src, dst):
            if Path(dst).parent.name == "runs":
                raise OSError(28, "No space left on device")
            return real(src, dst)

        with mock.patch.object(factory_runs.os, "replace", side_effect=replace):
            record = self.sync([self.tool_error("r1")])
        self.assertEqual(record["metrics_error"], "runs: r1: No space left on device")
        self.assertEqual(list((self.jobs / JOB / "runs").iterdir()), [])

    def test_a_bad_setting_saves_nothing(self):
        cases = {
            '"x"': ("x", 'runs: run_copies must be an object, found "x"'),
            "zero": ({"text_chars": 0}, "runs: run_copies.text_chars must be a positive "
                                        "integer, found 0"),
            "text": ({"file_bytes": "x"}, 'runs: run_copies.file_bytes must be a positive '
                                          'integer, found "x"'),
        }
        for name, (value, note) in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.make_job()
                self.set_copies(value)
                adapter = FakeAdapter([self.tool_error("r1")], warnings=["w: unreadable"])
                record = self.sync(adapter=adapter)
                self.assertFalse((self.jobs / JOB / "runs").exists())
                self.assertEqual(record["metrics_error"],
                                 f"agent runs: 1 run record(s) could not be read: "
                                 f"w: unreadable; {note}")

    def looping(self, run_id, times):
        messages = [self.spawn()]
        for i in range(1, times + 1):
            messages += [agent(i, calls=[call(f"c{i}", "shell", command="pytest")]),
                         result(f"c{i}", i, ok=False)]
        messages.append(agent(times + 1, text="done"))
        return run(run_id, "builder", messages)

    def test_a_finished_run_at_the_loop_threshold_is_saved(self):
        self.make_job()
        record = self.sync([self.looping("loop", factory_runs.LOOP_THRESHOLD),
                            self.builder("clean")])
        rows = {row["id"]: row for row in self.rows()}
        self.assertEqual(rows["loop"]["loop_repeats"], factory_runs.LOOP_THRESHOLD)
        self.assertEqual(record["metrics_error"], "")
        self.assertTrue(self.copy_path("loop").is_file())
        self.assertFalse(self.copy_path("clean").exists())

    def test_fails_a_kind_decides_loop_by_the_threshold(self):
        folder = self.make_job()
        clean = {"required_file": None, "end_kind": "handback", "reply_verdict": None,
                 "denials": 0, "tool_errors": 0, "looked_at": None, "agent": "builder"}
        for repeats, threshold, fails in ((5, 5, True), (6, 5, True), (4, 5, False),
                                          (0, 5, False), (2, 2, True), (5, None, False),
                                          (True, 1, False), ("9", 1, False), (None, 1, False)):
            with self.subTest(repeats=repeats, threshold=threshold):
                row = dict(clean, loop_repeats=repeats)
                self.assertIs(factory_runs.fails_a_kind(folder, row, threshold), fails)
        self.assertIs(factory_runs.fails_a_kind(folder, clean, 1), False)

    def test_fails_a_kind_leaves_out_a_limit_end(self):
        folder = self.make_job()
        clean = {"required_file": None, "end_kind": "handback", "reply_verdict": None,
                 "denials": 0, "tool_errors": 0, "looked_at": None, "agent": "builder"}
        for end, fails in (("limit", False), ("api-error", True), ("interrupted", True)):
            with self.subTest(end=end):
                self.assertIs(factory_runs.fails_a_kind(folder, dict(clean, end_kind=end), 5),
                              fails)

    def test_a_bad_health_setting_is_a_note_and_other_copies_are_saved(self):
        cases = {
            "zero": ({"loop_threshold": 0},
                     "runs: health.loop_threshold must be a positive integer, found 0"),
            "text": ({"loop_threshold": "5"},
                     'runs: health.loop_threshold must be a positive integer, found "5"'),
            "bool": ({"loop_threshold": True},
                     "runs: health.loop_threshold must be a positive integer, found true"),
            "list": ([5], "runs: health must be an object, found [5]"),
        }
        for name, (value, note) in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.make_job()
                self.local.write_text(json.dumps({"health": value}), encoding="utf-8")
                record = self.sync([self.looping("loop", 5), self.tool_error("broken")])
                self.assertEqual(record["metrics_error"], note)
                self.assertTrue(self.copy_path("loop").is_file())
                self.assertTrue(self.copy_path("broken").is_file())

    def test_an_unsafe_run_id_is_not_saved(self):
        self.make_job()
        record = self.sync([self.tool_error("../x"), self.tool_error("..")])
        self.assertFalse((self.jobs / JOB / "x.json").exists())
        self.assertFalse((self.jobs / JOB / "runs").exists())
        self.assertEqual(record["metrics_error"], "runs: ..: not a safe file name; "
                                                  "runs: ../x: not a safe file name")


class DecisionRecordTest(unittest.TestCase):
    def test_adr_covers_the_agent_run_choices(self):
        path = ROOT / "docs" / "decisions" / "0030-agent-run-measurement.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("ADR 0027", "agent-runs.json", "end_kind", "hand-back", "sticky",
                       "metrics_error", "Factory", "denial_phrases"):
            self.assertIn(phrase, text)

    def test_agents_md_sync_line_names_the_log_and_the_group(self):
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if "factory_ledger.py sync" in line)
        self.assertIn("agent-run log", line)
        self.assertIn("Factory metrics group", line)


if __name__ == "__main__":
    unittest.main()
