"""The resume planner (spec 018 User Story 2).

The orchestrator runs the planner when `/factory run` starts and after every
next-action call that moved a job, then keeps one one-shot `/factory run`
booking at the time it prints:

    python3 -B factory_resume.py

Input: the limits recorder's snapshot, factory/limits.json (see
factory_limits). A missing, unreadable or invalid snapshot, or a malformed
window, counts as absent. The planner writes nothing.

Target time, with the current time now, in this order:

1. The long window is valid, its used_percentage is 95 or more and its
   resets_at is after now: the long window's reset plus 3 minutes.
2. Otherwise, the short window is valid and its resets_at is after now: the
   short window's reset plus 3 minutes.
3. Otherwise: now plus 5 hours.

The target is converted to the machine's local time zone and, when it has
seconds, rounded up to the next whole minute, so the booking never fires
before the reset plus 3 minutes.

Line: exactly one line on stdout, "<cron>\\t<local time>\\t<reason>", where
<cron> is the one-shot five-field cron "<min> <hour> <day> <month> *" in local
time (plain integers), <local time> is the same moment as "YYYY-MM-DD HH:MM"
and <reason> is one short phrase whose first word is "long", "short" or
"fallback" for rule 1, 2 or 3. It exits 0 for any snapshot content.

Any argument is a usage error: one line on stderr, nothing on stdout, exit 1.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
from datetime import datetime, timedelta, timezone

import factory_limits

LONG_THRESHOLD = 95
AFTER_RESET = timedelta(minutes=3)
FALLBACK = timedelta(hours=5)
USAGE = "usage: factory_resume.py (takes no arguments)"


def local_minute(moment):
    """The moment in local time, rounded up to the next whole minute."""
    local = moment.astimezone()
    if local.second or local.microsecond:
        local = (local.replace(second=0, microsecond=0) + timedelta(minutes=1)).astimezone()
    return local


def candidates(snapshot, now):
    """The (target, reason) pairs the rules give, in order. The fallback is last."""
    found = factory_limits.windows(snapshot)
    long, short = found["long"], found["short"]
    if long is not None and long["used_percentage"] >= LONG_THRESHOLD:
        reset = factory_limits.parse_time(long["resets_at"])
        if reset > now:
            yield reset + AFTER_RESET, f"long window {long['name']} resets, plus 3 minutes"
    if short is not None:
        reset = factory_limits.parse_time(short["resets_at"])
        if reset > now:
            yield reset + AFTER_RESET, f"short window {short['name']} resets, plus 3 minutes"
    yield now + FALLBACK, "fallback to now plus 5 hours"


def plan(snapshot, now):
    """The planner's line for a snapshot (any value) and an aware current time."""
    rules = candidates(snapshot, now)
    while True:
        try:
            target, reason = next(rules)
            local = local_minute(target)
        except (OverflowError, ValueError, OSError):
            continue
        cron = f"{local.minute} {local.hour} {local.day} {local.month} *"
        return f"{cron}\t{local.strftime('%Y-%m-%d %H:%M')}\t{reason}"


def main(argv=None, path=None, now=None, out=None, err=None):
    """Print the planner's line. Returns 0, or 1 on a usage error or failure."""
    argv = sys.argv[1:] if argv is None else argv
    path = factory_limits.SNAPSHOT_PATH if path is None else path
    now = datetime.now(timezone.utc) if now is None else now
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if argv:
        print(USAGE, file=err)
        return 1
    try:
        line = plan(factory_limits.read_snapshot(path), now)
        print(line, file=out)
        out.flush()
    except Exception as error:
        with contextlib.suppress(Exception):
            print(f"factory_resume: {error}", file=err)
        return 1
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
