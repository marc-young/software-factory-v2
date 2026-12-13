"""The host adapter conformance suite (spec 024 User Story 5, ADR 0056).

It runs against every adapter folder in factory/hosts/ and against the
test-only fixture adapters in tests/fixtures/hosts/. For each adapter it checks
its declarations (FR-003, FR-004), its render of the shared fixture
definitions (tests/fixtures/definitions/) with neutral model names, its run-log
and session cases (H8) and its limits cases (H9). Host-format fixtures are read only from
each adapter's own tests/fixtures/ folder, and every run uses a temporary hosts
folder, host home, project and target. A new adapter must pass this suite.

Each check returns its problems, one line each, naming the adapter and the key
or case, so the tests that break a copy of the shipped adapter can assert them.
"""

import sys

sys.dont_write_bytecode = True

import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_hosts
import factory_render

HOSTS_DIR = factory_hosts.HOSTS_DIR
FIXTURE_HOSTS_DIR = ROOT / "tests" / "fixtures" / "hosts"
DEFINITIONS = ROOT / "tests" / "fixtures" / "definitions"
SHIPPED_CONFIG = ROOT / "factory" / "config.json"
FIXTURES = Path("tests") / "fixtures"
RENDER_FIXTURES = FIXTURES / "render"
LIMITS_FIXTURES = FIXTURES / "limits-status"
EXPECTED_SUFFIX = ".expected.json"

NEUTRAL_MODELS = {"small": "model-small", "medium": "model-medium", "large": "model-large"}
CAPABILITIES = tuple(f"H{n}" for n in range(1, 14))
REQUIRED_CAPABILITIES = CAPABILITIES[:5]
LIMIT_KEY = "max_concurrent_subagents"
REQUIRED_RUN_LOG_CASES = ("streamed", "synthetic", "wrapped-prompt", "limit-error", "api-error", "bad-json",
                          "two-runs")
SESSION_FIXTURES = FIXTURES / "sessions"
REQUIRED_SESSION_CASES = ("found", "missing", "bad")


def one_line(text):
    return " ".join(str(text).split())


def adapter_folders():
    """Every installed adapter, then every fixture adapter."""
    return [path.parent for hosts in (HOSTS_DIR, FIXTURE_HOSTS_DIR)
            for path in sorted(hosts.glob("*/adapter.json"))]


def load(folder):
    return factory_hosts.load_adapter(folder.name, folder.parent)


def string_list_problem(value, non_empty):
    """Why value isn't a list of unique non-empty strings (non-empty itself when asked), or None."""
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        return f"must be a list of non-empty strings, found {json.dumps(value)}"
    if non_empty and not value:
        return "must not be empty"
    if len(set(value)) != len(value):
        return f"has duplicate entries: {json.dumps(value)}"
    return None


