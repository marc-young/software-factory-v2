# 0046: The unattended runner

## Context

Spec 026 User Story 1 adds the unattended runner: one headless `/factory run`
(024 H13) that the operating system's scheduler starts, under a lock and with
a log. `specs/README.md` names the lock `factory/logs/unattended.lock` and the
logs `factory/logs/unattended-<stamp>.log`. The specs leave open the restart
off-switch's file name (018 doesn't name it), how an adapter declares its
headless command (024 FR-004 only requires one), how tests replace the host
CLI (026 FR-003), the order of the runner's steps, how a lock's holder is
checked on each platform, the usage exit code and what happens when a log name
is already taken.

## Decision

1. **Tool.** `product/factory/bin/factory_unattended.py`, run as
   `python3 -B factory/bin/factory_unattended.py` with no arguments. Any
   argument prints one usage line on stderr and exits 2, as the other tools'
   usage errors do. `main` takes the project root, environment, current time,
   config paths, hosts folder and streams as seams.
2. **Off-switch.** The restart off-switch is `factory/resume.off` in the
   project root. It follows the updater's `factory/update.off` and the
   reference's ignore list. Only its existence counts. Spec 018's resume
   planner must use the same name.
3. **Headless declaration.** An adapter declares
   `"headless": [<program>, <arg>, ...]`, a non-empty array of non-empty
   strings, at least one holding the `{prompt}` placeholder, which is replaced
   with the prompt. A list of words needs no shell and no quoting on any OS.
   `factory_hosts.headless_command(adapter, prompt)` returns it, and raises a
   one-line `HostError` without H13 or with a missing or malformed
   declaration. The Claude Code adapter declares print mode,
   `["claude", "-p", "{prompt}"]`, with no permission flag.
4. **Test seam.** When `FACTORY_HOST_CLI` is set and non-empty, it replaces
   only the command's program; the declared arguments stay, so tests check
   them (FR-002). The program is looked up with `shutil.which` on the
   environment's `PATH`, which also finds `.cmd` wrappers on Windows. Not
   found, or failing to start, is one log line and exit 1.
5. **Order.** Arguments; configuration, adapter and headless command; lock;
   log; off-switch; pre-flight; run. Everything before the lock fails with one
   stderr line and exit 1, and takes no lock and writes no log: a host that
   can never run headless has nothing to log. Everything after it goes to the
   log, because the scheduler discards stderr. The off-switch comes after the
   log so that it can be logged, and before the pre-flight, because no run
   follows.
6. **Lock.** `{"pid": <int>, "started": "<YYYY-MM-DDTHH:MM:SSZ>"}`, created
   with exclusive create. A lock that isn't JSON, isn't an object, or whose
   `pid` is missing, not an integer or a boolean is stale, as is one whose
   process is gone; it is removed and the create is tried once more. A live
   holder's PID and start time go to stderr, exit 1, and the lock is left
   byte for byte. On every exit after taking it, a `finally` removes the lock
   only when it still holds the runner's PID.
7. **Liveness.** On Windows, `OpenProcess` with
   `PROCESS_QUERY_LIMITED_INFORMATION` and `GetExitCodeProcess` through
   `ctypes`: alive when the exit code is `STILL_ACTIVE`, or when opening is
   refused with access denied. `os.kill` is never used on Windows, because it
   ends the process. On POSIX, `os.kill(pid, 0)`: signal 0 is delivered to no
   one; a permission error means alive. A PID of 0 or less is not alive.
8. **Pre-flight.** The current branch comes from `git symbolic-ref`; a
   detached HEAD is not on `base_branch`. The pull is
   `git pull --ff-only --no-rebase origin <base_branch>`, so a user's
   `pull.rebase` setting can't turn it into a rebase. git runs with
   `GIT_TERMINAL_PROMPT=0` and stdin from the null device; its output goes to
   the log.
9. **Log names.** The stamp has whole seconds in local time. The lock keeps
   two runs from overlapping, so a collision needs a second run within the
   same second after the first finished. The log is opened with exclusive
   create; when the name is taken, the runner prints one stderr line naming
   it, exits 1 and removes its lock. It never overwrites or deletes a log.
10. **Run.** The command runs from the project root with stdin from the null
    device and both output streams appended to the log, between the runner's
    `running: <command as JSON>` and `the run exited <code>` lines. The
    runner exits with the run's exit code.

## Consequences

- An unattended run on a host without H13 fails at once with one line; the
  install guide (022) will say scheduling is unavailable there.
- A recycled PID makes a stale lock look alive; the install guide (022) says
  to delete the file. The lock doesn't cover a `/factory run` a person starts.
- Spec 018's resume planner must use the same off-switch, `factory/resume.off`.
- Tests run the fake host CLI through a `.cmd` wrapper on Windows and a `#!`
  script on POSIX, both calling the running interpreter with `-B`.
