"""Host-neutral access to host adapters (spec 024).

An adapter is a folder under factory/hosts/<name>/ holding its declarations in
adapter.json and, when it supports run records (H8), a run_log.py whose
read_run_log(project_root, env) returns (records, warnings).
"""

import sys

sys.dont_write_bytecode = True

import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path

HOSTS_DIR = Path(__file__).resolve().parent.parent / "hosts"
RUN_RECORDS = "H8"


class HostError(Exception):
    """An adapter that can't be loaded. The message is one line."""


@dataclass
class Adapter:
    name: str
    declarations: dict
    capabilities: frozenset
    read_run_log: object = None


@dataclass
class RunLog:
    available: bool
    records: list = field(default_factory=list)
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
    read_run_log = None
    module_file = folder / "run_log.py"
    if module_file.is_file():
        spec = importlib.util.spec_from_file_location(f"factory_host_{name}_run_log", module_file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        read_run_log = module.read_run_log
    return Adapter(name, declarations, frozenset(declarations.get("capabilities", ())), read_run_log)


def run_log(adapter, project_root, env=None):
    """The neutral run log for a project. Without H8, measurement is unavailable, never an error."""
    if RUN_RECORDS not in adapter.capabilities:
        return RunLog(available=False)
    records, warnings = adapter.read_run_log(project_root, env)
    return RunLog(available=True, records=list(records), warnings=list(warnings))
