"""The factory's config: factory/config.json merged with factory/config.local.json.

config.json is shipped and overwritten on update; config.local.json belongs to
the project and holds only the keys it changes. Objects merge key by key; any
other local value (list, scalar, null) replaces the shipped one whole.
"""

import json
import sys
from pathlib import Path


def merge(base, local):
    """A new dict: `local` over `base`, merging nested dicts. Neither input is changed."""
    out = dict(base)
    for key, value in local.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        _fail(f"factory/{path.name} is not UTF-8")
    except json.JSONDecodeError as e:
        _fail(f"factory/{path.name} is not valid JSON: {e}")
    except OSError as e:
        _fail(f"factory/{path.name} can't be read: {e.strerror or e}")


def _fail(msg):
    print(f"{Path(sys.argv[0]).name}: {msg}", file=sys.stderr)
    sys.exit(1)


def load(factory_dir):
    """config.json, merged with config.local.json if it exists. Exits 1 unless protected_paths is a list of strings
    and merge_gate, if set, is "changed" or "always"."""
    factory_dir = Path(factory_dir)
    config = _read(factory_dir / "config.json")
    local_path = factory_dir / "config.local.json"
    if local_path.exists():
        local = _read(local_path)
        if not isinstance(local, dict):
            _fail(f"factory/{local_path.name} must be a JSON object, not {type(local).__name__}")
        config = merge(config, local)
    paths = config.get("protected_paths")
    if not isinstance(paths, list):
        _fail(f"protected_paths must be a list of strings, not {type(paths).__name__}")
    for item in paths:
        if not isinstance(item, str):
            _fail(f"protected_paths must be a list of strings, not a list holding {type(item).__name__}")
    if config.get("merge_gate", "changed") not in ("changed", "always"):
        _fail(f'merge_gate must be "changed" or "always", not {json.dumps(config["merge_gate"])}')
    return config
