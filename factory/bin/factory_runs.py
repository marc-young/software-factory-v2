"""The Job Ledger's agent-run layer (spec 008), above the job core; factory_ledger.py runs it.

A sync refreshes the record's derived fields (intake, gate, reviews) from the
job's files, and its agent runs and cost_usd from the active host adapter's run log
(spec 008), so it loads the configuration and the adapter. The sync merges one
measured row per run whose first prompt holds "Job folder: <job folder>/", by
run id, into the job's agent-run log agent-runs.json (required file saved on
the first try or recovered, end kind, tool calls, resumes, tool errors,
denials, reply verdict, LOOKED AT, and the run's usage per category, cost,
cache-read ratio, turns, agent definition hash and upstream pin). A row's cost
prices each usage category from prices_usd_per_mtok; a model with tokens and
no price fails the sync. The job's cost_usd is the sum of its rows' costs,
rounded to cents, so rows of expired runs keep counting. Without run records
cost_usd is n/a and metrics_error says so. The sync also appends the reserved
Factory group, counted from those rows and the job's files, after the
project's groups in metrics. Run-record
trouble (adapter warnings, an unreadable log) only adds an "agent runs:" note
to metrics_error; it never fails the sync or blocks a move. The same sync,
and the next-action save, also save a trimmed copy of each finished tied run
whose row fails a per-run health kind (spec 019 US1.4) to runs/<run id>.json
in the job folder, once and never rewritten: its prompts, its agent messages'
metadata and tool calls and its tool results' ok and first_line, with text cut
to the run_copies limits (code defaults), never full tool output. A copy over
the file cap drops trailing messages; one past the file or job cap, an unsafe
run id, a bad run_copies setting or a failed write only adds a "runs:" note
to metrics_error. Only the Ledger writes the copies; no tool executes, sources
or evaluates them.

The same sync and the next-action save also set the job record's
running-agents snapshot, running_agents (spec 008 User Story 6), from the run
log they read: for each name in next.running, in order, the latest unfinished
run tied to the job of that agent (for a reviewer, also of the name's round)
gives an entry {name, agent, round, run, start, tool_calls, last_tool_call},
times cut to the second. With an entry the record gets {taken_at,
stuck_after, runs}; with none, or without run records, running_agents is
removed. stuck_after holds the optional stuck_runs setting's thresholds,
elapsed_seconds (5400) and idle_seconds (900); a bad value falls back to both
defaults and adds a "live:" note last in metrics_error, as does a snapshot
error, which never fails the sync. The live command refreshes only that
snapshot, for the named jobs or every job not in a terminal stage, reading
the run log once, and prints "<id>: <n> running" per job; it runs no metrics
script, forge or git and changes no other field.

The run-start and run-end commands (spec 008 User Story 5) bracket each
/factory run with a run summary, factory/logs/runs/<run id>.json, outside every
job folder. run-start takes the run id from the UTC time (YYYYMMDD-HHMMSS,
then -2, -3, ... when taken), writes the summary with id and start set and
every other key (end, usage, cost_usd, turns, peak_context, note) null, and
prints "RUN <id>"; it needs no configuration, forge or git. run-end sets end,
asks the active adapter for the orchestrator session holding the "RUN <id>"
tool result and sums its agent messages with a model timed within [start,
end]: usage per declared category, turns, peak_context (the largest input-side
sum of one message, every category but output) and cost_usd, priced like
agent-run rows. A missing price keeps the counts with a null cost and the
price error as note; no run records, no record, a warning or a raising read
give null counts and a one-line note. It rewrites the summary and prints
"RUN <id>: cost <c> USD, peak context <p> tokens" (n/a when null). Neither
reads or writes a job file, and no other operation reads the run summaries,
so the orchestrator's cost is never in a job's cost or the summary total.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import factory_config
import factory_hosts
from factory_jobs import (
    BREAKDOWN_KEYS, DECISION, FACTORY_GROUP, FEEDBACK_FILE, TERMINAL, TIME_FORMAT, TOOL,
    VERDICTS, Refusal, UsageError, all_jobs, find_job, first_line, header, is_int, job_lock,
    one_line, project_metrics, read_record, refresh, routed_names, save_record, utc_now,
    write_text,
)


# ---- run cost and tie-in -----------------------------------------------------

NO_RUN_RECORDS = "agent runs: the host provides no run records"


def tied(run, tie):
    """Whether the run's first prompt message contains the job's tie line (008 FR-001)."""
    for message in run.get("messages") or ():
        if message.get("role") == "prompt":
            return tie in (message.get("text") or "")
    return False


def message_cost(job_id, message, categories, prices):
    """One agent message's cost: each declared category's tokens at the model's rate."""
    model = message["model"]
    usage = message.get("usage") or {}
    row = prices.get(model)
    cost = 0.0
    for category in categories:
        tokens = usage.get(category) or 0
        if not tokens:
            continue
        if not isinstance(row, dict):
            raise Refusal(f"{job_id}: no price for model {model} in prices_usd_per_mtok")
        if category not in row:
            raise Refusal(f"{job_id}: no {category} price for model {model} "
                          f"in prices_usd_per_mtok")
        cost += tokens * row[category] / 1_000_000
    return cost


def runs_cost(log, rows):
    """The job's cost_usd: its agent-run rows' costs, rounded to cents (008 FR-002).

    n/a without run records; a row with no numeric cost_usd (saved before rows
    had one) adds 0.
    """
    if not log.available:
        return "n/a"
    total = 0.0
    for row in rows:
        cost = row.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            total += cost
    return round(total, 2)


# ---- agent runs (spec 008 User Story 2) ---------------------------------------

AGENT_RUNS = "agent-runs.json"
REQUIRED_FILES = {"intake": "intake.md", "spec-writer": "spec.md", "builder": "build.md",
                  "approver": DECISION}
REVIEWER_PREFIX = "reviewer-"
LOOKS = ("reviewer-ux", "reviewer-ui")
END_KINDS = ("limit", "api-error")
ROUND_TEXT = re.compile(r"(?:Build round|Review round|Final round:) (\d+)")
REPLY_VERDICT = re.compile(r"VERDICT: (PASS|CHANGES)\b")
LOOKED_AT_LINE = re.compile(r"^LOOKED AT:\s*(.*?)\s*$", re.IGNORECASE)
ROUND_FOLDER = re.compile(r"^round-\d+$")
REVIEW_FILE = re.compile(r"^review-(.+)\.md$")
ERROR_PREFIX = "Error: "
METRICS_ERROR_LIMIT = 200
BREAKDOWN_KEY_LIMIT = 40
PHASES = ("intake", "spec", "build", "gate", "review", "approve")
AGENT_PHASES = {"intake": "intake", "spec-writer": "spec", "builder": "build",
                "approver": "approve"}
