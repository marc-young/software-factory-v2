"""Tests for filing or applying a diagnosis's fix (spec 019, User Story 3).

Every test builds its project root, configuration, adapter folder and
diagnoses in a temporary directory. Forge calls go through the real forge
client with a fake command runner, so the recorded arguments and stdin are
the ones the forge's command-line client would get; apply runs in temporary
git repositories, built once per class and copied into each test's folder
(tests/repo_template.py). Nothing touches the product's jobs folder, the host's run
records or the real forge.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import os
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
import factory_ledger
from tests.repo_template import from_template, no_maintenance

HOST = "fake-host"
CONFIG = {
    "host": HOST,
    "models": {"small": "model-small-1", "medium": "model-medium-1", "large": "model-large-1"},
    "protected_paths": [],
}
NAME = "2026-12-04-builder-tool-errors"
WHO, KIND = "builder/large", "tool-errors"
LABEL = "factory:proposed"
REPO = "repos/{owner}/{repo}"
LISTING = f"{REPO}/issues?state=open&labels=factory%3Aproposed&per_page=100"
LABELS = f"{REPO}/labels?per_page=100"
URL = "https://forge.example/owner/repo/issues/100"
PREDICTION = f"`{WHO} {KIND}`: 3/3 (1.0) now, target 0.1, over 10 runs."
BAD_RATES = ("75 percent", "abc", "150%")


def rated(rate, target):
    """A Prediction line for the PATTERN with the given current rate and target."""
    return f"`{WHO} {KIND}`: 3/4 ({rate}) now, target {target}, over 4 runs."


def bad_predictions():
    """Prediction lines whose current rate or target is not a rate, by case name."""
    cases = {}
    for bad in BAD_RATES:
        cases[f"rate {bad}"] = rated(bad, "0.25")
        cases[f"target {bad}"] = rated("0.75", bad)
    return cases


GOOD_PREDICTIONS = {"percent": rated("75%", "25%"), "decimal": rated("0.75", "0.25")}
TITLE = "Make the builder's checks path absolute"
ISSUE_BODY = ("The builder runs the checks from a relative path.\n\n"
              "## What to change\n\nResolve the path from the main checkout.")
HEADER = {"PATTERN": f"{WHO} {KIND}", "JOBS": "001,002,003", "FIX": "yes",
          "SCOPE": "factory"}
COMMON = {
    "Summary": "- The builder hits tool errors in three jobs.",
    "Evidence": "- factory/jobs/001-job/agent-runs.json: `\"tool_errors\": 1`",
    "Root cause": "SUMMARY-FREE root cause text: the checks path is relative.",
    "Category": "Environment.",
    "Fix": "Resolve the checks path in the tool (tool level).",
    "Prediction": PREDICTION,
}
RULE = f"<!-- factory-rule: {NAME} -->"
CONFIG_BLOCK = '```factory/config.local.json\n{"gate": {"y": 3}, "s": 2}\n```'
RULE_BLOCK = f"```factory/local/builder.md\n{RULE}\nRun the checks before you finish.\n```"
LOCAL_CHANGE = f"Two changes.\n\n{CONFIG_BLOCK}\n\n{RULE_BLOCK}\n"
SECTION_ORDER = ("Summary", "Evidence", "Root cause", "Category", "Fix", "Prediction")


def compose(header=None, sections=None, order=None, last="Issue"):
    """A diagnosis's text; a None value drops that header line or section."""
    head = dict(HEADER, **(header or {}))
    body = dict(COMMON)
    body["Issue" if last == "Issue" else "Local change"] = (
        f"### {TITLE}\n{ISSUE_BODY}" if last == "Issue" else LOCAL_CHANGE)
    body.update(sections or {})
    lines = [f"{key}: {value}" for key, value in head.items() if value is not None]
    lines.append("")
    for name in order or SECTION_ORDER + (last,):
        if body.get(name) is not None:
            lines += [f"## {name}", body[name], ""]
    return "\n".join(lines)


def project(sections=None, header=None):
    return compose(dict({"SCOPE": "project"}, **(header or {})), sections,
                   last="Local change")


def issue_item(number, body, pull_request=False):
    item = {"number": number, "title": f"Proposal {number}", "state": "open",
            "labels": [{"name": LABEL}], "body": body}
    if pull_request:
        item["pull_request"] = {"url": "x"}
    return item


def proposal(number, who=WHO, kind=KIND):
    return issue_item(number, f"Fix it.\n\n{factory_health.marker(who, kind)}\n")


