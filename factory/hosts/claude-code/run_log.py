"""Claude Code run-log translator (spec 024 US2, FR-006).

Reads the subagent transcripts Claude Code keeps for one project and returns
neutral run records, and finds the main-session transcript with a tool result
that holds a marker line (the orchestrator's own record; the earliest such
result wins). Transcripts are not a documented
interface, so anything the translator can't read leaves that run out with one
warning line.
"""

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

DECLARATIONS = json.loads((Path(__file__).resolve().parent / "adapter.json").read_text(encoding="utf-8"))

SYNTHETIC_MODEL = "<synthetic>"
HANDBACK_TOOLS = {"SubagentHandback"}
PATH_CLASSES = {"read", "search", "edit", "write"}
PATH_KEYS = ("file_path", "notebook_path", "path")
LIMIT_API_ERRORS = {"usage_limit_reached"}
LIMIT_ERRORS = {"rate_limit"}


class Unparseable(Exception):
    """A transcript or its meta file that can't be turned into a record."""


def host_home(env):
    """The host home: the override variable when set, else the default under the user's home."""
    rule = DECLARATIONS["host_home"]
    override = env.get(rule["env"])
    if override:
        return Path(override)
    if os.name == "nt":
        user_home = env.get("USERPROFILE") or env.get("HOME")
    else:
        user_home = env.get("HOME") or env.get("USERPROFILE")
    base = Path(user_home) if user_home else Path.home()
    return base / rule["default"].removeprefix("~/")


def project_key(project_root):
    """The folder name the host uses for a project: its absolute path, non-alphanumerics as '-'."""
    rule = DECLARATIONS["run_records"]["project_key"]
    return re.sub(rule["replace"], rule["with"], os.path.abspath(project_root))


def run_records_dir(project_root, env=None):
    """The folder where the host keeps the project's run records (024 FR-004)."""
    env = os.environ if env is None else env
    rules = DECLARATIONS["run_records"]
    return host_home(env) / rules["folder"].format(project_key=project_key(project_root))


def read_run_log(project_root, env=None):
    """Return (records, warnings) for the project's subagent runs, sorted by start then id."""
    rules = DECLARATIONS["run_records"]
    folder = run_records_dir(project_root, env)
    records, warnings = [], []
    for transcript in sorted(folder.glob(rules["transcripts"])):
        try:
            records.append(_record(transcript, rules))
        except Unparseable as e:
            warnings.append(_warning(transcript, e))
    records.sort(key=lambda r: (r["start"], r["id"]))
    return records, warnings


def read_session(project_root, marker, env=None):
    """Return (record, warnings): of the main sessions with a tool result that has a line equal to
    marker, the one whose such result is earliest (path order on a tie), as a neutral record with
    agent None; record is None when there is none."""
    rules = DECLARATIONS["run_records"]
    folder = run_records_dir(project_root, env)
    found, found_time, warnings = None, None, []
    for transcript in sorted(folder.glob(rules["sessions"])):
        try:
            text = _read(transcript)
            if marker not in text:
                continue
            entries = _parse(text)
            record = _run_record(transcript.stem, None, entries)
        except Unparseable as e:
            warnings.append(_warning(transcript, e))
            continue
        time = _marker_time(entries, marker)
        if time is not None and (found_time is None or time < found_time):
            found, found_time = record, time
    return found, warnings


def _marker_time(entries, marker):
    """The earliest time of a tool result with a line equal to marker, or None. The entries have
    already made a record, so their shape is known to be good."""
    times = [_utc(entry["timestamp"]) for _, entry in entries
             if entry.get("type") == "user" and entry.get("isMeta") is not True
             and isinstance(entry["message"]["content"], list)
             for block in entry["message"]["content"]
             if block["type"] == "tool_result" and marker in _result_lines(block)]
    return min(times, default=None)


def _warning(transcript, error):
    reason = " ".join(str(error).split())
    return f"{transcript}: cannot parse run record: {reason}"


def _record(transcript, rules):
    run_id = transcript.name[len("agent-"):-len(".jsonl")]
    agent = _agent_type(transcript.with_name(rules["meta"].format(id=run_id)))
    return _run_record(run_id, agent, _entries(transcript))


def _run_record(run_id, agent, entries):
    run = _Run()
    for number, entry in entries:
        try:
            run.add(entry)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise Unparseable(f"line {number}: unexpected entry ({type(e).__name__}: {e})") from None
    if not run.times:
        raise Unparseable("no timestamped entries")
    messages = run.messages()
    agents = [m for m in messages if m["role"] == "agent"]
    prompts = [m for m in messages if m["role"] == "prompt"]
    return {
        "id": run_id,
        "agent": agent,
        "finished": bool(agents) and _finished(agents[-1]),
        # The host can write entries, stamped earlier, before the first prompt.
        "start": prompts[0]["time"] if prompts else run.times[0],
        "end": run.times[-1],
        "messages": messages,
    }


def first_prompt(transcript):
    """The text of a transcript's first prompt, wrappers stripped, or None when it has none."""
    run = _Run()
    for number, entry in _entries(Path(transcript)):
        try:
            run.add(entry)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise Unparseable(f"line {number}: unexpected entry ({type(e).__name__}: {e})") from None
        for item in run._items:
            if item.get("role") == "prompt":
                return item["text"]
    return None


def _agent_type(meta):
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Unparseable(f"meta file {meta.name} is missing") from None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise Unparseable(f"meta file {meta.name}: {e}") from None
    agent = data.get("agentType") if isinstance(data, dict) else None
    if not isinstance(agent, str) or not agent:
        raise Unparseable(f"meta file {meta.name} has no agentType")
    return agent