GATE_SECONDS = re.compile(r"^- (?:Checks (?:passed|failed)|Rerun \d+): exit -?\d+ "
                          r"after (\d+(?:\.\d+)?) seconds[.:]")
GATE_OUTPUT = "## checks.sh"
AGENT_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
CACHE_READ = "cache_read"
OUTPUT = "output"
STICKY_VERSIONS = ("definition", "upstream")


def file_text(path):
    """The file's UTF-8 text, or None when it is missing or can't be read: metrics never fail."""
    try:
        return Path(path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def looked_at(text):
    """The LOOKED AT header value of a review, or None (header() keys have no spaces)."""
    for line in text.lstrip("﻿").splitlines():
        if not line.strip():
            break
        match = LOOKED_AT_LINE.match(line)
        if match:
            return match.group(1)
    return None


def saved_verdict(path):
    """PASS or CHANGES from a saved review's first line, else None."""
    text = file_text(path)
    return VERDICTS.get(first_line(text)) if text is not None else None


def record_time(value):
    """A run record's ISO 8601 UTC time as an aware datetime, or None."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def file_mtime(path):
    """The file's modification time in UTC, cut to milliseconds, or None when it is missing."""
    try:
        moment = datetime.fromtimestamp(os.stat(path).st_mtime, timezone.utc)
    except (OSError, ValueError, OverflowError):
        return None
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000)


def at_or_before(mtime, value):
    moment = record_time(value)
    return mtime is not None and moment is not None and mtime <= moment


def names_file(path, target):
    """Whether a tool call's path is the target, in forward slashes and the OS's case rule."""
    if not isinstance(path, str):
        return False
    return os.path.normcase(path.replace("\\", "/")) == os.path.normcase(target)


def review_command(job_id, reviewer):
    return re.compile(rf"(?<![\w.-])factory_ledger\.py\s+review\s+{re.escape(job_id)}\s+"
                      rf"{re.escape(reviewer)}(?=\s|$)")


def page_open_command(job_id):
    return re.compile(rf"(?<![\w.-])factory_browse\.py\s+{re.escape(job_id)}\s+builder\s+"
                      rf"open(?=\s|$)")


def page_opens(messages, command):
    """How many successful shell calls match the command; each call counts once (ADR 0208)."""
    succeeded = {message.get("call_id") for message in messages
                 if message.get("role") == "tool" and message.get("ok") is True}
    seen = set()
    for message in messages:
        if message.get("role") != "agent":
            continue
        for call in message.get("tool_calls") or ():
            if not isinstance(call, dict) or call.get("id") not in succeeded:
                continue
            if (call.get("class") == "shell" and isinstance(call.get("command"), str)
                    and command.search(call["command"])):
                seen.add(call["id"])
    return len(seen)


def handbacks(run, messages):
    """The indexes of the run's hand-back messages (ADR 0030 point 3), in order."""
    found = set()
    last_agent = None
    for i, message in enumerate(messages):
        role = message.get("role")
        if role == "agent":
            last_agent = i
        elif role == "prompt":
            if last_agent is not None and not messages[last_agent].get("error"):
                found.add(last_agent)
            last_agent = None
    agents = [i for i, message in enumerate(messages) if message.get("role") == "agent"]
    if run.get("finished") is True and agents and not messages[agents[-1]].get("error"):
        found.add(agents[-1])
    return sorted(found)


def save_evidence(messages, target, command):
    """The indexes of the agent messages holding a successful save of the required file."""
    succeeded = {message.get("call_id") for message in messages
                 if message.get("role") == "tool" and message.get("ok") is True}
    found = []
    for i, message in enumerate(messages):
        if message.get("role") != "agent":
            continue
        for call in message.get("tool_calls") or ():
            if call.get("id") not in succeeded:
                continue
            kind = call.get("class")
            if kind in ("write", "edit") and names_file(call.get("path"), target):
                found.append(i)
            elif (kind == "shell" and command is not None
                  and isinstance(call.get("command"), str) and command.search(call["command"])):
                found.append(i)
    return found


def run_model(agents):
    """The model most of the agent messages used; a tie goes to the first seen."""
    counts = {}
    for message in agents:
        model = message.get("model")
        if model is not None:
            counts[model] = counts.get(model, 0) + 1
    return max(counts, key=counts.get) if counts else None


def run_usage(job_id, priced, categories, prices):
    """The usage, cost_usd and cache_read_ratio fields of a run's messages with a model."""
    usage = dict.fromkeys(categories, 0)
    cost = 0.0
    for message in priced:
        tokens = message.get("usage") or {}
        for category in categories:
            usage[category] += tokens.get(category) or 0
        cost += message_cost(job_id, message, categories, prices)
    ratio = None
    if CACHE_READ in usage:
        inputs = sum(n for category, n in usage.items() if category != OUTPUT)
        ratio = round(usage[CACHE_READ] / inputs, 4) if inputs else None
    return usage, round(cost, 6), ratio


def workspace_root(record):
    """The job record's workspace as a Path, or None unless it is a non-empty absolute path."""
    value = record.get("workspace")
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        return None
    return Path(value)


def definition_hash(workspace, agent_type):
    """The git blob hash of the workspace's factory/agents/<agent>.md, or None."""
    if workspace is None or not isinstance(agent_type, str) or not AGENT_NAME.match(agent_type):
        return None
    try:
        data = (workspace / "factory" / "agents" / f"{agent_type}.md").read_bytes()
    except OSError:
        return None
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def upstream_pin(workspace):
    """The stripped text of the workspace's factory/UPSTREAM, or None."""
    text = file_text(workspace / "factory" / "UPSTREAM") if workspace is not None else None
    if text is None:
        return None
    return text.strip() or None


def is_denial(message, phrases):
    line = message.get("first_line") or ""
    if line.startswith(ERROR_PREFIX):
        line = line[len(ERROR_PREFIX):]
    return any(phrase in line for phrase in phrases)


