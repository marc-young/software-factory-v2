"""The shared configuration loader (spec 001).

Every factory tool reads its configuration through load() or load_or_exit():
the shipped config.json, with the optional project-owned config.local.json
merged over it, then validated. The installed host adapters come from a
registry object, which tests replace with a fake.

It also holds the shared shell lookup, find_shell(), which the Gate, the
finish nudge and the Ledger's metrics script use, and the upstream names the
updater and the Gate's applied-step allowance share (ADR 0223): the pin, the
changelog, the short SHA length, the regular file modes, the base pattern, the
default upstream and upstream_url().
"""

import copy
import json
import os
import re
import sys
from pathlib import Path

FACTORY_DIR = Path(__file__).resolve().parent.parent
SHIPPED_PATH = FACTORY_DIR / "config.json"
LOCAL_PATH = FACTORY_DIR / "config.local.json"
HOSTS_DIR = FACTORY_DIR / "hosts"

TIERS = ("small", "medium", "large")
MERGE_GATES = ("changed", "always")
GATE_CHECKS_MODES = ("full", "auto")

# The upstream names the updater and the Gate's US6 allowance share (ADR 0223).
DEFAULT_UPSTREAM = "https://github.com/marc-young/software-factory-v2.git"
PIN = "factory/UPSTREAM"
CHANGELOG = "CHANGELOG.md"
SHORT = 7
REGULAR_MODES = ("100644", "100755")
HEX = re.compile(r"[0-9a-fA-F]{4,40}")


class ConfigError(Exception):
    """A configuration failure. Its message is the single line to print."""


class TierError(Exception):
    """A name that isn't a model tier. Its message is one line."""


class ConfigProblem(Exception):
    """A problem in one file, before the calling tool's name is known."""

    def __init__(self, path, problem):
        super().__init__(f"{path}: {problem}")
        self.path = path
        self.problem = problem


def one_line(text):
    """Collapse every run of whitespace, newlines included, to one space."""
    return " ".join(str(text).split())


def quote(value):
    return json.dumps(value)


def json_type(value):
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, bool):
        return "boolean"
    if value is None:
        return "null"
    return "number"


def read_json(path):
    """Read a UTF-8 JSON file; raise ConfigProblem naming it on failure."""
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise ConfigProblem(path, f"cannot read: {e.strerror or e}") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ConfigProblem(path, f"not UTF-8: {e}") from None
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as e:
        raise ConfigProblem(path, f"invalid JSON: {e}") from None


def read_object(path):
    value = read_json(path)
    if not isinstance(value, dict):
        raise ConfigProblem(path, f"not a JSON object: found {json_type(value)}")
    return value


class HostRegistry:
    """The installed host adapters: <hosts dir>/<name>/adapter.json."""

    def __init__(self, hosts_dir=HOSTS_DIR):
        self.hosts_dir = Path(hosts_dir)

    def _adapter_files(self):
        if not self.hosts_dir.is_dir():
            return {}
        return {
            folder.name: folder / "adapter.json"
            for folder in self.hosts_dir.iterdir()
            if (folder / "adapter.json").is_file()
        }

    def _read(self, path):
        adapter = read_object(path)
        categories = adapter.get("usage_categories")
        if not isinstance(categories, list) or not all(
            isinstance(c, str) for c in categories
        ):
            raise ConfigProblem(path, "usage_categories must be an array of strings")
        return adapter

    def installed(self):
        files = self._adapter_files()
        for path in files.values():
            self._read(path)
        return sorted(files)

    def usage_categories(self, name):
        return list(self._read(self.hosts_dir / name / "adapter.json")["usage_categories"])