class FakeRunner:
    """The forge command-line client: records (args, cwd, stdin) and answers by endpoint."""

    def __init__(self, pages=None, labels=("bug",), fail=False):
        self.pages = [[]] if pages is None else pages
        self.labels = list(labels)
        self.fail = fail
        self.calls = []

    def __call__(self, args, cwd, stdin=None):
        if self.fail:
            raise AssertionError(f"the forge was called: {args}")
        self.calls.append((list(args), cwd, stdin))
        if args[1:3] == ["api", LISTING]:
            return 0, "\n".join(json.dumps(page) for page in self.pages) + "\n", ""
        if args[1:3] == ["api", LABELS]:
            return 0, json.dumps([{"name": name} for name in self.labels]), ""
        if args[1:3] == ["api", f"{REPO}/labels"]:
            return 0, "{}", ""
        if args[1:3] == ["issue", "create"]:
            return 0, f"{URL}\n", ""
        raise AssertionError(f"unexpected forge call {args}")

    def writes(self):
        return [call for call in self.calls
                if "POST" in call[0] or call[0][1:3] == ["issue", "create"]]

    def creates(self):
        return [call for call in self.calls if call[0][1:3] == ["issue", "create"]]


def put(path, text):
    """Write text with LF line endings."""
    path.write_bytes(text.encode("utf-8"))


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout.decode("utf-8", "replace").strip()


class DiagnosisTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.root = self.dir / "project"
        (self.root / "factory").mkdir(parents=True)
        self.hosts = self.dir / "hosts"
        (self.hosts / HOST).mkdir(parents=True)
        (self.hosts / HOST / "adapter.json").write_text(
            json.dumps({"name": HOST, "usage_categories": ["input"]}), encoding="utf-8")
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        self.runner = FakeRunner()

    def set_local(self, local):
        self.local.write_text(json.dumps(local), encoding="utf-8")

    def write(self, text, name=NAME, folder=None):
        folder = self.root / "factory" / "health" / "diagnoses" if folder is None else folder
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.md"
        path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
        return path.as_posix()

    def install(self):
        (self.root / "factory" / "UPSTREAM").write_text("abc1234\n", encoding="utf-8",
                                                        newline="\n")

    def run_tool(self, *argv, stdin="", root=None, runner=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_diagnosis.main(
            list(argv), root=self.root if root is None else root, shipped_path=self.shipped,
            local_path=self.local, hosts_dir=self.hosts,
            forge=factory_forge.Forge(self.runner if runner is None else runner),
            stdin=io.StringIO(stdin), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv, **kwargs):
        code, out, err = self.run_tool(*argv, **kwargs)
        self.assertEqual((code, err), (0, ""))
        return out

    def refused(self, *argv, code=1, **kwargs):
        got, out, err = self.run_tool(*argv, **kwargs)
        self.assertEqual(got, code, err)
        self.assertNotIn("Traceback", err)
        lines = err.splitlines()
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("factory_diagnosis: "), err)
        return lines[0]


# ---- US3.1 and US3.2: propose ------------------------------------------------------