def span_seconds(start, end):
    """Seconds from start to end, or None when either can't be parsed."""
    begin, finish = record_time(start), record_time(end)
    if begin is None or finish is None:
        return None
    return (finish - begin).total_seconds()


def loop_repeats(messages):
    """How often the run's most-repeated failing call failed (008 FR-023); 0 with none.

    A call's key is its class, name, path and command; a value that is not a
    string counts as absent. Each call id counts once.
    """
    failed = {message.get("call_id") for message in messages
              if message.get("role") == "tool" and message.get("ok") is False}
    seen = set()
    counts = {}
    for message in messages:
        if message.get("role") != "agent":
            continue
        for call in message.get("tool_calls") or ():
            if not isinstance(call, dict):
                continue
            call_id = call.get("id")
            if call_id is None or call_id not in failed or call_id in seen:
                continue
            seen.add(call_id)
            key = tuple(call.get(k) if isinstance(call.get(k), str) else None
                        for k in ("class", "name", "path", "command"))
            counts[key] = counts.get(key, 0) + 1
    return max(counts.values(), default=0)


def run_machine_seconds(run, messages):
    """The run's end minus its start, less its usage-limit waits, to one decimal; at least 0.

    A wait runs from an agent message whose error is limit to the next message.
    """
    total = span_seconds(run.get("start"), run.get("end"))
    if total is None:
        return 0
    for message, following in zip(messages, messages[1:]):
        if message.get("role") == "agent" and message.get("error") == "limit":
            wait = span_seconds(message.get("time"), following.get("time"))
            if wait is not None and wait > 0:
                total -= wait
    return round(total, 1) if total > 0 else 0


def run_row(run, job_dir, phrases, categories, prices, workspace):
    """One agent-run row (008 FR-003, FR-012) for a run tied to the job.

    A model with tokens and no price raises Refusal (008 FR-002); workspace is
    the job's worktree, or None when the record names none.
    """
    job_dir = Path(job_dir)
    job_id = job_dir.name
    folder = job_dir.resolve().as_posix()
    job_header = f"Job: {job_id}. Job folder: {folder}/"
    messages = [m for m in run.get("messages") or () if isinstance(m, dict)]
    prompts = [i for i, m in enumerate(messages) if m.get("role") == "prompt"]
    agents = [m for m in messages if m.get("role") == "agent"]
    tools = [m for m in messages if m.get("role") == "tool"]
    first_prompt = (messages[prompts[0]].get("text") or "") if prompts else ""
    resumes = [i for i in prompts[1:] if (messages[i].get("text") or "").startswith(job_header)]
    match = ROUND_TEXT.search(first_prompt)
    number = int(match.group(1)) if match else None
    agent_type = run.get("agent")
    reviewer = None
    if isinstance(agent_type, str) and agent_type.startswith(REVIEWER_PREFIX):
        reviewer = agent_type[len(REVIEWER_PREFIX):] or None
    if reviewer is not None:
        required = f"round-{number}/review-{reviewer}.md" if number is not None else None
    else:
        required = REQUIRED_FILES.get(agent_type)
    backs = handbacks(run, messages)
    first_try = recovered = None
    if required is not None:
        command = review_command(job_id, reviewer) if reviewer is not None else None
        evidence = save_evidence(messages, f"{folder}/{required}", command)
        mtime = file_mtime(job_dir / required)
        first_try = bool(backs) and (
            any(i <= backs[0] for i in evidence)
            or at_or_before(mtime, messages[backs[0]].get("time")))
        recovered = not first_try and (
            (bool(backs) and any(i > backs[0] for i in evidence))
            or at_or_before(mtime, run.get("end")))
    last_error = agents[-1].get("error") if agents else None
    if last_error in END_KINDS:
        end_kind = last_error
    elif run.get("finished") is not True or any(i > (backs[-1] if backs else -1)
                                                for i in resumes):
        end_kind = "interrupted"
    else:
        end_kind = "handback"
    reply = None
    if reviewer is not None and backs:
        verdicts = REPLY_VERDICT.findall(messages[backs[-1]].get("text") or "")
        reply = verdicts[-1] if verdicts else None
    seen = None
    if agent_type in LOOKS and required is not None:
        text = file_text(job_dir / required)
        seen = looked_at(text) if text is not None else None
    opens = page_opens(messages, page_open_command(job_id)) if agent_type == "builder" else None
    failed = [m for m in tools if m.get("ok") is False]
    priced = [m for m in agents if m.get("model") is not None]
    usage, cost, ratio = run_usage(job_id, priced, categories, prices)
    return {
        "id": run.get("id"),
        "agent": agent_type,
        "model": run_model(agents),
        "round": number,
        "start": run.get("start"),
        "end": run.get("end"),
        "machine_seconds": run_machine_seconds(run, messages),
        "tool_calls": tool_call_count(agents),
        "resumes": len(resumes),
        "required_file": required,
        "file_first_try": first_try,
        "recovered": recovered,
        "end_kind": end_kind,
        "reply_verdict": reply,
        "tool_errors": len(failed),
        "denials": sum(1 for m in failed if is_denial(m, phrases)),
        "loop_repeats": loop_repeats(messages),
        "looked_at": seen,
        "page_opens": opens,
        "usage": usage,
        "cost_usd": cost,
        "cache_read_ratio": ratio,
        "turns": len(priced),
        "definition": definition_hash(workspace, agent_type),
        "upstream": upstream_pin(workspace),
    }


def read_runs(job_dir):
    """The agent-run log's rows, and a note when it exists but can't be read."""
    path = Path(job_dir) / AGENT_RUNS
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return [], ""
    except OSError as e:
        return [], f"agent runs: {AGENT_RUNS}: {e.strerror or e}"
    except (UnicodeDecodeError, ValueError) as e:
        return [], f"agent runs: {AGENT_RUNS}: {e}"
    runs = data.get("runs") if isinstance(data, dict) else None
    if not isinstance(runs, list) or not all(isinstance(row, dict) for row in runs):
        return [], f'agent runs: {AGENT_RUNS}: not {{"runs": [objects]}}'
    return runs, ""