def merge(shipped, local):
    """Return local merged over shipped (FR-002). Neither input changes."""
    result = copy.deepcopy(shipped)
    for key, value in local.items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def validate(config, source, registry):
    """Check the merged config (FR-005). source(key) names the file to blame."""
    paths = config.get("protected_paths")
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise ConfigProblem(
            source("protected_paths"),
            f"protected_paths must be an array of strings, found {quote(paths)}",
        )

    for key, allowed in (("merge_gate", MERGE_GATES),
                         ("gate_checks_mode", GATE_CHECKS_MODES)):
        if key in config and not (
            isinstance(config[key], str) and config[key] in allowed
        ):
            choices = " or ".join(quote(a) for a in allowed)
            raise ConfigProblem(
                source(key),
                f"{key} must be {choices} or absent, found {quote(config[key])}",
            )

    installed = registry.installed()
    host = config.get("host")
    if not isinstance(host, str) or host not in installed:
        found = quote(host) if "host" in config else "(absent)"
        raise ConfigProblem(
            source("host"),
            f"host {found} names no installed adapter; "
            f"installed: {', '.join(installed) or 'none'}",
        )

    models = config.get("models")
    if not isinstance(models, dict):
        raise ConfigProblem(
            source("models"),
            f"models must be an object mapping {', '.join(TIERS)}, "
            f"found {quote(models)}",
        )
    for tier in TIERS:
        if not isinstance(models.get(tier), str):
            raise ConfigProblem(source("models"), f"models has no model for tier {tier}")

    if "prices_usd_per_mtok" in config:
        prices = config["prices_usd_per_mtok"]
        if not isinstance(prices, dict):
            raise ConfigProblem(
                source("prices_usd_per_mtok"),
                f"prices_usd_per_mtok must be an object, found {json_type(prices)}",
            )
        categories = registry.usage_categories(host)
        for model_id, row in prices.items():
            if not isinstance(row, dict):
                raise ConfigProblem(
                    source("prices_usd_per_mtok"),
                    f"prices_usd_per_mtok row {quote(model_id)} must be an object, "
                    f"found {json_type(row)}",
                )
            for field in row:
                if field not in categories:
                    raise ConfigProblem(
                        source("prices_usd_per_mtok"),
                        f"prices_usd_per_mtok row {quote(model_id)} field "
                        f"{quote(field)} is not a usage category of host {quote(host)}",
                    )


def load(tool, shipped_path=None, local_path=None, registry=None):
    """Return the merged, validated configuration, or raise ConfigError."""
    shipped_path = SHIPPED_PATH if shipped_path is None else Path(shipped_path)
    local_path = LOCAL_PATH if local_path is None else Path(local_path)
    registry = HostRegistry() if registry is None else registry
    try:
        shipped = read_object(shipped_path)
        local_present = local_path.exists() or local_path.is_symlink()
        local = read_object(local_path) if local_present else {}
        config = merge(shipped, local)

        def source(key):
            return local_path if key in local else shipped_path

        validate(config, source, registry)
    except ConfigProblem as p:
        raise ConfigError(one_line(f"{tool}: {p.path}: {p.problem}")) from None
    return config


def resolve_tier(config, tier):
    """The model for a tier in a loaded configuration (spec 024 US3)."""
    if tier not in TIERS:
        raise TierError(
            one_line(f"unknown model tier {quote(tier)}; tiers: {', '.join(TIERS)}")
        )
    return config["models"][tier]


def upstream_url(from_url, config):
    """--from, else upstream_url from the configuration, else the default (021 FR-003)."""
    if from_url is not None:
        return from_url
    value = config.get("upstream_url")
    if value is not None:
        if not isinstance(value, str) or not value:
            raise ConfigError(f"upstream_url must be a non-empty string, found "
                              f"{quote(value)}")
        return value
    return DEFAULT_UPSTREAM


def load_or_exit(tool, shipped_path=None, local_path=None, registry=None):
    """Load for a tool: on a configuration error, print its line and exit 1."""
    try:
        return load(tool, shipped_path, local_path, registry)
    except ConfigError as e:
        print(e, file=sys.stderr)
        sys.exit(1)


def find_shell(path, windows, system_root):
    """The first bash on the PATH string, or None.

    On Windows, candidates inside <system_root>\\System32 are skipped: that bash
    launches a different environment. The comparison ignores case.
    """
    names = ("bash.exe",) if windows else ("bash",)
    system = None
    if windows and system_root:
        system = (system_root.replace("\\", "/").rstrip("/") + "/System32").casefold()
    for entry in path.split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry:
            continue
        if system is not None:
            folder = entry.replace("\\", "/").rstrip("/").casefold()
            if folder == system or folder.startswith(system + "/"):
                continue
        for name in names:
            candidate = os.path.join(entry, name)
            if os.path.isfile(candidate):
                return candidate
    return None
