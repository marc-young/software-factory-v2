"""The browser tool the builder and the UI and UX reviewers look at pages through
(spec 014 US5).

An agent runs the main checkout's copy, never the workspace's:

    python3 -B factory_browse.py <job id> <lens> <command> [<args>]

The lens is builder, ui or ux. The tool names the session `<job id>-builder`
for the builder and `<job id>-reviewer-<lens>` for a reviewer, and computes the
agent's port itself, as the next-action tool does (spec 025 FR-004):
ports.base + ports.step * <job number> + the lens's offset (`builder`,
`reviewer-ui` or `reviewer-ux` in factory_next.PORT_OFFSETS), from the merged
configuration. So the session and the localhost URL on that port (spec 010
FR-008) hold in code, not only in the agent's instructions.

Commands, each one call (open two, more when retried; eval two when run again)
to the browser backend BROWSER_CLI, always
`[BROWSER_CLI, "--session", <session>, ...]` as an argument list, no shell:

    open <path> <width> <height>   set viewport, then open http://localhost:<port><path>
    wait <ms>                      wait 1 to 60000 milliseconds
    screenshot <name>              save <temp>/factory-browse/<session>/<name>.png, print its path
    eval <expression>              run "{\\n" + expression + "\\n}", print the backend's output unchanged
    click <selector>               print CLICKED <selector>
    focus <selector>               print FOCUSED <selector>
    press <key>                    print PRESSED <key>
    close

When the `open` call fails and its output holds `ERR_CONNECTION_REFUSED` (the
dev server is not listening yet), it is made again after a pause of OPEN_PAUSE
(0.5) seconds; no pause starts that would reach OPEN_LIMIT (10) seconds from
just before the first `open` call, and the last attempt's error is reported.
`set viewport` runs once. The eval block gives each call its own scope, so a
top-level `const` or `let` never clashes with a later call on the same page.
When that call fails and its output holds `Illegal return statement`, one more
`eval` runs "(() => {\\n" + expression + "\\n})()", so a top-level `return`
works; its output, or its error, is the command's. A path without a leading `/`
is taken as `/<path>`, so an empty path is `/`. Git Bash turns `/<page>` into
`<root>/<page>` and `#/<page>` into `#<root>/<page>`, where `<root>` is its
install folder, an MSYS root: the folder that holds `usr/bin/msys-2.0.dll`.
Such a `<root>/`, at the start or after one leading `#`, is turned back into
`/`, so `#<root>/runs/x` opens `/#/runs/x`. Any other drive path (`C:...`, also
after a leading `#`) is refused with a hint to drop the `/`. The path, once
restored, has no whitespace or control character. Width and height
are integers from 100 to 4000; a name is letters, digits, `_` and `-`,
starting with a letter or digit; an expression or a selector is one non-empty
argument that does not start with `-`; a key is letters and digits, or such
words joined by `+` (for example `Enter` or `Shift+Tab`). The backend
runs through one command runner, which tests replace. The default runner never
lets the command interpreter act on an argument. When the backend resolves to
a batch file that is an npm shim, it runs the shim's target instead, as an
argument list: the last `"%dp0%\\<path>"` (or `"%~dp0\\<path>"`) on the
shim's `%*` line, an existing `.js` file (run through the shim's `node.exe`,
else `node` on PATH) or `.exe` file. When a batch file would still run (a shim
with no such target, or a `node` that is a batch file), an argument holding
any of `" & | < > ^ % !` or a line break is a usage error, refused before any
backend call; the wrapped eval argument holds line breaks, so such a backend
refuses every eval.

Exit codes: 0 done; 1 the backend can't be run or exits non-zero, after the
`open` retry or the second `eval` above where they apply (a failing
`set viewport` makes no `open` call); 2 a usage or configuration error, with no
backend call. Every error is one line on stderr, starting `factory_browse: `.
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import factory_config
import factory_next

TOOL = "factory_browse"
BROWSER_CLI = "agent-browser"
USAGE = (f"usage: {TOOL}.py <job id> <builder|ui|ux> "
         f"<open|wait|screenshot|eval|click|focus|press|close> [<args>]")
JOB_ID = re.compile(r"[0-9]{3}-[a-z0-9]+(-[a-z0-9]+)*")
LENSES = ("builder", "ui", "ux")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
KEY = re.compile(r"[A-Za-z0-9]+(\+[A-Za-z0-9]+)*")
DIGITS = re.compile(r"[0-9]+")
ARGUMENTS = {"open": 3, "wait": 1, "screenshot": 1, "eval": 1, "click": 1, "focus": 1,
             "press": 1, "close": 0}
SIZE = (100, 4000)
WAIT_MS = (1, 60000)
OPEN_LIMIT = 10  # seconds
OPEN_PAUSE = 0.5
REFUSED = "ERR_CONNECTION_REFUSED"
ILLEGAL_RETURN = "Illegal return statement"
SCREENSHOT_DIR = "factory-browse"
BATCH_SUFFIXES = (".bat", ".cmd")
BATCH_UNSAFE = frozenset("\"&|<>^%!\r\n")
BATCH_UNSAFE_TEXT = "\" & | < > ^ % ! or a line break"
SHIM_TARGET = re.compile(r'"%(?:dp0%|~dp0)\\([^"]*)"')
SHIM_SUFFIXES = (".js", ".exe")
DRIVE_PATH = re.compile(r"[A-Za-z]:")


class UsageError(Exception):
    """A usage or configuration error (exit 2). Its message is one line."""


class BrowseError(Exception):
    """The backend can't be run or failed (exit 1). Its message is one line;
    output is what a failed call wrote to stderr and stdout."""

    def __init__(self, message, output=""):
        super().__init__(message)
        self.output = output


def one_line(text):
    return " ".join(str(text).split())


def is_batch(program):
    return program.lower().endswith(BATCH_SUFFIXES)


def shim_target(shim):
    """The existing .js or .exe file an npm shim runs, or None when not found.

    The target is the last "%dp0%\\<relative path>" (or "%~dp0\\<relative
    path>") on the line holding %*; %dp0% and %~dp0 are the shim's folder.
    """
    try:
        text = Path(shim).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    lines = [line for line in text.splitlines() if "%*" in line]
    found = SHIM_TARGET.findall(lines[-1]) if lines else []
    if not found or "%" in found[-1] or not found[-1].lower().endswith(SHIM_SUFFIXES):
        return None
    target = Path(shim).parent / found[-1].replace("\\", "/")
    return target if target.is_file() else None


def refuse_batch_metacharacters(name, program, args):
    """A batch file runs through the command interpreter, which reads its own
    metacharacters in the arguments whatever the quoting: refuse them."""
    for arg in args:
        if any(c in BATCH_UNSAFE for c in arg):
            raise UsageError(one_line(
                f"{name} is the batch file {program}, which runs through the "
                f"command interpreter, so no argument may hold any of "
                f"{BATCH_UNSAFE_TEXT}; found {arg!r}"))


def check_command(args):
    """The argument list the default runner runs for args; refuse what a batch
    file would let run.

    A batch file that is an npm shim with a target (shim_target) is not run:
    its .exe target runs directly, its .js target through node (the shim's own
    node.exe, else node on PATH). Any other batch file, and a node that is one,
    runs only with no interpreter metacharacter in an argument.
    """
    program = shutil.which(args[0]) or args[0]
    if not is_batch(program):
        return [program, *args[1:]]
    target = shim_target(program)
    if target is None:
        refuse_batch_metacharacters(args[0], program, args[1:])
        return [program, *args[1:]]
    if target.suffix.lower() == ".exe":
        return [str(target), *args[1:]]
    node = Path(program).parent / "node.exe"
    node = str(node) if node.is_file() else shutil.which("node")
    if node is None:
        raise BrowseError(one_line(
            f"cannot run {args[0]}: the npm shim {program} runs {target} through "
            f"node, and node is neither beside it nor on PATH"))
    if is_batch(node):
        refuse_batch_metacharacters("node", node, args[1:])
    return [node, str(target), *args[1:]]


def run_command(args):
    """Run a command; return (exit code, stdout, stderr) as text."""
    command = check_command(args)
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True)
    except OSError as e:
        raise BrowseError(one_line(f"cannot run {args[0]}: {e.strerror or e}")) from None
    return (
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"),
    )


def number(value, what, bounds):
    low, high = bounds
    if not DIGITS.fullmatch(value) or not low <= int(value) <= high:
        raise UsageError(f"{what} must be an integer from {low} to {high}, found {value!r}")
    return int(value)


def is_msys_root(folder):
    """Whether folder, a path ending in `/`, is where MSYS (Git Bash) is installed."""
    return os.path.isfile(folder + "usr/bin/msys-2.0.dll")


def restore_msys_path(path):
    """`/<rest>` when path is `<MSYS root>/<rest>` with a drive, else None."""
    if path[2:3] != "/":
        return None
    for i, char in enumerate(path):
        if char == "/" and is_msys_root(path[:i + 1]):
            return path[i:]
    return None


def page_path(value):
    mark = "#" if value.startswith("#") else ""
    path = value[len(mark):]
    if DRIVE_PATH.match(path):
        restored = restore_msys_path(path)
        if restored is None:
            raise UsageError(f"the path {value!r} is a drive path (a shell may have turned "
                             f"/<page> into one); write the page path without the leading /, "
                             f"for example open dashboard.html <width> <height>")
        value = mark + restored
    if any(c.isspace() or not c.isprintable() for c in value):
        raise UsageError(f"the path must have no whitespace or control character, "
                         f"found {value!r}")
    return value if value.startswith("/") else "/" + value


def plain_argument(value, what):
    if not value or value.startswith("-"):
        raise UsageError(f"the {what} must be non-empty and must not start with -, "
                         f"found {value!r}")
    return value


def parse(argv):
    """(job id, lens, command, checked arguments); raise UsageError."""
    if len(argv) < 3:
        raise UsageError(USAGE)
    job_id, lens, command, args = argv[0], argv[1], argv[2], argv[3:]
    if not JOB_ID.fullmatch(job_id):
        raise UsageError(f"bad job id {job_id!r}")
    if lens not in LENSES:
        raise UsageError(f"the lens must be builder, ui or ux, found {lens!r}")
    if command not in ARGUMENTS:
        raise UsageError(f"unknown command {command!r}; {USAGE}")
    if len(args) != ARGUMENTS[command]:
        raise UsageError(f"{command} takes {ARGUMENTS[command]} argument(s), "
                         f"found {len(args)}; {USAGE}")
    if command == "open":
        args = [page_path(args[0]), number(args[1], "the width", SIZE),
                number(args[2], "the height", SIZE)]
    elif command == "wait":
        args = [number(args[0], "the wait", WAIT_MS)]
    elif command == "screenshot":
        if not NAME.fullmatch(args[0]):
            raise UsageError(f"the screenshot name must be letters, digits, _ and -, "
                             f"starting with a letter or digit, found {args[0]!r}")
    elif command == "eval":
        plain_argument(args[0], "expression")
    elif command in ("click", "focus"):
        plain_argument(args[0], "selector")
    elif command == "press":
        if not KEY.fullmatch(args[0]):
            raise UsageError(f"the key must be letters and digits, or such words joined "
                             f"by +, found {args[0]!r}")
    return job_id, lens, command, args


def session_name(job_id, lens):
    return f"{job_id}-builder" if lens == "builder" else f"{job_id}-reviewer-{lens}"


def port(config, job_id, lens):
    """FR-004 of spec 025 for the agent of this lens."""
    ports = config.get("ports")
    values = []
    for key in ("base", "step"):
        value = ports.get(key) if isinstance(ports, dict) else None
        if not isinstance(value, int) or isinstance(value, bool):
            raise UsageError(f"configuration ports.{key} must be an integer, found {value!r}")
        values.append(value)
    offset = factory_next.PORT_OFFSETS["builder" if lens == "builder" else f"reviewer-{lens}"]
    return values[0] + values[1] * int(job_id[:3]) + offset


class Browser:
    """One agent's session. runner(args) -> (code, stdout, stderr)."""

    def __init__(self, session, runner):
        self.session = session
        self.runner = runner

    def args(self, words):
        return [BROWSER_CLI, "--session", self.session, *words]

    def check(self, *calls):
        """Before any call, refuse what the default runner would refuse (no backend call)."""
        if self.runner is run_command:
            for words in calls:
                check_command(self.args(words))

    def call(self, *words):
        code, stdout, stderr = self.runner(self.args(words))
        if code != 0:
            detail = stderr.strip() or stdout.strip() or f"exit {code}"
            name = " ".join(words[:2]) if words[0] == "set" else words[0]
            raise BrowseError(one_line(f"{BROWSER_CLI} {name} failed: {detail}"),
                              f"{stderr}\n{stdout}")
        return stdout


def open_page(browser, url, clock, sleep):
    """Open url, again while the connection is refused, up to OPEN_LIMIT."""
    start = clock()
    while True:
        try:
            browser.call("open", url)
            return
        except BrowseError as e:
            if REFUSED not in e.output or clock() - start + OPEN_PAUSE >= OPEN_LIMIT:
                raise
        sleep(OPEN_PAUSE)


def evaluate(browser, expression):
    """The output of expression run in a block, or, when it has a top-level
    return, in a function."""
    block = "{\n" + expression + "\n}"
    browser.check(("eval", block))
    try:
        return browser.call("eval", block)
    except BrowseError as e:
        if ILLEGAL_RETURN not in e.output:
            raise
    return browser.call("eval", "(() => {\n" + expression + "\n})()")


def browse(parsed, config, runner, temp_root, out, clock, sleep):
    job_id, lens, command, args = parsed
    session = session_name(job_id, lens)
    url_base = f"http://localhost:{port(config, job_id, lens)}"
    browser = Browser(session, runner)
    if command == "open":
        path, width, height = args
        viewport = ("set", "viewport", str(width), str(height))
        browser.check(viewport, ("open", url_base + path))
        browser.call(*viewport)
        open_page(browser, url_base + path, clock, sleep)
        print(f"OPENED {url_base}{path} {width}x{height}", file=out)
    elif command == "wait":
        browser.check(("wait", str(args[0])))
        browser.call("wait", str(args[0]))
        print(f"WAITED {args[0]}", file=out)
    elif command == "screenshot":
        folder = Path(temp_root).resolve() / SCREENSHOT_DIR / session
        target = folder / f"{args[0]}.png"
        browser.check(("screenshot", str(target)))
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise BrowseError(one_line(f"cannot create {folder}: {e.strerror or e}")) from None
        browser.call("screenshot", str(target))
        print(target, file=out)
    elif command == "eval":
        out.write(evaluate(browser, args[0]))
    elif command in ("click", "focus", "press"):
        browser.check((command, args[0]))
        browser.call(command, args[0])
        done = {"click": "CLICKED", "focus": "FOCUSED", "press": "PRESSED"}[command]
        print(f"{done} {args[0]}", file=out)
    else:
        browser.check(("close",))
        browser.call("close")
        print(f"CLOSED {session}", file=out)


def main(argv=None, shipped_path=None, local_path=None, hosts_dir=None, runner=None,
         temp_root=None, out=None, err=None, clock=None, sleep=None):
    argv = sys.argv[1:] if argv is None else argv
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    runner = run_command if runner is None else runner
    temp_root = tempfile.gettempdir() if temp_root is None else temp_root
    clock = time.monotonic if clock is None else clock
    sleep = time.sleep if sleep is None else sleep
    try:
        parsed = parse(argv)
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        browse(parsed, config, runner, temp_root, out, clock, sleep)
    except (UsageError, factory_config.ConfigError) as e:
        print(prefixed(e), file=err)
        return 2
    except BrowseError as e:
        print(prefixed(e), file=err)
        return 1
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 1
    return 0


def prefixed(error):
    message = one_line(error)
    return message if message.startswith(f"{TOOL}: ") else f"{TOOL}: {message}"


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