def _entries(transcript):
    return _parse(_read(transcript))


def _read(transcript):
    try:
        return transcript.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Unparseable(str(e)) from None


def _parse(text):
    entries = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            raise Unparseable(f"line {number} is not valid JSON") from None
        if not isinstance(entry, dict):
            raise Unparseable(f"line {number} is not a JSON object")
        entries.append((number, entry))
    return entries


def _finished(message):
    if "error" in message:
        return False
    calls = message["tool_calls"]
    return not calls or any(c["name"] in HANDBACK_TOOLS for c in calls)


def _utc(value):
    if not isinstance(value, str):
        raise TypeError("timestamp is not a string")
    moment = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _text(value):
    if not isinstance(value, str):
        raise TypeError("text is not a string")
    return value


class _Run:
    """Collects one transcript's messages in order, merging repeated assistant entries."""

    def __init__(self):
        self.times = []
        self._items = []
        self._agents = {}

    def add(self, entry):
        if "timestamp" in entry:
            self.times.append(_utc(entry["timestamp"]))
        kind = entry.get("type")
        if kind == "user" and entry.get("isMeta") is not True:
            self._add_user(entry)
        elif kind == "assistant":
            self._add_assistant(entry)

    def _add_user(self, entry):
        time = _utc(entry["timestamp"])
        content = entry["message"]["content"]
        if isinstance(content, str):
            self._add_prompt(entry, content, time)
            return
        texts = []
        for block in content:
            if block["type"] == "text":
                texts.append(_text(block["text"]))
            elif block["type"] == "tool_result":
                self._items.append(_tool_message(block, time))
        if texts:
            self._add_prompt(entry, "\n".join(texts), time)

    def _add_prompt(self, entry, text, time):
        _text(text)
        for prefix in DECLARATIONS["prompt_wrappers"]:
            if text.startswith(prefix):
                text = text[len(prefix):]
                break
        self._items.append({"id": _text(entry["uuid"]), "time": time, "role": "prompt", "text": text})

    def _add_assistant(self, entry):
        message = entry["message"]
        message_id = _text(message["id"])
        agent = self._agents.get(message_id)
        if agent is None:
            model = _text(message["model"])
            agent = {"id": message_id, "time": _utc(entry["timestamp"]), "synthetic": model == SYNTHETIC_MODEL,
                     "model": model, "usage": None, "texts": [], "calls": [], "error": None}
            self._agents[message_id] = agent
            self._items.append(agent)
        if not agent["synthetic"]:
            agent["usage"] = _usage(message["usage"])
        if entry.get("isApiErrorMessage") is True:
            limit = entry.get("apiError") in LIMIT_API_ERRORS or entry.get("error") in LIMIT_ERRORS
            agent["error"] = "limit" if limit else "api-error"
        content = message["content"]
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        for block in content:
            if block["type"] == "text":
                agent["texts"].append(_text(block["text"]))
            elif block["type"] == "tool_use":
                call = _tool_call(block)
                if all(c["id"] != call["id"] for c in agent["calls"]):
                    agent["calls"].append(call)

    def messages(self):
        out = []
        for item in self._items:
            if "role" in item:
                out.append(item)
                continue
            message = {"id": item["id"], "time": item["time"], "role": "agent"}
            if not item["synthetic"]:
                message["model"] = item["model"]
                message["usage"] = item["usage"]
            message["text"] = "\n".join(item["texts"])
            if item["error"]:
                message["error"] = item["error"]
            message["tool_calls"] = item["calls"]
            out.append(message)
        return out


def _usage(usage):
    cache = usage.get("cache_creation")
    if cache is None:
        write_5m, write_1h = usage.get("cache_creation_input_tokens"), 0
    else:
        write_5m, write_1h = cache.get("ephemeral_5m_input_tokens"), cache.get("ephemeral_1h_input_tokens")
    values = {
        "input": usage.get("input_tokens"),
        "output": usage.get("output_tokens"),
        "cache_write_5m": write_5m,
        "cache_write_1h": write_1h,
        "cache_read": usage.get("cache_read_input_tokens"),
    }
    result = {}
    for category in DECLARATIONS["usage_categories"]:
        value = values[category] or 0
        if not isinstance(value, int) or isinstance(value, bool):
            raise TypeError(f"usage {category} is not an integer")
        result[category] = value
    return result


def _tool_call(block):
    name = _text(block["name"])
    tool_class = DECLARATIONS["tool_classes"].get(name)
    call = {"id": _text(block["id"]), "class": tool_class, "name": name}
    tool_input = block.get("input") or {}
    if tool_class in PATH_CLASSES:
        for key in PATH_KEYS:
            if isinstance(tool_input.get(key), str):
                call["path"] = tool_input[key]
                break
    elif tool_class == "shell" and isinstance(tool_input.get("command"), str):
        call["command"] = tool_input["command"]
    return call


def _result_lines(block):
    result = block.get("content")
    if result is None:
        result = ""
    elif isinstance(result, list):
        result = "\n".join(_text(b["text"]) for b in result if b["type"] == "text")
    return _text(result).splitlines()


def _tool_message(block, time):
    call_id = _text(block["tool_use_id"])
    lines = _result_lines(block)
    return {
        "id": call_id,
        "time": time,
        "role": "tool",
        "call_id": call_id,
        "ok": block.get("is_error") is not True,
        "first_line": lines[0] if lines else "",
    }