def merge_runs(old, new):
    """The old rows with the new ones merged in by run id.

    Successes stay (sticky), and so do an earlier non-null definition and
    upstream when the fresh row's is null (008 FR-012).
    """
    by_id = {row["id"]: row for row in new}
    merged = []
    for row in old:
        fresh = by_id.get(row.get("id"))
        if fresh is None:
            merged.append(row)
            continue
        for key in STICKY_VERSIONS:
            if fresh.get(key) is None and row.get(key) is not None:
                fresh[key] = row[key]
        if row.get("file_first_try") is True:
            fresh["file_first_try"], fresh["recovered"] = True, False
        elif row.get("recovered") is True and fresh.get("file_first_try") is not True:
            fresh["recovered"] = True
    merged += list(by_id.values())
    return sorted(merged, key=lambda row: (str(row.get("start") or ""), str(row.get("id") or "")))


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def breakdown(counts):
    """Keys cut to 40 characters (equal ones summed), the top 20 by count, ties by key."""
    cut = {}
    for key, n in counts.items():
        if n:
            cut[key[:BREAKDOWN_KEY_LIMIT]] = cut.get(key[:BREAKDOWN_KEY_LIMIT], 0) + n
    top = sorted(cut.items(), key=lambda item: (-item[1], item[0]))[:BREAKDOWN_KEYS]
    return dict(top)


def factory_group(job_dir, rows, adapter):
    """The Factory metrics group (008 FR-006) from the rows and the job's files."""
    job_dir = Path(job_dir)
    counts = {}

    def add(key, n=1):
        counts[key] = counts.get(key, 0) + n

    tried = missed = recovered = abnormal = mismatches = denials = errors = 0
    for row in rows:
        model = row.get("model")
        short = factory_hosts.short_name(adapter, model) if model is not None else "-"
        who = f"{row.get('agent')}/{short}"
        if row.get("required_file") is not None:
            tried += 1
            if row.get("file_first_try") is not True:
                missed += 1
                add(f"no-result {who}")
        if row.get("recovered") is True:
            recovered += 1
            add(f"recovered {who}")
        end_kind = row.get("end_kind")
        if end_kind != "handback":
            abnormal += 1
            add(f"end {end_kind}")
        reply = row.get("reply_verdict")
        required = row.get("required_file")
        if reply in ("PASS", "CHANGES") and isinstance(required, str):
            saved = saved_verdict(job_dir / required)
            if saved is not None and saved != reply:
                mismatches += 1
                add(f"mismatch {who}")
        denials += count(row.get("denials"))
        add(f"denial {who}", count(row.get("denials")))
        errors += count(row.get("tool_errors"))
        add(f"tool error {who}", count(row.get("tool_errors")))
    changes = verdicts = nothing = failed = gated = flaky = 0
    rounds = sorted(p for p in job_dir.glob("round-*") if ROUND_FOLDER.match(p.name) and p.is_dir())
    for folder in rounds:
        for path in sorted(folder.glob("review-*.md")):
            match = REVIEW_FILE.match(path.name)
            if not match:
                continue
            verdict = saved_verdict(path)
            if verdict is not None:
                verdicts += 1
                if verdict == "CHANGES":
                    changes += 1
                    add(f"changes {match.group(1)}")
            if match.group(1) in ("ux", "ui"):
                text = file_text(path)
                seen = looked_at(text) if text is not None else None
                if seen is not None and seen.startswith("nothing"):
                    nothing += 1
        for name in ("checks.md", "merge-checks.md"):
            text = file_text(folder / name)
            if text is None:
                continue
            fields = header(text)
            if name == "checks.md" and fields.get("GATE") in ("PASS", "FAIL"):
                gated += 1
                if fields["GATE"] == "FAIL":
                    failed += 1
            try:
                tests = json.loads(fields.get("FLAKY", ""))
            except ValueError:
                continue
            if isinstance(tests, list) and tests and all(isinstance(t, str) for t in tests):
                flaky += 1
                for test in dict.fromkeys(tests):
                    add(f"flaky {test}")
    try:
        escapes = sum(1 for p in job_dir.iterdir() if FEEDBACK_FILE.match(p.name))
    except OSError:
        escapes = 0
    return {
        "name": FACTORY_GROUP,
        "metrics": {
            "no-result": [missed, tried],
            "recovered": [recovered, missed],
            "abnormal ends": abnormal,
            "changes asked": [changes, verdicts],
            "verdict mismatch": mismatches,
            "denials": denials,
            "tool errors": errors,
            "looked at nothing": nothing,
            "gate fails": [failed, gated],
            "flaky passes": flaky,
            "escapes": escapes,
        },
        "card": ["no-result"],
        "breakdown": breakdown(counts),
    }


def gate_seconds(text):
    """The seconds of a gate record's checks line and rerun lines, before the checks output."""
    seconds = 0.0
    for line in text.splitlines():
        if line.strip() == GATE_OUTPUT:
            break
        match = GATE_SECONDS.match(line)
        if match:
            seconds += float(match.group(1))
    return seconds


def machine_time(job_dir, rows):
    """The job's machine seconds and its seconds per phase, each to one decimal.

    Each row adds its machine_seconds (an older row its end minus its start);
    every round's checks.md and merge-checks.md add their seconds to gate.
    """
    phases = dict.fromkeys(PHASES, 0.0)
    total = 0.0
    for row in rows:
        seconds = row.get("machine_seconds")
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
            seconds = span_seconds(row.get("start"), row.get("end")) or 0.0
        seconds = max(seconds, 0.0)
        total += seconds
        agent = row.get("agent") if isinstance(row.get("agent"), str) else ""
        if agent.startswith(REVIEWER_PREFIX):
            phases["review"] += seconds
        elif agent in AGENT_PHASES:
            phases[AGENT_PHASES[agent]] += seconds
    job_dir = Path(job_dir)
    rounds = sorted(p for p in job_dir.glob("round-*") if ROUND_FOLDER.match(p.name) and p.is_dir())
    for folder in rounds:
        for name in ("checks.md", "merge-checks.md"):
            text = file_text(folder / name)
            if text is not None:
                seconds = gate_seconds(text)
                phases["gate"] += seconds
                total += seconds
    return round(total, 1), {phase: round(seconds, 1) for phase, seconds in phases.items()}


def with_factory_group(metrics, group):
    """The project's groups in their order, without any old Factory group, then the new one."""
    groups = metrics.get("groups") if isinstance(metrics, dict) else None
    groups = groups if isinstance(groups, list) else []
    kept = [g for g in groups if not (isinstance(g, dict) and g.get("name") == FACTORY_GROUP)]
    return {"groups": kept + [group]}


