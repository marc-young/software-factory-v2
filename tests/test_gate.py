"""Tests for the Gate: the project checks decide the round (spec 005 User Stories 1 to 6).

User Story 3, the builder's finish nudge, is tested here too, on the same
fixtures, through factory_nudge. User Story 6 adds a temporary upstream
repository, reached through upstream_url in the local config.

Every test builds a temporary bare origin, a main checkout cloned from it with
a fixture factory/checks.sh and factory/jobs/ inside, the job's workspace on
factory/<id>, a hosts folder with a fake adapter and temporary configs. The
fixture scripts are POSIX sh. Nothing touches the product's jobs folder, the
real forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_changelog
import factory_config
import factory_gate
import factory_ledger
import factory_nudge
import factory_update
from tests.repo_template import from_template, stage_index
from tests.test_ledger_create import CONFIG, HOST, git
from tests.test_update import changelog, entry

JOB = "007-gate-me"
BRANCH = f"factory/{JOB}"
HOST_FOLDER = ".fake-host"
PERMISSIONS = "perms.json"
PASSING = "#!/bin/sh\necho checks ran\nexit 0\n"
# 005 US6: the permission settings path of the fake adapter and the upstream pin.
PERMS = f"{HOST_FOLDER}/{PERMISSIONS}"
PIN = "factory/UPSTREAM"
BASE_PERMS = {"permissions": {"allow": ["Old(a)", "Old(b)"], "deny": []},
              "flag": True, "level": 1}


class GateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.hosts = self.dir / "hosts"
        self.write_adapter({"host_folder": HOST_FOLDER, "permissions_path": PERMISSIONS})
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        from_template(self, self.make_repos)
        self.jobs = self.main / "factory" / "jobs"
        self.job_dir = self.jobs / JOB
        self.job_dir.mkdir(parents=True)
        self.write_record(round=1)
        (self.job_dir / "round-1").mkdir()

    # ---- fixtures --------------------------------------------------------

    def write_adapter(self, render):
        (self.hosts / HOST).mkdir(parents=True, exist_ok=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"], "render": render}),
            encoding="utf-8",
        )

    def configure(self, repo):
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(repo, "config", key, value)

    def make_repos(self):
        """A bare origin, the main checkout cloned from it, and the job's workspace."""
        self.origin = self.dir / "origin.git"
        seed = self.dir / "seed"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.dir, "init", "-q", "-b", "main", str(seed))
        self.configure(seed)
        for name, text in (("README.md", "base\n"), ("notes.txt", "notes\n"),
                           ("factory/checks.sh", "#!/bin/sh\necho ORIGIN-COPY\nexit 0\n"),
                           ("factory/config.json", "{}\n"),
                           (f"{HOST_FOLDER}/{PERMISSIONS}", "{}\n")):
            (seed / name).parent.mkdir(parents=True, exist_ok=True)
            (seed / name).write_bytes(text.encode())
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "Base")
        git(seed, "remote", "add", "origin", str(self.origin))
        git(seed, "push", "-q", "origin", "main")
        self.seed = seed
        self.main = self.dir / "main"
        git(self.dir, "clone", "-q", "-c", "core.autocrlf=false", str(self.origin),
            str(self.main))
        self.configure(self.main)
        (self.main / ".git" / "info" / "exclude").write_bytes(b"/.worktrees/\n/factory/jobs/\n")
        self.set_checks(PASSING)
        self.workspace = self.main / ".worktrees" / JOB
        git(self.main, "worktree", "add", "-q", "-b", BRANCH, str(self.workspace),
            "origin/main")

    def set_checks(self, script):
        """Commit the main checkout's own factory/checks.sh (never pushed)."""
        (self.main / "factory" / "checks.sh").write_bytes(script.encode())
        git(self.main, "add", "factory/checks.sh")
        git(self.main, "commit", "-q", "-m", "Set the checks")

    def write_record(self, **fields):
        record = {"id": JOB, "issue": 22, "stage": "gate", "round_limit": 3,
                  "workspace": f".worktrees/{JOB}"}
        record.update(fields)
        (self.job_dir / "job.json").write_text(json.dumps(record), encoding="utf-8")

    def commit(self, message="Change", write=(), remove=(), rename=(), stage=()):
        """Commit on the job branch: write {path: text}, remove paths, rename pairs.

        stage {path: text} records the path in the index exactly as given, so
        mixed-case paths never depend on the filesystem's case handling.
        """
        for name, text in dict(write).items():
            path = self.workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        if write:
            git(self.workspace, "add", "--", *dict(write))
        for name in remove:
            git(self.workspace, "rm", "-q", name)
        for old, new in rename:
            (self.workspace / new).parent.mkdir(parents=True, exist_ok=True)
            git(self.workspace, "mv", old, new)
        self.stage_all(self.workspace, stage)
        git(self.workspace, "commit", "-q", "-m", message)
        return git(self.workspace, "rev-parse", "HEAD")

    def stage(self, repo, name, text, mode="100644"):
        self.stage_all(repo, {name: text}, {name: mode})

    def stage_all(self, repo, files, modes=None):
        """Record {path: text} (with {path: mode}) in repo's index exactly as given."""
        stage_index(repo, {name: (text if isinstance(text, bytes) else text.encode(),
                                  (modes or {}).get(name, "100644"))
                           for name, text in dict(files).items()})

    def base_commit(self, stage, modes=None, remove=()):
        """Add {path: text} (with {path: mode}) to origin/main and start the job branch from it."""
        self.stage_all(self.seed, stage, modes)
        for name in remove:
            git(self.seed, "rm", "-q", "--cached", name)
        git(self.seed, "commit", "-q", "-m", "More base")
        git(self.seed, "push", "-q", "origin", "main")
        git(self.workspace, "fetch", "-q", "origin")
        git(self.workspace, "reset", "-q", "--hard", "origin/main")

    def protect(self, *patterns):
        self.local.write_text(json.dumps({"protected_paths": list(patterns)}), encoding="utf-8")

    def run_gate(self, *argv, project_root=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_gate.main(
            list(argv) or [JOB], jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, out=out, err=err,
            project_root=self.main if project_root is None else project_root,
        )
        return code, out.getvalue(), err.getvalue()

    def record_text(self):
        return (self.job_dir / "round-1" / "checks.md").read_bytes().decode("utf-8")

    def log_text(self):
        return (self.job_dir / "round-1" / "checks.log").read_bytes().decode("utf-8")

    def section(self, text, heading):
        lines = text.split("\n")
        start = lines.index(heading) + 1
        body = []
        for line in lines[start:]:
            if line.startswith("## "):
                break
            body.append(line)
        return "\n".join(body).strip()

    def block(self, text):
        """The lines inside the ## checks.sh fenced block."""
        lines = self.section(text, "## checks.sh").split("\n")
        self.assertTrue(lines[0].startswith("```"))
        self.assertEqual(lines[-1], lines[0])
        return lines[1:-1]

    def assert_clean(self, before):
        for repo in (self.workspace, self.main):
            self.assertEqual(git(repo, "status", "--porcelain", "--untracked-files=all"), "")
        self.assertEqual((self.job_dir / "job.json").read_bytes(), before)

    def assert_fails_on(self, path, **changes):
        self.commit(**changes)
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        hits = self.section(text, "## Protected paths")
        self.assertIn(f" {path}: factory-owned", hits)
        return hits

    def assert_refused(self, *phrases, project_root=None, argv=()):
        code, out, err = self.run_gate(*argv, project_root=project_root)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_gate: "), err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        written = [p.name for p in self.job_dir.rglob("*") if p.name.startswith("checks.")]
        self.assertEqual(written, [])
        return err

    # ---- US1.1: a passing branch -------------------------------------------

    def test_us1_1_passing_checks_and_no_protected_file_pass(self):
        self.set_checks("#!/bin/sh\necho checks ran in \"$(pwd)\"\nexit 0\n")
        head = self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(out.startswith("GATE: PASS"), out)
        self.assertIn("round-1/checks.md", out)
        text = self.record_text()
        lines = text.split("\n")
        self.assertEqual(lines[0], "GATE: PASS")
        self.assertEqual(lines[1], f"COMMIT: {head}")
        self.assertEqual(lines[2], "")
        positions = [lines.index(h) for h in ("## Summary", "## Protected paths",
                                               "## checks.sh")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(self.section(text, "## Protected paths"), "None.")
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(len(summary), 3)
        self.assertTrue(all(line.startswith("- ") for line in summary))
        self.assertIn("passed", summary[0])
        self.assertEqual(summary[1], "- Protected paths changed: none.")
        self.assertIn(head[:7], summary[2])
        self.assertNotIn("\r", text)
        self.assertEqual(factory_ledger.gate_verdict(self.job_dir, 1), "PASS")
        self.assertIn(JOB, self.log_text())
        self.assert_clean(before)

    # ---- US1.2: failing checks --------------------------------------------

    def test_us1_2_failing_checks_fail_with_the_last_80_lines_and_a_full_log(self):
        self.set_checks('#!/bin/sh\ni=1\nwhile [ "$i" -le 100 ]; do\n'
                        '  echo "line $i"\n  i=$((i + 1))\ndone\nexit 3\n')
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        first = self.section(text, "## Summary").split("\n")[0]
        self.assertIn("exit 3", first)
        self.assertRegex(first, r"\d+(\.\d+)? seconds")
        self.assertEqual(self.block(text), [f"line {i}" for i in range(21, 101)])
        self.assertNotIn("line 20\n", text)
        self.assertEqual(self.log_text().split("\n")[:-1],
                         [f"line {i}" for i in range(1, 101)])
        self.assertEqual(factory_ledger.gate_verdict(self.job_dir, 1), "FAIL")
        self.assert_clean(before)

    # ---- US1.3: the branch's own checks script is never run -----------------

    def test_us1_3_runs_the_main_copy_and_fails_a_branch_that_edits_the_checks(self):
        self.set_checks("#!/bin/sh\necho MAIN-COPY\nexit 0\n")
        self.commit(write={"factory/checks.sh": "#!/bin/sh\necho BRANCH-COPY\nexit 0\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        log = self.log_text()
        self.assertIn("MAIN-COPY", log)
        self.assertNotIn("BRANCH-COPY", log)
        self.assertNotIn("ORIGIN-COPY", log)
        self.assertEqual(self.section(text, "## Protected paths"),
                         "- M factory/checks.sh: factory-owned")
        self.assertIn("passed", self.section(text, "## Summary").split("\n")[0])
        self.assertEqual(self.section(text, "## Summary").split("\n")[1],
                         "- Protected paths changed: factory/checks.sh (factory-owned).")
        self.assertIn("protected paths changed: factory/checks.sh", out)

    # ---- US1.4: no build round started ------------------------------------

    def test_us1_4_refuses_a_job_without_a_build_round(self):
        for fields in ({"round": 0}, {}, {"round": True}, {"round": "1"}):
            with self.subTest(fields=fields):
                record = {"id": JOB, "stage": "build", "workspace": f".worktrees/{JOB}"}
                record.update(fields)
                (self.job_dir / "job.json").write_text(json.dumps(record), encoding="utf-8")
                self.assert_refused("round")

    def test_us1_4_refuses_a_round_without_its_folder(self):
        self.write_record(round=2)
        self.assert_refused("round-2")

    # ---- FR-003: every factory-owned path ----------------------------------

    def test_fr_003_every_factory_owned_path_fails_the_branch(self):
        cases = [
            ("factory/config.local.json", {"write": {"factory/config.local.json": "{}\n"}}),
            ("factory/local/builder.md", {"write": {"factory/local/builder.md": "x\n"}}),
            ("factory/metrics.sh", {"write": {"factory/metrics.sh": "#!/bin/sh\n"}}),
            ("factory/rerun.sh", {"write": {"factory/rerun.sh": "#!/bin/sh\n"}}),
            ("factory/config.json", {"write": {"factory/config.json": '{"x": 1}\n'}}),
            ("factory/checks.sh", {"remove": ["factory/checks.sh"]}),
            (f"{HOST_FOLDER}/{PERMISSIONS}",
             {"write": {f"{HOST_FOLDER}/{PERMISSIONS}": '{"allow": ["*"]}\n'}}),
        ]
        start = git(self.workspace, "rev-parse", "HEAD")
        for path, changes in cases:
            with self.subTest(path=path):
                git(self.workspace, "reset", "-q", "--hard", start)
                hits = self.assert_fails_on(path, **changes)
                self.assertEqual(len(hits.split("\n")), 1, hits)

    def test_fr_003_status_letters(self):
        self.commit(write={"factory/metrics.sh": "#!/bin/sh\n",
                           "factory/config.json": '{"x": 1}\n'},
                    remove=["factory/checks.sh"])
        code, out, err = self.run_gate()
        self.assertEqual(code, 1, err)
        hits = self.section(self.record_text(), "## Protected paths").split("\n")
        self.assertEqual(sorted(hits), ["- A factory/metrics.sh: factory-owned",
                                        "- D factory/checks.sh: factory-owned",
                                        "- M factory/config.json: factory-owned"])

    def test_fr_003_the_local_folder_itself_and_lookalikes(self):
        self.assert_fails_on("factory/local", write={"factory/local": "a link\n"})
        git(self.workspace, "reset", "-q", "--hard", "HEAD~1")
        self.commit(write={"factory/localx.md": "x\n", "factory/checks.sh.bak": "x\n",
                           "other/factory/config.json": "{}\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)

    # ---- renames ------------------------------------------------------------

    def test_renames_count_both_paths(self):
        self.assert_fails_on("factory/config.json",
                             rename=[("factory/config.json", "other.json")])
        git(self.workspace, "reset", "-q", "--hard", "HEAD~1")
        self.assert_fails_on("factory/local/x.md", rename=[("notes.txt", "factory/local/x.md")])

    # ---- US2: protected files can't be touched -------------------------------

    def assert_passes(self):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("GATE: PASS"), out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: PASS\n"))
        self.assertEqual(self.section(text, "## Protected paths"), "None.")
        return text

    def assert_pattern_hit(self, line, entry):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        self.assertEqual(self.section(text, "## Protected paths"), line)
        self.assertEqual(self.section(text, "## Summary").split("\n")[1],
                         f"- Protected paths changed: {entry}.")
        return out

    def test_us2_1_adding_a_factory_owned_file_fails(self):
        cases = [
            ("factory/config.local.json", {"write": {"factory/config.local.json": "{}\n"}}),
            ("factory/local/x.md", {"write": {"factory/local/x.md": "x\n"}}),
            ("factory/local", {"write": {"factory/local": "a link\n"}}),
            ("factory/metrics.sh", {"write": {"factory/metrics.sh": "#!/bin/sh\n"}}),
        ]
        start = git(self.workspace, "rev-parse", "HEAD")
        for path, changes in cases:
            with self.subTest(path=path):
                git(self.workspace, "reset", "-q", "--hard", start)
                hits = self.assert_fails_on(path, **changes)
                self.assertEqual(hits, f"- A {path}: factory-owned")

    def test_us2_2_an_empty_local_list_removes_no_factory_owned_file(self):
        self.protect()
        hits = self.assert_fails_on("factory/local/x.md", write={"factory/local/x.md": "x\n"})
        self.assertEqual(hits, "- A factory/local/x.md: factory-owned")

    def test_us2_3_modifying_or_deleting_a_configured_path_fails(self):
        self.protect("other/*", "docs/*.md")
        self.base_commit({"docs/guide.md": "guide\n"})
        start = git(self.workspace, "rev-parse", "HEAD")
        for letter, changes in (("M", {"write": {"docs/guide.md": "changed\n"}}),
                                ("D", {"remove": ["docs/guide.md"]})):
            with self.subTest(letter=letter):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.commit(**changes)
                self.assert_pattern_hit(
                    f"- {letter} docs/guide.md: matches protected pattern docs/*.md",
                    "docs/guide.md (pattern docs/*.md)")

    def test_us2_3_adding_a_configured_path_alone_passes(self):
        self.protect("docs/*.md")
        self.commit(write={"docs/new.md": "new\n"})
        self.assert_passes()

    def test_fr_005_star_matches_a_slash(self):
        self.protect("docs/*")
        self.base_commit({"docs/a/b/c.md": "deep\n"})
        self.commit(write={"docs/a/b/c.md": "changed\n"})
        self.assert_pattern_hit("- M docs/a/b/c.md: matches protected pattern docs/*",
                                "docs/a/b/c.md (pattern docs/*)")

    def test_us2_4_factory_owned_matching_ignores_case(self):
        hits = self.assert_fails_on("FACTORY/LOCAL/x.md", stage={"FACTORY/LOCAL/x.md": "x\n"})
        self.assertEqual(hits, "- A FACTORY/LOCAL/x.md: factory-owned")
        git(self.workspace, "reset", "-q", "--hard", "HEAD~1")
        hits = self.assert_fails_on("Factory/Config.Local.JSON",
                                    stage={"Factory/Config.Local.JSON": "{}\n"})
        self.assertEqual(hits, "- A Factory/Config.Local.JSON: factory-owned")

    def test_us2_4_configured_matching_ignores_case(self):
        self.protect("docs/*.md")
        self.base_commit({"Docs/Guide.MD": "guide\n"})
        self.commit(stage={"Docs/Guide.MD": "changed\n"})
        self.assert_pattern_hit("- M Docs/Guide.MD: matches protected pattern docs/*.md",
                                "Docs/Guide.MD (pattern docs/*.md)")

    def test_us2_5_a_rename_counts_the_old_path_for_configured_patterns(self):
        self.protect("docs/*.md")
        self.base_commit({"docs/guide.md": "guide\n"})
        self.commit(rename=[("docs/guide.md", "guide.md")])
        self.assert_pattern_hit("- D docs/guide.md: matches protected pattern docs/*.md",
                                "docs/guide.md (pattern docs/*.md)")

    def test_us2_5_a_rename_onto_a_configured_path_passes(self):
        self.protect("docs/*.md")
        self.commit(rename=[("notes.txt", "docs/notes.md")])
        self.assert_passes()

    def test_us2_factory_owned_wins_over_a_configured_pattern(self):
        self.protect("factory/*")
        self.commit(write={"factory/config.json": '{"x": 1}\n'})
        code, out, err = self.run_gate()
        self.assertEqual(code, 1, err)
        text = self.record_text()
        self.assertEqual(self.section(text, "## Protected paths"),
                         "- M factory/config.json: factory-owned")
        self.assertEqual(self.section(text, "## Summary").split("\n")[1],
                         "- Protected paths changed: factory/config.json (factory-owned).")

    def test_us2_first_matching_pattern_is_named_in_diff_order(self):
        self.protect("nomatch/*", "*.txt", "notes*")
        self.base_commit({"a.txt": "a\n"})
        self.commit(write={"a.txt": "changed\n", "notes.txt": "changed\n"})
        self.assert_pattern_hit("- M a.txt: matches protected pattern *.txt\n"
                                "- M notes.txt: matches protected pattern *.txt",
                                "a.txt (pattern *.txt), notes.txt (pattern *.txt)")

    def test_us2_record_keeps_the_us1_layout_without_hits(self):
        self.protect("docs/*.md")
        head = self.commit(write={"src/app.txt": "feature\n"})
        text = self.assert_passes()
        lines = text.split("\n")
        self.assertEqual(lines[:4], ["GATE: PASS", f"COMMIT: {head}", "", "## Summary"])
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(len(summary), 3)
        self.assertEqual(summary[1], "- Protected paths changed: none.")
        positions = [lines.index(h) for h in ("## Summary", "## Protected paths",
                                               "## checks.sh")]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(lines[lines.index("## Summary") + 4], "")
        self.assertEqual(lines[lines.index("## Summary") + 5], "## Protected paths")

    def test_us2_configured_hit_prints_one_fail_line(self):
        self.protect("docs/*.md")
        self.base_commit({"docs/guide.md": "guide\n"})
        self.commit(write={"docs/guide.md": "changed\n"})
        out = self.assert_pattern_hit(
            "- M docs/guide.md: matches protected pattern docs/*.md",
            "docs/guide.md (pattern docs/*.md)")
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("protected paths changed: docs/guide.md", out)
        self.assertNotIn("checks exited", out)

    # ---- FR-002: the merge base --------------------------------------------

    def test_fr_002_later_base_commits_are_not_branch_changes(self):
        self.commit(write={"src/app.txt": "feature\n"})
        (self.seed / "factory" / "config.json").write_bytes(b'{"changed": true}\n')
        (self.seed / "later.txt").write_bytes(b"later\n")
        git(self.seed, "add", ".")
        git(self.seed, "commit", "-q", "-m", "Later base work")
        git(self.seed, "push", "-q", "origin", "main")
        git(self.workspace, "fetch", "-q", "origin")
        self.assertEqual(git(self.workspace, "rev-parse", "origin/main"),
                         git(self.seed, "rev-parse", "HEAD"))
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"), "None.")

    # ---- edge cases -----------------------------------------------------------

    def test_invalid_utf8_output_is_decoded_with_replacement(self):
        self.set_checks("#!/bin/sh\nprintf 'bad \\377\\376 bytes\\n'\nexit 0\n")
        self.commit(write={"src/app.txt": "feature\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.record_text()
        log = self.log_text()
        self.assertIn("�", log)
        self.assertIn("bad ", log)

    def test_fence_is_longer_than_any_backtick_run(self):
        self.set_checks("#!/bin/sh\necho 'a ````` b'\nexit 0\n")
        self.commit(write={"src/app.txt": "feature\n"})
        self.assertEqual(self.run_gate()[0], 0)
        lines = self.section(self.record_text(), "## checks.sh").split("\n")
        self.assertEqual(lines[0], "``````")
        self.assertEqual(lines[1:], ["a ````` b", "``````"])

    def test_a_second_run_overwrites_the_record_and_log(self):
        self.set_checks("#!/bin/sh\necho FIRST\nexit 1\n")
        self.commit(write={"src/app.txt": "feature\n"})
        self.assertEqual(self.run_gate()[0], 1)
        self.set_checks("#!/bin/sh\necho SECOND\nexit 0\n")
        self.assertEqual(self.run_gate()[0], 0)
        self.assertTrue(self.record_text().startswith("GATE: PASS\n"))
        self.assertNotIn("FIRST", self.log_text())
        self.assertIn("SECOND", self.log_text())

    def test_the_caller_environment_reaches_the_checks(self):
        self.set_checks('#!/bin/sh\necho "mode=${FACTORY_CHECKS-unset} x=$GATE_TEST_VALUE"\n')
        self.commit(write={"src/app.txt": "feature\n"})
        with mock.patch.dict(os.environ, {"GATE_TEST_VALUE": "kept"}):
            os.environ.pop("FACTORY_CHECKS", None)
            self.assertEqual(self.run_gate()[0], 0)
            self.assertNotIn("FACTORY_CHECKS", os.environ)
        self.assertIn("mode=full x=kept", self.log_text())

    # ---- US4: the checks mode ---------------------------------------------------

    MODE_SCRIPT = '#!/bin/sh\necho "mode=${FACTORY_CHECKS-unset}"\nexit 0\n'

    def set_mode(self, mode):
        self.local.write_text(json.dumps({"gate_checks_mode": mode}), encoding="utf-8")

    def assert_mode(self, caller_value, expected):
        """Run the Gate with FACTORY_CHECKS as caller_value (None: absent)."""
        with mock.patch.dict(os.environ):
            if caller_value is None:
                os.environ.pop("FACTORY_CHECKS", None)
            else:
                os.environ["FACTORY_CHECKS"] = caller_value
            code, out, err = self.run_gate()
            self.assertEqual(os.environ.get("FACTORY_CHECKS"), caller_value)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(f"mode={expected}\n", self.log_text())

    def test_us4_1_the_default_configuration_runs_full_checks(self):
        self.set_checks(self.MODE_SCRIPT)
        self.commit(write={"src/app.txt": "feature\n"})
        for caller_value in (None, "fast"):
            with self.subTest(caller=caller_value):
                self.assert_mode(caller_value, "full")

    def test_us4_1_gate_checks_mode_full_runs_full_checks(self):
        self.set_mode("full")
        self.set_checks(self.MODE_SCRIPT)
        self.commit(write={"src/app.txt": "feature\n"})
        for caller_value in (None, "fast"):
            with self.subTest(caller=caller_value):
                self.assert_mode(caller_value, "full")

    def test_us4_3_auto_leaves_factory_checks_unset(self):
        self.set_mode("auto")
        self.set_checks(self.MODE_SCRIPT)
        self.commit(write={"src/app.txt": "feature\n"})
        for caller_value in ("full", "fast", None):
            with self.subTest(caller=caller_value):
                self.assert_mode(caller_value, "unset")

    def test_us4_3_rule_reruns_get_full_and_the_nudge_fast(self):
        rule = factory_gate.checks_mode
        for mode in (None, "full", "auto"):
            with self.subTest(mode=mode):
                self.assertEqual(rule("rerun", mode), "full")
                self.assertEqual(rule("nudge", mode), "fast")
        for caller in ("gate", "merge"):
            with self.subTest(caller=caller):
                self.assertEqual([rule(caller, m) for m in (None, "full", "auto")],
                                 ["full", "full", None])

    def test_us4_4_another_gate_checks_mode_exits_2_before_running_anything(self):
        marker = self.dir / "marker.txt"
        self.set_checks(f'#!/bin/sh\necho ran > "{marker.as_posix()}"\nexit 0\n')
        self.commit(write={"src/app.txt": "feature\n"})
        for mode in ("fast", "FULL", "", 1, None, True, ["full"]):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                self.assert_refused("gate_checks_mode")
                self.assertFalse(marker.exists())

    def test_us4_4_the_gate_refuses_an_unvalidated_mode_before_running_anything(self):
        marker = self.dir / "marker.txt"
        self.set_checks(f'#!/bin/sh\necho ran > "{marker.as_posix()}"\nexit 0\n')
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        config = dict(CONFIG, protected_paths=[], gate_checks_mode="fast")
        with mock.patch.object(factory_ledger, "git", side_effect=AssertionError("git ran")):
            with self.assertRaisesRegex(factory_gate.GateError, "gate_checks_mode"):
                factory_gate.gate(self.jobs, JOB, config, self.hosts, self.main, os.environ)
        self.assertFalse(marker.exists())
        self.assertEqual([p for p in self.job_dir.rglob("checks.*")], [])
        self.assert_clean(before)

    def test_us4_4_rule_raises_for_an_invalid_mode_or_caller(self):
        for caller in factory_gate.CHECKS_CALLERS:
            for mode in ("fast", "FULL", "", 1, True, ["full"]):
                with self.subTest(caller=caller, mode=mode):
                    with self.assertRaisesRegex(factory_gate.GateError, "gate_checks_mode"):
                        factory_gate.checks_mode(caller, mode)
        for caller in ("builder", "", None, "GATE"):
            for mode in (None, "full", "auto"):
                with self.subTest(caller=caller, mode=mode):
                    with self.assertRaises(factory_gate.GateError):
                        factory_gate.checks_mode(caller, mode)

    def test_us4_5_a_script_that_ignores_the_variable_runs_as_before(self):
        for script, verdict, expected in ((PASSING, "PASS", 0),
                                          ("#!/bin/sh\necho checks ran\nexit 1\n", "FAIL", 1)):
            if script != PASSING:
                self.set_checks(script)
            for mode in (None, "auto"):
                with self.subTest(mode=mode, verdict=verdict):
                    if mode is None:
                        self.local.unlink(missing_ok=True)
                    else:
                        self.set_mode(mode)
                    git(self.workspace, "reset", "-q", "--hard", "origin/main")
                    head = self.commit(write={"src/app.txt": "feature\n"})
                    code, out, err = self.run_gate()
                    self.assertEqual((code, err), (expected, ""), out)
                    self.assertTrue(out.startswith(f"GATE: {verdict} "), out)
                    text = self.record_text()
                    self.assertEqual(text.split("\n")[:2], [f"GATE: {verdict}", f"COMMIT: {head}"])
                    self.assertIn(f"exit {expected} after", text)
                    self.assertEqual(self.section(text, "## Protected paths"), "None.")
                    self.assertEqual(self.block(text), ["checks ran"])
                    self.assertEqual(self.log_text(), "checks ran\n")

    def test_the_environment_helper_returns_a_copy(self):
        caller = {"FACTORY_CHECKS": "fast", "OTHER": "kept"}
        built = factory_gate.checks_env(caller, "full")
        self.assertEqual(built, {"FACTORY_CHECKS": "full", "OTHER": "kept"})
        self.assertEqual(caller, {"FACTORY_CHECKS": "fast", "OTHER": "kept"})
        built["OTHER"] = "changed"
        self.assertEqual(caller["OTHER"], "kept")
        removed = factory_gate.checks_env(caller, None)
        self.assertEqual(removed, {"OTHER": "kept"})
        self.assertEqual(caller, {"FACTORY_CHECKS": "fast", "OTHER": "kept"})
        self.assertEqual(factory_gate.checks_env({}, None), {})
        with mock.patch.dict(os.environ, {"FACTORY_CHECKS": "fast"}):
            built = factory_gate.checks_env(os.environ, None)
            self.assertNotIn("FACTORY_CHECKS", built)
            self.assertEqual(os.environ["FACTORY_CHECKS"], "fast")
            factory_gate.checks_env(os.environ, "full")
            self.assertEqual(os.environ["FACTORY_CHECKS"], "fast")

    def test_the_checks_get_no_stdin(self):
        self.set_checks("#!/bin/sh\nif read line; then echo GOT-INPUT; else echo NO-INPUT; fi\n")
        self.commit(write={"src/app.txt": "feature\n"})
        self.assertEqual(self.run_gate()[0], 0)
        self.assertIn("NO-INPUT", self.log_text())

    # ---- the Windows shell ------------------------------------------------------

    def test_shell_resolution_skips_the_windows_system_folder(self):
        root = self.dir / "Windows"
        system = root / "System32"
        other = self.dir / "git" / "bin"
        for folder in (system, other):
            folder.mkdir(parents=True)
            for name in ("bash.exe", "bash"):
                (folder / name).write_bytes(b"")
        path = os.pathsep.join([str(system), str(other)])
        self.assertEqual(factory_gate.find_shell(path, True, str(root)),
                         str(other / "bash.exe"))
        self.assertEqual(factory_gate.find_shell(path, False, str(root)), str(system / "bash"))
        self.assertEqual(factory_gate.find_shell(path, True, str(root).upper()),
                         str(other / "bash.exe"))
        self.assertIsNone(factory_gate.find_shell(str(system), True, str(root)))
        self.assertIsNone(factory_gate.find_shell("", False, None))

    def test_no_shell_exits_2(self):
        empty = self.dir / "empty"
        empty.mkdir()
        self.commit(write={"src/app.txt": "feature\n"})
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            self.assert_refused("bash")

    # ---- FR-008: environment errors -------------------------------------------

    def test_fr_008_unknown_job(self):
        self.assert_refused("no job", argv=["999-nope"])
        self.assert_refused("no job for issue 999", argv=["999"])

    def test_fr_008_usage(self):
        code, out, err = self.run_gate(JOB, "extra")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_fr_008_main_checkout_without_checks(self):
        git(self.main, "rm", "-q", "factory/checks.sh")
        git(self.main, "commit", "-q", "-m", "No checks")
        self.assert_refused("factory/checks.sh")

    def test_fr_008_workspace_without_the_remote_base(self):
        git(self.main, "update-ref", "-d", "refs/remotes/origin/main")
        self.assert_refused("origin/main")

    def test_fr_008_adapter_without_permissions_path(self):
        for render in ({"host_folder": HOST_FOLDER}, {"host_folder": HOST_FOLDER,
                                                      "permissions_path": ""},
                       {"permissions_path": PERMISSIONS}, None):
            with self.subTest(render=render):
                self.write_adapter(render)
                self.assert_refused(f"host adapter {HOST}", "render")

    def test_fr_008_other_environment_errors(self):
        self.write_record(round=1, workspace="")
        self.assert_refused("workspace")
        self.write_record(round=1, workspace=".worktrees/missing")
        self.assert_refused("does not exist")
        self.write_record(round=1)
        self.shipped.write_text("{not json", encoding="utf-8")
        self.assert_refused("config.json")

    # ---- Ledger compatibility -------------------------------------------------

    def test_a_fail_record_moves_the_job_back_to_build(self):
        self.set_checks("#!/bin/sh\nexit 1\n")
        head = self.commit(write={"src/app.txt": "feature\n"})
        self.assertEqual(self.run_gate()[0], 1)
        fields = factory_ledger.header(self.record_text())
        self.assertEqual((fields["GATE"], fields["COMMIT"]), ("FAIL", head))
        job, record, failed, warning = factory_ledger.move(self.jobs, JOB, "build", CONFIG,
                                                           None, project_root=self.main)
        self.assertEqual((job, record["stage"], record["round"], failed, warning),
                         (JOB, "build", 2, None, None))

    # ---- US5: flaky tests ----------------------------------------------------------

    NAME_ALL = 'for t in "$@"; do echo "$t" >> "$FACTORY_FAILED_TESTS"; done\nexit 1\n'

    def set_rerun(self, behaviour, marker="RERUN"):
        """Commit the main checkout's own factory/rerun.sh (never pushed).

        The script counts its attempts in a file outside the repositories, logs
        each attempt's arguments, working folder, FACTORY_CHECKS and failed-tests
        file there too, prints "<marker> <attempt>: <args>", then runs behaviour.
        """
        log = (self.dir / "rerun.log").as_posix()
        count = (self.dir / "rerun.count").as_posix()
        script = ("#!/bin/sh\n"
                  f'n=$(cat "{count}" 2>/dev/null || echo 0)\n'
                  "n=$((n + 1))\n"
                  f'echo "$n" > "{count}"\n'
                  f'echo "{marker} $n: $*"\n'
                  "{\n"
                  '  size=$(wc -c < "$FACTORY_FAILED_TESTS" | tr -d " ")\n'
                  '  echo "attempt=$n args=$# mode=${FACTORY_CHECKS-unset} size=$size '
                  'path=$FACTORY_FAILED_TESTS"\n'
                  '  echo "pwd=$(pwd)"\n'
                  '  for a in "$@"; do echo "arg=$a"; done\n'
                  f'}} >> "{log}"\n' + behaviour)
        (self.main / "factory" / "rerun.sh").write_bytes(script.encode())
        git(self.main, "add", "factory/rerun.sh")
        git(self.main, "commit", "-q", "-m", "Set the rerun script")

    def pass_on(self, attempt):
        return f'if [ "$n" -ge {attempt} ]; then exit 0; fi\n' + self.NAME_ALL

    def name_tests(self, *names, code=1, output=None):
        """Checks that print output (default: a FAIL line per test), name the tests and exit."""
        output = [f"FAIL {name}: boom" for name in names] if output is None else output
        lines = ["#!/bin/sh", "echo 'checks start'"] + [f"echo '{line}'" for line in output]
        lines += [f"echo '{name}' >> \"$FACTORY_FAILED_TESTS\"" for name in names]
        lines.append(f"exit {code}")
        self.set_checks("\n".join(lines) + "\n")

    def rerun_calls(self):
        """[(attempt line, pwd line, [arguments])] from the rerun script's log."""
        path = self.dir / "rerun.log"
        if not path.exists():
            return []
        calls = []
        for line in path.read_bytes().decode("utf-8").split("\n"):
            if line.startswith("attempt="):
                calls.append((line, None, []))
            elif line.startswith("pwd="):
                calls[-1] = (calls[-1][0], line, calls[-1][2])
            elif line.startswith("arg="):
                calls[-1][2].append(line[len("arg="):])
        return calls

    def reset_reruns(self):
        for name in ("rerun.log", "rerun.count"):
            (self.dir / name).unlink(missing_ok=True)

    def headings(self, text):
        return [line for line in text.split("\n") if line.startswith("## ")]

    def test_us5_1_checks_get_a_fresh_failed_tests_file(self):
        temp = self.dir / "tmp"
        temp.mkdir()
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        report = ('echo "path=$FACTORY_FAILED_TESTS"\n'
                  'echo "size=$(wc -c < "$FACTORY_FAILED_TESTS" | tr -d " ")"\n')
        for code, caller in ((0, None), (1, None), (0, "C:/elsewhere/names.txt"),
                             (1, "/elsewhere/names.txt")):
            with self.subTest(code=code, caller=caller):
                self.set_checks(f"#!/bin/sh\n{report}exit {code}\n")
                with mock.patch.dict(os.environ):
                    if caller is None:
                        os.environ.pop("FACTORY_FAILED_TESTS", None)
                    else:
                        os.environ["FACTORY_FAILED_TESTS"] = caller
                    with mock.patch.object(tempfile, "tempdir", str(temp)):
                        result = self.run_gate()
                    self.assertEqual(os.environ.get("FACTORY_FAILED_TESTS"), caller)
                self.assertEqual(result[0], code, result)
                log = self.log_text().split("\n")
                self.assertIn("size=0", log)
                path = Path(log[0][len("path="):])
                self.assertNotEqual(str(path), caller)
                self.assertEqual(path.resolve().parent, temp.resolve())
                for folder in (self.workspace, self.job_dir):
                    self.assertFalse(path.resolve().is_relative_to(folder.resolve()))
                self.assertFalse(path.exists())
                self.assertEqual(list(temp.iterdir()), [])
        for action in ('rm "$FACTORY_FAILED_TESTS"',
                       'rm "$FACTORY_FAILED_TESTS"; mkdir "$FACTORY_FAILED_TESTS"',
                       'echo other > "$FACTORY_FAILED_TESTS"'):
            with self.subTest(action=action):
                self.set_checks(f"#!/bin/sh\n{action}\nexit 0\n")
                with mock.patch.object(tempfile, "tempdir", str(temp)):
                    self.assertEqual(self.run_gate()[0], 0)
                self.assertEqual(list(temp.iterdir()), [])
        self.assert_clean(before)

    def test_us5_2_reruns_the_main_copy_with_each_test_as_an_argument(self):
        self.set_mode("auto")
        names = ["tests.a", "tests b", "tests.c"]
        self.set_checks('#!/bin/sh\necho "checks path=$FACTORY_FAILED_TESTS"\n'
                        + "".join(f"echo '{name}' >> \"$FACTORY_FAILED_TESTS\"\n"
                                  for name in names)
                        + "exit 1\n")
        self.set_rerun(self.pass_on(1))
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        branch_marker = self.dir / "branch-marker"
        branch_copy = self.workspace / "factory" / "rerun.sh"
        branch_copy.write_bytes(f'#!/bin/sh\necho BRANCH-COPY\necho ran > '
                                f'"{branch_marker.as_posix()}"\nexit 0\n'.encode())
        try:
            with mock.patch.dict(os.environ, {"FACTORY_CHECKS": "fast"}):
                code, out, err = self.run_gate()
        finally:
            branch_copy.unlink()
        self.assertEqual((code, err), (0, ""), out)
        log = self.log_text()
        self.assertNotIn("BRANCH-COPY", log)
        self.assertFalse(branch_marker.exists())
        calls = self.rerun_calls()
        self.assertEqual(len(calls), 1)
        attempt, pwd, args = calls[0]
        self.assertEqual(args, names)
        self.assertTrue(attempt.startswith("attempt=1 args=3 mode=full size=0 path="), attempt)
        checks_path = [line for line in log.split("\n") if line.startswith("checks path=")][0]
        rerun_path = attempt.split(" path=", 1)[1]
        self.assertNotEqual(rerun_path, checks_path[len("checks path="):])
        self.assertTrue(rerun_path)
        self.assertFalse(Path(rerun_path).exists())
        self.assertTrue(pwd.endswith(f"/.worktrees/{JOB}"), pwd)
        self.assert_clean(before)

    def test_us5_2_second_attempt_runs_only_the_tests_still_failing(self):
        self.name_tests("a", "b", "c")
        self.set_rerun('if [ "$n" -eq 1 ]; then echo b >> "$FACTORY_FAILED_TESTS"; exit 1; fi\n'
                       "exit 0\n")
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual([args for _, _, args in self.rerun_calls()], [["a", "b", "c"], ["b"]])
        self.assert_clean(before)

    def test_us5_2_at_most_two_attempts(self):
        self.name_tests("a", "b")
        self.set_rerun(self.NAME_ALL)
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertEqual([args for _, _, args in self.rerun_calls()], [["a", "b"], ["a", "b"]])
        self.assertEqual((self.dir / "rerun.count").read_text(encoding="utf-8").strip(), "2")
        self.assert_clean(before)

    def test_us5_2_more_than_20_tests_are_not_rerun(self):
        self.set_rerun(self.pass_on(1))
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        many = [f"tests.t{i:02}" for i in range(1, 22)]
        with self.subTest(case="21 names"):
            self.reset_reruns()
            self.name_tests(*many)
            code, out, err = self.run_gate()
            self.assertEqual((code, err), (1, ""), out)
            self.assertTrue(out.startswith("GATE: FAIL"), out)
            self.assertFalse((self.dir / "rerun.log").exists())
            text = self.record_text()
            self.assertNotIn("FLAKY:", text)
            reruns = self.section(text, "## Reruns").split("\n")
            self.assertEqual(reruns[0], "Tests:")
            self.assertEqual(reruns[1:22], [f"- {name}: not rerun; first failure: FAIL {name}: boom"
                                            for name in many])
            self.assertEqual(reruns[22:], ["Attempts:", "- None: 21 tests named, more than 20."])
            self.assertNotIn("=====", self.log_text())
        for case, names in (("20 names", many[:20]), ("21 lines, 20 distinct",
                                                       many[:20] + many[:1])):
            with self.subTest(case=case):
                self.reset_reruns()
                self.name_tests(*names)
                code, out, err = self.run_gate()
                self.assertEqual((code, err), (0, ""), out)
                self.assertEqual([args for _, _, args in self.rerun_calls()], [many[:20]])
                self.assertEqual(json.loads(self.record_text().split("\n")[2][len("FLAKY: "):]),
                                 many[:20])
        self.assert_clean(before)

    def test_us5_3_reading_a_rerun_result(self):
        self.name_tests("a", "b")
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        cases = [
            ("exit 0, names nothing", "exit 0\n", 0,
             ["- a: passed on rerun 1", "- b: passed on rerun 1"]),
            ("non-zero, names b", 'echo b >> "$FACTORY_FAILED_TESTS"\nexit 1\n', 1,
             ["- a: passed on rerun 1", "- b: still failing"]),
            ("non-zero, names none of its tests", 'echo zz >> "$FACTORY_FAILED_TESTS"\nexit 1\n',
             1, ["- a: still failing", "- b: still failing"]),
        ]
        for case, behaviour, expected, outcomes in cases:
            with self.subTest(case=case):
                self.reset_reruns()
                self.set_rerun(behaviour)
                code, out, err = self.run_gate()
                self.assertEqual((code, err), (expected, ""), out)
                tests = self.section(self.record_text(), "## Reruns").split("\n")[1:3]
                self.assertEqual([line.split(";")[0] for line in tests], outcomes)
        rule = factory_gate.still_failing
        self.assertEqual(rule(["a", "b"], 0, []), [])
        self.assertEqual(rule(["a", "b"], 0, ["b"]), ["b"])
        self.assertEqual(rule(["a", "b"], 0, ["zz"]), [])
        self.assertEqual(rule(["a", "b"], 1, ["b", "zz"]), ["b"])
        self.assertEqual(rule(["a", "b"], 1, ["zz"]), ["a", "b"])
        self.assertEqual(rule(["a", "b"], 3, []), ["a", "b"])
        self.assert_clean(before)

    def assert_flaky_pass(self, attempts):
        self.name_tests("tests.b", "tests.a", "tests.b")
        self.set_rerun(self.pass_on(attempts))
        head = self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        word = "attempt" if attempts == 1 else "attempts"
        self.assertEqual(out, f"GATE: PASS (flaky: tests.b, tests.a; {attempts} rerun {word}) "
                              f"{JOB}/round-1/checks.md\n")
        text = self.record_text()
        lines = text.split("\n")
        self.assertEqual(lines[:2], ["GATE: PASS", f"COMMIT: {head}"])
        self.assertTrue(lines[2].startswith("FLAKY: "), lines[2])
        self.assertEqual(json.loads(lines[2][len("FLAKY: "):]), ["tests.b", "tests.a"])
        self.assertEqual(lines[3], "")
        summary = self.section(text, "## Summary").split("\n")
        self.assertIn("exit 1 after", summary[0])
        self.assertEqual(summary[-1], f"- Flaky tests: tests.b, tests.a (passed after "
                                      f"{attempts} rerun {word}).")
        fields = factory_ledger.header(text)
        self.assertEqual((fields["GATE"], fields["COMMIT"]), ("PASS", head))
        self.assertEqual(factory_ledger.gate_verdict(self.job_dir, 1), "PASS")
        self.assert_clean(before)

    def test_us5_4_flaky_pass_on_the_first_rerun(self):
        self.assert_flaky_pass(1)

    def test_us5_4_flaky_pass_on_the_second_rerun(self):
        self.assert_flaky_pass(2)

    def test_us5_5_a_test_still_failing_fails_the_round(self):
        self.name_tests("tests.a", "tests.b")
        self.set_rerun('echo tests.b >> "$FACTORY_FAILED_TESTS"\nexit 1\n')
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        self.assertIn("checks exited 1", out)
        text = self.record_text()
        self.assertEqual(text.split("\n")[2], "")
        self.assertNotIn("FLAKY", factory_ledger.header(text))
        self.assertNotIn("FLAKY:", text)
        self.assertNotIn("Flaky tests", text)
        self.assertEqual(factory_ledger.gate_verdict(self.job_dir, 1), "FAIL")
        self.assert_clean(before)

    def test_us5_6_reruns_section_and_log(self):
        long_line = "  FAIL tests.a " + "x" * 300 + "  "
        self.name_tests("tests.a", "tests.b", "tests.c",
                        output=[long_line, "  tests.c failed here  ", "tests.c again"])
        self.set_rerun('if [ "$n" -eq 1 ]; then echo tests.b >> "$FACTORY_FAILED_TESTS"; '
                       "exit 4; fi\nexit 0\n")
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        text = self.record_text()
        self.assertEqual(self.headings(text), ["## Summary", "## Protected paths", "## Reruns",
                                               "## checks.sh"])
        reruns = self.section(text, "## Reruns").split("\n")
        self.assertEqual(reruns[:4], [
            "Tests:",
            "- tests.a: passed on rerun 1; first failure: " + long_line.strip()[:200],
            "- tests.b: passed on rerun 2; first failure: (not in the log)",
            "- tests.c: passed on rerun 1; first failure: tests.c failed here",
        ])
        self.assertEqual(len(reruns[1]), len("- tests.a: passed on rerun 1; first failure: ") + 200)
        self.assertEqual(reruns[4], "Attempts:")
        self.assertRegex(reruns[5], r"^- Rerun 1: exit 4 after \d+\.\d seconds: "
                                    r"tests\.a, tests\.b, tests\.c$")
        self.assertRegex(reruns[6], r"^- Rerun 2: exit 0 after \d+\.\d seconds: tests\.b$")
        self.assertEqual(len(reruns), 7)
        self.assertEqual(self.log_text(), "\n".join([
            "checks start", long_line, "  tests.c failed here  ", "tests.c again",
            "===== rerun 1: tests.a, tests.b, tests.c =====",
            "RERUN 1: tests.a tests.b tests.c",
            "===== rerun 2: tests.b =====",
            "RERUN 2: tests.b",
        ]) + "\n")
        self.assertEqual(self.block(text), ["checks start", long_line, "  tests.c failed here  ",
                                            "tests.c again"])
        self.assert_clean(before)

    def assert_plain_record(self, expected=1):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (expected, ""), out)
        self.assertTrue(out.startswith("GATE: PASS " if expected == 0 else "GATE: FAIL "), out)
        self.assertFalse((self.dir / "rerun.log").exists())
        text = self.record_text()
        self.assertNotIn("FLAKY:", text)
        self.assertEqual(text.split("\n")[2], "")
        self.assertEqual(self.headings(text), ["## Summary", "## Protected paths", "## checks.sh"])
        self.assertNotIn("=====", self.log_text())

    def test_us5_7_no_rerun_without_script_names_or_with_a_protected_hit(self):
        start = self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        with self.subTest(case="no rerun script"):
            self.name_tests("tests.a")
            self.assert_plain_record()
        self.set_rerun(self.pass_on(1))
        with self.subTest(case="no named tests"):
            self.name_tests()
            self.assert_plain_record()
        with self.subTest(case="passing checks that name tests"):
            self.name_tests("tests.a", code=0)
            self.assert_plain_record(expected=0)
        with self.subTest(case="protected hit"):
            self.name_tests("tests.a")
            self.commit(write={"factory/config.json": '{"x": 1}\n'})
            self.assert_plain_record()
            self.assertEqual(self.section(self.record_text(), "## Protected paths"),
                             "- M factory/config.json: factory-owned")
            git(self.workspace, "reset", "-q", "--hard", start)
        self.assert_clean(before)

    def test_us5_branch_rerun_script_change_fails(self):
        self.set_rerun(self.pass_on(1), marker="MAIN-RERUN")
        self.name_tests("tests.a")
        branch_script = "#!/bin/sh\necho BRANCH-RERUN\nexit 0\n"
        for letter in ("A", "M"):
            with self.subTest(letter=letter):
                if letter == "M":
                    self.base_commit({"factory/rerun.sh": "#!/bin/sh\nexit 1\n"})
                hits = self.assert_fails_on("factory/rerun.sh",
                                            write={"factory/rerun.sh": branch_script})
                self.assertEqual(hits, f"- {letter} factory/rerun.sh: factory-owned")
                self.assertNotIn("BRANCH-RERUN", self.log_text())
                self.assertNotIn("## Reruns", self.record_text())
                self.assertFalse((self.dir / "rerun.log").exists())

    def test_us5_rerun_script_that_cannot_start_exits_2(self):
        temp = self.dir / "tmp"
        temp.mkdir()
        self.name_tests("tests.a")
        self.set_rerun(self.pass_on(1))
        self.commit(write={"src/app.txt": "feature\n"})
        before = (self.job_dir / "job.json").read_bytes()
        real = factory_gate.subprocess.run

        def run(args, *rest, **kwargs):
            if len(args) > 1 and str(args[1]).endswith("factory/rerun.sh"):
                raise FileNotFoundError(2, "No such file or directory")
            return real(args, *rest, **kwargs)

        with mock.patch.object(factory_gate.subprocess, "run", side_effect=run), \
                mock.patch.object(tempfile, "tempdir", str(temp)):
            self.assert_refused("rerun.sh", "No such file or directory")
        self.assertEqual(list(temp.iterdir()), [])
        self.assert_clean(before)

    # ---- US3: the builder's finish nudge ------------------------------------------

    def run_nudge(self, *argv, project_root=None, env=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_nudge.main(
            list(argv) or [JOB], jobs_dir=self.jobs, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts, out=out, err=err,
            project_root=self.main if project_root is None else project_root,
            env=os.environ if env is None else env,
        )
        return code, out.getvalue(), err.getvalue()

    def assert_nudge_refused(self, *phrases, argv=(), project_root=None, env=None):
        code, out, err = self.run_nudge(*argv, project_root=project_root, env=env)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("factory_nudge: "), err)
        self.assertNotIn("Traceback", err)
        for phrase in phrases:
            self.assertIn(phrase, err)
        self.assertEqual([p for p in self.job_dir.rglob("checks.*")], [])
        return err

    def assert_allowed(self, *argv, env=None):
        code, out, err = self.run_nudge(*argv, env=env)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(out.startswith("NUDGE: ALLOW"), out)
        return out

    def marker_checks(self, code=3):
        """Checks that write a marker file outside the repositories, then exit code."""
        marker = self.dir / "marker.txt"
        self.set_checks(f'#!/bin/sh\necho ran > "{marker.as_posix()}"\necho FAILING\n'
                        f"exit {code}\n")
        return marker

    def test_us3_1_failing_checks_block_with_the_last_40_lines(self):
        self.set_checks('#!/bin/sh\ni=1\nwhile [ "$i" -le 60 ]; do\n'
                        '  echo "line $i"\n  i=$((i + 1))\ndone\nexit 3\n')
        code, out, err = self.run_nudge(JOB)
        self.assertEqual((code, err), (1, ""), out)
        lines = out.split("\n")
        self.assertEqual(lines[0], "NUDGE: BLOCK: the project checks exited 3")
        self.assertIn("BLOCKED", out)
        self.assertEqual(factory_nudge.NUDGE_TAIL, 40)
        start = lines.index("```")
        self.assertEqual(lines[start + 1:start + 41], [f"line {i}" for i in range(21, 61)])
        self.assertEqual(lines[start + 41:], ["```", ""])
        self.assertNotIn("line 20", lines)
        self.assertTrue(out.endswith("```\n"))

    def test_us3_2_again_lets_the_builder_stop(self):
        marker = self.marker_checks()
        self.assert_allowed(JOB, "--again")
        self.assertFalse(marker.exists())
        self.assertEqual(self.run_nudge(JOB)[0], 1)
        self.assertTrue(marker.exists())

    def test_us3_passing_checks_allow_the_stop(self):
        self.assert_allowed()
        self.assert_allowed("22")

    def test_us3_us4_2_the_nudge_runs_fast_checks(self):
        seen = self.dir / "mode.txt"
        self.set_checks(f'#!/bin/sh\necho "${{FACTORY_CHECKS-unset}}" > "{seen.as_posix()}"\n'
                        "exit 0\n")
        env = dict(os.environ, FACTORY_CHECKS="full")
        for mode in (None, "full", "auto"):
            with self.subTest(mode=mode):
                if mode is None:
                    self.local.unlink(missing_ok=True)
                else:
                    self.set_mode(mode)
                seen.unlink(missing_ok=True)
                self.assert_allowed(env=env)
                self.assertEqual(seen.read_bytes(), b"fast\n")
                self.assertEqual(env["FACTORY_CHECKS"], "full")

    def test_us3_us4_4_an_invalid_mode_exits_2_before_running_anything(self):
        marker = self.marker_checks(code=0)
        for mode in ("fast", "FULL", "", 1, None, True, ["full"]):
            for argv in ([JOB], [JOB, "--again"]):
                with self.subTest(mode=mode, argv=argv):
                    self.set_mode(mode)
                    self.assert_nudge_refused("gate_checks_mode", argv=argv)
                    self.assertFalse(marker.exists())
        self.local.unlink()
        config = dict(CONFIG, protected_paths=[], gate_checks_mode="fast")
        for argv in ([JOB], [JOB, "--again"]):
            with self.subTest(unvalidated=True, argv=argv):
                with mock.patch.object(factory_config, "load", return_value=config), \
                        mock.patch.object(factory_ledger, "find_job",
                                          side_effect=AssertionError("job read")):
                    self.assert_nudge_refused("gate_checks_mode", argv=argv)
                self.assertFalse(marker.exists())

    def test_us3_invalid_utf8_output_is_decoded_with_replacement(self):
        self.set_checks("#!/bin/sh\nprintf 'bad \\377\\376 bytes\\n'\nexit 1\n")
        code, out, err = self.run_nudge()
        self.assertEqual(code, 1, out)
        self.assertIn("�", out)
        self.assertIn("bad ", out)
        self.assertNotIn("Traceback", err)
        self.assertEqual(err, "")

    def test_us3_no_shell_exits_2(self):
        empty = self.dir / "empty"
        empty.mkdir()
        env = dict(os.environ, PATH=str(empty))
        for argv in ([JOB], [JOB, "--again"]):
            with self.subTest(argv=argv):
                self.assert_nudge_refused("bash", argv=argv, env=env)

    def test_us3_runs_the_main_checkouts_checks(self):
        self.set_checks("#!/bin/sh\necho MAIN-COPY\nexit 1\n")
        self.commit(write={"factory/checks.sh": "#!/bin/sh\necho BRANCH-COPY\nexit 0\n"})
        code, out, err = self.run_nudge()
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn("MAIN-COPY", out)
        self.assertNotIn("BRANCH-COPY", out)
        self.assertNotIn("ORIGIN-COPY", out)

    def test_us3_writes_nothing(self):
        temp = self.dir / "tmp"
        temp.mkdir()
        before = (self.job_dir / "job.json").read_bytes()
        with mock.patch.object(tempfile, "tempdir", str(temp)):
            self.set_checks('#!/bin/sh\necho "names=$FACTORY_FAILED_TESTS"\n'
                            'echo tests.a >> "$FACTORY_FAILED_TESTS"\nexit 1\n')
            self.assertEqual(self.run_nudge()[0], 1)
            self.assertEqual(self.run_nudge(JOB, "--again")[0], 0)
            self.set_checks(PASSING)
            self.assertEqual(self.run_nudge()[0], 0)
        self.assertEqual([p for p in self.job_dir.rglob("checks.*")], [])
        self.assertEqual(sorted(p.name for p in self.job_dir.iterdir()), ["job.json", "round-1"])
        self.assertEqual(list((self.job_dir / "round-1").iterdir()), [])
        self.assertEqual(list(temp.iterdir()), [])
        self.assert_clean(before)

    def test_us3_needs_no_build_round(self):
        for fields in ({}, {"round": 0}, {"round": 2}, {"round": "1"}):
            with self.subTest(fields=fields):
                self.write_record(**fields)
                self.assert_allowed()

    def test_us3_refusals_exit_2(self):
        for argv in ([], ["--again"]):
            with self.subTest(argv=argv):
                self.assert_nudge_refused("no job", argv=["999-nope", *argv])
                self.assert_nudge_refused("no job for issue 999", argv=["999", *argv])
        for argv in ([JOB, "extra"], [JOB, "--again", "--again", "extra"], ["--force", JOB]):
            with self.subTest(argv=argv):
                self.assert_nudge_refused(argv=argv)
        for argv in ([JOB], [JOB, "--again"]):
            with self.subTest(argv=argv):
                self.write_record(round=1, workspace="")
                self.assert_nudge_refused("workspace", argv=argv)
                self.write_record(round=1, workspace=".worktrees/missing")
                self.assert_nudge_refused("does not exist", argv=argv)
                self.write_record(round=1)
                self.shipped.write_text("{not json", encoding="utf-8")
                self.assert_nudge_refused("config.json", argv=argv)
                self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        git(self.main, "rm", "-q", "factory/checks.sh")
        git(self.main, "commit", "-q", "-m", "No checks")
        for argv in ([JOB], [JOB, "--again"]):
            with self.subTest(argv=argv, checks=False):
                self.assert_nudge_refused("factory/checks.sh", argv=argv)

    def test_us3_an_unexpected_error_is_one_line(self):
        with mock.patch.object(factory_gate, "run_checks", side_effect=RuntimeError("boom")):
            err = self.assert_nudge_refused("internal error", "boom")
        self.assertTrue(err.startswith("factory_nudge: internal error: "), err)

    # ---- US6: an update may add upstream's allowlist entries ------------------

    def upstream_commit(self, files, repo=None):
        """Commit {path: text or bytes} in the temporary upstream; return its SHA."""
        repo = self.upstream if repo is None else repo
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        if files:
            git(repo, "add", "--", *files)
        git(repo, "commit", "-q", "--allow-empty", "-m", "Upstream")
        return git(repo, "rev-parse", "HEAD")

    def make_upstream(self, old_log=None, new_log=None, base_perms=BASE_PERMS, url=True):
        """An upstream whose main moves old pin -> new pin, and a base pinned to the old one.

        The new commit's changelog adds #2, whose applied steps allow New(x) and
        New(y). The base's permission settings are base_perms (JSON, or text).
        """
        if old_log is None:
            old_log = changelog(entry(1, applied=[("allow", "Old(a)")]))
        if new_log is None:
            new_log = changelog(entry(2, applied=[("allow", "New(x)"), ("gitignore", "tmp/"),
                                                  ("allow", "New(y)")]),
                                entry(1, applied=[("allow", "Old(a)")]))
        from_template(self, lambda: self.build_upstream(old_log, new_log),
                      key=("upstream", old_log, new_log))
        if url:
            self.local.write_text(json.dumps({"upstream_url": str(self.upstream)}),
                                  encoding="utf-8")
        if not isinstance(base_perms, (str, bytes)):
            base_perms = json.dumps(base_perms, indent=2) + "\n"
        self.base_commit({PIN: f"{self.old_pin}\n", PERMS: base_perms})

    def build_upstream(self, old_log, new_log):
        """The upstream repository with the old pin and the new pin on main."""
        self.upstream = self.dir / "upstream"
        git(self.dir, "init", "-q", "-b", "main", str(self.upstream))
        self.configure(self.upstream)
        self.old_pin = self.upstream_commit({"CHANGELOG.md": old_log} if old_log else {})
        self.new_pin = self.upstream_commit({"CHANGELOG.md": new_log} if new_log else {})

    def settings(self, allow=None, **changes):
        """BASE_PERMS with permissions.allow replaced and top-level keys changed, as text."""
        data = json.loads(json.dumps(BASE_PERMS))
        if allow is not None:
            data["permissions"]["allow"] = allow
        data.update(changes)
        return json.dumps(data, indent=2) + "\n"

    def update_branch(self, perms, pin=None, write=()):
        """Commit the updater's output shape: the new pin and the permission settings."""
        files = {PIN: f"{self.new_pin if pin is None else pin}\n"}
        if perms is not None:
            files[PERMS] = perms
        files.update(dict(write))
        return self.commit(message="Update factory", write=files)

    def allowed(self, *entries):
        names = ", ".join(f"`{e}`" for e in entries)
        return f"allowed: {PERMS} adds {names} (applied steps from upstream {self.new_pin[:7]})"

    def assert_update_allowed(self, *entries):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("GATE: PASS"), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: PASS\n"))
        self.assertEqual(self.section(text, "## Protected paths"), self.allowed(*entries))
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(summary[1], "- Protected paths changed: none.")
        self.assertEqual(summary[2], f"- {PERMS} only adds upstream's applied steps "
                                     f"(upstream {self.new_pin[:7]}).")
        self.assertIn(git(self.workspace, "rev-parse", "--short=7", "HEAD"), summary[3])
        return text

    def assert_no_allowance(self, *reasons, status="M"):
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertTrue(out.startswith("GATE: FAIL"), out)
        self.assertIn(f"protected paths changed: {PERMS}", out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        hits = self.section(text, "## Protected paths")
        prefix = f"- {status} {PERMS}: factory-owned (no applied-step allowance: "
        self.assertTrue(hits.startswith(prefix) and hits.endswith(")"), hits)
        self.assertEqual(len(hits.split("\n")), 1, hits)
        for reason in reasons:
            self.assertIn(reason, hits)
        self.assertEqual(self.section(text, "## Summary").split("\n")[1],
                         f"- Protected paths changed: {PERMS} (factory-owned).")
        self.assertNotIn("only adds upstream's applied steps", text)
        return hits

    def recorded_git(self):
        """Patch the Ledger's git to record each call's arguments; return the list."""
        calls = []
        real = factory_ledger.git

        def recording(workspace, *args, **kwargs):
            calls.append(args)
            return real(workspace, *args, **kwargs)

        patcher = mock.patch.object(factory_ledger, "git", recording)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    # US6.1

    def test_us6_1_appending_upstreams_applied_steps_passes(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)", "New(y)"]))
        self.assert_update_allowed("New(x)", "New(y)")

    def test_us6_1_creating_permissions_and_allow_from_an_empty_object_passes(self):
        self.make_upstream(base_perms="{}\n")
        self.update_branch('{\n  "permissions": {\n    "allow": ["New(y)", "New(x)"]\n  }\n}\n')
        self.assert_update_allowed("New(y)", "New(x)")

    def test_us6_1_creating_allow_inside_existing_permissions_passes(self):
        self.make_upstream(base_perms='{"permissions": {"deny": []}}\n')
        self.update_branch('{"permissions": {"deny": [], "allow": ["New(x)"]}}\n')
        self.assert_update_allowed("New(x)")

    def test_us6_1_appending_only_the_listed_values_not_yet_present_passes(self):
        self.make_upstream(base_perms=self.settings(["Old(a)", "New(x)"]))
        self.update_branch(self.settings(["Old(a)", "New(x)", "New(y)"]))
        self.assert_update_allowed("New(y)")

    def test_us6_1_a_missing_changelog_at_the_old_pin_makes_every_entry_new(self):
        self.make_upstream(old_log="")
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_update_allowed("New(x)")

    def test_us6_1_entries_already_at_the_old_pin_are_not_allowed(self):
        self.make_upstream(base_perms="{}\n")
        self.update_branch('{"permissions": {"allow": ["Old(a)"]}}\n')
        self.assert_no_allowance("adds `Old(a)`, which upstream's applied steps don't list")

    # US6.2

    def test_us6_2_the_branchs_own_changelog_is_never_read(self):
        self.make_upstream()
        own = changelog(entry(3, applied=[("allow", "Evil(*)")]))
        self.update_branch(self.settings(["Old(a)", "Old(b)", "Evil(*)"]),
                           write={"CHANGELOG.md": own})
        self.assert_no_allowance("adds `Evil(*)`, which upstream's applied steps don't list")

    def test_us6_2_without_upstream_url_the_updaters_default_is_fetched(self):
        self.make_upstream(url=False)
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        calls = self.recorded_git()
        with mock.patch.object(factory_update, "DEFAULT_UPSTREAM", str(self.upstream)):
            self.assert_update_allowed("New(x)")
        fetches = [args for args in calls if args[0] == "fetch"]
        self.assertEqual(fetches, [("fetch", "--no-tags", "--quiet", str(self.upstream), "main")])

    def test_us6_2_the_main_checkouts_upstream_url_is_fetched(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        calls = self.recorded_git()
        with mock.patch.object(factory_update, "DEFAULT_UPSTREAM", str(self.dir / "nowhere")):
            self.assert_update_allowed("New(x)")
        self.assertIn(("fetch", "--no-tags", "--quiet", str(self.upstream), "main"), calls)

    def test_us6_2_a_short_or_non_hex_new_pin_gets_no_allowance(self):
        self.make_upstream()
        start = git(self.workspace, "rev-parse", "HEAD")
        perms = self.settings(["Old(a)", "Old(b)", "New(x)"])
        for pin in (self.new_pin[:12], "g" * 40, self.new_pin + "0"):
            with self.subTest(pin=pin):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.update_branch(perms, pin=pin)
                self.assert_no_allowance(f'new pin "{pin}" is not a full 40-character SHA')

    def test_us6_2_a_new_pin_upstream_main_lacks_gets_no_allowance(self):
        self.make_upstream()
        git(self.upstream, "checkout", "-q", "-b", "other")
        other = self.upstream_commit({"CHANGELOG.md": changelog(
            entry(5, applied=[("allow", "New(x)")]))})
        git(self.upstream, "checkout", "-q", "main")
        start = git(self.workspace, "rev-parse", "HEAD")
        perms = self.settings(["Old(a)", "Old(b)", "New(x)"])
        for pin in (other, start):
            with self.subTest(pin=pin):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.update_branch(perms, pin=pin)
                self.assert_no_allowance(f"new pin {pin} is not on upstream main from "
                                         f"{self.upstream}")

    def test_us6_2_an_old_pin_that_does_not_resolve_gets_no_allowance(self):
        self.make_upstream()
        for old, reason in (("abcdef1234", "old pin abcdef1234 is not a commit after fetching"),
                            ("not-a-sha", 'old pin "not-a-sha" is not hex')):
            with self.subTest(old=old):
                self.base_commit({PIN: f"{old}\n"})
                self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
                self.assert_no_allowance(reason)

    def test_us6_2_a_missing_old_pin_gets_no_allowance(self):
        self.make_upstream()
        self.base_commit({}, remove=[PIN])
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_no_allowance(f"no {PIN} at the merge base")

    def test_us6_2_the_updaters_parser_decides_the_allowed_list(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "Patched(z)"]))
        self.assert_no_allowance("adds `Patched(z)`")
        real = factory_changelog.parse

        def patched(text):
            entries = real(text)
            for item in entries:
                item.applied = [("allow", "Patched(z)")]
            return entries

        with mock.patch.object(factory_changelog, "parse", side_effect=patched) as parse:
            self.assert_update_allowed("Patched(z)")
        self.assertEqual(parse.call_count, 2)

    # US6.3

    def test_us6_3_changes_beyond_appending_listed_entries_fail_with_the_reason(self):
        self.make_upstream()
        start = git(self.workspace, "rev-parse", "HEAD")
        cases = [
            ("unlisted", self.settings(["Old(a)", "Old(b)", "New(x)", "Other(q)"]),
             "adds `Other(q)`, which upstream's applied steps don't list"),
            ("twice", self.settings(["Old(a)", "Old(b)", "New(x)", "New(x)"]),
             "adds `New(x)` twice"),
            ("present", self.settings(["Old(a)", "Old(b)", "Old(a)"]),
             "adds `Old(a)`, which is already present"),
            ("changed", self.settings(["Old(a)", "Old(c)", "New(x)"]),
             "changes the existing entry `Old(b)` to `Old(c)`"),
            ("reordered", self.settings(["Old(b)", "Old(a)", "New(x)"]),
             "reorders the existing entry `Old(a)`"),
            ("removed", self.settings(["Old(a)"]),
             "removes the existing entry `Old(b)`"),
            ("true to 1", self.settings(["Old(a)", "Old(b)", "New(x)"], flag=1),
             "changes flag besides permissions.allow"),
            ("1 to 1.0", self.settings(["Old(a)", "Old(b)", "New(x)"], level=1.0),
             "changes level besides permissions.allow"),
            ("deny", self.settings(["Old(a)", "Old(b)", "New(x)"],
                                   permissions={"allow": ["Old(a)", "Old(b)", "New(x)"],
                                                "deny": ["X"]}),
             "changes permissions.deny besides permissions.allow"),
            ("new key", self.settings(["Old(a)", "Old(b)", "New(x)"], extra=None),
             f"{PERMS} changes extra besides permissions.allow"),
            ("no entry", json.dumps(BASE_PERMS) + "\n", f"{PERMS} adds no entry"),
        ]
        for name, perms, reason in cases:
            with self.subTest(case=name):
                git(self.workspace, "reset", "-q", "--hard", start)
                self.update_branch(perms)
                self.assert_no_allowance(reason)

    def test_us6_3_a_whitespace_and_key_order_reformat_with_listed_additions_passes(self):
        self.make_upstream()
        self.update_branch('{"level":1,"flag":true,\r\n"permissions":{"deny":[],"allow":'
                           '["Old(a)","Old(b)","New(x)"]}}')
        self.assert_update_allowed("New(x)")

    # US6.4

    def test_us6_4_a_bad_file_at_the_base_or_head_gets_no_allowance(self):
        self.make_upstream()
        good = self.settings(["Old(a)", "Old(b)", "New(x)"])
        cases = [
            ("array", "[]\n", f"{PERMS} at {{where}} is not a JSON object"),
            ("duplicate", '{"permissions": {"allow": []}, "a": {"b": 1, "b": 2}}\n',
             f'{PERMS} at {{where}} has a duplicate key "b"'),
            ("not utf-8", b'{"x": "\xff"}\n', f"{PERMS} at {{where}} is not UTF-8"),
            ("not json", "{not json\n", f"{PERMS} at {{where}} is not valid JSON"),
            ("permissions", '{"permissions": []}\n',
             f"{PERMS} at {{where}}: permissions is not an object"),
            ("allow", '{"permissions": {"allow": {}}}\n',
             f"{PERMS} at {{where}}: permissions.allow is not a list"),
        ]
        for name, bad, reason in cases:
            with self.subTest(case=name, at="base"):
                self.base_commit({PERMS: bad})
                self.update_branch(good)
                self.assert_no_allowance(reason.format(where="the merge base"))
            with self.subTest(case=name, at="HEAD"):
                self.base_commit({PERMS: self.settings()})
                self.update_branch(bad)
                self.assert_no_allowance(reason.format(where="HEAD"))

    def test_us6_4_a_symlink_at_the_base_or_head_gets_no_allowance(self):
        self.make_upstream()
        good = self.settings(["Old(a)", "Old(b)", "New(x)"])
        self.base_commit({PERMS: "other.json"}, modes={PERMS: "120000"})
        self.commit(stage={PIN: f"{self.new_pin}\n", PERMS: good})
        self.assert_no_allowance(f"{PERMS} at the merge base is not a regular file", status="T")
        self.base_commit({PERMS: self.settings()})
        self.commit(stage={PIN: f"{self.new_pin}\n"})
        self.stage(self.workspace, PERMS, "other.json", "120000")
        git(self.workspace, "commit", "-q", "-m", "Link")
        self.assert_no_allowance(f"{PERMS} at HEAD is not a regular file", status="T")

    def test_us6_4_a_file_missing_at_the_base_gets_no_allowance(self):
        self.make_upstream()
        self.base_commit({}, remove=[PERMS])
        self.update_branch('{"permissions": {"allow": ["New(x)"]}}\n')
        self.assert_no_allowance(f"{PERMS} is missing at the merge base", status="A")

    def test_us6_4_an_unreachable_or_invalid_upstream_url_gets_no_allowance(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        nowhere = str(self.dir / "nowhere")
        for value, reason in ((nowhere, f"cannot fetch main from {nowhere}"),
                              ("-oProxyCommand=x", "upstream_url -oProxyCommand=x starts with -"),
                              ("", 'upstream_url must be a non-empty string, found ""')):
            with self.subTest(url=value):
                self.local.write_text(json.dumps({"upstream_url": value}), encoding="utf-8")
                calls = self.recorded_git()
                self.assert_no_allowance(reason)
                fetched = any(args[0] == "fetch" for args in calls)
                self.assertEqual(fetched, value == nowhere)

    def test_us6_4_a_non_utf8_upstream_changelog_gets_no_allowance(self):
        self.make_upstream(new_log=b"# Changelog\n\n## #2: x\n\xff\n")
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_no_allowance(f"CHANGELOG.md at upstream {self.new_pin[:7]} is not UTF-8")

    def test_us6_4_a_malformed_applied_step_gets_no_allowance(self):
        self.make_upstream(new_log=changelog(entry(2, applied=["- allow New(x)\n"])))
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        self.assert_no_allowance(f"malformed applied step in #2 at upstream "
                                 f'{self.new_pin[:7]}: "- allow New(x)"')

    def test_us6_4_a_git_that_cannot_start_gets_no_allowance(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        real = factory_ledger.git

        def broken(workspace, *args, **kwargs):
            if args[0] == "fetch":
                raise factory_ledger.Refusal("cannot run git: gone")
            return real(workspace, *args, **kwargs)

        with mock.patch.object(factory_ledger, "git", broken):
            self.assert_no_allowance("cannot run git: gone")

    # US6.5

    def test_us6_5_without_a_pin_move_nothing_is_fetched_and_us2_applies(self):
        self.make_upstream()
        self.commit(write={PERMS: self.settings(["Old(a)", "Old(b)", "New(x)"])})
        calls = self.recorded_git()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"),
                         f"- M {PERMS}: factory-owned")
        self.assertEqual([args for args in calls if args[0] == "fetch"], [])

    def test_us6_5_a_pin_move_without_the_permission_file_fetches_nothing(self):
        self.make_upstream()
        self.update_branch(None)
        calls = self.recorded_git()
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"), "None.")
        self.assertEqual(len(self.section(self.record_text(), "## Summary").split("\n")), 3)
        self.assertEqual([args for args in calls if args[0] == "fetch"], [])

    # FR-003, SC-001: the allowance hides no other hit

    def test_us6_fr_003_an_allowed_file_does_not_hide_other_hits(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]),
                           write={"factory/checks.sh": "#!/bin/sh\nexit 0\n"})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertIn("protected paths changed: factory/checks.sh", out)
        self.assertNotIn(PERMS, out)
        text = self.record_text()
        self.assertTrue(text.startswith("GATE: FAIL\n"))
        self.assertEqual(self.section(text, "## Protected paths").split("\n"),
                         ["- M factory/checks.sh: factory-owned", self.allowed("New(x)")])
        summary = self.section(text, "## Summary").split("\n")
        self.assertEqual(summary[1], "- Protected paths changed: factory/checks.sh "
                                     "(factory-owned).")
        self.assertEqual(summary[2], f"- {PERMS} only adds upstream's applied steps "
                                     f"(upstream {self.new_pin[:7]}).")

    # Case: the exact permission path only

    def test_us6_another_case_of_the_permission_path_gets_no_allowance(self):
        self.make_upstream()
        other = PERMS.upper()
        calls = self.recorded_git()
        self.commit(stage={PIN: f"{self.new_pin}\n",
                           other: self.settings(["Old(a)", "Old(b)", "New(x)"])})
        code, out, err = self.run_gate()
        self.assertEqual((code, err), (1, ""), out)
        self.assertEqual(self.section(self.record_text(), "## Protected paths"),
                         f"- A {other}: factory-owned")
        self.assertEqual([args for args in calls if args[0] == "fetch"], [])

    # FR-006, FR-007: the merge-time run

    def test_us6_the_merge_time_run_applies_the_allowance(self):
        self.make_upstream()
        self.update_branch(self.settings(["Old(a)", "Old(b)", "New(x)"]))
        config = factory_config.load("factory_gate", self.shipped, self.local,
                                     factory_config.HostRegistry(self.hosts))
        verdict, head, path, reasons = factory_gate.merge_run(
            self.jobs, JOB, config, self.hosts, self.main, os.environ)
        self.assertEqual((verdict, reasons), ("PASS", []))
        self.assertEqual(path, f"{JOB}/round-1/merge-checks.md")
        text = (self.job_dir / "round-1" / "merge-checks.md").read_bytes().decode("utf-8")
        self.assertTrue(text.startswith("GATE: PASS\n"))
        self.assertEqual(self.section(text, "## Protected paths"), self.allowed("New(x)"))
        self.assertIn(f"- {PERMS} only adds upstream's applied steps "
                      f"(upstream {self.new_pin[:7]}).", self.section(text, "## Summary"))
        self.assertFalse((self.job_dir / "round-1" / "checks.md").exists())


class DocsTest(unittest.TestCase):
    def test_agents_md_docstring_and_adr(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("python3 -B factory/bin/factory_gate.py <job>", agents)
        for phrase in ("factory_gate.py <job>", "GATE: PASS", "COMMIT:", "## Protected paths",
                       "## checks.sh", "checks.log"):
            self.assertIn(phrase, factory_gate.__doc__)
        path = ROOT / "docs" / "decisions" / "0022-gate-project-checks.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("permissions_path", "--no-renames", "checks.log", "System32"):
            self.assertIn(phrase, text)
        for phrase in ("protected_paths", "matches protected pattern", "Protected paths changed"):
            self.assertIn(phrase, factory_gate.__doc__)
        path = ROOT / "docs" / "decisions" / "0024-gate-protected-paths.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("fnmatchcase", "casefold", "factory-owned"):
            self.assertIn(phrase, text)
        for phrase in ("FACTORY_CHECKS", "gate_checks_mode"):
            self.assertIn(phrase, factory_gate.__doc__)
        path = ROOT / "docs" / "decisions" / "0025-gate-checks-mode.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("FACTORY_CHECKS", "auto", "ADR 0022"):
            self.assertIn(phrase, text)
        self.assertIn("factory/rerun.sh", agents)
        for phrase in ("FACTORY_FAILED_TESTS", "FLAKY:", "## Reruns", "rerun.sh", "===== rerun",
                       "GATE: PASS (flaky:"):
            self.assertIn(phrase, factory_gate.__doc__)
        path = ROOT / "docs" / "decisions" / "0026-gate-flaky-reruns.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("FACTORY_FAILED_TESTS", "ADR 0022", "ADR 0025", "tempfile",
                       "(not in the log)", "fails closed"):
            self.assertIn(phrase, text)
        self.assertIn("python3 -B factory/bin/factory_nudge.py <job> [--again]", agents)
        for phrase in ("factory_nudge.py <job> [--again]", "NUDGE: ALLOW", "NUDGE: BLOCK",
                       "--again", "FACTORY_CHECKS", "40"):
            self.assertIn(phrase, factory_nudge.__doc__)
        path = ROOT / "docs" / "decisions" / "0028-gate-finish-nudge.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("--again", "ADR 0025", "ADR 0022"):
            self.assertIn(phrase, text)

    def test_us6_agents_md_docstrings_and_adr(self):
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("lets an update branch append upstream's `allow` applied steps to the "
                      "permission settings (spec 005 US6)", agents)
        for phrase in ("User Story 6", "applied-step allowance", "factory/UPSTREAM",
                       "DEFAULT_UPSTREAM", "git fetch --no-tags --quiet <url> main",
                       "factory_changelog", "allowed: <file> adds",
                       "only adds upstream's applied steps",
                       "factory-owned (no applied-step allowance: <reason>)"):
            self.assertIn(phrase, factory_gate.__doc__)
        self.assertIn("Gate's applied-step allowance (005 US6)", factory_changelog.__doc__)
        self.assertNotIn("later the", factory_changelog.__doc__)
        path = ROOT / "docs" / "decisions" / "0044-gate-update-allowance.md"
        text = path.read_text(encoding="utf-8")
        for heading in ("## Context", "## Decision", "## Consequences"):
            self.assertIn(heading, text)
        for phrase in ("ADR 0024", "ADR 0038", "--is-ancestor", "import cycle",
                       "no applied-step allowance", "allowed: <file> adds", "true` differs",
                       "key order", "any order", "FETCH_HEAD"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
