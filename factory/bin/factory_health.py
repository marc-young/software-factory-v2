"""Health: flag agent failures that repeat across jobs (spec 019, User Story 1).

Health reads the agent-run logs and round files of the last `window` jobs that
have an agent-run log, counts runs and failures per (who, kind), and prints a
PATTERN line for each row with at least `min_count` failures in at least
`min_jobs` jobs (never a `usage-limit` row), or HEALTH: OK. A row whose
pattern has a merged fix (a merged job whose issue body holds the pattern's
marker) counts only the activity that started after that fix job ended; --all
ignores fixes. When the fix's body also holds an exposure marker `<!-- factory-exposure:
<condition> -->` (usage-limit, after-feedback or looked-at-page: a ux or ui review that
looked at a page, or a builder run with page_opens of 1 or more), the row's failures,
rate, jobs and flag count only the post-fix runs that meet the condition (ADR 0203,
ADR 0208); a
row with none is untested and prints an UNTESTED line after the PATTERN lines, and
HEALTH: OK means no PATTERN line. An unknown condition counts as no marker, with one
stderr line per fix job. A `tool-errors` row also gives its errors per 100 tool calls
(over its counted runs with an integer tool_calls), and with a fix the same figure for
as many of the latest runs before it; its PATTERN line ends with that figure, while
flagging still counts failing runs only. Plain health and --json read files and, for
the `reverts` kind,
the local origin/<base_branch> git history (only when a merged window job has
a PR; no fetch): never the forge or the host's run records. Health writes
nothing.

--diagnose (User Story 2) prints, for each flagged row, a `DIAGNOSE <name>
<path>` line and the diagnostician's prompt line, or one `SKIP` line when the
diagnosis file exists or an earlier row took its name (ADR 0049). It is the
only mode that reads the forge: it lists the open proposals (issues labeled
factory:proposed, User Story 3), skips a row whose pattern has one open, and
keeps at most as many DIAGNOSE rows as there are free proposal slots
(health.max_open_proposals minus the open proposals), skipping the rest
(ADR 0050).

    python3 -B factory_health.py [--last N] [--json | --diagnose] [--all]

Exit codes: 0 report printed, 1 configuration, adapter or job-file failure,
2 usage error.
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import factory_config
import factory_forge
import factory_hosts
import factory_ledger
import factory_update

TOOL = "factory_health"
DEFAULTS = {"window": 30, "min_count": 3, "min_jobs": 2, "max_open_proposals": 2,
            "loop_threshold": factory_ledger.LOOP_THRESHOLD}
# The one label a filed proposal carries (019 US3.1); only a human adds the queue label.
PROPOSED_LABEL = "factory:proposed"
MARKER_LINE = re.compile(r"<!-- factory-pattern: (\S+) (\S+) -->")
# A fix's exposure marker and its known conditions (ADR 0203).
EXPOSURE_LINE = re.compile(r"<!-- factory-exposure: (\S+) -->")
EXPOSURES = ("usage-limit", "after-feedback", "looked-at-page")
VERDICTS = ("PASS", "CHANGES")
GATES = ("PASS", "FAIL")
NO_BUILDER = "builder/?"
ESCAPE_WHO = "job/-"
# The kinds of 019 US1.4, in its order; the dashboard's pattern-kinds block must equal it.
KINDS = ("no-result", "abnormal-end", "usage-limit", "verdict-mismatch", "denials",
         "tool-errors", "looked-at-nothing", "loop", "gate-fail", "escapes", "reverts")
# A kind that is counted but never flagged (019 US1.1).
UNFLAGGED = ("usage-limit",)
REVERT_LINE = re.compile(r"This reverts commit ([0-9a-fA-F]{7,40})(?![0-9a-fA-F])")
MERGE_SUBJECT = re.compile(r"Merge pull request #(\d+) from [^/\s]+/(\S+)")
SQUASH_SUBJECT = re.compile(r"\(#(\d+)\)$")
BODY = "## Body"
COMMENTS = "## Comments"
TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(?:(Z)|([+-]\d{2}):?(\d{2}))$")


class HealthError(Exception):
    """A health failure. Its message is the one line to print."""


def one_line(text):
    return factory_config.one_line(text)


def marker(who, kind):
    """The pattern marker a fix's issue body holds (US3.1 writes it as a proposal's last line)."""
    return f"<!-- factory-pattern: {who} {kind} -->"


def open_proposals(forge, root):
    """The open proposals, by issue number: (number, who, kind); `?` when the body has no marker."""
    found = []
    for issue in forge.labeled_issues(str(root), PROPOSED_LABEL):
        who, kind = "?", "?"
        for line in issue["body"].splitlines():
            match = MARKER_LINE.fullmatch(line.strip())
            if match:
                who, kind = match.groups()
        found.append((issue["number"], who, kind))
    return sorted(found)


def free_slots(proposals, limits):
    return max(0, limits["max_open_proposals"] - len(proposals))


def parse_time(value):
    """An ISO 8601 time with Z or a numeric offset and any fraction, as aware UTC, or None."""
    if not isinstance(value, str):
        return None
    match = TIME.match(value)
    if not match:
        return None
    base, fraction, zulu, hours, minutes = match.groups()
    offset = "+00:00" if zulu else f"{hours}:{minutes}"
    try:
        moment = datetime.fromisoformat(base + offset)
    except ValueError:
        return None
    if fraction:
        moment = moment.replace(microsecond=int(fraction[:6].ljust(6, "0")))
    return moment.astimezone(timezone.utc)


# ---- settings ----------------------------------------------------------------

def settings(config):
    """window, min_count, min_jobs, max_open_proposals and loop_threshold from the health
    setting, else defaults."""
    values = dict(DEFAULTS)
    if "health" not in config:
        return values
    health = config["health"]
    if not isinstance(health, dict):
        raise HealthError(f"health must be an object, found {factory_config.quote(health)}")
    for key in DEFAULTS:
        if key in health:
            value = health[key]
            if not factory_ledger.is_int(value) or value < 1:
                raise HealthError(one_line(f"health.{key} must be a positive integer, found "
                                           f"{factory_config.quote(value)}"))
            values[key] = value
    return values


# ---- counting ----------------------------------------------------------------

@dataclass
class JobFacts:
    """What the exposure conditions read from one job: its agent-run rows and the times of
    its feedback moves."""
    rows: list
    feedback: list


@dataclass
class Event:
    """One counted run of a (who, kind): its job, whether it failed and when it started, and
    for the exposure conditions its agent-run row (None for none) and its job's facts.

    A `tool-errors` event also carries the run's tool errors and tool calls (None when
    the run's tool_calls is not a non-negative integer).
    """
    who: str
    kind: str
    job: str
    failed: bool
    time: object
    row: object = None
    facts: object = None
    errors: int = 0
    calls: object = None


def who_of(row, adapter):
    agent = row.get("agent")
    model = row.get("model")
    short = factory_hosts.short_name(adapter, model) if model is not None else "-"
    return f"{'-' if agent is None else agent}/{short}"


def job_record(folder):
    """The job record, or None when it can't be read."""
    try:
        return factory_ledger.read_record(folder)
    except factory_ledger.Refusal:
        return None


