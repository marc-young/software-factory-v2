"""The unattended runner: one locked, logged, headless run (spec 026 User Story 1).

The operating system's scheduler starts it, for example hourly, in the
project root:

    python3 -B factory/bin/factory_unattended.py

It takes no arguments: any argument prints a usage line on stderr and exits
2. In order, it then:

1. Loads the merged configuration and the active host adapter and asks the
   adapter for its headless command (H13) for the prompt `/factory run`. A
   host without H13, a missing or malformed declaration or a configuration
   error prints one line on stderr and exits 1, with no lock and no log.
2. Takes the lock factory/logs/unattended.lock (creating the folder), a JSON
   object {"pid": <its PID>, "started": "<UTC ISO 8601>"}, created
   exclusively. When a live process holds it, it prints that PID and start
   time on stderr and exits 1, leaving the lock and writing no log. A lock
   whose process is gone, or that can't be parsed (not JSON, not an object,
   no integer pid), is stale: it is replaced, and the log says so. Checking
   whether the holder lives never signals or ends it: on Windows it opens the
   process for query only and reads its exit code; on POSIX it sends signal
   0, which reaches no one.
3. Writes a new log factory/logs/unattended-<YYYYMMDD-HHMMSS>.log, stamped in
   local time. It never overwrites a log: when the name is taken it prints one
   line on stderr and exits 1. It never deletes a log.
4. When the restart off-switch factory/resume.off exists, logs that and exits
   0 without a run.
5. Pre-flight: when the checkout's current branch isn't base_branch (a
   detached HEAD included), or a fast-forward-only pull of base_branch from
   origin fails, it logs why and exits 1 without a run. It never switches
   branches. git runs with GIT_TERMINAL_PROMPT=0.
6. Runs the headless command from the project root, with stdin from the null
   device and its stdout and stderr appended to the log, and adds nothing to
   it. When FACTORY_HOST_CLI is set and non-empty, its value replaces the
   command's program; the arguments stay as declared. It exits with the run's
   exit code, or 1 when the program can't be found or started.

On every exit after it took the lock, it removes the lock if the lock still
holds its own PID. Failures after the lock go to the log; every failure
before it is one line on stderr, never a stack trace.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import factory_config
import factory_hosts

TOOL = "factory_unattended"
USAGE = f"usage: {TOOL}.py (takes no arguments)"
PROMPT = "/factory run"
LOGS = Path("factory") / "logs"
LOCK = "unattended.lock"
LOG = "unattended-{stamp}.log"
STAMP_FORMAT = "%Y%m%d-%H%M%S"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
OFF_SWITCH = "factory/resume.off"
CLI_ENV = "FACTORY_HOST_CLI"
REMOTE = "origin"

# Windows process access right and exit code (standard library ctypes only).
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
MAX_DWORD = 0xFFFFFFFF


class RunnerError(Exception):
    """A failure. Its message is the one line to print or log."""


def one_line(text):
    return factory_config.one_line(text)


# ---- liveness ----------------------------------------------------------------------

def alive(pid):
    """Whether a process with this PID exists. It never signals or ends the process."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        return _alive_windows(pid)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _alive_windows(pid):
    import ctypes
    from ctypes import wintypes

    if pid > MAX_DWORD:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


# ---- the lock ----------------------------------------------------------------------

def read_lock(path):
    """The lock's {"pid", "started"} object, or None when it can't be parsed."""
    try:
        holder = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if (not isinstance(holder, dict) or not isinstance(holder.get("pid"), int)
            or isinstance(holder["pid"], bool)):
        return None
    return holder


def take_lock(path, pid, started):
    """Create the lock exclusively. Return a note on the stale lock it replaced, or None."""
    content = json.dumps({"pid": pid, "started": started}) + "\n"
    stale = None
    for _ in range(2):
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as f:
                f.write(content)
            return stale
        except FileExistsError:
            pass
        try:
            holder = read_lock(path)
        except FileNotFoundError:
            continue
        if holder is None:
            stale = "replaced a stale lock that can't be parsed"
        elif alive(holder["pid"]):
            raise RunnerError(f"another unattended run holds {path.as_posix()}: pid "
                              f"{holder['pid']}, started {holder.get('started', '(unknown)')}")
        else:
            stale = f"replaced a stale lock of pid {holder['pid']}, which is no longer running"
        path.unlink(missing_ok=True)
    raise RunnerError(f"cannot take the lock {path.as_posix()}: it keeps coming back")


def release_lock(path, pid):
    """Remove the lock if it still holds this PID."""
    try:
        holder = read_lock(path)
    except OSError:
        return
    if holder is not None and holder["pid"] == pid:
        path.unlink(missing_ok=True)


# ---- the run -----------------------------------------------------------------------

def git(root, env, *args):
    """Run git in root; return (exit code, its stdout and stderr as text)."""
    try:
        done = subprocess.run(["git", "-C", str(root)] + list(args), capture_output=True,
                              stdin=subprocess.DEVNULL, env=dict(env, GIT_TERMINAL_PROMPT="0"))
    except OSError as e:
        raise RunnerError(f"cannot run git: {e.strerror or e}") from None
    text = (done.stdout + done.stderr).decode("utf-8", "replace")
    return done.returncode, text


