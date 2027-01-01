"""Reviewer evals: prepare a case for the reviewers (spec 023 US2).

    python3 -B eval_prepare.py <case> [<reviewer>]   prepare one case
    python3 -B eval_prepare.py --list                every case, in order
    python3 -B eval_prepare.py --clean               remove every prepared case

prepare validates the case (eval_cases, which first fetches a base missing in
the repository from the case's repo), routes it with today's Router and
configuration, and builds, under the eval root outside the repository, a fake
main checkout: a copy of the factory's tools and configuration holding one job
in review, round 1, with the case's spec and a stub build report. The job's
workspace is a standalone git repository at <checkout>/.worktrees/<id>, HEAD
detached at one commit on the case's base that holds the patch, and
origin/<base_branch> at the base. It prints the job header line and the
reviewers line. A reviewer saves through the copied Ledger, so its review lands
under the eval root.

The checkout's folder is a number, and the job id is the case's position in
--list, three digits, then the slug of its source job, so nothing a reviewer
sees names the case. Its number is the one the ux and ui ports come from, so
they are the browser tool's ports for that id. The record file under the eval
root says which case each folder holds; a rebuild and --clean use it.

Exit codes: 0 done (skip: included), 1 a case that can't be prepared, 2 bad
arguments, an unknown case or reviewer, or an eval root inside the repository.
Every failure is one line on stderr. Nothing under evals/ ships.
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EVALS_DIR.parent / "factory" / "bin"))
sys.path.insert(0, str(EVALS_DIR / "bin"))

import eval_cases
import factory_config
import factory_next
import factory_route

TOOL = "eval_prepare"
CASES_ROOT = EVALS_DIR / "reviewers"
SOURCE_FACTORY = EVALS_DIR.parent / "factory"
# No `eval` in the name: the header's paths must not hint at an eval (FR-002).
DEFAULT_ROOT = Path(tempfile.gettempdir()) / "factory-review-runs"
RECORD_FILE = "prepared.json"
JOB_ID = re.compile(r"(\d+)-([a-z0-9-]+)")
BUILD_STUB = ("STATUS: READY (round 1)\n\n## Summary\n"
              "- The branch implements the spec. See the diff.\n\n"
              "## Changed tests\nNone.\n")
AUTHOR = {"GIT_AUTHOR_NAME": "Builder", "GIT_AUTHOR_EMAIL": "builder@localhost",
          "GIT_COMMITTER_NAME": "Builder", "GIT_COMMITTER_EMAIL": "builder@localhost"}
MESSAGE = "Implement the spec"
CASE_INSENSITIVE = sys.platform in ("win32", "darwin")


class UsageError(Exception):
    """Bad arguments, an unknown case or reviewer: exit 2."""


class PrepareError(Exception):
    """A case that can't be prepared: exit 1."""


def one_line(text):
    return eval_cases.one_line(text)


# ---- paths -------------------------------------------------------------------

def same_key(path):
    text = str(path)
    return text.casefold() if CASE_INSENSITIVE else text


def inside(path, parent):
    """Whether path is parent or lies under it."""
    path, parent = Path(path).resolve(), Path(parent).resolve()
    return any(same_key(p) == same_key(parent) for p in (path, *path.parents))


def repository_of(folder):
    """The top folder of the git repository that holds folder."""
    try:
        done = subprocess.run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
                              capture_output=True, stdin=subprocess.DEVNULL)
    except OSError as e:
        raise PrepareError(one_line(f"git failed: {e.strerror or e}")) from None
    if done.returncode != 0:
        raise PrepareError(one_line(f"{folder} is not in a git repository: "
                                    f"{done.stderr.decode('utf-8', 'replace')}"))
    return Path(done.stdout.decode("utf-8").strip())


def remove_tree(path):
    """Remove a folder; git makes its object files read-only, so clear that first."""

    def retry(function, name, *_):
        os.chmod(name, stat.S_IWRITE)
        function(name)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=retry)


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ---- cases -------------------------------------------------------------------

