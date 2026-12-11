"""Tests for the reviewer eval case format and its check (spec 023 US1).

The repository check runs the validator on evals/reviewers/ against
this checkout's git repository; a case whose base comes from another
repository is fetched from it the first time, so that check needs the network
once in a fresh clone. The fixture tests write their cases into a
temporary folder and their patches' base commits into a temporary git
repository, both under the system temp folder (FR-003); the repositories are
built once per class and copied into each test's folder
(tests/repo_template.py). Their upstream
repository is a local bare repository that an https:// URL maps to with
url.<path>.insteadOf. No fixture test touches a real job folder, the host's run
records, the forge or the network.
"""

import sys

sys.dont_write_bytecode = True

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "bin"))

import eval_cases
from tests.repo_template import from_template, no_maintenance

CASES_ROOT = ROOT / "evals" / "reviewers"
CONFIG = ROOT / "factory" / "config.json"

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
RISKS = {"low", "medium", "high"}
SURFACES = {"ui", "security"}
REVIEWERS = {"code", "ux", "ui", "security"}


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True,
                          stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout.decode().strip()


class RepositoryCasesTest(unittest.TestCase):
    def test_every_case_is_valid(self):
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        problems = eval_cases.validate(CASES_ROOT, ROOT,
                                       *eval_cases.vocabularies(config))
        self.assertEqual(problems, [], "\n" + "\n".join(problems))


class VocabulariesTest(unittest.TestCase):
    def test_names_come_from_the_routing_tables(self):
        config = {
            "routing": {"low": {"code": "small"}, "urgent": {"code": "large", "perf": "small"}},
            "surface_reviewers": {"data": {"privacy": "medium"}},
        }
        self.assertEqual(eval_cases.vocabularies(config),
                         ({"low", "urgent"}, {"data"}, {"code", "perf", "privacy"}))