def latest(rows):
    """The row with the greatest start; a missing or unparseable start counts as earliest."""
    def key(row):
        moment = parse_time(row.get("start"))
        return (moment is not None, moment or datetime.min.replace(tzinfo=timezone.utc))
    return max(rows, key=key)


def gate_rounds(job_dir):
    """(round number, GATE value) for each round folder whose checks.md says PASS or FAIL."""
    found = []
    for folder in job_dir.glob("round-*"):
        if not (factory_ledger.ROUND_FOLDER.match(folder.name) and folder.is_dir()):
            continue
        text = factory_ledger.file_text(folder / "checks.md")
        gate = factory_ledger.header(text).get("GATE") if text is not None else None
        if gate in GATES:
            found.append((int(folder.name[len("round-"):]), gate))
    return sorted(found)


def has_feedback(job_dir):
    try:
        return any(factory_ledger.FEEDBACK_FILE.match(p.name) for p in job_dir.iterdir())
    except OSError:
        return False


def feedback_times(job_dir):
    """The times of the job's feedback moves in its event log; unreadable lines are ignored."""
    events, _ = factory_ledger.read_events(job_dir)
    times = []
    for event in events:
        if event.get("kind") == "move" and event.get("cause") == "feedback":
            moment = parse_time(event.get("time"))
            if moment is not None:
                times.append(moment)
    return times