# ---- run copies (spec 008 User Story 4) ----------------------------------------

RUNS_DIR = "runs"
RUN_COPIES = "run_copies"
RUN_COPY_DEFAULTS = {"prompt_chars": 2000, "text_chars": 500, "file_bytes": 65536,
                     "job_bytes": 1048576}
# The code default of health.loop_threshold (019 US1.4); factory_health uses the same constant.
LOOP_THRESHOLD = 5
CUT_MARK = " [cut]"
SAFE_RUN_ID = re.compile(r"[A-Za-z0-9._-]+")
COPY_KEYS = {
    "prompt": ("id", "time", "role", "text"),
    "agent": ("id", "time", "role", "model", "usage", "error", "text", "tool_calls"),
    "tool": ("id", "time", "role", "call_id", "ok", "first_line"),
}
CALL_KEYS = ("id", "class", "name", "path", "command")
HEALTH_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?"
                         r"(?:(Z)|([+-]\d{2}):?(\d{2}))$")


class CopyNote(Exception):
    """A run copy that is not saved. Its message is the runs: note."""


def run_copy_settings(config):
    """The run_copies limits, else the code defaults; CopyNote when the setting is bad."""
    values = dict(RUN_COPY_DEFAULTS)
    if RUN_COPIES not in config:
        return values
    setting = config[RUN_COPIES]
    if not isinstance(setting, dict):
        raise CopyNote(f"runs: {RUN_COPIES} must be an object, found "
                       f"{factory_config.quote(setting)}")
    for key in RUN_COPY_DEFAULTS:
        if key in setting:
            value = setting[key]
            if not is_int(value) or value < 1:
                raise CopyNote(f"runs: {RUN_COPIES}.{key} must be a positive integer, found "
                               f"{factory_config.quote(value)}")
            values[key] = value
    return values


def loop_setting(config):
    """health.loop_threshold, else the code default; CopyNote when the setting is bad."""
    if "health" not in config:
        return LOOP_THRESHOLD
    health = config["health"]
    if not isinstance(health, dict):
        raise CopyNote(f"runs: health must be an object, found {factory_config.quote(health)}")
    value = health.get("loop_threshold", LOOP_THRESHOLD)
    if not is_int(value) or value < 1:
        raise CopyNote(f"runs: health.loop_threshold must be a positive integer, found "
                       f"{factory_config.quote(value)}")
    return value


def health_time(value):
    """A row's start as health reads it (factory_health.parse_time), or None."""
    if not isinstance(value, str):
        return None
    match = HEALTH_TIME.match(value)
    if not match:
        return None
    base, fraction, zulu, hours, minutes = match.groups()
    try:
        moment = datetime.fromisoformat(base + ("+00:00" if zulu else f"{hours}:{minutes}"))
    except ValueError:
        return None
    if fraction:
        moment = moment.replace(microsecond=int(fraction[:6].ljust(6, "0")))
    return moment.astimezone(timezone.utc)


def latest_row(rows):
    """The row with the greatest start; a missing or unparseable start counts as earliest."""
    def key(row):
        moment = health_time(row.get("start"))
        return (moment is not None, moment or datetime.min.replace(tzinfo=timezone.utc))
    return max(rows, key=key)


def fails_a_kind(job_dir, row, loop_threshold):
    """Whether the row fails a per-run kind of 019 US1.4 other than gate-fail and usage-limit.

    loop_threshold is None when no row counts as failing loop.
    """
    required = row.get("required_file")
    if required is not None and row.get("file_first_try") is not True:
        return True
    if row.get("end_kind") not in ("handback", "limit"):
        return True
    reply = row.get("reply_verdict")
    if reply in VERDICTS.values() and isinstance(required, str):
        saved = saved_verdict(job_dir / required)
        if saved is not None and saved != reply:
            return True
    if count(row.get("denials")) >= 1 or count(row.get("tool_errors")) >= 1:
        return True
    repeats = row.get("loop_repeats")
    if loop_threshold is not None and is_int(repeats) and repeats >= loop_threshold:
        return True
    seen = row.get("looked_at")
    return row.get("agent") in LOOKS and isinstance(seen, str) and seen.startswith("nothing")


def failing_rows(job_dir, rows, loop_threshold):
    """The rows that fail a per-run kind, in row order, decided as health decides them.

    loop_threshold is None when the health setting is bad: no row fails loop.
    """
    charged = set()
    for folder in job_dir.glob("round-*"):
        if not (ROUND_FOLDER.match(folder.name) and folder.is_dir()):
            continue
        text = file_text(folder / "checks.md")
        if text is None or header(text).get("GATE") != "FAIL":
            continue
        number = int(folder.name[len("round-"):])
        builders = [r for r in rows if r.get("agent") == "builder" and r.get("round") == number]
        if builders:
            charged.add(id(latest_row(builders)))
    return [row for row in rows
            if id(row) in charged or fails_a_kind(job_dir, row, loop_threshold)]


def cut(value, limit):
    """A string past its limit keeps its first <limit> characters and the cut marker."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + CUT_MARK
    return value


def copy_message(message, limits):
    """One message of a run copy: only the keys of its role, with text cut; None to leave out."""
    keys = COPY_KEYS.get(message.get("role"))
    if keys is None:
        return None
    text_limit = limits["prompt_chars" if message["role"] == "prompt" else "text_chars"]
    copied = {}
    for key in keys:
        if key not in message:
            continue
        value = message[key]
        if key in ("text", "first_line"):
            value = cut(value, text_limit)
        elif key == "tool_calls":
            if not isinstance(value, list):
                continue
            value = [{k: cut(c[k], limits["text_chars"]) for k in CALL_KEYS if k in c}
                     for c in value if isinstance(c, dict)]
        copied[key] = value
    return copied


def copy_text(run, messages, dropped):
    data = {"id": run.get("id"), "agent": run.get("agent"), "start": run.get("start"),
            "end": run.get("end"), "finished": run.get("finished"), "cut_messages": dropped,
            "messages": messages}
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def run_copy(run, limits):
    """The run copy's UTF-8 bytes, cut to the file cap by dropping trailing messages."""
    messages = [m for m in (copy_message(m, limits) for m in run.get("messages") or ()
                            if isinstance(m, dict)) if m is not None]
    data = copy_text(run, messages, 0)
    if len(data) <= limits["file_bytes"]:
        return data
    low, high = 0, len(messages) - 1
    if len(copy_text(run, [], len(messages))) > limits["file_bytes"]:
        raise CopyNote(f"runs: {run.get('id')}: not saved, over the file cap of "
                       f"{limits['file_bytes']} bytes")
    while low < high:
        middle = (low + high + 1) // 2
        if len(copy_text(run, messages[:middle], len(messages) - middle)) <= limits["file_bytes"]:
            low = middle
        else:
            high = middle - 1
    return copy_text(run, messages[:low], len(messages) - low)