def declaration_problems(folder, definitions_dir=factory_render.DEFINITIONS_DIR):
    """The declaration problems of the adapter in folder (FR-003, FR-004), one line each."""
    folder = Path(folder)
    name = folder.name
    problems = []

    def report(key, text):
        problems.append(one_line(f"{name}: {key}: {text}"))

    try:
        declarations = json.loads((folder / "adapter.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as e:
        report("adapter.json", f"cannot be read: {e}")
        return problems
    if not isinstance(declarations, dict):
        report("adapter.json", "must be a JSON object")
        return problems

    if declarations.get("name") != name:
        report("name", f"must equal the folder name {json.dumps(name)}, found "
                       f"{json.dumps(declarations.get('name'))}")

    capabilities = declarations.get("capabilities")
    if not isinstance(capabilities, list) or not all(isinstance(c, str) for c in capabilities):
        report("capabilities", f"must be a list of capability ids, found {json.dumps(capabilities)}")
        capabilities = []
    unknown = [c for c in capabilities if c not in CAPABILITIES]
    if unknown:
        report("capabilities", f"unknown ids {', '.join(unknown)}; ids are H1 to H13")
    if len(set(capabilities)) != len(capabilities):
        report("capabilities", "has duplicate ids")
    missing = [c for c in REQUIRED_CAPABILITIES if c not in capabilities]
    if missing:
        report("capabilities", f"must include {', '.join(missing)}")
    capabilities = frozenset(capabilities)

    for key, non_empty in (("guide_files", True), ("host_terms", True)):
        problem = string_list_problem(declarations.get(key), non_empty)
        if problem:
            report(key, problem)
    limit = declarations.get(LIMIT_KEY)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        report(LIMIT_KEY, f"must be an integer of 1 or more, found {json.dumps(limit)}")
    categories = declarations.get("usage_categories")
    if (not isinstance(categories, list) or not categories or not all(isinstance(c, str) for c in categories)
            or len(set(categories)) != len(categories)):
        report("usage_categories", f"must be a non-empty list of unique strings, found {json.dumps(categories)}")
    phrases = declarations.get("denial_phrases")
    if not isinstance(phrases, list) or not all(isinstance(p, str) and p for p in phrases):
        report("denial_phrases", f"must be a list of non-empty strings, found {json.dumps(phrases)}")
    provider = declarations.get("genai_provider")
    if not isinstance(provider, str) or not provider:
        report("genai_provider", f"must be a non-empty string, found {json.dumps(provider)}")
    try:
        factory_hosts.check_short_name(declarations.get("short_name"), folder / "adapter.json")
    except factory_hosts.HostError as e:
        report("short_name", e)

    tool_classes = declarations.get("tool_classes")
    if not isinstance(tool_classes, dict) or not tool_classes:
        report("tool_classes", "must be a non-empty object of host tool name to tool class")
    else:
        for tool, tool_class in tool_classes.items():
            if tool_class not in factory_render.TOOL_CLASSES:
                report("tool_classes", f"maps {json.dumps(tool)} to {json.dumps(tool_class)}, not one of "
                                       f"{', '.join(factory_render.TOOL_CLASSES)}")

    adapter = factory_hosts.Adapter(name, declarations, capabilities)
    if factory_hosts.HEADLESS_RUNS in capabilities:
        try:
            factory_hosts.headless_command(adapter, "prompt")
        except factory_hosts.HostError as e:
            report("headless", e)
    if factory_hosts.RUN_RECORDS in capabilities:
        host_home = declarations.get("host_home")
        env = host_home.get("env") if isinstance(host_home, dict) else None
        if not isinstance(env, str) or not env:
            report("host_home.env", f"must be a non-empty string with {factory_hosts.RUN_RECORDS}")
        module = factory_hosts.load_module(folder, factory_hosts.RUN_LOG_MODULE)
        for function in ("read_run_log", "run_records_dir", "read_session"):
            if not callable(getattr(module, function, None)):
                report(f"{factory_hosts.RUN_LOG_MODULE}.py", f"must define {function} with "
                                                             f"{factory_hosts.RUN_RECORDS}")
    if factory_hosts.LIMITS_DATA in capabilities:
        module = factory_hosts.load_module(folder, factory_hosts.LIMITS_MODULE)
        if not callable(getattr(module, "translate", None)):
            report(f"{factory_hosts.LIMITS_MODULE}.py", f"must define translate with {factory_hosts.LIMITS_DATA}")

    try:
        factory_render.Declarations(adapter, folder.parent)
    except factory_render.RenderError as e:
        report("render", e)
    render = declarations.get("render")
    if not isinstance(render, dict):
        return problems
    for key in ("agent_path", "entry_point_path"):
        if not isinstance(render.get(key), str) or "{name}" not in render[key]:
            report(f"render.{key}", "must be a string holding {name}")
    if (factory_render.PERMISSIONS_CAPABILITY in capabilities
            and not isinstance(render.get("permissions_path"), str)):
        report("render.permissions_path", f"must be a string with {factory_render.PERMISSIONS_CAPABILITY}")
    if "permissions_tool_entries" in render:
        entries = render["permissions_tool_entries"]
        if (not isinstance(entries, list) or not entries
                or not all(isinstance(e, str) and e.count("{path}") == 1 for e in entries)
                or len(set(entries)) != len(entries)):
            report("render.permissions_tool_entries", "must be a non-empty list of distinct strings, "
                                                      "each holding {path} exactly once, found "
                                                      f"{json.dumps(entries)}")
    notes = render.get("notes")
    if not isinstance(notes, str) or "{role}" not in notes:
        report("render.notes", "must be a string holding {role}")
    else:
        roles = {path.stem for path in Path(definitions_dir).glob("*.md")}
        pattern = re.compile(re.escape(notes).replace(re.escape("{role}"), "(.+)"))
        for path in sorted(folder.glob(notes.replace("{role}", "*"))):
            match = pattern.fullmatch(path.relative_to(folder).as_posix())
            if match and match.group(1) not in roles:
                report("render.notes", f"{path.relative_to(folder).as_posix()} names no portable "
                                       f"definition {json.dumps(match.group(1))}")
    return problems


def render_problems(folder):
    """Render the shared fixture definitions with the adapter and compare with its expected files."""
    folder = Path(folder)
    name = folder.name
    expected_dir = folder / RENDER_FIXTURES
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        hosts = tmp / "hosts"
        shutil.copytree(folder, hosts / name, ignore=shutil.ignore_patterns("tests"))
        local = tmp / "config.local.json"
        local.write_text(json.dumps({"host": name, "models": NEUTRAL_MODELS}), encoding="utf-8", newline="\n")
        project = tmp / "project"
        project.mkdir()
        target = tmp / "target"
        err = io.StringIO()
        code = factory_render.render(definitions_dir=DEFINITIONS, target=target, local_path=local,
                                     hosts_dir=hosts, project_root=project, out=io.StringIO(), err=err)
        if code != 0:
            return [one_line(f"{name}: render: exit {code}: {err.getvalue()}")]
        problems = []
        if any(project.iterdir()):
            problems.append(f"{name}: render: wrote into the project root")
        rendered = {p.relative_to(target).as_posix(): p for p in target.rglob("*") if p.is_file()}
        expected = {p.relative_to(expected_dir).as_posix(): p for p in expected_dir.rglob("*") if p.is_file()}
        for relative in sorted(set(expected) - set(rendered)):
            problems.append(f"{name}: render: {relative} is expected but not rendered")
        for relative in sorted(set(rendered) - set(expected)):
            problems.append(f"{name}: render: {relative} is rendered but not expected")
        for relative in sorted(set(rendered) & set(expected)):
            if rendered[relative].read_bytes() != expected[relative].read_bytes():
                problems.append(f"{name}: render: {relative} differs from the expected file")
    return problems


def run_log_cases(folder):
    """The adapter's run-log cases: the fixture folders holding an expected.json."""
    return sorted(path.parent.name for path in (Path(folder) / FIXTURES).glob("*/expected.json"))


def missing_run_log_problems(folder):
    cases = run_log_cases(folder)
    return [f"{Path(folder).name}: run log: missing required case {case}"
            for case in REQUIRED_RUN_LOG_CASES if case not in cases]


def run_log_case_problems(folder, case):
    """Copy one case into a temporary host home and compare the neutral run log with expected.json."""
    folder = Path(folder)
    name = folder.name
    adapter = load(folder)
    case_dir = folder / FIXTURES / case
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        project = tmp / "project"
        project.mkdir()
        env = {adapter.declarations["host_home"]["env"]: str(tmp / "home")}
        shutil.copytree(case_dir / "project", factory_hosts.run_records_location(adapter, project, env))
        if (case_dir / "other-project").is_dir():
            shutil.copytree(case_dir / "other-project",
                            factory_hosts.run_records_location(adapter, tmp / "other-project", env))
        log = factory_hosts.run_log(adapter, project, env)
    want = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
    problems = []
    if not log.available:
        problems.append(f"{name}: run log case {case}: the run log is unavailable")
    if log.records != want["records"]:
        problems.append(f"{name}: run log case {case}: the records differ from expected.json")
    if (len(log.warnings) != len(want["warnings"])
            or not all(expected in warning and "\n" not in warning
                       for warning, expected in zip(log.warnings, want["warnings"]))):
        problems.append(one_line(f"{name}: run log case {case}: the warnings {json.dumps(log.warnings)} "
                                 f"don't match expected.json {json.dumps(want['warnings'])}"))
    return problems


def no_run_log_problems(folder):
    """Without H8 the run log is unavailable and has no records."""
    with tempfile.TemporaryDirectory() as tmp:
        log = factory_hosts.run_log(load(Path(folder)), Path(tmp), {})
    if log.available or log.records:
        return [f"{Path(folder).name}: run log: available without {factory_hosts.RUN_RECORDS}"]
    return []


def session_cases(folder):
    """The adapter's session cases: the folders under tests/fixtures/sessions/ holding an expected.json."""
    return sorted(path.parent.name for path in (Path(folder) / SESSION_FIXTURES).glob("*/expected.json"))


def missing_session_problems(folder):
    cases = session_cases(folder)
    return [f"{Path(folder).name}: session: missing required case {case}"
            for case in REQUIRED_SESSION_CASES if case not in cases]


def session_case_problems(folder, case):
    """Copy one session case into a temporary host home and compare the session record with expected.json."""
    folder = Path(folder)
    name = folder.name
    adapter = load(folder)
    case_dir = folder / SESSION_FIXTURES / case
    want = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        project = tmp / "project"
        project.mkdir()
        env = {adapter.declarations["host_home"]["env"]: str(tmp / "home")}
        shutil.copytree(case_dir / "project", factory_hosts.run_records_location(adapter, project, env))
        log = factory_hosts.session_record(adapter, project, want["marker"], env)
    problems = []
    if not log.available:
        problems.append(f"{name}: session case {case}: the session record is unavailable")
    if log.record != want["record"]:
        problems.append(f"{name}: session case {case}: the record differs from expected.json")
    if (len(log.warnings) != len(want["warnings"])
            or not all(expected in warning and "\n" not in warning
                       for warning, expected in zip(log.warnings, want["warnings"]))):
        problems.append(one_line(f"{name}: session case {case}: the warnings {json.dumps(log.warnings)} "
                                 f"don't match expected.json {json.dumps(want['warnings'])}"))
    return problems


def no_session_problems(folder):
    """Without H8 the session record is unavailable and there is no record."""
    with tempfile.TemporaryDirectory() as tmp:
        log = factory_hosts.session_record(load(Path(folder)), Path(tmp), "RUN 20261201-100000", {})
    if log.available or log.record is not None:
        return [f"{Path(folder).name}: session: available without {factory_hosts.RUN_RECORDS}"]
    return []


def limits_cases(folder):
    """The adapter's limits cases: <case>.json raw data next to <case>.expected.json."""
    return sorted(path.name[:-len(".json")] for path in (Path(folder) / LIMITS_FIXTURES).glob("*.json")
                  if not path.name.endswith(EXPECTED_SUFFIX))


def limits_case_problems(folder, case):
    folder = Path(folder)
    name = folder.name
    expected_file = folder / LIMITS_FIXTURES / f"{case}{EXPECTED_SUFFIX}"
    if not expected_file.is_file():
        return [f"{name}: limits case {case}: no {expected_file.name}"]
    raw = (folder / LIMITS_FIXTURES / f"{case}.json").read_text(encoding="utf-8")
    windows = factory_hosts.limits_windows(load(folder), raw)
    if windows != json.loads(expected_file.read_text(encoding="utf-8")):
        return [one_line(f"{name}: limits case {case}: the translation {json.dumps(windows)} differs from "
                         f"{expected_file.name}")]
    return []


def no_limits_problems(folder):
    """Without H9 nothing is translated."""
    if factory_hosts.limits_windows(load(Path(folder)), "{}") is not None:
        return [f"{Path(folder).name}: limits: translated without {factory_hosts.LIMITS_DATA}"]
    return []


def shipped_host():
    return json.loads(SHIPPED_CONFIG.read_text(encoding="utf-8"))["host"]


class ConformanceTest(unittest.TestCase):
    def test_suite_runs_against_the_shipped_and_the_fixture_adapters(self):
        folders = adapter_folders()
        self.assertIn(HOSTS_DIR / shipped_host(), folders)
        self.assertTrue(any(folder.parent == FIXTURE_HOSTS_DIR for folder in folders))

    def test_declarations(self):
        for folder in adapter_folders():
            with self.subTest(adapter=folder.name):
                self.assertEqual(declaration_problems(folder), [])

    def test_render(self):
        for folder in adapter_folders():
            with self.subTest(adapter=folder.name):
                self.assertEqual(render_problems(folder), [])

    def test_run_log(self):
        for folder in adapter_folders():
            if factory_hosts.RUN_RECORDS not in load(folder).capabilities:
                with self.subTest(adapter=folder.name, case="unavailable"):
                    self.assertEqual(no_run_log_problems(folder), [])
                continue
            with self.subTest(adapter=folder.name, case="required cases"):
                self.assertEqual(missing_run_log_problems(folder), [])
            for case in run_log_cases(folder):
                with self.subTest(adapter=folder.name, case=case):
                    self.assertEqual(run_log_case_problems(folder, case), [])

    def test_session(self):
        for folder in adapter_folders():
            if factory_hosts.RUN_RECORDS not in load(folder).capabilities:
                with self.subTest(adapter=folder.name, case="unavailable"):
                    self.assertEqual(no_session_problems(folder), [])
                continue
            with self.subTest(adapter=folder.name, case="required cases"):
                self.assertEqual(missing_session_problems(folder), [])
            for case in session_cases(folder):
                with self.subTest(adapter=folder.name, case=case):
                    self.assertEqual(session_case_problems(folder, case), [])

    def test_limits(self):
        for folder in adapter_folders():
            if factory_hosts.LIMITS_DATA not in load(folder).capabilities:
                with self.subTest(adapter=folder.name, case="nothing translated"):
                    self.assertEqual(no_limits_problems(folder), [])
                continue
            cases = limits_cases(folder)
            with self.subTest(adapter=folder.name, case="cases present"):
                self.assertTrue(cases, f"{folder.name}: limits: no cases in {LIMITS_FIXTURES.as_posix()}")
            for case in cases:
                with self.subTest(adapter=folder.name, case=case):
                    self.assertEqual(limits_case_problems(folder, case), [])


class BrokenAdapterTest(unittest.TestCase):
    """A copy of the shipped adapter, broken once per test, makes the matching check report it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.name = shipped_host()
        self.folder = Path(tmp.name) / "hosts" / self.name
        shutil.copytree(HOSTS_DIR / self.name, self.folder)

    def edit(self, change):
        path = self.folder / "adapter.json"
        declarations = json.loads(path.read_text(encoding="utf-8"))
        change(declarations)
        path.write_text(json.dumps(declarations), encoding="utf-8", newline="\n")

    def assert_reported(self, problems, key):
        self.assertTrue(any(p.startswith(f"{self.name}: ") and key in p for p in problems), problems)

    def test_copy_passes_before_it_is_broken(self):
        self.assertEqual(declaration_problems(self.folder), [])
        self.assertEqual(missing_run_log_problems(self.folder), [])
        self.assertEqual(missing_session_problems(self.folder), [])

    def test_read_session_removed(self):
        path = self.folder / f"{factory_hosts.RUN_LOG_MODULE}.py"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("def read_session(", "def _no_read_session("), encoding="utf-8", newline="\n")
        self.assertEqual(declaration_problems(self.folder),
                         [f"{self.name}: {factory_hosts.RUN_LOG_MODULE}.py: must define read_session with "
                          f"{factory_hosts.RUN_RECORDS}"])

    def test_missing_required_session_case(self):
        for case in REQUIRED_SESSION_CASES:
            with self.subTest(case=case):
                shutil.rmtree(self.folder / SESSION_FIXTURES / case)
                self.assertEqual(missing_session_problems(self.folder),
                                 [f"{self.name}: session: missing required case {case}"])
                shutil.copytree(HOSTS_DIR / self.name / SESSION_FIXTURES / case, self.folder / SESSION_FIXTURES / case)

    def test_expected_session_record_with_one_field_changed(self):
        path = self.folder / SESSION_FIXTURES / "found" / "expected.json"
        self.assertEqual(session_case_problems(self.folder, "found"), [])
        expected = json.loads(path.read_text(encoding="utf-8"))
        expected["record"]["id"] += "-changed"
        path.write_text(json.dumps(expected), encoding="utf-8", newline="\n")
        self.assertEqual(session_case_problems(self.folder, "found"),
                         [f"{self.name}: session case found: the record differs from expected.json"])

    def test_host_terms_removed(self):
        self.edit(lambda d: d.pop("host_terms"))
        self.assert_reported(declaration_problems(self.folder), "host_terms")

    def test_guide_files_empty(self):
        self.edit(lambda d: d.update(guide_files=[]))
        self.assert_reported(declaration_problems(self.folder), "guide_files")

    def test_genai_provider_removed(self):
        self.edit(lambda d: d.pop("genai_provider"))
        self.assert_reported(declaration_problems(self.folder), "genai_provider")

    def test_concurrent_subagent_limit_zero(self):
        self.edit(lambda d: d.update({LIMIT_KEY: 0}))
        self.assert_reported(declaration_problems(self.folder), LIMIT_KEY)

    def test_unknown_capability(self):
        self.edit(lambda d: d["capabilities"].append("H99"))
        self.assert_reported(declaration_problems(self.folder), "capabilities: unknown ids H99")

    def test_permissions_tool_entries_malformed(self):
        for name, value in (("not a list", "x {path}"), ("empty", []), ("non-string", [1]),
                            ("duplicate", ["x {path}", "x {path}"]), ("no path", ["x"]),
                            ("two paths", ["{path} {path}"])):
            with self.subTest(case=name):
                self.edit(lambda d: d["render"].update(permissions_tool_entries=value))
                self.assert_reported(declaration_problems(self.folder), "render.permissions_tool_entries")

    def test_permissions_tool_entries_is_optional(self):
        self.edit(lambda d: d["render"].pop("permissions_tool_entries", None))
        self.assertEqual(declaration_problems(self.folder), [])

    def test_name_differs_from_folder(self):
        self.edit(lambda d: d.update(name="another-host"))
        self.assert_reported(declaration_problems(self.folder), "name: must equal the folder name")

    def test_notes_for_a_role_that_does_not_exist(self):
        notes = self.folder / json.loads((self.folder / "adapter.json").read_text(encoding="utf-8"))[
            "render"]["notes"].format(role="no-such-role")
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("Notes.\n", encoding="utf-8", newline="\n")
        self.assert_reported(declaration_problems(self.folder), "render.notes")
        self.assertTrue(any("no-such-role" in p for p in declaration_problems(self.folder)))

    def test_missing_required_run_log_case(self):
        shutil.rmtree(self.folder / FIXTURES / "streamed")
        self.assertEqual(missing_run_log_problems(self.folder),
                         [f"{self.name}: run log: missing required case streamed"])

    def test_expected_records_with_one_field_changed(self):
        path = self.folder / FIXTURES / "synthetic" / "expected.json"
        self.assertEqual(run_log_case_problems(self.folder, "synthetic"), [])
        expected = json.loads(path.read_text(encoding="utf-8"))
        expected["records"][0]["agent"] += "-changed"
        path.write_text(json.dumps(expected), encoding="utf-8", newline="\n")
        self.assertEqual(run_log_case_problems(self.folder, "synthetic"),
                         [f"{self.name}: run log case synthetic: the records differ from expected.json"])

    def test_limits_expected_file_does_not_match(self):
        case = limits_cases(self.folder)[0]
        path = self.folder / LIMITS_FIXTURES / f"{case}{EXPECTED_SUFFIX}"
        self.assertEqual(limits_case_problems(self.folder, case), [])
        path.write_text(json.dumps({"short": None, "long": {"name": "x", "used_percentage": 1.0,
                                                             "resets_at": "2025-01-01T00:00:00Z"}}),
                        encoding="utf-8", newline="\n")
        problems = limits_case_problems(self.folder, case)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(f"{self.name}: limits case {case}: "), problems)

    def test_render_differs_from_expected(self):
        expected = sorted((self.folder / RENDER_FIXTURES).rglob("*.md"))[0]
        expected.write_bytes(expected.read_bytes() + b"extra\n")
        relative = expected.relative_to(self.folder / RENDER_FIXTURES).as_posix()
        self.assertEqual(render_problems(self.folder),
                         [f"{self.name}: render: {relative} differs from the expected file"])


class SecondAdapterTest(unittest.TestCase):
    """US5.3: a second adapter is a new folder; rendering with it needs no core change."""

    def setUp(self):
        self.fixture = next(folder for folder in adapter_folders() if folder.parent == FIXTURE_HOSTS_DIR)
        self.declarations = json.loads((self.fixture / "adapter.json").read_text(encoding="utf-8"))

    def test_fixture_adapter_is_its_own_host(self):
        shipped = json.loads((HOSTS_DIR / shipped_host() / "adapter.json").read_text(encoding="utf-8"))
        self.assertEqual(self.declarations["capabilities"], list(REQUIRED_CAPABILITIES))
        self.assertFalse({t.casefold() for t in self.declarations["host_terms"]}
                         & {t.casefold() for t in shipped["host_terms"]})
        config = json.loads(SHIPPED_CONFIG.read_text(encoding="utf-8"))
        for model_id, row in config["prices_usd_per_mtok"].items():
            with self.subTest(row=model_id):
                self.assertEqual(sorted(row), sorted(self.declarations["usage_categories"]))

    def test_us5_3_render_with_the_second_adapter_active(self):
        render = self.declarations["render"]
        for definitions in (DEFINITIONS, factory_render.DEFINITIONS_DIR):
            with self.subTest(definitions=definitions.relative_to(ROOT).as_posix()), \
                    tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                hosts = tmp / "hosts"
                for folder in [p.parent for p in sorted(HOSTS_DIR.glob("*/adapter.json"))] + [self.fixture]:
                    shutil.copytree(folder, hosts / folder.name)
                local = tmp / "config.local.json"
                local.write_text(json.dumps({"host": self.fixture.name, "models": NEUTRAL_MODELS}),
                                 encoding="utf-8", newline="\n")
                project = tmp / "project"
                project.mkdir()
                target = tmp / "target"
                err = io.StringIO()
                code = factory_render.render(definitions_dir=definitions, target=target, local_path=local,
                                             hosts_dir=hosts, project_root=project, out=io.StringIO(), err=err)
                self.assertEqual(code, 0, err.getvalue())
                self.assertEqual(list(project.iterdir()), [])
                names = sorted(path.stem for path in definitions.glob("*.md"))
                wanted = sorted((render["entry_point_path"] if name == factory_render.ORCHESTRATOR
                                 else render["agent_path"]).format(name=name) for name in names)
                rendered = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
                self.assertEqual(rendered, wanted)


if __name__ == "__main__":
    unittest.main()
