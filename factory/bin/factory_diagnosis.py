"""Diagnoses: file or apply a diagnosis's fix, with humans in control (spec 019, User Story 3),
and check applied local rules against their predictions (spec 020).

Every command that takes a diagnosis checks it with one parser (FR-001 to
FR-005): the header lines PATTERN, JOBS, FIX and the optional SCOPE up to the
first blank line, then the sections Summary, Evidence, Root cause, Category,
Fix and Prediction in order and none empty, and last Issue (factory scope) or
Local change (project scope), which holds everything after its heading. With
FIX: yes the Prediction starts with its one parseable line, the Issue starts
with `### <title>` and a body, and the Local change's fenced blocks each name
their target as the info string, once. The diagnosis name is the file name
without `.md`.

    proposals         lists `PROPOSAL  #<n>  <who>  <kind>` for each open issue
                      labeled factory:proposed, then `SLOTS  <free>/<max>`
                      (health.max_open_proposals); it writes nothing.
    propose           files a FIX: yes, SCOPE: factory diagnosis's Issue as an
                      issue labeled only factory:proposed (made to exist first),
                      with the pattern marker as the body's last line, while a
                      proposal slot is free, and prints `filed <url>`. In an
                      install (factory/UPSTREAM exists) the body opens with a
                      note that the fix belongs upstream, and the line names
                      the propose-upstream command.
    propose-upstream  in an install, shows the upstream repository, the title
                      and the Root cause, Fix and Prediction sections, always
                      asks for confirmation on stdin, then files them upstream
                      with no label. Run by a human only.
    apply             checks a SCOPE: project diagnosis's blocks and the
                      repository, shows a unified diff, asks unless --yes,
                      writes factory/config.local.json (merged key by key) or
                      appends to factory/local/<name>.md, and commits
                      `Local rule: <who> <kind>`. Run by a human only.
    mode              makes apply's diagnosis-only checks and prints APPLY, or
                      MANUAL when the Local change has no block; it reads only
                      the diagnosis.
    rules             the rules report (spec 020): for each distinct id of a
                      `<!-- factory-rule: <id> -->` line in factory/local/*.md,
                      sorted, counts its diagnosis's predicted (who, kind) over
                      every job with an agent-run log, only activity later than
                      the committer time of the oldest commit that added the
                      marker under factory/local, and prints one RULE line per
                      rule (below), or `RULES: none`. It reads files and runs
                      git only, never the forge or the host's run records, and
                      ignores merged health fixes. Factory-scope fixes (filed
                      issues) aren't checked yet. When the diagnosis's Local
                      change holds an exposure marker `<!-- factory-exposure:
                      <condition> -->` with a known condition, only the runs
                      that meet it count (health's exposure rules, the rule
                      start as reference), and the line ends with
                      `  exposure <condition>`; an unknown condition counts as
                      no marker, with one stderr line.

    RULE  <id>  <who> <kind>  <before> -> <now> (<failures>/<runs>)  target <t>  <status>
    RULE  <id>  no-diagnosis | no-prediction | uncommitted

The status is ok (now at or below the target), missed, or too-few-runs (fewer
than the prediction's n runs, exposed runs with a condition; now is `-` with no
runs).

Bodies go to the forge client on stdin; no diagnosis text but the one-line
title is ever an argument. Nothing ever adds the queue label (constitution IV).

    python3 -B factory_diagnosis.py proposals
    python3 -B factory_diagnosis.py propose <diagnosis>
    python3 -B factory_diagnosis.py propose-upstream <diagnosis>
    python3 -B factory_diagnosis.py apply <diagnosis> [--yes]
    python3 -B factory_diagnosis.py mode <diagnosis>
    python3 -B factory_diagnosis.py rules

Exit codes: 0 done, 1 a refusal or failure (one line on stderr), 2 usage error.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import difflib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import factory_config
import factory_forge
import factory_health
import factory_hosts
import factory_ledger
import factory_update

TOOL = "factory_diagnosis"
COMMANDS = ("proposals", "propose", "propose-upstream", "apply", "mode", "rules")
USAGE = ("usage: factory_diagnosis.py proposals | propose <diagnosis> | "
         "propose-upstream <diagnosis> | apply <diagnosis> [--yes] | mode <diagnosis> | rules")
HEADERS = ("PATTERN", "JOBS", "FIX", "SCOPE")
HEADER_LINE = re.compile(r"([A-Z]+): ?(.*)")
SECTIONS = ("Summary", "Evidence", "Root cause", "Category", "Fix", "Prediction")
LAST = {"factory": "Issue", "project": "Local change"}
CATEGORIES = ("specification", "handoff between agents", "verification", "environment", "model")
PREDICTION = re.compile(r"`(\S+) (\S+)`: (\d+)/(\d+) \(([^()\s]+)\) now, target ([^\s,]+), "
                        r"over (\d+) runs\.?")
RATE = re.compile(r"([0-9]+(?:\.[0-9]+)?)(%?)")
FENCE = re.compile(r"(`{3,})(.*)")
LOCAL_CONFIG = "factory/config.local.json"
ADDITIONS = re.compile(r"factory/local/[a-z][a-z0-9-]*\.md")
LOCAL_DIR = "factory/local"
DIAGNOSES_DIR = "factory/health/diagnoses"
RULE_LINE = re.compile(r"<!-- factory-rule: (\S+) -->")
DRIVE = re.compile(r"[A-Za-z]:")
FORGE_REPO = re.compile(r"https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?")
UPSTREAM_COMMAND = "python3 -B factory/bin/factory_diagnosis.py propose-upstream"
INSTALL_NOTE = ("This fix belongs upstream, in the factory itself. Don't build it in this "
                "project: it is filed here so the project can track it.")
YES = ("y", "yes")


class Usage(Exception):
    """A usage error. Its message is the one line to print, before the usage."""


class Refusal(Exception):
    """A refusal or a failure. Its message is the one line to print."""


def one_line(text):
    return factory_config.one_line(text)


# ---- the diagnosis -------------------------------------------------------------

@dataclass
class Diagnosis:
    path: str
    name: str
    who: str
    kind: str
    jobs: list
    fix: bool
    scope: str
    sections: dict
    title: str = None
    body: str = None
    blocks: list = field(default_factory=list)


def trim_blank(lines):
    """lines without their leading and trailing blank lines."""
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def read_lines(path):
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise Refusal(f"{path}: cannot read: {e.strerror or e}") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal(f"{path}: not UTF-8") from None
    return text.lstrip("﻿").replace("\r\n", "\n").split("\n")


def parse_header(lines, fail):
    """The header values and the index of the line after the blank line that ends it."""
    values = {}
    for index, line in enumerate(lines):
        if not line.strip():
            break
        match = HEADER_LINE.fullmatch(line.rstrip())
        if not match or match.group(1) not in HEADERS:
            fail(f"unknown header line {line.strip()!r}")
        if match.group(1) in values:
            fail(f"duplicate header line {match.group(1)}")
        values[match.group(1)] = match.group(2).strip()
    else:
        fail("no blank line after the header")
    for name in HEADERS[:3]:
        if name not in values:
            fail(f"missing header line {name}")
    return values, index + 1


def parse_sections(lines, last, fail):
    """{name: content lines} for the FR-001 sections, in order; the last takes everything after it."""
    known = set(SECTIONS) | set(LAST.values())
    expected = SECTIONS + (last,)
    headings = []
    for index, line in enumerate(lines):
        name = line[3:].rstrip() if line.startswith("## ") else None
        if name in known and line.rstrip() == f"## {name}":
            headings.append((name, index))
            if name == last:
                break
        elif not headings and line.strip():
            fail(f"text before ## {SECTIONS[0]}")
    seen = [name for name, _ in headings]
    for position, name in enumerate(expected):
        if position >= len(headings):
            fail(f"missing section ## {name}")
        found = headings[position][0]
        if found == name:
            continue
        if position == len(expected) - 1 and found in LAST.values():
            scope = "factory" if last == LAST["factory"] else "project"
            fail(f"the last section must be ## {last} for SCOPE: {scope}, found ## {found}")
        if name not in seen:
            fail(f"missing section ## {name}")
        fail(f"section ## {found} is out of order")
    sections = {}
    for position, (name, index) in enumerate(headings):
        end = headings[position + 1][1] if position + 1 < len(headings) else len(lines)
        content = trim_blank(lines[index + 1:end])
        if not content:
            fail(f"empty section ## {name}")
        sections[name] = content
    return sections


def parse_blocks(lines, fail):
    """The fenced blocks of a Local change: [(target, text)], in order (FR-004)."""
    blocks = []
    targets = set()
    index = 0
    while index < len(lines):
        match = FENCE.fullmatch(lines[index].rstrip())
        index += 1
        if not match:
            continue
        fence, target = match.group(1), match.group(2).strip()
        if not target:
            fail("a local-change fence has no info string")
        content = []
        while True:
            if index >= len(lines):
                fail(f"the block for {target} has no closing fence")
            line = lines[index].rstrip()
            index += 1
            if len(line) >= len(fence) and set(line) == {"`"}:
                break
            content.append(lines[index - 1])
        if target in targets:
            fail(f"two blocks for {target}")
        targets.add(target)
        blocks.append((target, "".join(f"{line}\n" for line in content)))
    return blocks


def read_rate(text):
    """The rate text as a decimal from 0 to 1 (from `0.75` or `75%`), else None."""
    match = RATE.fullmatch(text)
    if not match:
        return None
    value = float(match.group(1)) / (100 if match.group(2) else 1)
    return value if value <= 1 else None


def load(path):
    """The checked diagnosis at path, or a Refusal naming the first problem."""
    def fail(problem):
        raise Refusal(f"{path}: {problem}")

    lines = read_lines(path)
    values, start = parse_header(lines, fail)
    pattern = values["PATTERN"].split()
    if len(pattern) != 2 or "/" not in pattern[0][1:-1]:
        fail(f"PATTERN must be <agent>/<model> <kind>, found {values['PATTERN']!r}")
    who, kind = pattern
    if kind not in factory_health.KINDS:
        fail(f"PATTERN kind {kind!r} is not one of {', '.join(factory_health.KINDS)}")
    jobs = [job.strip() for job in values["JOBS"].split(",")]
    if not all(jobs) or any(" " in job for job in jobs):
        fail(f"JOBS must be comma-separated short ids, found {values['JOBS']!r}")
    if values["FIX"] not in ("yes", "none"):
        fail(f"FIX must be yes or none, found {values['FIX']!r}")
    scope = values.get("SCOPE", "factory")
    if scope not in LAST:
        fail(f"SCOPE must be project or factory, found {scope!r}")
    last = LAST[scope]
    sections = parse_sections(lines[start:], last, fail)
    category = " ".join(sections["Category"]).strip().lower()
    if category.endswith("."):
        category = category[:-1]
    if len(sections["Category"]) != 1 or category not in CATEGORIES:
        fail(f"## Category must be one of {', '.join(CATEGORIES)}")
    diagnosis = Diagnosis(str(path), Path(path).name.removesuffix(".md"), who, kind, jobs,
                          values["FIX"] == "yes", scope, sections)
    if not diagnosis.fix:
        return diagnosis
    match = PREDICTION.fullmatch(sections["Prediction"][0].strip())
    if not match:
        fail("## Prediction must start with `<who> <kind>`: <failures>/<runs> (<rate>) now, "
             "target <rate>, over <n> runs")
    if (match.group(1), match.group(2)) != (who, kind):
        fail(f"## Prediction names `{match.group(1)} {match.group(2)}`, not the PATTERN")
    if int(match.group(7)) < 1:
        fail("## Prediction must be over at least 1 run")
    for text in (match.group(5), match.group(6)):
        if read_rate(text) is None:
            fail(f"## Prediction rate {text!r} must be a decimal from 0 to 1 "
                 "or a percent from 0% to 100%")
    if scope == "factory":
        content = sections[last]
        if not content[0].startswith("### ") or not content[0][4:].strip():
            fail("## Issue must start with ### <title>")
        diagnosis.title = content[0][4:].strip()
        body = trim_blank(content[1:])
        if not body:
            fail("## Issue has an empty body")
        diagnosis.body = "\n".join(body)
    else:
        diagnosis.blocks = parse_blocks(sections[last], fail)
    return diagnosis


def section_text(diagnosis, name):
    return f"## {name}\n" + "\n".join(diagnosis.sections[name]) + "\n"


# ---- proposals and propose ----------------------------------------------------------

def is_install(root):
    return (Path(root) / factory_update.PIN).is_file()


def proposals(root, config, forge, out):
    limit = factory_health.settings(config)["max_open_proposals"]
    found = factory_health.open_proposals(forge, root)
    for number, who, kind in found:
        print(f"PROPOSAL  #{number}  {who}  {kind}", file=out)
    print(f"SLOTS  {max(0, limit - len(found))}/{limit}", file=out)
    return 0


def propose(root, config, forge, path, out):
    diagnosis = load(path)
    if not diagnosis.fix:
        raise Refusal(f"{path}: FIX: none has nothing to propose")
    if diagnosis.scope == "project":
        raise Refusal(f"{path}: SCOPE: project is a local change, not a proposal; "
                      f"see the mode command")
    if diagnosis.title.lower() == factory_update.ISSUE_TITLE.lower():
        raise Refusal(f"{path}: the title {diagnosis.title!r} is the update issue's title")
    limit = factory_health.settings(config)["max_open_proposals"]
    found = factory_health.open_proposals(forge, root)
    if len(found) >= limit:
        raise Refusal(f"{len(found)} proposals are open and max_open_proposals is {limit}; "
                      f"nothing filed")
    install = is_install(root)
    body = f"{diagnosis.body}\n\n{factory_health.marker(diagnosis.who, diagnosis.kind)}\n"
    if install:
        body = f"{INSTALL_NOTE}\n\n{body}"
    forge.ensure_label(str(root), factory_health.PROPOSED_LABEL)
    issue = forge.create_labeled_issue(str(root), diagnosis.title, body,
                                       factory_health.PROPOSED_LABEL)
    line = f"filed {issue['url']}"
    if install:
        line += f" (upstream: {UPSTREAM_COMMAND} {path})"
    print(line, file=out)
    return 0


def forge_repo(config):
    """<owner>/<repo> of the configured upstream, a forge repository URL (ADR 0050)."""
    try:
        url = factory_update.upstream_url(None, config)
    except factory_update.UpdateError as e:
        raise Refusal(f"no usable upstream URL: {e}") from None
    match = FORGE_REPO.fullmatch(url)
    if not match or {match.group(1), match.group(2)} & {".", ".."}:
        raise Refusal(f"upstream_url {factory_update.redact(url)!r} is not a forge repository "
                      f"URL https://github.com/<owner>/<repo>")
    return f"{match.group(1)}/{match.group(2)}"


def confirmed(stdin, out, question):
    print(f"{question} [y/N]", file=out)
    out.flush()
    answer = stdin.readline()
    return answer.strip().lower() in YES


def propose_upstream(root, config, forge, path, stdin, out):
    if not is_install(root):
        raise Refusal(f"not an install: no {factory_update.PIN}; propose-upstream files a fix "
                      f"upstream from an installed project only")
    diagnosis = load(path)
    if not diagnosis.fix:
        raise Refusal(f"{path}: FIX: none has nothing to propose")
    if diagnosis.scope == "project":
        raise Refusal(f"{path}: SCOPE: project is a local change, not a factory fix")
    repo = forge_repo(config)
    body = "\n".join(section_text(diagnosis, name)
                     for name in ("Root cause", "Fix", "Prediction"))
    print(f"Upstream: {repo}", file=out)
    print(f"Title: {diagnosis.title}", file=out)
    print("", file=out)
    print(body, file=out)
    if not confirmed(stdin, out, f"File this issue in {repo}?"):
        raise Refusal("not confirmed; nothing filed")
    issue = forge.create_repo_issue(str(root), repo, diagnosis.title, body)
    print(f"filed {issue['url']}", file=out)
    return 0


# ---- mode and apply -----------------------------------------------------------------

def check_target(target):
    parts = target.split("/")
    if (target.startswith("/") or DRIVE.match(target) or "\\" in target or ".." in parts):
        raise Refusal(f"target {target} resolves outside the factory folder")
    if target != LOCAL_CONFIG and not ADDITIONS.fullmatch(target):
        raise Refusal(f"target {target} is not an allowed target ({LOCAL_CONFIG} or "
                      f"factory/local/<name>.md)")


def local_change(path):
    """apply's diagnosis-only checks (US3.8): the checked blocks, [(target, block)]."""
    diagnosis = load(path)
    if diagnosis.scope != "project":
        raise Refusal(f"{path}: SCOPE: factory is an issue, not a local change; "
                      f"see the propose command")
    if not diagnosis.fix:
        raise Refusal(f"{path}: FIX: none has no fix to apply")
    blocks = []
    for target, text in diagnosis.blocks:
        try:
            check_target(target)
        except Refusal as e:
            raise Refusal(f"{path}: {e}") from None
        if target == LOCAL_CONFIG:
            try:
                value = json.loads(text)
            except (ValueError, RecursionError):
                raise Refusal(f"{path}: the block for {target} is not valid JSON") from None
            if not isinstance(value, dict):
                raise Refusal(f"{path}: the block for {target} is not a JSON object")
            blocks.append((target, value))
        else:
            marker = rule_marker(diagnosis)
            if text.split("\n", 1)[0] != marker:
                raise Refusal(f"{path}: the block for {target} must start with the line "
                              f"{marker}")
            blocks.append((target, text))
    return diagnosis, blocks


