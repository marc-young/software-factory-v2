"""Claude Code limits recorder: the status-line command (spec 024 US4.2, H9; spec 018 US1).

Claude Code runs a status-line command periodically, with the session's status
as JSON on standard input. Its usage-limit part is

    "rate_limits": {
        "five_hour": {"used_percentage": <number>, "resets_at": <Unix seconds>},
        "seven_day": {"used_percentage": <number>, "resets_at": <Unix seconds>}
    }

This script turns five_hour into the neutral "short" window named 5h and
seven_day into "long" named wk, with resets_at as ISO 8601 UTC, hands them to
the core recorder (factory/bin/factory_limits.py), which merges the snapshot,
and prints the core's one line. A window that is missing or doesn't match is
null. Like the core, it always exits 0 and never writes to stderr.

    python3 -B factory/hosts/claude-code/limits_status.py
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))

import factory_limits

# Host window key -> (neutral key, display name).
WINDOWS = {"five_hour": ("short", "5h"), "seven_day": ("long", "wk")}


def neutral_window(value, name):
    """The neutral window for one host window, or None when it doesn't match."""
    if not isinstance(value, dict):
        return None
    used, resets = value.get("used_percentage"), value.get("resets_at")
    for number in (used, resets):
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
            return None
    try:
        moment = datetime.fromtimestamp(resets, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return {"name": name, "used_percentage": used, "resets_at": factory_limits.format_time(moment)}


def translate(data):
    """{"short": ..., "long": ...} for the host's status JSON text."""
    windows = {key: None for key in factory_limits.KEYS}
    try:
        status = json.loads(data)
    except ValueError:
        return windows
    limits = status.get("rate_limits") if isinstance(status, dict) else None
    if not isinstance(limits, dict):
        return windows
    for host_key, (key, name) in WINDOWS.items():
        windows[key] = neutral_window(limits.get(host_key), name)
    return windows


def main(path=None, now=None, stdin=None, out=None):
    """Translate the status on stdin, record it and print the core's line. Always returns 0."""
    stdin = sys.stdin if stdin is None else stdin
    try:
        data = stdin.read()
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        windows = translate(data)
    except Exception:
        windows = {key: None for key in factory_limits.KEYS}
    return factory_limits.main(path=path, now=now, stdin=io.StringIO(json.dumps(windows)), out=out)


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main(stdin=sys.stdin.buffer if sys.stdin is not None else None))
