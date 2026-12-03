"""Tests for the Job Ledger's move operation (spec 002, User Stories 1 and 2).

Every test builds its job folders, configuration and hosts folder in a
temporary directory. Moves that need a workspace get a temporary git work repo
whose origin is a temporary bare repo, and the forge is a fake client. Nothing
touches the product's jobs folder, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_forge
import factory_ledger

HOST = "fake-host"
CONFIG = {
    "max_rounds": 3,
    "base_branch": "main",
    "host": HOST,
    "models": {"small": "model-a", "medium": "model-b", "large": "model-c"},
    "protected_paths": [],
}
JOB = "004-dark-mode"
BRANCH = f"factory/{JOB}"
ISSUE = 12
SPEC = "# Dark mode for the dashboard\n\n## Summary\n- spec text\n"
SUMMARY = "- Adds a dark theme\n- Keeps the light theme"
PR_URL = "https://forge.example/owner/repo/pull/{}"


def build_report(first="STATUS: READY (round 1)"):
    return f"{first}\n\n# Build: dark mode\n\n## Summary\n{SUMMARY}\n\n## Changes\nmore\n"


class FakeForge:
    """Stands in for the forge client and records every call."""

    def __init__(self, open_prs=()):
        self.prs = [dict(pr) for pr in open_prs]
        self.calls = []
        self.next_number = 42

    def open_prs(self, cwd, head):
        self.calls.append(("open_prs", head))
        return [dict(pr) for pr in self.prs]

    def create_draft_pr(self, cwd, base, head, title, body):
        self.calls.append(("create_draft_pr", base, head, title, body))
        pr = {"number": self.next_number, "url": PR_URL.format(self.next_number)}
        self.prs.append(pr)
        return dict(pr)

    def creations(self):
        return [c for c in self.calls if c[0] == "create_draft_pr"]


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout.decode().strip()


class LedgerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.jobs = self.dir / "factory" / "jobs"
        self.jobs.mkdir(parents=True)
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8"
        )
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        self.forge = FakeForge()

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage, job=JOB, jobs=None, files=None, **fields):
        folder = (jobs or self.jobs) / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "round": 1, "cost_usd": 1.5}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        for name, text in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        return folder

    def record_bytes(self, job=JOB):
        return (self.jobs / job / "job.json").read_bytes()

    def record(self, job=JOB):
        return json.loads(self.record_bytes(job))

    def make_repos(self, changelog=None, ahead=True):
        """A bare origin with main, and a work repo on the job branch."""
        origin = self.dir / "origin.git"
        work = self.dir / "work"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.dir, "init", "-q", "-b", "main", str(work))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(work, "config", key, value)
        (work / "README.md").write_bytes(b"base\n")
        if changelog is not None:
            (work / "CHANGELOG.md").write_bytes(changelog)
        git(work, "add", ".")
        git(work, "commit", "-q", "-m", "Base")
        git(work, "remote", "add", "origin", str(origin))
        git(work, "push", "-q", "-u", "origin", "main")
        git(work, "checkout", "-q", "-b", BRANCH)
        if ahead:
            (work / "feature.txt").write_bytes(b"feature\n")
            git(work, "add", "feature.txt")
            git(work, "commit", "-q", "-m", "Add the feature")
        self.origin = origin
        self.work = work
        return work

    def origin_ref(self, branch=BRANCH):
        done = subprocess.run(
            ["git", "-C", str(self.origin), "rev-parse", "-q", "--verify", f"refs/heads/{branch}"],
            capture_output=True,
        )
        return done.stdout.decode().strip() if done.returncode == 0 else None

    def build_job(self, report=None, spec=SPEC, round_=1, **fields):
        files = {"build.md": build_report() if report is None else report}
        if spec is not None:
            files["spec.md"] = spec
        return self.make_job("build", files=files, round=round_,
                             workspace=str(self.work), **fields)

    def run_main(self, *argv, jobs=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(
            list(argv), jobs_dir=jobs or self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, forge=self.forge, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def assert_refused(self, argv, *phrases, job=JOB):
        before = self.record_bytes(job)
        code, out, err = self.run_main(*argv)
        self.assertEqual(code, 1, err)
        self.assertEqual(out, "")
        self.assertEqual(len(err.splitlines()), 1, err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual(self.record_bytes(job), before)
        return err

    # ---- scenario 1 and SC-001: the legal-move table -----------------------

    def test_intake_to_build_is_not_a_legal_transition(self):
        self.make_job("intake")
        self.assert_refused(["move", JOB, "build"], "not a legal transition")

    def test_every_pair_outside_the_table_is_refused(self):
        table = {
            "intake": {"needs-info", "rejected", "spec"},
            "needs-info": {"intake", "rejected"},
            "spec": {"build"},
            "build": {"gate", "needs-human"},
            "gate": {"review", "build", "needs-human"},
            "review": {"approve", "build", "needs-human"},
            "approve": {"merging", "needs-human"},
            "merging": {"needs-human"},
            "needs-human": {"build", "rejected"},
            "merged": set(),
            "rejected": set(),
        }
        for current in ("intake", "needs-info", "spec", "build", "gate", "review", "approve",
                        "merging", "needs-human"):
            table[current].add("merged")
        self.assertEqual(set(factory_ledger.STAGES), set(table))
        for current in factory_ledger.STAGES:
            for to in factory_ledger.STAGES + ("bogus",):
                with self.subTest(current=current, to=to):
                    job = f"001-{current}-{to}"
                    self.make_job(current, job=job)
                    before = self.record_bytes(job)
                    code, _, err = self.run_main("move", job, to)
                    if to in table[current]:
                        self.assertNotIn("not a legal transition", err)
                    else:
                        self.assertEqual(code, 1)
                        self.assertIn("not a legal transition", err)
                        self.assertEqual(len(err.splitlines()), 1)
                        self.assertEqual(self.record_bytes(job), before)

    def test_an_unknown_current_stage_is_not_a_legal_transition(self):
        self.make_job("drafting")
        self.assert_refused(["move", JOB, "spec"], "not a legal transition")

    def test_stage_sets(self):
        self.assertEqual(factory_ledger.STAGES, (
            "intake", "needs-info", "spec", "build", "gate", "review", "approve",
            "merging", "needs-human", "merged", "rejected"))
        self.assertEqual(set(factory_ledger.TERMINAL), {"merged", "rejected"})
        self.assertEqual(set(factory_ledger.WAITING), {"needs-info", "needs-human"})
        self.assertEqual(set(factory_ledger.RUNNING), {
            "intake", "spec", "build", "gate", "review", "approve", "merging"})

    def test_moves_of_other_stories_are_not_supported_yet(self):
        self.make_repos()
        head = git(self.work, "rev-parse", "HEAD")
        self.make_job("gate", workspace=str(self.work),
                      files={"round-1/checks.md": f"GATE: PASS\nCOMMIT: {head}\n"})
        self.assert_refused(["move", JOB, "review"], "not supported yet")
        self.make_job("build", job="006-blocked",
                      files={"build.md": build_report("STATUS: BLOCKED (round 1)")})
        self.assert_refused(["move", "006-blocked", "needs-human"], "not supported yet",
                            job="006-blocked")

    # ---- scenario 2: the intake decision -----------------------------------

    def test_intake_reject_refuses_spec_naming_both_decisions(self):
        self.make_job("intake", files={"intake.md": "DECISION: REJECT\n\n## Summary\n"},
                      routed={"code": {"tier": "medium"}})
        err = self.assert_refused(["move", JOB, "spec"], "REJECT", "ACCEPT")
        self.assertIn("DECISION: REJECT", err)

    def test_intake_decisions_allow_their_moves(self):
        for to, decision in (("spec", "ACCEPT"), ("needs-info", "NEEDS-INFO"),
                             ("rejected", "REJECT")):
            with self.subTest(to=to):
                job, fields = f"002-{to}", {}
                if to == "spec":
                    # intake -> spec resets the workspace (spec 004), so it needs one.
                    job = JOB
                    self.make_repos(ahead=False)
                    fields["workspace"] = str(self.work)
                self.make_job("intake", job=job, routed={"code": {"tier": "medium"}},
                              files={"intake.md": f"risk: low\ndecision: {decision}\n\nbody\n"},
                              **fields)
                code, out, err = self.run_main("move", job, to)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out, f"{job}: {to} (round 1)\n")
                record = self.record(job)
                self.assertEqual(record["stage"], to)
                self.assertEqual(record["cost_usd"], 1.5)
                raw = (self.jobs / job / "job.json").read_bytes()
                self.assertNotIn(b"\r\n", raw)

    def test_intake_refusals(self):
        cases = (
            ("no-file", None, "no intake file"),
            ("no-decision", "RISK: low\n\nDECISION: ACCEPT\n", "no DECISION header"),
        )
        for job, text, phrase in cases:
            with self.subTest(job=job):
                files = {"intake.md": text} if text is not None else {}
                self.make_job("intake", job=job, files=files,
                              routed={"code": {"tier": "medium"}})
                self.assert_refused(["move", job, "spec"], phrase, "ACCEPT", job=job)

    def test_intake_to_spec_needs_routing(self):
        self.make_job("intake", files={"intake.md": "DECISION: ACCEPT\n"})
        self.assert_refused(["move", JOB, "spec"], "routed")

    # ---- scenarios 3 and 4: the build report -------------------------------

    def test_ready_report_from_another_round_is_refused(self):
        self.make_repos()
        self.build_job(report=build_report("STATUS: READY (round 1)"), round_=2)
        err = self.assert_refused(["move", JOB, "gate"], "round 1", "round 2")
        self.assertEqual(self.forge.calls, [])
        self.assertIsNone(self.origin_ref())
        self.assertIn("READY for round 1", err)

    def test_ready_report_with_no_round_is_refused(self):
        self.make_repos()
        self.build_job(report=build_report("STATUS: READY"))
        self.assert_refused(["move", JOB, "gate"], "names no round")
        self.assertEqual(self.forge.calls, [])

    def test_other_build_reports_are_refused(self):
        self.make_repos()
        cases = (
            ("blocked", build_report("STATUS: BLOCKED (round 1)"),
             "first line is 'STATUS: BLOCKED (round 1)'"),
            ("missing", None, "no build report"),
            ("empty", "", "first line is empty"),
        )
        for job, report, phrase in cases:
            with self.subTest(job=job):
                files = {"spec.md": SPEC}
                if report is not None:
                    files["build.md"] = report
                self.make_job("build", job=job, files=files, workspace=str(self.work))
                self.assert_refused(["move", job, "gate"], phrase, job=job)
        self.assertEqual(self.forge.calls, [])

    # ---- scenario 5: the gate record names HEAD ----------------------------

    def gate_job(self, checks):
        self.make_repos()
        files = {"round-1/checks.md": checks} if checks is not None else {}
        return self.make_job("gate", files=files, workspace=str(self.work))

    def test_gate_record_for_another_commit_refuses_every_move(self):
        self.gate_job("GATE: PASS\nCOMMIT: " + "0" * 40 + "\n")
        for to in ("review", "build", "needs-human"):
            with self.subTest(to=to):
                self.assert_refused(["move", JOB, to], "run the gate again")

    def test_missing_gate_record_or_commit_is_refused(self):
        self.gate_job(None)
        self.assert_refused(["move", JOB, "review"], "no gate record", "run the gate again")
        (self.jobs / JOB / "round-1").mkdir()
        (self.jobs / JOB / "round-1" / "checks.md").write_text("GATE: PASS\n", encoding="utf-8")
        self.assert_refused(["move", JOB, "review"], "no COMMIT", "run the gate again")

    def test_gate_record_for_head_passes_the_commit_check(self):
        self.gate_job(None)
        path = self.jobs / JOB / "round-1" / "checks.md"
        path.parent.mkdir()
        path.write_text(f"GATE: PASS\nCOMMIT: {git(self.work, 'rev-parse', 'HEAD')}\n",
                        encoding="utf-8")
        err = self.assert_refused(["move", JOB, "review"], "not supported yet")
        self.assertNotIn("run the gate again", err)

    def test_illegal_move_from_gate_names_the_table_first(self):
        self.gate_job("GATE: PASS\nCOMMIT: " + "0" * 40 + "\n")
        self.assert_refused(["move", JOB, "approve"], "not a legal transition")

    # ---- scenario 6: the workspace ------------------------------------------

    def test_workspace_problems_are_refused_before_any_push(self):
        lines = []
        for case in ("other-branch", "detached", "uncommitted", "not-ahead"):
            with self.subTest(case=case):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                self.dir = Path(tmp.name)
                self.jobs = self.dir / "factory" / "jobs"
                self.jobs.mkdir(parents=True)
                self.forge = FakeForge()
                work = self.make_repos(ahead=case != "not-ahead")
                if case == "other-branch":
                    git(work, "checkout", "-q", "-b", "elsewhere")
                elif case == "detached":
                    git(work, "checkout", "-q", "--detach")
                elif case == "uncommitted":
                    (work / "stray.txt").write_bytes(b"untracked\n")
                self.build_job()
                err = self.assert_refused(["move", JOB, "gate"])
                lines.append(err.split(": ", 1)[1])
                self.assertIsNone(self.origin_ref())
                self.assertEqual(self.forge.calls, [])
        self.assertIn("is on branch elsewhere", lines[0])
        self.assertIn("detached HEAD", lines[1])
        self.assertIn("uncommitted changes", lines[2])
        self.assertIn("stray.txt", lines[2])
        self.assertIn("no commit on top of origin/main", lines[3])
        self.assertEqual(len(set(lines)), 4)

    def test_tracked_change_is_uncommitted(self):
        work = self.make_repos()
        (work / "feature.txt").write_bytes(b"changed\n")
        self.build_job()
        self.assert_refused(["move", JOB, "gate"], "uncommitted changes")
        self.assertIsNone(self.origin_ref())

    # ---- scenario 7: publishing ---------------------------------------------

    def test_publishes_the_branch_and_opens_a_draft_pr(self):
        work = self.make_repos()
        git(work, "branch", "other-local")
        self.build_job()
        code, out, err = self.run_main("move", JOB, "gate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: gate (round 1)\n")
        head = git(work, "rev-parse", "HEAD")
        self.assertEqual(self.origin_ref(), head)
        self.assertIsNone(self.origin_ref("other-local"))
        self.assertEqual(self.forge.creations(), [(
            "create_draft_pr", "main", BRANCH, "Dark mode for the dashboard",
            f"Closes #{ISSUE}\n\n{SUMMARY}",
        )])
        record = self.record()
        self.assertEqual(record["stage"], "gate")
        self.assertEqual(record["pr"], 42)
        self.assertEqual(record["pr_url"], PR_URL.format(42))
        self.assertEqual(record["branch"], BRANCH)
        self.assertEqual(record["cost_usd"], 1.5)
        self.assertEqual(git(work, "log", "-1", "--format=%s"), "Add the feature")

    def test_reuses_an_open_pr(self):
        self.make_repos()
        self.forge = FakeForge(open_prs=[{"number": 7, "url": PR_URL.format(7)}])
        self.build_job()
        code, out, err = self.run_main("move", JOB, "gate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.forge.creations(), [])
        self.assertEqual(self.origin_ref(), git(self.work, "rev-parse", "HEAD"))
        record = self.record()
        self.assertEqual((record["pr"], record["pr_url"]), (7, PR_URL.format(7)))
        self.assertEqual(record["stage"], "gate")

    def test_more_than_one_open_pr_is_refused(self):
        self.make_repos()
        self.forge = FakeForge(open_prs=[{"number": 7, "url": PR_URL.format(7)},
                                         {"number": 8, "url": PR_URL.format(8)}])
        self.build_job()
        self.assert_refused(["move", JOB, "gate"], "more than one open PR")
        self.assertEqual(self.forge.creations(), [])

    def test_missing_spec_heading_or_summary_is_refused_before_pushing(self):
        self.make_repos()
        cases = (
            ("no-heading", SPEC.replace("# Dark", "Dark"), build_report(), "no '# ' heading"),
            ("no-spec", None, build_report(), "no spec file"),
            ("no-summary", SPEC, "STATUS: READY (round 1)\n\n## Changes\nx\n", "no ## Summary"),
        )
        for job, spec, report, phrase in cases:
            with self.subTest(job=job):
                files = {"build.md": report}
                if spec is not None:
                    files["spec.md"] = spec
                git(self.work, "checkout", "-q", "-b", f"factory/{job}")
                self.make_job("build", job=job, files=files, workspace=str(self.work))
                self.assert_refused(["move", job, "gate"], phrase, job=job)
                self.assertIsNone(self.origin_ref(f"factory/{job}"))
        self.assertEqual(self.forge.calls, [])

    def test_forge_failure_leaves_the_job_in_build(self):
        self.make_repos()
        self.build_job()

        def fail(*args):
            raise factory_forge.ForgeError("gh pr create failed: boom")

        self.forge.create_draft_pr = fail
        self.assert_refused(["move", JOB, "gate"], "boom")
        self.assertEqual(self.record()["stage"], "build")

    # ---- scenario 8: the changelog PR number --------------------------------

    def add_changelog_entry(self, work, text):
        (work / "CHANGELOG.md").write_bytes(text)
        git(work, "commit", "-q", "-am", "Add the changelog entry")

    def test_numbers_the_heading_the_branch_adds(self):
        base = b"# Changelog\n\n## #PRNUM: old\n- old entry\n\n## #3: older\n"
        work = self.make_repos(changelog=base)
        self.add_changelog_entry(work, b"# Changelog\n\n## #PRNUM: new\n- new entry\n\n"
                                       b"## #PRNUM: old\n- old entry\n\n## #3: older\n")
        before = git(work, "rev-parse", "HEAD")
        self.build_job()
        code, out, err = self.run_main("move", JOB, "gate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(git(work, "log", "-1", "--format=%s"),
                         "Set the PR number in the changelog entry")
        self.assertEqual(git(work, "rev-parse", "HEAD~1"), before)
        self.assertEqual(git(work, "diff", "--name-only", "HEAD~1", "HEAD"), "CHANGELOG.md")
        self.assertEqual((work / "CHANGELOG.md").read_bytes(),
                         b"# Changelog\n\n## #42: new\n- new entry\n\n"
                         b"## #PRNUM: old\n- old entry\n\n## #3: older\n")
        self.assertEqual(git(work, "status", "--porcelain"), "")
        self.assertEqual(self.origin_ref(), git(work, "rev-parse", "HEAD"))
        self.assertEqual(self.record()["pr"], 42)

    def test_crlf_changelog_keeps_its_line_endings(self):
        base = b"# Changelog\r\n\r\n## #PRNUM: old\r\n"
        work = self.make_repos(changelog=base)
        self.add_changelog_entry(work, b"# Changelog\r\n\r\n## #PRNUM: new\r\n- entry\r\n\r\n"
                                       b"## #PRNUM: old\r\n")
        self.build_job()
        code, _, err = self.run_main("move", JOB, "gate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((work / "CHANGELOG.md").read_bytes(),
                         b"# Changelog\r\n\r\n## #42: new\r\n- entry\r\n\r\n## #PRNUM: old\r\n")
        committed = subprocess.run(["git", "-C", str(work), "show", "HEAD:CHANGELOG.md"],
                                   capture_output=True).stdout
        self.assertEqual(committed, (work / "CHANGELOG.md").read_bytes())
        self.assertEqual(self.origin_ref(), git(work, "rev-parse", "HEAD"))

    def test_no_added_heading_makes_no_commit(self):
        work = self.make_repos(changelog=b"## #PRNUM: old\n")
        before = git(work, "rev-parse", "HEAD")
        self.build_job()
        code, _, err = self.run_main("move", JOB, "gate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(git(work, "rev-parse", "HEAD"), before)
        self.assertEqual((work / "CHANGELOG.md").read_bytes(), b"## #PRNUM: old\n")

    def test_publishing_again_is_safe(self):
        work = self.make_repos(changelog=b"# Changelog\n")
        self.add_changelog_entry(work, b"# Changelog\n\n## #PRNUM: new\n")
        self.build_job()
        self.assertEqual(self.run_main("move", JOB, "gate")[0], 0)
        head = git(work, "rev-parse", "HEAD")
        record = self.record()
        record["stage"] = "build"
        (self.jobs / JOB / "job.json").write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.run_main("move", JOB, "gate")[0], 0)
        self.assertEqual(git(work, "rev-parse", "HEAD"), head)
        self.assertEqual(len(self.forge.creations()), 1)

    # ---- User Story 2, scenario 1: spec -> build starts round 1 --------------

    def test_spec_to_build_starts_round_one(self):
        self.make_job("spec", files={"spec.md": SPEC}, round=0, gate="PASS",
                      reviews={"code": "PASS"})
        code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: build (round 1)\n")
        self.assertTrue((self.jobs / JOB / "round-1").is_dir())
        record = self.record()
        self.assertEqual(record["stage"], "build")
        self.assertEqual(record["round"], 1)
        self.assertIsNone(record["gate"])
        self.assertEqual(record["reviews"], {})
        self.assertEqual(record["next"]["cause"], "spec")
        self.assertEqual(record["round_limit"], 3)
        self.assertIsNone(record["ended_at"])
        self.assertEqual(record["cost_usd"], 1.5)

    def test_spec_to_build_without_spec_is_refused(self):
        self.make_job("spec", round=0)
        self.assert_refused(["move", JOB, "build"], "spec.md")
        self.assertFalse((self.jobs / JOB / "round-1").exists())

    def test_spec_to_build_keeps_a_valid_round_limit_and_counts_a_missing_round_as_zero(self):
        folder = self.make_job("spec", files={"spec.md": SPEC}, round_limit=5)
        record = self.record()
        del record["round"]
        (folder / "job.json").write_text(json.dumps(record), encoding="utf-8")
        code, out, _ = self.run_main("move", JOB, "build")
        self.assertEqual((code, out), (0, f"{JOB}: build (round 1)\n"))
        self.assertEqual(self.record()["round_limit"], 5)

    def test_spec_to_build_with_a_bad_round_is_refused(self):
        self.make_job("spec", files={"spec.md": SPEC}, round="two")
        self.assert_refused(["move", JOB, "build"], "round number")

    # ---- User Story 2, scenarios 2 and 3: a failed gate ---------------------

    def failed_gate_job(self, round_, verdict="FAIL", **fields):
        self.make_repos()
        head = git(self.work, "rev-parse", "HEAD")
        files = {f"round-{round_}/checks.md": f"GATE: {verdict}\nCOMMIT: {head}\n\nlog\n"}
        return self.make_job("gate", files=files, round=round_, workspace=str(self.work),
                             gate=verdict.split()[0], **fields)

    def test_gate_failure_before_the_last_round_goes_to_build(self):
        folder = self.failed_gate_job(2, round_limit=3, reviews={"code": "pending"})
        self.assert_refused(["move", JOB, "needs-human"], "go to build")
        self.assertFalse((folder / "decision.md").exists())
        code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: build (round 3)\n")
        self.assertTrue((folder / "round-3").is_dir())
        record = self.record()
        self.assertEqual((record["round"], record["round_limit"]), (3, 3))
        self.assertIsNone(record["gate"])
        self.assertEqual(record["reviews"], {})
        self.assertEqual(record["next"]["cause"], "gate")
        self.assertFalse((folder / "decision.md").exists())

    def test_gate_failure_in_the_last_round_escalates(self):
        folder = self.failed_gate_job(3, round_limit=3)
        self.assert_refused(["move", JOB, "build"], "go to needs-human")
        self.assertFalse((folder / "round-4").exists())
        self.assertFalse((folder / "decision.md").exists())
        code, out, err = self.run_main("move", JOB, "needs-human")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: needs-human (round 3)\n")
        record = self.record()
        self.assertEqual(record["stage"], "needs-human")
        self.assertEqual(record["round"], 3)
        self.assertTrue(record["ended_at"])
        raw = (folder / "decision.md").read_bytes()
        self.assertNotIn(b"\r\n", raw)
        text = raw.decode("utf-8")
        self.assertEqual(text.splitlines()[0], "ESCALATE")
        self.assertTrue(text.startswith("ESCALATE\n\n## Why\n"))
        self.assertIn("round-3/checks.md", text.split("## Why", 1)[1])
        self.assertIn("round 3 of 3", text)

    def test_escalation_replaces_an_earlier_decision(self):
        folder = self.failed_gate_job(3, round_limit=2)
        (folder / "decision.md").write_text("APPROVE\n\nold\n", encoding="utf-8")
        self.assertEqual(self.run_main("move", JOB, "needs-human")[0], 0)
        text = (folder / "decision.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("ESCALATE\n"))
        self.assertNotIn("old", text)

    def test_gate_pass_refuses_build_and_needs_human(self):
        self.failed_gate_job(2, verdict="PASS (flaky: test_x)", round_limit=3)
        for to in ("build", "needs-human"):
            with self.subTest(to=to):
                err = self.assert_refused(["move", JOB, to], "GATE: FAIL")
                self.assertIn("GATE: PASS", err)
        self.assertFalse((self.jobs / JOB / "round-3").exists())
        self.assertFalse((self.jobs / JOB / "decision.md").exists())

    def test_gate_record_without_a_verdict_is_refused(self):
        self.make_repos()
        head = git(self.work, "rev-parse", "HEAD")
        self.make_job("gate", workspace=str(self.work), round_limit=3,
                      files={"round-1/checks.md": f"COMMIT: {head}\n"})
        self.assert_refused(["move", JOB, "build"], "no GATE header", "GATE: FAIL")

    def test_gate_failure_needs_a_round_limit(self):
        for job, limit in (("007-missing", None), ("008-text", "3"), ("009-zero", 0)):
            with self.subTest(limit=limit):
                fields = {} if limit is None else {"round_limit": limit}
                self.dir = Path(tempfile.mkdtemp(dir=self.dir))
                self.make_repos()
                head = git(self.work, "rev-parse", "HEAD")
                self.make_job("gate", job=job, round=2, workspace=str(self.work),
                              files={"round-2/checks.md": f"GATE: FAIL\nCOMMIT: {head}\n"},
                              **fields)
                for to in ("build", "needs-human"):
                    self.assert_refused(["move", job, to], "round_limit", job=job)

    # ---- User Story 2, scenario 4: review changes -------------------------

    ROUTED = {"code": {"tier": "medium"}, "security": {"tier": "large"},
              "ux": {"tier": "medium"}}

    def review_job(self, round_, round_limit, verdicts, job=JOB, routed=None):
        files = {f"round-{round_}/review-{name}.md": f"VERDICT: {verdict}\n\nbody\n"
                 for name, verdict in verdicts.items()}
        return self.make_job("review", job=job, files=files, round=round_,
                             round_limit=round_limit,
                             routed=self.ROUTED if routed is None else routed,
                             reviews=dict(verdicts))

    def test_review_changes_in_the_last_round_escalates(self):
        folder = self.review_job(3, 3, {"code": "CHANGES", "security": "PASS",
                                        "ux": "CHANGES"})
        self.assert_refused(["move", JOB, "build"], "needs-human")
        self.assertFalse((folder / "decision.md").exists())
        code, out, err = self.run_main("move", JOB, "needs-human")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: needs-human (round 3)\n")
        text = (folder / "decision.md").read_text(encoding="utf-8")
        self.assertEqual(text.splitlines()[0], "ESCALATE")
        why = text.split("\n## Why\n", 1)[1]
        self.assertIn("code", why)
        self.assertIn("ux", why)
        self.assertNotIn("security", why)
        self.assertEqual(self.record()["stage"], "needs-human")

    def test_review_changes_before_the_last_round_goes_to_build(self):
        folder = self.review_job(1, 3, {"code": "CHANGES", "security": "PASS"})
        self.assert_refused(["move", JOB, "needs-human"], "build")
        code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: build (round 2)\n")
        self.assertTrue((folder / "round-2").is_dir())
        record = self.record()
        self.assertEqual(record["round"], 2)
        self.assertEqual(record["reviews"], {})
        self.assertIsNone(record["gate"])
        self.assertEqual(record["next"]["cause"], "review")
        self.assertFalse((folder / "decision.md").exists())

    def test_review_without_routed_changes_is_refused(self):
        cases = (
            ("010-all-pass", {"code": "PASS", "security": "PASS", "ux": "PASS"}, None),
            ("011-missing", {}, None),
            ("012-not-routed", {"code": "PASS", "extra": "CHANGES"}, {"code": {}}),
            ("013-not-first-line", {"code": "PASS\nVERDICT: CHANGES"}, {"code": {}}),
        )
        for job, verdicts, routed in cases:
            with self.subTest(job=job):
                self.review_job(2, 3, verdicts, job=job, routed=routed)
                for to in ("build", "needs-human"):
                    err = self.assert_refused(["move", job, to], "no routed reviewer",
                                              "round 2", job=job)
                    self.assertIn("VERDICT: CHANGES", err)
                self.assertFalse((self.jobs / job / "round-3").exists())

    def test_review_changes_need_a_round_limit(self):
        self.review_job(2, None, {"code": "CHANGES"})
        self.assert_refused(["move", JOB, "build"], "round_limit")

    # ---- User Story 2, scenario 5: feedback --------------------------------

    def escalated_job(self, feedback=(1, 2), later=True, decision=True, **fields):
        folder = self.make_job("needs-human", round=3, round_limit=3,
                               ended_at="2026-01-01T00:00:00Z", **fields)
        moment = time.time() - 1000
        if decision:
            (folder / "decision.md").write_text("ESCALATE\n\n## Why\nx\n", encoding="utf-8")
            os.utime(folder / "decision.md", (moment, moment))
        for k in feedback:
            path = folder / f"feedback-{k}.md"
            path.write_text(f"feedback {k}\n", encoding="utf-8")
            stamp = moment + 10 if later else moment
            os.utime(path, (stamp, stamp))
        return folder

    def test_feedback_raises_the_round_limit(self):
        folder = self.escalated_job(feedback=(1, 2))
        code, out, err = self.run_main("move", JOB, "build")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: build (round 4)\n")
        self.assertTrue((folder / "round-4").is_dir())
        record = self.record()
        self.assertEqual(record["round_limit"], 6)
        self.assertEqual(record["round"], 4)
        self.assertEqual(record["next"]["cause"], "feedback-2")
        self.assertIsNone(record["ended_at"])

    def test_newest_feedback_is_the_highest_number(self):
        folder = self.escalated_job(feedback=(2, 10))
        os.utime(folder / "feedback-2.md", None)
        self.assertEqual(self.run_main("move", JOB, "build")[0], 0)
        self.assertEqual(self.record()["next"]["cause"], "feedback-10")

    def test_feedback_refusals(self):
        cases = (
            ("014-no-feedback", {"feedback": ()}, "no feedback file"),
            ("015-not-newer", {"later": False}, "feedback-2.md is not newer than decision.md"),
            ("016-no-decision", {"decision": False}, "no decision file decision.md"),
        )
        for job, options, phrase in cases:
            with self.subTest(job=job):
                folder = self.escalated_job(job=job, **options)
                self.assert_refused(["move", job, "build"], phrase, job=job)
                self.assertFalse((folder / "round-4").exists())

    # ---- User Story 2: end time and next (FR-008, FR-015) ------------------

    def test_waiting_stage_sets_the_end_time_and_running_stage_clears_it(self):
        self.make_job("intake", files={"intake.md": "DECISION: NEEDS-INFO\n"})
        self.assertEqual(self.run_main("move", JOB, "needs-info")[0], 0)
        ended = self.record()["ended_at"]
        self.assertRegex(ended, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        moment = datetime.fromisoformat(ended.replace("Z", "+00:00"))
        self.assertEqual(moment.utcoffset(), timedelta(0))
        self.assertLess(abs(datetime.now(timezone.utc) - moment), timedelta(minutes=5))
        self.escalated_job(job="017-feedback")
        self.assertEqual(self.record("017-feedback")["ended_at"], "2026-01-01T00:00:00Z")
        self.assertEqual(self.run_main("move", "017-feedback", "build")[0], 0)
        self.assertIsNone(self.record("017-feedback")["ended_at"])

    def test_every_move_clears_resumed(self):
        next_ = {"running": ["builder"], "live": ["builder"], "resumed": ["builder"],
                 "cause": "spec"}
        self.make_job("intake", files={"intake.md": "DECISION: NEEDS-INFO\n"}, next=next_)
        self.assertEqual(self.run_main("move", JOB, "needs-info")[0], 0)
        self.assertEqual(self.record()["next"], {"running": ["builder"], "live": ["builder"],
                                                 "resumed": [], "cause": "spec"})
        self.make_job("intake", job="018-no-next",
                      files={"intake.md": "DECISION: NEEDS-INFO\n"})
        self.assertNotIn("next", self.record("018-no-next"))
        self.assertEqual(self.run_main("move", "018-no-next", "needs-info")[0], 0)
        self.assertEqual(self.record("018-no-next")["next"],
                         {"running": [], "live": [], "resumed": [], "cause": ""})

    def test_publishing_sets_ended_at_to_null_and_clears_resumed(self):
        self.make_repos()
        self.build_job(ended_at="2026-01-01T00:00:00Z",
                       next={"running": [], "live": [], "resumed": ["builder"], "cause": "spec"})
        self.assertEqual(self.run_main("move", JOB, "gate")[0], 0)
        record = self.record()
        self.assertIsNone(record["ended_at"])
        self.assertEqual(record["next"]["resumed"], [])
        self.assertEqual(record["next"]["cause"], "spec")

    # ---- edge cases: naming a job, the command line ------------------------

    def test_issue_number_names_the_job(self):
        results = []
        for form in (JOB, str(ISSUE)):
            jobs = self.dir / f"jobs-{len(results)}"
            self.make_job("intake", jobs=jobs, files={"intake.md": "DECISION: NEEDS-INFO\n"})
            self.make_job("intake", job="005-other", jobs=jobs, issue=99)
            code, out, err = self.run_main("move", form, "needs-info", jobs=jobs)
            record = json.loads((jobs / JOB / "job.json").read_bytes())
            self.assertTrue(record.pop("ended_at"))  # the move time, which may differ
            results.append((code, out, err, record))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][:3], (0, f"{JOB}: needs-info (round 1)\n", ""))

    def test_command_line_errors(self):
        self.make_job("intake")
        cases = (
            (["move", "999-nothing", "spec"], "no job 999-nothing"),
            (["move", "77", "spec"], "no job for issue 77"),
            (["move", JOB], "stage"),
            ([], "command"),
            (["teleport", JOB, "spec"], "teleport"),
        )
        for argv, phrase in cases:
            with self.subTest(argv=argv):
                code, out, err = self.run_main(*argv)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn(phrase, err)
                self.assertNotIn("Traceback", err)
        code, out, err = self.run_main("--help")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("usage:", out)
        self.assertIn("move", out)

    def test_bad_record_is_one_line(self):
        folder = self.jobs / JOB
        folder.mkdir()
        (folder / "job.json").write_text("{not json", encoding="utf-8")
        code, out, err = self.run_main("move", JOB, "spec")
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("not a valid job record", err)

    def test_command_runs_as_a_script(self):
        done = subprocess.run(
            [sys.executable, "-B", str(BIN_DIR / "factory_ledger.py"), "--help"],
            capture_output=True, text=True,
        )
        self.assertEqual(done.returncode, 0)
        self.assertIn("move", done.stdout)

    # ---- edge cases: the lock and atomic saves (SC-002) --------------------

    def test_a_second_move_waits_for_the_lock(self):
        folder = self.make_job("intake", files={"intake.md": "DECISION: NEEDS-INFO\n"})
        before = self.record_bytes()
        results = []
        thread = threading.Thread(
            target=lambda: results.append(self.run_main("move", JOB, "needs-info"))
        )
        with factory_ledger.job_lock(folder):
            thread.start()
            time.sleep(0.5)
            self.assertTrue(thread.is_alive())
            self.assertEqual(self.record_bytes(), before)
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results[0][0], 0)
        self.assertEqual(self.record()["stage"], "needs-info")

    def test_failed_save_leaves_the_old_record(self):
        folder = self.make_job("intake", files={"intake.md": "DECISION: NEEDS-INFO\n"})
        before = self.record_bytes()
        with mock.patch.object(factory_ledger.os, "replace",
                               side_effect=OSError(28, "No space left on device")):
            code, _, err = self.run_main("move", JOB, "needs-info")
        self.assertEqual(code, 1)
        self.assertIn("cannot save", err)
        self.assertEqual(self.record_bytes(), before)
        json.loads(before)
        self.assertEqual(sorted(p.name for p in folder.iterdir() if p.suffix == ".tmp"), [])
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["intake.md", "job.json", "job.lock"])


class ForgeClientTest(unittest.TestCase):
    def runner(self, replies):
        calls = []

        def run(args, cwd, stdin=None):
            calls.append((args, cwd, stdin))
            return replies.pop(0)

        return run, calls

    def test_lists_open_prs_for_a_head_branch(self):
        run, calls = self.runner([(0, '[{"number": 7, "url": "https://f/pull/7"}]', "")])
        prs = factory_forge.Forge(run).open_prs("/work", BRANCH)
        self.assertEqual(prs, [{"number": 7, "url": "https://f/pull/7"}])
        self.assertEqual(calls, [(
            ["gh", "pr", "list", "--head", BRANCH, "--state", "open", "--json", "number,url"],
            "/work", None,
        )])

    def test_creates_a_draft_pr_with_the_body_as_data(self):
        body = "Closes #12\n\n- a summary with --flags and $(x)"
        run, calls = self.runner([(0, "https://f/owner/repo/pull/42\n", "")])
        pr = factory_forge.Forge(run).create_draft_pr("/work", "main", BRANCH, "Title", body)
        self.assertEqual(pr, {"number": 42, "url": "https://f/owner/repo/pull/42"})
        args, cwd, stdin = calls[0]
        self.assertEqual(args, ["gh", "pr", "create", "--draft", "--base", "main", "--head",
                                BRANCH, "--title", "Title", "--body-file", "-"])
        self.assertEqual(stdin, body)
        self.assertNotIn(body, args)

    def test_failures_are_one_line(self):
        cases = (
            ("open_prs", ("/work", BRANCH), (1, "", "error:\nnot logged in\n"), "not logged in"),
            ("open_prs", ("/work", BRANCH), (0, "garbage", ""), "unexpected output"),
            ("create_draft_pr", ("/work", "main", BRANCH, "T", "B"), (0, "", ""), "no PR URL"),
        )
        for method, args, reply, phrase in cases:
            with self.subTest(method=method, phrase=phrase):
                run, _ = self.runner([reply])
                with self.assertRaises(factory_forge.ForgeError) as caught:
                    getattr(factory_forge.Forge(run), method)(*args)
                self.assertIn(phrase, str(caught.exception))
                self.assertNotIn("\n", str(caught.exception))


class DecisionRecordTest(unittest.TestCase):
    def test_adr_names_fields_lock_exit_codes_and_publishing(self):
        path = PRODUCT_DIR / "docs" / "decisions" / "0006-job-ledger-record-and-moves.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for field in ("`id`", "`issue`", "`title`", "`issue_url`", "`pr`", "`pr_url`",
                      "`branch`", "`workspace`", "`stage`", "`round`", "`round_limit`",
                      "`intake`", "`routed`", "`gate`", "`reviews`", "`cost_usd`",
                      "`metrics`", "`metrics_error`", "`started_at`", "`ended_at`", "`next`"):
            self.assertIn(field, text)
        for phrase in ("job.lock", "exit", "Set the PR number in the changelog entry"):
            self.assertIn(phrase, text)

    def test_adr_names_the_round_choices(self):
        path = PRODUCT_DIR / "docs" / "decisions" / "0011-job-ledger-rounds.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("round_limit", "decision.md", "ESCALATE", "feedback-<k>.md"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
