"""The forge client the Ledger works through (spec 002 FR-014, spec 003 FR-009).

The interface is the smallest one the Ledger needs. Publishing lists the open
PRs whose head is a branch and creates a draft PR. Creating a job reads one
issue, every comment on it (to the last page) and the operator, the forge's
authenticated user (spec 003 FR-010). The queue lists every open issue with
the queue label from the forge's REST issue listing, to the last page and with
pull requests left out (spec 003 FR-011), and reads whether a PR is merged.
Every call names the local checkout it runs in, so the forge finds the
repository from its remote. The real client calls the forge's command-line
client through one command runner, which tests replace. A PR body goes to the
client on stdin, never on the command line, and no issue text is ever an
argument.

The Ledger's moves write through four more operations (spec 003 FR-009). A
comment on an issue or a PR goes to the REST comments endpoint with its body
on stdin; the client puts the marker line first when the body doesn't start
with it, so every factory comment carries it (FR-008). A label is added to an
issue, or removed from it; removing a label the issue doesn't carry does
nothing. A draft PR is marked ready for review; a PR that is not a draft is
left as it is. Label names come only from configuration.

A rejection (spec 003 User Story 4) uses two more. A PR is closed with the
command-line client's PR close, which leaves its branch alone. A branch is
deleted on the forge through the REST git refs endpoint, so no local branch is
touched; the branch name comes only from the job id.

The Ledger's merge (spec 007) merges a PR with the command-line client's PR
merge, with the configured method's flag (--merge, --squash or --rebase) and
a match-head-commit guard set to the gated commit, so the forge refuses to
merge any other head. It never asks the client to delete the branch.

The updater (spec 021 User Story 3) lists the issues in a state, open, closed
or all, with their bodies, to the last page and without pull requests. It
creates an issue with no label and opens a PR that is not a draft, each with
its body on stdin.

The orchestrator's answer to a needs-info question (spec 016 User Story 3) is
a reply: a comment posted to the same endpoint, its body on stdin, with no
marker added, so it counts as the operator's reply, not the factory's.

Proposals (spec 019 User Story 3) use four more. The open issues with a label
are listed with their bodies, to the last page and without pull requests. A
label is made to exist: the repository's labels are listed, to the last page,
and the label is created only when it is missing. An issue is created with one
label, or in a named <owner>/<repo> with no label. Both pass the one-line
title as a single --title=<title> argument, so the client can't read it as an
option, and the body on stdin.
"""

import json
import re
import subprocess
from urllib.parse import quote

FORGE_CLI = "gh"
PR_URL = re.compile(r"/pull/(\d+)\s*$")
ISSUE_URL = re.compile(r"/issues/(\d+)\s*$")
ISSUE_STATES = ("open", "closed", "all")
# The first line of every comment the factory posts (spec 003 FR-008).
MARKER = "<!-- factory -->"
REPO = "repos/{owner}/{repo}"
DETAIL_LIMIT = 200
MERGE_FLAGS = {"merge": "--merge", "squash": "--squash", "rebase": "--rebase"}
COMMIT_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


class ForgeError(Exception):
    """A forge failure. Its message is one line."""


def one_line(text):
    return " ".join(str(text).split())


