"""The Gate's finish nudge: the project checks before a builder stops (spec 005 User Story 3).

A host's finish hook calls the nudge when the builder tries to finish:

    python3 -B factory_nudge.py <job> [--again]

<job> is a job id or an issue number. The nudge loads the merged
configuration, refuses an invalid gate_checks_mode, reads the job's record
and finds its workspace, the main checkout's factory/checks.sh (never the
workspace's copy) and the first bash on PATH, as the Gate does. It needs no
build round.

Without --again it runs the checks once, in the workspace, with
FACTORY_CHECKS=fast (checks_mode("nudge", ...)) and a fresh
FACTORY_FAILED_TESTS file, which it removes afterwards. It runs no reruns and
checks no protected paths.

- The checks exit 0: it prints one line, NUDGE: ALLOW: ..., and exits 0.
- The checks exit non-zero: it exits 1 and prints the block message:

      NUDGE: BLOCK: the project checks exited <code>
      an instruction to fix the failure and finish again, or report BLOCKED
      the last 40 lines of the checks' output, in a fenced block

--again tells the nudge it already blocked this stop once. It does every
refusal check above, then allows the stop without running the checks: one
line, NUDGE: ALLOW: ..., exit 0. The nudge keeps no state of its own.

It writes no gate record (no checks.md or checks.log), never writes job.json
and never moves the job: the Gate still decides the round. Exit codes: 0 allow
the stop, 1 block it, 2 usage or environment error (one line on stderr).
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import os
from pathlib import Path

import factory_config
import factory_gate
import factory_hosts
import factory_ledger

TOOL = "factory_nudge"
NUDGE_TAIL = 40
INSTRUCTION = ("Fix the failure and finish again, or report BLOCKED with the reason "
               "when you cannot fix it.")


class Parser(factory_gate.Parser):
    def error(self, message):
        print(factory_gate.one_line(f"{TOOL}: {message}; {self.format_usage()}"), file=self.err)
        sys.exit(2)


def prepare(jobs_dir, job, config, project_root, env):
    """Every check before the checks run. Return (shell, script, workspace, environment)."""
    environment = factory_gate.checks_env(
        env, factory_gate.checks_mode("nudge", config.get("gate_checks_mode")))
    job_dir = factory_ledger.find_job(jobs_dir, job)
    record = factory_ledger.read_record(job_dir)
    workspace = factory_gate.workspace_path(job_dir, record, project_root)
    script = Path(project_root) / factory_gate.CHECKS
    if not script.is_file():
        raise factory_gate.GateError(f"the main checkout has no {factory_gate.CHECKS}: "
                                     f"{script.as_posix()}")
    shell = factory_config.find_shell(env.get("PATH", ""), os.name == "nt",
                                      env.get("SystemRoot"))
    if shell is None:
        raise factory_gate.GateError("no POSIX shell: no bash found on PATH")
    return shell, script, workspace, environment


def block_text(code, output):
    tail = factory_gate.output_lines(output)[-NUDGE_TAIL:]
    marks = factory_gate.fence(tail)
    lines = [f"NUDGE: BLOCK: the project checks exited {code}", INSTRUCTION, "",
             f"The last {NUDGE_TAIL} lines of the checks' output:", marks] + tail + [marks]
    return "\n".join(lines)


def main(argv=None, jobs_dir=None, shipped_path=None, local_path=None, hosts_dir=None,
         out=None, err=None, project_root=None, env=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    env = os.environ if env is None else env
    parser = Parser(prog=TOOL, description="The finish nudge: run the checks fast before a "
                                           "builder finishes.", out=out, err=err)
    parser.add_argument("job", help="a job id or an issue number")
    parser.add_argument("--again", action="store_true",
                        help="the nudge already blocked this stop once: allow it")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        shell, script, workspace, environment = prepare(
            factory_ledger.JOBS_DIR if jobs_dir is None else jobs_dir, args.job, config,
            factory_config.FACTORY_DIR.parent if project_root is None else project_root, env,
        )
        code = None
        if not args.again:
            code, _, output, _ = factory_gate.run_checks(shell, script, workspace, environment)
    except (factory_gate.GateError, factory_ledger.UsageError, factory_ledger.Refusal,
            factory_config.ConfigError, factory_hosts.HostError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(factory_gate.one_line(message), file=err)
        return 2
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(factory_gate.one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"),
              file=err)
        return 2
    if args.again:
        print("NUDGE: ALLOW: already blocked this stop once", file=out)
        return 0
    if code == 0:
        print("NUDGE: ALLOW: the project checks passed", file=out)
        return 0
    print(block_text(code, output), file=out)
    return 1


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
