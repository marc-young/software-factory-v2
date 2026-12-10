"""Reviewer eval cases: the case format and its check (spec 023 US1).

A case is a folder directly under the cases root (evals/reviewers/<case>/). It
holds case.json, patch.diff (the patch) and spec.md (the job's spec). validate()
checks every case's case.json against the factory's risk, surface and reviewer
names, and checks that its patch applies cleanly at its base commit. The patch
check reads the base tree into a temporary index in the system temp folder, so
it never changes the working tree or the index. When a case names a repo (the
https:// URL its base comes from) and the base is missing locally, the check
fetches that one commit into refs/factory-evals/<base>, the only ref it creates.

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
REQUIRED = ("source_job", "base", "risk", "surfaces", "reviewers", "expect")
KEYS = REQUIRED + ("findings", "repo")
FINDING_KEYS = ("file", "keywords")
EXPECTS = ("PASS", "CHANGES")
CONTROL_SUFFIX = "-control"
BASE_PATTERN = re.compile(r"[0-9a-fA-F]{7,40}")
FULL_BASE_PATTERN = re.compile(r"[0-9a-fA-F]{40}")
REPO_SCHEME = "https://"
FETCH_REF = "refs/factory-evals/"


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


def https_url(value):
    return isinstance(value, str) and value.startswith(REPO_SCHEME)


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
        elif "repo" in record and not FULL_BASE_PATTERN.fullmatch(base):
            problems.append(f"base must be 40 hexadecimal characters when repo is set, "
                            f"found {quote(base)}")
    if "repo" in record and not https_url(record["repo"]):
        problems.append(f"repo must be an {REPO_SCHEME} URL, found {quote(record['repo'])}")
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


def is_commit(repo, base):
    code, _ = git(repo, ["rev-parse", "--verify", "-q", f"{base}^{{commit}}"])
    return code == 0


def fetch_base(repo, base, url):
    """Fetch the one commit base from url into refs/factory-evals/<base>.

    No tags, no branch and no remote-tracking ref; never asks for credentials.
    True when base is a commit in repo afterwards.
    """
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        code, _ = git(repo, ["fetch", "-q", "--no-tags", url,
                             f"+{base}:{FETCH_REF}{base}"], env)
        return code == 0 and is_commit(repo, base)
    except OSError:
        return False


def check_patch(repo, base, patch, url=None):
    """A problem when base is no commit in repo or the patch doesn't apply to it.

    With url (the case's repo), a base missing in repo is fetched from url first.
    """
    try:
        if not is_commit(repo, base):
            if url is None:
                return f"base {quote(base)} is not a commit in the repository"
            if not fetch_base(repo, base, url):
                return f"base {base} not found in {url}"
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
    if not isinstance(record, dict):
        record = {}
    base = record.get("base")
    url = record.get("repo")
    if "repo" in record:
        # A case that names a repo is checked only with a fetchable base and URL.
        well_formed = (isinstance(base, str) and FULL_BASE_PATTERN.fullmatch(base)
                       and https_url(url))
    else:
        well_formed = isinstance(base, str) and BASE_PATTERN.fullmatch(base)
    if files[PATCH_FILE] is None and well_formed:
        problem = check_patch(repo, base, folder / PATCH_FILE, url)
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
