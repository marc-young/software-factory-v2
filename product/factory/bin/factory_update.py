"""The updater: merge a newer upstream on a branch (spec 021 User Story 1).

It works on the git repository that contains the current directory, the
project root, and refuses (exit 2, before any branch is made) a dirty working
tree, an option value that starts with `-`, a ref that is a refspec, a missing
or empty pin without --base, a base that isn't hex or doesn't resolve to a
commit, an unsafe entry in the new manifest and an existing local branch
factory-update/<short>.

The upstream is --from, else upstream_url from the merged configuration, else
DEFAULT_UPSTREAM (FR-003). It fetches --ref (default main) with no tags. The
base is --base, else the pin factory/UPSTREAM. When the fetched commit is the
base, it prints `already up to date at <short>` and changes nothing.

Otherwise it creates and checks out factory-update/<short> from HEAD and
handles every file of the new manifest factory/manifest.txt, in manifest
order, comparing HEAD's copy with the base and new versions after turning
CRLF into LF:

    manual <path>    gate-protected, changed upstream, and HEAD's copy differs
                     from the new version: never written
    added <path>     HEAD lacks it: the new version is written
    updated <path>   HEAD's copy equals the base version: the new one is written
    merged <path>    a clean three-way merge (base, project, new) is written
    conflict <path>  the merge with conflict markers is written

Upstream not changing a file, or HEAD's copy already being the new version,
prints nothing. For every path the base manifest listed and the new one
doesn't, it prints `manual` (gate-protected; never deleted), `deleted` (HEAD's
copy equals the base version; removed) or `kept`, and nothing when HEAD lacks
it. A base without a manifest deletes nothing and says so. An unsafe base
manifest entry is skipped with a warning line.

Every file is staged as a blob with the new upstream mode and checked out
from the index, so version control's line-ending rules apply (FR-004). It
never writes or deletes a gate-protected path, which is the Gate's
factory-owned list (FR-001, FR-002), and never writes a project-owned path
but the pin. One commit `Update factory to <short>` holds every change and
the pin, then it prints `committed <short commit> on factory-update/<short>`.
It pushes nothing.

    python3 -B factory_update.py [--ref REF] [--from URL] [--base SHA]

Exit codes: 0 updated or up to date, 1 a conflict was committed, 2 a refusal
or an error (one line on stderr).
"""

import sys

sys.dont_write_bytecode = True

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

import factory_config
import factory_gate
import factory_hosts

TOOL = "factory_update"
DEFAULT_UPSTREAM = "https://github.com/marc-young/software-factory-v2.git"
DEFAULT_REF = "main"
MANIFEST = "factory/manifest.txt"
PIN = "factory/UPSTREAM"
FACTORY_FOLDER = "factory"
# The gate-protected files that are shipped, so they may be in a manifest: the
# shipped config and the adapter's permission settings (manual when changed).
SHIPPED_CONFIG = "factory/config.json"
BRANCH_PREFIX = "factory-update/"
SHORT = 7
REGULAR_MODES = ("100644", "100755")
HEX = re.compile(r"[0-9a-fA-F]{4,40}")
SHORT_NAME = re.compile(r"~[0-9]")
DRIVE = re.compile(r"[A-Za-z]:")


class UpdateError(Exception):
    """A refusal or an error. Its message is the one line to print."""


def one_line(text):
    return factory_config.one_line(text)


# ---- git ---------------------------------------------------------------------------

