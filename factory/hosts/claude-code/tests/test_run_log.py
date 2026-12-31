"""Conformance tests for the Claude Code run-log translator (spec 024 US2).

Each fixture case in fixtures/<case>/ holds raw host records (handwritten,
synthetic) and expected.json, the neutral records and warnings they must give.
The tests copy a case into a temporary host home and never read the real one.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ADAPTER_DIR = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ADAPTER_DIR.parent.parent / "bin"))

import factory_hosts
import factory_ledger

ADAPTER = factory_hosts.load_adapter(ADAPTER_DIR.name)


def key(project):
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(project).resolve()))


def expected(case):
    return json.loads((FIXTURES / case / "expected.json").read_text(encoding="utf-8"))


MARKER = "RUN 20261201-100000"


def _entry(kind, clock, message):
    return {"type": kind, "uuid": f"u-{clock}", "timestamp": f"2026-12-01T{clock}.000Z", "message": message}


def prompt_entry(clock, text):
    return _entry("user", clock, {"content": text})


def result_entry(clock, content):
    block = {"type": "tool_result", "tool_use_id": "toolu_1", "content": content}
    return _entry("user", clock, {"content": [block]})


def agent_entry(clock, text):
    usage = {"input_tokens": 1, "output_tokens": 1}
    message = {"id": f"msg-{clock}", "model": "m", "usage": usage, "content": text}
    return _entry("assistant", clock, message)


def write_transcript(host, name, entries):
    path = host.home / "projects" / key(host.project) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8", newline="\n")


class HostHome:
    """A temporary host home and a temporary project, with fixture cases copied in."""

    def __init__(self, test):
        self.home = Path(test.enter(tempfile.TemporaryDirectory()))
        self.project = Path(test.enter(tempfile.TemporaryDirectory())).resolve()

    def add(self, case, project=None):
        project = self.project if project is None else project
        shutil.copytree(FIXTURES / case / "project", self.home / "projects" / key(project), dirs_exist_ok=True)
        other = FIXTURES / case / "other-project"
        if other.is_dir():
            shutil.copytree(other, self.home / "projects" / key(self.project.parent / "other-project"))
        return self

    def read(self):
        return ADAPTER.read_run_log(self.project, {"CLAUDE_CONFIG_DIR": str(self.home)})

    def session(self, marker):
        return ADAPTER.read_session(self.project, marker, {"CLAUDE_CONFIG_DIR": str(self.home)})


class TestCase(unittest.TestCase):
    def enter(self, cm):
        # Like TestCase.enterContext, which needs Python 3.11; the stack allows 3.10.
        result = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        return result

    def assert_case(self, case):
        records, warnings = HostHome(self).add(case).read()
        want = expected(case)
        self.assertEqual(records, want["records"])
        self.assertEqual(len(warnings), len(want["warnings"]), warnings)
        for warning, name in zip(warnings, want["warnings"]):
            self.assertNotIn("\n", warning)
            self.assertIn(name, warning)
        return records


class RunLogTest(TestCase):
    def test_us2_1_each_run_of_the_project_becomes_one_record(self):
        records = self.assert_case("two-runs")
        self.assertEqual([r["id"] for r in records], ["b2", "a1"])
        classes = {c["class"] for r in records for m in r["messages"] for c in m.get("tool_calls", [])}
        self.assertEqual(classes, {"read", "search", "shell", "edit", "write", "agent", "message", None})

    def test_us2_2_repeated_message_id_becomes_one_message(self):
        records = self.assert_case("streamed")
        agents = [m for m in records[0]["messages"] if m["role"] == "agent"]
        self.assertEqual([m["id"] for m in agents], ["msg_s1_1", "msg_s1_2", "msg_s1_3"])
        self.assertEqual(agents[0]["text"], "Checking two files.")
        self.assertEqual([c["id"] for c in agents[0]["tool_calls"]], ["toolu_1", "toolu_2"])
        self.assertEqual(agents[0]["usage"]["output"], 30)
        self.assertEqual([c["id"] for c in agents[1]["tool_calls"]], ["toolu_3"])

    def test_us2_3_synthetic_message_has_no_model_and_no_usage(self):
        records = self.assert_case("synthetic")
        message = records[0]["messages"][-1]
        self.assertEqual(message["role"], "agent")
        self.assertNotIn("model", message)
        self.assertNotIn("usage", message)

    def test_us2_4_wrapper_is_removed_from_later_prompt(self):
        records = self.assert_case("wrapped-prompt")
        prompts = [m for m in records[0]["messages"] if m["role"] == "prompt"]
        self.assertTrue(prompts[1]["text"].startswith("Job: 001-x."))

    def test_us2_5_usage_limit_error_ends_with_limit(self):
        records = self.assert_case("limit-error")
        for record in records:
            self.assertEqual(record["messages"][-1]["error"], "limit")
            self.assertFalse(record["finished"])
        self.assertNotIn("error", records[0]["messages"][1])

    def test_us2_5_other_api_error_ends_with_api_error(self):
        records = self.assert_case("api-error")
        self.assertEqual(records[0]["messages"][-1]["error"], "api-error")
        self.assertNotIn("error", records[0]["messages"][1])

    def test_us2_6_invalid_json_line_is_one_warning(self):
        self.assert_case("bad-json")

    def test_us2_6_missing_meta_file_is_one_warning(self):
        self.assert_case("no-meta")

    def test_us2_6_meta_without_agent_type_is_one_warning(self):
        self.assert_case("no-agent-type")

    def test_us2_6_entry_of_unexpected_shape_is_one_warning(self):
        self.assert_case("bad-shape")

    def test_us2_8_override_home_is_the_only_home_read(self):
        override = HostHome(self).add("synthetic")
        user_home = Path(self.enter(tempfile.TemporaryDirectory()))
        default_home = user_home / ".claude"
        shutil.copytree(FIXTURES / "wrapped-prompt" / "project", default_home / "projects" / key(override.project))
        env = {"CLAUDE_CONFIG_DIR": str(override.home), "HOME": str(user_home), "USERPROFILE": str(user_home)}
        records, warnings = ADAPTER.read_run_log(override.project, env)
        self.assertEqual(records, expected("synthetic")["records"])
        self.assertEqual(warnings, [])
        env.pop("CLAUDE_CONFIG_DIR")
        records, warnings = ADAPTER.read_run_log(override.project, env)
        self.assertEqual(records, expected("wrapped-prompt")["records"])

    def test_project_without_runs_gives_no_records(self):
        self.assertEqual(HostHome(self).read(), ([], []))

    def test_run_records_dir_is_the_folder_read_run_log_reads(self):
        host = HostHome(self).add("synthetic")
        env = {"CLAUDE_CONFIG_DIR": str(host.home)}
        folder = ADAPTER.run_records_dir(host.project, env)
        self.assertEqual(folder, host.home / "projects" / key(host.project))
        self.assertEqual(factory_hosts.run_records_location(ADAPTER, host.project, env), folder)
        self.assertEqual(ADAPTER.read_run_log(host.project, env)[0], expected("synthetic")["records"])
        shutil.rmtree(folder)
        self.assertEqual(ADAPTER.read_run_log(host.project, env), ([], []))

    def test_project_key_replaces_every_non_alphanumeric(self):
        module = sys.modules[ADAPTER.read_run_log.__module__]
        if os.name == "nt":
            self.assertEqual(module.project_key("C:\\Repos\\x-y"), "C--Repos-x-y")
        else:
            self.assertEqual(module.project_key("/home/u/my.repo"), "-home-u-my-repo")


class StartTest(TestCase):
    """A record starts at its first prompt (spec 024 FR-006)."""

    def test_entries_before_the_first_prompt_do_not_move_start_earlier(self):
        record = self.assert_case("early-attachment")[0]
        self.assertEqual(record["start"], record["messages"][0]["time"])
        self.assertEqual(record["end"], record["messages"][-1]["time"])

    def test_a_transcript_beginning_with_its_prompt_starts_there(self):
        record = self.assert_case("synthetic")[0]
        self.assertEqual(record["start"], "2026-11-30T12:00:00.000Z")

    def test_a_resumed_run_starts_at_its_first_prompt(self):
        record = self.assert_case("resumed-run")[0]
        prompts = [m for m in record["messages"] if m["role"] == "prompt"]
        self.assertEqual(len(prompts), 2)
        self.assertEqual(record["start"], prompts[0]["time"])

    def test_a_record_without_a_prompt_starts_at_the_first_timestamp(self):
        record = self.assert_case("no-prompt")[0]
        self.assertEqual([m["role"] for m in record["messages"]], ["agent"])
        self.assertEqual(record["start"], "2026-12-01T12:00:00.000Z")

    def test_sync_corrects_a_saved_early_start_and_the_machine_time(self):
        host = HostHome(self).add("sync-early-start")
        job = host.project / "factory" / "jobs" / "001-x"
        job.mkdir(parents=True)
        env = {"CLAUDE_CONFIG_DIR": str(host.home)}
        transcript = ADAPTER.run_records_dir(host.project, env) / "sess-13" / "subagents" / "agent-k1.jsonl"
        text = transcript.read_text(encoding="utf-8").replace("{job_folder}", job.as_posix())
        transcript.write_text(text, encoding="utf-8", newline="\n")
        phases = {"intake": 0.0, "spec": 0.0, "build": 630.0, "gate": 0.0, "review": 0.0, "approve": 0.0}
        record = {"id": "001-x", "issue": 1, "title": "x", "stage": "build", "round": 1,
                  "machine_seconds": 630.0, "machine_phases": phases}
        row = {"id": "k1", "agent": "builder", "round": 1, "start": "2026-12-01T12:50:00.000Z",
               "end": "2026-12-01T13:00:30.000Z", "machine_seconds": 630.0}
        (job / "job.json").write_text(json.dumps(record), encoding="utf-8", newline="\n")
        (job / "agent-runs.json").write_text(json.dumps({"runs": [row]}), encoding="utf-8", newline="\n")

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env):
            code = factory_ledger.main(
                ["sync", "001-x"], jobs_dir=job.parent, shipped_path=ADAPTER_DIR.parent.parent / "config.json",
                local_path=host.project / "factory" / "config.local.json", adapter=ADAPTER, out=out, err=err)

        self.assertEqual((code, err.getvalue()), (0, ""))
        [saved] = json.loads((job / "agent-runs.json").read_text(encoding="utf-8"))["runs"]
        self.assertEqual(saved["start"], "2026-12-01T13:00:00.000Z")
        self.assertEqual(saved["machine_seconds"], 30.0)
        record = json.loads((job / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(record["machine_seconds"], 30.0)
        self.assertEqual(record["machine_phases"], {**phases, "build": 30.0})


class SessionTest(TestCase):
    """The orchestrator's own record: the main session holding the marker line (spec 024 US2)."""

    def assert_session(self, case):
        want = expected(f"sessions/{case}")
        record, warnings = HostHome(self).add(f"sessions/{case}").session(want["marker"])
        self.assertEqual(record, want["record"])
        self.assertEqual(len(warnings), len(want["warnings"]), warnings)
        for warning, name in zip(warnings, want["warnings"]):
            self.assertNotIn("\n", warning)
            self.assertIn(name, warning)
        return record

    def test_found_is_the_main_session_holding_the_marker(self):
        record = self.assert_session("found")
        self.assertEqual(record["id"], "sess-a")
        self.assertIsNone(record["agent"])
        agents = [m for m in record["messages"] if m["role"] == "agent"]
        self.assertEqual([m["id"] for m in agents], ["msg_o_1", "msg_o_2", "msg_o_3"])
        self.assertEqual(agents[0]["usage"]["output"], 40)
        self.assertNotIn("model", agents[-1])

    def test_missing_marker_gives_no_record_and_no_warning(self):
        self.assertIsNone(self.assert_session("missing"))

    def test_unparseable_session_holding_the_marker_is_one_warning(self):
        self.assertIsNone(self.assert_session("bad"))

    def test_marker_only_in_a_subagent_transcript_is_not_found(self):
        host = HostHome(self).add("sessions/found")
        (ADAPTER.run_records_dir(host.project, {"CLAUDE_CONFIG_DIR": str(host.home)}) / "sess-a.jsonl").unlink()
        self.assertEqual(host.session("RUN 20261201-100000"), (None, []))

    def test_marker_must_be_a_whole_first_line(self):
        host = HostHome(self).add("sessions/found")
        self.assertEqual(host.session("RUN 20261201-10000"), (None, []))

    def test_run_log_never_includes_a_main_session(self):
        records, warnings = HostHome(self).add("sessions/found").read()
        self.assertEqual(warnings, [])
        self.assertEqual([r["id"] for r in records], ["m1"])
        self.assertEqual(records[0]["agent"], "builder")

    def test_project_without_sessions_gives_no_record(self):
        self.assertEqual(HostHome(self).session("RUN 20261201-100000"), (None, []))

    def test_marker_on_the_first_line_of_a_tool_result_is_found(self):
        host = HostHome(self)
        write_transcript(host, "sess-a.jsonl", [result_entry("10:00:00", f"{MARKER}\nmore output")])
        record, warnings = host.session(MARKER)
        self.assertEqual((record["id"], warnings), ("sess-a", []))

    def test_marker_on_a_later_line_of_a_tool_result_is_found(self):
        host = HostHome(self)
        content = [{"type": "text", "text": "pulled\r\n"}, {"type": "text", "text": f"{MARKER}\r\ndone"}]
        write_transcript(host, "sess-a.jsonl", [result_entry("10:00:00", content)])
        record, warnings = host.session(MARKER)
        self.assertEqual((record["id"], warnings), ("sess-a", []))
        self.assertEqual(record["messages"], [{"id": "toolu_1", "time": "2026-12-01T10:00:00.000Z",
                                               "role": "tool", "call_id": "toolu_1", "ok": True,
                                               "first_line": "pulled"}])

    def test_marker_inside_other_text_on_a_line_is_not_found(self):
        host = HostHome(self)
        text = f"ok\n{MARKER}: cost 1.00 USD, peak context 5 tokens\nsaw {MARKER}\n {MARKER}"
        write_transcript(host, "sess-a.jsonl", [result_entry("10:00:00", text)])
        self.assertEqual(host.session(MARKER), (None, []))

    def test_marker_only_in_a_prompt_is_not_found(self):
        host = HostHome(self)
        write_transcript(host, "sess-a.jsonl", [prompt_entry("10:00:00", MARKER)])
        self.assertEqual(host.session(MARKER), (None, []))

    def test_marker_only_in_an_agent_message_is_not_found(self):
        host = HostHome(self)
        write_transcript(host, "sess-a.jsonl", [agent_entry("10:00:00", MARKER)])
        self.assertEqual(host.session(MARKER), (None, []))

    def test_marker_only_in_a_subagent_tool_result_is_not_found(self):
        host = HostHome(self)
        write_transcript(host, "sess-a.jsonl", [prompt_entry("10:00:00", "go")])
        write_transcript(host, "sess-a/subagents/agent-m1.jsonl", [result_entry("10:00:01", MARKER)])
        self.assertEqual(host.session(MARKER), (None, []))

    def test_earliest_matching_tool_result_wins_over_path_order(self):
        host = HostHome(self)
        # sess-a starts first, but its matching result is the later one.
        write_transcript(host, "sess-a.jsonl", [prompt_entry("09:00:00", "go"),
                                                result_entry("11:00:00", f"log\n{MARKER}")])
        write_transcript(host, "sess-b.jsonl", [result_entry("10:00:00", f"log\n{MARKER}"),
                                                result_entry("12:00:00", MARKER)])
        record, warnings = host.session(MARKER)
        self.assertEqual((record["id"], warnings), ("sess-b", []))


