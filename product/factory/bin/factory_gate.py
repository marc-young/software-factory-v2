"""The Gate: the project checks decide the round (spec 005 User Story 1).

The Gate runs the main checkout's factory/checks.sh, never the workspace's
copy, with the job's workspace as the working directory: started with the
first bash on PATH (on Windows, never one inside %SystemRoot%\\System32), stdin
closed, stdout and stderr captured together and decoded as UTF-8 with
replacement. It compares the branch with git merge-base origin/<base> HEAD,
listing changes with git diff --name-status --no-renames, so a rename counts
as a delete and an add. A branch that adds, modifies, deletes or renames a
factory-owned file fails, even when the checks pass. The verdict is PASS only
when the checks exit 0 and no factory-owned file changed.

    python3 -B factory_gate.py <job>

<job> is a job id or an issue number. The job's record must have a round of
1 or more, and round-<N>/ must exist. The Gate writes round-<N>/checks.log
(the full output) and then round-<N>/checks.md, overwriting both on a rerun:

    GATE: PASS|FAIL
    COMMIT: <full sha of the workspace HEAD, read before the checks run>

    ## Summary
    - checks passed or failed, with the exit code and the seconds taken
    - the factory-owned paths changed, or none
    - the short commit

    ## Protected paths
    - <status letter> <path>: factory-owned      (or None.)

    ## checks.sh
    the last 80 lines of output, in a fenced block

It prints one line, starting GATE: PASS or GATE: FAIL and naming the record.
It never writes job.json and never moves the job. Exit codes: 0 pass, 1 fail,
2 usage or environment error (one line on stderr, nothing written).
"""

import sys

sys.dont_write_bytecode = True

import argparse
import os
import subprocess
import time
from pathlib import Path

import factory_config
import factory_hosts
import factory_ledger

TOOL = "factory_gate"
CHECKS = "factory/checks.sh"
RECORD = "checks.md"
LOG = "checks.log"
TAIL = 80
# 005 FR-003: factory-owned files, relative to the repository root. The host
# permission settings come from the adapter (factory_owned_paths).
FACTORY_OWNED = (
    "factory/checks.sh",
    "factory/config.json",
    "factory/config.local.json",
    "factory/metrics.sh",
    "factory/rerun.sh",
)
FACTORY_OWNED_FOLDERS = ("factory/local",)


class GateError(Exception):
    """A usage or environment error. Its message is the one line to print."""


def one_line(text):
    return factory_config.one_line(text)


# ---- factory-owned files -------------------------------------------------------

def permission_settings(adapter):
    """<host_folder>/<permissions_path> from the adapter's render declarations."""
    render = adapter.declarations.get("render")
    if not isinstance(render, dict):
        raise GateError(f"host adapter {adapter.name} has no render declarations")
    values = []
    for key in ("host_folder", "permissions_path"):
        value = render.get(key)
        if not isinstance(value, str) or not value:
            raise GateError(f"host adapter {adapter.name}: render.{key} must be a "
                            f"non-empty string")
        values.append(value)
    return "/".join(values)


def factory_owned_paths(permissions):
    """The exact factory-owned paths, and the folders owned with everything under them."""
    return FACTORY_OWNED + (permissions,), FACTORY_OWNED_FOLDERS


def is_factory_owned(path, permissions):
    files, folders = factory_owned_paths(permissions)
    return path in files or any(path == f or path.startswith(f + "/") for f in folders)


# ---- the shell -------------------------------------------------------------------

def find_shell(path, windows, system_root):
    """The first bash on the PATH string, or None.

    On Windows, candidates inside <system_root>\\System32 are skipped: that bash
    launches a different environment. The comparison ignores case.
    """
    names = ("bash.exe",) if windows else ("bash",)
    system = None
    if windows and system_root:
        system = (system_root.replace("\\", "/").rstrip("/") + "/System32").casefold()
    for entry in path.split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry:
            continue
        if system is not None:
            folder = entry.replace("\\", "/").rstrip("/").casefold()
            if folder == system or folder.startswith(system + "/"):
                continue
        for name in names:
            candidate = os.path.join(entry, name)
            if os.path.isfile(candidate):
                return candidate
    return None


# ---- the job -----------------------------------------------------------------------

def job_round(job_dir, record):
    current = factory_ledger.round_number(record)
    if current is None:
        raise GateError(f"{job_dir.name}: no build round started (round is "
                        f"{factory_config.quote(record.get('round'))}); "
                        f"the Gate needs a round of 1 or more")
    folder = job_dir / f"round-{current}"
    if not folder.is_dir():
        raise GateError(f"{job_dir.name}: round-{current}/ does not exist in {job_dir.as_posix()}")
    return current, folder


def workspace_path(job_dir, record, project_root):
    value = record.get("workspace")
    if not isinstance(value, str) or not value:
        raise GateError(f"{job_dir.name}: the record names no workspace")
    path = Path(value)
    if not path.is_absolute():
        path = Path(project_root) / path
    if not path.is_dir():
        raise GateError(f"{job_dir.name}: workspace {path.as_posix()} does not exist")
    return path


# ---- git ---------------------------------------------------------------------------