def git(root, *args, data=None, check=True):
    """Run git in root; return (exit code, stdout bytes)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        done = subprocess.run(
            ["git", "-C", str(root)] + list(args), input=data, capture_output=True,
            stdin=None if data is not None else subprocess.DEVNULL, env=env,
        )
    except OSError as e:
        raise UpdateError(f"cannot run git: {e.strerror or e}") from None
    if check and done.returncode != 0:
        detail = one_line(done.stderr.decode("utf-8", "replace")) or f"exit {done.returncode}"
        raise UpdateError(f"git {args[0]} failed: {detail}")
    return done.returncode, done.stdout


def git_text(root, *args, data=None):
    return git(root, *args, data=data)[1].decode("utf-8", "replace").strip()


def resolve(root, name):
    """The full SHA of commit name, or None."""
    code, out = git(root, "rev-parse", "-q", "--verify", f"{name}^{{commit}}", check=False)
    return out.decode("utf-8", "replace").strip() if code == 0 else None


def tree(root, commit):
    """{path: (mode, type, object)} of every entry in commit, recursively."""
    _, out = git(root, "ls-tree", "-r", "-z", commit)
    entries = {}
    for item in out.split(b"\0"):
        if not item:
            continue
        meta, _, path = item.partition(b"\t")
        mode, kind, sha = meta.decode("ascii").split(" ")
        entries[path.decode("utf-8", "replace")] = (mode, kind, sha)
    return entries


def regular(entries, path):
    """(mode, blob) of a regular file at path, or None."""
    entry = entries.get(path)
    if entry is None or entry[1] != "blob" or entry[0] not in REGULAR_MODES:
        return None
    return entry[0], entry[2]


def blob(root, sha):
    return git(root, "cat-file", "blob", sha)[1]


def lf(data):
    return data.replace(b"\r\n", b"\n")


# ---- the protected sets ----------------------------------------------------------

def gate_protected(permissions):
    """The Gate's factory-owned files and folders (FR-002): never a copy."""
    return factory_gate.factory_owned_paths(permissions)


def is_gate_protected(path, permissions):
    return factory_gate.is_factory_owned(path, permissions)


def is_project_owned(path, permissions):
    """The gate-protected files that aren't shipped, plus the pin; ignoring case."""
    if path.casefold() == PIN.casefold():
        return True
    shipped = (SHIPPED_CONFIG.casefold(), permissions.casefold())
    return is_gate_protected(path, permissions) and path.casefold() not in shipped


# ---- the manifest ----------------------------------------------------------------

def manifest_entries(text):
    """The manifest's paths in order: blank and # comment lines skipped, duplicates once."""
    entries = []
    for line in text.split("\n"):
        entry = line.rstrip("\r")
        if not entry.strip() or entry.lstrip().startswith("#"):
            continue
        if entry not in entries:
            entries.append(entry)
    return entries


def unsafe_reason(entry, host_folder, permissions, entries):
    """Why a manifest entry is unsafe (US1.6), or None. entries is the commit's tree."""
    if entry.startswith("/"):
        return "it is absolute"
    if "\\" in entry:
        return "it has a backslash"
    if DRIVE.match(entry):
        return "it has a drive letter"
    parts = entry.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "it has an empty, . or .. component"
    if any(part.casefold() == ".git" for part in parts):
        return "it is inside .git"
    if any(SHORT_NAME.search(part) for part in parts):
        return "it has an 8.3 short name"
    if is_project_owned(entry, permissions):
        return "it is project-owned"
    if parts[0].casefold() not in (host_folder.casefold(), FACTORY_FOLDER):
        return f"it is outside {host_folder}/ and {FACTORY_FOLDER}/"
    if regular(entries, entry) is None:
        return "it is not a regular file"
    return None


def read_manifest(root, commit):
    """The manifest's entries at commit, or None when it has none."""
    code, out = git(root, "cat-file", "blob", f"{commit}:{MANIFEST}", check=False)
    if code != 0:
        return None
    try:
        return manifest_entries(out.decode("utf-8"))
    except UnicodeDecodeError:
        raise UpdateError(f"{MANIFEST} at {commit[:SHORT]} is not UTF-8") from None


# ---- the merge ---------------------------------------------------------------------

