"""The OpenTelemetry export: one job as OTLP/JSON trace data (spec 027).

A person runs it by hand for one job, a job id or an issue number:

    python3 -B factory_otel.py <job>

The export is off unless the optional setting `otel_export` is in the merged
configuration. Absent or null, the tool prints `OTEL: off` and exits 0: it
loads no adapter, reads no job file, writes no file and makes no network call.
A string with an http or https scheme, a host and no user info is an endpoint;
any other non-empty string without `://` is a folder, a relative one resolved
against the project root. Any other value is a configuration error.

The tool reads the job's event log, its agent-run log, `stage` from its job
record and each round's gate word, as data only, and builds one job span, one
span per round and one `invoke_agent` span per agent-run row, under the GenAI
semantic conventions pinned at SEMCONV_VERSION. The provider name is the
active adapter's `genai_provider` declaration. Trace and span ids are SHA-256
hashes of the job id, the round number and the run id, so a second export
gives the same bytes.

A folder export writes `<folder>/<job id>.json` through a temporary file in
the folder; an endpoint export posts the same bytes with urllib, a 10-second
timeout and no redirects. The tool writes nothing into the job folder.

Exit codes: 0 off or exported, 1 usage, configuration, adapter, job or output
failure, always one line on stderr.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import hashlib
import http.client
import json
import math
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import factory_config
import factory_hosts
import factory_jobs
import factory_runs

TOOL = "factory_otel"
USAGE = "usage: factory_otel.py <job>"
SETTING = "otel_export"
SEMCONV_VERSION = "1.37.0"
SCHEMA_URL = f"https://opentelemetry.io/schemas/{SEMCONV_VERSION}"
SERVICE = "software-factory"
OPERATION = "invoke_agent"
OUTPUT_CATEGORY = "output"
ERROR_ENDS = ("limit", "api-error", "interrupted")
SPAN_KIND_INTERNAL = 1
STATUS_ERROR = 2
TIMEOUT_SECONDS = 10
GATE_RECORD = "checks.md"
GATE_LINE = re.compile(r"^GATE:\s*(\S+)")
TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?"
                  r"(?:(Z)|([+-])(\d{2}):?(\d{2}))$")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class OtelError(Exception):
    """An export failure. Its message is the one line to print."""


class PostError(Exception):
    """A failed post. Its message is the reason."""


def one_line(text):
    return factory_config.one_line(text)


# ---- the setting -------------------------------------------------------------

def output_target(value, root):
    """("url", url) or ("folder", path) for a set value; raises OtelError otherwise."""
    if isinstance(value, str) and value:
        if "://" not in value:
            path = Path(value)
            return "folder", path if path.is_absolute() else Path(root) / path
        try:
            parts = urllib.parse.urlsplit(value)
            host = parts.hostname
        except ValueError:
            parts = host = None
        if (parts is not None and parts.scheme.lower() in ("http", "https") and host
                and "@" not in parts.netloc):
            return "url", value
    raise OtelError(f"{TOOL}: {SETTING} must be a folder path or an http:// or https:// URL "
                    f"without user info, found {json.dumps(value)}")


# ---- inputs ------------------------------------------------------------------

def unix_nanos(value):
    """An ISO 8601 time with `Z` or an offset as integer nanoseconds since the epoch, or None."""
    match = TIME.match(value) if isinstance(value, str) else None
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(g) for g in match.group(1, 2, 3, 4, 5, 6))
    fraction, zulu, sign, off_hours, off_minutes = match.group(7, 8, 9, 10, 11)
    try:
        offset = timedelta(0) if zulu else timedelta(hours=int(off_hours), minutes=int(off_minutes))
        if sign == "-":
            offset = -offset
        moment = datetime(year, month, day, hour, minute, second, tzinfo=timezone(offset))
    except (ValueError, OverflowError):
        return None
    seconds = (moment - EPOCH) // timedelta(seconds=1)
    return seconds * 1_000_000_000 + int((fraction or "0")[:9].ljust(9, "0"))


def round_of(value):
    """The round number when value is an integer of 1 or more, else None."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def gate_word(job_dir, number):
    """The first word after `GATE:` in round-<number>/checks.md, or None."""
    text = factory_jobs.read_text(Path(job_dir) / f"round-{number}" / GATE_RECORD)
    for line in (text or "").lstrip("﻿").splitlines():
        match = GATE_LINE.match(line)
        if match:
            return match.group(1)
    return None