class CaseFixture(unittest.TestCase):
    """A cases root and a git repository with one base commit, both temporary."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.root = self.dir / "reviewers"
        self.root.mkdir()
        from_template(self, self.make_repos)

    # ---- fixtures --------------------------------------------------------

    def make_repos(self):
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

    def record(self, **fields):
        record = {
            "source_job": "012-off-by-one",
            "base": self.base,
            "risk": "medium",
            "surfaces": [],
            "reviewers": ["code"],
            "expect": "CHANGES",
            "findings": [{"file": "app.py", "keywords": ["off-by-one", "slice"]}],
        }
        record.update(fields)
        return record

    def make_case(self, name, record=None, case_text=None, patch=PATCH, spec="# Spec\n",
                  drop=()):
        folder = self.root / name
        folder.mkdir()
        if case_text is None:
            record = self.record() if record is None else record
            for key in drop:
                record.pop(key)
            case_text = json.dumps(record, indent=2) + "\n"
        files = {eval_cases.CASE_FILE: case_text, eval_cases.PATCH_FILE: patch,
                 eval_cases.SPEC_FILE: spec}
        for file_name, text in files.items():
            if text is not None:
                (folder / file_name).write_bytes(text.encode("utf-8"))
        return folder

    def validate(self):
        return eval_cases.validate(self.root, self.repo, RISKS, SURFACES, REVIEWERS)

    def assertOneProblem(self, case, fragment):
        problems = self.validate()
        self.assertEqual(len(problems), 1, problems)
        problem = problems[0]
        self.assertTrue(problem.startswith(f"{case}: "), problem)
        self.assertIn(fragment, problem)
        self.assertNotIn("\n", problem)
        self.assertNotIn("Traceback", problem)


class ValidatorTest(CaseFixture):
    # ---- valid cases -----------------------------------------------------

    def test_real_miss_changes_case_is_valid(self):
        self.make_case("12-missed-slice")
        self.assertEqual(self.validate(), [])

    def test_pass_case_is_valid(self):
        self.make_case("12-clean", self.record(expect="PASS", findings=[]))
        self.make_case("13-clean", self.record(expect="PASS"), drop=("findings",))
        self.assertEqual(self.validate(), [])

    def test_known_surfaces_and_reviewers_are_valid(self):
        self.make_case("12-ui", self.record(risk="high", surfaces=["ui", "security"],
                                            reviewers=["code", "ux", "ui", "security"]))
        self.assertEqual(self.validate(), [])

    def test_control_case_expecting_pass_is_valid(self):
        self.make_case("12-control", self.record(expect="PASS", findings=[]))
        self.assertEqual(self.validate(), [])

    # ---- the cases root (FR-003) -----------------------------------------

    def test_missing_root_has_no_cases(self):
        root = self.dir / "absent"
        self.assertEqual(eval_cases.validate(root, self.repo, RISKS, SURFACES, REVIEWERS), [])

    def test_empty_root_has_no_cases(self):
        self.assertEqual(self.validate(), [])

    def test_plain_files_in_the_root_are_not_cases(self):
        (self.root / "baseline.md").write_bytes(b"# Baseline\n")
        (self.root / "case.json").write_bytes(b"not json")
        self.assertEqual(self.validate(), [])

    def test_every_case_is_checked(self):
        self.make_case("12-good")
        self.make_case("13-bad", self.record(expect="MAYBE"))
        self.make_case("14-bad", self.record(risk="extreme"))
        problems = self.validate()
        self.assertEqual([p.split(":")[0] for p in problems], ["13-bad", "14-bad"])

    # ---- case.json shape -------------------------------------------------

    def test_missing_field(self):
        self.make_case("12-no-risk", drop=("risk",))
        self.assertOneProblem("12-no-risk", "case.json: missing risk")

    def test_unknown_field(self):
        self.make_case("12-extra", self.record(severity="high"))
        self.assertOneProblem("12-extra", 'case.json: unknown key "severity"')

    def test_wrong_field_type(self):
        self.make_case("12-bool-job", self.record(source_job=True))
        self.assertOneProblem("12-bool-job", "source_job must be a non-empty string, "
                                             "found boolean")

    def test_number_where_list_expected(self):
        self.make_case("12-num", self.record(surfaces=3))
        self.assertOneProblem("12-num", "surfaces must be an array, found number")

    def test_invalid_json(self):
        self.make_case("12-broken", case_text='{"source_job": ')
        self.assertOneProblem("12-broken", "case.json is not valid JSON")

    def test_not_an_object(self):
        self.make_case("12-list", case_text="[]\n")
        self.assertOneProblem("12-list", "case.json: must be a JSON object, found array")

    def test_missing_case_json(self):
        folder = self.make_case("12-no-case")
        (folder / eval_cases.CASE_FILE).unlink()
        self.assertOneProblem("12-no-case", "case.json is missing")

    def test_bad_base_shape(self):
        self.make_case("12-branch", self.record(base="main"))
        self.assertOneProblem("12-branch", 'base must be 7 to 40 hexadecimal characters, '
                                           'found "main"')

    def test_unknown_risk(self):
        self.make_case("12-risk", self.record(risk="extreme"))
        self.assertOneProblem("12-risk", 'unknown risk "extreme"; known: high, low, medium')

    def test_unknown_surface(self):
        self.make_case("12-surface", self.record(surfaces=["perf"]))
        self.assertOneProblem("12-surface", 'unknown surface "perf"')

    def test_unknown_reviewer(self):
        self.make_case("12-reviewer", self.record(reviewers=["perf"]))
        self.assertOneProblem("12-reviewer", 'unknown reviewer "perf"')

    def test_duplicate_reviewer(self):
        self.make_case("12-twice", self.record(reviewers=["code", "code"]))
        self.assertOneProblem("12-twice", 'reviewers lists "code" more than once')

    def test_empty_reviewers(self):
        self.make_case("12-nobody", self.record(reviewers=[]))
        self.assertOneProblem("12-nobody", "reviewers must not be empty")

    def test_bad_expect(self):
        self.make_case("12-off-by-one", self.record(expect="MAYBE"))
        self.assertOneProblem("12-off-by-one",
                              'case.json: expect must be PASS or CHANGES, found "MAYBE"')

    def test_changes_without_findings(self):
        self.make_case("12-empty", self.record(findings=[]))
        self.make_case("13-absent", drop=("findings",))
        problems = self.validate()
        self.assertEqual(len(problems), 2, problems)
        for case, problem in zip(("12-empty", "13-absent"), problems):
            self.assertTrue(problem.startswith(f"{case}: "), problem)
            self.assertIn("findings must be a non-empty array when expect is CHANGES", problem)

    def test_pass_with_findings(self):
        self.make_case("12-pass", self.record(expect="PASS"))
        self.assertOneProblem("12-pass", "findings must be absent or empty when expect is PASS")

    def test_finding_without_keywords(self):
        self.make_case("12-vague", self.record(findings=[{"file": "app.py", "keywords": []}]))
        self.assertOneProblem("12-vague", "findings[0].keywords must not be empty")

    def test_finding_missing_keywords(self):
        self.make_case("12-vague", self.record(findings=[{"file": "app.py"}]))
        self.assertOneProblem("12-vague", "findings[0] is missing keywords")

    def test_finding_with_empty_keyword(self):
        self.make_case("12-blank", self.record(findings=[{"file": "app.py", "keywords": [""]}]))
        self.assertOneProblem("12-blank", "findings[0].keywords[0] must be a non-empty string")

    def test_finding_unknown_key(self):
        finding = {"file": "app.py", "keywords": ["slice"], "line": 2}
        self.make_case("12-line", self.record(findings=[finding]))
        self.assertOneProblem("12-line", 'findings[0] has unknown key "line"')

    def test_control_case_expecting_changes(self):
        self.make_case("12-control")
        self.assertOneProblem("12-control", 'a -control case must expect PASS, found "CHANGES"')

    # ---- case files ------------------------------------------------------

    def test_missing_patch(self):
        self.make_case("12-no-patch", patch=None)
        self.assertOneProblem("12-no-patch", "patch.diff is missing")

    def test_empty_patch(self):
        self.make_case("12-empty-patch", patch="")
        self.assertOneProblem("12-empty-patch", "patch.diff is empty")

    def test_missing_spec(self):
        self.make_case("12-no-spec", spec=None)
        self.assertOneProblem("12-no-spec", "spec.md is missing")

    def test_empty_spec(self):
        self.make_case("12-empty-spec", spec="")
        self.assertOneProblem("12-empty-spec", "spec.md is empty")

    # ---- the patch at its base -------------------------------------------

    def test_unknown_base(self):
        self.make_case("12-gone", self.record(base="0" * 40))
        self.assertOneProblem("12-gone", f'base "{"0" * 40}" is not a commit in the repository')

    def test_patch_that_does_not_apply(self):
        self.make_case("12-stale", patch=STALE_PATCH)
        self.assertOneProblem("12-stale", f"patch.diff does not apply at base {self.base}")

    def test_patch_applies_at_its_base_not_at_head(self):
        (self.repo / "app.py").write_bytes(BASE_FILE.replace(b"items", b"values"))
        git(self.repo, "commit", "-q", "-am", "Rename")
        self.make_case("12-old-base")
        self.assertEqual(self.validate(), [])

    def test_check_changes_nothing(self):
        (self.repo / "notes.txt").write_bytes(b"untracked\n")
        (self.repo / "app.py").write_bytes(BASE_FILE + b"# edited\n")
        self.make_case("12-good")
        self.make_case("13-stale", patch=STALE_PATCH)
        index = self.repo / ".git" / "index"

        def snapshot():
            # --no-optional-locks: status must not refresh the index it compares.
            status = git(self.repo, "--no-optional-locks", "status", "--porcelain")
            return index.read_bytes(), git(self.repo, "rev-parse", "HEAD"), status

        before = snapshot()
        problems = self.validate()
        after = snapshot()
        self.assertEqual(len(problems), 1, problems)
        self.assertEqual(before, after)
        self.assertEqual(before[2].splitlines(), ["M app.py", "?? notes.txt"])
        self.assertEqual((self.repo / "app.py").read_bytes(), BASE_FILE + b"# edited\n")


class RepoFetchTest(CaseFixture):
    """A case's repo: the base is fetched from a local bare repository.

    The case names an https:// URL, and the temporary repository's config maps
    it to the bare repository with url.<path>.insteadOf, so nothing touches the
    network.
    """

    URL = "https://example.invalid/upstream"

    def make_repos(self):
        super().make_repos()
        source = self.dir / "source"
        git(self.dir, "init", "-q", "-b", "main", str(source))
        for key, value in (("user.name", "Upstream"), ("user.email", "up@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(source, "config", key, value)
        no_maintenance(source)
        (source / "app.py").write_bytes(BASE_FILE)
        git(source, "add", "app.py")
        git(source, "commit", "-q", "-m", "Upstream base")
        git(source, "tag", "v1")
        self.upstream_base = git(source, "rev-parse", "HEAD")
        upstream = self.dir / "upstream.git"
        git(self.dir, "clone", "-q", "--bare", str(source), str(upstream))
        self.map_url(upstream, self.URL)

    def map_url(self, path, url):
        git(self.repo, "config", f"url.{path.as_posix()}.insteadOf", url)

    def refs(self):
        return set(git(self.repo, "for-each-ref", "--format=%(refname)").split())

    def fetched(self):
        return {ref for ref in self.refs() if ref.startswith(eval_cases.FETCH_REF)}

    def is_commit(self, sha):
        return eval_cases.is_commit(self.repo, sha)

    def reset_root(self):
        shutil.rmtree(self.root)
        self.root.mkdir()

    def test_base_only_upstream_is_fetched(self):
        self.assertFalse(self.is_commit(self.upstream_base))
        self.make_case("12-upstream", self.record(base=self.upstream_base, repo=self.URL))
        self.assertEqual(self.validate(), [])
        ref = eval_cases.FETCH_REF + self.upstream_base
        self.assertEqual(self.fetched(), {ref})
        self.assertEqual(git(self.repo, "rev-parse", ref), self.upstream_base)

    def test_fetch_adds_no_branch_tag_or_remote_ref(self):
        before = self.refs()
        self.make_case("12-upstream", self.record(base=self.upstream_base, repo=self.URL))
        self.assertEqual(self.validate(), [])
        self.assertEqual(self.refs() - before, {eval_cases.FETCH_REF + self.upstream_base})
        self.assertEqual(git(self.repo, "tag"), "")
        self.assertEqual(git(self.repo, "branch", "-a", "--format=%(refname)"),
                         "refs/heads/main")

    def test_present_base_is_not_fetched(self):
        missing = "https://example.invalid/missing"
        self.map_url(self.dir / "absent.git", missing)
        self.make_case("12-local", self.record(repo=missing))
        self.assertEqual(self.validate(), [])
        self.assertEqual(self.fetched(), set())

    def test_base_absent_upstream_is_not_found(self):
        absent = "1" * 40
        self.make_case("12-gone", self.record(base=absent, repo=self.URL))
        self.assertOneProblem("12-gone", f"base {absent} not found in {self.URL}")
        self.assertEqual(self.validate(), [f"12-gone: base {absent} not found in {self.URL}"])
        self.assertEqual(self.fetched(), set())

    def test_unreachable_repo_is_not_found(self):
        unreachable = "https://example.invalid/unreachable"
        self.map_url(self.dir / "absent.git", unreachable)
        self.make_case("12-away", self.record(base=self.upstream_base, repo=unreachable))
        self.assertOneProblem("12-away", f"base {self.upstream_base} not found in {unreachable}")
        self.assertEqual(self.validate(),
                         [f"12-away: base {self.upstream_base} not found in {unreachable}"])
        self.assertEqual(self.fetched(), set())

    def test_patch_is_checked_after_the_fetch(self):
        self.make_case("12-stale", self.record(base=self.upstream_base, repo=self.URL),
                       patch=STALE_PATCH)
        self.assertOneProblem("12-stale",
                              f"patch.diff does not apply at base {self.upstream_base}")

    def test_non_https_repo_is_refused_and_not_fetched(self):
        local = (self.dir / "upstream.git").as_uri()
        for url in ("file:///tmp/x", "git@host:x", "http://example.invalid/upstream", local):
            with self.subTest(url=url):
                self.reset_root()
                self.make_case("12-scheme", self.record(base=self.upstream_base, repo=url))
                self.assertEqual(self.validate(), [
                    f"12-scheme: case.json: repo must be an https:// URL, found {json.dumps(url)}"])
                self.assertEqual(self.fetched(), set())
                self.assertFalse(self.is_commit(self.upstream_base))

    def test_non_string_or_empty_repo(self):
        for value, shown in ((3, "3"), (None, "null"), ("", '""'),
                             (["https://x"], '["https://x"]')):
            with self.subTest(value=value):
                self.reset_root()
                self.make_case("12-repo", self.record(base=self.upstream_base, repo=value))
                self.assertOneProblem("12-repo",
                                      f"case.json: repo must be an https:// URL, found {shown}")
                self.assertEqual(self.fetched(), set())

    def test_short_base_with_repo(self):
        short = self.upstream_base[:12]
        self.make_case("12-short", self.record(base=short, repo=self.URL))
        self.assertOneProblem("12-short", "case.json: base must be 40 hexadecimal characters "
                                          f'when repo is set, found "{short}"')
        self.assertEqual(self.fetched(), set())


if __name__ == "__main__":
    unittest.main()