def merge(base, project, new, short):
    """(clean, result) of a three-way merge of LF texts, labelled project and upstream."""
    with tempfile.TemporaryDirectory(prefix="factory-update-") as folder:
        names = []
        for name, data in (("project", project), ("base", base), ("upstream", new)):
            path = Path(folder) / name
            path.write_bytes(data)
            names.append(str(path))
        try:
            done = subprocess.run(
                ["git", "merge-file", "-p", "-L", "project", "-L", "base",
                 "-L", f"upstream {short}"] + names,
                capture_output=True, stdin=subprocess.DEVNULL,
            )
        except OSError as e:
            raise UpdateError(f"cannot run git: {e.strerror or e}") from None
    if done.returncode < 0 or done.returncode > 127:
        detail = one_line(done.stderr.decode("utf-8", "replace")) or f"exit {done.returncode}"
        raise UpdateError(f"git merge-file failed: {detail}")
    return done.returncode == 0, done.stdout


def plan(root, base, new, short, host_folder, permissions, out):
    """[(status, path, action)]; action is (mode, bytes) to write, "delete" or None.

    It reads only: nothing is written until every entry is decided.
    """
    new_tree, base_tree, head_tree = tree(root, new), tree(root, base), tree(root, "HEAD")
    new_entries = read_manifest(root, new)
    if new_entries is None:
        raise UpdateError(f"upstream {short} has no {MANIFEST}")
    for entry in new_entries:
        reason = unsafe_reason(entry, host_folder, permissions, new_tree)
        if reason is not None:
            raise UpdateError(f"unsafe manifest entry {entry} at upstream {short}: {reason}")
    base_entries = read_manifest(root, base)
    safe_base = []
    for entry in base_entries or ():
        reason = unsafe_reason(entry, host_folder, permissions, base_tree)
        if reason is None:
            safe_base.append(entry)
        else:
            print(f"warning: skipped unsafe base manifest entry {entry}: {reason}", file=out)

    steps = []
    for path in new_entries:
        mode, sha = regular(new_tree, path)
        base_file = regular(base_tree, path)
        if base_file == (mode, sha):
            continue
        new_data = blob(root, sha)
        project_file = regular(head_tree, path)
        project_data = None if project_file is None else blob(root, project_file[1])
        if (project_file is not None and project_file[0] == mode
                and lf(project_data) == lf(new_data)):
            continue
        if is_gate_protected(path, permissions):
            steps.append(("manual", path, None))
        elif project_file is None:
            steps.append(("added", path, (mode, new_data)))
        else:
            base_data = b"" if base_file is None else lf(blob(root, base_file[1]))
            if base_file is not None and lf(project_data) == base_data:
                steps.append(("updated", path, (mode, new_data)))
            else:
                clean, result = merge(base_data, lf(project_data), lf(new_data), short)
                steps.append(("merged" if clean else "conflict", path, (mode, result)))

    if base_entries is None:
        steps.append((None, f"no manifest at base {base[:SHORT]}: nothing deleted", None))
    for path in safe_base:
        if path in new_entries:
            continue
        project_file = regular(head_tree, path)
        if project_file is None:
            continue
        if is_gate_protected(path, permissions):
            steps.append(("manual", path, None))
            continue
        base_file = regular(base_tree, path)
        if (base_file is not None
                and lf(blob(root, project_file[1])) == lf(blob(root, base_file[1]))):
            steps.append(("deleted", path, "delete"))
        else:
            steps.append(("kept", path, None))
    return steps