def kept_runs(job_id, rows, err):
    """The rows with a run id and parseable times, as (row, start, end); one warning per skipped row."""
    kept = []
    for row in rows:
        run_id = row.get("id")
        start, end = unix_nanos(row.get("start")), unix_nanos(row.get("end"))
        if not isinstance(run_id, str) or not run_id:
            reason = "id is not a non-empty string"
        elif start is None:
            reason = f"start {json.dumps(row.get('start'))} does not parse"
        elif end is None:
            reason = f"end {json.dumps(row.get('end'))} does not parse"
        else:
            kept.append((row, start, end))
            continue
        print(one_line(f"{TOOL}: {job_id}: skipped run {json.dumps(run_id)}: {reason}"), file=err)
    return kept


# ---- spans -------------------------------------------------------------------

def hex_hash(text, length):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def trace_id(job_id):
    return hex_hash(f"factory-trace:{job_id}", 32)


def span_id(job_id, part):
    """The span id for `job`, `round:<N>` or `run:<run id>`."""
    return hex_hash(f"factory-span:{job_id}:{part}", 16)


def attribute(key, value):
    """One OTLP/JSON attribute: bool, int, float and str each get their own value type."""
    if isinstance(value, bool):
        typed = {"boolValue": value}
    elif isinstance(value, int):
        typed = {"intValue": str(value)}
    elif isinstance(value, float):
        typed = {"doubleValue": value}
    else:
        typed = {"stringValue": value}
    return {"key": key, "value": typed}


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value):
    return (is_int(value) or isinstance(value, float)) and math.isfinite(value)


def span(job_id, part, parent, name, start, end, attributes, status=None):
    built = {"traceId": trace_id(job_id), "spanId": span_id(job_id, part)}
    if parent is not None:
        built["parentSpanId"] = span_id(job_id, parent)
    built.update(name=name, kind=SPAN_KIND_INTERNAL, startTimeUnixNano=str(start),
                 endTimeUnixNano=str(end), attributes=attributes)
    if status is not None:
        built["status"] = status
    return built


def run_attributes(row, provider):
    """A run span's attributes, each only when its source field has the right type."""
    pairs = [("gen_ai.operation.name", OPERATION), ("gen_ai.provider.name", provider)]
    if isinstance(row.get("agent"), str):
        pairs.append(("gen_ai.agent.name", row["agent"]))
    pairs.append(("gen_ai.agent.id", row["id"]))
    if isinstance(row.get("model"), str):
        pairs.append(("gen_ai.request.model", row["model"]))
    usage = row.get("usage")
    usage = {k: v for k, v in usage.items() if is_int(v)} if isinstance(usage, dict) else {}
    inputs = [v for k, v in usage.items() if k != OUTPUT_CATEGORY]
    if inputs:
        pairs.append(("gen_ai.usage.input_tokens", sum(inputs)))
    if OUTPUT_CATEGORY in usage:
        pairs.append(("gen_ai.usage.output_tokens", usage[OUTPUT_CATEGORY]))
    pairs.extend((f"factory.usage.{k}", v) for k, v in usage.items())
    if round_of(row.get("round")) is not None:
        pairs.append(("factory.round", row["round"]))
    if is_number(row.get("cost_usd")):
        pairs.append(("factory.cost_usd", float(row["cost_usd"])))
    for key in ("turns", "tool_calls"):
        if is_int(row.get(key)):
            pairs.append((f"factory.{key}", row[key]))
    if is_number(row.get("machine_seconds")):
        pairs.append(("factory.machine_seconds", float(row["machine_seconds"])))
    if isinstance(row.get("end_kind"), str):
        pairs.append(("factory.end_kind", row["end_kind"]))
    return [attribute(k, v) for k, v in pairs]