def case_names(cases_root):
    """Every case folder name under the cases root, sorted."""
    try:
        return sorted(p.name for p in Path(cases_root).iterdir() if p.is_dir())
    except FileNotFoundError:
        return []
    except OSError as e:
        raise PrepareError(one_line(f"{cases_root}: can't be read: {e.strerror or e}")) from None


def load_config(source):
    source = Path(source)
    try:
        return factory_config.load(TOOL, source / "config.json", source / "config.local.json",
                                   factory_config.HostRegistry(source / "hosts"))
    except factory_config.ConfigError as e:
        raise PrepareError(str(e).removeprefix(f"{TOOL}: ")) from None


def read_case(cases_root, case, repo, config, reviewer):
    """The validated case record; UsageError or PrepareError when it isn't one."""
    folder = Path(cases_root) / case
    if case in ("", ".", "..") or Path(case).name != case or not folder.is_dir():
        raise UsageError(f"unknown case {eval_cases.quote(case)}; see --list")
    risks, surfaces, reviewers = eval_cases.vocabularies(config)
    if reviewer is not None and reviewer not in reviewers:
        raise UsageError(f"unknown reviewer {eval_cases.quote(reviewer)}; "
                         f"known: {eval_cases.known(reviewers)}")
    problems = eval_cases.check_case(folder, repo, risks, surfaces, reviewers)
    if problems:
        raise PrepareError(one_line(f"{case}: " + "; ".join(problems)))
    record, _ = eval_cases.read_record(folder / eval_cases.CASE_FILE)
    if not JOB_ID.fullmatch(record["source_job"]):
        raise PrepareError(one_line(
            f"{case}: case.json: source_job must be a job id <digits>-<slug>, found "
            f"{eval_cases.quote(record['source_job'])}"))
    return folder, record


def select(config, case, record, reviewer):
    """(routed reviewers to print, skip line or None)."""
    try:
        routed = factory_route.route(config, record["risk"], record["surfaces"])
    except factory_route.RouteError as e:
        raise PrepareError(one_line(f"{case}: {e}")) from None
    chosen = {name: value for name, value in routed.items()
              if name in record["reviewers"] and reviewer in (None, name)}
    if chosen:
        return chosen, None
    if reviewer is not None and reviewer not in record["reviewers"]:
        return {}, f"skip: {case} is not for reviewer {reviewer}"
    names = reviewer or ", ".join(record["reviewers"])
    return {}, f"skip: {case}: the Router routes none of its reviewers ({names}) today"


def port_base(config, position):
    ports = config.get("ports")
    values = []
    for key in ("base", "step"):
        value = ports.get(key) if isinstance(ports, dict) else None
        if not isinstance(value, int) or isinstance(value, bool):
            raise PrepareError(f"configuration ports.{key} must be an integer, "
                               f"found {json.dumps(value)}")
        values.append(value)
    return values[0] + values[1] * position


# ---- the record file ---------------------------------------------------------

def read_prepared(root):
    """The record file: {folder: case}, empty when there is none."""
    path = Path(root) / RECORD_FILE
    try:
        prepared = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise PrepareError(one_line(f"{path}: can't be read: {e}")) from None
    if not isinstance(prepared, dict):
        raise PrepareError(f"{path}: can't be read: not a JSON object")
    return prepared


def save_prepared(root, prepared):
    path = Path(root) / RECORD_FILE
    if prepared:
        write_text(path, json.dumps(prepared, indent=2, sort_keys=True) + "\n")
    elif path.exists():
        path.unlink()


def remove_root_if_empty(root):
    try:
        Path(root).rmdir()
    except OSError:
        pass


# ---- building ----------------------------------------------------------------