def job_events(job_dir, rows, adapter, loop_threshold):
    """Every counted run of one job, by the kinds of 019 US1.4."""
    job_id = job_dir.name
    record = job_record(job_dir)
    started = parse_time(record.get("started_at")) if record is not None else None
    facts = JobFacts(rows, feedback_times(job_dir))
    events = []

    def add(who, kind, failed, time, source=None):
        events.append(Event(who, kind, job_id, bool(failed), time, source, facts))

    for row in rows:
        who = who_of(row, adapter)
        start = parse_time(row.get("start"))
        required = row.get("required_file")
        if required is not None:
            add(who, "no-result", row.get("file_first_try") is not True, start, row)
        end = row.get("end_kind")
        if end != "limit":
            add(who, "abnormal-end", end != "handback", start, row)
        add(who, "usage-limit", end == "limit", start, row)
        reply = row.get("reply_verdict")
        if reply in VERDICTS and isinstance(required, str):
            saved = factory_ledger.saved_verdict(job_dir / required)
            add(who, "verdict-mismatch", saved is not None and saved != reply, start, row)
        add(who, "denials", factory_ledger.count(row.get("denials")) >= 1, start, row)
        errors = factory_ledger.count(row.get("tool_errors"))
        calls = row.get("tool_calls")
        usable = calls if factory_ledger.is_int(calls) and calls >= 0 else None
        events.append(Event(who, "tool-errors", job_id, errors >= 1, start, row, facts,
                            errors, usable))
        if row.get("agent") in factory_ledger.LOOKS:
            seen = row.get("looked_at")
            add(who, "looked-at-nothing", isinstance(seen, str) and seen.startswith("nothing"),
                start, row)
        repeats = row.get("loop_repeats")
        if factory_ledger.is_int(repeats):
            add(who, "loop", repeats >= loop_threshold, start, row)
    for number, gate in gate_rounds(job_dir):
        builders = [r for r in rows if r.get("agent") == "builder" and r.get("round") == number]
        if builders:
            builder = latest(builders)
            add(who_of(builder, adapter), "gate-fail", gate == "FAIL",
                parse_time(builder.get("start")), builder)
        else:
            add(NO_BUILDER, "gate-fail", gate == "FAIL", started)
    add(ESCAPE_WHO, "escapes", has_feedback(job_dir), started)
    return events


# ---- exposure ----------------------------------------------------------------

def resumed_rows(facts, agent, reference):
    """The rows of agent that resume a limit-ended row of agent whose end is later than
    reference: for each such limit row, the agent's first row by start that starts after it."""
    timed = [(parse_time(r.get("start")), r) for r in facts.rows if r.get("agent") == agent]
    timed = [(start, r) for start, r in timed if start is not None]
    found = []
    for limit_start, limit in timed:
        end = parse_time(limit.get("end"))
        if limit.get("end_kind") != "limit" or end is None or end <= reference:
            continue
        later = [(start, r) for start, r in timed if start > limit_start]
        if later:
            found.append(min(later, key=lambda pair: pair[0])[1])
    return found


