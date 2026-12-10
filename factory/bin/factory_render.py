"""Render portable definitions into the files the host loads (spec 024 US1).

A portable definition is factory/agents/<name>.md: a `---` metadata block of
`key: value` lines, then the instructions. The definition named `factory` is
the orchestrator (the entry-point command); every other one is an agent. The
active adapter's `render` declarations say where each rendered file goes and
how its metadata is written, so this module names no host. An adapter with
H11 that declares `permissions_source` (a file in its folder) also gets that
file copied byte for byte to `permissions_path`.

    python3 -B factory_render.py [--target DIR] [--check]
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import re
from pathlib import Path

import factory_config
import factory_hosts

TOOL = "factory_render"
GENERATOR = "factory/bin/factory_render.py"
FACTORY_DIR = Path(__file__).resolve().parent.parent
DEFINITIONS_DIR = FACTORY_DIR / "agents"
PROJECT_ROOT = FACTORY_DIR.parent

ORCHESTRATOR = "factory"
TOOL_CLASSES = ("read", "search", "shell", "edit", "write", "agent", "message")
HOOKS = ("finish",)
FINISH_HOOK_CAPABILITY = "H7"
PERMISSIONS_CAPABILITY = "H11"
AGENT_KEYS = ("name", "description", "tools", "tier", "hooks")
AGENT_REQUIRED = ("name", "description", "tools", "tier")
ORCHESTRATOR_KEYS = ("name", "description")
AGENT_FIELDS = ("name", "description", "tools", "model", "hooks")
ORCHESTRATOR_FIELDS = ("name", "description")
METADATA_LINE = re.compile(r"([A-Za-z_-]+):(.*)")


class RenderError(Exception):
    """A definition or declaration the render can't use. The message is one line."""


def one_line(text):
    return " ".join(str(text).split())


def problem(path, text):
    return RenderError(one_line(f"{path}: {text}"))


def read_text(path):
    """Read a UTF-8 text file with universal newlines."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise problem(path, f"not UTF-8: {e}") from None
    except OSError as e:
        raise problem(path, f"cannot read: {e.strerror or e}") from None


def split_list(path, key, value):
    items = [item.strip() for item in value.split(",")]
    if not all(items):
        raise problem(path, f"{key} has an empty entry")
    return items


def parse_definition(path):
    """Return (metadata, instructions) of one portable definition."""
    lines = read_text(path).split("\n")
    if lines[0] != "---":
        raise problem(path, "no metadata block: line 1 must be ---")
    metadata = {}
    # The empty string after a final newline is not a metadata line.
    candidates = lines[1:-1] if lines[-1] == "" else lines[1:]
    for number, line in enumerate(candidates, start=2):
        if line == "---":
            return metadata, "\n".join(lines[number:])
        match = METADATA_LINE.fullmatch(line)
        if not match:
            raise problem(path, f"malformed metadata line {number}: {json.dumps(line)}")
        key = match.group(1)
        if key in metadata:
            raise problem(path, f"duplicate key {json.dumps(key)}")
        metadata[key] = match.group(2).strip()
    raise problem(path, "metadata block is not closed with ---")


def validate(path, metadata, config):
    """Check one definition (FR-002, FR-003). Return its neutral fields."""
    name = path.stem
    orchestrator = name == ORCHESTRATOR
    allowed = ORCHESTRATOR_KEYS if orchestrator else AGENT_KEYS
    required = ORCHESTRATOR_KEYS if orchestrator else AGENT_REQUIRED
    for key in metadata:
        if key not in allowed:
            raise problem(path, f"unknown key {json.dumps(key)}; allowed: {', '.join(allowed)}")
    for key in required:
        if key not in metadata:
            raise problem(path, f"missing key {json.dumps(key)}")
    if metadata["name"] != name:
        raise problem(
            path, f"name {json.dumps(metadata['name'])} differs from file name {json.dumps(name)}"
        )
    fields = {"name": name, "description": metadata["description"], "orchestrator": orchestrator}
    if orchestrator:
        return fields
    tools = split_list(path, "tools", metadata["tools"])
    for tool in tools:
        if tool not in TOOL_CLASSES:
            raise problem(
                path, f"unknown tool class {json.dumps(tool)}; classes: {', '.join(TOOL_CLASSES)}"
            )
    hooks = split_list(path, "hooks", metadata["hooks"]) if "hooks" in metadata else []
    for hook in hooks:
        if hook not in HOOKS:
            raise problem(path, f"unknown hook {json.dumps(hook)}; hooks: {', '.join(HOOKS)}")
    try:
        model = factory_config.resolve_tier(config, metadata["tier"])
    except factory_config.TierError as e:
        raise problem(path, e) from None
    fields.update(tools=tools, hooks=hooks, model=model)
    return fields


class Declarations:
    """The adapter's rendering declarations, checked once."""

    def __init__(self, adapter, hosts_dir):
        self.adapter = adapter
        self.folder = Path(hosts_dir) / adapter.name
        source = self.folder / "adapter.json"
        render = adapter.declarations.get("render")
        if not isinstance(render, dict):
            raise problem(source, "no render declarations")

        def get(key, kind):
            value = render.get(key)
            if not isinstance(value, kind):
                raise problem(source, f"render.{key} must be a {kind.__name__}")
            return value

        self.host_folder = get("host_folder", str)
        self.agent_path = get("agent_path", str)
        self.entry_point_path = get("entry_point_path", str)
        self.provenance = get("provenance", str)
        self.list_separator = get("list_separator", str)
        self.notes = render.get("notes")
        if self.notes is not None and not isinstance(self.notes, str):
            raise problem(source, "render.notes must be a str")
        self.agent_metadata = get("agent_metadata", dict)
        self.entry_point_metadata = get("entry_point_metadata", dict)
        for key, fields in (("agent_metadata", AGENT_FIELDS),
                            ("entry_point_metadata", ORCHESTRATOR_FIELDS)):
            for host_key, field in render[key].items():
                if field not in fields:
                    raise problem(
                        source,
                        f"render.{key} maps {json.dumps(host_key)} to unknown field "
                        f"{json.dumps(field)}; fields: {', '.join(fields)}",
                    )
        self.tools = get("tools", dict)
        for tool_class in TOOL_CLASSES:
            names = self.tools.get(tool_class)
            if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
                raise problem(source, f"render.tools has no host tool names for class {tool_class}")
        self.hooks = {}
        if FINISH_HOOK_CAPABILITY in adapter.capabilities:
            hooks = get("hooks", dict)
            for hook in HOOKS:
                lines = hooks.get(hook)
                if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                    raise problem(source, f"render.hooks.{hook} must be a list of lines")
                self.hooks[hook] = lines
        self.permissions = None
        if PERMISSIONS_CAPABILITY in adapter.capabilities and "permissions_source" in render:
            self.permissions = (get("permissions_path", str), get("permissions_source", str))

    def permission_settings(self):
        """The (relative path, bytes) of the permission settings file, or None."""
        if self.permissions is None:
            return None
        relative, source = self.permissions
        path = self.folder / source
        if not path.is_file():
            raise problem(path, "the declared render.permissions_source is missing or not a file")
        try:
            return relative, path.read_bytes()
        except OSError as e:
            raise problem(path, f"cannot read: {e.strerror or e}") from None

    def host_notes(self, role):
        if self.notes is None:
            return None
        path = self.folder / self.notes.format(role=role)
        return read_text(path) if path.is_file() else None