def git(cwd, *args, env=None):
    """Run git in cwd; PrepareError on a failure."""
    try:
        done = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True,
                              stdin=subprocess.DEVNULL, env=env)
    except OSError as e:
        raise PrepareError(one_line(f"git failed: {e.strerror or e}")) from None
    if done.returncode != 0:
        raise PrepareError(one_line(f"git {args[0]} failed: "
                                    f"{done.stderr.decode('utf-8', 'replace')}"))
    return done.stdout.decode("utf-8").strip()


def copy_factory(source, target):
    """The source factory's tools, configuration and host adapters, without caches."""
    source = Path(source)
    (target / "bin").mkdir(parents=True)
    for path in sorted((source / "bin").glob("*.py")):
        shutil.copyfile(path, target / "bin" / path.name)
    for name in ("config.json", "config.local.json"):
        if (source / name).is_file():
            shutil.copyfile(source / name, target / name)
    shutil.copytree(source / "hosts", target / "hosts",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def build_workspace(workspace, repo, base, base_branch, patch):
    """A standalone repository: HEAD detached at the patch's commit on base."""
    base = git(repo, "rev-parse", "--verify", f"{base}^{{commit}}")
    workspace.mkdir(parents=True)
    git(workspace, "init", "-q", "--template=")
    git(workspace, "config", "core.autocrlf", "false")
    git(workspace, "fetch", "-q", "--no-tags", str(Path(repo).resolve()), base)
    (workspace / ".git" / "FETCH_HEAD").unlink(missing_ok=True)
    git(workspace, "update-ref", f"refs/remotes/origin/{base_branch}", base)
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"), **AUTHOR)
        git(workspace, "read-tree", base, env=env)
        git(workspace, "apply", "--cached", str(Path(patch).resolve()), env=env)
        tree = git(workspace, "write-tree", env=env)
        commit = git(workspace, "commit-tree", "--no-gpg-sign", tree, "-p", base,
                     "-m", MESSAGE, env=env)
    git(workspace, "checkout", "-q", "--detach", commit)


def build(checkout, source, repo, folder, job_id, record, config, chosen):
    """The fake main checkout with its one job and workspace. Return (job dir, workspace)."""
    factory = checkout / "factory"
    copy_factory(source, factory)
    job_dir = factory / "jobs" / job_id
    (job_dir / "round-1").mkdir(parents=True)
    shutil.copyfile(folder / eval_cases.SPEC_FILE, job_dir / "spec.md")
    write_text(job_dir / "build.md", BUILD_STUB)
    workspace = checkout / ".worktrees" / job_id
    build_workspace(workspace, repo, record["base"], config["base_branch"],
                    folder / eval_cases.PATCH_FILE)
    job = {
        "id": job_id,
        "issue": int(JOB_ID.fullmatch(job_id).group(1)),
        "branch": f"factory/{job_id}",
        "workspace": workspace.resolve().as_posix(),
        "stage": "review",
        "round": 1,
        "routed": chosen,
        "reviews": {name: "pending" for name in chosen},
    }
    write_text(job_dir / "job.json", json.dumps(job, indent=2, ensure_ascii=False) + "\n")
    return job_dir, workspace


def header(job_id, job_dir, checkout, workspace, base_branch):
    """The job header line, as the next-action operation builds it (010 FR-002)."""
    issue = int(JOB_ID.fullmatch(job_id).group(1))
    return (f"Job: {job_id}. Job folder: {job_dir.resolve().as_posix()}/. "
            f"Main checkout: {checkout.resolve().as_posix()}. "
            f"Worktree: {workspace.resolve().as_posix()}. Branch: factory/{job_id}. "
            f"Base: origin/{base_branch}. Issue: #{issue}.")


def reviewers_line(chosen, ports):
    entries = []
    for name, value in chosen.items():
        entry = f"{name} {value['model']}"
        offset = factory_next.PORT_OFFSETS.get(f"reviewer-{name}")
        if offset is not None:
            entry += f" port {ports + offset}"
        entries.append(entry)
    return "reviewers: " + ", ".join(entries)


def prepare(root, cases_root, repo, source, case, reviewer):
    """Prepare one case. Return the lines to print."""
    config = load_config(source)
    folder, record = read_case(cases_root, case, repo, config, reviewer)
    chosen, skip = select(config, case, record, reviewer)
    if skip:
        return [skip]
    position = case_names(cases_root).index(case) + 1
    ports = port_base(config, position)
    job_id = f"{position:03d}-{JOB_ID.fullmatch(record['source_job']).group(2)}"
    root = Path(root)
    prepared = read_prepared(root) if root.is_dir() else {}
    for name in [name for name, held in prepared.items() if held == case]:
        if (root / name).exists():
            remove_tree(root / name)
        del prepared[name]
    number = 1
    while str(number) in prepared or (root / str(number)).exists():
        number += 1
    checkout = root / str(number)
    try:
        checkout.mkdir(parents=True)
        job_dir, workspace = build(checkout, source, repo, folder, job_id, record, config,
                                   chosen)
        prepared[checkout.name] = case
        save_prepared(root, prepared)
    except BaseException as e:
        if checkout.exists():
            remove_tree(checkout)
        save_prepared(root, {k: v for k, v in prepared.items() if k != checkout.name})
        remove_root_if_empty(root)
        if isinstance(e, OSError):
            raise PrepareError(one_line(f"{case}: {e}")) from None
        raise
    return [header(job_id, job_dir, checkout, workspace, config["base_branch"]),
            reviewers_line(chosen, ports)]


def clean(root):
    """Remove every prepared case and the record file. Return the line to print."""
    root = Path(root)
    if not root.is_dir():
        return "removed 0 prepared cases"
    prepared = read_prepared(root)
    for name in prepared:
        if Path(name).name == name and (root / name).exists():
            remove_tree(root / name)
    save_prepared(root, {})
    remove_root_if_empty(root)
    count = len(prepared)
    return f"removed {count} prepared case{'' if count == 1 else 's'}"


# ---- command line ------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def __init__(self, *args, out=None, err=None, **kwargs):
        self.out = out
        self.err = err
        super().__init__(*args, **kwargs)

    def print_help(self, file=None):
        super().print_help(file or self.out)

    def error(self, message):
        raise UsageError(one_line(f"{message}; {self.format_usage()}"))


def parse(argv, out, err):
    parser = Parser(prog=TOOL, description="Prepare reviewer eval cases.", out=out, err=err)
    parser.add_argument("case", nargs="?", help="the case folder name")
    parser.add_argument("reviewer", nargs="?", help="prepare for this reviewer only")
    parser.add_argument("--list", action="store_true", help="print every case, in order")
    parser.add_argument("--clean", action="store_true", help="remove every prepared case")
    args = parser.parse_args(argv)
    modes = [args.case is not None, args.list, args.clean]
    if sum(modes) != 1:
        parser.error("give one of <case>, --list or --clean")
    return args


def main(argv=None, root=None, cases_root=None, repo=None, source=None, out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    root = DEFAULT_ROOT if root is None else Path(root)
    cases_root = CASES_ROOT if cases_root is None else Path(cases_root)
    source = SOURCE_FACTORY if source is None else Path(source)
    try:
        try:
            args = parse(argv, out, err)
        except SystemExit as e:  # --help
            return e.code
        if args.list:
            lines = case_names(cases_root)
        else:
            repo = repository_of(EVALS_DIR) if repo is None else Path(repo)
            if inside(root, repo):
                raise UsageError(f"the eval root {root} is inside the repository {repo}")
            if args.clean:
                lines = [clean(root)]
            else:
                lines = prepare(root, cases_root, repo, source, args.case, args.reviewer)
    except UsageError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except PrepareError as e:
        print(one_line(f"{TOOL}: {e}"), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    for line in lines:
        print(line, file=out)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