def json_pages(text):
    """The JSON values that --paginate prints one after the other; at least one."""
    decoder = json.JSONDecoder()
    text = text.strip()
    pages = []
    pos = 0
    while pos < len(text):
        page, pos = decoder.raw_decode(text, pos)
        while pos < len(text) and text[pos].isspace():
            pos += 1
        pages.append(page)
    if not pages:
        raise ValueError("no page")
    return pages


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
        return self._create_pr(cwd, base, head, title, body, ["--draft"])

    def create_pr(self, cwd, base, head, title, body):
        """Open a PR, not a draft, from head to base; return {number, url}."""
        return self._create_pr(cwd, base, head, title, body, [])

    def _create_pr(self, cwd, base, head, title, body, flags):
        stdout = self._run(
            ["pr", "create"] + flags + ["--base", base, "--head", head,
                                        "--title", title, "--body-file", "-"],
            cwd,
            stdin=body,
        )
        return self._created(stdout, PR_URL, "pr create", "PR")

    def create_issue(self, cwd, title, body):
        """Open an issue, with no label; return {number, url}."""
        stdout = self._run(["issue", "create", "--title", title, "--body-file", "-"], cwd,
                           stdin=body)
        return self._created(stdout, ISSUE_URL, "issue create", "issue")

    def create_labeled_issue(self, cwd, title, body, label):
        """Open an issue with exactly one label; return {number, url}."""
        stdout = self._run(["issue", "create", f"--title={title}", f"--label={label}",
                            "--body-file", "-"], cwd, stdin=body)
        return self._created(stdout, ISSUE_URL, "issue create", "issue")

    def create_repo_issue(self, cwd, repo, title, body):
        """Open an issue, with no label, in the repository <owner>/<repo>; return {number, url}."""
        stdout = self._run(["issue", "create", f"--repo={repo}", f"--title={title}",
                            "--body-file", "-"], cwd, stdin=body)
        return self._created(stdout, ISSUE_URL, "issue create", "issue")

    def ensure_label(self, cwd, label):
        """Create the label on the repository unless it exists; return whether it was created."""
        endpoint = f"{REPO}/labels?per_page=100"
        stdout = self._run(["api", endpoint, "--paginate"], cwd)
        names = []
        try:
            for page in json_pages(stdout):
                if not isinstance(page, list):
                    raise TypeError("not a list")
                for data in page:
                    names.append(data["name"])
        except (ValueError, TypeError, KeyError):
            raise self._unexpected(endpoint, stdout) from None
        if label in names:
            return False
        self._run(["api", f"{REPO}/labels", "--method", "POST", "-f", f"name={label}"], cwd)
        return True

    def _created(self, stdout, pattern, command, what):
        """{number, url} from the URL the client prints last."""
        lines = stdout.strip().splitlines()
        url = lines[-1].strip() if lines else ""
        match = pattern.search(url)
        if not match:
            raise ForgeError(
                one_line(f"{FORGE_CLI} {command} printed no {what} URL: {stdout}")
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
            for page in json_pages(stdout):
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
        except (ValueError, TypeError, KeyError, AttributeError):
            raise self._unexpected(endpoint, stdout) from None
        return comments

    def open_issues(self, cwd, label):
        """Every open issue with the label, from every page and without pull requests.

        A list of {number, title, state, labels}. The forge's REST issue listing
        is read, never a search index, and there is no cap (spec 003 FR-011).
        """
        endpoint = (f"{REPO}/issues?state=open&labels={quote(label, safe='')}"
                    f"&per_page=100")
        stdout = self._run(["api", endpoint, "--paginate"], cwd)
        issues = []
        try:
            for page in json_pages(stdout):
                if not isinstance(page, list):
                    raise TypeError("not a list")
                for data in page:
                    if not isinstance(data, dict):
                        raise TypeError("not an object")
                    if "pull_request" in data:
                        continue
                    item = {
                        "number": data["number"],
                        "title": data["title"],
                        "state": data["state"],
                        "labels": [entry["name"] for entry in data["labels"]],
                    }
                    if not (isinstance(item["number"], int)
                            and not isinstance(item["number"], bool)
                            and isinstance(item["title"], str)
                            and isinstance(item["state"], str)
                            and all(isinstance(name, str) for name in item["labels"])):
                        raise TypeError("unexpected item")
                    item["state"] = item["state"].lower()
                    issues.append(item)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise self._unexpected(endpoint, stdout) from None
        return issues

    def issues(self, cwd, state):
        """Every issue in state (open, closed or all), from every page, without pull requests.

        A list of {number, title, state, body}.
        """
        if state not in ISSUE_STATES:
            raise ForgeError(one_line(f"unknown issue state {json.dumps(state)}"))
        return self._issue_listing(cwd, f"{REPO}/issues?state={state}&per_page=100")

    def labeled_issues(self, cwd, label):
        """Every open issue with the label, with its body, from every page, without pull requests.

        A list of {number, title, state, body}.
        """
        return self._issue_listing(
            cwd, f"{REPO}/issues?state=open&labels={quote(label, safe='')}&per_page=100")

    def _issue_listing(self, cwd, endpoint):
        stdout = self._run(["api", endpoint, "--paginate"], cwd)
        issues = []
        try:
            for page in json_pages(stdout):
                if not isinstance(page, list):
                    raise TypeError("not a list")
                for data in page:
                    if not isinstance(data, dict):
                        raise TypeError("not an object")
                    if "pull_request" in data:
                        continue
                    item = {
                        "number": data["number"],
                        "title": data["title"],
                        "state": data["state"],
                        "body": data.get("body") or "",
                    }
                    if not (isinstance(item["number"], int)
                            and not isinstance(item["number"], bool)
                            and all(isinstance(item[key], str)
                                    for key in ("title", "state", "body"))):
                        raise TypeError("unexpected item")
                    item["state"] = item["state"].lower()
                    issues.append(item)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise self._unexpected(endpoint, stdout) from None
        return issues

    def pr_merged(self, cwd, number):
        """Whether the PR is merged, from the forge's merged field."""
        endpoint = f"{REPO}/pulls/{int(number)}"
        stdout = self._run(["api", endpoint], cwd)
        try:
            merged = json.loads(stdout)["merged"]
        except (ValueError, TypeError, KeyError):
            raise self._unexpected(endpoint, stdout) from None
        if not isinstance(merged, bool):
            raise self._unexpected(endpoint, stdout)
        return merged

    def comment(self, cwd, number, body):
        """Post a comment on an issue or a PR; the marker is always its first line."""
        if body.split("\n", 1)[0].strip() != MARKER:
            body = f"{MARKER}\n{body}"
        self.reply(cwd, number, body)

    def reply(self, cwd, number, body):
        """Post a comment on an issue with the body unchanged: no marker is added."""
        endpoint = f"{REPO}/issues/{int(number)}/comments"
        # -F body=@- reads the field's value from stdin, unchanged.
        self._run(["api", endpoint, "--method", "POST", "-F", "body=@-"], cwd, stdin=body)

    def add_label(self, cwd, number, label):
        """Add a label to an issue; adding one it already carries changes nothing."""
        endpoint = f"{REPO}/issues/{int(number)}/labels"
        self._run(["api", endpoint, "--method", "POST", "-f", f"labels[]={label}"], cwd)

    def remove_label(self, cwd, number, label):
        """Remove a label from an issue; nothing happens when the issue lacks it."""
        if label not in self.issue(cwd, number)["labels"]:
            return
        endpoint = f"{REPO}/issues/{int(number)}/labels/{quote(label, safe='')}"
        self._run(["api", endpoint, "--method", "DELETE"], cwd)

    def mark_ready(self, cwd, number):
        """Mark a draft PR ready for review; a PR that is not a draft is left alone."""
        endpoint = f"{REPO}/pulls/{int(number)}"
        stdout = self._run(["api", endpoint], cwd)
        try:
            draft = json.loads(stdout)["draft"]
        except (ValueError, TypeError, KeyError):
            raise self._unexpected(endpoint, stdout) from None
        if not isinstance(draft, bool):
            raise self._unexpected(endpoint, stdout)
        if draft:
            self._run(["pr", "ready", str(int(number))], cwd)

    def close_pr(self, cwd, number):
        """Close a PR; its branch is left alone."""
        self._run(["pr", "close", str(int(number))], cwd)

    def merge_pr(self, cwd, number, method, head):
        """Merge a PR with method, only while its head is the commit head; no branch deleted."""
        if method not in MERGE_FLAGS:
            raise ForgeError(one_line(f"unknown merge method {json.dumps(method)}"))
        if not isinstance(head, str) or not COMMIT_SHA.match(head):
            raise ForgeError(one_line(f"not a full commit sha: {json.dumps(head)}"))
        self._run(["pr", "merge", str(int(number)), MERGE_FLAGS[method],
                   "--match-head-commit", head], cwd)

    def delete_branch(self, cwd, branch):
        """Delete a branch on the forge's repository; no local branch is touched."""
        endpoint = f"{REPO}/git/refs/heads/{quote(branch, safe='/')}"
        self._run(["api", endpoint, "--method", "DELETE"], cwd)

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
