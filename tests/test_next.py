"""Tests for the Ledger's next-action operation (spec 025 User Stories 1, 2 and 3).

Every test gets a temporary bare origin, a main checkout cloned from it with
factory/jobs/ inside, and the job's workspace on factory/<id>, as
test_ledger_merge does, built once per class and copied into each test's
folder (tests/repo_template.py). The forge, the host adapter, the Gate and the Router
are fakes. Nothing touches the product's jobs folder, the host's run records,
the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_gate
import factory_jobs
import factory_ledger
import factory_moves
import factory_next
import factory_route
import factory_runs
from tests import test_ledger_create
from tests.repo_template import from_template, no_maintenance
from tests.test_ledger_create import HOST, git
from tests.test_ledger_merge import MergeForge

JOB = "007-next-step"
BRANCH = f"factory/{JOB}"
ISSUE = 35
PR = 42
AUTHOR = "dana"
OPERATOR = "factory-bot"
CONFIG = dict(test_ledger_create.CONFIG, ports={"base": 5100, "step": 10},
              merge_method="merge")
BUILDER_PORT = 5170
ROUTED = {"code": {"tier": "medium", "model": "model-b"},
          "security": {"tier": "large", "model": "model-c"}}
RESUMING = ("A previous builder may have stopped partway through round {n}: read build.md "
            "and the commit log, then finish the round.")
LIMIT_RESET = factory_next.LIMIT_RESET
BLOCKED = "## Blocked\nThe spec needs a protected file.\n"


def report(first):
    return f"{first}\n\n# Build: next\n\n## Summary\n- It works\n\n{BLOCKED}\n## Log\nx\n"


class NextForge(MergeForge):
    """The merge tests' fake forge, plus the issue reads needs-info -> intake makes."""

    def __init__(self, origin, comments=(), **kwargs):
        super().__init__(origin, **kwargs)
        self.comments = list(comments)

    def issue(self, cwd, number):
        self.calls.append(("issue", number))
        return {"number": number, "title": "Next action", "state": "open", "author": AUTHOR,
                "url": "https://forge.example/issues/35", "labels": ["factory"],
                "body": "Please.", "is_pull_request": False}

    def issue_comments(self, cwd, number):
        return [dict(c) for c in self.comments]

    def operator(self, cwd):
        return OPERATOR


class FakeAdapter:
    """A neutral host adapter: with or without H6 (resume), with or without run records."""

    def __init__(self, capabilities=("H6",), records=()):
        self.name = HOST
        self.declarations = {"name": HOST, "usage_categories": ["input"]}
        self.capabilities = frozenset(capabilities)
        self.records = list(records)

    def read_run_log(self, project_root, env=None):
        return self.records, []


class FakeGate:
    """Writes round-<N>/checks.md for the workspace HEAD and returns a chosen exit code."""

    def __init__(self, workspace, code=0, line="GATE: line"):
        self.workspace = workspace
        self.code = code
        self.line = line
        self.calls = []

    def __call__(self, jobs_dir, job, config):
        self.calls.append(job)
        if self.code in (0, 1):
            job_dir = factory_jobs.find_job(jobs_dir, job)
            current = factory_jobs.read_record(job_dir)["round"]
            verdict = "PASS" if self.code == 0 else "FAIL"
            head = git(self.workspace, "rev-parse", "HEAD")
            (job_dir / f"round-{current}" / "checks.md").write_bytes(
                f"GATE: {verdict}\nCOMMIT: {head}\n\n## Summary\n- checks\n".encode())
        return self.code, self.line


class FakeRouter:
    """Records the routing through the Ledger's record-routing, which takes the job's lock."""

    def __init__(self, routed=ROUTED, error=None):
        self.routed = routed
        self.error = error
        self.calls = []

    def __call__(self, jobs_dir, job, config):
        self.calls.append(job)
        if self.error:
            raise factory_route.RouteError(self.error)
        factory_jobs.record_routing(jobs_dir, job, self.routed)


class NextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        from_template(self, self.make_repos)
        self.jobs = self.main / "factory" / "jobs"
        self.job_dir = self.jobs / JOB
        self.job_dir.mkdir(parents=True)
        self.forge = NextForge(self.origin)
        self.adapter = FakeAdapter()

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
        """A bare origin, the main checkout, and the workspace one commit ahead."""
        self.origin = self.dir / "origin.git"
        seed = self.dir / "seed"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        no_maintenance(self.origin)
        git(self.dir, "init", "-q", "-b", "main", str(seed))
        self.configure(seed)
        (seed / "README.md").write_bytes(b"base\n")
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "Base")
        git(seed, "remote", "add", "origin", str(self.origin))
        git(seed, "push", "-q", "origin", "main")
        self.main = self.dir / "main"
        git(self.dir, "clone", "-q", "-c", "core.autocrlf=false", str(self.origin),
            str(self.main))
        self.configure(self.main)
        (self.main / ".git" / "info" / "exclude").write_bytes(b"/.worktrees/\n/factory/jobs/\n")
        self.workspace = self.main / ".worktrees" / JOB
        git(self.main, "worktree", "add", "-q", "-b", BRANCH, str(self.workspace),
            "origin/main")
        (self.workspace / "feature.txt").write_bytes(b"feature\n")
        git(self.workspace, "add", "feature.txt")
        git(self.workspace, "commit", "-q", "-m", "Add the feature")
        git(self.workspace, "push", "-q", "origin", f"{BRANCH}:{BRANCH}")

    def configure(self, repo):
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(repo, "config", key, value)
        no_maintenance(repo)

    def write_record(self, stage, files=None, **fields):
        record = {"id": JOB, "issue": ISSUE, "title": "Next action", "stage": stage,
                  "round": 1, "round_limit": 3, "branch": BRANCH,
                  "workspace": self.workspace.as_posix(), "routed": ROUTED,
                  "started_at": "2026-12-01T00:00:00Z", "ended_at": None,
                  "next": {"running": [], "live": [], "resumed": [], "cause": "spec"}}
        record.update(fields)
        for key in [k for k, v in record.items() if v is None and k != "ended_at"]:
            del record[key]
        if factory_jobs.round_number(record):
            (self.job_dir / f"round-{record['round']}").mkdir(exist_ok=True)
        (self.job_dir / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                               encoding="utf-8", newline="\n")
        for name, text in (files or {}).items():
            self.write(name, text)

    def write(self, name, text):
        path = self.job_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def write_checks(self, current=1, verdict="PASS"):
        head = git(self.workspace, "rev-parse", "HEAD")
        self.write(f"round-{current}/checks.md", f"GATE: {verdict}\nCOMMIT: {head}\n")

    def record(self):
        return json.loads((self.job_dir / "job.json").read_bytes())

    def header(self):
        return (f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/. "
                f"Main checkout: {self.main.resolve().as_posix()}. "
                f"Worktree: {self.workspace.as_posix()}. Branch: {BRANCH}. Base: origin/main. "
                f"Issue: #{ISSUE}.")

    def run_next(self, *args, gate=None, router=None, adapter=None, out=None):
        out = io.StringIO() if out is None else out
        err = io.StringIO()
        self.gate = FakeGate(self.workspace) if gate is None else gate
        self.router = FakeRouter() if router is None else router
        code = factory_ledger.main(
            ["next", JOB] + list(args), jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, forge=self.forge,
            adapter=self.adapter if adapter is None else adapter, out=out, err=err,
            gate=self.gate, router=self.router,
        )
        if isinstance(out, io.StringIO):
            self.assertEqual((code, err.getvalue()), (0, ""), out.getvalue())
            lines = out.getvalue().splitlines()
            self.assert_prompts(lines)
            return lines
        return code, err.getvalue()

    def assert_prompts(self, lines):
        """Every prompt and message is one line starting with the header's tie."""
        tie = f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/"
        for i, line in enumerate(lines):
            if line.startswith(("SPAWN ", "RESUME ")):
                self.assertTrue(lines[i + 1].startswith(tie), lines[i + 1])
                self.assertTrue(lines[i + 1].startswith(self.header()), lines[i + 1])
                self.assertEqual(lines[i + 1], " ".join(lines[i + 1].split()))

    def moved(self, what):
        return f"MOVED {JOB} #{ISSUE}: {what}"

    def reviewer_spawns(self, current=1, routed=ROUTED):
        lines = []
        for name, entry in routed.items():
            lines += [f"SPAWN reviewer-{name} {entry['model']} reviewer-{name}-{JOB}-r{current}",
                      f"{self.header()} Review round {current}."]
        return lines

    # ---- User Story 1: the start call ---------------------------------------

    def test_us1_1_intake_and_spec_spawn_with_the_header_as_prompt(self):
        for stage, agent in (("intake", "intake"), ("spec", "spec-writer")):
            with self.subTest(stage=stage):
                self.write_record(stage, round=0)
                self.assertEqual(self.run_next(),
                                 [f"SPAWN {agent} - {agent}-{JOB}", self.header()])

    def test_us1_2_build_spawns_a_builder_told_it_is_resuming(self):
        self.write_record("build", round=2, next={"running": [], "live": [], "resumed": [],
                                                  "cause": "gate"})
        lines = self.run_next()
        self.assertEqual(lines[0], f"SPAWN builder - builder-{JOB}")
        self.assertEqual(len(lines), 2)
        prompt = lines[1]
        self.assertIn(f"Build round 2. Port: {BUILDER_PORT}.", prompt)
        self.assertIn("read round-1/checks.md and round-1/checks.log", prompt)
        self.assertTrue(prompt.endswith(RESUMING.format(n=2)), prompt)
        self.assertNotIn("push", prompt.lower())

    def test_builder_cause_sentences(self):
        cases = (
            ("spec", 1, None, None),
            ("review", 2, "address every VERDICT: CHANGES review in round-1/", None),
            ("feedback-2", 4, "read feedback-2.md, address it", None),
            ("", 3, "Read round 2's results in round-2/ and feedback-1.md", "feedback-1.md"),
        )
        for cause, current, phrase, feedback in cases:
            with self.subTest(cause=cause):
                self.write_record("build", round=current,
                                  next={"running": [], "live": [], "resumed": [],
                                        "cause": cause})
                if feedback:
                    self.write(feedback, "BY: x\n\nmore\n")
                prompt = self.run_next()[1]
                start = f"{self.header()} Build round {current}. Port: {BUILDER_PORT}. "
                self.assertTrue(prompt.startswith(start), prompt)
                if phrase is None:
                    self.assertEqual(prompt, start + RESUMING.format(n=current))
                else:
                    self.assertIn(phrase, prompt)
                self.assertNotIn("push", prompt.lower())

    def test_us1_3_gate_runs_the_gate_and_goes_on(self):
        self.write_record("gate", pr=PR)
        lines = self.run_next()
        self.assertEqual(self.gate.calls, [JOB])
        self.assertEqual(lines, [self.moved("gate → review")] + self.reviewer_spawns())

    def test_us1_4_review_spawns_only_the_missing_reviewers(self):
        self.write_record("review", pr=PR, files={"round-1/review-code.md": "VERDICT: PASS\n"})
        self.assertEqual(self.run_next(), self.reviewer_spawns()[2:])
        self.write("round-1/review-security.md", "VERDICT: PASS\n\nfine\n")
        lines = self.run_next()
        self.assertEqual(lines[:2], [self.moved("review → approve"),
                                     f"SPAWN approver - approver-{JOB}"])
        self.assertEqual(self.record()["stage"], "approve")

    def test_us1_5_approve_spawns_the_approver(self):
        self.write_record("approve", pr=PR, files={
            "issue.md": "i", "spec.md": "s", "build.md": "b", "round-1/review-code.md": "r"})
        self.write_checks()
        self.assertEqual(self.run_next(), [
            f"SPAWN approver - approver-{JOB}",
            f"{self.header()} PR: #{PR}. Final round: 1. Job files: issue.md, spec.md, "
            f"build.md, round-1/checks.md, round-1/review-code.md. No feedback files."])

    def test_us1_5_merging_runs_the_merge_again(self):
        self.write_record("merging", pr=PR, files={"decision.md": "APPROVE\n"})
        self.write_checks()
        self.assertEqual(self.run_next(), [self.moved(f"merged PR #{PR}"), "DONE merged"])
        self.assertEqual(len(self.forge.merges), 1)
        self.assertEqual(self.record()["stage"], "merged")

    def test_us1_6_a_replied_needs_info_job_returns_to_intake(self):
        self.forge.comments = [{"author": AUTHOR, "created_at": "2026-12-02T00:00:00Z",
                                "body": "Here is the answer."}]
        self.write_record("needs-info", round=0, ended_at="2026-12-01T00:00:00Z",
                          files={"intake.md": "DECISION: NEEDS-INFO\n\nq\n"})
        self.assertEqual(self.run_next(), [self.moved("needs-info → intake"),
                                           f"SPAWN intake - intake-{JOB}", self.header()])
        self.assertEqual(self.record()["stage"], "intake")
        self.assertTrue((self.job_dir / "intake-1.md").is_file())

    def test_us1_6_waiting_and_terminal_jobs_are_done(self):
        for stage in ("needs-info", "needs-human", "merged", "rejected"):
            with self.subTest(stage=stage):
                self.write_record(stage, ended_at="2026-12-01T00:00:00Z")
                self.assertEqual(self.run_next(), [f"DONE {stage}"])
                self.assertEqual(self.record()["stage"], stage)

    def test_us1_7_a_start_call_forgets_the_agents_of_earlier_sessions(self):
        stale = [f"builder-{JOB}", "reviewer-code-old-r1"]
        self.write_record("build", next={"running": list(stale), "live": list(stale),
                                         "resumed": [], "cause": "spec"})
        self.run_next()
        state = self.record()["next"]
        self.assertEqual((state["running"], state["live"]), ([f"builder-{JOB}"],
                                                             [f"builder-{JOB}"]))

    # ---- User Story 2: an agent returned --------------------------------------

    def intake(self, decision):
        self.write_record("intake", round=0, routed=None, files={
            "intake.md": f"DECISION: {decision}\nRISK: low\nSURFACES: none\nRESCOPED: no\n\nbody\n"})

    def test_us2_1_intake_accept_routes_and_spawns_the_spec_writer(self):
        self.intake("ACCEPT")
        lines = self.run_next(f"intake-{JOB}")
        self.assertEqual(self.router.calls, [JOB])
        self.assertEqual(lines, [self.moved("intake ACCEPT → spec (reviewers: code, security)"),
                                 f"SPAWN spec-writer - spec-writer-{JOB}", self.header()])
        record = self.record()
        self.assertEqual((record["stage"], record["routed"]), ("spec", ROUTED))

    def test_us2_1_intake_needs_info_and_reject(self):
        self.intake("NEEDS-INFO")
        self.assertEqual(self.run_next(f"intake-{JOB}"),
                         [self.moved("intake NEEDS-INFO → needs-info"), "DONE needs-info"])
        self.assertEqual(self.record()["stage"], "needs-info")
        self.assertEqual(self.router.calls, [])
        self.intake("REJECT")
        self.assertEqual(self.run_next(f"intake-{JOB}"),
                         [self.moved("intake REJECT → rejected"), "DONE rejected"])
        self.assertEqual(self.record()["stage"], "rejected")
        self.assertFalse(self.workspace.exists())
        self.assertEqual(git(self.main, "branch", "--list", BRANCH), "")

    def test_us2_1_other_intake_outcomes_stop(self):
        self.intake("MAYBE")
        lines = self.run_next(f"intake-{JOB}")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("STOP "), lines)
        self.assertIn("DECISION: MAYBE", lines[0])
        (self.job_dir / "intake.md").unlink()
        lines = self.run_next(f"intake-{JOB}")
        self.assertEqual(lines[0], f"SPAWN intake - intake-{JOB}")
        self.assertIn("Your file intake.md is missing.", lines[1])
        self.intake("ACCEPT")
        lines = self.run_next(f"intake-{JOB}", router=FakeRouter(error=f"{JOB}: unknown risk"))
        self.assertEqual(lines, [f"STOP {JOB}: unknown risk"])
        self.assertEqual(self.record()["stage"], "intake")

    def test_us2_2_spec_writer_returned_starts_round_one(self):
        self.write_record("spec", round=0, files={"spec.md": "# Next\n"})
        lines = self.run_next(f"spec-writer-{JOB}")
        self.assertEqual(lines[:2], [self.moved("spec → build (round 1)"),
                                     f"SPAWN builder - builder-{JOB}"])
        self.assertEqual(lines[2], f"{self.header()} Build round 1. Port: {BUILDER_PORT}.")
        record = self.record()
        self.assertEqual((record["stage"], record["round"]), ("build", 1))
        self.assertTrue((self.job_dir / "round-1").is_dir())

    def test_us2_2_spec_writer_without_a_spec_is_resumed(self):
        self.write_record("spec", round=0)
        self.assertEqual(self.run_next(f"spec-writer-{JOB}"), [
            f"SPAWN spec-writer - spec-writer-{JOB}",
            f"{self.header()} You are resuming: Your file spec.md is missing. It is required: "
            f"write it, then reply."])
        self.assertEqual(self.record()["stage"], "spec")

    def build_job(self, first, **fields):
        self.write_record("build", files={"build.md": report(first), "spec.md": "# Next\n"},
                          **fields)

    def test_us2_3_ready_builder_publishes_and_runs_the_gate(self):
        self.build_job("STATUS: READY (round 1)")
        lines = self.run_next(f"builder-{JOB}")
        self.assertEqual(lines, [self.moved("build → gate"), self.moved("gate → review")]
                         + self.reviewer_spawns())
        self.assertEqual(self.gate.calls, [JOB])
        self.assertEqual(len(self.forge.creations()), 1)
        record = self.record()
        self.assertEqual((record["stage"], record["pr"]), ("review", PR))
        self.assertEqual(record["reviews"], {"code": "pending", "security": "pending"})

    def test_us2_3_blocked_builder_escalates(self):
        self.build_job("STATUS: BLOCKED (round 1)")
        self.assertEqual(self.run_next(f"builder-{JOB}"),
                         [self.moved("build → needs-human"), "DONE needs-human"])
        decision = (self.job_dir / "decision.md").read_text(encoding="utf-8")
        self.assertEqual(decision, "ESCALATE\n\n## Why\nThe spec needs a protected file.\n")
        self.assertEqual(self.gate.calls, [])

    def test_us2_3_other_build_reports_resume_the_builder(self):
        for first in ("STATUS: READY (round 2)", "STATUS: READY", None):
            with self.subTest(first=first):
                if first is None:
                    self.write_record("build")
                    (self.job_dir / "build.md").unlink(missing_ok=True)
                else:
                    self.build_job(first)
                lines = self.run_next(f"builder-{JOB}")
                self.assertEqual(lines[0], f"SPAWN builder - builder-{JOB}")
                self.assertTrue(lines[1].endswith(
                    "You are resuming: Build round 1. Port: 5170. build.md has no STATUS line "
                    "for round 1. Finish round 1 and write build.md, then reply."), lines)
                self.assertEqual(self.record()["stage"], "build")

    def test_us2_4_gate_pass_spawns_every_reviewer_with_its_model_and_port(self):
        routed = {"code": {"tier": "medium", "model": "model-b"},
                  "ux": {"tier": "medium", "model": "model-b"},
                  "ui": {"tier": "small", "model": "model-a"}}
        self.write_record("gate", pr=PR, routed=routed)
        lines = self.run_next()
        self.assertEqual(lines[0], self.moved("gate → review"))
        self.assertEqual(lines[1::2], [f"SPAWN reviewer-code model-b reviewer-code-{JOB}-r1",
                                       f"SPAWN reviewer-ux model-b reviewer-ux-{JOB}-r1",
                                       f"SPAWN reviewer-ui model-a reviewer-ui-{JOB}-r1"])
        self.assertEqual(lines[2], f"{self.header()} Review round 1.")
        self.assertEqual(lines[4], f"{self.header()} Review round 1. Port: {BUILDER_PORT + 1}.")
        self.assertEqual(lines[6], f"{self.header()} Review round 1. Port: {BUILDER_PORT + 2}.")

    def test_us2_4_gate_fail_resumes_the_live_builder(self):
        self.build_job("STATUS: READY (round 1)",
                       next={"running": [f"builder-{JOB}"], "live": [f"builder-{JOB}"],
                             "resumed": [], "cause": "spec"})
        gate = FakeGate(self.workspace, code=1, line="GATE: FAIL x: checks exited 1")
        lines = self.run_next(f"builder-{JOB}", gate=gate)
        self.assertEqual(lines[:4], [self.moved("build → gate"),
                                     self.moved("gate → build (round 2)"),
                                     f"RESUME builder-{JOB}",
                                     lines[3]])
        self.assertEqual(len(lines), 4)
        self.assertIn(f"Build round 2. Port: {BUILDER_PORT}.", lines[3])
        self.assertIn("The gate failed in round 1: read round-1/checks.md", lines[3])
        self.assertNotIn("A previous builder", lines[3])
        state = self.record()["next"]
        self.assertEqual((state["running"], state["live"]), ([f"builder-{JOB}"],
                                                             [f"builder-{JOB}"]))
        self.assertEqual(self.record()["next"]["cause"], "gate")

    def test_fr006_without_resume_the_builder_is_spawned(self):
        self.build_job("STATUS: READY (round 1)",
                       next={"running": [f"builder-{JOB}"], "live": [f"builder-{JOB}"],
                             "resumed": [], "cause": "spec"})
        gate = FakeGate(self.workspace, code=1)
        lines = self.run_next(f"builder-{JOB}", gate=gate, adapter=FakeAdapter(()))
        self.assertEqual(lines[2], f"SPAWN builder - builder-{JOB}")
        self.assertFalse(any(line.startswith("RESUME") for line in lines))
        self.assertIn("Build round 2.", lines[3])
        self.assertEqual(self.record()["next"]["running"], [f"builder-{JOB}"])

    def test_fr006_a_builder_not_in_live_is_spawned(self):
        self.write_record("gate", pr=PR, round=1)
        lines = self.run_next(gate=FakeGate(self.workspace, code=1))
        self.assertEqual(lines[1], f"SPAWN builder - builder-{JOB}")

    def test_us2_4_gate_fail_in_the_last_round_escalates(self):
        self.write_record("gate", pr=PR, round=3, round_limit=3)
        lines = self.run_next(gate=FakeGate(self.workspace, code=1))
        self.assertEqual(lines, [self.moved("gate → needs-human"), "DONE needs-human"])
        self.assertTrue((self.job_dir / "decision.md").is_file())

    def test_us2_4_a_gate_error_stops_with_its_line(self):
        self.write_record("gate", pr=PR)
        keep = ("stage", "round", "round_limit", "pr", "routed", "ended_at")
        before = {key: self.record().get(key) for key in keep}
        lines = self.run_next(gate=FakeGate(self.workspace, code=2,
                                            line="factory_gate: no POSIX shell"))
        self.assertEqual(lines, [f"STOP {JOB}: the Gate couldn't decide the round: "
                                 f"factory_gate: no POSIX shell"])
        self.assertEqual({key: self.record().get(key) for key in keep}, before)
        self.assertFalse((self.job_dir / "decision.md").exists())

    def review_job(self, verdicts, round_=1, running=(), **fields):
        files = {f"round-{round_}/review-{name}.md": f"{verdict}\n\nbody\n"
                 for name, verdict in verdicts.items()}
        names = [f"reviewer-{name}-{JOB}-r{round_}" for name in ROUTED]
        self.write_record("review", pr=PR, round=round_, files=files,
                          next={"running": list(running), "live": names + [f"builder-{JOB}"],
                                "resumed": [], "cause": "spec"}, **fields)
        return names

    def test_us2_5_reviewers_wait_for_each_other_then_approve(self):
        names = self.review_job({"code": "VERDICT: PASS"},
                                running=[f"reviewer-code-{JOB}-r1", f"reviewer-security-{JOB}-r1"])
        self.assertEqual(self.run_next(names[0]), ["WAIT"])
        self.assertEqual(self.record()["next"]["running"], [names[1]])
        self.write("round-1/review-security.md", "VERDICT: PASS\n")
        lines = self.run_next(names[1])
        self.assertEqual(lines[:2], [self.moved("review → approve"),
                                     f"SPAWN approver - approver-{JOB}"])
        self.assertEqual(self.record()["next"]["running"], [f"approver-{JOB}"])

    def test_us2_5_a_wait_keeps_the_running_reviewer_in_the_snapshot(self):
        names = self.review_job({"code": "VERDICT: PASS"},
                                running=[f"reviewer-code-{JOB}-r1", f"reviewer-security-{JOB}-r1"])
        tie = f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/"
        other = {"id": "rs", "agent": "reviewer-security", "finished": False,
                 "start": "2026-12-01T00:10:00.250Z",
                 "messages": [{"role": "prompt", "text": f"{tie} Review round 1."},
                              {"role": "agent", "time": "2026-12-01T00:11:00.750Z",
                               "usage": {}, "tool_calls": [{"id": "c1", "class": "read"}]}]}
        with mock.patch.object(factory_runs, "utc_now", return_value="2026-12-01T00:12:00Z"):
            lines = self.run_next(names[0], adapter=FakeAdapter(("H6", "H8"), [other]))
        self.assertEqual(lines, ["WAIT"])
        snapshot = self.record()["running_agents"]
        self.assertEqual(snapshot["taken_at"], "2026-12-01T00:12:00Z")
        self.assertEqual(snapshot["runs"], [
            {"name": names[1], "agent": "reviewer-security", "round": 1, "run": "rs",
             "start": "2026-12-01T00:10:00Z", "tool_calls": 1,
             "last_tool_call": "2026-12-01T00:11:00Z"}])

    def test_us2_5_changes_resume_the_builder(self):
        names = self.review_job({"code": "VERDICT: CHANGES", "security": "VERDICT: PASS"},
                                running=[f"reviewer-code-{JOB}-r1"])
        lines = self.run_next(names[0])
        self.assertEqual(lines[:2], [self.moved("review → build (round 2)"),
                                     f"RESUME builder-{JOB}"])
        self.assertIn("address every VERDICT: CHANGES review in round-1/", lines[2])
        self.assertEqual(self.record()["next"]["running"], [f"builder-{JOB}"])

    def test_us2_5_changes_in_the_last_round_escalate(self):
        names = self.review_job({"code": "VERDICT: CHANGES", "security": "VERDICT: PASS"},
                                round_=3, round_limit=3)
        self.assertEqual(self.run_next(names[1]),
                         [self.moved("review → needs-human"), "DONE needs-human"])

    def test_us2_5_an_invalid_review_stops_with_the_refusal(self):
        names = self.review_job({"code": "LGTM", "security": "VERDICT: PASS"})
        lines = self.run_next(names[1])
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(f"STOP {JOB}: reviewer code's review "
                                            f"round-1/review-code.md has no valid verdict"), lines)
        self.assertEqual(self.record()["stage"], "review")

    def test_us2_5_a_reviewer_without_its_review_is_resumed(self):
        names = self.review_job({"code": "VERDICT: PASS"}, running=[f"reviewer-code-{JOB}-r1"])
        lines = self.run_next(names[1])
        self.assertEqual(lines[0], f"RESUME {names[1]}")
        self.assertIn("Your review round-1/review-security.md is missing.", lines[1])

    def approve_job(self, decision):
        files = {} if decision is None else {"decision.md": decision}
        self.write_record("approve", pr=PR, files=files)
        self.write_checks()

    def test_us2_6_approve_merges(self):
        self.approve_job("APPROVE\n\n## Why\nGood.\n")
        self.assertEqual(self.run_next(f"approver-{JOB}"),
                         [self.moved(f"merged PR #{PR}"), "DONE merged"])
        self.assertEqual(self.record()["stage"], "merged")

    def test_us2_6_a_failing_merge_ends_in_needs_human(self):
        self.forge = NextForge(self.origin, fail=("merge_pr",))
        self.approve_job("APPROVE\n")
        lines = self.run_next(f"approver-{JOB}")
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith(self.moved(f"needs-human: the forge couldn't merge "
                                                       f"PR #{PR}")), lines)
        self.assertEqual(lines[1], "DONE needs-human")

    def test_us2_6_escalate_and_other_decisions(self):
        self.approve_job("ESCALATE\n\n## Why\nUnsure.\n")
        self.assertEqual(self.run_next(f"approver-{JOB}"),
                         [self.moved("approve → needs-human"), "DONE needs-human"])
        self.approve_job("MAYBE\n")
        self.assertEqual(self.run_next(f"approver-{JOB}"),
                         [f"STOP {JOB}: decision.md's first line is 'MAYBE'; it needs APPROVE "
                          f"or ESCALATE"])
        self.approve_job(None)
        (self.job_dir / "decision.md").unlink()
        lines = self.run_next(f"approver-{JOB}")
        self.assertEqual(lines[0], f"SPAWN approver - approver-{JOB}")
        self.assertIn("You are resuming: Your file decision.md is missing.", lines[1])

    def test_an_archived_decision_is_not_read_as_the_new_one(self):
        self.write_record("approve", pr=PR, files={
            "decision-1.md": "ESCALATE\n\n## Why\nOld.\n", "feedback-1.md": "BY: x\n\nf\n"})
        self.write_checks()
        lines = self.run_next(f"approver-{JOB}")
        self.assertEqual(lines[0], f"SPAWN approver - approver-{JOB}")
        self.assertIn("You are resuming: Your file decision.md is missing.", lines[1])
        self.assertIn("feedback-1.md, decision-1.md, round-1/checks.md", lines[1])
        self.assertEqual(self.record()["stage"], "approve")

    def test_decision_files_alone_are_no_feedback(self):
        self.write_record("approve", pr=PR, files={"decision-1.md": "ESCALATE\n"})
        self.write_checks()
        prompt = self.run_next()[1]
        self.assertTrue(prompt.endswith("decision-1.md, round-1/checks.md. No feedback files."),
                        prompt)

    def test_us2_7_a_name_outside_the_step_stops(self):
        self.write_record("build")
        lines = self.run_next(f"approver-{JOB}")
        self.assertEqual(len(lines), 1)
        self.assertIn(f"approver-{JOB} is not an agent of the job's current step (build)",
                      lines[0])
        self.write_record("review", round=2)
        lines = self.run_next(f"reviewer-code-{JOB}-r1")
        self.assertTrue(lines[0].startswith("STOP "), lines)
        self.write_record("merged", ended_at="2026-12-01T00:00:00Z")
        self.assertEqual(self.run_next(f"builder-{JOB}"), ["DONE merged"])

    def limit_builder_job(self, live):
        name = f"builder-{JOB}"
        self.write_record("build", round=2, next={"running": [name],
                                                  "live": [name] if live else [],
                                                  "resumed": [], "cause": "review"})
        return name

    def test_us2_8_limit_resumes_the_live_builder(self):
        name = self.limit_builder_job(live=True)
        lines = self.run_next(name, "--limit")
        self.assertEqual(lines, [
            f"RESUME {name}",
            f"{self.header()} Build round 2. Port: {BUILDER_PORT}. Reviewers asked for changes "
            f"in round 1: address every VERDICT: CHANGES review in round-1/, and update build.md "
            f"for round 2.{LIMIT_RESET}"])
        self.assertNotIn("A previous builder", lines[1])
        record = self.record()
        self.assertEqual((record["stage"], record["round"]), ("build", 2))
        self.assertEqual(record["next"]["running"], [name])
        self.assertEqual(record["next"]["live"], [name])
        self.assertNotIn(name, record["next"]["resumed"])

    def test_us2_8_limit_resumes_a_live_reviewer_or_single_agent_with_the_header(self):
        reviewer = f"reviewer-code-{JOB}-r1"
        cases = (("review", reviewer, {"pr": PR}), ("spec", f"spec-writer-{JOB}", {"round": 0}),
                 ("intake", f"intake-{JOB}", {"round": 0}))
        for stage, name, fields in cases:
            with self.subTest(name=name):
                self.write_record(stage, next={"running": [name], "live": [name], "resumed": [],
                                               "cause": "spec"}, **fields)
                self.assertEqual(self.run_next(name, "--limit"),
                                 [f"RESUME {name}", f"{self.header()}{LIMIT_RESET}"])
                record = self.record()
                self.assertEqual(record["stage"], stage)
                self.assertEqual(record["next"]["running"], [name])
                self.assertEqual(record["next"]["resumed"], [])

    def test_us2_8_limit_spawns_without_h6_or_when_not_live(self):
        cases = (("no H6", FakeAdapter(()), True), ("not live", FakeAdapter(), False))
        for case, adapter, live in cases:
            with self.subTest(case=case):
                name = self.limit_builder_job(live)
                lines = self.run_next(name, "--limit", adapter=adapter)
                self.assertEqual(lines[0], f"SPAWN builder - {name}")
                self.assertEqual(len(lines), 2)
                self.assertTrue(lines[1].endswith(RESUMING.format(n=2)), lines[1])
                self.assertNotIn(LIMIT_RESET.strip(), lines[1])
                record = self.record()
                self.assertEqual((record["stage"], record["round"]), ("build", 2))
                self.assertEqual(record["next"]["resumed"], [])
                self.write_record("review", next={"running": [], "live": [] if not live else
                                                  [f"reviewer-code-{JOB}-r1"], "resumed": [],
                                                  "cause": "spec"})
                self.assertEqual(self.run_next(f"reviewer-code-{JOB}-r1", "--limit",
                                               adapter=adapter),
                                 self.reviewer_spawns()[:2])
                self.assertEqual(self.record()["stage"], "review")

    def test_us2_8_limit_for_a_name_outside_the_step_stops(self):
        self.write_record("review", next={"running": [], "live": [f"builder-{JOB}"],
                                          "resumed": [], "cause": "spec"})
        lines = self.run_next(f"builder-{JOB}", "--limit")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith(f"STOP {JOB}: builder-{JOB} is not an agent of the "
                                            f"job's current step (review)"), lines)
        self.write_record("merged", ended_at="2026-12-01T00:00:00Z")
        self.assertEqual(self.run_next(f"builder-{JOB}", "--limit"), ["DONE merged"])

    def test_us2_8_a_limit_resume_keeps_the_one_missing_file_resume(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                name, _, _, message, _ = self.missing(kind)
                lines = self.run_next(name, "--limit")
                self.assertEqual(lines[0], f"RESUME {name}")
                self.assertTrue(lines[1].endswith(LIMIT_RESET), lines[1])
                self.assertEqual(self.record()["next"]["resumed"], [])
                self.assertEqual(self.run_next(name),
                                 [f"RESUME {name}", f"{self.header()} {message}"])
                self.assertEqual(self.record()["next"]["resumed"], [name])

    # ---- User Story 3: missing files and refusals -------------------------------

    def missing(self, kind, live=True):
        """A job whose <kind> agent returns without its required file.

        Return (name, the step's SPAWN line, the step's prompt, the message without
        the header, the file's path in the job folder).
        """
        shutil.rmtree(self.job_dir)
        self.job_dir.mkdir()
        main = self.main.resolve().as_posix()
        fields, files = {}, {}
        if kind == "reviewer":
            stage, name = "review", f"reviewer-security-{JOB}-r1"
            path = "round-1/review-security.md"
            spawn = f"SPAWN reviewer-security model-c {name}"
            prompt = f"{self.header()} Review round 1."
            message = (f"Your review {path} is missing. It is required: save it with python3 -B "
                       f"{main}/factory/bin/factory_ledger.py review {JOB} security, then reply.")
            fields["pr"] = PR
            files["round-1/review-code.md"] = "VERDICT: PASS\n\nbody\n"
        elif kind == "builder":
            stage, name, path = "build", f"builder-{JOB}", "build.md"
            spawn = f"SPAWN builder - {name}"
            prompt = f"{self.header()} Build round 1. Port: {BUILDER_PORT}."
            message = (f"Build round 1. Port: {BUILDER_PORT}. build.md has no STATUS line for "
                       f"round 1. Finish round 1 and write build.md, then reply.")
            files["spec.md"] = "# Next\n"
        else:
            stage, path = {"intake": ("intake", "intake.md"), "spec-writer": ("spec", "spec.md"),
                           "approver": ("approve", "decision.md")}[kind]
            name = f"{kind}-{JOB}"
            spawn = f"SPAWN {kind} - {name}"
            prompt = self.header()
            message = f"Your file {path} is missing. It is required: write it, then reply."
            if kind == "approver":
                fields["pr"] = PR
                prompt += (f" PR: #{PR}. Final round: 1. Job files: round-1/checks.md. "
                           f"No feedback files.")
            else:
                fields["round"] = 0
        self.write_record(stage, files=files, next={
            "running": [name], "live": [name] if live else [], "resumed": [], "cause": "spec"},
            **fields)
        if kind == "approver":
            self.write_checks()
        return name, spawn, prompt, message, path

    KINDS = ("intake", "spec-writer", "approver", "reviewer", "builder")

    def set_next(self, **fields):
        record = self.record()
        record["next"].update(fields)
        (self.job_dir / "job.json").write_text(json.dumps(record, indent=2) + "\n",
                                               encoding="utf-8", newline="\n")

    def test_us3_1_a_missing_file_resumes_the_agent_once(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                name, _, _, message, _ = self.missing(kind)
                stage = self.record()["stage"]
                self.assertEqual(self.run_next(name),
                                 [f"RESUME {name}", f"{self.header()} {message}"])
                record = self.record()
                self.assertIn(name, record["next"]["running"])
                self.assertEqual(record["next"]["resumed"], [name])
                self.assertEqual(record["stage"], stage)

    def test_us3_1_a_malformed_build_report_resumes_the_builder(self):
        name, _, _, message, _ = self.missing("builder")
        for first in ("STATUS: READY (round 2)", "STATUS: READY", "Done.",
                      "STATUS: BLOCKED (round 2)"):
            with self.subTest(first=first):
                self.set_next(resumed=[])
                self.write("build.md", report(first))
                self.assertEqual(self.run_next(name),
                                 [f"RESUME {name}", f"{self.header()} {message}"])
                self.assertEqual(self.record()["next"]["resumed"], [name])

    def test_us3_2_a_second_miss_stops(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                name, _, _, _, path = self.missing(kind)
                stage = self.record()["stage"]
                self.assertTrue(self.run_next(name)[0].startswith("RESUME "))
                lines = self.run_next(name)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith(f"STOP {JOB}: "), lines)
                self.assertIn(name, lines[0])
                self.assertIn(path, lines[0])
                self.assertFalse((self.job_dir / path).exists())
                self.assertEqual(self.record()["stage"], stage)
                self.assertEqual(self.record()["next"]["resumed"], [name])

    def test_us3_3_a_refused_build_to_gate_move_resumes_then_stops(self):
        name = f"builder-{JOB}"
        self.build_job("STATUS: READY (round 1)",
                       next={"running": [name], "live": [name], "resumed": [], "cause": "spec"})
        (self.workspace / "stray.txt").write_bytes(b"stray\n")
        lines = self.run_next(name)
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[0], f"RESUME {name}")
        command = (f"python3 -B {self.main.resolve().as_posix()}/factory/bin/factory_ledger.py "
                   f"move {JOB} gate refused: ")
        self.assertTrue(lines[1].startswith(f"{self.header()} {command}"), lines[1])
        self.assertIn("uncommitted changes: ?? stray.txt", lines[1])
        self.assertTrue(lines[1].endswith(". Fix it, then reply."), lines[1])
        self.assertEqual(self.gate.calls, [])
        self.assertEqual(self.record()["stage"], "build")
        self.assertEqual(self.record()["next"]["resumed"], [name])
        lines = self.run_next(name)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith(f"STOP {JOB}: {name} "), lines)
        self.assertIn("uncommitted changes: ?? stray.txt", lines[0])
        self.assertEqual(self.gate.calls, [])
        self.assertEqual(self.record()["stage"], "build")

    def test_us3_3_one_resume_per_name_whatever_the_trouble(self):
        name, _, _, _, _ = self.missing("builder")
        self.assertTrue(self.run_next(name)[0].startswith("RESUME "))
        self.write("build.md", report("STATUS: READY (round 1)"))
        (self.workspace / "stray.txt").write_bytes(b"stray\n")
        lines = self.run_next(name)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith(f"STOP {JOB}: {name} "), lines)
        self.assertIn("refused again", lines[0])

    def test_us3_4_a_missing_review_resumes_without_wait(self):
        names = self.review_job({"code": "VERDICT: PASS"}, running=[
            f"reviewer-code-{JOB}-r1", f"reviewer-security-{JOB}-r1"])
        _, _, _, message, _ = self.missing("reviewer")
        self.review_job({"code": "VERDICT: PASS"}, running=list(names))
        lines = self.run_next(names[1])
        self.assertEqual(lines, [f"RESUME {names[1]}", f"{self.header()} {message}"])
        self.assertNotIn("WAIT", lines)
        self.assertEqual(self.record()["next"]["running"], names)

    def test_us3_5_a_refused_move_leaves_the_record_and_stops(self):
        keys = ("stage", "round", "pr", "reviews")
        cases = (("review → approve", "has no valid verdict"),
                 ("spec → build", "not UTF-8"))
        for move, refusal in cases:
            with self.subTest(move=move):
                if move.startswith("review"):
                    # reviews as the sync derives them from the files, so only a move changes them
                    names = self.review_job({"code": "LGTM", "security": "VERDICT: PASS"},
                                            reviews={"code": "invalid", "security": "PASS"})
                    name = names[1]
                else:
                    self.write_record("spec", round=0)
                    (self.job_dir / "spec.md").write_bytes(b"\xff\xfe# Next\n")
                    name = f"spec-writer-{JOB}"
                self.set_next(resumed=[f"intake-{JOB}"], cause="feedback-1")
                record = self.record()
                before = ({key: record.get(key) for key in keys}, record["next"]["cause"],
                          record["next"]["resumed"])
                lines = self.run_next(name)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith("STOP "), lines)
                self.assertIn(refusal, lines[0])
                record = self.record()
                self.assertEqual(({key: record.get(key) for key in keys},
                                  record["next"]["cause"], record["next"]["resumed"]), before)

    def test_us3_6_an_agent_not_live_is_spawned_with_you_are_resuming(self):
        cases = (("not live", True, False), ("no H6", False, True))
        for case, h6, live in cases:
            adapter = FakeAdapter(("H6",) if h6 else ())
            for kind in self.KINDS:
                with self.subTest(case=case, kind=kind):
                    name, spawn, prompt, message, path = self.missing(kind, live=live)
                    lines = self.run_next(name, adapter=adapter)
                    self.assertEqual(lines, [spawn, f"{prompt} You are resuming: {message}"])
                    self.assertFalse(any(line.startswith("RESUME") for line in lines))
                    state = self.record()["next"]
                    self.assertEqual(state["resumed"], [name])
                    self.assertIn(name, state["running"])
                    self.assertIn(name, state["live"])
                    lines = self.run_next(name, adapter=adapter)
                    self.assertEqual(len(lines), 1, lines)
                    self.assertTrue(lines[0].startswith(f"STOP {JOB}: "), lines)
                    self.assertIn(path, lines[0])

    def test_resumes_are_cleared_by_a_move(self):
        name, _, _, message, _ = self.missing("builder")
        self.assertEqual(self.run_next(name), [f"RESUME {name}", f"{self.header()} {message}"])
        self.write("build.md", report("STATUS: READY (round 1)"))
        lines = self.run_next(name, gate=FakeGate(self.workspace, code=1))
        self.assertEqual(lines[:3], [self.moved("build → gate"),
                                     self.moved("gate → build (round 2)"), f"RESUME {name}"])
        record = self.record()
        self.assertEqual((record["stage"], record["round"]), ("build", 2))
        self.assertEqual(record["next"]["resumed"], [])
        lines = self.run_next(name)
        self.assertEqual(lines[0], f"RESUME {name}")
        self.assertIn("build.md has no STATUS line for round 2.", lines[1])
        self.assertEqual(self.record()["next"]["resumed"], [name])

    def test_a_start_call_keeps_the_resumes(self):
        name, _, _, _, _ = self.missing("builder")
        self.run_next(name)
        self.run_next()
        state = self.record()["next"]
        self.assertEqual((state["running"], state["live"], state["resumed"]),
                         ([name], [name], [name]))

    def test_a_missing_resumed_list_is_empty(self):
        for value in (None, "builder", {"a": 1}):
            with self.subTest(value=value):
                name, _, _, message, _ = self.missing("builder")
                record = self.record()
                if value is None:
                    del record["next"]["resumed"]
                else:
                    record["next"]["resumed"] = value
                (self.job_dir / "job.json").write_text(json.dumps(record) + "\n",
                                                       encoding="utf-8", newline="\n")
                self.assertEqual(self.run_next(name),
                                 [f"RESUME {name}", f"{self.header()} {message}"])
                self.assertEqual(self.record()["next"]["resumed"], [name])

    # ---- FR-007, edge cases ------------------------------------------------------

    def test_fr007_the_saved_record_matches_the_printed_actions(self):
        self.write_record("gate", pr=PR, cost_usd=3.0)
        lines = self.run_next()
        record = self.record()
        spawned = [line.split()[3] for line in lines if line.startswith("SPAWN ")]
        self.assertEqual(record["stage"], "review")
        self.assertEqual(record["gate"], "PASS")
        self.assertEqual(record["reviews"], {"code": "pending", "security": "pending"})
        self.assertEqual(record["next"]["running"], spawned)
        self.assertEqual(record["next"]["live"], spawned)
        self.assertEqual(record["cost_usd"], "n/a")
        self.assertEqual(record["metrics"]["groups"][-1]["name"], "Factory")

    def test_fr007_the_save_sets_the_machine_time(self):
        runs = [{"id": "in", "agent": "intake", "start": "2026-12-01T00:00:00Z",
                 "end": "2026-12-01T00:01:00Z"},
                {"id": "b1", "agent": "builder", "machine_seconds": 30.5},
                {"id": "rv", "agent": "reviewer-code", "machine_seconds": 20.0}]
        checks = "GATE: FAIL\n\n## Summary\n- Checks passed: exit 0 after 12.5 seconds.\n"
        self.write_record("build", round=2, next={"running": [], "live": [], "resumed": [],
                                                  "cause": "gate"},
                          files={"agent-runs.json": json.dumps({"runs": runs}),
                                 "round-1/checks.md": checks})
        self.assertNotIn("machine_seconds", self.record())
        self.assertNotIn("machine_phases", self.record())
        self.run_next()
        record = self.record()
        self.assertEqual(record["machine_phases"],
                         {"intake": 60.0, "spec": 0.0, "build": 30.5, "gate": 12.5,
                          "review": 20.0, "approve": 0.0})
        self.assertEqual(record["machine_seconds"], 123.0)

    def test_fr007_the_save_saves_run_copies(self):
        tie = f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/"
        failing = {"id": "b9", "agent": "builder", "finished": True,
                   "start": "2026-12-01T00:00:00Z", "end": "2026-12-01T00:01:00Z",
                   "messages": [{"role": "prompt", "text": f"{tie} Build round 1."},
                                {"role": "agent", "model": "model-x", "usage": {},
                                 "text": "done"}]}
        self.write_record("build")
        self.run_next(adapter=FakeAdapter(("H8",), [failing]))
        copy = json.loads((self.job_dir / "runs" / "b9.json").read_bytes())
        self.assertEqual((copy["id"], copy["agent"], copy["cut_messages"]), ("b9", "builder", 0))
        self.assertEqual(self.record()["metrics_error"], "")

    def test_fr007_the_save_sets_the_cost_from_the_rows(self):
        prices = {"model-b": {"input": 1.0}}
        self.shipped.write_text(json.dumps(dict(CONFIG, prices_usd_per_mtok=prices)),
                                encoding="utf-8")
        tie = f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/"
        run = {"id": "r1", "agent": "builder", "start": "2026-12-01T00:02:00Z",
               "messages": [{"role": "prompt", "text": tie},
                            {"role": "agent", "model": "model-b",
                             "usage": {"input": 2_000_000}}]}
        expired = {"id": "old", "agent": "intake", "start": "2026-12-01T00:00:00Z",
                   "cost_usd": 0.5}
        self.write_record("build", round=2, next={"running": [], "live": [], "resumed": [],
                                                  "cause": "gate"},
                          files={"agent-runs.json": json.dumps({"runs": [expired]})})
        self.run_next(adapter=FakeAdapter(("H8",), [run]))
        rows = json.loads((self.job_dir / "agent-runs.json").read_bytes())["runs"]
        self.assertEqual([row.get("cost_usd") for row in rows], [0.5, 2.0])
        self.assertEqual(self.record()["cost_usd"], 2.5)

    def test_a_failed_sync_keeps_the_moves_and_stops(self):
        tie = f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/"
        run = {"id": "r1", "agent": "spec-writer", "start": "2026-12-01T00:00:00Z",
               "messages": [{"role": "prompt", "text": tie},
                            {"role": "agent", "model": "model-x", "usage": {"input": 5}}]}
        self.write_record("spec", round=0, files={"spec.md": "# Next\n"})
        lines = self.run_next(f"spec-writer-{JOB}", adapter=FakeAdapter(("H8",), [run]))
        self.assertEqual(lines[0], self.moved("spec → build (round 1)"))
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith("STOP the sync failed: "), lines)
        self.assertIn("no price for model model-x", lines[1])
        record = self.record()
        self.assertEqual(record["stage"], "build")
        self.assertEqual(record["next"]["running"], [])

    def test_a_failed_sync_adds_no_resume(self):
        tie = f"Job: {JOB}. Job folder: {self.job_dir.resolve().as_posix()}/"
        run = {"id": "r1", "agent": "spec-writer", "start": "2026-12-01T00:00:00Z",
               "messages": [{"role": "prompt", "text": tie},
                            {"role": "agent", "model": "model-x", "usage": {"input": 5}}]}
        name, _, _, _, _ = self.missing("spec-writer")
        lines = self.run_next(name, adapter=FakeAdapter(("H6", "H8"), [run]))
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("STOP the sync failed: "), lines)
        state = self.record()["next"]
        self.assertEqual((state["running"], state["resumed"]), ([], []))

    def test_the_router_runs_without_the_job_lock(self):
        self.intake("ACCEPT")
        results = []
        thread = threading.Thread(target=lambda: results.append(self.run_next(f"intake-{JOB}")))
        thread.start()
        thread.join(timeout=60)
        self.assertFalse(thread.is_alive(), "the operation held the lock around the Router")
        self.assertEqual(results[0][0],
                         self.moved("intake ACCEPT → spec (reviewers: code, security)"))
        self.assertEqual(self.record()["routed"], ROUTED)

    def test_a_job_merged_by_the_queue_is_done(self):
        self.write_record("review", pr=PR)
        self.forge.merged = True
        factory_moves.move(self.jobs, JOB, "merged", CONFIG, self.forge)
        self.assertEqual(self.run_next(), ["DONE merged"])

    def test_the_approver_file_list_order(self):
        self.write_record("approve", pr=PR, round=2, files={
            "issue.md": "i", "intake.md": "i", "intake-1.md": "old", "spec.md": "s",
            "build.md": "b", "decision.md": "d", "feedback-10.md": "f", "feedback-2.md": "f",
            "decision-10.md": "d", "decision-2.md": "d", "decision-1.md": "d",
            "round-1/checks.md": "c", "round-1/checks.log": "l",
            "round-1/review-security.md": "r", "round-1/review-code.md": "r",
            "round-2/review-code.md": "r"})
        self.write_checks(2)
        prompt = self.run_next()[1]
        self.assertEqual(prompt, f"{self.header()} PR: #{PR}. Final round: 2. Job files: "
                                 f"issue.md, intake.md, spec.md, build.md, feedback-2.md, "
                                 f"feedback-10.md, decision-1.md, decision-2.md, decision-10.md, "
                                 f"round-1/checks.md, round-1/review-code.md, "
                                 f"round-1/review-security.md, round-2/checks.md, "
                                 f"round-2/review-code.md.")

    def test_ports_must_be_configured(self):
        self.shipped.write_text(json.dumps(dict(CONFIG, ports={"base": 5100})), encoding="utf-8")
        self.write_record("build")
        self.assertEqual(self.run_next(),
                         [f"STOP {JOB}: configuration ports.step must be an integer, found null"])

    def test_output_is_utf8_whatever_the_console_encoding(self):
        self.write_record("spec", round=0, files={"spec.md": "# Next\n"})
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="ascii", newline="\n")
        code, err = self.run_next(f"spec-writer-{JOB}", out=out)
        self.assertEqual((code, err), (0, ""))
        text = raw.getvalue().decode("utf-8")
        self.assertTrue(text.startswith(self.moved("spec → build (round 1)") + "\n"), text)

    # ---- the command line ---------------------------------------------------------

    def test_command_line(self):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(["next", "--help"], out=out, err=err)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn("<name>", out.getvalue())
        self.assertIn("--limit", out.getvalue())
        for argv, phrase in ((["next", "999-nothing"], "no job 999-nothing"),
                             (["next", JOB, "--limit"], "--limit needs")):
            with self.subTest(argv=argv):
                self.write_record("build")
                out, err = io.StringIO(), io.StringIO()
                code = factory_ledger.main(argv, jobs_dir=self.jobs, shipped_path=self.shipped,
                                           local_path=self.local, hosts_dir=self.hosts,
                                           forge=self.forge, adapter=self.adapter, out=out,
                                           err=err)
                self.assertEqual((code, out.getvalue()), (2, ""))
                self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
                self.assertIn(phrase, err.getvalue())

    def test_command_runs_as_a_script(self):
        done = subprocess.run([sys.executable, "-B", str(BIN_DIR / "factory_ledger.py"), "next",
                               "--help"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--limit", done.stdout)

    def test_the_default_gate_maps_exit_codes(self):
        gate = factory_next.default_gate(self.hosts, self.main, {})
        with mock.patch.object(factory_gate, "gate", return_value=(
                "FAIL", JOB, f"{JOB}/round-1/checks.md", ["checks exited 1"], None)):
            self.assertEqual(gate(self.jobs, JOB, CONFIG),
                             (1, f"GATE: FAIL {JOB}/round-1/checks.md: checks exited 1"))
        with mock.patch.object(factory_gate, "gate", return_value=(
                "PASS", JOB, f"{JOB}/round-1/checks.md", [], None)):
            self.assertEqual(gate(self.jobs, JOB, CONFIG)[0], 0)
        with mock.patch.object(factory_gate, "gate",
                               side_effect=factory_gate.GateError("no POSIX shell")):
            self.assertEqual(gate(self.jobs, JOB, CONFIG), (2, "factory_gate: no POSIX shell"))


class DecisionRecordTest(unittest.TestCase):
    def test_adr_0035_and_agents_md(self):
        text = (ROOT / "docs" / "decisions" / "0035-next-action.md").read_text(
            encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("It prints a job's next action with `python3 -B factory/bin/"
                      "factory_ledger.py next <job> [<name> [--limit]]`.", agents)
        self.assertIn("next <job> [<name> [--limit]]", factory_ledger.__doc__)

    def test_adr_0039(self):
        text = (ROOT / "docs" / "decisions" / "0039-next-action-retries.md").read_text(
            encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        self.assertIn("ADR 0035", text)


if __name__ == "__main__":
    unittest.main()