class ProposeTest(DiagnosisTestCase):
    def test_us3_1_files_the_issue_labeled_only_proposed(self):
        path = self.write(compose())
        self.assertEqual(self.ok("propose", path), f"filed {URL}\n")
        creates = self.runner.creates()
        self.assertEqual(len(creates), 1)
        args, cwd, stdin = creates[0]
        self.assertEqual(args, ["gh", "issue", "create", f"--title={TITLE}", f"--label={LABEL}",
                                "--body-file", "-"])
        self.assertEqual(cwd, str(self.root))
        self.assertEqual([a for a in args if a.startswith("--label")], [f"--label={LABEL}"])
        self.assertEqual(stdin.splitlines()[-1], factory_health.marker(WHO, KIND))
        self.assertTrue(stdin.startswith("The builder runs the checks"))
        self.assertIn("## What to change", stdin)
        for call_args, _, _ in self.runner.calls:
            for arg in call_args:
                self.assertNotIn("relative path", arg)
                self.assertNotIn("What to change", arg)

    def test_us3_1_label_is_created_only_when_missing(self):
        path = self.write(compose())
        self.ok("propose", path)
        posts = [c[0] for c in self.runner.calls if c[0][1:3] == ["api", f"{REPO}/labels"]]
        self.assertEqual(posts, [["gh", "api", f"{REPO}/labels", "--method", "POST",
                                  "-f", f"name={LABEL}"]])
        self.runner = FakeRunner(labels=("bug", LABEL))
        self.ok("propose", path)
        self.assertEqual([c for c in self.runner.calls if c[0][2] == f"{REPO}/labels"], [])
        self.assertEqual(len(self.runner.creates()), 1)

    def test_us3_1_filed_body_quoted_in_a_snapshot_is_a_fix(self):
        path = self.write(compose())
        self.ok("propose", path)
        body = self.runner.creates()[0][2]
        issue = {"number": 9, "title": TITLE, "author": "a", "url": URL, "body": body}
        text = factory_ledger.snapshot(issue, [], "operator")
        fix = factory_health.Fix("009-fix", None, "t", factory_health.body_lines(text))
        self.assertIs(factory_health.fix_for([fix], WHO, KIND), fix)

    def test_us3_2_install_note_and_upstream_command(self):
        self.install()
        path = self.write(compose())
        self.assertEqual(
            self.ok("propose", path),
            f"filed {URL} (upstream: python3 -B factory/bin/factory_diagnosis.py "
            f"propose-upstream {path})\n")
        body = self.runner.creates()[0][2]
        self.assertTrue(body.startswith(factory_diagnosis.INSTALL_NOTE + "\n\n"))
        self.assertIn("belongs upstream", body.splitlines()[0])
        self.assertIn("Don't build it in this project", body.splitlines()[0])
        self.assertEqual(body.splitlines()[-1], factory_health.marker(WHO, KIND))

    def test_a_loop_pattern_passes_the_kind_check(self):
        path = self.write(compose({"PATTERN": f"{WHO} loop"}, {
            "Prediction": f"`{WHO} loop`: 3/3 (1.0) now, target 0.1, over 10 runs."}))
        self.assertEqual(self.ok("propose", path), f"filed {URL}\n")
        self.assertEqual(self.runner.creates()[0][2].splitlines()[-1],
                         factory_health.marker(WHO, "loop"))

    def test_us3_2_no_note_or_suffix_outside_an_install(self):
        path = self.write(compose())
        self.assertNotIn("upstream", self.ok("propose", path))
        self.assertNotIn(factory_diagnosis.INSTALL_NOTE, self.runner.creates()[0][2])

    def test_scope_missing_means_factory(self):
        path = self.write(compose({"SCOPE": None}))
        self.assertEqual(self.ok("propose", path), f"filed {URL}\n")

    def test_bom_and_crlf_are_accepted(self):
        path = self.write(b"\xef\xbb\xbf" + compose().replace("\n", "\r\n").encode("utf-8"))
        self.ok("propose", path)
        self.assertNotIn("\r", self.runner.creates()[0][2])

    # ---- US3.3 ---------------------------------------------------------

    def incomplete_cases(self):
        cases = {}
        for name in ("PATTERN", "JOBS", "FIX"):
            cases[f"missing header {name}"] = compose({name: None})
        for name in SECTION_ORDER + ("Issue",):
            cases[f"missing section {name}"] = compose(sections={name: None})
            cases[f"empty section {name}"] = compose(sections={name: "   "})
        cases["out of order"] = compose(order=("Evidence", "Summary") + SECTION_ORDER[2:]
                                        + ("Issue",))
        cases["unknown header"] = compose({"OWNER": "someone"})
        cases["duplicate header"] = compose().replace("FIX: yes\n", "FIX: yes\nFIX: yes\n")
        cases["no blank line after the header"] = "PATTERN: builder/large tool-errors\n"
        cases["bad pattern kind"] = compose({"PATTERN": "builder/large oops"})
        cases["bad pattern who"] = compose({"PATTERN": "builder tool-errors"})
        cases["bad FIX"] = compose({"FIX": "maybe"})
        cases["bad SCOPE"] = compose({"SCOPE": "everywhere"})
        cases["empty JOBS"] = compose({"JOBS": "001,,003"})
        cases["bad category"] = compose(sections={"Category": "Bad luck."})
        cases["bad prediction"] = compose(sections={"Prediction": "It gets better."})
        cases["mismatched prediction"] = compose(sections={
            "Prediction": f"`{WHO} denials`: 3/3 (1.0) now, target 0.1, over 10 runs"})
        cases["prediction over 0 runs"] = compose(sections={
            "Prediction": f"`{WHO} {KIND}`: 3/3 (1.0) now, target 0.1, over 0 runs"})
        cases["missing title"] = compose(sections={"Issue": f"{TITLE}\n{ISSUE_BODY}"})
        cases["empty title"] = compose(sections={"Issue": f"### \n{ISSUE_BODY}"})
        cases["empty body"] = compose(sections={"Issue": f"### {TITLE}\n\n  \n"})
        cases["wrong last section"] = compose(last="Local change")
        return cases

    def test_us3_3_propose_refuses_without_writing(self):
        cases = self.incomplete_cases()
        cases["FIX none"] = compose({"FIX": "none"}, {"Fix": "None.", "Prediction": "None.",
                                                      "Issue": "None."})
        cases["SCOPE project"] = project()
        cases["update title"] = compose(sections={
            "Issue": f"###  update the FACTORY from software-factory \n{ISSUE_BODY}"})
        for case, text in cases.items():
            with self.subTest(case=case):
                self.runner = FakeRunner()
                path = self.write(text)
                line = self.refused("propose", path)
                self.assertIn(path, line)
                self.assertEqual(self.runner.writes(), [])

    def test_us3_3_refusals_name_the_first_problem(self):
        cases = {
            "missing section ## Fix": compose(sections={"Fix": None}),
            "empty section ## Evidence": compose(sections={"Evidence": ""}),
            "missing header line JOBS": compose({"JOBS": None}),
            "section ## Evidence is out of order": compose(
                order=("Evidence", "Summary") + SECTION_ORDER[2:] + ("Issue",)),
            "unknown header line": compose({"OWNER": "x"}),
        }
        for expected, text in cases.items():
            with self.subTest(expected=expected):
                path = self.write(text)
                self.assertIn(f"{path}: {expected}", self.refused("propose", path))

    def test_fr002_propose_refuses_a_rate_in_neither_form(self):
        for case, line in bad_predictions().items():
            with self.subTest(case=case):
                self.runner = FakeRunner()
                path = self.write(compose(sections={"Prediction": line}))
                refusal = self.refused("propose", path)
                self.assertIn(f"{path}: ## Prediction", refusal)
                self.assertEqual(self.runner.writes(), [])
        path = self.write(compose(sections={"Prediction": rated("150%", "0.25")}))
        self.assertIn("## Prediction rate '150%' must be a decimal from 0 to 1 or a percent "
                      "from 0% to 100%", self.refused("propose", path))

    def test_fr002_propose_accepts_percent_and_decimal_rates(self):
        for case, line in GOOD_PREDICTIONS.items():
            with self.subTest(case=case):
                self.runner = FakeRunner()
                path = self.write(compose(sections={"Prediction": line}))
                self.assertEqual(self.ok("propose", path), f"filed {URL}\n")
                self.assertEqual(len(self.runner.creates()), 1)

    def test_us3_3_slots_full_refuses(self):
        path = self.write(compose())
        for local, open_count in ((None, 2), ({"health": {"max_open_proposals": 3}}, 3)):
            with self.subTest(open_count=open_count):
                if local is not None:
                    self.set_local(local)
                self.runner = FakeRunner(
                    pages=[[proposal(n, kind="denials") for n in range(1, open_count + 1)]])
                line = self.refused("propose", path)
                self.assertIn(f"{open_count} proposals are open", line)
                self.assertEqual(self.runner.writes(), [])

    def test_a_free_slot_files(self):
        self.set_local({"health": {"max_open_proposals": 3}})
        self.runner = FakeRunner(pages=[[proposal(1), proposal(2)]])
        self.ok("propose", self.write(compose()))
        self.assertEqual(len(self.runner.creates()), 1)

    def test_issue_body_keeps_its_own_headings(self):
        self.ok("propose", self.write(compose()))
        body = self.runner.creates()[0][2]
        self.assertEqual(body, f"{ISSUE_BODY}\n\n{factory_health.marker(WHO, KIND)}\n")

    def test_forge_failure_is_one_line(self):
        def failing(args, cwd, stdin=None):
            return 1, "", "HTTP 500:\nboom\n"
        self.refused("propose", self.write(compose()), runner=failing)


