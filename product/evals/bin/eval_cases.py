"""Reviewer eval cases: the case format and its check (spec 023 US1).

A case is a folder directly under the cases root (evals/reviewers/<case>/). It
holds case.json, patch.diff (the patch) and spec.md (the job's spec). validate()
checks every case's case.json against the factory's risk, surface and reviewer
names, and checks that its patch applies cleanly at its base commit. The patch
check reads the base tree into a temporary index in the system temp folder, so
it never changes the working tree, the index or any ref.

Every problem is one line, `<case>: <problem>`. Bad input and git failures are
problems, never a traceback. Nothing under evals/ ships.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

CASE_FILE = "case.json"
PATCH_FILE = "patch.diff"
SPEC_FILE = "spec.md"
KEYS = ("source_job", "base", "risk", "surfaces", "reviewers", "expect", "findings")
REQUIRED = KEYS[:-1]
FINDING_KEYS = ("file", "keywords")
EXPECTS = ("PASS", "CHANGES")
CONTROL_SUFFIX = "-control"
BASE_PATTERN = re.compile(r"[0-9a-fA-F]{7,40}")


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


def known(names):
    return ", ".join(sorted(names)) or "none"


def vocabularies(config):
    """The risk levels, surfaces and reviewers named in a factory configuration.

    Risk levels are the keys of routing, surfaces the keys of surface_reviewers,
    and reviewers every key inside both tables' entries.
    """
    routing = config.get("routing")
    surface_reviewers = config.get("surface_reviewers")
    tables = [table for table in (routing, surface_reviewers) if isinstance(table, dict)]
    reviewers = set()
    for table in tables:
        for entry in table.values():
            if isinstance(entry, dict):
                reviewers.update(entry)
    risks = set(routing) if isinstance(routing, dict) else set()
    surfaces = set(surface_reviewers) if isinstance(surface_reviewers, dict) else set()
    return risks, surfaces, reviewers


def non_empty_string(value):
    return isinstance(value, str) and value != ""


def check_names(field, value, names, allow_empty):
    """Problems with a list of distinct names, each one in names."""
    if not isinstance(value, list):
        return [f"{field} must be an array, found {json_type(value)}"]
    if not value and not allow_empty:
        return [f"{field} must not be empty"]
    problems = []
    seen = set()
    for index, name in enumerate(value):
        if not isinstance(name, str):
            problems.append(f"{field}[{index}] must be a string, found {json_type(name)}")
        elif name not in names:
            kind = field[:-1]
            problems.append(f"unknown {kind} {quote(name)}; known: {known(names)}")
        elif name in seen:
            problems.append(f"{field} lists {quote(name)} more than once")
        else:
            seen.add(name)
    return problems


def check_finding(index, finding):
    field = f"findings[{index}]"
    if not isinstance(finding, dict):
        return [f"{field} must be an object, found {json_type(finding)}"]
    problems = [f"{field} is missing {key}" for key in FINDING_KEYS if key not in finding]
    problems += [f"{field} has unknown key {quote(key)}"
                 for key in finding if key not in FINDING_KEYS]
    if "file" in finding and not non_empty_string(finding["file"]):
        problems.append(f"{field}.file must be a non-empty string, "
                        f"found {json_type(finding['file'])}")
    if "keywords" in finding:
        keywords = finding["keywords"]
        if not isinstance(keywords, list):
            problems.append(f"{field}.keywords must be an array, found {json_type(keywords)}")
        elif not keywords:
            problems.append(f"{field}.keywords must not be empty")
        else:
            problems += [f"{field}.keywords[{i}] must be a non-empty string, "
                         f"found {json_type(keyword)}"
                         for i, keyword in enumerate(keywords) if not non_empty_string(keyword)]
    return problems


def check_findings(record):
    expect = record.get("expect")
    if "findings" not in record:
        if expect == "CHANGES":
            return ["findings must be a non-empty array when expect is CHANGES"]
        return []
    findings = record["findings"]
    if not isinstance(findings, list):
        return [f"findings must be an array, found {json_type(findings)}"]
    if expect == "CHANGES" and not findings:
        return ["findings must be a non-empty array when expect is CHANGES"]
    if expect == "PASS" and findings:
        return ["findings must be absent or empty when expect is PASS"]
    problems = []
    for index, finding in enumerate(findings):
        problems += check_finding(index, finding)
    return problems


def check_record(name, record, risks, surfaces, reviewers):
    """Problems with a parsed case.json, each without the case prefix."""
    if not isinstance(record, dict):
        return [f"{CASE_FILE}: must be a JSON object, found {json_type(record)}"]
    problems = [f"missing {key}" for key in REQUIRED if key not in record]
    problems += [f"unknown key {quote(key)}" for key in record if key not in KEYS]
    if "source_job" in record and not non_empty_string(record["source_job"]):
        problems.append(f"source_job must be a non-empty string, "
                        f"found {json_type(record['source_job'])}")
    if "base" in record:
        base = record["base"]
        if not isinstance(base, str):
            problems.append(f"base must be a string, found {json_type(base)}")
        elif not BASE_PATTERN.fullmatch(base):
            problems.append(f"base must be 7 to 40 hexadecimal characters, found {quote(base)}")
    if "risk" in record:
        risk = record["risk"]
        if not isinstance(risk, str):
            problems.append(f"risk must be a string, found {json_type(risk)}")
        elif risk not in risks:
            problems.append(f"unknown risk {quote(risk)}; known: {known(risks)}")
    if "surfaces" in record:
        problems += check_names("surfaces", record["surfaces"], surfaces, allow_empty=True)
    if "reviewers" in record:
        problems += check_names("reviewers", record["reviewers"], reviewers, allow_empty=False)
    if "expect" in record:
        expect = record["expect"]
        if not isinstance(expect, str):
            problems.append(f"expect must be a string, found {json_type(expect)}")
        elif expect not in EXPECTS:
            problems.append(f"expect must be PASS or CHANGES, found {quote(expect)}")
        elif name.endswith(CONTROL_SUFFIX) and expect != "PASS":
            problems.append(f"a {CONTROL_SUFFIX} case must expect PASS, found {quote(expect)}")
    problems += check_findings(record)
    return [f"{CASE_FILE}: {problem}" for problem in problems]


def read_record(path):
    """(record, problem): the parsed case.json, or why it can't be read."""
    try:
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None, f"{CASE_FILE} is missing"
    except OSError as e:
        return None, f"{CASE_FILE} can't be read: {e.strerror or e}"
    except UnicodeDecodeError:
        return None, f"{CASE_FILE} is not UTF-8"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as e:
        return None, f"{CASE_FILE} is not valid JSON: {e}"