def render_file(fields, decl, warn):
    """The relative path and the text of one rendered file."""
    name = fields["name"]
    source = f"factory/agents/{name}.md"
    if fields["orchestrator"]:
        path, metadata = decl.entry_point_path, decl.entry_point_metadata
    else:
        path, metadata = decl.agent_path, decl.agent_metadata
    hooks = fields.get("hooks", [])
    if hooks and FINISH_HOOK_CAPABILITY not in decl.adapter.capabilities:
        warn(f"{TOOL}: warning: {source}: agent {name} declares the finish hook, but host "
             f"{decl.adapter.name} has no {FINISH_HOOK_CAPABILITY}; the hook is left out")
        hooks = []
    lines = ["---", decl.provenance.format(generator=GENERATOR, source=source)]
    for host_key, field in metadata.items():
        if field == "tools":
            names = []
            for tool_class in fields["tools"]:
                for tool in decl.tools[tool_class]:
                    if tool not in names:
                        names.append(tool)
            lines.append(f"{host_key}: {decl.list_separator.join(names)}")
        elif field == "hooks":
            if hooks:
                lines.append(f"{host_key}:")
                for hook in hooks:
                    lines.extend(decl.hooks[hook])
        else:
            lines.append(f"{host_key}: {fields[field]}")
    lines.append("---")
    text = "\n".join(lines) + "\n" + fields["instructions"]
    notes = decl.host_notes(name)
    if notes:
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + notes
    return path.format(name=name), text


def render(definitions_dir=DEFINITIONS_DIR, target=None, check=False, shipped_path=None,
           local_path=None, hosts_dir=factory_hosts.HOSTS_DIR, project_root=PROJECT_ROOT,
           out=None, err=None):
    """Render (or, with check, compare) every definition. Return the exit code."""
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err

    def warn(line):
        print(line, file=err)

    try:
        config = factory_config.load(
            TOOL, shipped_path, local_path, factory_config.HostRegistry(hosts_dir)
        )
        adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        decl = Declarations(adapter, hosts_dir)
        definitions = []
        folder = Path(definitions_dir)
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            metadata, instructions = parse_definition(path)
            fields = validate(path, metadata, config)
            fields["instructions"] = instructions
            definitions.append(fields)
        root = Path(target) if target is not None else Path(project_root) / decl.host_folder
        files = []
        for fields in definitions:
            relative, text = render_file(fields, decl, warn)
            files.append((relative, text.encode("utf-8")))
        # The permission settings are the adapter's file, copied byte for byte.
        settings = decl.permission_settings()
        if settings is not None:
            files.append(settings)
    except (factory_config.ConfigError, factory_hosts.HostError, RenderError) as e:
        print(e, file=err)
        return 1

    if check:
        stale = 0
        for relative, data in files:
            path = root / relative
            if not path.is_file():
                print(f"{path}: missing; render again", file=err)
                stale += 1
            elif path.read_bytes() != data:
                print(f"{path}: out of date; render again", file=err)
                stale += 1
        return 1 if stale else 0

    for relative, data in files:
        path = root / relative
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            print(one_line(f"{TOOL}: {path}: cannot write: {e.strerror or e}"), file=err)
            return 1
    settings_note = f" and the permission settings {settings[0]}" if settings else ""
    print(f"{TOOL}: rendered {len(definitions)} definitions{settings_note} into {root}", file=out)
    return 0


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(one_line(f"{TOOL}: {message}"), file=sys.stderr)
        sys.exit(2)


def main(argv=None):
    parser = Parser(prog=TOOL, description="Render portable definitions for the host.")
    parser.add_argument("--target", help="write under this folder instead of the host folder")
    parser.add_argument("--check", action="store_true", help="write nothing; fail on stale files")
    args = parser.parse_args(argv)
    return render(target=args.target, check=args.check)


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
