"""The forge client the Ledger publishes through (spec 002 FR-014, spec 003 FR-009).

The interface is the smallest one publishing needs: list the open PRs whose
head is a branch, and create a draft PR. Every call names the local checkout
it runs in, so the forge finds the repository from its remote. The real client
calls the forge's command-line client through one command runner, which tests
replace. A PR body goes to the client on stdin, never on the command line.
"""

import json
import re
import subprocess

FORGE_CLI = "gh"
PR_URL = re.compile(r"/pull/(\d+)\s*$")


class ForgeError(Exception):
    """A forge failure. Its message is one line."""


def one_line(text):
    return " ".join(str(text).split())


def run_command(args, cwd, stdin=None):
    """Run a command; return (exit code, stdout, stderr) as text."""
    try:
        done = subprocess.run(
            args, cwd=cwd, input=(stdin or "").encode("utf-8"), capture_output=True
        )
    except OSError as e:
        raise ForgeError(one_line(f"cannot run {args[0]}: {e.strerror or e}")) from None
    return (
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"),
    )


class Forge:
    """The real forge client. runner(args, cwd, stdin) -> (code, stdout, stderr)."""

    def __init__(self, runner=run_command):
        self.runner = runner

    def _run(self, args, cwd, stdin=None):
        code, stdout, stderr = self.runner([FORGE_CLI] + args, cwd, stdin)
        if code != 0:
            detail = one_line(stderr) or one_line(stdout) or f"exit {code}"
            raise ForgeError(one_line(f"{FORGE_CLI} {args[0]} {args[1]} failed: {detail}"))
        return stdout

    def open_prs(self, cwd, head):
        """The open PRs whose head is the branch head: a list of {number, url}."""
        stdout = self._run(
            ["pr", "list", "--head", head, "--state", "open", "--json", "number,url"], cwd
        )
        try:
            prs = json.loads(stdout)
            return [{"number": int(pr["number"]), "url": str(pr["url"])} for pr in prs]
        except (ValueError, TypeError, KeyError):
            raise ForgeError(
                one_line(f"{FORGE_CLI} pr list returned unexpected output: {stdout}")
            ) from None

    def create_draft_pr(self, cwd, base, head, title, body):
        """Open a draft PR from head to base; return {number, url}."""
        stdout = self._run(
            ["pr", "create", "--draft", "--base", base, "--head", head,
             "--title", title, "--body-file", "-"],
            cwd,
            stdin=body,
        )
        lines = stdout.strip().splitlines()
        url = lines[-1].strip() if lines else ""
        match = PR_URL.search(url)
        if not match:
            raise ForgeError(
                one_line(f"{FORGE_CLI} pr create printed no PR URL: {stdout}")
            )
        return {"number": int(match.group(1)), "url": url}
