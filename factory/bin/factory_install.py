"""The install copy: copy the shipped files from one upstream commit (spec 022 US1.2).

It is the Copy step of the install guide, factory/INSTALL.md, run from a clone
of the factory's source with the project root as the working directory:

    python3 -B <source clone>/factory/bin/factory_install.py [--from URL] [--ref REF]

It works on the git repository that contains the working directory and
refuses outside one. It fetches --ref (default main) from --from (default the
updater's DEFAULT_UPSTREAM) with no tags, resolves the fetched commit to its
full SHA and reads factory/manifest.txt from that one commit with the
updater's parser. The host folder and the permission settings path come from
the adapter that the shipped config next to this tool names. Every entry is
checked with the updater's unsafe-entry rules (021 US1.6) against that
commit's tree.

Refusals (exit 2, one line on stderr, no file and no pin written): an unsafe
entry, a missing or non-UTF-8 manifest, a failed fetch, a bad --ref, an option
value that starts with `-`, an existing permission settings file that an
allowlist append can't safely be made to, and a factory/local that exists and
is not a directory.

Clashes (exit 1, nothing written): a manifest path other than the permission
settings file, factory/checks.sh or factory/UPSTREAM that already exists in
the project prints `clash <path>` for each one.

Otherwise, in manifest order, it writes each entry's blob bytes unchanged and
stages the blob with its mode, so the executable bit survives a file system
without one (`added <path>`). An existing permission settings file gains the
shipped file's missing permissions.allow entries, inserted as text only, every
other byte kept (`merged <path>`). Then it writes and stages the placeholder
checks script factory/checks.sh, which fails until the project replaces it,
then, unless it exists, an empty factory/local/.gitkeep, which is created, not
shipped, so the folder for local additions is always there, and last the pin
factory/UPSTREAM holding the full SHA. It prints `installed <short> from
<url>`. Every output line has the credentials of every scheme:// URL removed. It never commits, pushes or calls the forge.

Exit codes: 0 installed, 1 a clash, 2 a refusal or an error (one line on stderr).
"""

import sys

sys.dont_write_bytecode = True

import contextlib
import json
import os
from pathlib import Path

import factory_config
import factory_gate
import factory_hosts
import factory_update

TOOL = "factory_install"
CHECKS = "factory/checks.sh"
LOCAL_DIR = "factory/local"
GITKEEP = f"{LOCAL_DIR}/.gitkeep"
PIN = factory_update.PIN
EXECUTABLE = "100755"
REGULAR = "100644"
SHORT = factory_update.SHORT
PLACEHOLDER = (
    "#!/bin/sh\n"
    "echo \"factory/checks.sh is a placeholder: replace it with the project's checks"
    " (factory/INSTALL.md, Adapt)\" >&2\n"
    "exit 1\n"
)


class InstallError(Exception):
    """A refusal or an error (exit 2). Its message is the one line to print."""


class ClashError(Exception):
    """Paths the install would write already exist (exit 1). One line."""


def shipped_config(shipped_path, hosts_dir):
    """The shipped config next to the tool, validated; no local config is read."""
    try:
        config = factory_config.read_object(shipped_path)
        factory_config.validate(config, lambda key: shipped_path,
                                factory_config.HostRegistry(hosts_dir))
    except factory_config.ConfigProblem as p:
        raise InstallError(f"{p.path}: {p.problem}") from None
    return config


def fetch(root, url, ref):
    """The full SHA of ref fetched from url, with no tags."""
    code, _ = factory_update.git(root, "fetch", "--no-tags", "--quiet", url, ref, check=False)
    if code != 0:
        raise InstallError(f"cannot fetch {ref} from {url}")
    commit = factory_update.resolve(root, "FETCH_HEAD")
    if commit is None:
        raise InstallError(f"{ref} from {url} is not a commit")
    return commit


def allow_list(text, name):
    """permissions.allow of settings text; refuse a file add_allow can't append to."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise InstallError(f"{name} is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise InstallError(f"{name} is not a JSON object")
    permissions = data.get("permissions", {})
    if not isinstance(permissions, dict):
        raise InstallError(f"{name}: permissions is not an object")
    allow = permissions.get("allow", [])
    if not isinstance(allow, list):
        raise InstallError(f"{name}: permissions.allow is not a list")
    return allow


def merged_settings(root, sha, short, path):
    """The project's settings text with the shipped allow entries it lacks appended."""
    target = root / path
    name = f"{path} in the project"
    if not target.is_file():
        raise InstallError(f"{name} is not a regular file")
    try:
        text = target.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise InstallError(f"{name} is not UTF-8") from None
    try:
        shipped = factory_update.blob(root, sha).decode("utf-8")
    except UnicodeDecodeError:
        raise InstallError(f"{path} at upstream {short} is not UTF-8") from None
    present = allow_list(text, name)
    missing = []
    for value in allow_list(shipped, f"{path} at upstream {short}"):
        if value not in present and value not in missing:
            missing.append(value)
    return factory_update.add_allow(text, missing) if missing else text


