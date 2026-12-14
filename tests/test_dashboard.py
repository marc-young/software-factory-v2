"""Tests for the dashboard's board, job drawer, limits and trends (spec
017 User Stories 1 to 3, FR-001 to FR-007).

The page, the fixture jobs and the fixture limits snapshot are copied into a
temporary folder and served with http.server on a free local port. The gate has
no JS runtime, so these tests check the page's structure, its JSON blocks and
the fixtures; the rendered page is checked in a browser by UI review (ADR 0037,
ADR 0041, ADR 0048). Nothing is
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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_health
import factory_ledger

PAGE = ROOT / "factory" / "dashboard.html"
FIXTURE_JOBS = ROOT / "tests" / "fixtures" / "dashboard" / "jobs"
FIXTURE_LIMITS = ROOT / "tests" / "fixtures" / "dashboard" / "limits.json"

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
KINDS_BLOCK = re.compile(
    r'<script type="application/json" id="pattern-kinds">(.*?)</script>', re.S)
TIMELINE_BLOCK = re.compile(
    r'<script type="application/json" id="trend-timeline">(.*?)</script>', re.S)
# US3.2 requirement 2: the timeline settings.
TIMELINE_SETTINGS = {
    "last": [10, 30, 100, "all"],
    "default": 30,
    "median_jobs": 5,
    "pattern_metrics": {
        "no-result": "no-result",
        "abnormal-end": "abnormal ends",
        "verdict-mismatch": "verdict mismatch",
        "denials": "denials",
        "tool-errors": "tool errors",
        "looked-at-nothing": "looked at nothing",
        "gate-fail": "gate fails",
        "escapes": "escapes",
    },
}
# The heat scale: each step's mix of --accent into --card, and its label colour.
HEAT_FILL = re.compile(
    r"\.tl-h(\d+) rect \{ fill: color-mix\(in srgb, var\(--accent\) (\d+)%, var\(--card\)\); \}")
HEAT_LABEL = re.compile(r"\.tl-h(\d+) text \{ fill: var\(--(text|card)\); \}")
# US3.2: a quoted pattern marker line, as factory_health.marker writes it.
MARKER_LINE = re.compile(r"^> <!-- factory-pattern: (\S+) (\S+) -->$")
# The page's own marker pattern and its main script, to check them against health.
PAGE_MARKER = re.compile(r"^const MARKER = /(.*)/;$", re.M)
MAIN_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
LIMITS_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
HAZARD = re.compile(r"<[a-z]+[^>]*>", re.I)

# US2 requirements 5 and 6: the drawer's file order and the tone words.
JOB_FILES = ["issue.md", "intake.md", "spec.md", "build.md", "decision.md", "rejection.md"]
EARLIER_FILES = ["intake", "feedback", "decision"]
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

# Dark mode (issue #125): the light palette as it was before dark mode, plus the
# three colors that moved into it, and the dark palette's blocks.
LIGHT_PALETTE = {
    "--bg": "#f4f5f7",
    "--panel": "#e9ebef",
    "--card": "#ffffff",
    "--text": "#1d2330",
    "--muted": "#5b6475",
    "--line": "#d3d7de",
    "--accent": "#2457c5",
    "--pass": "#1e7b3a",
    "--pass-bg": "#e3f4e8",
    "--fail": "#b3261e",
    "--fail-bg": "#fbe5e3",
    "--changes": "#8a5a00",
    "--changes-bg": "#fdf0d5",
    "--pending": "#1f5fa8",
    "--pending-bg": "#e2edfa",
    "--waiting": "#4f5663",
    "--waiting-bg": "#eceef1",
    "--invalid": "#6b2d8f",
    "--invalid-bg": "#f1e6f8",
}
MOVED_COLORS = {
    "--on-fail": "#fff",
    "--backdrop": "rgba(29, 35, 48, 0.45)",
    "--shadow": "rgba(0, 0, 0, 0.2)",
}
STYLE = re.compile(r"<style>(.*?)</style>", re.S)
LIGHT_ROOT = re.compile(r":root\s*\{([^}]*)\}")
DARK_ROOT = re.compile(r':root\[data-theme="dark"\]\s*\{([^}]*)\}')
SYSTEM_DARK_ROOT = re.compile(r':root:not\(\[data-theme="light"\]\)\s*\{([^}]*)\}')
DECLARATION = re.compile(r"([\w-]+)\s*:\s*([^;]+);")
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?)\(", re.I)
# WCAG AA for normal text: each (foreground, background) pair in the dark palette.
CONTRAST_PAIRS = (
    [(name, name + "-bg") for name in ("pass", "fail", "changes", "pending", "waiting", "invalid")]
    + [(fore, back) for fore in ("text", "muted") for back in ("bg", "panel", "card")]
    + [("accent", "bg"), ("accent", "card"), ("on-fail", "fail")]
)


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


def fixture_markers():
    """(job id, who, kind) of every quoted marker line in a fixture issue.md ## Body section,
    by the rule factory_health.fix_for applies: the whole line, trailing whitespace ignored."""
    found = []
    for path in sorted(FIXTURE_JOBS.glob("*/issue.md")):
        for line in sorted(factory_health.body_lines(path.read_text(encoding="utf-8"))):
            match = MARKER_LINE.match(line)
            if match and line == f"> {factory_health.marker(*match.groups())}":
                found.append((path.parent.name, *match.groups()))
    return found


def week_of(ended_at):
    """The Monday 00:00 UTC on or before a finished job's end, as YYYY-MM-DD."""
    day = datetime.strptime(ended_at, "%Y-%m-%dT%H:%M:%SZ").date()
    return (day - timedelta(days=day.weekday())).isoformat()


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


