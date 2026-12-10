"""Claude Code finish hook: the Gate's nudge before a builder stops (spec 024 US4.1, H7).

The rendered builder's Stop hook runs this script from the project root, with
the host's hook input on standard input. Claude Code runs a Stop hook declared
in an agent's metadata as a SubagentStop hook, whose input names the agent's
own transcript (agent_transcript_path) and says whether this stop already
follows a block (stop_hook_active).

The script reads the agent's first prompt from that transcript through
run_log.py, takes the job id from its first line, `Job: <id>.`, and runs the
host-neutral nudge, factory/bin/factory_nudge.py <id> [--again]:

- nudge exit 1: it blocks the finish, printing {"decision": "block",
  "reason": <the nudge's stdout>} and exiting 0;
- nudge exit 0: it allows the finish (exit 0, nothing on stdout);
- anything else (bad hook input, a transcript outside the host home, missing
  or unparseable, no job id, any other nudge exit, a nudge that can't start):
  it allows the finish, with at most one line on stderr.

A hook fault never traps the builder: the nudge is a nudge only, and the Gate
still decides (005 US3).
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import json
import os
import re
import subprocess
from pathlib import Path

import run_log

TOOL = "finish_hook"
NUDGE = Path(__file__).resolve().parents[2] / "bin" / "factory_nudge.py"
JOB_LINE = re.compile(r"Job: ([^\s.]+)\.(?:\s|$)")
BLOCK = 1
ALLOW = 0


class Allow(Exception):
    """A reason to allow the finish without asking the nudge. The message is one line."""


def one_line(text):
    return " ".join(str(text).split())


def hook_input(stdin):
    data = stdin.read()
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    try:
        value = json.loads(data)
    except ValueError:
        raise Allow("the hook input is not JSON") from None
    if not isinstance(value, dict):
        raise Allow("the hook input is not a JSON object")
    return value


def transcript_path(value, env):
    """The agent's transcript, which must lie under the host home."""
    path = value.get("agent_transcript_path")
    if not isinstance(path, str) or not path:
        raise Allow("the hook input has no agent_transcript_path")
    transcript = Path(path).resolve()
    if not transcript.is_relative_to(run_log.host_home(env).resolve()):
        raise Allow(f"the transcript is outside the host home: {path}")
    return transcript


def job_id(transcript):
    try:
        prompt = run_log.first_prompt(transcript)
    except run_log.Unparseable as e:
        raise Allow(f"cannot read the transcript {transcript}: {e}") from None
    if prompt is None:
        raise Allow(f"the transcript {transcript} has no prompt")
    match = JOB_LINE.match(prompt.split("\n", 1)[0])
    if not match:
        raise Allow("the agent's first prompt has no Job: <id>. line")
    return match.group(1)


def finish(stdin, out, env, nudge):
    """Ask the nudge about this stop. Print the block output when it blocks."""
    value = hook_input(stdin)
    command = nudge + [job_id(transcript_path(value, env))]
    if value.get("stop_hook_active") is True:
        command.append("--again")
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    except OSError as e:
        raise Allow(f"cannot start the nudge: {e.strerror or e}") from None
    if result.returncode == BLOCK:
        print(json.dumps({"decision": "block", "reason": result.stdout}), file=out)
    elif result.returncode != ALLOW:
        lines = result.stderr.strip().splitlines()
        raise Allow(f"the nudge exited {result.returncode}" + (f": {lines[-1]}" if lines else ""))


def main(stdin=None, out=None, err=None, env=None, nudge=None):
    """Run the hook. Always returns 0: the printed output blocks, nothing else does."""
    stdin = sys.stdin if stdin is None else stdin
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    env = os.environ if env is None else env
    nudge = [sys.executable, "-B", str(NUDGE)] if nudge is None else nudge
    try:
        finish(stdin, out, env, nudge)
    except Allow as e:
        print(one_line(f"{TOOL}: {e}; allowing the finish"), file=err)
    except Exception as e:
        print(one_line(f"{TOOL}: {type(e).__name__}: {e}; allowing the finish"), file=err)
    return 0


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main(stdin=sys.stdin.buffer if sys.stdin is not None else None))
