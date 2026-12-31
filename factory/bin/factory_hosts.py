"""Host-neutral access to host adapters (spec 024).

An adapter is a folder under factory/hosts/<name>/ holding its declarations in
adapter.json and, when it supports run records (H8), a run_log.py whose
read_run_log(project_root, env) returns (records, warnings), whose
run_records_dir(project_root, env) returns the folder those records come from,
and whose read_session(project_root, marker, env) returns (record, warnings):
the neutral record, with agent None, of the main session (the orchestrator's
own session, never a subagent run) holding a tool result with a line equal to
marker (of several, the one with the earliest such result), or None when there
is none.
When it supports usage-limit data (H9), a limits_status.py whose translate(text)
turns the host's raw limits data into neutral windows, {"short": ..., "long": ...}.
"""

import sys

sys.dont_write_bytecode = True

import importlib.util
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

HOSTS_DIR = Path(__file__).resolve().parent.parent / "hosts"
RUN_RECORDS = "H8"
LIMITS_DATA = "H9"
HEADLESS_RUNS = "H13"
RUN_LOG_MODULE = "run_log"
LIMITS_MODULE = "limits_status"
PROMPT_PLACEHOLDER = "{prompt}"


class HostError(Exception):
    """An adapter that can't be loaded. The message is one line."""


@dataclass
class Adapter:
    name: str
    declarations: dict
    capabilities: frozenset
    read_run_log: object = None
    run_records_dir: object = None
    translate_limits: object = None
    read_session: object = None


@dataclass
class RunLog:
    available: bool
    records: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


@dataclass
class SessionLog:
    available: bool
    record: object = None
    warnings: list = field(default_factory=list)


def load_adapter(name, hosts_dir=HOSTS_DIR):
    """Load the adapter in <hosts_dir>/<name>/."""
    folder = Path(hosts_dir) / name
    try:
        declarations = json.loads((folder / "adapter.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HostError(f"no host adapter named '{name}' in {hosts_dir}") from None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise HostError(f"{folder / 'adapter.json'}: {' '.join(str(e).split())}") from None
    if "short_name" in declarations:
        check_short_name(declarations["short_name"], folder / "adapter.json")
    run_log_module = load_module(folder, RUN_LOG_MODULE)
    limits_module = load_module(folder, LIMITS_MODULE)
    return Adapter(name, declarations, frozenset(declarations.get("capabilities", ())),
                   getattr(run_log_module, "read_run_log", None),
                   getattr(run_log_module, "run_records_dir", None),
                   getattr(limits_module, "translate", None),
                   getattr(run_log_module, "read_session", None))


def load_module(folder, stem):
    """The adapter's module <folder>/<stem>.py, or None when it has none."""
    folder = Path(folder)
    module_file = folder / f"{stem}.py"
    if not module_file.is_file():
        return None
    spec = importlib.util.spec_from_file_location(f"factory_host_{folder.name}_{stem}", module_file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def check_short_name(rule, path):
    """A short_name rule is a regular expression with exactly one capture group."""
    problem = None
    if not isinstance(rule, str):
        problem = f"must be a string, found {json.dumps(rule)}"
    else:
        try:
            groups = re.compile(rule).groups
        except re.error as e:
            problem = f"is not a valid regular expression: {e}"
        else:
            if groups != 1:
                problem = f"must have exactly one capture group, found {groups}"
    if problem:
        raise HostError(" ".join(f"{path}: short_name {problem}".split()))


def short_name(adapter, model_id):
    """The adapter's short name for a host model id; the id unchanged when no rule applies."""
    rule = adapter.declarations.get("short_name")
    if rule is None or not isinstance(model_id, str):
        return model_id
    match = re.match(rule, model_id)
    return match.group(1) if match and match.group(1) else model_id


def run_log(adapter, project_root, env=None):
    """The neutral run log for a project. Without H8, measurement is unavailable, never an error."""
    if RUN_RECORDS not in adapter.capabilities:
        return RunLog(available=False)
    records, warnings = adapter.read_run_log(project_root, env)
    return RunLog(available=True, records=list(records), warnings=list(warnings))


def session_record(adapter, project_root, marker, env=None):
    """The orchestrator session's neutral record found by marker. Without H8, unavailable."""
    if RUN_RECORDS not in adapter.capabilities:
        return SessionLog(available=False)
    record, warnings = adapter.read_session(project_root, marker, env)
    return SessionLog(available=True, record=record, warnings=list(warnings))


def run_records_location(adapter, project_root, env=None):
    """The folder where the host keeps the project's run records, or None without H8."""
    if RUN_RECORDS not in adapter.capabilities:
        return None
    return Path(adapter.run_records_dir(project_root, env))


def limits_windows(adapter, data):
    """The neutral windows for the host's raw limits data, or None without H9."""
    if LIMITS_DATA not in adapter.capabilities:
        return None
    return adapter.translate_limits(data)


def headless_command(adapter, prompt):
    """The adapter's headless command (H13) for a prompt, as an argument list.

    The adapter declares it under "headless": a non-empty array of non-empty
    strings, one of which holds the {prompt} placeholder.
    """
    if HEADLESS_RUNS not in adapter.capabilities:
        raise HostError(f"host {adapter.name} has no headless runs ({HEADLESS_RUNS})")
    words = adapter.declarations.get("headless")
    if (not isinstance(words, list) or not words
            or not all(isinstance(word, str) and word for word in words)
            or not any(PROMPT_PLACEHOLDER in word for word in words)):
        raise HostError(f"host {adapter.name}: headless must be a non-empty array of non-empty "
                        f"strings holding {PROMPT_PLACEHOLDER}, found "
                        f"{json.dumps(words) if 'headless' in adapter.declarations else '(absent)'}")
    return [word.replace(PROMPT_PLACEHOLDER, prompt) for word in words]
