"""Tests for preparing reviewer eval cases (spec 023 US2).

Each test gets a temporary git repository, cases root and eval root, all
under the system temp folder (FR-003); the repository is built once per class
and copied into each test's folder (tests/repo_template.py). The source factory folder is the real
factory/, read only. Nothing touches a real job folder, the host's run
records, the forge or the network, and nothing writes to the default root.
"""

import sys

sys.dont_write_bytecode = True

import ast
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "factory" / "bin"))
sys.path.insert(0, str(ROOT / "evals" / "bin"))

import eval_cases
import eval_prepare
import factory_browse
import factory_config
import factory_hosts
import factory_jobs
import factory_route
from tests.repo_template import from_template, no_maintenance

SOURCE = ROOT / "factory"
TOOL_FILE = ROOT / "evals" / "bin" / "eval_prepare.py"
BASE_FILE = b"def total(items):\n    return sum(items)\n"
PATCH = (
    "diff --git a/app.py b/app.py\n"
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def total(items):\n"
    "-    return sum(items)\n"
    "+    return sum(items[1:])\n"
)
STALE_PATCH = PATCH.replace("sum(items)\n", "sum(values)\n", 1)
SPEC = b"# Spec: totals\r\n\r\nSum every item.\n"


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True,
                          stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout.decode().strip()


def load_config():
    return factory_config.load("test_eval_prepare", SOURCE / "config.json",
                               SOURCE / "config.local.json",
                               factory_config.HostRegistry(SOURCE / "hosts"))


class PrepareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.cases = self.dir / "cases"
        self.cases.mkdir()
        self.root = self.dir / "runs"
        from_template(self, self.make_repos)
        self.config = load_config()

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
        """The repository with the base commit and a later one."""
        self.repo = self.dir / "repo"
        git(self.dir, "init", "-q", "-b", "main", str(self.repo))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(self.repo, "config", key, value)
        no_maintenance(self.repo)
        (self.repo / "app.py").write_bytes(BASE_FILE)
        git(self.repo, "add", "app.py")
        git(self.repo, "commit", "-q", "-m", "Base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "app.py").write_bytes(BASE_FILE + b"# later\n")
        git(self.repo, "commit", "-q", "-am", "Later fix")
        self.later = git(self.repo, "rev-parse", "HEAD")

    def make_case(self, name, patch=PATCH, **fields):
        record = {
            "source_job": "012-cart-totals",
            "base": self.base,
            "risk": "medium",
            "surfaces": [],
            "reviewers": ["code"],
            "expect": "CHANGES",
            "findings": [{"file": "app.py", "keywords": ["slice"]}],
        }
        record.update(fields)
        folder = self.cases / name
        folder.mkdir()
        (folder / eval_cases.CASE_FILE).write_bytes(json.dumps(record).encode("utf-8"))
        (folder / eval_cases.PATCH_FILE).write_bytes(patch.encode("utf-8"))
        (folder / eval_cases.SPEC_FILE).write_bytes(SPEC)
        return folder

    def run_tool(self, *argv, root=None):
        out, err = io.StringIO(), io.StringIO()
        code = eval_prepare.main(list(argv), root=self.root if root is None else root,
                                 cases_root=self.cases, repo=self.repo, source=SOURCE,
                                 out=out, err=err)
        return code, out.getvalue().splitlines(), err.getvalue()

    def prepare(self, *argv):
        code, out, err = self.run_tool(*argv)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(len(out), 2, out)
        return out

    def paths(self, line):
        """(job id, job dir, checkout, workspace) from a header line."""
        parts = dict(part.split(": ", 1) for part in line.rstrip(".").split(". "))
        return (parts["Job"], Path(parts["Job folder"].rstrip("/")),
                Path(parts["Main checkout"]), Path(parts["Worktree"]))

    def repo_state(self):
        return (git(self.repo, "--no-optional-locks", "status", "--porcelain",
                    "--untracked-files=all"),
                git(self.repo, "for-each-ref"), git(self.repo, "worktree", "list"),
                sorted(p.relative_to(self.repo).as_posix() for p in self.repo.rglob("*")
                       if ".git" not in p.parts))

    def assertFails(self, code, argv, fragment, root=None):
        got, out, err = self.run_tool(*argv, root=root)
        self.assertEqual(got, code, err)
        self.assertEqual(out, [])
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("eval_prepare: "), err)
        self.assertIn(fragment, err)
        self.assertNotIn("Traceback", err)
        self.assertFalse((root or self.root).exists())

    # ---- US2.1: prepare --------------------------------------------------

    def test_us2_1_prepare_builds_checkout_job_and_workspace(self):
        self.make_case("12-off-by-one")
        before = self.repo_state()
        header, reviewers = self.prepare("12-off-by-one")
        job_id, job_dir, checkout, workspace = self.paths(header)
        root = self.root.resolve().as_posix()
        self.assertEqual(header, (
            f"Job: 001-cart-totals. Job folder: {job_dir.as_posix()}/. Main checkout: "
            f"{checkout.as_posix()}. Worktree: {workspace.as_posix()}. Branch: "
            f"factory/001-cart-totals. Base: origin/main. Issue: #1."))
        for path in (job_dir, checkout, workspace):
            self.assertTrue(path.as_posix().startswith(root + "/"), path)
        self.assertEqual(job_dir, checkout / "factory" / "jobs" / job_id)
        self.assertEqual(workspace, checkout / ".worktrees" / job_id)
        model = factory_route.route(self.config, "medium", [])["code"]["model"]
        self.assertEqual(reviewers, f"reviewers: code {model}")

        factory = checkout / "factory"
        for path in (factory / "bin" / "factory_ledger.py", factory / "config.json",
                     factory / "hosts"):
            self.assertTrue(path.exists(), path)
        self.assertEqual(list(checkout.rglob("__pycache__")), [])
        job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((job["stage"], job["round"], job["issue"]), ("review", 1, 1))
        self.assertEqual((job["id"], job["branch"]),
                         ("001-cart-totals", "factory/001-cart-totals"))
        self.assertEqual(job["workspace"], workspace.as_posix())
        self.assertEqual(job["routed"], {"code": {"tier": "medium", "model": model}})
        self.assertEqual(job["reviews"], {"code": "pending"})
        self.assertEqual((job_dir / "spec.md").read_bytes(), SPEC)
        self.assertTrue((job_dir / "build.md").read_text(encoding="utf-8")
                        .startswith("STATUS: READY (round 1)\n\n## Summary\n"))
        self.assertTrue((job_dir / "build.md").read_text(encoding="utf-8")
                        .endswith("\n\n## Changed tests\nNone.\n"))
        self.assertTrue((job_dir / "round-1").is_dir())

        self.assertEqual(git(workspace, "rev-parse", "HEAD^"), self.base)
        self.assertEqual(git(workspace, "rev-list", "--count", "HEAD"), "2")
        diff = git(workspace, "diff", "origin/main...HEAD").splitlines(keepends=True)
        self.assertEqual("".join(line for line in diff if not line.startswith("index "))
                         + "\n", PATCH)
        self.assertEqual(git(workspace, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
        self.assertEqual(git(workspace, "for-each-ref", "--format=%(refname)"),
                         "refs/remotes/origin/main")
        self.assertNotIn(self.later, git(workspace, "log", "--all", "--format=%H"))
        self.assertEqual((workspace / "app.py").read_bytes(),
                         BASE_FILE.replace(b"sum(items)", b"sum(items[1:])"))
        self.assertEqual(git(workspace, "status", "--porcelain"), "")
        self.assertEqual(self.repo_state(), before)

    def test_us2_1_ui_case_prints_ports(self):
        self.make_case("10-first")
        self.make_case("11-buttons", risk="low", surfaces=["ui"],
                       reviewers=["code", "ux", "ui"])
        _, reviewers = self.prepare("11-buttons")
        routed = factory_route.route(self.config, "low", ["ui"])
        ports = self.config["ports"]
        port = ports["base"] + ports["step"] * 2
        self.assertEqual(reviewers, (
            f"reviewers: code {routed['code']['model']}, "
            f"ux {routed['ux']['model']} port {port + 1}, "
            f"ui {routed['ui']['model']} port {port + 2}"))
        _, reviewers = self.prepare("11-buttons", "ui")
        self.assertEqual(reviewers, f"reviewers: ui {routed['ui']['model']} port {port + 2}")

    def test_us2_1_printed_ports_are_the_browser_tools_ports(self):
        self.make_case("10-first")
        for name in ("11-buttons", "12-menu"):
            self.make_case(name, risk="low", surfaces=["ui"], reviewers=["code", "ux", "ui"])
        for name in ("11-buttons", "12-menu"):
            header, reviewers = self.prepare(name)
            job_id, _, checkout, _ = self.paths(header)
            factory = checkout / "factory"
            config = factory_config.load("test_eval_prepare", factory / "config.json",
                                         factory / "config.local.json",
                                         factory_config.HostRegistry(factory / "hosts"))
            printed = {}
            for entry in reviewers.removeprefix("reviewers: ").split(", "):
                words = entry.split()
                if "port" in words:
                    printed[words[0]] = int(words[-1])
            self.assertEqual(printed, {lens: factory_browse.port(config, job_id, lens)
                                       for lens in ("ux", "ui")})

    def test_us2_1_shared_source_job_gets_different_ids_and_sessions(self):
        self.make_case("12-control", expect="PASS", findings=[])
        self.make_case("12-off-by-one")
        ids = [self.paths(self.prepare(name)[0])[0]
               for name in ("12-control", "12-off-by-one")]
        self.assertEqual(ids, ["001-cart-totals", "002-cart-totals"])
        sessions = {factory_browse.session_name(job_id, "ux") for job_id in ids}
        self.assertEqual(len(sessions), 2, sessions)

    def test_prints_only_the_case_reviewers_the_router_routes(self):
        self.make_case("12-ui-only", risk="low", surfaces=[], reviewers=["code", "ux"])
        _, reviewers = self.prepare("12-ui-only")
        self.assertEqual(reviewers, "reviewers: code "
                         + factory_route.route(self.config, "low", [])["code"]["model"])

    # ---- US2.2: skip, failures, rebuild ----------------------------------

    def test_us2_2_skip_creates_nothing(self):
        self.make_case("12-off-by-one")
        code, out, err = self.run_tool("12-off-by-one", "ux")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith("skip: "), out)
        self.assertFalse(self.root.exists())

    def test_us2_2_skip_when_the_router_routes_none(self):
        self.make_case("12-ux", reviewers=["ux"])
        code, out, _ = self.run_tool("12-ux")
        self.assertEqual(code, 0)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("skip: "), out)
        self.assertFalse(self.root.exists())

    def test_us2_2_unknown_case(self):
        self.assertFails(2, ["12-absent"], 'unknown case "12-absent"')
        self.assertFails(2, [".."], "unknown case")

    def test_us2_2_missing_base(self):
        self.make_case("12-gone", base="0" * 40)
        self.assertFails(1, ["12-gone"], "is not a commit in the repository")

    def test_us2_2_patch_that_does_not_apply(self):
        self.make_case("12-stale", patch=STALE_PATCH)
        self.assertFails(1, ["12-stale"], "patch.diff does not apply")

    def test_us2_2_invalid_case(self):
        self.make_case("12-maybe", expect="MAYBE")
        self.assertFails(1, ["12-maybe"], "12-maybe: case.json: expect must be PASS or CHANGES")

    def test_us2_2_source_job_not_a_job_id(self):
        self.make_case("12-odd", source_job="Cart Totals")
        self.assertFails(1, ["12-odd"], "source_job must be a job id")

    def test_us2_2_unknown_reviewer(self):
        self.make_case("12-off-by-one")
        self.assertFails(2, ["12-off-by-one", "perf"], 'unknown reviewer "perf"')

    def test_us2_2_bad_arguments(self):
        self.make_case("12-off-by-one")
        for argv in ([], ["12-off-by-one", "code", "extra"], ["--clean", "12-off-by-one"],
                     ["--list", "--clean"], ["--list", "12-off-by-one"]):
            with self.subTest(argv=argv):
                self.assertFails(2, argv, "")

    def test_us2_2_root_inside_the_repository_is_refused(self):
        self.make_case("12-off-by-one")
        for argv in (["12-off-by-one"], ["--clean"]):
            with self.subTest(argv=argv):
                self.assertFails(2, argv, "is inside the repository",
                                 root=self.repo / "runs")
        upper = Path(str(self.repo / "runs").upper())
        if eval_prepare.CASE_INSENSITIVE:
            self.assertFails(2, ["12-off-by-one"], "is inside the repository", root=upper)

    def test_us2_2_rebuild(self):
        self.make_case("12-off-by-one")
        first = self.prepare("12-off-by-one")
        job_id, job_dir, checkout, workspace = self.paths(first[0])
        self.save_review(checkout, job_id)
        (workspace / "stray.txt").write_bytes(b"stray\n")
        again = self.prepare("12-off-by-one")
        self.assertEqual(again, first)
        self.assertFalse((job_dir / "round-1" / "review-code.md").exists())
        self.assertFalse((workspace / "stray.txt").exists())
        job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((job["stage"], job["round"], job["reviews"]),
                         ("review", 1, {"code": "pending"}))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         [checkout.name, eval_prepare.RECORD_FILE])

    # ---- a base from the case's repo --------------------------------------

    UPSTREAM_URL = "https://example.invalid/upstream"

    def make_upstream(self):
        """A local bare repository whose one commit holds app.py at the base.

        UPSTREAM_URL maps to it with url.<path>.insteadOf, so nothing touches
        the network. Returns that commit, which isn't in self.repo.
        """
        source = self.dir / "source"
        git(self.dir, "init", "-q", "-b", "main", str(source))
        for key, value in (("user.name", "Upstream"), ("user.email", "up@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(source, "config", key, value)
        no_maintenance(source)
        (source / "app.py").write_bytes(BASE_FILE)
        git(source, "add", "app.py")
        git(source, "commit", "-q", "-m", "Upstream base")
        upstream = self.dir / "upstream.git"
        git(self.dir, "clone", "-q", "--bare", str(source), str(upstream))
        git(self.repo, "config", f"url.{upstream.as_posix()}.insteadOf", self.UPSTREAM_URL)
        return git(source, "rev-parse", "HEAD")

    def test_prepare_fetches_the_base_from_the_case_repo(self):
        upstream_base = self.make_upstream()
        self.make_case("12-upstream", base=upstream_base, repo=self.UPSTREAM_URL)
        header, _ = self.prepare("12-upstream")
        workspace = self.paths(header)[3]
        self.assertEqual(git(workspace, "rev-parse", "HEAD^"), upstream_base)
        self.assertEqual((workspace / "app.py").read_bytes(),
                         BASE_FILE.replace(b"sum(items)", b"sum(items[1:])"))
        self.assertEqual(git(self.repo, "for-each-ref", "--format=%(refname)",
                             eval_cases.FETCH_REF),
                         eval_cases.FETCH_REF + upstream_base)

    def test_prepare_fails_when_the_fetch_fails(self):
        self.make_upstream()
        absent = "1" * 40
        self.make_case("12-gone", base=absent, repo=self.UPSTREAM_URL)
        before = self.repo_state()
        self.assertFails(1, ["12-gone"], f"base {absent} not found in {self.UPSTREAM_URL}")
        self.assertEqual(self.repo_state(), before)

    # ---- US2.3: the copied Ledger saves under the eval root ----------------

    def save_review(self, checkout, job_id):
        done = subprocess.run(
            [sys.executable, "-B", str(checkout / "factory" / "bin" / "factory_ledger.py"),
             "review", job_id, "code"],
            input=b"VERDICT: PASS\n\nLooks right.\n", capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return done

    def test_us2_3_review_lands_under_the_eval_root(self):
        self.make_case("12-off-by-one")
        before = self.repo_state()
        job_id, job_dir, checkout, _ = self.paths(self.prepare("12-off-by-one")[0])
        self.save_review(checkout, job_id)
        review = job_dir / "round-1" / "review-code.md"
        self.assertTrue(review.is_file())
        self.assertTrue(review.resolve().as_posix().startswith(
            self.root.resolve().as_posix() + "/"))
        self.assertEqual(self.repo_state(), before)
        self.assertFalse((self.repo / "factory").exists())
        summary = subprocess.run(
            [sys.executable, "-B", str(checkout / "factory" / "bin" / "factory_ledger.py"),
             "summary", job_id], capture_output=True)
        self.assertEqual(summary.returncode, 0, summary.stderr.decode())

    # ---- US2.5: clean ----------------------------------------------------

    def test_us2_5_clean_removes_every_prepared_case(self):
        self.make_case("12-off-by-one")
        self.make_case("12-control", expect="PASS", findings=[])
        first = self.paths(self.prepare("12-off-by-one")[0])
        second = self.paths(self.prepare("12-control")[0])
        self.assertNotEqual(first[2], second[2])
        self.assertNotEqual(first[0], second[0])
        code, out, err = self.run_tool("--clean")
        self.assertEqual((code, out, err), (0, ["removed 2 prepared cases"], ""))
        self.assertFalse(self.root.exists())
        code, out, err = self.run_tool("--clean")
        self.assertEqual((code, out, err), (0, ["removed 0 prepared cases"], ""))

    def test_clean_touches_nothing_outside_the_record(self):
        self.root.mkdir()
        (self.root / "keep.txt").write_bytes(b"keep\n")
        code, out, _ = self.run_tool("--clean")
        self.assertEqual((code, out), (0, ["removed 0 prepared cases"]))
        self.assertTrue((self.root / "keep.txt").is_file())

    # ---- FR-002: nothing hints at the case -------------------------------

    def test_fr002_reviewer_definitions_never_mention_evals(self):
        definitions = sorted((ROOT / "factory" / "agents").glob("reviewer-*.md"))
        render = factory_hosts.load_adapter(load_config()["host"]).declarations["render"]
        rendered = ROOT / render["host_folder"]
        files = definitions + [rendered / render["agent_path"].format(name=path.stem) for path in definitions]
        self.assertGreaterEqual(len(files), 8)
        for path in files:
            with self.subTest(path=path.name):
                # The browser tool's command form is no mention of evals (ADR 0175).
                text = path.read_text(encoding="utf-8").replace("`eval <expression>`", "")
                self.assertNotIn("eval", text.lower())

    def test_fr002_header_does_not_name_the_case(self):
        self.make_case("12-off-by-one")
        header, _ = self.prepare("12-off-by-one")
        for text in ("off-by-one", "12-off-by-one", "eval"):
            with self.subTest(text=text):
                self.assertNotIn(text, header.lower())
        record = json.loads((self.root / eval_prepare.RECORD_FILE).read_text(encoding="utf-8"))
        self.assertEqual(list(record.values()), ["12-off-by-one"])

    # ---- FR-003: the eval root -------------------------------------------

    def test_fr003_default_root_is_outside_the_repository(self):
        root = eval_prepare.DEFAULT_ROOT
        self.assertFalse(eval_prepare.inside(root, ROOT))
        self.assertNotIn("eval", str(root).lower())

    # ---- FR-004: eval jobs aren't factory jobs ---------------------------

    def test_fr004_no_concurrency_slot(self):
        self.make_case("12-off-by-one")
        self.prepare("12-off-by-one")
        self.assertEqual(factory_jobs.job_records(self.repo / "factory" / "jobs"), [])

    def test_fr004_never_uses_the_ledger(self):
        source = TOOL_FILE.read_text(encoding="utf-8")
        self.assertNotIn("factory_ledger", source)
        imported = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        local = {name for name in imported if name.startswith(("factory_", "eval_"))}
        self.assertLessEqual(local, {"factory_config", "factory_route", "factory_next",
                                     "eval_cases"})

    # ---- --list ----------------------------------------------------------

    def test_list_prints_cases_in_order(self):
        self.make_case("13-b")
        self.make_case("12-a")
        (self.cases / "baseline.md").write_bytes(b"# Baseline\n")
        self.assertEqual(self.run_tool("--list"), (0, ["12-a", "13-b"], ""))
        out, err = io.StringIO(), io.StringIO()
        code = eval_prepare.main(["--list"], root=self.root, cases_root=self.dir / "absent",
                                 repo=self.repo, source=SOURCE, out=out, err=err)
        self.assertEqual((code, out.getvalue(), err.getvalue()), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