def exposed(event, condition, reference):
    """Whether the event meets the exposure condition (one of EXPOSURES), against the
    reference time: a fix job's end in health, a rule's start in the rules report."""
    row = event.row
    if condition == "usage-limit":
        if row is None or event.facts is None:
            return False
        return any(r is row for r in resumed_rows(event.facts, row.get("agent"), reference))
    if condition == "after-feedback":
        if event.facts is None or event.time is None:
            return False
        return any(reference < moment < event.time for moment in event.facts.feedback)
    if condition == "looked-at-page":
        if row is None:
            return False
        if row.get("agent") == "builder":
            opens = row.get("page_opens")
            return isinstance(opens, int) and not isinstance(opens, bool) and opens >= 1
        if row.get("agent") not in factory_ledger.LOOKS:
            return False
        seen = row.get("looked_at")
        return isinstance(seen, str) and not seen.startswith("nothing")
    raise ValueError(f"unknown exposure condition {condition!r}")


def exposure_of(lines):
    """The condition of the first line that matches the exposure marker, or None."""
    for line in lines:
        match = EXPOSURE_LINE.fullmatch(line)
        if match:
            return match.group(1)
    return None


def unknown_exposure(tool, name, condition):
    return f"{tool}: {name}: unknown exposure condition '{condition}'; counted without it"


def log_jobs(jobs_dir):
    """Every job folder, by job id, that holds an agent-run log."""
    return [f for f in factory_ledger.all_jobs(jobs_dir)
            if (f / factory_ledger.AGENT_RUNS).exists()]


def window_jobs(jobs_dir, size):
    """The last `size` job folders, by job id, that hold an agent-run log."""
    return log_jobs(jobs_dir)[-size:]


def read_window(folders):
    """Each window job's folder and rows; an unreadable log is a failure naming the job."""
    window = []
    for folder in folders:
        rows, problem = factory_ledger.read_runs(folder)
        if problem:
            raise HealthError(one_line(f"{folder.name}: {problem}"))
        window.append((folder, rows))
    return window


# ---- reverts -----------------------------------------------------------------

def merged_with_pr(window):
    """(job id, record) for each window job in merged whose record has an integer pr."""
    found = []
    for folder, _ in window:
        record = job_record(folder)
        if record is not None and record.get("stage") == "merged" \
                and factory_ledger.is_int(record.get("pr")):
            found.append((folder.name, record))
    return found


def git_text(root, *args):
    """git's standard output in root; a failure to run or a non-zero exit is a HealthError."""
    try:
        code, stdout = factory_update.git(root, *args, check=False)
    except factory_update.UpdateError as e:
        raise HealthError(str(e)) from None
    if code != 0:
        raise HealthError(f"git {args[0]} failed (exit {code})")
    return stdout.decode("utf-8", "replace")


def resolve(root, name):
    try:
        return factory_update.resolve(root, name)
    except factory_update.UpdateError as e:
        raise HealthError(str(e)) from None


def reverted_subjects(root, config):
    """The subject of every commit that a commit on origin/<base_branch> reverts."""
    base = config.get("base_branch")
    if not isinstance(base, str) or not base:
        raise HealthError(f"base_branch must be a branch name, found "
                          f"{factory_config.quote(base)}")
    tip = resolve(root, f"refs/remotes/origin/{base}")
    if tip is None:
        raise HealthError(one_line(f"origin/{base} does not resolve in {Path(root).as_posix()}"))
    shas = []
    for message in git_text(root, "log", "--format=%B%x00", tip).split("\0"):
        for line in message.splitlines():
            match = REVERT_LINE.match(line)
            if match:
                shas.append(match.group(1))
    subjects = set()
    for sha in dict.fromkeys(shas):
        full = resolve(root, sha)
        if full is not None:
            subjects.add(git_text(root, "log", "-1", "--format=%s", full).strip())
    return subjects


