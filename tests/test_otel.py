"""Tests for the OpenTelemetry export (spec 027).

Every test uses the fixture job in tests/fixtures/otel/, the fixture adapter
in tests/fixtures/hosts/neutral-host, temporary configuration files and
temporary output folders. A post goes to a fake endpoint on 127.0.0.1, never
a real collector. Nothing touches the product's jobs folder or configuration.
"""

import sys

sys.dont_write_bytecode = True

import hashlib
import http.server
import io
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_otel

FIXTURES = ROOT / "tests" / "fixtures" / "otel"
FIXTURE_JOBS = FIXTURES / "jobs"
EXPECTED = FIXTURES / "expected.json"
HOSTS = ROOT / "tests" / "fixtures" / "hosts"
HOST = "neutral-host"
JOB = "042-export-the-widgets"
CONFIG = {
    "host": HOST,
    "models": {"small": "nh-small-1", "medium": "nh-medium-1", "large": "nh-large-1"},
    "protected_paths": [],
}


def sha(text, length):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def attributes(span):
    return {a["key"]: a["value"] for a in span["attributes"]}


class FakeCollector:
    """An http.server on 127.0.0.1 that records each POST and answers with a fixed status."""

    def __init__(self, status=200):
        received = self.received = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                received.append((self.path, self.headers.get("Content-Type"), body))
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1/traces"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class OtelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.root = self.dir / "project"
        self.jobs = self.root / "factory" / "jobs"
        shutil.copytree(FIXTURE_JOBS, self.jobs)
        self.hosts = HOSTS
        self.shipped = self.dir / "config.json"
        self.shipped.write_text(json.dumps(CONFIG), encoding="utf-8")
        self.local = self.dir / "config.local.json"
        self.out_dir = self.dir / "out"
        self.posts = []

    def set_export(self, value):
        self.local.write_text(json.dumps({"otel_export": value}), encoding="utf-8")

    def fake_post(self, url, data):
        self.posts.append((url, data))

    def run_main(self, *argv, post=None):
        out, err = io.StringIO(), io.StringIO()
        code = factory_otel.main(list(argv), jobs_dir=self.jobs, shipped_path=self.shipped,
                                 local_path=self.local, hosts_dir=self.hosts,
                                 post=self.fake_post if post is None else post, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def assert_one_line_failure(self, code, out, err, start):
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith(start), err)
        self.assertNotIn("Traceback", err)

    def export_to_folder(self):
        self.set_export(str(self.out_dir))
        code, out, err = self.run_main(JOB)
        self.assertEqual((code, err), (0, ""))
        path = self.out_dir / f"{JOB}.json"
        self.assertEqual(out, f"OTEL: {JOB}: 7 spans -> {path}\n")
        return path

    def spans(self):
        return json.loads(EXPECTED.read_text(encoding="utf-8"))["resourceSpans"][0]["scopeSpans"][0]

    # ---- the setting -----------------------------------------------------

    def test_absent_setting_is_off(self):
        code, out, err = self.run_main(JOB)
        self.assertEqual((code, out, err), (0, "OTEL: off\n", ""))
        self.assertFalse(self.out_dir.exists())
        self.assertEqual(self.posts, [])

    def test_null_setting_is_off(self):
        self.set_export(None)
        code, out, err = self.run_main(JOB)
        self.assertEqual((code, out, err), (0, "OTEL: off\n", ""))
        self.assertFalse(self.out_dir.exists())
        self.assertEqual(self.posts, [])

    def test_off_reads_no_job(self):
        code, out, _ = self.run_main("999-no-such-job")
        self.assertEqual((code, out), (0, "OTEL: off\n"))

    def test_invalid_settings(self):
        for value in (5, "", "ftp://h", "https://user:pw@h/v1/traces", "https://user@h/",
                      "http:///v1/traces", ["out"]):
            with self.subTest(value=value):
                self.set_export(value)
                code, out, err = self.run_main(JOB)
                self.assert_one_line_failure(code, out, err, "factory_otel: otel_export must be")
                self.assertTrue(err.rstrip("\n").endswith(f"found {json.dumps(value)}"), err)
                self.assertEqual(self.posts, [])

    def test_endpoint_scheme_is_case_insensitive(self):
        self.set_export("HTTPS://collector.example/v1/traces")
        code, out, err = self.run_main(JOB)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"OTEL: {JOB}: 7 spans -> HTTPS://collector.example/v1/traces\n")
        self.assertEqual(self.posts, [("HTTPS://collector.example/v1/traces", EXPECTED.read_bytes())])

    # ---- usage and errors ------------------------------------------------

    def test_wrong_arguments_print_usage(self):
        for argv in ((), (JOB, "extra"), ("--help",)):
            with self.subTest(argv=argv):
                code, out, err = self.run_main(*argv)
                self.assert_one_line_failure(code, out, err, "usage: factory_otel.py <job>")

    def test_unknown_job(self):
        self.set_export(str(self.out_dir))
        code, out, err = self.run_main("999-no-such-job")
        self.assert_one_line_failure(code, out, err, "factory_otel: no job 999-no-such-job")

    def test_job_by_issue_number(self):
        self.set_export(str(self.out_dir))
        code, _, err = self.run_main("42")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.out_dir / f"{JOB}.json").read_bytes(), EXPECTED.read_bytes())

    def test_entry_point_usage_has_no_traceback(self):
        result = subprocess.run([sys.executable, "-B", str(BIN_DIR / "factory_otel.py")],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "usage: factory_otel.py <job>\n")

    def test_missing_genai_provider(self):
        hosts = self.dir / "hosts"
        shutil.copytree(HOSTS / HOST, hosts / HOST)
        path = hosts / HOST / "adapter.json"
        declarations = json.loads(path.read_text(encoding="utf-8"))
        declarations.pop("genai_provider")
        path.write_text(json.dumps(declarations), encoding="utf-8")
        self.hosts = hosts
        self.set_export(str(self.out_dir))
        code, out, err = self.run_main(JOB)
        self.assert_one_line_failure(code, out, err, "factory_otel: host neutral-host declares no genai_provider")
        self.assertFalse(self.out_dir.exists())

    # ---- the export ------------------------------------------------------

    def test_folder_export_equals_expected_and_is_stable(self):
        path = self.export_to_folder()
        first = path.read_bytes()
        self.assertEqual(first, EXPECTED.read_bytes())
        self.export_to_folder()
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(sorted(p.name for p in self.out_dir.iterdir()), [f"{JOB}.json"])

    def test_relative_folder_is_under_the_project_root(self):
        self.set_export("telemetry/traces")
        code, out, err = self.run_main(JOB)
        path = self.root / "telemetry" / "traces" / f"{JOB}.json"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"OTEL: {JOB}: 7 spans -> {path}\n")
        self.assertEqual(path.read_bytes(), EXPECTED.read_bytes())

    def test_export_writes_nothing_into_the_job_folder(self):
        before = sorted(p.relative_to(self.jobs) for p in self.jobs.rglob("*"))
        self.export_to_folder()
        self.assertEqual(sorted(p.relative_to(self.jobs) for p in self.jobs.rglob("*")), before)

    def test_span_tree_and_ids(self):
        scope = self.spans()
        self.assertEqual(scope["schemaUrl"], "https://opentelemetry.io/schemas/1.37.0")
        spans = scope["spans"]
        trace = sha(f"factory-trace:{JOB}", 32)
        job_id = sha(f"factory-span:{JOB}:job", 16)
        round_ids = {n: sha(f"factory-span:{JOB}:round:{n}", 16) for n in (1, 2)}
        self.assertTrue(all(s["traceId"] == trace for s in spans))
        self.assertTrue(all(s["kind"] == 1 for s in spans))
        by_name = {}
        for s in spans:
            by_name.setdefault(s["name"], []).append(s)

        job = by_name[f"job {JOB}"]
        self.assertEqual(len(job), 1)
        self.assertNotIn("parentSpanId", job[0])
        self.assertEqual(job[0]["spanId"], job_id)
        self.assertEqual(attributes(job[0])["factory.job.stage"], {"stringValue": "review"})
        for number in (1, 2):
            (round_span,) = by_name[f"round {number}"]
            self.assertEqual(round_span["spanId"], round_ids[number])
            self.assertEqual(round_span["parentSpanId"], job_id)
        self.assertEqual(attributes(by_name["round 1"][0])["factory.gate"], {"stringValue": "FAIL"})
        self.assertNotIn("factory.gate", attributes(by_name["round 2"][0]))
        self.assertNotIn("round 3", by_name)

        rows = json.loads((FIXTURE_JOBS / JOB / "agent-runs.json").read_text(encoding="utf-8"))["runs"]
        runs = [s for s in spans if s["name"].startswith("invoke_agent ")]
        self.assertEqual(len(runs), len(rows))
        by_run = {attributes(s)["gen_ai.agent.id"]["stringValue"]: s for s in runs}
        for row in rows:
            run = by_run[row["id"]]
            self.assertEqual(run["name"], f"invoke_agent {row['agent']}")
            self.assertEqual(run["spanId"], sha(f"factory-span:{JOB}:run:{row['id']}", 16))
            parent = job_id if row["round"] is None else round_ids[row["round"]]
            self.assertEqual(run["parentSpanId"], parent)
            values = attributes(run)
            self.assertEqual(values["gen_ai.operation.name"], {"stringValue": "invoke_agent"})
            self.assertEqual(values["gen_ai.provider.name"], {"stringValue": "neutral-provider"})
            if row["end_kind"] == "limit":
                self.assertEqual(run["status"], {"code": 2, "message": "limit"})
            else:
                self.assertNotIn("status", run)
        old = attributes(by_run["run-reviewer-code-1"])
        for key in ("gen_ai.request.model", "gen_ai.usage.input_tokens", "factory.cost_usd"):
            self.assertNotIn(key, old)
        builder = attributes(by_run["run-builder-1"])
        self.assertEqual(builder["gen_ai.usage.input_tokens"], {"intValue": "2090100"})
        self.assertEqual(builder["gen_ai.usage.output_tokens"], {"intValue": "30000"})
        self.assertEqual(builder["factory.cost_usd"], {"doubleValue": 3.0})

    def test_span_order(self):
        names = [(s["name"], attributes(s).get("gen_ai.agent.id")) for s in self.spans()["spans"]]
        self.assertEqual(names, [
            (f"job {JOB}", None),
            ("round 1", None),
            ("invoke_agent builder", {"stringValue": "run-builder-1"}),
            ("invoke_agent builder", {"stringValue": "run-builder-2"}),
            ("round 2", None),
            ("invoke_agent reviewer-code", {"stringValue": "run-reviewer-code-1"}),
            ("invoke_agent intake", {"stringValue": "run-intake-1"}),
        ])

    def test_times_are_utc_nanoseconds(self):
        self.assertEqual(factory_otel.unix_nanos("1970-01-01T00:00:01Z"), 1_000_000_000)
        self.assertEqual(factory_otel.unix_nanos("1970-01-01T01:00:01.5+01:00"), 1_500_000_000)
        self.assertEqual(factory_otel.unix_nanos("1970-01-01T00:00:00.123456789123Z"), 123_456_789)
        self.assertEqual(factory_otel.unix_nanos("1969-12-31T19:00:00-0500"), 0)
        for value in ("2026-12-01", "2026-13-01T00:00:00Z", "2026-12-01T00:00:00", None, 5):
            with self.subTest(value=value):
                self.assertIsNone(factory_otel.unix_nanos(value))

    def test_row_without_parseable_times_is_skipped(self):
        path = self.jobs / JOB / "agent-runs.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["runs"].append({"id": "run-broken", "agent": "builder", "round": 2,
                             "start": "yesterday", "end": "2026-12-01T10:00:00Z"})
        path.write_text(json.dumps(data), encoding="utf-8")
        self.set_export(str(self.out_dir))
        code, out, err = self.run_main(JOB)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"OTEL: {JOB}: 7 spans -> {self.out_dir / f'{JOB}.json'}\n")
        self.assertEqual(err.splitlines(), [
            f'factory_otel: {JOB}: skipped run "run-broken": start "yesterday" does not parse'])
        self.assertEqual((self.out_dir / f"{JOB}.json").read_bytes(), EXPECTED.read_bytes())

    def test_row_without_id_is_skipped(self):
        path = self.jobs / JOB / "agent-runs.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["runs"].append({"agent": "builder", "round": 2,
                             "start": "2026-12-01T10:00:00Z", "end": "2026-12-01T10:01:00Z"})
        path.write_text(json.dumps(data), encoding="utf-8")
        self.set_export(str(self.out_dir))
        code, _, err = self.run_main(JOB)
        self.assertEqual(code, 0)
        self.assertEqual(err.splitlines(), [
            f"factory_otel: {JOB}: skipped run null: id is not a non-empty string"])

    def test_nothing_to_export(self):
        folder = self.jobs / "043-empty-job"
        folder.mkdir()
        (folder / "job.json").write_text(json.dumps({"id": "043-empty-job", "issue": 43, "stage": "intake"}),
                                         encoding="utf-8")
        self.set_export(str(self.out_dir))
        code, out, err = self.run_main("043-empty-job")
        self.assert_one_line_failure(code, out, err, "factory_otel: 043-empty-job: nothing to export")
        self.assertFalse(self.out_dir.exists())

    def test_failed_folder_write_leaves_no_temporary_file(self):
        (self.out_dir / f"{JOB}.json").mkdir(parents=True)  # a folder where the file goes
        self.set_export(str(self.out_dir))
        code, out, err = self.run_main(JOB)
        self.assert_one_line_failure(
            code, out, err, f"factory_otel: {JOB}: cannot write {self.out_dir / f'{JOB}.json'}: ")
        self.assertEqual([p.name for p in self.out_dir.iterdir()], [f"{JOB}.json"])

    # ---- the endpoint ----------------------------------------------------

    def test_post_to_a_local_endpoint(self):
        collector = FakeCollector()
        self.addCleanup(collector.close)
        self.set_export(collector.url)
        code, out, err = self.run_main(JOB, post=factory_otel.urllib_post)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"OTEL: {JOB}: 7 spans -> {collector.url}\n")
        self.assertEqual(collector.received, [("/v1/traces", "application/json", EXPECTED.read_bytes())])
        self.assertFalse(self.out_dir.exists())

    def test_endpoint_answers_500(self):
        collector = FakeCollector(status=500)
        self.addCleanup(collector.close)
        self.set_export(collector.url)
        code, out, err = self.run_main(JOB, post=factory_otel.urllib_post)
        self.assert_one_line_failure(code, out, err, f"factory_otel: {JOB}: post to {collector.url} failed: HTTP 500")
        self.assertEqual(len(collector.received), 1)

    def test_endpoint_redirect_is_a_failure(self):
        collector = FakeCollector(status=307)
        self.addCleanup(collector.close)
        self.set_export(collector.url)
        code, out, err = self.run_main(JOB, post=factory_otel.urllib_post)
        self.assert_one_line_failure(code, out, err, f"factory_otel: {JOB}: post to {collector.url} failed: HTTP 307")

    def test_endpoint_refuses_the_connection(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        url = f"http://127.0.0.1:{port}/v1/traces"
        self.set_export(url)
        code, out, err = self.run_main(JOB, post=factory_otel.urllib_post)
        self.assert_one_line_failure(code, out, err, f"factory_otel: {JOB}: post to {url} failed: ")


if __name__ == "__main__":
    unittest.main()
