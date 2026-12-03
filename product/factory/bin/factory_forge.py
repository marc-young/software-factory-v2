"""The forge client the Ledger works through (spec 002 FR-014, spec 003 FR-009).

The interface is the smallest one the Ledger needs. Publishing lists the open
PRs whose head is a branch and creates a draft PR. Creating a job reads one
issue, every comment on it (to the last page) and the operator, the forge's
authenticated user (spec 003 FR-010). Every call names the local checkout it
runs in, so the forge finds the repository from its remote. The real client
calls the forge's command-line client through one command runner, which tests
replace. A PR body goes to the client on stdin, never on the command line, and
no issue text is ever an argument.
"""

import json
import re
import subprocess

FORGE_CLI = "gh"
PR_URL = re.compile(r"/pull/(\d+)\s*$")
# The first line of every comment the factory posts (spec 003 FR-008).
MARKER = "<!-- factory -->"
REPO = "repos/{owner}/{repo}"
DETAIL_LIMIT = 200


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

    def _unexpected(self, what, stdout):
        return ForgeError(one_line(
            f"{FORGE_CLI} api {what} returned unexpected output: {stdout[:DETAIL_LIMIT]}"
        ))

    def issue(self, cwd, number):
        """One issue: {number, title, state, author, url, labels, body, is_pull_request}."""
        endpoint = f"{REPO}/issues/{int(number)}"
        stdout = self._run(["api", endpoint], cwd)
        try:
            data = json.loads(stdout)
            item = {
                "number": data["number"],
                "title": data["title"],
                "state": data["state"],
                "author": data["user"]["login"],
                "url": data["html_url"],
                "labels": [label["name"] for label in data["labels"]],
                "body": data.get("body") or "",
                "is_pull_request": "pull_request" in data,
            }
        except (ValueError, TypeError, KeyError):
            raise self._unexpected(endpoint, stdout) from None
        if not (isinstance(item["number"], int) and all(
                isinstance(item[key], str) for key in ("title", "state", "author", "url", "body"))
                and all(isinstance(name, str) for name in item["labels"])):
            raise self._unexpected(endpoint, stdout)
        item["state"] = item["state"].lower()
        return item

    def issue_comments(self, cwd, number):
        """Every comment on an issue, oldest first: a list of {author, created_at, body}."""
        endpoint = f"{REPO}/issues/{int(number)}/comments?per_page=100"
        stdout = self._run(["api", endpoint, "--paginate"], cwd)
        comments = []
        try:
            # --paginate prints one JSON array per page, one after the other.
            decoder = json.JSONDecoder()
            text = stdout.strip()
            pos = 0
            pages = 0
            while pos < len(text):
                page, pos = decoder.raw_decode(text, pos)
                while pos < len(text) and text[pos].isspace():
                    pos += 1
                pages += 1
                for data in page:
                    user = data["user"] or {}
                    comment = {
                        "author": user.get("login") or "",
                        "created_at": data["created_at"],
                        "body": data.get("body") or "",
                    }
                    if not all(isinstance(value, str) for value in comment.values()):
                        raise TypeError("not a string")
                    comments.append(comment)
            if not pages:
                raise ValueError("no page")
        except (ValueError, TypeError, KeyError, AttributeError):
            raise self._unexpected(endpoint, stdout) from None
        return comments

    def operator(self, cwd):
        """The login of the forge's authenticated user (spec 003 FR-010)."""
        stdout = self._run(["api", "user"], cwd)
        try:
            login = json.loads(stdout)["login"]
        except (ValueError, TypeError, KeyError):
            raise self._unexpected("user", stdout) from None
        if not isinstance(login, str) or not login:
            raise self._unexpected("user", stdout)
        return login