def belongs(subject, pr, branch):
    """Whether a commit subject is the merge or squash commit of the job's PR."""
    merge = MERGE_SUBJECT.fullmatch(subject)
    if merge and int(merge.group(1)) == pr and merge.group(2) == branch:
        return True
    squash = SQUASH_SUBJECT.search(subject)
    return squash is not None and int(squash.group(1)) == pr


def revert_events(window, root, config):
    """One `reverts` event per merged window job with a PR; git runs only when one exists."""
    jobs = merged_with_pr(window)
    if not jobs:
        return []
    subjects = reverted_subjects(root, config)
    return [Event(ESCAPE_WHO, "reverts", job_id,
                  any(belongs(s, record["pr"], record.get("branch")) for s in subjects),
                  parse_time(record.get("started_at")))
            for job_id, record in jobs]


# ---- merged fixes ------------------------------------------------------------

@dataclass
class Fix:
    job: str
    ended: object
    ended_at: str
    lines: frozenset
    exposure: str = None


def body_list(text):
    """The issue snapshot's ## Body section lines in order, trailing whitespace removed."""
    lines = text.lstrip("﻿").splitlines()
    stripped = [line.rstrip() for line in lines]
    if BODY not in stripped:
        return []
    body = []
    for line in stripped[stripped.index(BODY) + 1:]:
        if line == COMMENTS:
            break
        body.append(line)
    return body


def body_lines(text):
    """The issue snapshot's ## Body section lines, trailing whitespace removed."""
    return frozenset(body_list(text))


def quoted_exposure(body):
    """The condition of the first quoted body line `> <exposure marker>`, or None."""
    return exposure_of(line[2:] for line in body if line.startswith("> "))


def merged_fixes(jobs_dir):
    """Every merged job, in the window or not, with a readable end time and issue snapshot."""
    fixes = []
    for folder in factory_ledger.all_jobs(jobs_dir):
        record = job_record(folder)
        if record is None or record.get("stage") != "merged":
            continue
        ended = parse_time(record.get("ended_at"))
        if ended is None:
            continue
        text = factory_ledger.file_text(folder / factory_ledger.SNAPSHOT)
        if text is None:
            continue
        body = body_list(text)
        fixes.append(Fix(folder.name, ended, record["ended_at"], frozenset(body),
                         quoted_exposure(body)))
    return fixes


def fix_for(fixes, who, kind):
    """The latest-ending fix whose body quotes the (who, kind) marker, or None."""
    line = f"> {marker(who, kind)}"
    found = None
    for fix in fixes:
        if line in fix.lines and (found is None or fix.ended > found.ended):
            found = fix
    return found


# ---- report ------------------------------------------------------------------

def per_100_calls(items):
    """Errors per 100 tool calls over the events with usable calls, or None with no calls."""
    usable = [e for e in items if e.calls is not None]
    calls = sum(e.calls for e in usable)
    errors = sum(e.errors for e in usable)
    return errors, calls, round(100 * errors / calls, 2) if calls else None


def tool_error_fields(items, everything, fix):
    """The per-call fields of a `tool-errors` row (019 US1.3, US1.7), over its counted runs."""
    errors, calls, rate = per_100_calls(items)
    fields = {
        "tool_errors": errors,
        "tool_calls": calls,
        "per_100_calls": rate,
        "runs_without_calls": sum(1 for e in items if e.calls is None),
        "before_runs": None,
        "before_per_100_calls": None,
    }
    if fix is not None:
        earlier = sorted((e for e in everything if e.time is not None and e.time < fix.ended),
                         key=lambda e: e.time)
        before = earlier[-len(items):] if items else []
        fields["before_runs"] = len(before)
        fields["before_per_100_calls"] = per_100_calls(before)[2]
    return fields