def write_file(root, path, mode, data):
    """Stage data as a blob with mode and check it out through the line-ending rules."""
    sha = git_text(root, "hash-object", "-w", "--stdin", "--no-filters", data=data)
    git(root, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")
    git(root, "checkout-index", "-f", "--", path)


# ---- the run -----------------------------------------------------------------------

def upstream_url(from_url, config):
    """--from, else upstream_url from the configuration, else the default (FR-003)."""
    if from_url is not None:
        return from_url
    value = config.get("upstream_url")
    if value is not None:
        if not isinstance(value, str) or not value:
            raise UpdateError(f"upstream_url must be a non-empty string, found "
                              f"{factory_config.quote(value)}")
        return value
    return DEFAULT_UPSTREAM


def check_ref(root, ref):
    if ":" in ref or "*" in ref or ref.startswith("+"):
        raise UpdateError(f"--ref {ref} is a refspec; give a branch or tag name")
    code, _ = git(root, "check-ref-format", "--allow-onelevel", ref, check=False)
    if code != 0:
        raise UpdateError(f"--ref {ref} is not a valid ref name")


def project_root(cwd):
    code, out = git(cwd, "rev-parse", "--show-toplevel", check=False)
    if code != 0:
        raise UpdateError(f"{Path(cwd).as_posix()} is not inside a git repository")
    return Path(out.decode("utf-8", "replace").strip())


def read_pin(root):
    path = root / PIN
    if not path.is_file():
        raise UpdateError(f"no upstream pin {PIN}; pass --base")
    text = path.read_bytes().decode("utf-8", "replace").strip()
    if not text:
        raise UpdateError(f"the upstream pin {PIN} is empty; pass --base")
    return text


def update(cwd, ref, from_url, base, config, hosts_dir, out):
    """Run the update. Return the exit code (0 or 1); raise UpdateError on refusals."""
    for option, value in (("--ref", ref), ("--from", from_url), ("--base", base)):
        if value is not None and value.startswith("-"):
            raise UpdateError(f"{option} value {value} starts with -")
    root = project_root(cwd)
    if git(root, "status", "--porcelain")[1].strip():
        raise UpdateError("the working tree is not clean; commit or stash first")
    adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
    permissions = factory_gate.permission_settings(adapter)
    host_folder = adapter.declarations["render"]["host_folder"]
    url = upstream_url(from_url, config)
    if url.startswith("-"):
        raise UpdateError(f"upstream_url {url} starts with -")
    ref = DEFAULT_REF if ref is None else ref
    check_ref(root, ref)
    base = read_pin(root) if base is None else base
    if not HEX.fullmatch(base):
        raise UpdateError(f"base {base} is not 4 to 40 hex characters")

    code, _ = git(root, "fetch", "--no-tags", "--quiet", url, ref, check=False)
    if code != 0:
        raise UpdateError(f"cannot fetch {ref} from {url}")
    new = resolve(root, "FETCH_HEAD")
    if new is None:
        raise UpdateError(f"{ref} from {url} is not a commit")
    base_commit = resolve(root, base)
    if base_commit is None:
        raise UpdateError(f"base {base} is not a commit after fetching {ref} from {url}")
    short = new[:SHORT]
    if base_commit == new:
        print(f"already up to date at {short}", file=out)
        return 0
    branch = BRANCH_PREFIX + short
    if resolve(root, f"refs/heads/{branch}") is not None:
        raise UpdateError(f"branch {branch} already exists")

    steps = plan(root, base_commit, new, short, host_folder, permissions, out)
    git(root, "checkout", "-q", "-b", branch)
    conflicts = False
    for status, path, action in steps:
        if status is None:
            print(path, file=out)
            continue
        if action == "delete":
            git(root, "rm", "-q", "--", path)
        elif action is not None:
            write_file(root, path, *action)
        conflicts = conflicts or status == "conflict"
        print(f"{status} {path}", file=out)
    write_file(root, PIN, "100644", f"{new}\n".encode())
    git(root, "commit", "-q", "-m", f"Update factory to {short}")
    print(f"committed {git_text(root, 'rev-parse', '--short=7', 'HEAD')} on {branch}", file=out)
    return 1 if conflicts else 0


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


def main(argv=None, cwd=None, shipped_path=None, local_path=None, hosts_dir=None,
         out=None, err=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    parser = Parser(prog=TOOL, description="Merge a newer upstream factory on a branch.",
                    out=out, err=err)
    parser.add_argument("--ref", help="the upstream ref to fetch (default main)")
    parser.add_argument("--from", dest="from_url", metavar="URL", help="the upstream URL")
    parser.add_argument("--base", metavar="SHA", help="the base commit (default the pin)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        return update(os.getcwd() if cwd is None else cwd, args.ref, args.from_url,
                      args.base, config, hosts_dir, out)
    except (UpdateError, factory_config.ConfigError, factory_hosts.HostError,
            factory_gate.GateError) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 2
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 2


if __name__ == "__main__":
    sys.exit(main())