def spans(job_id, job_dir, stage, events, kept, provider):
    """The job span, then each round followed by its run spans, then the runs with no round."""
    times = {}  # round number -> the times of its events and runs
    everything = []
    for event in events:
        moment = unix_nanos(event.get("time"))
        if moment is None:
            continue
        everything.append(moment)
        number = round_of(event.get("round"))
        if number is not None:
            times.setdefault(number, []).append(moment)
    for row, start, end in kept:
        everything.extend((start, end))
        number = round_of(row.get("round"))
        if number is not None:
            times.setdefault(number, []).extend((start, end))
    if not everything:
        raise OtelError(f"{TOOL}: {job_id}: nothing to export")
    job_attributes = [attribute("factory.job.id", job_id)]
    if isinstance(stage, str):
        job_attributes.append(attribute("factory.job.stage", stage))
    built = [span(job_id, "job", None, f"job {job_id}", min(everything), max(everything),
                  job_attributes)]

    def run_span(row, start, end, parent):
        agent = row.get("agent")
        name = f"{OPERATION} {agent}" if isinstance(agent, str) and agent else OPERATION
        status = None
        if row.get("end_kind") in ERROR_ENDS:
            status = {"code": STATUS_ERROR, "message": row["end_kind"]}
        return span(job_id, f"run:{row['id']}", parent, name, start, end,
                    run_attributes(row, provider), status)

    for number in sorted(times):
        round_attributes = [attribute("factory.round", number)]
        gate = gate_word(job_dir, number)
        if gate is not None:
            round_attributes.append(attribute("factory.gate", gate))
        built.append(span(job_id, f"round:{number}", "job", f"round {number}",
                          min(times[number]), max(times[number]), round_attributes))
        built.extend(run_span(row, start, end, f"round:{number}")
                     for row, start, end in kept if round_of(row.get("round")) == number)
    built.extend(run_span(row, start, end, "job")
                 for row, start, end in kept if round_of(row.get("round")) is None)
    return built


def document(span_list):
    """The OTLP/JSON trace document, as UTF-8 bytes with a trailing LF."""
    data = {"resourceSpans": [{
        "resource": {"attributes": [attribute("service.name", SERVICE)]},
        "scopeSpans": [{"scope": {"name": SERVICE}, "schemaUrl": SCHEMA_URL, "spans": span_list}],
    }]}
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


# ---- outputs -----------------------------------------------------------------

def write_folder(job_id, folder, data):
    """Write <folder>/<job id>.json through a temporary file; returns the path."""
    path = Path(folder) / f"{job_id}.json"
    tmp = None
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{job_id}.", suffix=".tmp")
        with open(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError as e:
        if tmp is not None:
            with contextlib.suppress(OSError):
                os.remove(tmp)
        raise OtelError(f"{TOOL}: {job_id}: cannot write {path}: {e.strerror or e}") from None
    return path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, so a 3xx answer is a failure."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urllib_post(url, data):
    """POST data as JSON to url; raises PostError with the reason on any failure."""
    request = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
    except urllib.error.HTTPError as e:
        e.close()
        raise PostError(f"HTTP {e.code} {e.reason}") from None
    except urllib.error.URLError as e:
        raise PostError(str(e.reason)) from None
    except TimeoutError:
        raise PostError("timed out") from None
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise PostError(str(e) or type(e).__name__) from None
    if not 200 <= status <= 299:
        raise PostError(f"HTTP {status}")


# ---- the tool ----------------------------------------------------------------

def export(name, config, jobs_dir, hosts_dir, post, err):
    """Export one job; returns the line to print."""
    root = Path(os.path.abspath(jobs_dir)).parent.parent
    if config.get(SETTING) is None:
        return "OTEL: off"
    kind, target = output_target(config[SETTING], root)
    adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
    provider = adapter.declarations.get("genai_provider")
    if not isinstance(provider, str) or not provider:
        raise OtelError(f"{TOOL}: host {config['host']} declares no genai_provider")
    job_dir = factory_jobs.find_job(jobs_dir, name)
    job_id = job_dir.name
    events, warnings = factory_jobs.read_events(job_dir)
    rows, note = factory_runs.read_runs(job_dir)
    for warning in warnings + ([note] if note else []):
        print(one_line(f"{TOOL}: {job_id}: {warning}"), file=err)
    stage = factory_jobs.read_record(job_dir).get("stage")
    span_list = spans(job_id, job_dir, stage, events, kept_runs(job_id, rows, err), provider)
    data = document(span_list)
    if kind == "folder":
        target = write_folder(job_id, target, data)
    else:
        try:
            post(target, data)
        except PostError as e:
            raise OtelError(f"{TOOL}: {job_id}: post to {target} failed: {e}") from None
    return f"OTEL: {job_id}: {len(span_list)} spans -> {target}"


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         post=None, out=None, err=None):
    argv = sys.argv[1:] if argv is None else argv
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if len(argv) != 1 or not argv[0] or argv[0].startswith("-"):
        print(USAGE, file=err)
        return 1
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    jobs_dir = factory_jobs.JOBS_DIR if jobs_dir is None else jobs_dir
    post = urllib_post if post is None else post
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        line = export(argv[0], config, jobs_dir, hosts_dir, post, err)
    except (OtelError, factory_jobs.UsageError, factory_jobs.Refusal,
            factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    print(line, file=out)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
