"""Tests for the Router (spec 006, User Story 1) and the Ledger's record-routing.

Every test builds its job folders, configurations and adapter folders in a
temporary directory, with neutral model names; the intake -> spec move gets a
temporary git work repo and bare origin for its workspace. Two tests read the
product's shipped config.json and hosts folder, read-only. Nothing touches the
product's jobs folder, the real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_config
import factory_ledger
import factory_route

JOB = "004-dark-mode"
ISSUE = 12
HOST = "fake-host"
MODELS = {"small": "model-a", "medium": "model-b", "large": "model-c"}
SHIPPED_CONFIG = PRODUCT_DIR / "factory" / "config.json"
DEFAULTS = json.loads(SHIPPED_CONFIG.read_bytes().decode("utf-8"))
CONFIG = {
    "host": HOST,
    "max_rounds": 3,
    "base_branch": "main",
    "models": MODELS,
    "protected_paths": [],
    "routing": DEFAULTS["routing"],
    "surface_reviewers": DEFAULTS["surface_reviewers"],
}


def intake(risk="medium", surfaces="ui, security", decision="ACCEPT"):
    lines = [f"DECISION: {decision}"]
    if risk is not None:
        lines.append(f"RISK: {risk}")
    if surfaces is not None:
        lines.append(f"SURFACES: {surfaces}")
    return "\n".join(lines + ["RESCOPED: no", "", "## Summary", "text", ""])


class FakeForge:
    """Stands in for the forge client; routing never calls it.

    The intake -> spec move posts its comment, which is recorded in comments.
    """

    def __init__(self):
        self.comments = []

    def comment(self, cwd, number, body):
        self.comments.append((number, body))

    def open_prs(self, cwd, head):
        raise AssertionError("the forge was called")

    def create_draft_pr(self, cwd, base, head, title, body):
        raise AssertionError("the forge was called")


class RouteTest(unittest.TestCase):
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

    # ---- fixtures --------------------------------------------------------

    def make_job(self, stage="intake", job=JOB, text=None, **fields):
        folder = self.jobs / job
        folder.mkdir(parents=True)
        record = {"id": job, "issue": ISSUE, "title": "Dark mode", "stage": stage,
                  "cost_usd": 0.5, "next": {"running": [], "live": [], "resumed": [],
                                            "cause": ""}}
        record.update(fields)
        (folder / "job.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        if text is not None:
            (folder / "intake.md").write_bytes(text.encode("utf-8"))
        return folder

    def set_local(self, local):
        self.local.write_text(json.dumps(local), encoding="utf-8")

    def record_bytes(self, job=JOB):
        return (self.jobs / job / "job.json").read_bytes()

    def record(self, job=JOB):
        return json.loads(self.record_bytes(job))

    def run_main(self, *argv, shipped=None, local=None, hosts=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_route.main(
            list(argv), jobs_dir=self.jobs, shipped_path=shipped or self.shipped,
            local_path=local or self.local, hosts_dir=hosts or self.hosts, out=out, err=err,
        )
        return code, out.getvalue(), err.getvalue()

    def routes(self, job=JOB):
        code, out, err = self.run_main(job)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("\n"), 1)
        return out.rstrip("\n")

    def assert_fails(self, *phrases, argv=(JOB,), code=1):
        found, out, err = self.run_main(*argv)
        self.assertEqual(found, code)
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("factory_route: "), err)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        return err

    # ---- scenario 1: default tables ----------------------------------------

    def test_scenario_1_medium_ui_security_with_default_tables(self):
        self.make_job(text=intake("medium", "ui, security"))
        self.assertEqual(
            self.routes(),
            f"{JOB}: reviewers code medium (model-b), ux medium (model-b), "
            f"ui small (model-a), security large (model-c)",
        )
        routed = self.record()["routed"]
        self.assertEqual(routed, {
            "code": {"tier": "medium", "model": "model-b"},
            "ux": {"tier": "medium", "model": "model-b"},
            "ui": {"tier": "small", "model": "model-a"},
            "security": {"tier": "large", "model": "model-c"},
        })
        self.assertEqual(list(routed), ["code", "ux", "ui", "security"])

    def test_scenario_1_with_the_shipped_configuration(self):
        self.make_job(text=intake("medium", "ui, security"))
        models = DEFAULTS["models"]
        code, out, err = self.run_main(
            JOB, shipped=SHIPPED_CONFIG, local=self.dir / "absent.local.json",
            hosts=factory_config.HOSTS_DIR,
        )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out,
            f"{JOB}: reviewers code medium ({models['medium']}), "
            f"ux medium ({models['medium']}), ui small ({models['small']}), "
            f"security large ({models['large']})\n",
        )

    def test_issue_number_names_the_job(self):
        self.make_job(text=intake("low", "none"))
        code, out, err = self.run_main(str(ISSUE))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{JOB}: reviewers code small (model-a)\n")

    # ---- scenario 2 and SC-001: low risk, no surfaces -------------------------

    def test_scenario_2_low_risk_no_surfaces_is_one_small_review(self):
        self.make_job(text=intake("low", "none"))
        self.assertEqual(self.routes(), f"{JOB}: reviewers code small (model-a)")
        self.assertEqual(self.record()["routed"],
                         {"code": {"tier": "small", "model": "model-a"}})

    # ---- scenario 3: unknown risk or surface ---------------------------------

    def test_scenario_3_unknown_risk(self):
        self.make_job(text=intake("extreme", "none"))
        self.assert_fails('unknown risk "extreme"', "known: low, medium, high")
        self.assertNotIn("routed", self.record())

    def test_scenario_3_unknown_surface(self):
        self.make_job(text=intake("low", "ui, api"))
        self.assert_fails('unknown surface "api"', "known: ui, security")
        self.assertNotIn("routed", self.record())

    def test_missing_risk_header_is_an_unknown_risk(self):
        self.make_job(text=intake(None, "none"))
        self.assert_fails("unknown risk (absent)", "known: low, medium, high")
        self.assertNotIn("routed", self.record())

    def test_missing_surfaces_header_fails(self):
        self.make_job(text=intake("low", None))
        self.assert_fails("SURFACES")
        self.assertNotIn("routed", self.record())

    def test_risk_is_case_sensitive(self):
        self.make_job(text=intake("Low", "none"))
        self.assert_fails('unknown risk "Low"')

    # ---- scenario 4: no intake file ------------------------------------------

    def test_scenario_4_no_intake_file(self):
        self.make_job()
        self.assert_fails("intake.md")
        self.assertNotIn("routed", self.record())

    # ---- scenario 5: local overrides -----------------------------------------

    def test_scenario_5_local_routing_override(self):
        self.set_local({"routing": {"low": {"code": "large"}}})
        self.make_job(text=intake("low", "none"))
        self.assertEqual(self.routes(), f"{JOB}: reviewers code large (model-c)")

    def test_scenario_5_local_surface_reviewers_override(self):
        self.set_local({"surface_reviewers": {"ui": {"ui": "large", "a11y": "small"}}})
        self.make_job(text=intake("medium", "ui"))
        self.assertEqual(
            self.routes(),
            f"{JOB}: reviewers code medium (model-b), ux medium (model-b), "
            f"ui large (model-c), a11y small (model-a)",
        )

    # ---- scenario 6: usage ------------------------------------------------------

    def test_scenario_6_no_argument_or_two_print_usage(self):
        self.make_job(text=intake())
        before = self.record_bytes()
        for argv in ((), (JOB, "extra")):
            with self.subTest(argv=argv):
                self.assert_fails("usage", argv=argv, code=2)
                self.assertEqual(self.record_bytes(), before)

    def test_unknown_job_is_a_usage_error(self):
        self.assert_fails("no job 999-missing", argv=("999-missing",), code=2)

    # ---- scenario 7: an entry that isn't a tier ---------------------------------

    def test_scenario_7_routing_entry_not_a_tier(self):
        self.set_local({"routing": {"medium": {"code": "huge"}}})
        self.make_job(text=intake("medium", "none"))
        err = self.assert_fails("routing medium reviewer code", '"huge"', "small, medium, large")
        self.assertIn('routing medium reviewer code: unknown model tier "huge"', err)
        self.assertNotIn("routed", self.record())

    def test_scenario_7_surface_entry_not_a_tier(self):
        self.set_local({"surface_reviewers": {"ui": {"code": "tiny"}}})
        self.make_job(text=intake("low", "ui"))
        self.assert_fails("surface_reviewers ui reviewer code", '"tiny"',
                          "small, medium, large")
        self.assertNotIn("routed", self.record())

    def test_unused_entries_are_not_tier_checked(self):
        self.set_local({"routing": {"high": {"code": "huge"}}})
        self.make_job(text=intake("low", "none"))
        self.assertEqual(self.routes(), f"{JOB}: reviewers code small (model-a)")

    # ---- FR-001: later entries override, first position kept ---------------------

    def test_fr_001_later_surface_overrides_the_tier_in_first_position(self):
        self.set_local({"surface_reviewers": {"security": {"ux": "large", "security": "large"}}})
        self.make_job(text=intake("medium", "ui, security"))
        self.routes()
        routed = self.record()["routed"]
        self.assertEqual(list(routed), ["code", "ux", "ui", "security"])
        self.assertEqual(routed["ux"], {"tier": "large", "model": "model-c"})

    def test_fr_001_surface_overrides_code(self):
        self.set_local({"surface_reviewers": {"security": {"code": "large"}}})
        self.make_job(text=intake("low", "security"))
        self.assertEqual(self.routes(),
                         f"{JOB}: reviewers code large (model-c), security large (model-c)")
        self.assertEqual(list(self.record()["routed"]), ["code", "security"])

    def test_route_function_is_pure(self):
        config = dict(CONFIG)
        routed = factory_route.route(config, "medium", ["security"])
        self.assertEqual(routed, {"code": {"tier": "medium", "model": "model-b"},
                                  "security": {"tier": "large", "model": "model-c"}})
        self.assertEqual(config, CONFIG)

    # ---- FR-002: sync first --------------------------------------------------------

    def test_fr_002_syncs_before_routing(self):
        stale = {"decision": "ACCEPT", "risk": "low", "surfaces": [], "rescoped": False}
        self.make_job(text=intake("medium", "none"), intake=stale)
        self.assertEqual(self.routes(), f"{JOB}: reviewers code medium (model-b)")
        self.assertEqual(self.record()["intake"], factory_ledger.intake_fields(self.jobs / JOB))
        self.assertEqual(self.record()["intake"]["risk"], "medium")

    # ---- FR-010: the record-routing operation refuses -------------------------------

    def test_fr_010_record_routing_refuses_outside_intake_or_without_accept(self):
        routed = {"code": {"tier": "small", "model": "model-a"}}
        cases = (
            ("010-spec", "spec", intake(), "spec"),
            ("011-build", "build", intake(), "build"),
            ("012-needs-info", "intake", intake(decision="NEEDS-INFO"), "NEEDS-INFO"),
            ("013-reject", "intake", intake(decision="REJECT"), "REJECT"),
            ("014-no-intake", "intake", None, "intake.md"),
        )
        for job, stage, text, phrase in cases:
            with self.subTest(job=job):
                self.make_job(stage, job=job, text=text, round=1)
                before = self.record_bytes(job)
                with self.assertRaises(factory_ledger.Refusal) as cm:
                    factory_ledger.record_routing(self.jobs, job, routed)
                message = str(cm.exception)
                self.assertNotIn("\n", message)
                self.assertIn(phrase, message)
                self.assertEqual(self.record_bytes(job), before)

                code, out, err = self.run_main(job)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"factory_route: {message}\n")
                self.assertNotIn("routed", self.record(job))

    def test_record_routing_replaces_an_earlier_routing(self):
        old = {"ux": {"tier": "large", "model": "model-c"}}
        self.make_job(text=intake("low", "none"), routed=old)
        self.routes()
        self.assertEqual(self.record()["routed"],
                         {"code": {"tier": "small", "model": "model-a"}})

    # ---- Ledger integration -------------------------------------------------------

    def make_workspace(self):
        """A bare origin with main, and a work repo on the job branch (spec 004 reset)."""
        def git(cwd, *args):
            subprocess.run(["git", "-C", str(cwd)] + list(args), check=True,
                           capture_output=True)

        origin, work = self.dir / "origin.git", self.dir / "work"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.dir, "init", "-q", "-b", "main", str(work))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("commit.gpgsign", "false")):
            git(work, "config", key, value)
        git(work, "commit", "-q", "--allow-empty", "-m", "Base")
        git(work, "remote", "add", "origin", str(origin))
        git(work, "push", "-q", "origin", "main")
        git(work, "checkout", "-q", "-b", f"factory/{JOB}")
        return work

    def test_routing_satisfies_the_intake_to_spec_check(self):
        self.make_job(text=intake("low", "none"), workspace=str(self.make_workspace()))
        self.routes()
        out, err = io.StringIO(), io.StringIO()
        forge = FakeForge()
        code = factory_ledger.main(
            ["move", JOB, "spec"], jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, forge=forge, out=out, err=err,
        )
        self.assertNotIn("no routed agents recorded", err.getvalue())
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual(self.record()["stage"], "spec")
        self.assertEqual([number for number, _ in forge.comments], [ISSUE])
        self.assertIn("(risk low, surfaces: none)", forge.comments[0][1])

    # ---- FR-003: only routed changes -------------------------------------------------

    def test_fr_003_only_routed_and_synced_fields_change(self):
        self.make_job(text=intake("medium", "ui"), round=0, round_limit=3)
        before = self.record()
        self.routes()
        after = self.record()
        reviewers = set(CONFIG["routing"]["medium"]) | set(CONFIG["surface_reviewers"]["ui"])
        self.assertEqual(set(after["routed"]), reviewers)
        changed = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
        self.assertLessEqual(changed, {"routed", "intake", "gate", "reviews"})
        self.assertIn("routed", changed)

    # ---- FR-004: the record keeps the resolved model -----------------------------------

    def test_fr_004_models_change_leaves_the_record(self):
        self.make_job(text=intake("medium", "ui, security"))
        self.routes()
        routed = self.record()["routed"]
        self.set_local({"models": {"small": "model-x", "medium": "model-y", "large": "model-z"}})
        out, err = io.StringIO(), io.StringIO()
        code = factory_ledger.main(["sync", JOB], jobs_dir=self.jobs, shipped_path=self.shipped,
                                   local_path=self.local, hosts_dir=self.hosts, out=out, err=err)
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertEqual(self.record()["routed"], routed)
        self.assertEqual(routed["code"]["model"], "model-b")

    # ---- tool behaviour --------------------------------------------------------------

    def test_unexpected_exception_is_one_line(self):
        self.make_job(text=intake())
        with mock.patch.object(factory_route, "route", side_effect=RuntimeError("boom\nmore")):
            err = self.assert_fails("factory_route: internal error: RuntimeError: boom more")
        self.assertNotIn("routed", self.record())

    def test_configuration_error_is_the_loader_line(self):
        self.set_local({"models": "none"})
        self.make_job(text=intake())
        self.assert_fails(f"factory_route: {self.local}: models must be an object")
        self.assertNotIn("routed", self.record())

    def test_record_is_written_with_lf(self):
        self.make_job(text=intake())
        self.routes()
        self.assertNotIn(b"\r\n", self.record_bytes())


if __name__ == "__main__":
    unittest.main()
