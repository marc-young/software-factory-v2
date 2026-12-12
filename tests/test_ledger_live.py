"""Tests for the Ledger's running-agents snapshot and live command (spec 008 User Story 5).

Every test builds its job folders, configuration and hosts folder in a
temporary directory (test_ledger_runs.RunsFixture), passes a fake adapter that
returns fixture neutral run records and patches the Ledger's clock. No
host-format fixture, real host home, product jobs folder or forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import json
import unittest
from datetime import datetime
from unittest import mock

from tests.test_ledger_runs import JOB, OTHER, FakeAdapter, RunsFixture, call, prompt, run

import factory_ledger

NOW = "2026-11-30T10:30:00Z"
DEFAULTS = {"elapsed_seconds": 5400, "idle_seconds": 900}
SECOND = "%Y-%m-%dT%H:%M:%SZ"


def message(time, calls=()):
    return {"id": f"a-{time}", "time": time, "role": "agent", "usage": {}, "text": "",
            "tool_calls": list(calls)}


class LiveFixture(RunsFixture):
    def setUp(self):
        super().setUp()
        clock = mock.patch.object(factory_ledger, "utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def builder_name(self, job=JOB):
        return f"builder-{job}"

    def running(self, *names):
        return {"running": list(names), "live": list(names), "resumed": [], "cause": "spec"}

    def in_progress(self, run_id="b1", job=JOB, agent_type="builder", step="Build round 1.",
                    start="2026-11-30T10:00:00.123Z", finished=False):
        """An unfinished run: four tool calls, one id repeated, the last at 10:20:05.900."""
        return {"id": run_id, "agent": agent_type, "finished": finished, "start": start,
                "end": "2026-11-30T10:20:06.000Z", "messages": [
                    prompt(f"{self.header(job)} {step}"),
                    message("2026-11-30T10:01:00.500Z", [call("c1", "read"), call("c2", "read")]),
                    message("2026-11-30T10:05:00.000Z", [call("c2", "read")]),
                    message("2026-11-30T10:20:05.900Z", [call("c3", "shell")]),
                    message("2026-11-30T10:20:06.000Z"),
                ]}

    def sync_record(self, records=(), adapter=None):
        adapter = FakeAdapter(records) if adapter is None else adapter
        code, out, err = self.run_main("sync", JOB, adapter=adapter)
        self.assertEqual((code, err), (0, ""), out)
        return self.record()

    def set_stuck(self, value):
        self.local.write_text(json.dumps({"stuck_runs": value}), encoding="utf-8")


class SnapshotTest(LiveFixture):
    def test_an_in_progress_run_gives_its_entry(self):
        self.make_job(next=self.running(self.builder_name()))
        record = self.sync_record([self.in_progress()])
        self.assertEqual(record["running_agents"], {
            "taken_at": NOW,
            "stuck_after": DEFAULTS,
            "runs": [{"name": self.builder_name(), "agent": "builder", "round": 1, "run": "b1",
                      "start": "2026-11-30T10:00:00Z", "tool_calls": 3,
                      "last_tool_call": "2026-11-30T10:20:05Z"}],
        })
        entry = record["running_agents"]["runs"][0]
        elapsed = (datetime.strptime(record["running_agents"]["taken_at"], SECOND)
                   - datetime.strptime(entry["start"], SECOND)).total_seconds()
        self.assertEqual(elapsed, 1800)

    def test_a_run_without_a_tool_call_has_no_last_tool_call(self):
        self.make_job(next=self.running(self.builder_name()))
        quiet = run("b1", "builder", [self.spawn(), message("2026-11-30T10:01:00.000Z")],
                    finished=False)
        entry = self.sync_record([quiet])["running_agents"]["runs"][0]
        self.assertEqual((entry["tool_calls"], entry["last_tool_call"]), (0, None))

    def test_runs_that_do_not_match_give_no_entry(self):
        cases = {
            "finished": [self.in_progress(finished=True)],
            "another job": [self.in_progress(job=OTHER)],
            "another agent": [self.in_progress(agent_type="spec-writer")],
            "a start that does not parse": [self.in_progress(start="soon")],
        }
        for name, records in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.make_job(next=self.running(self.builder_name()))
                self.assertNotIn("running_agents", self.sync_record(records))

    def test_a_name_not_in_running_gives_no_entry(self):
        self.make_job(next=self.running())
        self.assertNotIn("running_agents", self.sync_record([self.in_progress()]))

    def test_the_latest_start_wins(self):
        self.make_job(next=self.running(self.builder_name()))
        older = self.in_progress("old", start="2026-11-30T09:00:00.000Z")
        newer = self.in_progress("new", start="2026-11-30T10:10:00.000Z")
        runs = self.sync_record([newer, older])["running_agents"]["runs"]
        self.assertEqual([(e["run"], e["start"]) for e in runs],
                         [("new", "2026-11-30T10:10:00Z")])

    def test_a_reviewer_matches_only_its_round(self):
        names = [f"reviewer-code-{JOB}-r2", f"reviewer-ux-{JOB}-r2"]
        self.make_job(stage="review", round=2, next=self.running(*names))
        code = self.in_progress("rc", agent_type="reviewer-code", step="Review round 2.")
        ux = self.in_progress("ru", agent_type="reviewer-ux", step="Review round 1.")
        code_, out, err = self.run_main("sync", JOB, adapter=FakeAdapter([code, ux]))
        self.assertEqual((code_, err), (0, ""))
        runs = self.record()["running_agents"]["runs"]
        self.assertEqual([(e["name"], e["agent"], e["round"], e["run"]) for e in runs],
                         [(names[0], "reviewer-code", 2, "rc")])

    def test_entries_follow_the_running_order(self):
        names = [f"reviewer-ux-{JOB}-r1", f"reviewer-code-{JOB}-r1"]
        self.make_job(stage="review", next=self.running(*names))
        records = [self.in_progress(r, agent_type=f"reviewer-{r}", step="Review round 1.")
                   for r in ("code", "ux")]
        self.run_main("sync", JOB, adapter=FakeAdapter(records))
        self.assertEqual([e["name"] for e in self.record()["running_agents"]["runs"]], names)

    def test_a_leftover_snapshot_is_cleared_when_no_agent_runs(self):
        leftover = {"taken_at": NOW, "stuck_after": DEFAULTS, "runs": [{"name": "x"}]}
        self.make_job(next=self.running(), running_agents=leftover)
        self.assertNotIn("running_agents", self.sync_record([self.in_progress()]))

    def test_a_leftover_snapshot_is_cleared_without_h8(self):
        leftover = {"taken_at": NOW, "stuck_after": DEFAULTS, "runs": [{"name": "x"}]}
        self.make_job(next=self.running(self.builder_name()), running_agents=leftover)
        adapter = FakeAdapter([self.in_progress()], capabilities=())
        self.assertNotIn("running_agents", self.sync_record(adapter=adapter))

    def test_a_snapshot_error_clears_it_and_is_a_note(self):
        leftover = {"taken_at": NOW, "stuck_after": DEFAULTS, "runs": [{"name": "x"}]}
        self.make_job(next=self.running(self.builder_name()), running_agents=leftover)
        with mock.patch.object(factory_ledger, "running_entries",
                               side_effect=ValueError("broken")):
            record = self.sync_record([self.in_progress()])
        self.assertNotIn("running_agents", record)
        self.assertEqual(record["metrics_error"], "live: ValueError: broken")


class SettingTest(LiveFixture):
    def test_the_defaults(self):
        self.make_job(next=self.running(self.builder_name()))
        record = self.sync_record([self.in_progress()])
        self.assertEqual(record["running_agents"]["stuck_after"], DEFAULTS)
        self.assertEqual(record["metrics_error"], "")

    def test_a_local_value(self):
        self.set_stuck({"idle_seconds": 60})
        self.make_job(next=self.running(self.builder_name()))
        record = self.sync_record([self.in_progress()])
        self.assertEqual(record["running_agents"]["stuck_after"],
                         {"elapsed_seconds": 5400, "idle_seconds": 60})
        self.assertEqual(record["metrics_error"], "")

    def test_a_bad_value_gives_the_defaults_and_a_note_last(self):
        cases = {
            '"x"': ("x", 'live: stuck_runs must be an object, found "x"'),
            "zero": ({"elapsed_seconds": 0}, "live: stuck_runs.elapsed_seconds must be a "
                                             "positive integer, found 0"),
            "text": ({"elapsed_seconds": 60, "idle_seconds": "x"},
                     'live: stuck_runs.idle_seconds must be a positive integer, found "x"'),
            "bool": ({"idle_seconds": True}, "live: stuck_runs.idle_seconds must be a "
                                             "positive integer, found true"),
        }
        for name, (value, note) in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.set_stuck(value)
                self.make_job(next=self.running(self.builder_name()))
                adapter = FakeAdapter([self.in_progress()], warnings=["w: unreadable"])
                record = self.sync_record(adapter=adapter)
                self.assertEqual(record["running_agents"]["stuck_after"], DEFAULTS)
                self.assertEqual(record["metrics_error"],
                                 f"agent runs: 1 run record(s) could not be read: "
                                 f"w: unreadable; {note}")


class LiveCommandTest(LiveFixture):
    def jobs_with_runs(self):
        """A running build job, a running review job of issue 3 and a merged job."""
        self.make_job(next=self.running(self.builder_name()))
        review = "003-c"
        self.make_job(stage="review", job=review, issue=3,
                      next=self.running(f"reviewer-code-{review}-r1"))
        self.make_job(stage="merged", job="002-b", next=self.running("builder-002-b"))
        records = [self.in_progress(),
                   self.in_progress("rc", job=review, agent_type="reviewer-code",
                                    step="Review round 1."),
                   self.in_progress("m", job="002-b")]
        return FakeAdapter(records)

    def saved(self, job):
        return json.loads((self.jobs / job / "job.json").read_bytes())

    def test_every_unfinished_job_is_refreshed(self):
        adapter = self.jobs_with_runs()
        before = {job: self.saved(job) for job in (JOB, "002-b", "003-c")}
        code, out, err = self.run_main("live", adapter=adapter)
        self.assertEqual((code, out, err), (0, f"{JOB}: 1 running\n003-c: 1 running\n", ""))
        self.assertEqual(len(adapter.calls), 1)
        for job in (JOB, "003-c"):
            record = self.saved(job)
            self.assertEqual(len(record.pop("running_agents")["runs"]), 1)
            self.assertEqual(record, before[job])
        self.assertEqual(self.saved("002-b"), before["002-b"])
        self.assertEqual(self.saved(JOB)["metrics_error"], "stale")

    def test_only_the_named_jobs_are_refreshed_in_id_order(self):
        adapter = self.jobs_with_runs()
        code, out, err = self.run_main("live", "3", "002-b", adapter=adapter)
        self.assertEqual((code, out, err), (0, "002-b: 1 running\n003-c: 1 running\n", ""))
        self.assertNotIn("running_agents", self.saved(JOB))
        self.assertIn("running_agents", self.saved("002-b"))

    def test_a_job_with_nothing_running_is_cleared(self):
        leftover = {"taken_at": NOW, "stuck_after": DEFAULTS, "runs": [{"name": "x"}]}
        self.make_job(next=self.running(), running_agents=leftover)
        code, out, err = self.run_main("live", JOB, adapter=FakeAdapter([self.in_progress()]))
        self.assertEqual((code, out, err), (0, f"{JOB}: 0 running\n", ""))
        self.assertNotIn("running_agents", self.saved(JOB))

    def test_an_unknown_job_saves_nothing(self):
        adapter = self.jobs_with_runs()
        before = self.saved(JOB)
        code, out, err = self.run_main("live", JOB, "nope", adapter=adapter)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("no job nope", err)
        self.assertEqual(self.saved(JOB), before)

    def test_a_bad_setting_is_one_stderr_note_and_exit_0(self):
        adapter = self.jobs_with_runs()
        self.set_stuck("x")
        code, out, err = self.run_main("live", adapter=adapter)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"{JOB}: 1 running\n003-c: 1 running\n")
        self.assertEqual(err, 'factory_ledger: live: stuck_runs must be an object, found "x"\n')
        self.assertEqual(self.saved(JOB)["running_agents"]["stuck_after"], DEFAULTS)
        self.assertEqual(self.saved(JOB)["metrics_error"], "stale")

    def test_a_config_error_is_one_line_and_exit_1(self):
        self.make_job()
        self.local.write_text("{", encoding="utf-8")
        code, out, err = self.run_main("live", adapter=FakeAdapter())
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith("factory_ledger: "), err)

    def test_help_lists_the_arguments(self):
        code, out, err = self.run_main("live", "--help", adapter=FakeAdapter())
        self.assertEqual((code, err), (0, ""))
        self.assertIn("job", out)
        self.assertIn("every unfinished job", out)


if __name__ == "__main__":
    unittest.main()