def preflight(root, env, config, log):
    """Return True when the checkout is on base_branch and pulled; else log why."""
    branch = config.get("base_branch")
    if not isinstance(branch, str) or not branch or branch.startswith("-"):
        log.line(f"base_branch must be a branch name, found {factory_config.quote(branch)}; "
                 f"no run")
        return False
    code, current = git(root, env, "symbolic-ref", "--quiet", "--short", "HEAD")
    current = current.strip()
    if code != 0:
        log.line(f"the main checkout has a detached HEAD, not on base_branch {branch}; no run")
        return False
    if current != branch:
        log.line(f"the main checkout is on {current}, not on base_branch {branch}; no run")
        return False
    code, output = git(root, env, "pull", "--ff-only", "--no-rebase", REMOTE, branch)
    if code != 0:
        log.line(f"the fast-forward-only pull of {branch} from {REMOTE} failed "
                 f"(git exited {code}); no run")
        log.text(output)
        return False
    log.line(f"pulled {branch} from {REMOTE} (fast-forward only)")
    log.text(output)
    return True


def run(root, env, command, log):
    """Run the headless command; return its exit code, or 1 when it can't start."""
    command = list(command)
    if env.get(CLI_ENV):
        command[0] = env[CLI_ENV]
    log.line(f"running: {json.dumps(command)}")
    program = shutil.which(command[0], path=env.get("PATH", os.defpath))
    if program is None:
        log.line(f"the host CLI was not found: {command[0]}")
        return 1
    log.flush()
    try:
        done = subprocess.run([program] + command[1:], cwd=str(root), stdin=subprocess.DEVNULL,
                              stdout=log.file, stderr=subprocess.STDOUT, env=dict(env))
    except OSError as e:
        log.line(f"the host CLI could not be started: {command[0]}: {e.strerror or e}")
        return 1
    log.line(f"the run exited {done.returncode}")
    return done.returncode


class Log:
    """The run's log file: the runner's own lines and the run's output."""

    def __init__(self, file):
        self.file = file

    def line(self, text):
        self.file.write(f"{TOOL}: {one_line(text)}\n")
        self.file.flush()

    def text(self, text):
        for line in text.splitlines():
            self.file.write(f"{line}\n")
        self.file.flush()

    def flush(self):
        self.file.flush()


def open_log(logs, now):
    path = logs / LOG.format(stamp=now.astimezone().strftime(STAMP_FORMAT))
    try:
        return open(path, "x", encoding="utf-8", newline="\n")
    except FileExistsError:
        raise RunnerError(f"the log {path.as_posix()} already exists; "
                          f"it is never overwritten") from None


def locked(root, env, now, command, config, logs, pid, stale):
    """Everything after the lock is taken. Return the exit code."""
    with open_log(logs, now) as file:
        log = Log(file)
        log.line(f"started {now.astimezone().isoformat(timespec='seconds')} (pid {pid})")
        if stale:
            log.line(stale)
        try:
            if (root / OFF_SWITCH).exists():
                log.line(f"the restart off-switch {OFF_SWITCH} is on; no run")
                return 0
            if not preflight(root, env, config, log):
                return 1
            return run(root, env, command, log)
        except RunnerError as e:
            log.line(str(e))
            return 1
        except Exception as e:  # constitution XII: one line, never a stack trace
            log.line(f"internal error: {type(e).__name__}: {e}")
            return 1


def main(argv=None, root=None, env=None, now=None, shipped_path=None, local_path=None,
         hosts_dir=None, out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        print(USAGE, file=err)
        return 2
    env = os.environ if env is None else env
    root = Path(factory_config.FACTORY_DIR.parent if root is None else root)
    now = datetime.now().astimezone() if now is None else now
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    pid = os.getpid()
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
        command = factory_hosts.headless_command(adapter, PROMPT)
        logs = root / LOGS
        logs.mkdir(parents=True, exist_ok=True)
        lock = logs / LOCK
        stale = take_lock(lock, pid, now.astimezone(timezone.utc).strftime(TIME_FORMAT))
    except (RunnerError, factory_config.ConfigError, factory_hosts.HostError, OSError) as e:
        return fail(e, err)
    except Exception as e:  # constitution XII: one line, never a stack trace
        return fail(f"internal error: {type(e).__name__}: {e}", err)
    try:
        return locked(root, env, now, command, config, logs, pid, stale)
    except (RunnerError, OSError) as e:
        return fail(e, err)
    except Exception as e:  # constitution XII: one line, never a stack trace
        return fail(f"internal error: {type(e).__name__}: {e}", err)
    finally:
        release_lock(lock, pid)


def fail(error, err):
    message = str(error)
    if not message.startswith(f"{TOOL}: "):
        message = f"{TOOL}: {message}"
    print(one_line(message), file=err)
    return 1


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