class DeclarationsTest(unittest.TestCase):
    def test_declarations_have_exactly_the_listed_values(self):
        d = ADAPTER.declarations
        self.assertEqual(ADAPTER.name, "claude-code")
        self.assertEqual(d["name"], "claude-code")
        self.assertEqual(ADAPTER.capabilities, frozenset(f"H{n}" for n in range(1, 14)))
        self.assertEqual(d["usage_categories"], ["input", "output", "cache_write_5m", "cache_write_1h", "cache_read"])
        self.assertEqual(d["tool_classes"], {
            "Read": "read",
            "Grep": "search", "Glob": "search",
            "Bash": "shell", "PowerShell": "shell",
            "Edit": "edit", "NotebookEdit": "edit",
            "Write": "write",
            "Agent": "agent", "Task": "agent",
            "SendMessage": "message", "SubagentHandback": "message",
        })
        self.assertEqual(d["host_home"], {"env": "CLAUDE_CONFIG_DIR", "default": "~/.claude"})
        self.assertEqual(d["run_records"]["folder"], "projects/{project_key}")
        self.assertEqual(d["run_records"]["transcripts"], "*/subagents/agent-*.jsonl")
        self.assertEqual(d["run_records"]["meta"], "agent-{id}.meta.json")
        self.assertEqual(d["run_records"]["sessions"], "*.jsonl")

    def test_headless_command_is_print_mode_without_permission_flags(self):
        # 024 FR-004 and 026 FR-002: print mode, and nothing that skips or loosens permissions.
        self.assertEqual(ADAPTER.declarations["headless"], ["claude", "-p", "{prompt}"])
        command = factory_hosts.headless_command(ADAPTER, "/factory run")
        self.assertEqual(command, ["claude", "-p", "/factory run"])
        for word in command:
            with self.subTest(word=word):
                self.assertNotIn("permission", word.lower())
                self.assertNotIn("skip", word.lower())

    def test_fr004_guide_files_and_concurrent_subagent_limit(self):
        self.assertEqual(ADAPTER.declarations["guide_files"], ["AGENTS.md", "CLAUDE.md"])
        self.assertEqual(ADAPTER.declarations["max_concurrent_subagents"], 10)

    def test_fr004_host_terms_hold_the_vendor_host_models_and_host_tools(self):
        # 024 US5.2: the host-terms check reads these; plain words like Read or Bash stay out.
        terms = {term.casefold() for term in ADAPTER.declarations["host_terms"]}
        config = json.loads((ADAPTER_DIR.parent.parent / "config.json").read_text(encoding="utf-8"))
        families = {factory_hosts.short_name(ADAPTER, model_id) for model_id in config["prices_usd_per_mtok"]}
        for term in ({"anthropic", "claude", "sendmessage", "notebookedit", "subagenthandback", "croncreate",
                      "cronlist", "crondelete"} | set(config["models"].values()) | families):
            with self.subTest(term=term):
                self.assertIn(term.casefold(), terms)
        for word in ("read", "write", "edit", "glob", "grep", "task", "agent", "bash"):
            with self.subTest(word=word):
                self.assertNotIn(word, terms)

    def test_denial_phrases_are_a_non_empty_list_of_non_empty_strings(self):
        phrases = ADAPTER.declarations["denial_phrases"]
        self.assertIsInstance(phrases, list)
        self.assertTrue(phrases)
        for phrase in phrases:
            self.assertIsInstance(phrase, str)
            self.assertTrue(phrase.strip(), phrases)


if __name__ == "__main__":
    unittest.main()