# ---- US3.4: proposals --------------------------------------------------------------

class ProposalsTest(DiagnosisTestCase):
    def snapshot(self):
        return {p.relative_to(self.dir).as_posix(): p.read_bytes() if p.is_file() else None
                for p in self.dir.rglob("*")}

    def test_us3_4_lists_proposals_then_slots_and_writes_nothing(self):
        self.runner = FakeRunner(pages=[
            [proposal(12, "reviewer-code/medium", "denials"), issue_item(5, "No marker here."),
             issue_item(7, "PR", pull_request=True)],
            [proposal(3)],
        ])
        self.set_local({"health": {"max_open_proposals": 4}})
        before = self.snapshot()
        self.assertEqual(self.ok("proposals").splitlines(), [
            f"PROPOSAL  #3  {WHO}  {KIND}",
            "PROPOSAL  #5  ?  ?",
            "PROPOSAL  #12  reviewer-code/medium  denials",
            "SLOTS  1/4",
        ])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.runner.writes(), [])
        self.assertEqual([c[0] for c in self.runner.calls], [["gh", "api", LISTING, "--paginate"]])

    def test_us3_4_two_open_with_the_default_is_zero_free(self):
        self.runner = FakeRunner(pages=[[proposal(1), proposal(2)]])
        self.assertEqual(self.ok("proposals").splitlines()[-1], "SLOTS  0/2")
        self.runner = FakeRunner(pages=[[proposal(n) for n in range(1, 5)]])
        self.assertEqual(self.ok("proposals").splitlines()[-1], "SLOTS  0/2")
        self.runner = FakeRunner()
        self.assertEqual(self.ok("proposals"), "SLOTS  2/2\n")

    def test_config_bad_max_open_proposals_fails(self):
        path = self.write(compose())
        for value in (0, -1, "2", True):
            for argv in (("proposals",), ("propose", path)):
                with self.subTest(value=value, argv=argv):
                    self.set_local({"health": {"max_open_proposals": value}})
                    self.runner = FakeRunner()
                    self.assertIn("max_open_proposals", self.refused(*argv))
                    self.assertEqual(self.runner.writes(), [])