def rule_marker(diagnosis):
    return f"<!-- factory-rule: {diagnosis.name} -->"


def mode(path, out):
    _, blocks = local_change(path)
    print("APPLY" if blocks else "MANUAL", file=out)
    return 0


def git(root, *args):
    try:
        return factory_update.git(root, *args, check=False)
    except factory_update.UpdateError as e:
        raise Refusal(str(e)) from None


def git_ok(root, *args):
    code, stdout = git(root, *args)
    if code != 0:
        raise Refusal(f"git {args[0]} failed (exit {code})")
    return stdout.decode("utf-8", "replace")


def inside(path, folder):
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


def read_text(path):
    try:
        return path.read_bytes().decode("utf-8")
    except OSError as e:
        raise Refusal(f"cannot read {path.as_posix()}: {e.strerror or e}") from None
    except UnicodeDecodeError:
        raise Refusal(f"{path.as_posix()} is not UTF-8") from None


def new_content(root, diagnosis, target, block):
    """(old text or None, new text) for one target; a Refusal when it is already applied."""
    path = Path(root) / target
    old = read_text(path) if path.exists() else None
    if target == LOCAL_CONFIG:
        existing = {}
        if old is not None:
            try:
                existing = json.loads(old)
            except (ValueError, RecursionError):
                raise Refusal(f"{target} is not valid JSON") from None
            if not isinstance(existing, dict):
                raise Refusal(f"{target} is not a JSON object")
        merged = factory_config.merge(existing, block)
        if merged == existing:
            raise Refusal(f"already applied: the block for {target} changes nothing")
        return old, json.dumps(merged, indent=2) + "\n"
    marker = rule_marker(diagnosis)
    if old is not None and marker in (line.strip() for line in old.splitlines()):
        raise Refusal(f"already applied: {target} already holds {marker}")
    if old is None:
        return None, block
    return old, old + ("" if old.endswith("\n") or not old else "\n") + block


