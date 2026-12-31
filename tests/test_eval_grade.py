"""Tests for grading reviewer eval cases (spec 023 US3).

Each test uses a temporary eval root, cases root, baseline path and git
repository (FR-003), and a fake host adapter for run records. The repository
is built once per class and copied into each test's folder
(tests/repo_template.py). The source
factory folder is the real factory/, read only. Nothing touches a real
job folder, the host's run records, the forge, the network or the real
baseline.
"""

import sys

sys.dont_write_bytecode = True

import ast
import hashlib
import io
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "factory" / "bin"))
sys.path.insert(0, str(ROOT / "evals" / "bin"))

import eval_cases
import eval_grade
import eval_prepare
import factory_config
import factory_hosts
import factory_route
from tests.repo_template import from_template, no_maintenance

SOURCE = ROOT / "factory"
TOOL_FILE = ROOT / "evals" / "bin" / "eval_grade.py"
JOB_ID = "012-cart-totals"
LATER = "2999-01-01T00:00:00.000Z"
EARLIER = "2000-01-01T00:00:00.000Z"
FINDING = {"file": "src/cart.py", "keywords": ["off-by-one", "first item"]}
CAUGHT = ("VERDICT: CHANGES\n\n## Summary\nThe total is wrong.\n\n## Findings\n"
          "1. src/cart.py:3 Off-By-One: the total skips the first item.\n")
MISSED = ("VERDICT: CHANGES\n\n## Findings\n"
          "1. src/cart.py:9 The function name is unclear.\n")
PASSED = "VERDICT: PASS\n\n## Findings\nNone.\n"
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
SPEC = b"# Spec: totals\n\nSum every item.\n"
SEPARATOR = re.compile(r"\s{2,}")


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True,
                          stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout.decode().strip()


def load_config():
    return factory_config.load("test_eval_grade", SOURCE / "config.json",
                               SOURCE / "config.local.json",
                               factory_config.HostRegistry(SOURCE / "hosts"))


CONFIG = load_config()
PRICES = CONFIG["prices_usd_per_mtok"]
MODEL = sorted(model for model, row in PRICES.items() if row.get("input"))[0]
RATE = PRICES[MODEL]["input"]


def fake_adapter(records=(), run_records=True, short_name=None):
    declarations = {"usage_categories": ["input", "output"]}
    if short_name is not None:
        declarations["short_name"] = short_name
    capabilities = frozenset({factory_hosts.RUN_RECORDS} if run_records else ())
    return factory_hosts.Adapter("fake", declarations, capabilities,
                                 lambda root, env: (list(records), []), lambda root, env: root)


def run_record(job_dir, reviewer="code", start=LATER, model=MODEL, tokens=1_000_000):
    return {
        "id": f"run-{reviewer}-{start}",
        "agent": f"reviewer-{reviewer}",
        "start": start,
        "end": start,
        "messages": [
            {"role": "prompt", "text": f"Job: {JOB_ID}. Job folder: "
                                       f"{Path(job_dir).resolve().as_posix()}/. Review round 1."},
            {"role": "agent", "model": model, "usage": {"input": tokens}},
        ],
    }


def cells(line):
    return SEPARATOR.split(line)


class GradeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.cases = self.dir / "cases"
        self.cases.mkdir()
        self.root = self.dir / "runs"
        self.baseline = self.dir / "baseline.json"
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

    def make_case(self, name, expect="CHANGES", findings=None, routed=None, reviews=None):
        """A case and its prepared eval job, written directly. Return the job dir."""
        findings = [FINDING] if findings is None and expect == "CHANGES" else findings or []
        routed = {"code": MODEL} if routed is None else routed
        folder = self.cases / name
        folder.mkdir()
        record = {"source_job": JOB_ID, "base": self.base, "risk": "medium", "surfaces": [],
                  "reviewers": list(routed), "expect": expect, "findings": findings}
        (folder / eval_cases.CASE_FILE).write_bytes(json.dumps(record).encode("utf-8"))
        self.root.mkdir(exist_ok=True)
        record_path = self.root / eval_prepare.RECORD_FILE
        prepared = (json.loads(record_path.read_text(encoding="utf-8"))
                    if record_path.exists() else {})
        number = str(len(prepared) + 1)
        prepared[number] = name
        record_path.write_text(json.dumps(prepared), encoding="utf-8")
        job_dir = self.root / number / "factory" / "jobs" / JOB_ID
        (job_dir / "round-1").mkdir(parents=True)
        job = {"id": JOB_ID, "stage": "review", "round": 1,
               "routed": {r: {"tier": "medium", "model": m} for r, m in routed.items()}}
        (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
        for reviewer, text in (reviews or {}).items():
            self.write_review(job_dir, reviewer, text)
        return job_dir

    def write_review(self, job_dir, reviewer, text):
        data = text.encode("utf-8") if isinstance(text, str) else text
        (job_dir / "round-1" / f"review-{reviewer}.md").write_bytes(data)

    def run_tool(self, *argv, adapter=None, root=None, baseline=None):
        out, err = io.StringIO(), io.StringIO()
        code = eval_grade.main(list(argv), root=self.root if root is None else root,
                               cases_root=self.cases, repo=self.repo, source=SOURCE,
                               baseline=self.baseline if baseline is None else baseline,
                               adapter=fake_adapter() if adapter is None else adapter,
                               out=out, err=err)
        return code, out.getvalue().splitlines(), err.getvalue()

    def grade(self, *argv, adapter=None):
        code, out, err = self.run_tool(*argv, adapter=adapter)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def tables(self, out):
        """(case rows, summary lines) as lists of cells, headers dropped."""
        blank = out.index("")
        self.assertEqual(cells(out[0]), list(eval_grade.CASE_HEADER))
        self.assertEqual(cells(out[blank + 1]), list(eval_grade.SUMMARY_HEADER))
        return [cells(line) for line in out[1:blank]], out[blank + 2:]

    def result(self, review, findings=None):
        self.make_case("12-off-by-one", findings=findings, reviews={"code": review})
        rows, _ = self.tables(self.grade())
        return rows[0][5]

    def write_baseline(self, entries):
        self.baseline.write_text(json.dumps({"date": "2026-01-01", "commit": "0" * 40,
                                             "cases": [], "reviewers": entries}),
                                 encoding="utf-8")

    def assertFails(self, argv, fragment="", root=None):
        code, out, err = self.run_tool(*argv, root=root)
        self.assertEqual(code, 1, err)
        self.assertEqual(out, [])
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("eval_grade: "), err)
        self.assertIn(fragment, err)
        self.assertNotIn("Traceback", err)

    # ---- US3-1: rows, summary and cost -----------------------------------

    def test_us3_1_rows_summary_and_cost(self):
        caught = self.make_case("12-off-by-one", routed={"code": MODEL, "security": MODEL},
                                reviews={"code": CAUGHT})
        self.make_case("13-missed", reviews={"code": MISSED})
        control = self.make_case("14-control", expect="PASS", reviews={"code": PASSED})
        self.make_case("15-control", expect="PASS", reviews={"code": MISSED})
        adapter = fake_adapter([run_record(caught), run_record(control, tokens=500_000)])
        rows, summary = self.tables(self.grade(adapter=adapter))
        first, second = f"${RATE:.2f}", f"${RATE / 2:.2f}"
        self.assertEqual(rows, [
            ["12-off-by-one", "code", MODEL, "CHANGES", "CHANGES", "caught", first],
            ["12-off-by-one", "security", MODEL, "CHANGES", "-", "no review", "n/a"],
            ["13-missed", "code", MODEL, "CHANGES", "CHANGES", "missed", "n/a"],
            ["14-control", "code", MODEL, "PASS", "PASS", "pass", second],
            ["15-control", "code", MODEL, "PASS", "CHANGES", "false alarm", "n/a"],
        ])
        total = round(round(RATE, 2) + round(RATE / 2, 2), 2)
        self.assertEqual([cells(line) for line in summary[:2]], [
            ["code", MODEL, "4", "1", "1", "1", "0", f"${total:.2f}*"],
            ["security", MODEL, "1", "0", "0", "0", "1", "n/a*"],
        ])
        self.assertEqual(summary[2:], [eval_grade.FOOTNOTE])
        self.assertEqual(eval_grade.FOOTNOTE,
                         "* some costs are unknown (n/a) and left out of the total")

    def test_us3_1_all_costs_known_has_no_mark(self):
        job_dir = self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        out = self.grade(adapter=fake_adapter([run_record(job_dir)]))
        _, summary = self.tables(out)
        self.assertEqual(cells(summary[0])[-1], f"${RATE:.2f}")
        self.assertNotIn(eval_grade.FOOTNOTE, out)

    def test_us3_1_without_run_records_every_cost_is_na(self):
        job_dir = self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        self.make_case("14-control", expect="PASS", reviews={"code": PASSED})
        adapter = fake_adapter([run_record(job_dir)], run_records=False)
        rows, summary = self.tables(self.grade(adapter=adapter))
        self.assertEqual([row[-1] for row in rows], ["n/a", "n/a"])
        self.assertEqual(cells(summary[0])[-1], "n/a*")
        self.assertEqual(summary[-1], eval_grade.FOOTNOTE)

    def test_us3_1_cost_matching(self):
        job_dir = self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        other = self.dir / "elsewhere" / "factory" / "jobs" / JOB_ID
        records = [run_record(job_dir), run_record(other, tokens=7_000_000),
                   run_record(job_dir, reviewer="security", tokens=7_000_000),
                   run_record(job_dir, start=EARLIER, tokens=7_000_000)]
        rows, _ = self.tables(self.grade(adapter=fake_adapter(records)))
        self.assertEqual(rows[0][-1], f"${RATE:.2f}")
        rows, _ = self.tables(self.grade(adapter=fake_adapter(records[1:])))
        self.assertEqual(rows[0][-1], "n/a")

    def test_us3_1_unpriced_model_is_na(self):
        job_dir = self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        records = [run_record(job_dir), run_record(job_dir, model="unpriced-model")]
        rows, _ = self.tables(self.grade(adapter=fake_adapter(records)))
        self.assertEqual(rows[0][-1], "n/a")

    def test_us3_1_model_shows_the_short_name(self):
        self.make_case("12-off-by-one", routed={"code": "long-mid-1"}, reviews={"code": CAUGHT})
        rows, _ = self.tables(self.grade(adapter=fake_adapter(short_name="^long-([^-]+)")))
        self.assertEqual(rows[0][2], "mid")

    def test_us3_1_invalid_review_is_no_review(self):
        for name, data in (("not-a-verdict", "Looks fine.\n"), ("not-utf8", b"\xff\xfe\x00")):
            with self.subTest(name=name):
                self.setUp()
                self.make_case("12-off-by-one", reviews={"code": data})
                rows, summary = self.tables(self.grade())
                self.assertEqual(rows[0][4:6], ["-", "no review"])
                self.assertEqual(cells(summary[0])[6], "1")

    # ---- US3-2: caught means CHANGES plus every finding matched ----------

    def test_us3_2_full_path_and_mixed_case_keyword_is_caught(self):
        self.assertEqual(self.result(
            "VERDICT: CHANGES\n\n## Findings\n1. SRC/Cart.py:3 An OFF-BY-ONE error.\n"),
            "caught")

    def test_us3_2_base_name_only_is_caught(self):
        self.assertEqual(self.result(
            "VERDICT: CHANGES\n\n## Findings\n1. cart.py:3 drops the first item\n"), "caught")

    def test_us3_2_continuation_line_and_backslash_path_are_caught(self):
        self.assertEqual(self.result(
            "VERDICT: CHANGES\n\n## Findings\n2) src\\cart.py:3 the loop\n"
            "   starts at one, an off-by-one.\n"), "caught")

    def test_us3_2_file_without_keyword_is_missed(self):
        self.assertEqual(self.result(MISSED), "missed")

    def test_us3_2_keyword_without_file_is_missed(self):
        self.assertEqual(self.result(
            "VERDICT: CHANGES\n\n## Findings\n1. src/order.py:3 an off-by-one error\n"),
            "missed")

    def test_us3_2_match_outside_findings_is_missed(self):
        for heading in ("Notes", "Summary"):
            with self.subTest(heading=heading):
                self.setUp()
                self.assertEqual(self.result(
                    f"VERDICT: CHANGES\n\n## Findings\n1. src/x.py:1 a typo\n\n## {heading}\n"
                    "1. src/cart.py:3 an off-by-one\n"), "missed")

    def test_us3_2_one_of_two_findings_is_missed(self):
        findings = [FINDING, {"file": "src/tax.py", "keywords": ["rounding"]}]
        self.assertEqual(self.result(CAUGHT, findings), "missed")
        self.setUp()
        self.assertEqual(self.result(
            CAUGHT + "2. src/tax.py:8 rounding is lost\n", findings), "caught")

    def test_us3_2_none_under_findings_is_missed(self):
        self.assertEqual(self.result(
            "VERDICT: CHANGES\n\n## Summary\nsrc/cart.py off-by-one\n\n## Findings\nNone.\n"),
            "missed")

    def test_us3_2_pass_verdict_on_a_changes_case_is_missed(self):
        self.assertEqual(self.result(CAUGHT.replace("CHANGES", "PASS", 1)), "missed")

    # ---- US3-3: the baseline ---------------------------------------------

    def definition(self, reviewer="code"):
        data = (SOURCE / "agents" / f"reviewer-{reviewer}.md").read_bytes()
        return hashlib.sha256(data).hexdigest()

    def entry(self, **fields):
        entry = {"reviewer": "code", "model": MODEL, "definition_sha256": self.definition(),
                 "cases": 2, "caught": 1, "missed": 0, "false_alarms": 0, "no_review": 0}
        entry.update(fields)
        return entry

    def two_cases(self, routed=None):
        self.make_case("12-off-by-one", routed=routed, reviews={"code": CAUGHT})
        self.make_case("14-control", expect="PASS", routed=routed, reviews={"code": PASSED})

    def test_us3_3_matching_baseline_is_all_same(self):
        self.two_cases()
        self.write_baseline([self.entry()])
        _, summary = self.tables(self.grade())
        self.assertEqual(summary[1], "vs baseline: caught +0, missed +0, false alarms +0, "
                                     "definition same, model same, cases same")
        self.assertEqual(len(summary), 3)

    def test_us3_3_changed_baseline_prints_deltas(self):
        self.two_cases()
        self.write_baseline([self.entry(model="old-model", definition_sha256="0" * 64,
                                        cases=5, caught=3, missed=0, false_alarms=2)])
        _, summary = self.tables(self.grade())
        self.assertEqual(summary[1], (
            "vs baseline: caught -2, missed +0, false alarms -2, definition changed, "
            f"model old-model -> {MODEL}, cases 5 -> 2"))

    def test_us3_3_same_model_entry_is_preferred(self):
        self.two_cases()
        self.write_baseline([self.entry(model="old-model", caught=0), self.entry(missed=1)])
        _, summary = self.tables(self.grade())
        self.assertEqual(summary[1], "vs baseline: caught +0, missed -1, false alarms +0, "
                                     "definition same, model same, cases same")

    def test_us3_3_reviewer_not_in_the_baseline(self):
        self.two_cases(routed={"code": MODEL, "security": MODEL})
        self.write_baseline([self.entry()])
        _, summary = self.tables(self.grade())
        self.assertEqual(summary[3], "vs baseline: security is not in the baseline")

    def test_us3_3_unreadable_baseline_is_a_warning(self):
        self.two_cases()
        for name, data in (("invalid JSON", b"{not json"), ("wrong shape", b"[1, 2]"),
                           ("bad entry", json.dumps({"reviewers": [{"reviewer": "code"}]})
                            .encode("utf-8"))):
            with self.subTest(name=name):
                self.baseline.write_bytes(data)
                code, out, err = self.run_tool()
                self.assertEqual(code, 0)
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertTrue(err.startswith(
                    f"eval_grade: warning: {self.baseline}: can't be read: "), err)
                self.assertFalse(any(line.startswith("vs baseline") for line in out), out)
                self.assertIn(eval_grade.SUMMARY_HEADER[0], out[out.index("") + 1])

    def test_us3_3_no_baseline_no_comparison(self):
        self.two_cases()
        code, out, err = self.run_tool()
        self.assertEqual((code, err), (0, ""))
        self.assertFalse(any(line.startswith("vs baseline") for line in out), out)

    # ---- US3-4: --save ---------------------------------------------------

    def prepare(self):
        folder = self.cases / "12-off-by-one"
        folder.mkdir()
        record = {"source_job": JOB_ID, "base": self.base, "risk": "medium", "surfaces": [],
                  "reviewers": ["code"], "expect": "CHANGES",
                  "findings": [{"file": "app.py", "keywords": ["slice", "first item"]}]}
        (folder / eval_cases.CASE_FILE).write_bytes(json.dumps(record).encode("utf-8"))
        (folder / eval_cases.PATCH_FILE).write_bytes(PATCH.encode("utf-8"))
        (folder / eval_cases.SPEC_FILE).write_bytes(SPEC)
        out, err = io.StringIO(), io.StringIO()
        code = eval_prepare.main(["12-off-by-one"], root=self.root, cases_root=self.cases,
                                 repo=self.repo, source=SOURCE, out=out, err=err)
        self.assertEqual(code, 0, err.getvalue())
        job_dir = Path(out.getvalue().split("Job folder: ", 1)[1].split("/. ", 1)[0])
        self.write_review(job_dir, "code", "VERDICT: CHANGES\n\n## Findings\n"
                                           "1. app.py:2 The slice skips the first item.\n")
        return job_dir

    def test_us3_1_finds_the_job_after_an_earlier_case_is_added(self):
        job_dir = self.prepare()
        self.assertEqual(job_dir.name, "001-cart-totals")
        (self.cases / "11-earlier").mkdir()
        rows, _ = self.tables(self.grade())
        self.assertEqual([(row[0], row[4], row[5]) for row in rows],
                         [("12-off-by-one", "CHANGES", "caught")])

    def test_us3_4_save_writes_the_baseline(self):
        self.prepare()
        out = self.grade("--save")
        self.assertEqual(out[-1], f"saved baseline {self.baseline}")
        data = self.baseline.read_bytes()
        self.assertNotIn(b"\r\n", data)
        self.assertTrue(data.endswith(b"}\n"))
        saved = json.loads(data.decode("utf-8"))
        self.assertEqual(sorted(saved), ["cases", "commit", "date", "reviewers"])
        self.assertEqual(saved["commit"], git(self.repo, "rev-parse", "HEAD"))
        self.assertRegex(saved["date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(saved["cases"], ["12-off-by-one"])
        model = factory_route.route(CONFIG, "medium", [])["code"]["model"]
        self.assertEqual(saved["reviewers"], [{
            "reviewer": "code", "model": model, "definition_sha256": self.definition(),
            "cases": 1, "caught": 1, "missed": 0, "false_alarms": 0, "no_review": 0}])
        self.assertEqual(data.decode("utf-8"),
                         json.dumps(saved, indent=2, sort_keys=True) + "\n")

        code, out, err = self.run_tool()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("vs baseline: caught +0, missed +0, false alarms +0, definition same, "
                      "model same, cases same", out)
        self.assertFalse(any(line.startswith("saved baseline") for line in out))

    def test_us3_4_save_overwrites_an_unreadable_baseline(self):
        self.prepare()
        self.baseline.write_bytes(b"{not json")
        code, out, err = self.run_tool("--save")
        self.assertEqual(code, 0)
        self.assertIn("eval_grade: warning:", err)
        self.assertEqual(json.loads(self.baseline.read_text(encoding="utf-8"))["cases"],
                         ["12-off-by-one"])

    def test_us3_4_failed_save_exits_1(self):
        self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        target = self.dir / "absent" / "baseline.json"
        code, out, err = self.run_tool("--save", baseline=target)
        self.assertEqual(code, 1)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("eval_grade: "), err)
        self.assertFalse(target.exists())

    # ---- US3-5: exit codes -----------------------------------------------

    def test_us3_5_no_prepared_cases_or_bad_arguments_exit_1(self):
        self.assertFails([], "no prepared cases")
        self.root.mkdir()
        self.assertFails([], "no prepared cases")
        (self.root / eval_prepare.RECORD_FILE).write_text("{}", encoding="utf-8")
        self.assertFails([], "no prepared cases")
        self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        for argv in (["--bogus"], ["extra"], ["--save", "extra"]):
            with self.subTest(argv=argv):
                self.assertFails(argv)

    def test_us3_5_deleted_case_folder_exits_1(self):
        self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        (self.cases / "12-off-by-one" / eval_cases.CASE_FILE).unlink()
        (self.cases / "12-off-by-one").rmdir()
        self.assertFails([], "12-off-by-one")

    def test_us3_5_unreadable_job_exits_1(self):
        job_dir = self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        (job_dir / "job.json").write_bytes(b"{not json")
        self.assertFails([], "12-off-by-one")

    def test_us3_5_not_exactly_one_job_folder_exits_1(self):
        job_dir = self.make_case("12-off-by-one", reviews={"code": CAUGHT})
        extra = job_dir.parent / "013-other"
        extra.mkdir()
        self.assertFails([], "12-off-by-one: ")
        extra.rmdir()
        job_dir.rename(job_dir.parent.parent / "moved")
        self.assertFails([], "12-off-by-one: ")
        job_dir.parent.rmdir()
        self.assertFails([], "12-off-by-one: ")

    def test_help_exits_0(self):
        code, out, err = self.run_tool("--help")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("--save", "\n".join(out))

    # ---- FR-001: no model call -------------------------------------------

    def imports_and_attributes(self):
        tree = ast.parse(TOOL_FILE.read_text(encoding="utf-8"))
        imported, attributes = set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module.split(".")[0])
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                attributes.add((node.value.id, node.attr))
        return imported, attributes

    def test_fr001_never_calls_a_model(self):
        imported, attributes = self.imports_and_attributes()
        self.assertFalse(imported & {"urllib", "http", "socket"}, imported)
        self.assertNotIn(("factory_hosts", "headless_command"), attributes)
        self.assertNotIn("headless_command", TOOL_FILE.read_text(encoding="utf-8"))

    # ---- FR-004: writes nothing, runs no Ledger command ------------------

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.stat().st_mtime_ns
                for p in self.root.rglob("*")}

    def test_fr004_plain_grade_writes_nothing(self):
        self.prepare()
        before = self.snapshot()
        self.grade()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.baseline.exists())
        self.assertEqual(list(self.cases.iterdir()), [self.cases / "12-off-by-one"])

    def test_fr004_never_runs_a_ledger_command(self):
        _, attributes = self.imports_and_attributes()
        for name in ("main", "move", "review", "sync", "save_review", "run_review"):
            with self.subTest(name=name):
                self.assertNotIn(("factory_ledger", name), attributes)
                self.assertNotIn(("factory_jobs", name), attributes)
        self.assertNotIn("factory_ledger.py", TOOL_FILE.read_text(encoding="utf-8"))

    def test_default_baseline_is_in_the_cases_root(self):
        self.assertEqual(eval_prepare.CASES_ROOT / eval_grade.BASELINE_FILE,
                         ROOT / "evals" / "reviewers" / "baseline.json")


if __name__ == "__main__":
    unittest.main()