# ---- US3.5: propose-upstream -------------------------------------------------------

class ProposeUpstreamTest(DiagnosisTestCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.set_local({"upstream_url": "https://github.com/up-owner/the-factory.git"})
        self.path = self.write(compose())

    def test_us3_5_shows_repo_title_and_three_sections_only(self):
        code, out, err = self.run_tool("propose-upstream", self.path, stdin="n\n")
        self.assertEqual(code, 1)
        for text in ("up-owner/the-factory", TITLE, "## Root cause", COMMON["Root cause"],
                     "## Fix", COMMON["Fix"], "## Prediction", PREDICTION):
            self.assertIn(text, out)
        for text in ("## Summary", COMMON["Summary"], "## Evidence", "agent-runs.json",
                     "## Category"):
            self.assertNotIn(text, out)
        self.assertEqual(self.runner.writes(), [])

    def test_us3_5_yes_files_upstream_with_no_label(self):
        for answer in ("y\n", "YES\n", " Yes \n"):
            with self.subTest(answer=answer):
                self.runner = FakeRunner()
                out = self.ok("propose-upstream", self.path, stdin=answer)
                self.assertTrue(out.endswith(f"filed {URL}\n"))
                self.assertEqual(len(self.runner.calls), 1)
                args, _, stdin = self.runner.calls[0]
                self.assertEqual(args, ["gh", "issue", "create", "--repo=up-owner/the-factory",
                                        f"--title={TITLE}", "--body-file", "-"])
                self.assertFalse(any("label" in arg for arg in args))
                self.assertEqual(stdin, (f"## Root cause\n{COMMON['Root cause']}\n\n"
                                         f"## Fix\n{COMMON['Fix']}\n\n"
                                         f"## Prediction\n{PREDICTION}\n"))
                self.assertNotIn("factory-pattern", stdin)

    def test_us3_5_no_or_end_of_input_files_nothing(self):
        for answer in ("n\n", "", "yes please\n", "\n"):
            with self.subTest(answer=answer):
                self.runner = FakeRunner()
                line = self.refused("propose-upstream", self.path, stdin=answer)
                self.assertIn("nothing filed", line)
                self.assertEqual(self.runner.calls, [])

    def test_us3_5_yes_flag_is_a_usage_error(self):
        self.refused("propose-upstream", self.path, "--yes", code=2, stdin="y\n")
        self.assertEqual(self.runner.calls, [])

    def test_us3_5_refusals(self):
        cases = [
            ("project scope", project(), None),
            ("FIX none", compose({"FIX": "none"}, {"Fix": "None.", "Prediction": "None.",
                                                   "Issue": "None."}), None),
        ]
        for url in ("", "file:///x", "https://github.com/a", "https://user@github.com/a/b",
                    "https://example.com/a/b", "https://github.com/a/b?x=1",
                    "https://github.com/a/b#f", 5):
            cases.append((f"upstream {url!r}", compose(), {"upstream_url": url}))
        for case, text, local in cases:
            with self.subTest(case=case):
                self.set_local(local or {"upstream_url": "https://github.com/a/b"})
                self.runner = FakeRunner()
                self.refused("propose-upstream", self.write(text), stdin="y\n")
                self.assertEqual(self.runner.calls, [])

    def test_us3_5_refuses_outside_an_install(self):
        (self.root / "factory" / "UPSTREAM").unlink()
        self.assertIn("not an install", self.refused("propose-upstream", self.path, stdin="y\n"))
        self.assertEqual(self.runner.calls, [])

    def test_forge_repository_urls(self):
        for url, repo in (("https://github.com/a/b", "a/b"), ("https://github.com/a/b/", "a/b"),
                          ("https://github.com/a-1/b.c_d.git", "a-1/b.c_d")):
            with self.subTest(url=url):
                self.assertEqual(factory_diagnosis.forge_repo({"upstream_url": url}), repo)


# ---- US3.6 and US3.8: apply and mode -----------------------------------------------

class ApplyTest(DiagnosisTestCase):
    def setUp(self):
        super().setUp()
        from_template(self, self.make_repos)
        self.count = 0

    def make_repos(self):
        """The project repository with the local config and a local rule committed."""
        self.root = self.dir / "project"
        git(self.dir, "init", "-q", "-b", "main", str(self.root))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(self.root, "config", key, value)
        no_maintenance(self.root)
        (self.root / "factory" / "local").mkdir(parents=True)
        self.config_path = self.root / "factory" / "config.local.json"
        put(self.config_path, json.dumps({"gate": {"x": 1, "y": 2}, "s": 1}))
        put(self.root / "factory" / "local" / "builder.md", "Existing rule.\n")
        put(self.root / "README.md", "readme\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "start")

    def folder(self):
        """A new folder outside the repository, so each diagnosis keeps the name NAME."""
        self.count += 1
        return self.dir / "diagnoses" / str(self.count)

    def diagnosis(self, local_change=LOCAL_CHANGE, header=None):
        return self.write(project({"Local change": local_change}, header), folder=self.folder())

    def state(self):
        files = {p.relative_to(self.root).as_posix(): p.read_bytes()
                 for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts}
        return git(self.root, "rev-parse", "HEAD"), git(self.root, "status", "--porcelain"), files

    def test_us3_6_merges_config_appends_rule_and_commits(self):
        head = git(self.root, "rev-parse", "HEAD")
        out = self.ok("apply", self.diagnosis(), stdin="y\n")
        self.assertEqual(json.loads(self.config_path.read_text(encoding="utf-8")),
                         {"gate": {"x": 1, "y": 3}, "s": 2})
        self.assertEqual(self.config_path.read_bytes(), json.dumps(
            {"gate": {"x": 1, "y": 3}, "s": 2}, indent=2).encode("utf-8") + b"\n")
        self.assertEqual((self.root / "factory" / "local" / "builder.md").read_bytes(),
                         f"Existing rule.\n{RULE}\nRun the checks before you finish.\n"
                         .encode("utf-8"))
        for text in ("--- a/factory/config.local.json", "+++ b/factory/config.local.json",
                     "--- a/factory/local/builder.md", "+++ b/factory/local/builder.md",
                     f"+{RULE}"):
            self.assertIn(text, out)
        self.assertEqual(git(self.root, "log", "-1", "--format=%s"), f"Local rule: {WHO} {KIND}")
        self.assertEqual(git(self.root, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(git(self.root, "rev-parse", "HEAD~1"), head)
        self.assertEqual(sorted(git(self.root, "diff", "--name-only", "HEAD~1", "HEAD").split()),
                         ["factory/config.local.json", "factory/local/builder.md"])
        self.assertEqual(git(self.root, "status", "--porcelain", "--untracked-files=no"), "")

    def test_us3_6_creates_a_missing_additions_file_with_yes_and_no_stdin(self):
        block = RULE_BLOCK.replace("builder.md", "reviewer-code.md")
        self.ok("apply", self.diagnosis(block), "--yes")
        self.assertEqual((self.root / "factory" / "local" / "reviewer-code.md").read_text(
            encoding="utf-8"), f"{RULE}\nRun the checks before you finish.\n")
        self.assertEqual(git(self.root, "diff", "--name-only", "HEAD~1", "HEAD"),
                         "factory/local/reviewer-code.md")

    def test_us3_6_appends_after_a_missing_final_newline(self):
        put(self.root / "factory" / "local" / "builder.md", "No newline")
        git(self.root, "commit", "-q", "-am", "no newline")
        self.ok("apply", self.diagnosis(RULE_BLOCK), "--yes")
        self.assertEqual((self.root / "factory" / "local" / "builder.md").read_text(
            encoding="utf-8"), f"No newline\n{RULE}\nRun the checks before you finish.\n")

    def test_us3_6_a_longer_fence_holds_a_fence(self):
        block = (f"````factory/local/builder.md\n{RULE}\n```sh\nmake check\n```\n````")
        self.ok("apply", self.diagnosis(block), "--yes")
        self.assertTrue((self.root / "factory" / "local" / "builder.md").read_text(
            encoding="utf-8").endswith(f"{RULE}\n```sh\nmake check\n```\n"))

    def diagnosis_only_refusals(self):
        cases = {}
        for target in ("factory/../x.json", "/etc/x", "C:/x", "factory\\local\\x.md"):
            cases[f"outside {target}"] = (f"```{target}\n{RULE}\n```", "outside the factory folder")
        for target in ("factory/config.json", "factory/checks.sh", "FACTORY/local/x.md",
                       "factory/local/Builder.md", "factory/local/x.txt"):
            cases[f"not allowed {target}"] = (f"```{target}\n{RULE}\n```", "not an allowed target")
        cases["non-object block"] = ("```factory/config.local.json\n[1, 2]\n```",
                                     "not a JSON object")
        cases["invalid JSON block"] = ("```factory/config.local.json\n{nope\n```", "valid JSON")
        cases["wrong marker"] = ("```factory/local/builder.md\n<!-- factory-rule: other -->\n"
                                 "text\n```", RULE)
        cases["unclosed fence"] = ("```factory/local/builder.md\ntext\n", "no closing fence")
        cases["no info string"] = ("```\ntext\n```", "no info string")
        cases["two blocks for a target"] = (f"{RULE_BLOCK}\n\n{RULE_BLOCK}", "two blocks")
        return cases

    def assert_refused_unchanged(self, argv, stdin, expected):
        before = self.state()
        line = self.refused(*argv, stdin=stdin)
        self.assertIn(expected, line)
        self.assertEqual(self.state(), before)
        return line

    def test_us3_6_refusals_leave_tree_and_head_unchanged(self):
        cases = {name: (self.diagnosis(block), expected)
                 for name, (block, expected) in self.diagnosis_only_refusals().items()}
        cases["no block"] = (self.diagnosis("Change factory/checks.sh by hand, see ## Fix."),
                             "by hand")
        cases["FIX none"] = (self.write(project(
            {"Fix": "None.", "Prediction": "None.", "Local change": "None."},
            {"FIX": "none"}), folder=self.folder()), "FIX: none")
        cases["factory scope"] = (self.write(compose(), folder=self.folder()), "SCOPE: factory")
        cases["config already merged"] = (self.diagnosis(
            '```factory/config.local.json\n{"gate": {"x": 1}, "s": 1}\n```'), "already applied")
        for name, (path, expected) in cases.items():
            with self.subTest(case=name):
                self.assert_refused_unchanged(("apply", path, "--yes"), "", expected)

    def test_fr002_apply_refuses_a_rate_in_neither_form(self):
        for case, line in bad_predictions().items():
            with self.subTest(case=case):
                path = self.write(project({"Prediction": line}), folder=self.folder())
                self.assertIn(f"{path}: ## Prediction", self.assert_refused_unchanged(
                    ("apply", path, "--yes"), "", "## Prediction"))

    def test_fr002_apply_accepts_percent_and_decimal_rates(self):
        head = git(self.root, "rev-parse", "HEAD")
        for case, line in GOOD_PREDICTIONS.items():
            with self.subTest(case=case):
                path = self.write(project({"Prediction": line}), folder=self.folder())
                self.ok("apply", path, "--yes")
                self.assertEqual(git(self.root, "rev-parse", "HEAD~1"), head)
                git(self.root, "reset", "-q", "--hard", head)

    def test_us3_6_marker_already_present(self):
        put(self.root / "factory" / "local" / "builder.md", f"Existing rule.\n{RULE}\nOld text.\n")
        git(self.root, "commit", "-q", "-am", "rule")
        self.assert_refused_unchanged(("apply", self.diagnosis(RULE_BLOCK), "--yes"), "",
                                      "already applied")

    def test_us3_6_modified_tracked_file(self):
        put(self.root / "README.md", "changed\n")
        self.assert_refused_unchanged(("apply", self.diagnosis(), "--yes"), "",
                                      "uncommitted changes")

    def test_us3_6_untracked_existing_target(self):
        put(self.root / "factory" / "local" / "reviewer-code.md", "mine\n")
        block = RULE_BLOCK.replace("builder.md", "reviewer-code.md")
        self.assert_refused_unchanged(("apply", self.diagnosis(block), "--yes"), "",
                                      "not tracked")

    def test_us3_6_declined_confirmation(self):
        for answer in ("n\n", "", "sure\n"):
            with self.subTest(answer=answer):
                self.assert_refused_unchanged(("apply", self.diagnosis()), answer,
                                              "nothing applied")

    def test_us3_6_existing_local_config_must_be_an_object(self):
        put(self.config_path, "[1]")
        git(self.root, "commit", "-q", "-am", "array")
        self.assert_refused_unchanged(("apply", self.diagnosis(CONFIG_BLOCK), "--yes"), "",
                                      "not a JSON object")

    def test_us3_6_not_a_git_work_tree(self):
        root = self.dir / "plain"
        (root / "factory").mkdir(parents=True)
        line = self.refused("apply", self.diagnosis(), "--yes", root=root)
        self.assertIn("not a git work tree", line)
        self.assertEqual(list((root / "factory").iterdir()), [])

    def test_us3_6_symlinked_local_folder_pointing_outside(self):
        outside = self.dir / "outside"
        outside.mkdir()
        git(self.root, "rm", "-q", "-r", "factory/local")
        git(self.root, "commit", "-q", "-m", "no local")
        try:
            os.symlink(outside, self.root / "factory" / "local", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this system can't make symlinks")
        self.assert_refused_unchanged(("apply", self.diagnosis(RULE_BLOCK), "--yes"), "",
                                      "outside the factory folder")
        self.assertEqual(list(outside.iterdir()), [])

    # ---- US3.8: mode ---------------------------------------------------

    def test_us3_8_apply_and_manual(self):
        self.assertEqual(self.ok("mode", self.diagnosis()), "APPLY\n")
        self.assertEqual(self.ok("mode", self.diagnosis("Change factory/checks.sh by hand.")),
                         "MANUAL\n")

    def test_us3_8_mode_fails_with_applys_message(self):
        cases = {name: self.diagnosis(block)
                 for name, (block, _) in self.diagnosis_only_refusals().items()}
        cases["FIX none"] = self.write(project(
            {"Fix": "None.", "Prediction": "None.", "Local change": "None."}, {"FIX": "none"}),
            folder=self.folder())
        cases["factory scope"] = self.write(compose(), folder=self.folder())
        for name, path in cases.items():
            with self.subTest(case=name):
                mode = self.refused("mode", path)
                self.assertEqual(mode, self.refused("apply", path, "--yes"))

    def test_us3_8_mode_reads_only_the_diagnosis(self):
        path = self.write(project(), folder=self.dir / "elsewhere")
        root = self.dir / "no-repo"
        self.shipped.unlink()
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("subprocess")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess")):
            self.assertEqual(self.ok("mode", path, root=root, runner=FakeRunner(fail=True)),
                             "APPLY\n")
        self.assertFalse(root.exists())


# ---- usage -------------------------------------------------------------------------

class UsageTest(DiagnosisTestCase):
    def test_usage_errors_exit_2_with_one_line(self):
        for argv in ([], ["bogus"], ["propose"], ["mode"], ["apply"], ["propose-upstream"],
                     ["propose", "a", "b"], ["proposals", "x"], ["proposals", "--yes"],
                     ["mode", "x", "--yes"], ["propose", "x", "--yes"],
                     ["propose-upstream", "x", "--yes"], ["apply", "x", "--no"],
                     ["apply", "x", "--yes", "--yes"], ["--yes"]):
            with self.subTest(argv=argv):
                self.refused(*argv, code=2)
                self.assertEqual(self.runner.calls, [])

    def test_unreadable_or_non_utf8_diagnosis_exits_1(self):
        missing = (self.dir / "missing.md").as_posix()
        self.assertIn("cannot read", self.refused("mode", missing))
        bad = self.write(b"PATTERN: \xff\n")
        self.assertIn("not UTF-8", self.refused("propose", bad))
        self.assertEqual(self.runner.calls, [])

    def test_unexpected_error_is_one_line(self):
        with mock.patch.object(factory_diagnosis, "load", side_effect=RuntimeError("boom\nx")):
            self.assertIn("internal error", self.refused("mode", "x.md"))


# ---- the forge client's new operations ---------------------------------------------

class ForgeProposalOperationsTest(unittest.TestCase):
    def runner(self, stdout):
        calls = []

        def run(args, cwd, stdin=None):
            calls.append((list(args), cwd, stdin))
            return 0, stdout, ""

        return run, calls

    def test_labeled_issues_reads_every_page_with_bodies_and_no_pull_requests(self):
        run, calls = self.runner(json.dumps([proposal(1), issue_item(2, "x", True)]) + "\n"
                                 + json.dumps([issue_item(3, None)]))
        issues = factory_forge.Forge(run).labeled_issues("/repo", LABEL)
        self.assertEqual([(i["number"], i["body"]) for i in issues],
                         [(1, proposal(1)["body"]), (3, "")])
        self.assertEqual(calls, [(["gh", "api", LISTING, "--paginate"], "/repo", None)])

    def test_ensure_label(self):
        run, calls = self.runner(json.dumps([{"name": "bug"}]) + json.dumps([{"name": LABEL}]))
        self.assertFalse(factory_forge.Forge(run).ensure_label("/repo", LABEL))
        self.assertEqual(len(calls), 1)
        run, calls = self.runner(json.dumps([{"name": "bug"}]))
        self.assertTrue(factory_forge.Forge(run).ensure_label("/repo", LABEL))
        self.assertEqual(calls[1][0], ["gh", "api", f"{REPO}/labels", "--method", "POST",
                                       "-f", f"name={LABEL}"])
        for stdout in ("", "{}", "[1]", '[{"id": 1}]'):
            with self.subTest(stdout=stdout):
                run, _ = self.runner(stdout)
                with self.assertRaises(factory_forge.ForgeError):
                    factory_forge.Forge(run).ensure_label("/repo", LABEL)

    def test_create_issues_send_the_body_on_stdin(self):
        run, calls = self.runner(f"{URL}\n")
        forge = factory_forge.Forge(run)
        self.assertEqual(forge.create_labeled_issue("/repo", "-t", "body\n", LABEL),
                         {"number": 100, "url": URL})
        self.assertEqual(forge.create_repo_issue("/repo", "o/r", "T", "body2\n"),
                         {"number": 100, "url": URL})
        self.assertEqual(calls, [
            (["gh", "issue", "create", "--title=-t", f"--label={LABEL}", "--body-file", "-"],
             "/repo", "body\n"),
            (["gh", "issue", "create", "--repo=o/r", "--title=T", "--body-file", "-"],
             "/repo", "body2\n"),
        ])


if __name__ == "__main__":
    unittest.main()