def apply(root, path, yes, stdin, out):
    diagnosis, blocks = local_change(path)
    if not blocks:
        raise Refusal(f"{path}: the local change has no block; make the fix by hand, as "
                      f"## Fix describes")
    if git(root, "rev-parse", "--is-inside-work-tree")[1].decode().strip() != "true":
        raise Refusal(f"{Path(root).as_posix()} is not a git work tree")
    if git_ok(root, "status", "--porcelain", "--untracked-files=no").strip():
        raise Refusal("the working tree has uncommitted changes to tracked files; "
                      "commit or stash them first")
    factory = os.path.realpath(Path(root) / "factory")
    changes = []
    for target, block in blocks:
        full = Path(root) / target
        if not inside(os.path.realpath(full), factory):
            raise Refusal(f"target {target} resolves outside the factory folder")
        if full.exists() and git(root, "ls-files", "--error-unmatch", "--", target)[0] != 0:
            raise Refusal(f"target {target} exists but is not tracked")
        old, new = new_content(root, diagnosis, target, block)
        changes.append((target, old, new))
    for target, old, new in changes:
        diff = difflib.unified_diff((old or "").splitlines(keepends=True),
                                    new.splitlines(keepends=True), f"a/{target}", f"b/{target}")
        for line in diff:
            out.write(line if line.endswith("\n") else line + "\n")
    if not yes and not confirmed(stdin, out, "Apply and commit this local change?"):
        raise Refusal("not confirmed; nothing applied")
    for target, _, new in changes:
        full = Path(root) / target
        full.parent.mkdir(parents=True, exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(new)
    targets = [target for target, _, _ in changes]
    git_ok(root, "add", "--", *targets)
    message = f"Local rule: {diagnosis.who} {diagnosis.kind}"
    git_ok(root, "commit", "-q", "-m", message, "--", *targets)
    short = git_ok(root, "rev-parse", "--short", "HEAD").strip()
    print(f"committed {short}: {message}", file=out)
    return 0


# ---- rules (spec 020) ---------------------------------------------------------------

def rule_ids(root):
    """Every distinct rule id marked in factory/local/*.md, sorted (020 FR-002)."""
    ids = set()
    for path in sorted((Path(root) / LOCAL_DIR).glob("*.md")):
        if not path.is_file():
            continue
        for line in read_lines(path):
            match = RULE_LINE.fullmatch(line.strip())
            if match:
                ids.add(match.group(1))
    return sorted(ids)


def prediction(root, rule):
    """(who, kind, rate, target, n) of the rule's diagnosis, or the status line's word.

    Only the header lines up to the first blank line and the Prediction section
    are read, so an unrelated formatting problem doesn't hide the rule.
    """
    if rule in (".", "..") or "/" in rule or "\\" in rule:
        return "no-diagnosis"
    path = Path(root) / DIAGNOSES_DIR / f"{rule}.md"
    if not path.is_file():
        return "no-diagnosis"
    try:
        lines = read_lines(path)
    except Refusal:
        return "no-prediction"
    pattern = None
    for line in lines:
        if not line.strip():
            break
        match = HEADER_LINE.fullmatch(line.rstrip())
        if match and match.group(1) == "PATTERN":
            pattern = match.group(2).split()
    if (pattern is None or len(pattern) != 2 or "/" not in pattern[0][1:-1]
            or pattern[1] not in factory_health.KINDS):
        return "no-prediction"
    stripped = [line.rstrip() for line in lines]
    if "## Prediction" not in stripped:
        return "no-prediction"
    start = stripped.index("## Prediction") + 1
    first = next((line.strip() for line in lines[start:] if line.strip()), "")
    match = PREDICTION.fullmatch(first)
    if not match or [match.group(1), match.group(2)] != pattern or int(match.group(7)) < 1:
        return "no-prediction"
    rate, target = read_rate(match.group(5)), read_rate(match.group(6))
    if rate is None or target is None:
        return "no-prediction"
    return pattern[0], pattern[1], rate, target, int(match.group(7))


def rule_start(root, rule):
    """The committer time of the oldest commit adding the rule's marker under factory/local."""
    marker = f"<!-- factory-rule: {rule} -->"
    times = git_ok(root, "log", f"-S{marker}", "--reverse", "--format=%cI", "--",
                   LOCAL_DIR).split()
    if not times:
        return None
    moment = factory_health.parse_time(times[0])
    if moment is None:
        raise Refusal(f"git log printed an unreadable commit time {times[0]!r}")
    return moment


def rule_exposure(root, rule):
    """The condition of the first line of the rule's diagnosis's ## Local change section
    that, stripped, matches the exposure marker, or None."""
    try:
        lines = read_lines(Path(root) / DIAGNOSES_DIR / f"{rule}.md")
    except Refusal:
        return None
    stripped = [line.rstrip() for line in lines]
    heading = f"## {LAST['project']}"
    if heading not in stripped:
        return None
    return factory_health.exposure_of(line.strip()
                                      for line in lines[stripped.index(heading) + 1:])


def rule_line(rule, found, start, events, exposure=None):
    """The RULE line; with a known exposure condition only the exposed events count."""
    if isinstance(found, str):
        return f"RULE  {rule}  {found}"
    if start is None:
        return f"RULE  {rule}  uncommitted"
    who, kind, rate, target, n = found
    counted = [e for e in events
               if (e.who, e.kind) == (who, kind) and e.time is not None and e.time > start]
    if exposure is not None:
        counted = [e for e in counted if factory_health.exposed(e, exposure, start)]
    runs = len(counted)
    failures = sum(1 for e in counted if e.failed)
    now = f"{failures / runs:.3f}" if runs else "-"
    if runs < n:
        status = "too-few-runs"
    else:
        status = "ok" if failures / runs <= target else "missed"
    line = (f"RULE  {rule}  {who} {kind}  {rate:.3f} -> {now} ({failures}/{runs})  "
            f"target {target:.3f}  {status}")
    return line if exposure is None else f"{line}  exposure {exposure}"


def rules(root, config, adapter, out, err):
    """020 US1: per applied local rule, its prediction against the activity after its commit."""
    ids = rule_ids(root)
    if not ids:
        print("RULES: none", file=out)
        return 0
    if git(root, "rev-parse", "--is-inside-work-tree")[1].decode().strip() != "true":
        raise Refusal(f"{Path(root).as_posix()} is not a git work tree")
    committed = git(root, "rev-parse", "-q", "--verify", "HEAD")[0] == 0
    threshold = factory_health.settings(config)["loop_threshold"]
    events = []
    for folder, runs in factory_health.read_window(
            factory_health.log_jobs(Path(root) / "factory" / "jobs")):
        events += factory_health.job_events(folder, runs, adapter, threshold)
    for rule in ids:
        found = prediction(root, rule)
        start = rule_start(root, rule) if committed and not isinstance(found, str) else None
        exposure = rule_exposure(root, rule) if start is not None else None
        if exposure is not None and exposure not in factory_health.EXPOSURES:
            print(one_line(factory_health.unknown_exposure(TOOL, rule, exposure)), file=err)
            exposure = None
        print(rule_line(rule, found, start, events, exposure), file=out)
    return 0


# ---- command line ------------------------------------------------------------

def parse_args(argv):
    """(command, diagnosis path or None, yes)."""
    if not argv:
        raise Usage("no command")
    command, rest = argv[0], list(argv[1:])
    if command not in COMMANDS:
        raise Usage(f"unknown command {command!r}")
    yes = False
    options = [arg for arg in rest if arg.startswith("-")]
    for option in options:
        if option != "--yes" or command != "apply":
            raise Usage(f"{command} takes no option {option}")
        if yes:
            raise Usage("--yes given twice")
        yes = True
        rest.remove(option)
    if command in ("proposals", "rules"):
        if rest:
            raise Usage(f"{command} takes no arguments")
        return command, None, yes
    if not rest:
        raise Usage(f"{command} needs a <diagnosis>")
    if len(rest) > 1:
        raise Usage(f"{command} takes one <diagnosis>")
    return command, rest[0], yes


def main(argv=None, root=None, shipped_path=None, local_path=None, hosts_dir=None,
         forge=None, stdin=None, out=None, err=None, adapter=None):
    argv = sys.argv[1:] if argv is None else argv
    stdin = sys.stdin if stdin is None else stdin
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    try:
        command, path, yes = parse_args(argv)
    except Usage as e:
        print(one_line(f"{TOOL}: {e}; {USAGE}"), file=err)
        return 2
    root = factory_config.FACTORY_DIR.parent if root is None else Path(root)
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        if command == "mode":
            return mode(path, out)
        if command == "apply":
            return apply(root, path, yes, stdin, out)
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if command == "rules":
            if adapter is None:
                adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
            return rules(root, config, adapter, out, err)
        forge = factory_forge.Forge() if forge is None else forge
        if command == "proposals":
            return proposals(root, config, forge, out)
        if command == "propose":
            return propose(root, config, forge, path, out)
        return propose_upstream(root, config, forge, path, stdin, out)
    except (Refusal, factory_health.HealthError, factory_config.ConfigError,
            factory_forge.ForgeError, factory_hosts.HostError, factory_ledger.Refusal) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
