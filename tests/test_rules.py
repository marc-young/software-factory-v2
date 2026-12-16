"""Tests for the rules report: applied local rules against their predictions (spec 020).

Every test gets a temporary git repository (its first commit built once per
class and copied into each test's folder, see tests/repo_template.py) with
committed rule markers (committer times set through GIT_COMMITTER_DATE),
diagnoses, job folders with agent-run logs and round files, a configuration,
an adapter folder and a fake adapter. Nothing touches the product's jobs folder, the host's run records or
the forge.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_diagnosis
import factory_forge
import factory_health
from tests.repo_template import from_template, no_maintenance
from tests.test_health import CONFIG, HOST, FakeAdapter, FakeForge, row

T = "2026-11-10T12:00:00+00:00"
BEFORE = "2026-11-09T12:00:00Z"
AFTER = "2026-11-11T12:00:00Z"
WHO = "builder/large"


def marker(rule):
    return f"<!-- factory-rule: {rule} -->"


def prediction(who=WHO, kind="denials", target="0.25", n=4, rate="0.400"):
    return f"`{who} {kind}`: 4/10 ({rate}) now, target {target}, over {n} runs."


class RulesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        from_template(self, self.make_repos)
        self.jobs = self.root / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        self.count = 0

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
        """The project repository with its first commit."""
        self.root = self.dir / "project"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            self.git("config", key, value)
        no_maintenance(self.root)
        (self.root / "README.md").write_bytes(b"readme\n")
        self.commit("start", "2026-11-01T00:00:00+00:00", "README.md")

    def git(self, *args, when=None, root=None):
        env = dict(os.environ)
        if when is not None:
            env["GIT_COMMITTER_DATE"] = when
            env["GIT_AUTHOR_DATE"] = when
        done = subprocess.run(["git", "-C", str(root or self.root)] + list(args),
                              capture_output=True, env=env)
        if done.returncode != 0:
            raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
        return done.stdout.decode("utf-8", "replace").strip()

    def commit(self, message, when, *paths):
        self.git("add", "--", *paths)
        self.git("commit", "-q", "-m", message, when=when)

    def local_file(self, name, text):
        path = self.root / "factory" / "local" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return f"factory/local/{name}"

    def add_rule(self, rule, when=T, name="builder.md"):
        """Append the rule's marker to factory/local/<name> and commit it at `when`."""
        path = self.root / "factory" / "local" / name
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        target = self.local_file(name, old + f"{marker(rule)}\nRun the checks.\n")
        if when is not None:
            self.commit(f"Local rule: {rule}", when, target)

    def diagnosis(self, rule, line=None, pattern=f"{WHO} denials", fix="yes", local="x\n"):
        folder = self.root / "factory" / "health" / "diagnoses"
        folder.mkdir(parents=True, exist_ok=True)
        text = (f"PATTERN: {pattern}\nJOBS: 001,002\nFIX: {fix}\nSCOPE: project\n\n"
                f"## Summary\n- Denials.\n\n## Prediction\n"
                f"{prediction() if line is None else line}\n\n## Local change\n{local}")
        (folder / f"{rule}.md").write_bytes(text.encode("utf-8"))

    def rule(self, rule="r1", line=None, pattern=f"{WHO} denials", when=T, local="x\n"):
        self.diagnosis(rule, line, pattern, local=local)
        self.add_rule(rule, when)

    def job(self, rows=(), started_at=BEFORE, gates=None, feedback=False, name=None):
        self.count += 1
        folder = self.jobs / (name or f"{self.count:03d}-job")
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps(
            {"id": folder.name, "issue": self.count, "stage": "build",
             "started_at": started_at}), encoding="utf-8")
        (folder / "agent-runs.json").write_text(json.dumps({"runs": list(rows)}),
                                                encoding="utf-8")
        for number, gate in (gates or {}).items():
            (folder / f"round-{number}").mkdir()
            (folder / f"round-{number}" / "checks.md").write_text(
                f"GATE: {gate}\n\n## Checks\n", encoding="utf-8")
        if feedback:
            (folder / "feedback-1.md").write_text("Please fix.\n", encoding="utf-8")
        return folder

    def denial_jobs(self, *starts):
        """One job per (start, denied) pair, each with one builder/large run."""
        for start, denied in starts:
            self.job([row(start=start, denials=1 if denied else 0)])

    def run_tool(self, *argv, root=None, forge=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_diagnosis.main(
            list(argv), root=self.root if root is None else root, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts,
            forge=FakeForge(fail=True) if forge is None else forge, stdin=io.StringIO(""),
            out=out, err=err, adapter=FakeAdapter())
        return code, out.getvalue(), err.getvalue()

    def lines(self, **kwargs):
        code, out, err = self.run_tool("rules", **kwargs)
        self.assertEqual((code, err), (0, ""))
        return out.splitlines()

    def refused(self, *argv, code=1, **kwargs):
        got, out, err = self.run_tool(*argv, **kwargs)
        self.assertEqual(got, code, err)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("factory_diagnosis: "), err)
        return lines[0]

    # ---- US1.1 -----------------------------------------------------------

    def test_us1_1_counts_every_job_but_only_activity_after_t(self):
        self.local.write_text(json.dumps({"health": {"window": 2}}), encoding="utf-8")
        self.rule("r1", prediction(kind="gate-fail", target="0.1", n=5),
                  f"{WHO} gate-fail")
        self.job([row(start=BEFORE)], gates={1: "FAIL"})
        self.job([row(start="2026-11-10T12:00:00Z")], gates={1: "FAIL"})
        self.job([row(start=AFTER)], gates={1: "FAIL"})
        for _ in range(4):
            self.job([row(start=AFTER)], gates={1: "PASS"})
        self.assertEqual(self.lines(), [
            "RULE  r1  builder/large gate-fail  0.400 -> 0.200 (1/5)  target 0.100  missed"])

    # ---- US1.2 -----------------------------------------------------------

    def status(self, *starts):
        shutil.rmtree(self.jobs)
        self.jobs.mkdir()
        self.denial_jobs(*starts)
        return self.lines()[0]

    def test_us1_2_status(self):
        self.rule("r1")
        cases = {
            "rate equal to target": ([True, False, False, False],
                                     "0.400 -> 0.250 (1/4)  target 0.250  ok"),
            "rate above target": ([True, True, False, False],
                                  "0.400 -> 0.500 (2/4)  target 0.250  missed"),
            "n - 1 runs": ([False, False, False],
                           "0.400 -> 0.000 (0/3)  target 0.250  too-few-runs"),
            "no runs after T": ([], "0.400 -> - (0/0)  target 0.250  too-few-runs"),
        }
        for case, (denied, expected) in cases.items():
            with self.subTest(case=case):
                starts = [(AFTER, d) for d in denied] + [(BEFORE, True)]
                self.assertEqual(self.status(*starts), f"RULE  r1  {WHO} denials  {expected}")

    # ---- US1.3 -----------------------------------------------------------

    def test_us1_3_denials_count_from_the_run_start(self):
        self.rule("r1", prediction(n=1))
        self.denial_jobs((AFTER, True), (BEFORE, True))
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  target 0.250  missed"])

    def test_us1_3_gate_fail_counts_from_the_latest_builder_run(self):
        self.rule("r1", prediction(kind="gate-fail", n=1), f"{WHO} gate-fail")
        self.job([row(start=BEFORE), row(start=AFTER)], gates={1: "FAIL"})
        self.job([row(start=BEFORE), row(start="2026-11-08T12:00:00Z")], gates={1: "FAIL"})
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} gate-fail  0.400 -> 1.000 (1/1)  target 0.250  missed"])

    def test_us1_3_escapes_count_from_the_job_start(self):
        self.rule("r1", prediction("job/-", "escapes", n=1), "job/- escapes")
        self.job(started_at=AFTER, feedback=True)
        self.job(started_at=AFTER)
        self.job(started_at=BEFORE, feedback=True)
        self.assertEqual(self.lines(), [
            "RULE  r1  job/- escapes  0.400 -> 0.500 (1/2)  target 0.250  missed"])

    def test_us1_3_loop_counts_rows_with_a_loop_count(self):
        self.rule("r1", prediction(kind="loop", n=1), f"{WHO} loop")
        self.job([row(start=AFTER, loop_repeats=5), row(start=AFTER, loop_repeats=1),
                  row(start=AFTER), row(start=BEFORE, loop_repeats=9)])
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} loop  0.400 -> 0.500 (1/2)  target 0.250  missed"])
        self.local.write_text(json.dumps({"health": {"loop_threshold": 1}}), encoding="utf-8")
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} loop  0.400 -> 1.000 (2/2)  target 0.250  missed"])

    def test_us1_3_a_bad_loop_threshold_fails_cleanly(self):
        self.rule("r1", prediction(kind="loop", n=1), f"{WHO} loop")
        self.job([row(start=AFTER, loop_repeats=5)])
        self.local.write_text(json.dumps({"health": {"loop_threshold": 0}}), encoding="utf-8")
        self.assertIn("health.loop_threshold must be a positive integer, found 0",
                      self.refused("rules"))

    # ---- exposure markers (ADR 0203) ---------------------------------------

    def limit_job(self, limit_start, limit_end, resumed_start, denied):
        """A job with a limit-ended builder run and the builder run that resumes it."""
        self.job([row(start=limit_start, end=limit_end, end_kind="limit", denials=1),
                  row(start=resumed_start, denials=1 if denied else 0)])

    EXPOSED = ("Fix the limit.\n\n<!-- factory-exposure: usage-limit -->\n\n"
               "```factory/local/builder.md\nx\n```\n")

    def test_exposure_marker_counts_only_exposed_runs(self):
        self.rule("r1", prediction(n=2), local=self.EXPOSED)
        self.rule("r2", prediction(n=2), when="2026-11-10T12:00:00+00:00")
        self.limit_job(BEFORE, "2026-11-09T12:30:00Z", AFTER, True)
        self.limit_job(AFTER, "2026-11-11T12:30:00Z", "2026-11-11T13:00:00Z", True)
        self.denial_jobs((AFTER, False), (AFTER, False), (AFTER, False))
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  target 0.250  too-few-runs"
            "  exposure usage-limit",
            f"RULE  r2  {WHO} denials  0.400 -> 0.500 (3/6)  target 0.250  missed"])
        self.limit_job("2026-11-12T12:00:00Z", "2026-11-12T12:30:00Z", "2026-11-12T13:00:00Z",
                       False)
        self.assertEqual(self.lines()[0],
                         f"RULE  r1  {WHO} denials  0.400 -> 0.500 (1/2)  target 0.250  missed"
                         "  exposure usage-limit")

    def test_exposure_unknown_condition_counts_as_no_marker_with_one_stderr_line(self):
        self.rule("r1", prediction(n=1), local="<!-- factory-exposure: sunspots -->\n")
        self.denial_jobs((AFTER, True), (BEFORE, True))
        code, out, err = self.run_tool("rules")
        self.assertEqual((code, out), (0, f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  "
                                          f"target 0.250  missed\n"))
        self.assertEqual(err, "factory_diagnosis: r1: unknown exposure condition 'sunspots'; "
                              "counted without it\n")

    def test_exposure_marker_outside_local_change_is_ignored(self):
        self.rule("r1", prediction(n=1) + "\n<!-- factory-exposure: usage-limit -->")
        self.denial_jobs((AFTER, True))
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  target 0.250  missed"])

    # ---- US1.4 -----------------------------------------------------------

    def test_us1_4_no_diagnosis(self):
        self.add_rule("missing")
        self.add_rule("a/b")
        (self.root / "factory" / "health" / "diagnoses" / "a").mkdir(parents=True)
        self.diagnosis("a/b")
        self.add_rule("..")
        self.assertEqual(self.lines(), ["RULE  ..  no-diagnosis", "RULE  a/b  no-diagnosis",
                                        "RULE  missing  no-diagnosis"])

    def test_us1_4_no_prediction(self):
        cases = {
            "FIX none": dict(line="None.", fix="none"),
            "malformed line": dict(line="It gets better."),
            "another pattern": dict(line=prediction(kind="tool-errors")),
            "another who": dict(line=prediction(who="reviewer/large")),
            "over 0 runs": dict(line=prediction(n=0)),
            "non-numeric target": dict(line=prediction(target="low")),
            "non-finite rate": dict(line=prediction(rate="nan")),
            "percent above 100%": dict(line=prediction(rate="150%")),
            "percent word": dict(line=prediction(target="75percent")),
            "decimal above 1": dict(line=prediction(target="1.5")),
            "exponent": dict(line=prediction(rate="1e-1")),
            "bad PATTERN kind": dict(pattern=f"{WHO} oops"),
            "missing PATTERN": dict(pattern=None),
        }
        for number, (case, fields) in enumerate(cases.items()):
            with self.subTest(case=case):
                rule = f"np{number}"
                self.diagnosis(rule, fields.get("line"), fields.get("pattern", f"{WHO} denials"),
                               fields.get("fix", "yes"))
                if "pattern" in fields and fields["pattern"] is None:
                    path = self.root / "factory" / "health" / "diagnoses" / f"{rule}.md"
                    path.write_bytes(path.read_bytes().replace(b"PATTERN: None\n", b""))
                self.add_rule(rule)
                self.assertIn(f"RULE  {rule}  no-prediction", self.lines())
        folder = self.root / "factory" / "health" / "diagnoses"
        (folder / "bad.md").write_bytes(b"PATTERN: \xff\n")
        (folder / "nosection.md").write_bytes(f"PATTERN: {WHO} denials\n\n## Summary\nx\n"
                                              .encode("utf-8"))
        self.add_rule("bad")
        self.add_rule("nosection")
        lines = self.lines()
        self.assertIn("RULE  bad  no-prediction", lines)
        self.assertIn("RULE  nosection  no-prediction", lines)

    def test_us1_percent_rates_score_as_their_decimals(self):
        line = "`{}`: 3/4 ({}) now, target {}, over 4 runs."
        pattern = f"{WHO} tool-errors"
        self.rule("percent", line.format(pattern, "75%", "25%"), pattern)
        self.rule("decimal", line.format(pattern, "0.75", "0.25"), pattern)
        self.job([row(start=AFTER, tool_errors=1)] + [row(start=AFTER)] * 3)
        lines = self.lines()
        self.assertEqual(lines, [
            f"RULE  decimal  {pattern}  0.750 -> 0.250 (1/4)  target 0.250  ok",
            f"RULE  percent  {pattern}  0.750 -> 0.250 (1/4)  target 0.250  ok"])

    def test_us1_a_fractional_percent_prints_as_its_decimal(self):
        self.rule("r1", prediction(rate="12.5%", n=1))
        self.denial_jobs((AFTER, False))
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.125 -> 0.000 (0/1)  target 0.250  ok"])

    def test_us1_4_uncommitted(self):
        self.rule("r1", when=None)
        self.assertEqual(self.lines(), ["RULE  r1  uncommitted"])

    def test_us1_4_no_diagnosis_wins_over_uncommitted(self):
        self.add_rule("r1", when=None)
        self.assertEqual(self.lines(), ["RULE  r1  no-diagnosis"])

    def test_uncommitted_in_a_repository_without_commits(self):
        root = self.dir / "fresh"
        root.mkdir()
        self.git("init", "-q", root=root)
        self.diagnosis("r1")
        shutil.copytree(self.root / "factory" / "health", root / "factory" / "health")
        (root / "factory" / "local").mkdir(parents=True, exist_ok=True)
        (root / "factory" / "local" / "builder.md").write_bytes(f"{marker('r1')}\n".encode())
        self.assertEqual(self.lines(root=root), ["RULE  r1  uncommitted"])

    # ---- US1.5 -----------------------------------------------------------

    def test_us1_5_no_markers(self):
        self.assertEqual(self.lines(), ["RULES: none"])
        self.local_file("builder.md", "A rule with no marker.\n<!-- factory-rule:  -->\n"
                                      "x <!-- factory-rule: r1 -->\n")
        self.local_file("notes.txt", f"{marker('r1')}\n")
        (self.root / "factory" / "local" / "sub").mkdir()
        (self.root / "factory" / "local" / "sub" / "x.md").write_bytes(f"{marker('r1')}\n"
                                                                      .encode())
        self.assertEqual(self.lines(), ["RULES: none"])

    # ---- US1.6 -----------------------------------------------------------

    def test_us1_6_time_formats(self):
        self.rule("r1", prediction(n=1, target="1"))
        after = ["2026-11-10T12:00:01Z", "2026-11-10T12:00:00.5Z", "2026-11-10T12:00:00.001Z",
                 "2026-11-10T12:00:00.000001Z", "2026-11-10T12:00:00.123456789Z",
                 "2026-11-10T13:00:01+01:00", "2026-11-10T12:00:01.0+00:00"]
        before = ["2026-11-10T11:59:59Z", "2026-11-10T11:59:59.9Z", "2026-11-10T11:59:59.999Z",
                  "2026-11-10T11:59:59.999999Z", "2026-11-10T11:59:59.999999999Z",
                  "2026-11-10T12:59:59+01:00", "2026-11-10T12:00:00Z",
                  "2026-11-10T12:00:00.000000000Z"]
        self.denial_jobs(*[(start, True) for start in after + before])
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (7/7)  target 1.000  ok"])

    def test_us1_6_job_start_formats(self):
        self.rule("r1", prediction("job/-", "escapes", n=1, target="1"), "job/- escapes")
        for start in ("2026-11-10T12:00:00.5Z", "2026-11-10T12:00:00.123456789Z",
                      "2026-11-10T13:00:01+01:00"):
            self.job(started_at=start, feedback=True)
        for start in ("2026-11-10T11:59:59.999999999Z", "2026-11-10T12:59:59+01:00",
                      "2026-11-10T12:00:00Z"):
            self.job(started_at=start, feedback=True)
        self.assertEqual(self.lines(), [
            "RULE  r1  job/- escapes  0.400 -> 1.000 (3/3)  target 1.000  ok"])

    def test_us1_6_commit_time_offset_is_honoured(self):
        self.rule("r1", prediction(n=1), when="2026-11-10T14:00:00+02:00")
        self.denial_jobs(("2026-11-10T12:30:00Z", True), ("2026-11-10T11:30:00Z", True),
                         ("2026-11-10T13:30:00+02:00", True))
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  target 0.250  missed"])

    # ---- US1.7 -----------------------------------------------------------

    def test_us1_7_arguments_are_refused(self):
        self.rule("r1")
        for argv in (["rules", "x"], ["rules", "--json"], ["rules", "--yes"]):
            with self.subTest(argv=argv):
                self.assertIn("rules takes no", self.refused(*argv, code=2))

    def health(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = factory_health.main(
            list(argv), jobs_dir=self.jobs, shipped_path=self.shipped, local_path=self.local,
            hosts_dir=self.hosts, adapter=FakeAdapter(), env={"FAKE_HOME": str(self.dir)},
            out=out, err=err, forge=FakeForge(fail=True))
        self.assertEqual((code, err.getvalue()), (0, ""))
        return out.getvalue()

    def test_us1_7_plain_health_is_unchanged(self):
        for day in (1, 2, 3):
            self.job([row(start=f"2026-11-1{day}T10:00:00Z", tool_errors=1)])
        before = self.health(), self.health("--json")
        self.assertIn("PATTERN  builder/large  tool-errors  3/3 runs", before[0])
        self.rule("r1", prediction(kind="tool-errors"), f"{WHO} tool-errors")
        self.rule("r2", when="2026-11-12T00:00:00+00:00")
        self.assertEqual((self.health(), self.health("--json")), before)

    # ---- FR-001 to FR-003 ------------------------------------------------

    def test_fr001_start_is_the_oldest_adding_commit(self):
        self.diagnosis("r1", prediction(n=1))
        self.add_rule("r1", when="2026-11-05T00:00:00+00:00")
        target = self.local_file("builder.md", "")
        self.commit("drop", "2026-11-06T00:00:00+00:00", target)
        self.add_rule("r1", when="2026-11-08T00:00:00+00:00")
        self.denial_jobs(("2026-11-07T00:00:00Z", True), ("2026-11-04T00:00:00Z", True))
        self.assertEqual(self.lines(), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  target 0.250  missed"])

    def test_fr001_a_marker_added_by_the_root_commit(self):
        root = self.dir / "fresh"
        root.mkdir()
        self.git("init", "-q", "-b", "main", root=root)
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("commit.gpgsign", "false")):
            self.git("config", key, value, root=root)
        no_maintenance(root)
        (root / "factory" / "local").mkdir(parents=True)
        (root / "factory" / "local" / "builder.md").write_bytes(f"{marker('r1')}\n".encode())
        self.git("add", "-A", root=root)
        self.git("commit", "-q", "-m", "first", when=T, root=root)
        self.diagnosis("r1", prediction(n=1))
        shutil.copytree(self.root / "factory" / "health", root / "factory" / "health")
        shutil.copytree(self.jobs, root / "factory" / "jobs")
        self.jobs = root / "factory" / "jobs"
        self.denial_jobs((AFTER, True), (BEFORE, True))
        self.assertEqual(self.lines(root=root), [
            f"RULE  r1  {WHO} denials  0.400 -> 1.000 (1/1)  target 0.250  missed"])

    def test_fr001_a_marker_committed_outside_local_is_uncommitted(self):
        self.diagnosis("r1")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "notes.md").write_bytes(f"{marker('r1')}\n".encode())
        self.commit("notes", T, "docs/notes.md")
        self.add_rule("r1", when=None)
        self.assertEqual(self.lines(), ["RULE  r1  uncommitted"])

    def test_fr002_sorted_distinct_ids(self):
        a = self.local_file("a.md", f"  {marker('b-rule')}  \ntext\n{marker('a-rule')}\n")
        b = self.local_file("c.md", f"﻿{marker('b-rule')}\r\n")
        self.commit("rules", T, a, b)
        self.assertEqual(self.lines(), ["RULE  a-rule  no-diagnosis",
                                        "RULE  b-rule  no-diagnosis"])

    def test_fr003_never_calls_the_forge(self):
        self.rule("r1")
        self.denial_jobs((AFTER, True))
        self.lines(forge=FakeForge(fail=True))
        with mock.patch.object(factory_forge, "Forge",
                               side_effect=AssertionError("forge built")):
            out, err = io.StringIO(), io.StringIO()
            code = factory_diagnosis.main(
                ["rules"], root=self.root, shipped_path=self.shipped, local_path=self.local,
                hosts_dir=self.hosts, out=out, err=err, adapter=FakeAdapter())
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn("RULE  r1", out.getvalue())

    def test_loads_the_configured_adapter_when_none_is_injected(self):
        self.rule("r1")
        out, err = io.StringIO(), io.StringIO()
        code = factory_diagnosis.main(["rules"], root=self.root, shipped_path=self.shipped,
                                      local_path=self.local, hosts_dir=self.hosts,
                                      forge=FakeForge(fail=True), out=out, err=err)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.local.write_text(json.dumps({"host": "nope"}), encoding="utf-8")
        code, out, err = self.run_tool("rules")
        self.assertEqual(code, 1)

    def test_fr004_docs_say_factory_scope_fixes_are_not_checked(self):
        self.assertIn("Factory-scope fixes (filed issues) aren't checked yet.",
                      " ".join(factory_diagnosis.__doc__.split()))
        self.assertIn("python3 -B factory_diagnosis.py rules", factory_diagnosis.__doc__)
        self.assertIn("rules", factory_diagnosis.USAGE)

    # ---- failures --------------------------------------------------------

    def test_not_a_git_work_tree(self):
        root = self.dir / "plain"
        (root / "factory" / "local").mkdir(parents=True)
        (root / "factory" / "local" / "builder.md").write_bytes(f"{marker('r1')}\n".encode())
        self.assertIn("not a git work tree", self.refused("rules", root=root))

    def test_unreadable_agent_run_log(self):
        self.rule("r1")
        folder = self.job()
        (folder / "agent-runs.json").write_text("{nope", encoding="utf-8")
        self.assertIn(folder.name, self.refused("rules"))

    def test_non_utf8_local_file(self):
        self.local_file("builder.md", "")
        (self.root / "factory" / "local" / "builder.md").write_bytes(b"\xff\n")
        self.assertIn("not UTF-8", self.refused("rules"))

    def test_bad_configuration(self):
        self.rule("r1")
        self.local.write_text(json.dumps({"host": 5}), encoding="utf-8")
        self.assertIn("host 5", self.refused("rules"))

    # ---- SC-001 ----------------------------------------------------------

    def test_sc001_a_rule_with_n_runs_shows_a_status(self):
        self.rule("r1", prediction(n=3))
        self.denial_jobs((AFTER, False), (AFTER, False), (AFTER, True))
        line = self.lines()[0]
        self.assertNotIn("too-few-runs", line)
        self.assertTrue(line.endswith("  missed"), line)


if __name__ == "__main__":
    unittest.main()