def check_file(path):
    """A problem when a case file is missing, empty or unreadable, else None."""
    try:
        if path.stat().st_size == 0:
            return f"{path.name} is empty"
    except FileNotFoundError:
        return f"{path.name} is missing"
    except OSError as e:
        return f"{path.name} can't be read: {e.strerror or e}"
    if not path.is_file():
        return f"{path.name} is not a file"
    return None


def git(repo, args, env=None):
    """(returncode, stderr) of a git command; OSError when git can't start."""
    done = subprocess.run(["git", "-C", str(repo)] + args, capture_output=True,
                          stdin=subprocess.DEVNULL, env=env)
    return done.returncode, done.stderr.decode("utf-8", "replace")


def check_patch(repo, base, patch):
    """A problem when base is no commit in repo or the patch doesn't apply to it."""
    try:
        code, _ = git(repo, ["rev-parse", "--verify", "-q", f"{base}^{{commit}}"])
        if code != 0:
            return f"base {quote(base)} is not a commit in the repository"
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
            code, err = git(repo, ["read-tree", base], env)
            if code != 0:
                return one_line(f"can't read base {base}: {err}")
            code, err = git(repo, ["apply", "--cached", "--check",
                                   str(patch.resolve())], env)
            if code != 0:
                return one_line(f"{PATCH_FILE} does not apply at base {base}: {err}")
    except OSError as e:
        return one_line(f"git failed: {e.strerror or e}")
    return None


def check_case(folder, repo, risks, surfaces, reviewers):
    """Problems with one case folder, each without the case prefix."""
    record, problem = read_record(folder / CASE_FILE)
    problems = [problem] if problem else check_record(
        folder.name, record, risks, surfaces, reviewers)
    files = {name: check_file(folder / name) for name in (PATCH_FILE, SPEC_FILE)}
    problems += [problem for problem in files.values() if problem]
    base = record.get("base") if isinstance(record, dict) else None
    if (files[PATCH_FILE] is None and isinstance(base, str)
            and BASE_PATTERN.fullmatch(base)):
        problem = check_patch(repo, base, folder / PATCH_FILE)
        if problem:
            problems.append(problem)
    return problems


def validate(root, repo, risks, surfaces, reviewers):
    """Every problem with the cases under root, each `<case>: <problem>`.

    root is the cases root; only its subfolders are cases, and a missing root
    has none. repo is the git repository the patches apply to. risks, surfaces
    and reviewers are the known names (see vocabularies()).
    """
    root = Path(root)
    try:
        folders = sorted(path for path in root.iterdir() if path.is_dir())
    except FileNotFoundError:
        return []
    except OSError as e:
        return [one_line(f"{root}: can't be read: {e.strerror or e}")]
    problems = []
    for folder in folders:
        problems += [one_line(f"{folder.name}: {problem}")
                     for problem in check_case(folder, repo, risks, surfaces, reviewers)]
    return problems
