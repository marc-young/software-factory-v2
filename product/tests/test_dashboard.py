"""Tests for the dashboard's board and job drawer (spec 017 User Stories 1 and 2,
FR-001, FR-002, FR-006, FR-007).

The page and the fixture jobs are copied into a temporary folder and served
with http.server on a free local port. The gate has no JS runtime, so these
tests check the page's structure, its column and drawer tables and the
fixtures; the rendered board and drawer are checked in a browser by UI review
(ADR 0037, ADR 0041). Nothing is
written into the workspace, and no real job folder, host or forge is touched.
"""

import sys

sys.dont_write_bytecode = True

import functools
import http.server
import json
import re
import shutil
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
BIN_DIR = PRODUCT_DIR / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_ledger

PAGE = PRODUCT_DIR / "factory" / "dashboard.html"
FIXTURE_JOBS = PRODUCT_DIR / "tests" / "fixtures" / "dashboard" / "jobs"

# Requirement 3: the columns in order, each with its stages.
COLUMNS = [
    ("Intake", ["intake", "needs-info"]),
    ("Spec", ["spec"]),
    ("Build", ["build", "gate"]),
    ("Review", ["review"]),
    ("Approve", ["approve", "merging"]),
    ("Needs human", ["needs-human"]),
    ("Done", ["merged", "rejected"]),
]

COLUMNS_BLOCK = re.compile(
    r'<script type="application/json" id="board-columns">(.*?)</script>', re.S)
DRAWER_BLOCK = re.compile(
    r'<script type="application/json" id="drawer-files">(.*?)</script>', re.S)

# US2 requirements 5 and 6: the drawer's file order and the tone words.
JOB_FILES = ["issue.md", "intake.md", "spec.md", "build.md", "decision.md", "rejection.md"]
EARLIER_FILES = ["intake", "feedback"]
ROUND_FILES = [
    ("checks.md", "gate"),
    ("review-code.md", "code"),
    ("review-security.md", "security"),
    ("review-ux.md", "ux"),
    ("review-ui.md", "ui"),
    ("merge-checks.md", "merge gate"),
]
TONES = {
    "good": ["PASS", "APPROVE", "READY", "ACCEPT"],
    "warning": ["CHANGES", "NEEDS-INFO"],
    "stop": ["ESCALATE", "REJECTED", "BLOCKED", "FAIL", "REJECT"],
}
# A URL that leaves the serving origin: a scheme or a protocol-relative //.
EXTERNAL = r"""\s*['"]?\s*(?:[a-z][a-z0-9+.-]*:|//)"""
EXTERNAL_REFS = [
    re.compile(r"\bsrc\s*=" + EXTERNAL, re.I),
    re.compile(r"\bhref\s*=" + EXTERNAL, re.I),
    re.compile(r"@import\b", re.I),
    re.compile(r"\burl\(" + EXTERNAL, re.I),
    re.compile(r"\bfetch\(" + EXTERNAL, re.I),
    re.compile(r"<link\b", re.I),
]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def fixture_records():
    """{job id: record} of every fixture job whose job.json parses."""
    records = {}
    for folder in sorted(FIXTURE_JOBS.iterdir()):
        try:
            records[folder.name] = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        except ValueError:
            continue
    return records


def fixture_markdown():
    """Every markdown file in the fixture jobs, as paths."""
    return sorted(FIXTURE_JOBS.glob("*/*.md")) + sorted(FIXTURE_JOBS.glob("*/round-*/*.md"))


def first_line_tone(text):
    """The tone of a first line, as the page decides it: the first listed whole token."""
    lines = text.lstrip("﻿").splitlines() or [""]
    for token in re.findall(r"[A-Za-z-]+", lines[0]):
        for tone, words in TONES.items():
            if token in words:
                return tone
    return None


def media_block(page, query):
    """The text inside the first @media rule whose condition matches query."""
    match = re.search(r"@media[^{]*" + query + r"[^{]*\{", page)
    if match is None:
        return None
    depth = 1
    for i in range(match.end(), len(page)):
        depth += {"{": 1, "}": -1}.get(page[i], 0)
        if depth == 0:
            return page[match.end():i]
    return None


class DashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        shutil.copy(PAGE, root / "dashboard.html")
        shutil.copytree(FIXTURE_JOBS, root / "jobs")
        handler = functools.partial(QuietHandler, directory=str(root))
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/"
        cls.page = cls.get("dashboard.html")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.tmp.cleanup()

    @classmethod
    def get(cls, path):
        with urllib.request.urlopen(cls.base + path, timeout=10) as response:
            return response.read().decode("utf-8")

    def columns(self):
        match = COLUMNS_BLOCK.search(self.page)
        self.assertIsNotNone(match, "no board-columns JSON block")
        return json.loads(match.group(1))

    def test_serves_the_page_and_the_job_listing(self):
        self.assertIn("<html", self.page)
        listing = self.get("jobs/")
        for folder in FIXTURE_JOBS.iterdir():
            self.assertIn(f'href="{folder.name}/"', listing)

    def test_page_refers_to_no_external_resource(self):
        for pattern in EXTERNAL_REFS:
            self.assertIsNone(pattern.search(self.page), pattern.pattern)

    def test_column_table_maps_every_stage_to_one_column(self):
        columns = self.columns()
        self.assertEqual([(c["name"], c["stages"]) for c in columns], COLUMNS)
        stages = [s for c in columns for s in c["stages"]]
        self.assertEqual(sorted(stages), sorted(factory_ledger.STAGES))
        for column in columns:
            self.assertIsInstance(column["worker"], str)
            self.assertTrue(column["worker"].strip(), column["name"])

    def test_page_polls_every_two_seconds(self):
        self.assertRegex(self.page, r"\bPOLL_MS\s*=\s*2000\b")

    def test_page_has_a_phone_width_media_query(self):
        self.assertRegex(self.page, r"@media[^{]*max-width:\s*600px")

    def test_page_reads_only_relative_paths(self):
        for call in re.findall(r"\bfetch\(([^)]*)\)", self.page):
            self.assertNotRegex(call, r"^\s*['\"`]?/", call)

    def test_fixtures_cover_every_stage_and_the_odd_cases(self):
        records = fixture_records()
        stages = {r.get("stage") for r in records.values()}
        self.assertLessEqual(set(factory_ledger.STAGES), stages)
        self.assertTrue(stages - set(factory_ledger.STAGES), "no unknown-stage job")
        self.assertTrue(any("<" in r.get("title", "") for r in records.values()))
        self.assertTrue(any(r.get("stage") == "needs-human" and r.get("pr")
                            for r in records.values()))
        self.assertLess(len(records), len(list(FIXTURE_JOBS.iterdir())), "no broken job.json")
        numbers = [int(name.split("-", 1)[0]) for name in sorted(p.name for p in FIXTURE_JOBS.iterdir())]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_fixtures_have_a_multi_round_job_with_round_files(self):
        found = False
        for job_id, record in fixture_records().items():
            folder = FIXTURE_JOBS / job_id
            first = folder / "round-1" / "checks.md"
            if record.get("round", 0) >= 2 and first.is_file() and list(folder.glob("round-*/review-*.md")):
                found = True
        self.assertTrue(found)

    def test_fixtures_have_a_review_with_a_missing_and_a_garbled_file(self):
        for job_id, record in fixture_records().items():
            if record.get("stage") != "review":
                continue
            folder = FIXTURE_JOBS / job_id / f"round-{record['round']}"
            states = {}
            for name in record.get("routed", {}):
                path = folder / f"review-{name}.md"
                if not path.is_file():
                    states[name] = "pending"
                else:
                    states[name] = factory_ledger.review_state(path)
            self.assertEqual(states, record["reviews"])
            self.assertIn("pending", states.values())
            self.assertIn("invalid", states.values())
            return
        self.fail("no review-stage fixture")

    def test_fixtures_have_project_and_factory_metrics_of_both_kinds(self):
        values = []
        names = set()
        for record in fixture_records().values():
            for group in (record.get("metrics") or {}).get("groups", []):
                names.add(group["name"])
                values += [group["metrics"][k] for k in group.get("card", []) if k in group["metrics"]]
        self.assertIn("Factory", names)
        self.assertTrue(names - {"Factory"})
        self.assertTrue(any(isinstance(v, int) for v in values))
        self.assertTrue(any(isinstance(v, list) and len(v) == 2 for v in values))

    def test_fixtures_have_links_costs_and_times(self):
        records = fixture_records().values()
        self.assertTrue(any(str(r.get("issue_url", "")).startswith("https://") for r in records))
        self.assertTrue(any(str(r.get("pr_url", "")).startswith("https://") for r in records))
        self.assertTrue(any(isinstance(r.get("cost_usd"), float) for r in records))
        self.assertTrue(any(r.get("started_at") and r.get("ended_at") for r in records))

    # User Story 2: the job drawer.

    def drawer_files(self):
        match = DRAWER_BLOCK.search(self.page)
        self.assertIsNotNone(match, "no drawer-files JSON block")
        return json.loads(match.group(1))

    def test_drawer_table_orders_the_files_and_lists_the_tones(self):
        table = self.drawer_files()
        self.assertEqual(table["job"], JOB_FILES)
        self.assertEqual(table["earlier"], EARLIER_FILES)
        self.assertEqual([(r["file"], r["label"]) for r in table["round"]], ROUND_FILES)
        self.assertEqual(table["tones"], TONES)

    def test_cards_open_a_modal_drawer_that_escape_closes(self):
        self.assertRegex(self.page, r'<article class="card[^"]*"[^>]*\btabindex="0"')
        self.assertRegex(self.page, r'<article class="card[^"]*"[^>]*\brole="button"')
        self.assertRegex(self.page, r'<[a-z]+\b[^>]*\brole="dialog"[^>]*\baria-modal="true"')
        self.assertRegex(self.page, r"""\.key\s*===\s*["']Escape["']""")
        self.assertRegex(self.page, r"""\.key\s*===\s*["'] ["']""")
        self.assertRegex(self.page, r"""\.key\s*===\s*["']Enter["']""")

    def test_drawer_sits_outside_the_board(self):
        board = re.search(r'<main[^>]*id="board"[^>]*></main>', self.page)
        self.assertIsNotNone(board, "the board is not an empty <main> filled by the script")
        self.assertRegex(self.page, r'id="drawer"[^>]*\brole="dialog"')

    def test_phone_width_media_query_has_a_drawer_rule(self):
        block = media_block(self.page, r"max-width:\s*600px")
        self.assertIsNotNone(block, "no 600px media query")
        self.assertRegex(block, r"\.drawer[\w-]*\s*[,{]")

    def test_served_listings_show_the_fixture_job_and_round_files(self):
        for path in fixture_markdown():
            folder = path.parent.relative_to(FIXTURE_JOBS).as_posix()
            listing = self.get(f"jobs/{folder}/")
            self.assertIn(f'href="{path.name}"', listing, path)

    def test_fixtures_cover_every_drawer_file_and_tone(self):
        names = {p.name for p in FIXTURE_JOBS.glob("*/*.md")}
        self.assertLessEqual(set(JOB_FILES), names)
        for prefix in EARLIER_FILES:
            self.assertTrue(any(re.fullmatch(prefix + r"-\d+\.md", n) for n in names), prefix)
        round_names = {p.name for p in FIXTURE_JOBS.glob("*/round-*/*.md")}
        self.assertLessEqual({name for name, _ in ROUND_FILES}, round_names)
        complete = [folder for folder in FIXTURE_JOBS.glob("*/round-*")
                    if {name for name, _ in ROUND_FILES} <= {p.name for p in folder.iterdir()}]
        self.assertTrue(complete, "no round with all six round files")
        tones = {first_line_tone(p.read_text(encoding="utf-8")) for p in fixture_markdown()}
        self.assertEqual(tones, {"good", "warning", "stop", None})
        first_lines = {p.read_text(encoding="utf-8").splitlines()[0] for p in fixture_markdown()}
        for line in ["DECISION: ACCEPT", "DECISION: NEEDS-INFO", "VERDICT: PASS", "VERDICT: CHANGES",
                     "GATE: PASS", "APPROVE", "ESCALATE", "REJECTED"]:
            self.assertIn(line, first_lines)
        for pattern in [r"STATUS: READY \(round \d+\)", r"STATUS: BLOCKED \(round \d+\)", r"GATE: FAIL\b.*"]:
            self.assertTrue(any(re.fullmatch(pattern, line) for line in first_lines), pattern)

    def test_fixtures_have_a_metrics_error_and_a_breakdown(self):
        records = fixture_records().values()
        self.assertTrue(any(isinstance(r.get("metrics_error"), str) and r["metrics_error"].strip()
                            for r in records))
        self.assertTrue(any(group.get("breakdown")
                            for r in records for group in (r.get("metrics") or {}).get("groups", [])))
        self.assertTrue(any(not r.get("metrics") and not r.get("metrics_error") for r in records))

    def test_fixtures_have_an_html_hazard_markdown_file(self):
        texts = [p.read_text(encoding="utf-8") for p in fixture_markdown()]
        self.assertTrue(any("<script>" in t and "onerror=" in t and "](javascript:" in t for t in texts))

    def test_fixtures_have_rich_markdown_with_a_late_summary(self):
        texts = [p.read_text(encoding="utf-8") for p in fixture_markdown()]
        late = [t for t in texts if "\n## Summary" in t
                and re.search(r"^## (?!Summary)", t.split("\n## Summary")[0], re.M)]
        self.assertTrue(late, "no file whose ## Summary is not its first section")
        joined = "\n".join(texts)
        for pattern in [r"^#{1,6} ", r"^- ", r"^\d+\. ", r"^> ", r"^```", r"\]\(https://"]:
            self.assertRegex(joined, re.compile(pattern, re.M))


if __name__ == "__main__":
    unittest.main()