def declarations(block):
    """{property: value} of a CSS declaration block's text."""
    return {name: value.strip() for name, value in DECLARATION.findall(block)}


def luminance(color):
    """The WCAG 2.x relative luminance of an opaque #rrggbb or #rgb color."""
    digits = color.lstrip("#")
    if len(digits) == 3:
        digits = "".join(d * 2 for d in digits)
    channels = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(first, second):
    """The WCAG 2.x contrast ratio of two opaque hex colors."""
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def mix(first, second, percent):
    """color-mix(in srgb, first percent%, second) of two opaque #rrggbb colors, as #rrggbb."""
    a, b = (bytes.fromhex(c.lstrip("#")) for c in (first, second))
    return "#" + "".join(f"{round(x * percent / 100 + y * (1 - percent / 100)):02x}" for x, y in zip(a, b))


# A Python reference of the timeline (spec 017 US3.2), run on the fixtures.

def kind_of(value):
    """A metric value's kind, as the page's kindOf: count, ratio or None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "count"
    if isinstance(value, list) and len(value) == 2 and all(kind_of(v) == "count" for v in value):
        return "ratio"
    return None


def groups_of(record):
    """{group name: metrics} of a record, the first group of a name winning."""
    found = {}
    for group in (record.get("metrics") or {}).get("groups", []):
        if isinstance(group.get("name"), str) and isinstance(group.get("metrics"), dict):
            found.setdefault(group["name"], group["metrics"])
    return found


def metric_kinds(records):
    """{group: {key: kind}} by first appearance, records in ascending job number (FR-004)."""
    kinds = {}
    for _, record in sorted(records.items()):
        for name, metrics in groups_of(record).items():
            for key, value in metrics.items():
                if kind_of(value) is not None:
                    kinds.setdefault(name, {}).setdefault(key, kind_of(value))
    return kinds


def timeline_order(records):
    """The finished jobs by ended_at, then job number."""
    finished = [(job_id, r) for job_id, r in records.items()
                if r.get("stage") in ("merged", "rejected") and LIMITS_TIME.match(str(r.get("ended_at")))]
    return sorted(finished, key=lambda item: (item[1]["ended_at"], int(item[0].split("-", 1)[0])))


def last_n(jobs, n):
    """The last n jobs, or all of them for "all"."""
    return list(jobs) if n == "all" else list(jobs)[-n:]


def medians(jobs, window):
    """Per job, the median of the numeric costs among it and the window - 1 jobs before it."""
    found = []
    for i in range(len(jobs)):
        costs = sorted(r["cost_usd"] for _, r in jobs[max(0, i + 1 - window):i + 1]
                       if kind_of(r.get("cost_usd")) == "count")
        mid = len(costs) // 2
        found.append(None if not costs else costs[mid] if len(costs) % 2 else (costs[mid - 1] + costs[mid]) / 2)
    return found


def heat_row(jobs, group, key, kind):
    """{job number: (fraction, label)} of a strip row; None as fraction is the whole-0 outline.
    A job without the value, or with one of the other kind, has no entry."""
    values = {}
    for job_id, record in jobs:
        value = groups_of(record).get(group, {}).get(key)
        if kind_of(value) == kind:
            values[job_id.split("-", 1)[0]] = value
    largest = max(values.values()) if kind == "count" and values else 0
    cells = {}
    for number, value in values.items():
        if kind == "ratio":
            part, whole = value
            cells[number] = (None if whole == 0 else part / whole, f"{part}/{whole}" if part > 0 else None)
        else:
            cells[number] = (value / largest if largest > 0 else 0, str(value) if value > 0 else None)
    return cells


def zero_line(jobs, group, kinds):
    """The strip's All zero line, or None: keys whose every present value is 0, in key order."""
    names = []
    for key, kind in kinds[group].items():
        present = [v for v in (groups_of(r).get(group, {}).get(key) for _, r in jobs) if kind_of(v) == kind]
        if present and all((v if kind == "count" else v[0]) == 0 for v in present):
            names.append(key)
    return "All zero: " + ", ".join(names) if names else None


def ratio_total(jobs, group, key):
    """A ratio row's total, as sumText writes it (JS Math.round: halves round up)."""
    values = [v for v in (groups_of(r).get(group, {}).get(key) for _, r in jobs) if kind_of(v) == "ratio"]
    part, whole = sum(v[0] for v in values), sum(v[1] for v in values)
    return f"{part}/{whole}" + ("" if whole == 0 else f" ({int(part / whole * 100 + 0.5)}%)")


def fixes(jobs):
    """[(tag, job number, kind)]: each known-kind body marker of a merged job, in timeline order,
    then in body order (health's body_lines is a set, so the body is split here)."""
    markers = {}
    for path in sorted(FIXTURE_JOBS.glob("*/issue.md")):
        rows = [line.rstrip() for line in path.read_text(encoding="utf-8").splitlines()]
        body = rows[rows.index("## Body") + 1:] if "## Body" in rows else []
        for line in body[:body.index("## Comments")] if "## Comments" in body else body:
            match = MARKER_LINE.match(line)
            if match and match.group(2) in factory_health.KINDS:
                markers.setdefault(path.parent.name, []).append(match.group(2))
    found = []
    for job_id, record in jobs:
        if record["stage"] == "merged":
            for kind in markers.get(job_id, []):
                found.append((f"F{len(found) + 1}", job_id.split("-", 1)[0], kind))
    return found


# A Python reference of the Weekly section (spec 017 US3.2), run on the fixtures.

