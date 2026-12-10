"""The limits recorder's core (spec 018 User Story 1, spec 024 FR-007).

The host runs the recorder periodically, with the session's usage-limit
windows translated into neutral form on standard input:

    python3 -B factory_limits.py < windows.json

Input: a JSON object (UTF-8) with optional keys "short" and "long". Each is
null or a window:

    {"name": <non-empty string>, "used_percentage": <finite number >= 0>,
     "resets_at": <ISO 8601 string with a UTC offset or Z>}

A window that doesn't match (a bool percentage, a time without an offset, a
missing key) is treated as absent. Other keys are ignored.

Snapshot: factory/limits.json, a JSON object

    {"updated_at": "YYYY-MM-DDTHH:MM:SSZ", "short": <window or null>,
     "long": <window or null>}

where a saved window's used_percentage is a float and its resets_at is UTC in
the same form. A saved window that doesn't parse, or an unreadable or invalid
snapshot, counts as absent.

Merge, per window, with the incoming window new, the saved window old and the
current time now: new wins when old is absent or has reset (resets_at <= now);
otherwise, when the two resets are less than one hour apart (the same window),
new wins when its use is >= old's; otherwise new wins when its reset is later.
When new doesn't win, the merged window is old if old hasn't reset, else null.
The snapshot is written atomically, with updated_at = now, only when at least
one incoming window wins. With no valid incoming window the snapshot is
neither read nor written.

Line: exactly one line on stdout, "<short name> <figure> · <long name>
<figure>". A figure is the merged use rounded half up, then "%", or "--" for
an empty window. A name is the incoming window's, else the saved window's,
else the key ("short" or "long").

The recorder never fails: for any input, and when the snapshot can't be
written, it prints its line and exits 0, writing nothing to stderr.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import json
import math
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import factory_config

SNAPSHOT_PATH = factory_config.FACTORY_DIR / "limits.json"
KEYS = ("short", "long")
SAME_WINDOW = timedelta(hours=1)
SEPARATOR = " · "
EMPTY = "--"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse_time(value):
    """An aware UTC datetime for an ISO 8601 string with an offset, else None."""
    if not isinstance(value, str):
        return None
    text = value[:-1] + "+00:00" if value[-1:] in ("Z", "z") else value
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None or moment.utcoffset() is None:
        return None
    return moment.astimezone(timezone.utc)


def format_time(moment):
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def window(value):
    """The normalised window for a neutral window, or None when it doesn't match."""
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    used = value.get("used_percentage")
    resets = parse_time(value.get("resets_at"))
    if not isinstance(name, str) or not name:
        return None
    if isinstance(used, bool) or not isinstance(used, (int, float)):
        return None
    if not math.isfinite(used) or used < 0 or resets is None:
        return None
    return {"name": name, "used_percentage": float(used), "resets_at": format_time(resets)}


def windows(snapshot):
    """The normalised short and long windows of an input or a snapshot."""
    if not isinstance(snapshot, dict):
        return {key: None for key in KEYS}
    return {key: window(snapshot.get(key)) for key in KEYS}


def merge(incoming, saved, now):
    """Merge incoming windows into saved ones. Return (merged, won).

    incoming and saved are neutral objects (any value is accepted), now is an
    aware datetime. merged maps "short" and "long" to a window or None; won
    tells whether any incoming window won, that is, whether to write.
    """
    new_windows, old_windows = windows(incoming), windows(saved)
    merged, won = {}, False
    for key in KEYS:
        new, old = new_windows[key], old_windows[key]
        if old is not None and parse_time(old["resets_at"]) <= now:
            old = None
        if new is None:
            wins = False
        elif old is None:
            wins = True
        else:
            new_reset, old_reset = parse_time(new["resets_at"]), parse_time(old["resets_at"])
            if abs(new_reset - old_reset) < SAME_WINDOW:
                wins = new["used_percentage"] >= old["used_percentage"]
            else:
                wins = new_reset > old_reset
        merged[key] = new if wins else old
        won = won or wins
    return merged, won


def display_names(incoming, saved):
    """Each window's name: the incoming window's, else the saved one's, else the key."""
    new_windows, old_windows = windows(incoming), windows(saved)
    names = {}
    for key in KEYS:
        found = new_windows[key] or old_windows[key]
        names[key] = found["name"] if found else key
    return names


def figure(entry):
    if entry is None:
        return EMPTY
    return f"{math.floor(entry['used_percentage'] + 0.5)}%"


def format_line(merged, names):
    return SEPARATOR.join(f"{names[key]} {figure(merged.get(key))}" for key in KEYS)


def read_input(stdin):
    data = stdin.read()
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return json.loads(data)


def read_snapshot(path):
    try:
        return json.loads(Path(path).read_bytes().decode("utf-8"))
    except Exception:
        return None


def save_snapshot(path, merged, now):
    """Write the snapshot to a temporary file, then replace the snapshot with it."""
    path = Path(path)
    snapshot = {"updated_at": format_time(now)}
    snapshot.update({key: merged[key] for key in KEYS})
    text = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="limits.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def record(stdin, path, now):
    """Merge and save the input. Return the line to print."""
    try:
        incoming = read_input(stdin)
    except Exception:
        incoming = None
    if not any(windows(incoming).values()):
        return format_line({key: None for key in KEYS}, {key: key for key in KEYS})
    saved = read_snapshot(path)
    merged, won = merge(incoming, saved, now)
    if won:
        with contextlib.suppress(Exception):
            save_snapshot(path, merged, now)
    return format_line(merged, display_names(incoming, saved))


def main(path=None, now=None, stdin=None, out=None, err=None):
    """Record the windows on stdin and print the line. Always returns 0.

    err is never written to: a periodic command has no reader for warnings.
    """
    path = SNAPSHOT_PATH if path is None else path
    now = datetime.now(timezone.utc) if now is None else now
    stdin = sys.stdin if stdin is None else stdin
    out = sys.stdout if out is None else out
    try:
        line = record(stdin, path, now)
    except Exception:
        line = format_line({key: None for key in KEYS}, {key: key for key in KEYS})
    with contextlib.suppress(Exception):
        print(line, file=out)
        out.flush()
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main(stdin=sys.stdin.buffer if sys.stdin is not None else None))