def save_run_copy(job_dir, run, limits):
    """Save runs/<id>.json once, atomically; CopyNote when it is not saved."""
    run_id = run.get("id")
    if not (isinstance(run_id, str) and SAFE_RUN_ID.fullmatch(run_id)
            and run_id not in (".", "..")):
        raise CopyNote(f"runs: {run_id}: not a safe file name")
    folder = job_dir / RUNS_DIR
    path = folder / f"{run_id}.json"
    try:
        if os.path.lexists(path):
            return
        data = run_copy(run, limits)
        folder.mkdir(exist_ok=True)
        used = sum(p.stat().st_size for p in folder.glob("*.json") if p.is_file())
        if used + len(data) > limits["job_bytes"]:
            raise CopyNote(f"runs: {run_id}: not saved, over the job cap of "
                           f"{limits['job_bytes']} bytes")
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=f"{run_id}.", suffix=".tmp")
        try:
            with open(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
    except OSError as e:
        raise CopyNote(f"runs: {run_id}: {e.strerror or e}") from None


def save_run_copies(job_dir, rows, records, config):
    """Save a copy of each finished run whose row fails a kind; return the runs: notes."""
    try:
        limits = run_copy_settings(config)
    except CopyNote as e:
        return [str(e)]
    notes = []
    try:
        threshold = loop_setting(config)
    except CopyNote as e:
        notes.append(str(e))
        threshold = None
    by_id = {run.get("id"): run for run in records}
    for row in failing_rows(job_dir, rows, threshold):
        run = by_id.get(row.get("id"))
        if run is None or run.get("finished") is not True:
            continue
        try:
            save_run_copy(job_dir, run, limits)
        except CopyNote as e:
            notes.append(str(e))
        except Exception as e:  # FR-021: a run copy never fails the sync
            notes.append(f"runs: {run.get('id')}: {type(e).__name__}: {e}")
    return notes


# ---- running agents (spec 008 User Story 6) ----------------------------------

RUNNING_AGENTS = "running_agents"
STUCK_RUNS = "stuck_runs"
STUCK_DEFAULTS = {"elapsed_seconds": 5400, "idle_seconds": 900}


def stuck_settings(config):
    """The stuck_runs thresholds and None, or both defaults and the live: note when it is bad."""
    values = dict(STUCK_DEFAULTS)
    if STUCK_RUNS not in config:
        return values, None
    setting = config[STUCK_RUNS]
    if not isinstance(setting, dict):
        return dict(STUCK_DEFAULTS), (f"live: {STUCK_RUNS} must be an object, found "
                                      f"{factory_config.quote(setting)}")
    for key in STUCK_DEFAULTS:
        if key in setting:
            value = setting[key]
            if not is_int(value) or value < 1:
                return dict(STUCK_DEFAULTS), (f"live: {STUCK_RUNS}.{key} must be a positive "
                                              f"integer, found {factory_config.quote(value)}")
            values[key] = value
    return values, None


def second_time(value):
    """A run record's time in UTC as YYYY-MM-DDTHH:MM:SSZ, cut to the second, or None."""
    moment = record_time(value)
    return None if moment is None else moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def tool_call_count(agents):
    """The number of distinct tool-call ids across the agent messages."""
    return len({call.get("id") for m in agents for call in m.get("tool_calls") or ()
                if isinstance(call, dict)})


def prompt_round(run):
    """The round number in the run's first prompt (ROUND_TEXT), or None."""
    for message in run.get("messages") or ():
        if isinstance(message, dict) and message.get("role") == "prompt":
            match = ROUND_TEXT.search(message.get("text") or "")
            return int(match.group(1)) if match else None
    return None


def running_entry(name, agent_type, record, run, start):
    """One running_agents entry for the run the name matched."""
    agents = [m for m in run.get("messages") or ()
              if isinstance(m, dict) and m.get("role") == "agent"]
    last = None
    for message in agents:
        if message.get("tool_calls"):
            last = second_time(message.get("time")) or last
    return {"name": name, "agent": agent_type, "round": record.get("round"),
            "run": run.get("id"), "start": start.astimezone(timezone.utc).strftime(TIME_FORMAT),
            "tool_calls": tool_call_count(agents), "last_tool_call": last}


def running_entries(job_dir, record, log):
    """One entry per name in next.running with an unfinished run tied to the job, in order."""
    job_dir = Path(job_dir)
    state = record.get("next")
    names = state.get("running") if isinstance(state, dict) else None
    if not log.available or not isinstance(names, list):
        return []
    tie = f"Job folder: {job_dir.resolve().as_posix()}/"
    runs = [run for run in log.records
            if isinstance(run, dict) and run.get("finished") is not True and tied(run, tie)]
    pattern = re.compile(rf"^(.+)-{re.escape(job_dir.name)}(?:-r(\d+))?$")
    entries = []
    for name in names:
        match = pattern.match(name) if isinstance(name, str) else None
        if match is None:
            continue
        agent_type, number = match.group(1), match.group(2)
        reviewer = agent_type.startswith(REVIEWER_PREFIX)
        if reviewer and number is None:
            continue
        found = []
        for run in runs:
            start = record_time(run.get("start"))
            if run.get("agent") != agent_type or start is None:
                continue
            if reviewer and prompt_round(run) != int(number):
                continue
            found.append((start, run))
        if found:
            start, run = max(found, key=lambda pair: pair[0])
            entries.append(running_entry(name, agent_type, record, run, start))
    return entries


def set_running_agents(job_dir, record, log, stuck):
    """Set the record's running_agents snapshot, or remove it with no entry; return the count."""
    entries = running_entries(job_dir, record, log)
    if entries:
        record[RUNNING_AGENTS] = {"taken_at": utc_now(), "stuck_after": dict(stuck),
                                  "runs": entries}
    else:
        record.pop(RUNNING_AGENTS, None)
    return len(entries)


def refresh_running_agents(job_dir, record, log, config):
    """Set or clear running_agents; return the entry count and the live: note, or None.

    It never fails: an unexpected error clears the snapshot and becomes the note.
    """
    stuck, note = stuck_settings(config)
    try:
        return set_running_agents(job_dir, record, log, stuck), note
    except Exception as e:  # the snapshot never fails a sync or a next-action save
        record.pop(RUNNING_AGENTS, None)
        return 0, (f"{note}; " if note else "") + one_line(f"live: {type(e).__name__}: {e}")


def agent_runs(job_dir, record, adapter, log, config, groups=None, problem=None):
    """Write the agent-run log and run copies, set metrics and metrics_error (008 FR-003 to
    FR-009 and FR-012 to FR-022).

    Return the rows it used: the merged rows, or the existing log's rows when
    the host has no run records.

    config is the configuration, read for prices_usd_per_mtok, run_copies and
    health.loop_threshold;
    a model with tokens and no price raises Refusal before anything is
    written. groups are the project's validated groups from this sync, None
    for none; problem is the metrics script's failure message, which goes
    first in metrics_error. Other run-record trouble only adds an "agent
    runs:" note and run-copy trouble a "runs:" note after it; neither ever
    fails the sync. It also sets or clears the running_agents snapshot, from
    the same log; a bad stuck_runs setting or a snapshot error adds a "live:"
    note last.
    """
    job_dir = Path(job_dir)
    old, unreadable = read_runs(job_dir)
    notes = []
    rows = old
    if log.available:
        if log.warnings:
            notes.append(f"agent runs: {len(log.warnings)} run record(s) could not be read: "
                         f"{log.warnings[0]}")
        if unreadable:
            notes.append(unreadable)
        tie = f"Job folder: {job_dir.resolve().as_posix()}/"
        phrases = adapter.declarations.get("denial_phrases") or []
        categories = adapter.declarations["usage_categories"]
        workspace = workspace_root(record)
        prices = config.get("prices_usd_per_mtok") or {}
        records = [run for run in log.records if tied(run, tie)]
        new = [run_row(run, job_dir, phrases, categories, prices, workspace)
               for run in records]
        rows = merge_runs(old, new)
        if new and not unreadable:
            text = json.dumps({"runs": rows}, indent=2, ensure_ascii=False) + "\n"
            try:
                write_text(job_dir / AGENT_RUNS, text)
            except Refusal as e:
                notes.append(f"agent runs: {e}")
        notes += save_run_copies(job_dir, rows, records, config)
    project = {"groups": groups} if groups is not None else None
    record["metrics"] = with_factory_group(project, factory_group(job_dir, rows, adapter))
    parts = ([problem] if problem else []) + (notes if log.available else [NO_RUN_RECORDS])
    live = refresh_running_agents(job_dir, record, log, config)[1]
    parts += [live] if live else []
    record["metrics_error"] = one_line("; ".join(parts))[:METRICS_ERROR_LIMIT]
    return rows


def sync(jobs_dir, job, config, adapter, project_root):
    """Sync a job, its cost, its agent runs, its metrics and its machine time under its lock.

    The project's metrics script runs first, outside the lock, so a move never
    waits on it (009 SC-001). Return the saved record, or raise Refusal.
    """
    job_dir = find_job(jobs_dir, job)
    groups, problem = project_metrics(project_root, job_dir)
    with job_lock(job_dir):
        record = refresh(job_dir, read_record(job_dir))
        log = factory_hosts.run_log(adapter, project_root)
        rows = agent_runs(job_dir, record, adapter, log, config, groups, problem)
        record["cost_usd"] = runs_cost(log, rows)
        record["machine_seconds"], record["machine_phases"] = machine_time(job_dir, rows)
        save_record(job_dir, record)
    return job_dir.name, record


def sync_line(job_id, record):
    """<id>: <stage> (round <n>) gate:<gate> <reviewer>:<state> ... (FR-012)."""
    reviews = record.get("reviews")
    reviews = reviews if isinstance(reviews, dict) else {}
    parts = [f"{job_id}: {record.get('stage')} (round {record.get('round', 0)})",
             f"gate:{record.get('gate') or '-'}"]
    parts += [f"{name}:{reviews.get(name) or '-'}" for name in routed_names(record)]
    return " ".join(parts)


def run_sync(jobs_dir, job, shipped_path, local_path, hosts_dir, adapter, out, err):
    """The sync command: the configuration and the adapter's run log, no forge, no git."""
    jobs_dir = Path(jobs_dir)
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if adapter is None:
            adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        job_id, record = sync(jobs_dir, job, config, adapter, jobs_dir.parent.parent)
    except UsageError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except (Refusal, factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    print(sync_line(job_id, record), file=out)
    return 0


def live(jobs_dir, names, config, adapter, project_root):
    """Refresh the running_agents snapshot of the named jobs, or of every unfinished job.

    Every name is resolved before anything is saved. The run log is read once;
    no other record field changes. Return (job id, entry count) pairs in id
    order and the live: note of a bad stuck_runs setting, or None.
    """
    if names:
        folders = {folder.name: folder for folder in (find_job(jobs_dir, n) for n in names)}
        folders = [folders[name] for name in sorted(folders)]
    else:
        folders = [folder for folder in all_jobs(jobs_dir)
                   if read_record(folder).get("stage") not in TERMINAL]
    stuck, note = stuck_settings(config)
    log = factory_hosts.run_log(adapter, project_root)
    counts = []
    for job_dir in folders:
        with job_lock(job_dir):
            record = read_record(job_dir)
            counts.append((job_dir.name, set_running_agents(job_dir, record, log, stuck)))
            save_record(job_dir, record)
    return counts, note


def run_live(jobs_dir, names, shipped_path, local_path, hosts_dir, adapter, out, err):
    """The live command: the configuration and the adapter's run log, no forge, no git."""
    jobs_dir = Path(jobs_dir)
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if adapter is None:
            adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        counts, note = live(jobs_dir, names, config, adapter, jobs_dir.parent.parent)
    except (UsageError, Refusal, factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    if note:
        print(one_line(f"{TOOL}: {note}"), file=err)
    for job_id, count in counts:
        print(f"{job_id}: {count} running", file=out)
    return 0


# ---- run summaries (spec 008 User Story 5) ------------------------------------

RUN_SUMMARY_KEYS = ("id", "start", "end", "usage", "cost_usd", "turns", "peak_context", "note")
RUN_ID_FORMAT = "%Y%m%d-%H%M%S"
RUN_MARKER = "RUN {id}"
NOTE_LIMIT = 200
RUN_NO_RECORD = "orchestrator record: not found"
RUN_NO_RUN_RECORDS = "the host provides no run records"


def run_summaries_dir(jobs_dir):
    """factory/logs/runs/, next to the jobs folder, never inside a job folder."""
    return Path(jobs_dir).parent / "logs" / "runs"


def write_run_summary(path, summary):
    """Write a run summary through a temporary file in its folder and an atomic replace."""
    text = json.dumps({key: summary[key] for key in RUN_SUMMARY_KEYS}, indent=2,
                      ensure_ascii=False) + "\n"
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="run.", suffix=".tmp")
    except OSError as e:
        raise Refusal(one_line(f"{path.parent}: cannot write: {e.strerror or e}")) from None
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError as e:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise Refusal(one_line(f"{path}: cannot save: {e.strerror or e}")) from None


def run_start(jobs_dir, now=None):
    """Write a new run summary with only id and start set. Return the run id."""
    now = datetime.now(timezone.utc) if now is None else now
    folder = run_summaries_dir(jobs_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Refusal(one_line(f"{folder}: cannot create: {e.strerror or e}")) from None
    base = now.strftime(RUN_ID_FORMAT)
    run_id, k = base, 2
    while (folder / f"{run_id}.json").exists():
        run_id, k = f"{base}-{k}", k + 1
    summary = dict.fromkeys(RUN_SUMMARY_KEYS)
    summary.update(id=run_id, start=now.strftime(TIME_FORMAT))
    write_run_summary(folder / f"{run_id}.json", summary)
    return run_id


def read_run_summary(path, run_id):
    """The saved run summary, or raise Refusal naming the run id."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Refusal(f"run {run_id}: no run summary {path.name}") from None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise Refusal(one_line(f"run {run_id}: cannot read {path.name}: {e}")) from None
    if not isinstance(data, dict) or not isinstance(data.get("start"), str):
        raise Refusal(f"run {run_id}: {path.name} is not a run summary with a start")
    return data


def run_window_usage(run_id, record, start, end, categories, prices):
    """(usage, turns, peak_context, cost_usd, note) of the record's agent messages with a model
    timed within [start, end]; a missing price gives a null cost and the price error as note."""
    low, high = record_time(start), record_time(end)
    messages = []
    for message in record.get("messages") or ():
        if message.get("role") != "agent" or message.get("model") is None:
            continue
        moment = record_time(message.get("time"))
        if moment is not None and low is not None and high is not None and low <= moment <= high:
            messages.append(message)
    usage = dict.fromkeys(categories, 0)
    peak = 0
    for message in messages:
        tokens = message.get("usage") or {}
        for category in categories:
            usage[category] += tokens.get(category) or 0
        peak = max(peak, sum(tokens.get(c) or 0 for c in categories if c != OUTPUT))
    try:
        cost = round(sum(message_cost(run_id, m, categories, prices) for m in messages), 6)
    except Refusal as e:
        return usage, len(messages), peak, None, str(e)
    return usage, len(messages), peak, cost, None


def run_end(jobs_dir, run_id, config, adapter, project_root):
    """Recompute and save a run summary from the orchestrator's record. Return the summary."""
    path = run_summaries_dir(jobs_dir) / f"{run_id}.json"
    saved = read_run_summary(path, run_id)
    summary = dict.fromkeys(RUN_SUMMARY_KEYS)
    summary.update(id=run_id, start=saved["start"], end=utc_now())
    note = None
    try:
        log = factory_hosts.session_record(adapter, project_root, RUN_MARKER.format(id=run_id))
    except Exception as e:  # the host's data never fails a run-end
        note = f"orchestrator record: {type(e).__name__}: {e}"
    else:
        if not log.available:
            note = RUN_NO_RUN_RECORDS
        elif log.record is None:
            note = f"orchestrator record: {log.warnings[0]}" if log.warnings else RUN_NO_RECORD
        else:
            usage, turns, peak, cost, note = run_window_usage(
                run_id, log.record, summary["start"], summary["end"],
                adapter.declarations["usage_categories"],
                config.get("prices_usd_per_mtok") or {})
            summary.update(usage=usage, turns=turns, peak_context=peak, cost_usd=cost)
    summary["note"] = None if note is None else one_line(note)[:NOTE_LIMIT]
    write_run_summary(path, summary)
    return summary


def run_end_line(summary):
    """RUN <id>: cost <c> USD, peak context <p> tokens, n/a for a null value."""
    cost, peak = summary["cost_usd"], summary["peak_context"]
    return (f"RUN {summary['id']}: cost {'n/a' if cost is None else f'{cost:.2f}'} USD, "
            f"peak context {'n/a' if peak is None else peak} tokens")


def run_run_start(jobs_dir, out, err):
    """The run-start command: no configuration, no forge, no git, no job file."""
    try:
        run_id = run_start(jobs_dir)
    except Refusal as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    print(RUN_MARKER.format(id=run_id), file=out)
    return 0


def run_run_end(jobs_dir, run_id, shipped_path, local_path, hosts_dir, adapter, out, err):
    """The run-end command: the configuration and the adapter's session read, no forge, no git."""
    if not SAFE_RUN_ID.fullmatch(run_id) or run_id in (".", ".."):
        print(one_line(f"{TOOL}: the run id must match {SAFE_RUN_ID.pattern} and not be . or "
                       f"..; found {run_id!r}"), file=err)
        return 2
    jobs_dir = Path(jobs_dir)
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        read_run_summary(run_summaries_dir(jobs_dir) / f"{run_id}.json", run_id)
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if adapter is None:
            adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        summary = run_end(jobs_dir, run_id, config, adapter, jobs_dir.parent.parent)
    except (Refusal, factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    print(run_end_line(summary), file=out)
    return 0