def weekly_axis(jobs):
    """Every Monday from the oldest to the newest week of a finished job carrying a metric group."""
    found = sorted(week_of(r["ended_at"]) for _, r in jobs if groups_of(r))
    if not found:
        return []
    first, last = date.fromisoformat(found[0]), date.fromisoformat(found[-1])
    return [(first + timedelta(weeks=n)).isoformat() for n in range((last - first).days // 7 + 1)]


def weekly_records(jobs, group):
    """{week: [record]} of the finished jobs that carry a group; a week without one is a gap."""
    weeks = {}
    for _, record in jobs:
        if group in groups_of(record):
            weeks.setdefault(week_of(record["ended_at"]), []).append(record)
    return weeks


def weekly_split(jobs, group):
    """{week: (merged, rejected)} of a group's weeks with jobs."""
    return {week: (sum(r["stage"] == "merged" for r in records), sum(r["stage"] == "rejected" for r in records))
            for week, records in weekly_records(jobs, group).items()}


def weekly_costs(jobs, group):
    """{week: (total, average)} as the page's money() writes them, n/a for a week with no numeric cost."""
    found = {}
    for week, records in weekly_records(jobs, group).items():
        costs = [r["cost_usd"] for r in records if kind_of(r.get("cost_usd")) == "count"]
        found[week] = (f"${sum(costs):.2f}", f"${sum(costs) / len(costs):.2f}") if costs else ("n/a", "n/a")
    return found


def weekly_values(jobs, group, key, kind):
    """{week: sum} of a key over the group's weeks that have a value of its kind (FR-004)."""
    found = {}
    for week, records in weekly_records(jobs, group).items():
        values = [v for v in (groups_of(r)[group].get(key) for r in records) if kind_of(v) == kind]
        if values:
            found[week] = sum(values) if kind == "count" else [sum(v[0] for v in values), sum(v[1] for v in values)]
    return found


def weekly_points(values):
    """{week: part / whole} of a ratio chart's points: the weeks whose summed whole is above 0."""
    return {week: part / whole for week, (part, whole) in values.items() if whole != 0}


def weekly_segments(axis, jobs, group, points):
    """[(from week, to week, "solid" | "dashed")] between consecutive points: solid for adjacent weeks,
    dashed across gap weeks only, none across a week that has jobs but no point."""
    with_jobs = set(weekly_records(jobs, group))
    ordered = [week for week in axis if week in points]
    segments = []
    for first, second in zip(ordered, ordered[1:]):
        between = axis[axis.index(first) + 1:axis.index(second)]
        if not any(week in with_jobs for week in between):
            segments.append((first, second, "dashed" if between else "solid"))
    return segments


def weekly_zero(jobs, group, kinds):
    """The group's zero card, or None: keys with a value whose every weekly sum is 0, in key order."""
    names = []
    for key, kind in kinds[group].items():
        sums = weekly_values(jobs, group, key, kind).values()
        if sums and all((s if kind == "count" else s[0]) == 0 for s in sums):
            names.append(key)
    return "All zero: " + ", ".join(names) if names else None


def weekly_keys(jobs, group, kinds):
    """The keys that get a chart: a value in some week and not every weekly sum 0, in key order."""
    keys = []
    for key, kind in kinds[group].items():
        sums = weekly_values(jobs, group, key, kind).values()
        if any((s if kind == "count" else s[0]) != 0 for s in sums):
            keys.append(key)
    return keys


def weekly_rules(jobs, kinds, pattern_metrics):
    """[(tag, Factory key, week)] of the fix rules: each fix whose kind names a Factory key with a chart."""
    keys = weekly_keys(jobs, "Factory", kinds)
    found = []
    for tag, number, kind in fixes(jobs):
        record = next(r for job_id, r in jobs if job_id.startswith(number + "-"))
        if pattern_metrics.get(kind) in keys:
            found.append((tag, pattern_metrics[kind], week_of(record["ended_at"])))
    return found


# A Python reference of the Done column's groups (spec 017 US1.1), run on the fixtures.

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def done_groups(records):
    """The Done column's groups: [(key, header, children, cards)], newest first at every level, then
    No end date. A header is the name and the count; a leaf's cards are job numbers in board order."""
    done = sorted(((job_id, r) for job_id, r in records.items() if r.get("stage") in ("merged", "rejected")),
                  key=lambda item: -int(item[0].split("-", 1)[0]))
    tree = {}
    undated = []
    for job_id, record in done:
        if not LIMITS_TIME.match(str(record.get("ended_at"))):
            undated.append((job_id, record))
            continue
        day = datetime.strptime(record["ended_at"], "%Y-%m-%dT%H:%M:%SZ").date()
        monday = date.fromisoformat(week_of(record["ended_at"]))
        path = [
            (f"{day.year}", f"{day.year}"),
            (f"{day:%Y-%m}", f"{MONTHS[day.month - 1]} {day.year}"),
            (f"{day:%Y-%m}/{monday}", f"Week of {monday.day} {MONTHS[monday.month - 1][:3]}"),
            (f"{day}", f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1][:3]}"),
        ]
        level = tree
        for key, name in path:
            level = level.setdefault(key, {"name": name, "jobs": [], "children": {}})
            level["jobs"].append((job_id, record))
            level = level["children"]

    def header(name, jobs):
        rejected = sum(r["stage"] == "rejected" for _, r in jobs)
        text = f"{name}, {len(jobs)} job{'' if len(jobs) == 1 else 's'}"
        return text + (f", {rejected} rejected" if rejected else "")

    def build(level):
        found = []
        for key in sorted(level, reverse=True):
            group = level[key]
            children = build(group["children"])
            cards = [] if children else [job_id.split("-", 1)[0] for job_id, _ in group["jobs"]]
            found.append((key, header(group["name"], group["jobs"]), children, cards))
        return found

    groups = build(tree)
    if undated:
        groups.append(("none", header("No end date", undated), [],
                       [job_id.split("-", 1)[0] for job_id, _ in undated]))
    return groups


def default_open(groups):
    """The keys of the groups that hold the newest Done day."""
    keys = []
    level = [g for g in groups if g[0] != "none"]
    while level:
        keys.append(level[0][0])
        level = level[0][2]
    return set(keys)


class DashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        shutil.copy(PAGE, root / "dashboard.html")
        shutil.copytree(FIXTURE_JOBS, root / "jobs")
        shutil.copy(FIXTURE_LIMITS, root / "limits.json")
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

    def test_card_facts_show_wall_clock_and_machine_time(self):
        start = self.page.index("function cardHtml(")
        card = self.page[start:self.page.index("\n}\n", start)]
        self.assertIn("<dt>wall clock</dt><dd class=\"clock\">", card)
        self.assertIn("<dt>machine</dt><dd>", card)
        self.assertNotIn("<dt>time</dt>", card)
        self.assertEqual(card.count('class="clock"'), 1)

    def test_fixtures_have_jobs_with_and_without_machine_time(self):
        records = fixture_records().values()
        numeric = [r for r in records if isinstance(r.get("machine_seconds"), (int, float))]
        self.assertTrue(numeric)
        self.assertTrue(any("machine_seconds" not in r for r in records))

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

    # User Story 3: limits and trends.

    def test_pattern_kinds_block_equals_health_kinds(self):
        match = KINDS_BLOCK.search(self.page)
        self.assertIsNotNone(match, "no pattern-kinds JSON block")
        self.assertEqual(json.loads(match.group(1)), list(factory_health.KINDS))

    def test_page_marker_matches_what_health_matches(self):
        # The page's pattern uses only syntax JS and Python read alike (^ $ \x3C \S groups).
        match = PAGE_MARKER.search(self.page)
        self.assertIsNotNone(match, "no MARKER pattern in the page")
        page_marker = re.compile(match.group(1))
        line = "> " + factory_health.marker("builder/large", "tool-errors")
        self.assertEqual(page_marker.match(line).groups(), ("builder/large", "tool-errors"))
        # A who with a space: health never writes or finds it, so the page must not either.
        spaced = "<!-- factory-pattern: two words tool-errors -->"
        self.assertIsNone(factory_health.MARKER_LINE.fullmatch(spaced))
        self.assertIsNone(page_marker.match("> " + spaced))
        # Health looks for the marker quoted in the issue snapshot, so an unquoted line is no marker.
        self.assertIsNone(page_marker.match(factory_health.marker("builder/large", "tool-errors")))

    def test_main_script_holds_no_html_comment_opener(self):
        # "<!--" in an inline script switches the HTML parser's script state and
        # confuses editors; write "<" as "\x3C" in a pattern instead.
        scripts = MAIN_SCRIPT.findall(self.page)
        self.assertEqual(len(scripts), 1)
        self.assertNotIn("<!--", scripts[0])

    def test_page_fetches_limits_json_by_a_relative_path(self):
        self.assertRegex(self.page, r"""\bfetchText\(\s*["'`]limits\.json["'`]\s*\)""")

    def test_page_handles_the_trends_fragment(self):
        self.assertRegex(self.page, r"""["'`]#trends["'`]""")
        self.assertRegex(self.page, r'<a\b[^>]*\bhref="#trends"')
        self.assertRegex(self.page, r"""addEventListener\(\s*["']hashchange["']""")

    def test_phone_width_media_query_has_rules_for_the_new_panels(self):
        block = media_block(self.page, r"max-width:\s*600px")
        self.assertIsNotNone(block, "no 600px media query")
        for name in ("limits", "trends"):
            self.assertRegex(block, r"\." + name + r"[\w-]*[^{]*\{", name)
        self.assertRegex(self.page, r"\.table-wrap\s*\{[^}]*overflow-x:\s*auto")

    def test_board_has_no_totals_strip(self):
        # Issue #192: the board shows no totals across all jobs; the Trends view keeps its sums.
        for gone in ('id="totals"', "Totals across all jobs", "renderTotals",
                     "function totals(", 'show("totals"'):
            self.assertNotIn(gone, self.page)
        for kept in ("function sumGroup(", 'id="limits"', 'id="trends"'):
            self.assertIn(kept, self.page)

    def test_serves_the_fixture_limits_snapshot(self):
        self.assertEqual(json.loads(self.get("limits.json")),
                         json.loads(FIXTURE_LIMITS.read_text(encoding="utf-8")))

    def test_fixture_limits_snapshot_is_blocked_and_out_of_date(self):
        snapshot = json.loads(FIXTURE_LIMITS.read_text(encoding="utf-8"))
        self.assertEqual(set(snapshot), {"updated_at", "short", "long"})
        self.assertRegex(snapshot["updated_at"], LIMITS_TIME)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        windows = [snapshot["short"], snapshot["long"]]
        for window in windows:
            self.assertEqual(set(window), {"name", "used_percentage", "resets_at"})
            self.assertTrue(isinstance(window["name"], str) and window["name"])
            self.assertIsInstance(window["used_percentage"], float)
            self.assertRegex(window["resets_at"], LIMITS_TIME)
        self.assertTrue(any(w["used_percentage"] >= 100 and w["resets_at"] > now for w in windows))
        self.assertTrue(any(w["resets_at"] <= now for w in windows))

    def finished(self):
        return {job_id: r for job_id, r in fixture_records().items()
                if r.get("stage") in ("merged", "rejected")
                and LIMITS_TIME.match(str(r.get("ended_at")))}

    def test_fixtures_have_finished_jobs_in_three_weeks_with_an_empty_week_between(self):
        finished = self.finished().values()
        self.assertEqual({r["stage"] for r in finished}, {"merged", "rejected"})
        weeks = sorted({date.fromisoformat(week_of(r["ended_at"])) for r in finished})
        self.assertGreaterEqual(len(weeks), 3)
        mondays = {weeks[0] + timedelta(weeks=n) for n in range((weeks[-1] - weeks[0]).days // 7 + 1)}
        self.assertTrue(mondays - set(weeks), "no empty week between the oldest and the newest")

    def test_fixtures_have_a_known_and_an_unknown_kind_marker(self):
        markers = fixture_markers()
        finished = self.finished()
        known = [(job_id, who, kind) for job_id, who, kind in markers
                 if kind in factory_health.KINDS and finished.get(job_id, {}).get("stage") == "merged"]
        self.assertTrue(any(str(finished[job_id].get("issue_url", "")).startswith("https://")
                            and str(finished[job_id].get("pr_url", "")).startswith("https://")
                            for job_id, _, _ in known))
        self.assertTrue(any(kind not in factory_health.KINDS for _, _, kind in markers))

    def test_fixtures_have_factory_flaky_counts(self):
        groups = [g for r in fixture_records().values()
                  for g in (r.get("metrics") or {}).get("groups", []) if g.get("name") == "Factory"]
        self.assertTrue(any(g["metrics"].get("flaky passes", 0) > 0 for g in groups))
        self.assertTrue(any(key.startswith("flaky ") for g in groups for key in g.get("breakdown", {})))

    def test_fixtures_have_a_key_first_a_count_then_a_ratio(self):
        kinds = {}
        later_ratio = False
        for record in fixture_records().values():
            for group in (record.get("metrics") or {}).get("groups", []):
                for key, value in group["metrics"].items():
                    kind = "count" if isinstance(value, (int, float)) else "ratio"
                    first = kinds.setdefault((group["name"], key), kind)
                    later_ratio = later_ratio or (first, kind) == ("count", "ratio")
        self.assertTrue(later_ratio)

    def test_fixtures_have_a_job_with_cost_not_measured(self):
        self.assertTrue(any(r.get("cost_usd") == "n/a" for r in fixture_records().values()))

    def test_fixtures_have_markup_in_metric_names_and_a_marker(self):
        groups = [g for r in fixture_records().values() for g in (r.get("metrics") or {}).get("groups", [])]
        self.assertTrue(any(HAZARD.search(g["name"]) for g in groups))
        self.assertTrue(any(HAZARD.search(key) for g in groups for key in g["metrics"]))
        self.assertTrue(any(HAZARD.search(key) for g in groups for key in g.get("breakdown", {})))
        self.assertTrue(any(HAZARD.search(who) and kind in factory_health.KINDS
                            for _, who, kind in fixture_markers()))

    # Dark mode (issue #125).

    def style(self):
        match = STYLE.search(self.page)
        self.assertIsNotNone(match, "no <style> element")
        return match.group(1)

    def palettes(self):
        """The light :root block, the dark block and the system-dark block, as match objects."""
        style = self.style()
        light = LIGHT_ROOT.search(style)
        dark = DARK_ROOT.search(style)
        media = media_block(style, r"prefers-color-scheme:\s*dark")
        self.assertIsNotNone(light, "no light :root block")
        self.assertIsNotNone(dark, "no :root[data-theme=\"dark\"] block")
        self.assertIsNotNone(media, "no prefers-color-scheme: dark media query")
        system = SYSTEM_DARK_ROOT.search(media)
        self.assertIsNotNone(system, "no :root:not([data-theme=\"light\"]) block in the media query")
        return light, dark, media, system

    def test_light_palette_keeps_its_values_and_holds_the_moved_colors(self):
        light, _, _, _ = self.palettes()
        found = declarations(light.group(1))
        self.assertEqual(found.pop("color-scheme"), "light")
        self.assertIn(found.pop("--on-fail"), ("#fff", "#ffffff"))
        expected = dict(LIGHT_PALETTE, **MOVED_COLORS)
        del expected["--on-fail"]
        self.assertEqual(found, expected)

    def test_dark_palette_is_applied_twice_with_the_same_variables(self):
        light, dark, _, system = self.palettes()
        dark_found = declarations(dark.group(1))
        self.assertEqual(dark_found, declarations(system.group(1)))
        self.assertEqual(dark_found.pop("color-scheme"), "dark")
        light_names = set(declarations(light.group(1))) - {"color-scheme"}
        self.assertEqual(set(dark_found), light_names)

    def test_dark_palette_pairs_meet_aa_contrast(self):
        _, dark, _, _ = self.palettes()
        found = declarations(dark.group(1))
        for fore, back in CONTRAST_PAIRS:
            first, second = found[f"--{fore}"], found[f"--{back}"]
            for color in (first, second):
                self.assertRegex(color, r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", f"{fore} on {back}")
            self.assertGreaterEqual(contrast(first, second), 4.5, f"{fore} on {back}")

    def test_style_has_no_color_outside_the_palettes(self):
        style = self.style()
        light, dark, media, _ = self.palettes()
        for text in (light.group(0), dark.group(0), media):
            style = style.replace(text, "", 1)
        found = COLOR.search(style)
        self.assertIsNone(found, found and found.group(0))

    def test_header_has_a_labeled_theme_select(self):
        header = re.search(r'<header class="top" id="top">(.*?)</header>', self.page, re.S)
        self.assertIsNotNone(header, "no header")
        self.assertRegex(header.group(1), r'<label for="theme">Theme</label>')
        select = re.search(r'<select id="theme">(.*?)</select>', header.group(1), re.S)
        self.assertIsNotNone(select, "no theme select in the header")
        options = re.findall(r'<option value="([^"]*)">([^<]*)</option>', select.group(1))
        self.assertEqual(options, [("system", "System"), ("light", "Light"), ("dark", "Dark")])

    def test_main_script_applies_and_stores_the_theme(self):
        script = MAIN_SCRIPT.search(self.page).group(1)
        self.assertIn('"factory-dashboard-theme"', script)
        self.assertRegex(script, r"\blocalStorage\.getItem\(")
        self.assertRegex(script, r"\blocalStorage\.setItem\(")
        self.assertRegex(script, r"\btry\s*\{")
        self.assertRegex(script, r"\.dataset\.theme\b|setAttribute\(\s*[\"']data-theme[\"']")
        self.assertRegex(script, r"removeAttribute\(\s*[\"']data-theme[\"']|delete [\w.]+\.dataset\.theme")

    # Running agents (spec 008 User Story 6, issue #161).

    def snapshot(self, job_id):
        record = fixture_records()[job_id]
        self.assertIsInstance(record.get("running_agents"), dict, job_id)
        return record, record["running_agents"]

    def idle_seconds(self, snapshot, entry):
        taken = datetime.strptime(snapshot["taken_at"], "%Y-%m-%dT%H:%M:%SZ")
        last = datetime.strptime(entry["last_tool_call"] or entry["start"], "%Y-%m-%dT%H:%M:%SZ")
        return (taken - last).total_seconds()

    def test_fixtures_have_a_running_job_that_is_not_stuck(self):
        record, snapshot = self.snapshot("020-show-the-running-agents")
        self.assertEqual(record["stage"], "build")
        self.assertGreaterEqual(snapshot["stuck_after"]["elapsed_seconds"], 3000000000)
        [entry] = snapshot["runs"]
        self.assertEqual((entry["agent"], entry["round"]), ("builder", record["round"]))
        self.assertIsNotNone(entry["last_tool_call"])
        self.assertLess(self.idle_seconds(snapshot, entry), snapshot["stuck_after"]["idle_seconds"])

    def test_fixtures_have_a_review_with_a_stuck_and_a_quiet_reviewer(self):
        record, snapshot = self.snapshot("021-flag-the-stuck-review")
        self.assertEqual(record["stage"], "review")
        stuck, quiet = snapshot["runs"]
        self.assertTrue(stuck["agent"].startswith("reviewer-") and quiet["agent"].startswith("reviewer-"))
        self.assertIsNotNone(stuck["last_tool_call"])
        self.assertGreater(self.idle_seconds(snapshot, stuck), snapshot["stuck_after"]["idle_seconds"])
        self.assertIsNone(quiet["last_tool_call"])
        self.assertEqual([e["name"] for e in snapshot["runs"]], record["next"]["running"])

    def test_no_other_fixture_has_running_agents(self):
        found = sorted(job_id for job_id, record in fixture_records().items() if "running_agents" in record)
        self.assertEqual(found, ["020-show-the-running-agents", "021-flag-the-stuck-review"])

    def test_main_script_holds_the_stuck_label_and_reasons(self):
        script = MAIN_SCRIPT.search(self.page).group(1)
        for text in ("stuck", "stuck: running over", "stuck: no tool call for over",
                     "running_agents", "no tool call yet", "tool call"):
            self.assertIn(text, script)

    # The Trends timeline (spec 017 US3.2, issue #188).

    def timeline_settings(self):
        match = TIMELINE_BLOCK.search(self.page)
        self.assertIsNotNone(match, "no trend-timeline JSON block")
        return json.loads(match.group(1))

    def test_timeline_settings_block(self):
        settings = self.timeline_settings()
        self.assertEqual(settings, TIMELINE_SETTINGS)
        self.assertLessEqual(set(settings["pattern_metrics"]), set(factory_health.KINDS))
        factory = groups_of(fixture_records()["015-speed-up-the-build"])["Factory"]
        for name in settings["pattern_metrics"].values():
            self.assertIn(name, factory)

    def test_fixtures_have_the_timeline_cases(self):
        records = fixture_records()
        jobs = timeline_order(records)
        self.assertTrue(any(r["stage"] == "rejected" for _, r in jobs))
        self.assertTrue(any(kind_of(v) == "ratio" and v[1] == 0
                            for _, r in jobs for metrics in groups_of(r).values() for v in metrics.values()))
        factory = [groups_of(r)["Factory"] for _, r in jobs if "Factory" in groups_of(r)]
        self.assertTrue(any(all(m[key] == 0 for m in factory if key in m)
                            for key in metric_kinds(records)["Factory"]))
        days = {}
        for _, number, _ in fixes(jobs):
            record = next(r for job_id, r in jobs if job_id.startswith(number + "-"))
            days.setdefault(record["ended_at"][:10], set()).add(number)
        self.assertTrue(any(len(numbers) >= 2 for numbers in days.values()))
        ends = [r["ended_at"] for _, r in jobs]
        self.assertGreater(len(ends), len(set(ends)))
        fixture = records["022-stop-the-spec-writer-no-results"]
        self.assertEqual((fixture["stage"], fixture["ended_at"], fixture["cost_usd"], fixture["issue"], fixture["pr"]),
                         ("merged", records["016-stop-the-builder-tool-errors"]["ended_at"], 1.6, 22, 28))

    def test_timeline_reference_order_and_last_n(self):
        jobs = timeline_order(fixture_records())
        numbers = [job_id.split("-", 1)[0] for job_id, _ in jobs]
        self.assertEqual(numbers, ["023", "015", "018", "019", "010", "011", "016", "022", "017"])
        for n in self.timeline_settings()["last"]:
            self.assertEqual(last_n(numbers, n), numbers, n)
        self.assertEqual(last_n(numbers, 3), ["016", "022", "017"])

    def test_timeline_reference_medians(self):
        jobs = timeline_order(fixture_records())
        found = medians(jobs, self.timeline_settings()["median_jobs"])
        expected = [None, 3.40, 2.075, 1.20, 1.55, 1.20, 1.20, 1.60, 1.75]
        self.assertEqual(len(found), len(expected))
        self.assertIsNone(found[0])
        for value, wanted in zip(found[1:], expected[1:]):
            self.assertAlmostEqual(value, wanted)
        self.assertEqual(f"${found[-1]:.2f}", "$1.75")

    def test_timeline_reference_heat_cells(self):
        jobs = timeline_order(fixture_records())
        self.assertEqual(heat_row(jobs, "Factory", "denials", "count"),
                         {"015": (0.5, "1"), "016": (0, None), "022": (1.0, "2")})
        self.assertEqual(heat_row(jobs, "Factory", "no-result", "ratio"),
                         {"015": (0.2, "1/5"), "022": (0.25, "1/4"), "010": (0.0, None), "016": (0.0, None)})
        self.assertEqual(heat_row(jobs, "Factory", "recovered", "ratio")["016"], (None, None))
        self.assertEqual(ratio_total(jobs, "Factory", "no-result"), "2/16 (13%)")

    def test_timeline_reference_zero_line(self):
        records = fixture_records()
        line = zero_line(timeline_order(records), "Factory", metric_kinds(records))
        self.assertEqual(line, "All zero: escapes, abnormal ends, verdict mismatch, looked at nothing")

    def test_timeline_reference_fixes(self):
        jobs = timeline_order(fixture_records())
        self.assertEqual(fixes(jobs), [("F1", "018", "gate-fail"), ("F2", "016", "tool-errors"),
                                       ("F3", "016", "looked-at-nothing"), ("F4", "022", "no-result")])

    def test_main_script_holds_no_color_literal(self):
        script = MAIN_SCRIPT.search(self.page).group(1)
        found = COLOR.search(script)
        self.assertIsNone(found, found and found.group(0))

    def test_heat_steps_meet_aa_contrast_in_both_palettes(self):
        light, dark, _, _ = self.palettes()
        style = self.style()
        fills = {int(step): int(percent) for step, percent in HEAT_FILL.findall(style)}
        labels = {int(step): name for step, name in HEAT_LABEL.findall(style)}
        self.assertEqual(sorted(fills), list(range(1, max(fills) + 1)))
        self.assertEqual(sorted(labels), sorted(fills))
        self.assertEqual(sorted(fills.values()), [fills[step] for step in sorted(fills)], "not light to dark")
        for palette in (declarations(light.group(1)), declarations(dark.group(1))):
            for step, percent in fills.items():
                cell = mix(palette["--accent"], palette["--card"], percent)
                ratio = contrast(cell, palette[f"--{labels[step]}"])
                self.assertGreaterEqual(ratio, 4.5, f"step {step}: {ratio:.2f}")

    def test_main_script_holds_the_timeline_text(self):
        script = MAIN_SCRIPT.search(self.page).group(1)
        for text in ("trend-timeline", "All zero: ", "aria-pressed"):
            self.assertIn(text, script)
        self.assertTrue("ResizeObserver" in script or '"resize"' in script)

    # The Trends Weekly section (spec 017 US3.2, issue #190).

    def test_weekly_reference_axis(self):
        jobs = timeline_order(fixture_records())
        self.assertEqual(weekly_axis(jobs), ["2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"])

    def test_weekly_reference_jobs_split(self):
        jobs = timeline_order(fixture_records())
        self.assertEqual(weekly_split(jobs, "Tests"), {"2026-11-09": (1, 0), "2026-11-30": (0, 1)})
        self.assertEqual(weekly_split(jobs, "Factory"), {"2026-11-09": (1, 0), "2026-11-30": (3, 0)})

    def test_weekly_reference_costs(self):
        jobs = timeline_order(fixture_records())
        self.assertEqual(weekly_costs(jobs, "Tests"), {"2026-11-09": ("$3.40", "$3.40"), "2026-11-30": ("n/a", "n/a")})
        self.assertEqual(weekly_costs(jobs, "Factory")["2026-11-30"], ("$5.60", "$1.87"))

    def test_weekly_reference_ratio_with_a_whole_of_zero(self):
        jobs = timeline_order(fixture_records())
        recovered = weekly_values(jobs, "Factory", "recovered", "ratio")
        self.assertEqual(recovered, {"2026-11-09": [0, 0], "2026-11-30": [1, 1]})
        self.assertEqual(weekly_points(recovered), {"2026-11-30": 1.0})
        no_result = weekly_values(jobs, "Factory", "no-result", "ratio")
        latest = no_result[max(weekly_records(jobs, "Factory"))]
        self.assertEqual(f"{latest[0]}/{latest[1]}", "1/11")

    def test_weekly_reference_segments(self):
        jobs = timeline_order(fixture_records())
        axis = weekly_axis(jobs)
        for group, key, first, second in (("Factory", "no-result", 0.2, 1 / 11), ("Tests", "coverage", 0.7, 0.625)):
            points = weekly_points(weekly_values(jobs, group, key, "ratio"))
            self.assertEqual(points, {"2026-11-09": first, "2026-11-30": second}, key)
            self.assertEqual(weekly_segments(axis, jobs, group, points),
                             [("2026-11-09", "2026-11-30", "dashed")], key)
        points = weekly_points(weekly_values(jobs, "Factory", "recovered", "ratio"))
        self.assertEqual(weekly_segments(axis, jobs, "Factory", points), [])

    def test_weekly_reference_zero_card(self):
        records = fixture_records()
        jobs = timeline_order(records)
        kinds = metric_kinds(records)
        self.assertEqual(weekly_zero(jobs, "Factory", kinds),
                         "All zero: escapes, abnormal ends, verdict mismatch, looked at nothing")
        self.assertEqual(weekly_keys(jobs, "Factory", kinds),
                         ["no-result", "gate fails", "recovered", "changes asked", "denials", "tool errors",
                          "flaky passes"])

    def test_weekly_reference_fix_rules(self):
        records = fixture_records()
        jobs = timeline_order(records)
        rules = weekly_rules(jobs, metric_kinds(records), self.timeline_settings()["pattern_metrics"])
        self.assertEqual(rules, [("F1", "gate fails", "2026-11-23"), ("F2", "tool errors", "2026-11-30"),
                                 ("F4", "no-result", "2026-11-30")])

    def test_main_script_holds_the_weekly_text(self):
        script = MAIN_SCRIPT.search(self.page).group(1)
        for text in ("<h2>Weekly</h2>", "pattern_metrics", "wk-gap", "All zero: ", "jobs finished",
                     "total cost", "average cost"):
            self.assertIn(text, script)
        self.assertRegex(self.style(), r"\.wk-gap\s*\{[^}]*stroke-dasharray")

    def test_weekly_grid_has_rules_at_tablet_and_phone_width(self):
        self.assertRegex(self.page, r"\.wk-grid\s*\{[^}]*repeat\(4,")
        for query, columns in ((r"max-width:\s*900px", r"repeat\(2,"), (r"max-width:\s*600px", r"minmax\(0, 1fr\);")):
            block = media_block(self.page, query)
            self.assertIsNotNone(block, query)
            self.assertRegex(block, r"\.wk-grid\s*\{[^}]*grid-template-columns:\s*" + columns, query)

    # The Done column's groups (spec 017 US1.1, issue #193).

    def test_done_groups_reference_tree(self):
        self.assertEqual(done_groups(fixture_records()), [
            ("2026", "2026, 8 jobs, 2 rejected", [
                ("2026-12", "December 2026, 3 jobs, 1 rejected", [
                    ("2026-12/2026-11-30", "Week of 30 Nov, 3 jobs, 1 rejected", [
                        ("2026-12-02", "Wed 2 Dec, 1 job, 1 rejected", [], ["017"]),
                        ("2026-12-01", "Tue 1 Dec, 2 jobs", [], ["022", "016"]),
                    ], []),
                ], []),
                ("2026-11", "November 2026, 5 jobs, 1 rejected", [
                    ("2026-11/2026-11-30", "Week of 30 Nov, 2 jobs, 1 rejected", [
                        ("2026-11-30", "Mon 30 Nov, 2 jobs, 1 rejected", [], ["011", "010"]),
                    ], []),
                    ("2026-11/2026-11-23", "Week of 23 Nov, 2 jobs", [
                        ("2026-11-26", "Thu 26 Nov, 1 job", [], ["019"]),
                        ("2026-11-25", "Wed 25 Nov, 1 job", [], ["018"]),
                    ], []),
                    ("2026-11/2026-11-09", "Week of 9 Nov, 1 job", [
                        ("2026-11-10", "Tue 10 Nov, 1 job", [], ["015"]),
                    ], []),
                ], []),
            ], []),
            ("2025", "2025, 1 job", [
                ("2025-06", "June 2025, 1 job", [
                    ("2025-06/2025-06-16", "Week of 16 Jun, 1 job", [
                        ("2025-06-18", "Wed 18 Jun, 1 job", [], ["023"]),
                    ], []),
                ], []),
            ], []),
            ("none", "No end date, 1 job, 1 rejected", [], ["024"]),
        ])

    def test_done_groups_default_open_keys(self):
        self.assertEqual(default_open(done_groups(fixture_records())),
                         {"2026", "2026-12", "2026-12/2026-11-30", "2026-12-02"})

    def test_fixtures_cover_the_done_groups(self):
        done = [r for r in fixture_records().values() if r.get("stage") in ("merged", "rejected")]
        dated = [datetime.strptime(r["ended_at"], "%Y-%m-%dT%H:%M:%SZ").date()
                 for r in done if LIMITS_TIME.match(str(r.get("ended_at")))]
        self.assertGreaterEqual(len({d.year for d in dated}), 2)
        self.assertGreaterEqual(len({(d.year, d.month) for d in dated}), 2)
        mondays = {}
        for d in dated:
            mondays.setdefault(d - timedelta(days=d.weekday()), set()).add((d.year, d.month))
        self.assertTrue(any(len(months) >= 2 for months in mondays.values()), "no week in two months")
        self.assertGreaterEqual(len(mondays), 2)
        days = {}
        for d in dated:
            days.setdefault(d - timedelta(days=d.weekday()), set()).add(d)
        self.assertTrue(any(len(found) >= 2 for found in days.values()), "no two days of one week")
        self.assertTrue(any(r["stage"] == "rejected" for r in done))
        self.assertTrue(any(not LIMITS_TIME.match(str(r.get("ended_at"))) for r in done))

    def test_main_script_holds_the_done_groups(self):
        script = MAIN_SCRIPT.search(self.page).group(1)
        for text in ('"factory-dashboard-done-groups"', "<details", "<summary", "data-group", "Expand all",
                     "Collapse all", "No end date", " rejected"):
            self.assertIn(text, script)
        self.assertRegex(script, r"try\s*\{\s*const value = JSON\.parse\(localStorage\.getItem\(")
        self.assertRegex(script, r"try\s*\{\s*localStorage\.setItem\(DONE_GROUPS_KEY")
        self.assertRegex(script, r"""addEventListener\(\s*["']toggle["']""")
        self.assertRegex(script, r'querySelector\("summary"\)\.focus\(')

    def test_done_column_is_unchanged(self):
        done = self.columns()[-1]
        self.assertEqual(done, {"name": "Done", "worker": "nobody: finished", "stages": ["merged", "rejected"]})


if __name__ == "__main__":
    unittest.main()