def plan(root, commit, host_folder, permissions):
    """(clashes, [(path, mode, blob)], {settings path: merged text}); reads only."""
    short = commit[:SHORT]
    entries = factory_update.read_manifest(root, commit)
    if entries is None:
        raise InstallError(f"upstream {short} has no {factory_update.MANIFEST}")
    tree = factory_update.tree(root, commit)
    for entry in entries:
        reason = factory_update.unsafe_reason(entry, host_folder, permissions, tree)
        if reason is not None:
            raise InstallError(f"unsafe manifest entry {entry} at upstream {short}: {reason}")
    files, merges, clashes = [], {}, []
    for entry in entries:
        mode, sha = factory_update.regular(tree, entry)
        files.append((entry, mode, sha))
        if not os.path.lexists(root / entry):
            continue
        if entry == permissions:
            merges[entry] = merged_settings(root, sha, short, entry)
        else:
            clashes.append(entry)
    clashes += [path for path in (CHECKS, PIN) if os.path.lexists(root / path)]
    local = root / LOCAL_DIR
    if os.path.lexists(local) and (local.is_symlink() or not local.is_dir()):
        raise InstallError(f"{LOCAL_DIR} exists in the project and is not a directory")
    return clashes, files, merges


def write(root, path, mode, sha, data):
    """Write data unchanged at path, then stage blob sha there with mode."""
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    if os.name != "nt":
        os.chmod(target, 0o755 if mode == EXECUTABLE else 0o644)
    factory_update.git(root, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")


def write_new(root, path, mode, data):
    sha = factory_update.git_text(root, "hash-object", "-w", "--stdin", "--no-filters", data=data)
    write(root, path, mode, sha, data)


def install(cwd, ref, from_url, config, hosts_dir, out):
    """Copy the shipped files and return 0; raise ClashError or InstallError."""
    factory_update.check_values(ref, from_url, None)
    root = factory_update.project_root(cwd)
    permissions, host_folder = factory_update.host_paths(config, hosts_dir)
    url = factory_update.DEFAULT_UPSTREAM if from_url is None else from_url
    ref = factory_update.DEFAULT_REF if ref is None else ref
    factory_update.check_ref(root, ref)

    commit = fetch(root, url, ref)
    clashes, files, merges = plan(root, commit, host_folder, permissions)
    for path in clashes:
        print(f"clash {path}", file=out)
    if clashes:
        raise ClashError(f"{len(clashes)} path(s) already exist in the project; "
                         f"nothing was written")

    try:
        for path, mode, sha in files:
            if path in merges:
                (root / path).write_bytes(merges[path].encode("utf-8"))
                print(f"merged {path}", file=out)
            else:
                write(root, path, mode, sha, factory_update.blob(root, sha))
                print(f"added {path}", file=out)
        write_new(root, CHECKS, EXECUTABLE, PLACEHOLDER.encode("utf-8"))
        print(f"added {CHECKS}", file=out)
        if not os.path.lexists(root / GITKEEP):
            write_new(root, GITKEEP, REGULAR, b"")
            print(f"added {GITKEEP}", file=out)
        write_new(root, PIN, REGULAR, f"{commit}\n".encode("ascii"))
        print(f"added {PIN}", file=out)
    except OSError as e:
        raise InstallError(f"cannot write {e.filename or 'a file'}: {e.strerror or e}") from None
    print(f"installed {commit[:SHORT]} from {url}", file=out)
    return 0


def main(argv=None, cwd=None, shipped_path=None, hosts_dir=None, out=None, err=None):
    out = factory_update.Redacted(sys.stdout if out is None else out)
    err = factory_update.Redacted(sys.stderr if err is None else err)
    parser = factory_update.Parser(
        prog=TOOL, description="Copy the shipped factory files from one upstream commit.",
        out=out, err=err)
    parser.add_argument("--ref", help="the upstream ref to fetch (default main)")
    parser.add_argument("--from", dest="from_url", metavar="URL",
                        help="the upstream URL (default the factory's source)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return e.code
    shipped_path = factory_config.SHIPPED_PATH if shipped_path is None else Path(shipped_path)
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    cwd = os.getcwd() if cwd is None else cwd
    try:
        config = shipped_config(shipped_path, hosts_dir)
        return install(cwd, args.ref, args.from_url, config, hosts_dir, out)
    except ClashError as e:
        print(factory_update.one_line(f"{TOOL}: {e}"), file=err)
        return 1
    except (InstallError, factory_update.UpdateError, factory_hosts.HostError,
            factory_gate.GateError) as e:
        print(factory_update.one_line(f"{TOOL}: {e}"), file=err)
        return 2
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(factory_update.one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"),
              file=err)
        return 2


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