def health_rows(events, fixes, limits, notes=None):
    """Every (who, kind) row with a counted run, sorted by failures, then who, then kind.

    A fix with a known exposure condition counts failures over the exposed runs only;
    a fix with an unknown one counts as if it had no marker, with one line in notes per
    fix job.
    """
    groups = {}
    for event in events:
        groups.setdefault((event.who, event.kind), []).append(event)
    rows = []
    unknown = {}
    for (who, kind), everything in groups.items():
        items = everything
        fix = fix_for(fixes, who, kind)
        exposure = count = None
        status = "open"
        if fix is not None:
            items = [e for e in items if e.time is not None and e.time > fix.ended]
            if not items:
                continue
            status = "fixed"
        runs = len(items)
        if fix is not None and fix.exposure in EXPOSURES:
            exposure = fix.exposure
            items = [e for e in items if exposed(e, exposure, fix.ended)]
            count = len(items)
            if not items:
                status = "untested"
        elif fix is not None and fix.exposure is not None:
            unknown.setdefault(fix.job, fix.exposure)
        failures = sum(1 for e in items if e.failed)
        jobs = sorted({e.job for e in items if e.failed})
        row = {
            "who": who,
            "kind": kind,
            "runs": runs,
            "failures": failures,
            "rate": round(failures / len(items), 3) if items else None,
            "jobs": jobs,
            "flagged": kind not in UNFLAGGED and failures >= limits["min_count"]
                       and len(jobs) >= limits["min_jobs"],
            "fixed_at": fix.ended_at if fix is not None else None,
            "fix_job": fix.job if fix is not None else None,
            "exposure": exposure,
            "exposed": count,
            "status": status,
        }
        if kind == "tool-errors":
            row.update(tool_error_fields(items, everything, fix))
        rows.append(row)
    rows.sort(key=lambda row: (-row["failures"], row["who"], row["kind"]))
    if notes is not None:
        notes += [unknown_exposure(TOOL, job, condition) for job, condition in sorted(unknown.items())]
    return rows


def short_id(job_id):
    return job_id.split("-", 1)[0]


def pattern_line(row):
    ids = ",".join(short_id(job) for job in row["jobs"])
    line = (f"PATTERN  {row['who']}  {row['kind']}  {row['failures']}/{row['runs']} runs  "
            f"{len(row['jobs'])} jobs  {ids}")
    if row["kind"] == "tool-errors":
        rate = row["per_100_calls"]
        figure = "-" if rate is None else f"{rate:.2f}"
        line += f"  {figure} errors/100 calls"
    return line


def untested_line(row):
    return (f"UNTESTED  {row['who']}  {row['kind']}  0/{row['runs']} runs exposed  "
            f"{row['exposure']}  fix {short_id(row['fix_job'])}")


def text_lines(rows):
    """The PATTERN lines, then the UNTESTED lines, then HEALTH: OK without a PATTERN line."""
    patterns = [pattern_line(row) for row in rows if row["flagged"]]
    untested = [untested_line(row) for row in rows if row["status"] == "untested"]
    return patterns + untested + ([] if patterns else ["HEALTH: OK"])


def diagnose_lines(result, root, host, today, proposals=(), free=None):
    """US2: a DIAGNOSE line and the prompt line per flagged row, or a SKIP line.

    A row with an open proposal for its pattern is skipped first, then the
    existing-file and taken-name skips apply, then at most `free` rows are kept.
    """
    folder = Path(root) / "factory" / "health" / "diagnoses"
    records = result["run_records"] or "none"
    lines = []
    taken = {}
    proposed = {}
    for number, who, kind in proposals:
        proposed.setdefault((who, kind), number)
    kept = 0
    for row in result["rows"]:
        if not row["flagged"]:
            continue
        who, kind = row["who"], row["kind"]
        if (who, kind) in proposed:
            lines.append(f"SKIP {who} {kind}: proposal #{proposed[(who, kind)]} is open")
            continue
        name = f"{today.isoformat()}-{who.split('/', 1)[0]}-{kind}"
        path = folder / f"{name}.md"
        if name in taken:
            lines.append(f"SKIP {who} {kind}: {name} is taken by {taken[name]}")
            continue
        taken[name] = f"{who} {kind}"
        if path.exists():
            lines.append(f"SKIP {who} {kind}: {path.as_posix()} exists")
            continue
        if free is not None and kept >= free:
            lines.append(f"SKIP {who} {kind}: no free proposal slot")
            continue
        kept += 1
        lines.append(f"DIAGNOSE {name} {path.as_posix()}")
        lines.append(f"Diagnose: {who} {kind}. Jobs: {','.join(row['jobs'])}. "
                     f"Main checkout: {Path(root).as_posix()}. Run records: {records}. "
                     f"Host: {host}. Date: {today.isoformat()}.")
    return lines or ["HEALTH: OK"]