def branch_changes(workspace, base):
    """(HEAD, [(status letter, path)]) for the branch since its merge base with origin/<base>."""
    ref = f"refs/remotes/{factory_ledger.REMOTE}/{base}"
    code, _ = factory_ledger.git(workspace, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}",
                                 check=False)
    if code != 0:
        raise GateError(f"workspace {workspace.as_posix()} has no "
                        f"{factory_ledger.REMOTE}/{base}")
    head = factory_ledger.head_commit(workspace)
    merge_base = factory_ledger.git_text(workspace, "merge-base", ref, "HEAD")
    if not merge_base:
        raise GateError(f"no merge base of {factory_ledger.REMOTE}/{base} and HEAD in "
                        f"{workspace.as_posix()}")
    _, out = factory_ledger.git(workspace, "diff", "--name-status", "--no-renames", "-z",
                                merge_base, "HEAD")
    fields = out.decode("utf-8", "replace").split("\0")
    changes = [(fields[i][:1], fields[i + 1]) for i in range(0, len(fields) - 1, 2)]
    return head, changes


# ---- the checks --------------------------------------------------------------------

def run_checks(shell, script, workspace):
    """Run the checks; return (exit code, seconds, decoded output)."""
    start = time.monotonic()
    try:
        done = subprocess.run(
            [shell, script.as_posix()], cwd=str(workspace), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except OSError as e:
        raise GateError(one_line(f"cannot start {script.as_posix()} with {shell}: "
                                 f"{e.strerror or e}")) from None
    seconds = time.monotonic() - start
    return done.returncode, seconds, done.stdout.decode("utf-8", "replace")


def output_lines(text):
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def fence(lines):
    longest = 0
    for line in lines:
        run = 0
        for char in line:
            run = run + 1 if char == "`" else 0
            longest = max(longest, run)
    return "`" * max(3, longest + 1)


def record_text(verdict, head, code, seconds, hits, output):
    passed = "passed" if code == 0 else "failed"
    changed = ", ".join(path for _, path in hits) if hits else "none"
    tail = output_lines(output)[-TAIL:]
    marks = fence(tail)
    lines = [
        f"GATE: {verdict}",
        f"COMMIT: {head}",
        "",
        "## Summary",
        f"- Checks {passed}: exit {code} after {seconds:.1f} seconds.",
        f"- Factory-owned paths changed: {changed}.",
        f"- Commit {head[:7]}.",
        "",
        "## Protected paths",
    ]
    lines += [f"- {status} {path}: factory-owned" for status, path in hits] or ["None."]
    lines += ["", "## checks.sh", marks] + tail + [marks]
    return "\n".join(lines) + "\n"


def gate(jobs_dir, job, config, hosts_dir, project_root, env):
    """Decide the round. Return (verdict, job id, record path, reasons)."""
    job_dir = factory_ledger.find_job(jobs_dir, job)
    record = factory_ledger.read_record(job_dir)
    current, folder = job_round(job_dir, record)
    base = config.get("base_branch")
    if not isinstance(base, str) or not base:
        raise GateError(f"base_branch must be a non-empty string, found "
                        f"{factory_config.quote(base)}")
    adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
    permissions = permission_settings(adapter)
    workspace = workspace_path(job_dir, record, project_root)
    script = Path(project_root) / CHECKS
    if not script.is_file():
        raise GateError(f"the main checkout has no {CHECKS}: {script.as_posix()}")
    shell = find_shell(env.get("PATH", ""), os.name == "nt", env.get("SystemRoot"))
    if shell is None:
        raise GateError("no POSIX shell: no bash found on PATH")
    head, changes = branch_changes(workspace, base)
    hits = [(status, path) for status, path in changes if is_factory_owned(path, permissions)]
    code, seconds, output = run_checks(shell, script, workspace)

    verdict = "PASS" if code == 0 and not hits else "FAIL"
    factory_ledger.write_text(folder / LOG, output)
    factory_ledger.write_text(folder / RECORD,
                              record_text(verdict, head, code, seconds, hits, output))
    reasons = []
    if code != 0:
        reasons.append(f"checks exited {code}")
    if hits:
        reasons.append("factory-owned paths changed: " + ", ".join(p for _, p in hits))
    return verdict, job_dir.name, f"{job_dir.name}/round-{current}/{RECORD}", reasons


def verdict_line(verdict, record, reasons):
    line = f"GATE: {verdict} {record}"
    return one_line(f"{line}: {'; '.join(reasons)}" if reasons else line)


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


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         out=None, err=None, project_root=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    parser = Parser(prog=TOOL, description="The Gate: run the project checks for a job's round.",
                    out=out, err=err)
    parser.add_argument("job", help="a job id or an issue number")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        verdict, _, record, reasons = gate(
            factory_ledger.JOBS_DIR if jobs_dir is None else jobs_dir, args.job, config,
            hosts_dir, factory_config.FACTORY_DIR.parent if project_root is None else project_root,
            os.environ,
        )
    except (GateError, factory_ledger.UsageError, factory_ledger.Refusal,
            factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 2
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 2
    print(verdict_line(verdict, record, reasons), file=out)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