def report(jobs_dir, config, adapter, last, use_fixes, env, notes=None):
    """The JSON report (019 US1.3) for the window; unknown exposure conditions go to notes."""
    jobs_dir = Path(jobs_dir)
    limits = settings(config)
    if last is not None:
        limits["window"] = last
    window = read_window(window_jobs(jobs_dir, limits["window"]))
    events = []
    for folder, rows in window:
        events += job_events(folder, rows, adapter, limits["loop_threshold"])
    events += revert_events(window, Path(os.path.abspath(jobs_dir)).parent.parent, config)
    fixes = merged_fixes(jobs_dir) if use_fixes else []
    location = factory_hosts.run_records_location(adapter, jobs_dir.parent.parent, env)
    return {
        "window": limits["window"],
        "thresholds": {"min_count": limits["min_count"], "min_jobs": limits["min_jobs"]},
        "job_ids": [folder.name for folder, _ in window],
        "run_records": location.as_posix() if location is not None else None,
        "rows": health_rows(events, fixes, limits, notes),
    }


# ---- command line ------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def __init__(self, *args, out=None, err=None, **kwargs):
        self.out = out
        self.err = err
        super().__init__(*args, **kwargs)

    def print_help(self, file=None):
        super().print_help(file or self.out)

    def error(self, message):
        print(one_line(f"{TOOL}: {message}; {self.format_usage()}"), file=self.err)
        sys.exit(2)


def positive(text):
    if not (text.isascii() and text.isdigit() and int(text) >= 1):
        raise argparse.ArgumentTypeError(f"N must be a positive integer, found {text!r}")
    return int(text)


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         adapter=None, env=None, out=None, err=None, today=None, forge=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    env = os.environ if env is None else env
    parser = Parser(prog=TOOL, description="Health: flag failures that repeat across jobs.",
                    allow_abbrev=False, out=out, err=err)
    parser.add_argument("--last", type=positive, metavar="N",
                        help="count the last N jobs instead of the configured window")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print every row as JSON")
    output.add_argument("--diagnose", action="store_true",
                        help="print a diagnosis name, path and prompt per flagged row")
    parser.add_argument("--all", action="store_true", help="ignore merged fixes")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    jobs_dir = factory_ledger.JOBS_DIR if jobs_dir is None else jobs_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if adapter is None:
            adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        notes = []
        result = report(jobs_dir, config, adapter, args.last, not args.all, env, notes)
        if args.diagnose:
            root = Path(os.path.abspath(jobs_dir)).parent.parent
            proposals = open_proposals(factory_forge.Forge() if forge is None else forge, root)
            lines = diagnose_lines(result, root, config["host"],
                                   date.today() if today is None else today,
                                   proposals, free_slots(proposals, settings(config)))
        elif not args.json:
            lines = text_lines(result["rows"])
    except (HealthError, factory_ledger.Refusal, factory_config.ConfigError,
            factory_hosts.HostError, factory_forge.ForgeError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    for note in notes:
        print(one_line(note), file=err)
    if args.json:
        print(json.dumps(result, indent=2), file=out)
    else:
        for line in lines:
            print(line, file=out)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
