"""The updater: merge a newer upstream on a branch (spec 021 User Stories 1 to 3).

It works on the git repository that contains the current directory, the
project root, and refuses (exit 2, before any branch is made) a dirty working
tree, HEAD missing a commit of origin/<base_branch> after fetching it from
origin (pull first), an option value that starts with `-`, a ref that is a
refspec, a missing
or empty pin without --base, a base that isn't hex or doesn't resolve to a
commit, an unsafe entry in the new manifest, a manifest or CHANGELOG.md at
base or new that isn't UTF-8, a malformed applied step in a new changelog
entry, a permission settings file at HEAD that an allow step can't safely
append to, and an existing local branch factory-update/<short>.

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
factory-owned list (FR-001, FR-002), but for appending applied `allow` steps
to the permission settings file (constitution V), and never writes a
project-owned path but the pin and .gitignore.

Upstream's CHANGELOG.md is read from the base and new commits with the one
parser, factory_changelog (FR-008). An entry is new when the base's changelog
has no entry with its PR number; a base without one makes every entry new.
The applied steps of new entries, oldest entry first, are made on the files
as they are at HEAD: `allow <value>` appends the value to permissions.allow
in the adapter's permission settings file, inserting text in the list's own
style and never re-serialising, and `gitignore <line>` appends the line to
.gitignore in the file's own line ending. Only missing values are added, and
each step prints `applied step #<PR>: added `<value>` to <file>` or
`applied step #<PR>: `<value>` already in <file>` after the status lines.
Applied steps never make a file `manual`.

One commit `Update factory to <short>` holds every change and the pin, then
it prints `committed <short commit> on factory-update/<short>`, then
`manual step #<PR>: <text>` for each manual step of the new entries in file
order, then `local rule <id> in factory/local/<agent>.md:
factory/agents/<agent>.md changed upstream; check it still applies` for each
rule marker in the local additions of an agent whose portable definition
upstream changed. It pushes nothing.

With --pr (User Story 3), which refuses a detached HEAD, it then pushes
factory-update/<short> to origin and opens a PR, not a draft, from it to the
branch the run started on, titled `Update factory to <short>`, and prints
`opened PR #<n>: <url>`. A conflicted update opens it too and keeps exit 1. A
failed push or forge call exits 2 and leaves the local branch.

With --check it files the update issue and changes no file: no branch, no
checkout, no working-tree write, and a dirty tree is fine. When
factory/update.off exists in the project root it prints one line and exits 0
without fetching, unless --force (FR-005). Otherwise it fetches base_branch
from origin and takes the base from --base, else from the pin as committed on
origin/<base_branch>. It fetches the upstream as above and, when it is newer,
works out the manual files and the new changelog entries against
origin/<base_branch>. When an issue titled `Update the factory from
software-factory` is open, or a closed one has the line `- New: <short>`, it
says so and files nothing. Otherwise it files the issue, with no label
(constitution IV), and prints `filed issue #<n>: <url>`. The plain run and
--pr never read the off-switch.

With --request, which a person's `/factory update` runs, it compares as
--check does, with the same refusals, base, fetch, duplicate rules and issue
body, changes no file and ignores the off-switch. It ends with the line
`UPDATE <n>`, the update issue to run, or `UPDATE none <reason>` (up to date,
or a closed issue already proposed the new commit). Only an issue with a job in
factory/jobs/, with the queue label (labels.queue) or opened by the operator
counts, open or closed; any other is ignored. A newer upstream with no such
issue: it files one and adds the label. An open one with a job or with the
label is returned as it is, and the operator's own without either is labeled.
A label that can't be added exits 2 naming the issue, and a rerun adds it.
--request with --check, --pr or --force is a usage error.

The issue and PR bodies name the upstream, `- Base: <short>` and
`- New: <short>`, say the factory builds the issue by running the updater,
hold the upstream log in a fence longer than any backtick run in it, and list
## Manual files, ## Applied steps and ## Manual steps (the PR adds
## Conflicts, and lists only the applied steps its commit added); an empty
section holds a `None:` line. Every output line and every body has the
credentials of every scheme:// URL removed. All forge calls go through
factory_forge.

    python3 -B factory_update.py [--ref REF] [--from URL] [--base SHA]
                                 [--check [--force] | --pr | --request]

Exit codes: 0 updated, up to date, filed, requested or skipped, 1 a conflict was
committed, 2 a refusal or an error (one line on stderr).
"""

import sys

sys.dont_write_bytecode = True

import argparse
import contextlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import factory_changelog
import factory_config
import factory_forge
import factory_gate
import factory_hosts
import factory_jobs

TOOL = "factory_update"
# The upstream names shared with the Gate live in factory_config (ADR 0223).
DEFAULT_UPSTREAM = factory_config.DEFAULT_UPSTREAM
DEFAULT_REF = "main"
MANIFEST = "factory/manifest.txt"
PIN = factory_config.PIN
CHANGELOG = factory_config.CHANGELOG
# --from, else upstream_url from the configuration, else the default (FR-003);
# a bad upstream_url raises factory_config.ConfigError, which main catches.
upstream_url = factory_config.upstream_url
GITIGNORE = ".gitignore"
AGENT_FILE = re.compile(r"factory/agents/([^/]+)\.md")
LOCAL_FOLDER = "factory/local"
RULE_MARKER = re.compile(r"<!-- factory-rule: (.+?) -->")
JSON_SPACE = " \t\n\r"
FACTORY_FOLDER = "factory"
# The gate-protected files that are shipped, so they may be in a manifest: the
# shipped config and the adapter's permission settings (manual when changed).
SHIPPED_CONFIG = "factory/config.json"
BRANCH_PREFIX = "factory-update/"
SHORT = factory_config.SHORT
REGULAR_MODES = factory_config.REGULAR_MODES
HEX = factory_config.HEX
SHORT_NAME = re.compile(r"~[0-9]")
DRIVE = re.compile(r"[A-Za-z]:")
REMOTE = "origin"
OFF_SWITCH = "factory/update.off"
ISSUE_TITLE = "Update the factory from software-factory"
UPDATER = "python3 -B factory/bin/factory_update.py"
# The userinfo of a scheme:// URL: everything up to the last @ before the host.
USERINFO = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s]*@")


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


def plan(root, base, new, short, host_folder, permissions, out, project="HEAD"):
    """[(status, path, action)]; action is (mode, bytes) to write, "delete" or None.

    project is the project-side commit. It reads only: nothing is written until
    every entry is decided.
    """
    new_tree, base_tree, head_tree = tree(root, new), tree(root, base), tree(root, project)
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


# ---- the changelog -----------------------------------------------------------------

def read_changelog(root, commit):
    """The changelog's entries at commit, or None when it has none."""
    code, out = git(root, "cat-file", "blob", f"{commit}:{CHANGELOG}", check=False)
    if code != 0:
        return None
    try:
        return factory_changelog.parse(out.decode("utf-8"))
    except UnicodeDecodeError:
        raise UpdateError(f"{CHANGELOG} at {commit[:SHORT]} is not UTF-8") from None


def new_changelog_entries(root, base, new, short):
    """The entries new since base; a malformed applied step in one refuses (US2.6)."""
    entries = read_changelog(root, new)
    base_entries = read_changelog(root, base)
    fresh = factory_changelog.new_entries(entries or [], base_entries)
    for entry in fresh:
        if entry.malformed:
            raise UpdateError(f"malformed applied step in #{entry.pr} at upstream {short}: "
                              f"{factory_config.quote(entry.malformed[0])}")
    return fresh


def read_settings(root, head_tree, path, project="HEAD"):
    """(mode, text, data) of the permission settings at project, checked (US2.6)."""
    entry = regular(head_tree, path)
    if entry is None:
        raise UpdateError(f"{path} at {project} is missing or not a regular file")
    try:
        text = blob(root, entry[1]).decode("utf-8")
    except UnicodeDecodeError:
        raise UpdateError(f"{path} at {project} is not UTF-8") from None

    def unique(pairs):
        keys = [key for key, _ in pairs]
        for key in keys:
            if keys.count(key) > 1:
                raise UpdateError(f"{path} at {project} has a duplicate key "
                                  f"{factory_config.quote(key)}")
        return dict(pairs)

    try:
        data = json.loads(text, object_pairs_hook=unique)
    except ValueError as e:
        raise UpdateError(f"{path} at {project} is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise UpdateError(f"{path} at {project} is not a JSON object")
    permissions = data.get("permissions", {})
    if not isinstance(permissions, dict):
        raise UpdateError(f"{path} at {project}: permissions is not an object")
    if not isinstance(permissions.get("allow", []), list):
        raise UpdateError(f"{path} at {project}: permissions.allow is not a list")
    return entry[0], text, data


def skip_space(text, i):
    while i < len(text) and text[i] in JSON_SPACE:
        i += 1
    return i


def json_items(text, i):
    """[(key, start, value start, end)] of the object or array at text[i].

    A member starts at its key; an array element has key None.
    """
    decoder = json.JSONDecoder()
    close = "}" if text[i] == "{" else "]"
    items = []
    i = skip_space(text, i + 1)
    while text[i] != close:
        key, start = None, i
        if close == "}":
            key, i = decoder.raw_decode(text, i)
            i = skip_space(text, skip_space(text, i) + 1)
        value_start = i
        i = decoder.raw_decode(text, i)[1]
        items.append((key, start, value_start, i))
        i = skip_space(text, i)
        if text[i] == ",":
            i = skip_space(text, i + 1)
    return items


def insert_items(text, open_at, items, new):
    """text with the JSON texts new after the last of items, in the container's own style.

    The separator is the one between the last two items, else a comma and the
    whitespace before the only item (", " when there is none); an empty
    container gets the new texts joined by ", ".
    """
    if not items:
        return text[:open_at + 1] + ", ".join(new) + text[open_at + 1:]
    if len(items) > 1:
        separator = text[items[-2][3]:items[-1][1]]
    else:
        space = text[open_at + 1:items[0][1]]
        separator = "," + space if space else ", "
    end = items[-1][3]
    return text[:end] + "".join(separator + item for item in new) + text[end:]


def add_allow(text, values):
    """text with values appended to permissions.allow by inserting text only (US2.4)."""
    new = [json.dumps(value, ensure_ascii=False) for value in values]
    top = skip_space(text, 0)
    members = json_items(text, top)
    permissions = [item for item in members if item[0] == "permissions"]
    if not permissions:
        member = '"permissions": {"allow": [' + ", ".join(new) + "]}"
        return insert_items(text, top, members, [member])
    open_at = permissions[0][2]
    members = json_items(text, open_at)
    allow = [item for item in members if item[0] == "allow"]
    if not allow:
        return insert_items(text, open_at, members, ['"allow": [' + ", ".join(new) + "]"])
    return insert_items(text, allow[0][2], json_items(text, allow[0][2]), new)


def read_gitignore(head_tree, root, project="HEAD"):
    """(mode, bytes) of the ignore file at project; a missing one is empty."""
    entry = regular(head_tree, GITIGNORE)
    if entry is not None:
        return entry[0], blob(root, entry[1])
    if any(path == GITIGNORE or path.startswith(GITIGNORE + "/") for path in head_tree):
        raise UpdateError(f"{GITIGNORE} at {project} is not a regular file")
    return "100644", b""


def add_ignore_lines(data, lines):
    """data with lines appended, each with the file's own line ending (US2.4)."""
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    if data and not data.endswith(b"\n"):
        data += eol
    return data + b"".join(line.encode("utf-8") + eol for line in lines)


def step_list(fresh):
    """[(PR, kind, value)]: the applied steps of the new entries, oldest entry first."""
    return [(entry.pr, kind, value) for entry in reversed(fresh)
            for kind, value in entry.applied]


def applied_steps(root, fresh, permissions, project="HEAD"):
    """(report lines, [(path, mode, bytes)], [(PR, kind, value) added]): the applied steps.

    Oldest entry first. Each value is added only when the file at the
    project-side commit, or an earlier step, lacks it.
    """
    steps = step_list(fresh)
    kinds = {kind for _, kind, _ in steps}
    head_tree = tree(root, project)
    if "allow" in kinds:
        settings_mode, settings, data = read_settings(root, head_tree, permissions, project)
        allowed = list(data.get("permissions", {}).get("allow", []))
    if "gitignore" in kinds:
        ignore_mode, ignore = read_gitignore(head_tree, root, project)
        ignored = {line.rstrip(b"\r") for line in ignore.split(b"\n")}
    report, allow_new, ignore_new, added = [], [], [], []
    for pr, kind, value in steps:
        if kind == "allow":
            path, present = permissions, value in allowed
            if not present:
                allowed.append(value)
                allow_new.append(value)
        else:
            path, present = GITIGNORE, value.encode("utf-8") in ignored
            if not present:
                ignored.add(value.encode("utf-8"))
                ignore_new.append(value)
        if not present:
            added.append((pr, kind, value))
        report.append(f"applied step #{pr}: `{value}` already in {path}" if present
                      else f"applied step #{pr}: added `{value}` to {path}")
    writes = []
    if allow_new:
        writes.append((permissions, settings_mode,
                       add_allow(settings, allow_new).encode("utf-8")))
    if ignore_new:
        writes.append((GITIGNORE, ignore_mode, add_ignore_lines(ignore, ignore_new)))
    return report, writes, added


def blob_of(entries, path):
    entry = regular(entries, path)
    return None if entry is None else entry[1]


def local_rules(root, base, new):
    """The reminder lines for local rules of agents whose definition changed (US2.3)."""
    new_tree, base_tree, head_tree = tree(root, new), tree(root, base), tree(root, "HEAD")
    lines = []
    for path in read_manifest(root, new) or ():
        match = AGENT_FILE.fullmatch(path)
        if match is None or blob_of(base_tree, path) == blob_of(new_tree, path):
            continue
        local = f"{LOCAL_FOLDER}/{match.group(1)}.md"
        sha = blob_of(head_tree, local)
        if sha is None:
            continue
        for rule in RULE_MARKER.finditer(blob(root, sha).decode("utf-8", "replace")):
            lines.append(f"local rule {rule.group(1)} in {local}: {path} changed upstream; "
                         f"check it still applies")
    return lines


# ---- the run -----------------------------------------------------------------------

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


def read_committed_pin(root, commit, name):
    """The pin as committed at commit (US3.5), never the working tree's copy."""
    code, out = git(root, "cat-file", "blob", f"{commit}:{PIN}", check=False)
    if code != 0:
        raise UpdateError(f"no upstream pin {PIN} on {name}; pass --base")
    text = out.decode("utf-8", "replace").strip()
    if not text:
        raise UpdateError(f"the upstream pin {PIN} on {name} is empty; pass --base")
    return text


def redact(text):
    """text with the userinfo (user:pass@ or token@) of every scheme:// URL removed."""
    return USERINFO.sub(r"\1", text)


class Redacted:
    """A text stream whose every write passes through redact()."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text):
        return self.stream.write(redact(text))

    def flush(self):
        self.stream.flush()


def check_values(ref, from_url, base):
    for option, value in (("--ref", ref), ("--from", from_url), ("--base", base)):
        if value is not None and value.startswith("-"):
            raise UpdateError(f"{option} value {value} starts with -")


def host_paths(config, hosts_dir):
    """(permission settings path, host folder) of the configured host adapter."""
    adapter = factory_hosts.load_adapter(config["host"], hosts_dir)
    permissions = factory_gate.permission_settings(adapter)
    return permissions, adapter.declarations["render"]["host_folder"]


def upstream_and_ref(root, from_url, ref, config):
    url = upstream_url(from_url, config)
    if url.startswith("-"):
        raise UpdateError(f"upstream_url {url} starts with -")
    ref = DEFAULT_REF if ref is None else ref
    check_ref(root, ref)
    return url, ref


def check_base(base):
    if not HEX.fullmatch(base):
        raise UpdateError(f"base {base} is not 4 to 40 hex characters")


def fetch_upstream(root, url, ref, base):
    """(new commit, base commit) after fetching ref from url."""
    code, _ = git(root, "fetch", "--no-tags", "--quiet", url, ref, check=False)
    if code != 0:
        raise UpdateError(f"cannot fetch {ref} from {url}")
    new = resolve(root, "FETCH_HEAD")
    if new is None:
        raise UpdateError(f"{ref} from {url} is not a commit")
    base_commit = resolve(root, base)
    if base_commit is None:
        raise UpdateError(f"base {base} is not a commit after fetching {ref} from {url}")
    return new, base_commit


def fetch_base_branch(root, config):
    """(ref, name) of origin/<base_branch>, fetched from origin."""
    branch = config.get("base_branch")
    if not isinstance(branch, str) or not branch or branch.startswith("-"):
        raise UpdateError(f"base_branch must be a branch name, found "
                          f"{factory_config.quote(branch)}")
    code, _ = git(root, "check-ref-format", f"refs/heads/{branch}", check=False)
    if code != 0:
        raise UpdateError(f"base_branch {branch} is not a valid branch name")
    ref = f"refs/remotes/{REMOTE}/{branch}"
    code, _ = git(root, "fetch", "--no-tags", "--quiet", REMOTE,
                  f"+refs/heads/{branch}:{ref}", check=False)
    if code != 0:
        raise UpdateError(f"cannot fetch {branch} from {REMOTE}")
    return ref, f"{REMOTE}/{branch}"


def require_pulled(root, config):
    """Refuse when HEAD is missing a commit of origin/<base_branch> (US3.7)."""
    ref, name = fetch_base_branch(root, config)
    code, _ = git(root, "merge-base", "--is-ancestor", ref, "HEAD", check=False)
    if code == 1:
        raise UpdateError(f"HEAD is missing commits of {name}; pull first")
    if code != 0:
        raise UpdateError(f"cannot compare HEAD with {name}")


def start_branch(root):
    """The branch HEAD is on; a detached HEAD refuses (US3.3)."""
    code, out = git(root, "symbolic-ref", "-q", "--short", "HEAD", check=False)
    if code != 0:
        raise UpdateError("HEAD is detached; check out the branch the PR should go to")
    return out.decode("utf-8", "replace").strip()


def fence(text):
    """A backtick fence one longer than the longest backtick run in text, 3 at least."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def section(title, items, none):
    return [f"## {title}", ""] + (items or [f"None: {none}"]) + [""]


def body(root, url, base, new, manual_files, applied, manual_steps, conflicts=None):
    """The issue body or, with conflicts, the PR body (US3.1, US3.3), credentials removed.

    applied is [(PR, kind, value)]; manual_steps is [(PR, text)].
    """
    log = git(root, "log", "--format=%h %s", f"{base}..{new}")[1].decode(
        "utf-8", "replace").rstrip("\n")
    marks = fence(log)
    lines = [
        "The factory's upstream has a newer version than the one this project is pinned to.",
        "",
        f"- Upstream: {url}",
        f"- Base: {base[:SHORT]}",
        f"- New: {new[:SHORT]}",
        "",
        f"The factory builds this issue by running the updater (`{UPDATER}`) "
        f"on the job branch.",
        "",
        marks,
    ] + ([log] if log else []) + [marks, ""]
    lines += section("Manual files", [f"- {path}" for path in manual_files],
                     "no shipped file needs a merge by hand.")
    lines += section("Applied steps",
                     [f"- #{pr}: {kind} `{value}`" for pr, kind, value in applied],
                     "no applied steps.")
    lines += section("Manual steps", [f"- #{pr}: {text}" for pr, text in manual_steps],
                     "no manual steps.")
    if conflicts is not None:
        lines += section("Conflicts", [f"- {path}" for path in conflicts], "no conflicts.")
    return redact("\n".join(lines).rstrip("\n") + "\n")


def manual_step_list(fresh):
    return [(entry.pr, text) for entry in fresh for text in entry.manual]


def update(cwd, ref, from_url, base, config, hosts_dir, out, forge=None):
    """Run the update; with forge, push the branch and open a PR (--pr).

    Return the exit code (0 or 1); raise UpdateError on refusals.
    """
    check_values(ref, from_url, base)
    root = project_root(cwd)
    if git(root, "status", "--porcelain")[1].strip():
        raise UpdateError("the working tree is not clean; commit or stash first")
    target = start_branch(root) if forge is not None else None
    require_pulled(root, config)
    permissions, host_folder = host_paths(config, hosts_dir)
    url, ref = upstream_and_ref(root, from_url, ref, config)
    base = read_pin(root) if base is None else base
    check_base(base)

    new, base_commit = fetch_upstream(root, url, ref, base)
    short = new[:SHORT]
    if base_commit == new:
        print(f"already up to date at {short}", file=out)
        return 0
    branch = BRANCH_PREFIX + short
    if resolve(root, f"refs/heads/{branch}") is not None:
        raise UpdateError(f"branch {branch} already exists")

    fresh = new_changelog_entries(root, base_commit, new, short)
    applied, applied_writes, added = applied_steps(root, fresh, permissions)
    steps = plan(root, base_commit, new, short, host_folder, permissions, out)
    rules = local_rules(root, base_commit, new)
    git(root, "checkout", "-q", "-b", branch)
    conflicts = []
    for status, path, action in steps:
        if status is None:
            print(path, file=out)
            continue
        if action == "delete":
            git(root, "rm", "-q", "--", path)
        elif action is not None:
            write_file(root, path, *action)
        if status == "conflict":
            conflicts.append(path)
        print(f"{status} {path}", file=out)
    for path, mode, data in applied_writes:
        write_file(root, path, mode, data)
    for line in applied:
        print(line, file=out)
    write_file(root, PIN, "100644", f"{new}\n".encode())
    git(root, "commit", "-q", "-m", f"Update factory to {short}")
    print(f"committed {git_text(root, 'rev-parse', '--short=7', 'HEAD')} on {branch}", file=out)
    for pr, text in manual_step_list(fresh):
        print(f"manual step #{pr}: {text}", file=out)
    for line in rules:
        print(line, file=out)
    if forge is not None:
        ref_name = f"refs/heads/{branch}"
        git(root, "push", "-q", REMOTE, f"{ref_name}:{ref_name}")
        text = body(root, url, base_commit, new,
                    [path for status, path, _ in steps if status == "manual"],
                    added, manual_step_list(fresh), conflicts)
        try:
            pr = forge.create_pr(str(root), target, branch, f"Update factory to {short}", text)
        except factory_forge.ForgeError as e:
            raise UpdateError(f"cannot open the PR for pushed branch {branch}: {e}") from None
        print(f"opened PR #{pr['number']}: {pr['url']}", file=out)
    return 1 if conflicts else 0


def compare_upstream(root, ref, from_url, base, config, hosts_dir, out):
    """What --check and --request share: (upstream short sha, draft); change no file.

    draft is None when upstream is the base, else it returns the update
    issue's body. Raise UpdateError on refusals.
    """
    permissions, host_folder = host_paths(config, hosts_dir)
    url, ref = upstream_and_ref(root, from_url, ref, config)
    project, name = fetch_base_branch(root, config)
    base = read_committed_pin(root, project, name) if base is None else base
    check_base(base)

    new, base_commit = fetch_upstream(root, url, ref, base)
    short = new[:SHORT]
    if base_commit == new:
        return short, None
    fresh = new_changelog_entries(root, base_commit, new, short)
    # The same refusals as the update: settings an allow step can't append to.
    applied_steps(root, fresh, permissions, project)
    steps = plan(root, base_commit, new, short, host_folder, permissions, out, project)

    def draft():
        return body(root, url, base_commit, new,
                    [path for status, path, _ in steps if status == "manual"],
                    step_list(fresh), manual_step_list(fresh))

    return short, draft


def matching_issues(issues, short, counts=lambda issue: True):
    """(open update issue, closed one that proposed short), each the first or None (US3.2).

    An issue that counts() rejects is passed over.
    """
    ours = [issue for issue in issues if issue["title"] == ISSUE_TITLE]
    opened = next((issue for issue in ours if issue["state"] == "open" and counts(issue)),
                  None)
    if opened:
        return opened, None
    proposed = next((issue for issue in ours
                     if issue["state"] == "closed" and f"- New: {short}" in (
                         line.rstrip("\r") for line in issue["body"].split("\n"))
                     and counts(issue)), None)
    return None, proposed


def check(cwd, ref, from_url, base, force, config, hosts_dir, forge, out):
    """File the update issue unless one exists (US3.1, US3.2); change no file.

    Return the exit code 0; raise UpdateError on refusals.
    """
    check_values(ref, from_url, base)
    root = project_root(cwd)
    if (root / OFF_SWITCH).exists() and not force:
        print(f"update check skipped: {OFF_SWITCH} exists (--force runs it)", file=out)
        return 0
    short, draft = compare_upstream(root, ref, from_url, base, config, hosts_dir, out)
    if draft is None:
        print(f"already up to date at {short}", file=out)
        return 0
    opened, closed = matching_issues(forge.issues(str(root), "all"), short)
    if opened:
        print(f"update issue #{opened['number']} is already open; nothing filed", file=out)
    elif closed:
        print(f"closed update issue #{closed['number']} already proposed {short}; "
              f"nothing filed", file=out)
    else:
        filed = forge.create_issue(str(root), ISSUE_TITLE, draft())
        print(f"filed issue #{filed['number']}: {filed['url']}", file=out)
    return 0


def add_queue_label(forge, root, number, label, what):
    try:
        forge.add_label(str(root), number, label)
    except factory_forge.ForgeError as e:
        raise UpdateError(f"{what} #{number}, but could not add the label {label}: {e}; "
                          f"run --request again or add the label by hand") from None


def request(cwd, ref, from_url, base, config, hosts_dir, forge, out):
    """File or pick the update issue to run and label it (US3.8 to US3.15); change no file.

    Anyone may open an issue with the update title (constitution IV), so only an
    issue with a job, with the queue label or opened by the operator counts.
    The last line printed is `UPDATE <n>` or `UPDATE none <reason>`. It never
    reads the off-switch: a person asked. Return the exit code 0; raise
    UpdateError on refusals.
    """
    check_values(ref, from_url, base)
    label = factory_jobs.config_label(config, "queue")
    root = project_root(cwd)
    short, draft = compare_upstream(root, ref, from_url, base, config, hosts_dir, out)
    if draft is None:
        print(f"UPDATE none already up to date at {short}", file=out)
        return 0
    jobs = {record.get("issue")
            for record in factory_jobs.job_records(root / FACTORY_FOLDER / "jobs")}
    unlabeled = set()  # the operator's own issues that still need the queue label

    def counts(issue):
        number = issue["number"]
        if number in jobs:
            return True
        found = forge.issue(str(root), number)
        if label in found["labels"]:
            return True
        if found["author"] != forge.operator(str(root)):
            return False
        unlabeled.add(number)
        return True

    opened, closed = matching_issues(forge.issues(str(root), "all"), short, counts)
    if opened:
        number = opened["number"]
        if number in unlabeled:
            add_queue_label(forge, root, number, label, "found update issue")
    elif closed:
        print(f"UPDATE none closed update issue #{closed['number']} already proposed {short}",
              file=out)
        return 0
    else:
        number = forge.create_issue(str(root), ISSUE_TITLE, draft())["number"]
        add_queue_label(forge, root, number, label, "filed issue")
    print(f"UPDATE {number}", file=out)
    return 0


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
         out=None, err=None, forge=None):
    out = Redacted(sys.stdout if out is None else out)
    err = Redacted(sys.stderr if err is None else err)
    parser = Parser(prog=TOOL, description="Merge a newer upstream factory on a branch.",
                    out=out, err=err)
    parser.add_argument("--ref", help="the upstream ref to fetch (default main)")
    parser.add_argument("--from", dest="from_url", metavar="URL", help="the upstream URL")
    parser.add_argument("--base", metavar="SHA", help="the base commit (default the pin)")
    parser.add_argument("--check", action="store_true",
                        help="file an update issue when upstream is newer; change no file")
    parser.add_argument("--force", action="store_true",
                        help="with --check, run it although the off-switch exists")
    parser.add_argument("--pr", action="store_true",
                        help="push the update branch and open a PR to the current branch")
    parser.add_argument("--request", action="store_true",
                        help="file or pick the update issue to run, label it and print "
                             "UPDATE <n>; change no file")
    try:
        args = parser.parse_args(argv)
        if args.request and (args.check or args.pr or args.force):
            parser.error("--request can't be used with --check, --pr or --force")
        if args.force and not args.check:
            parser.error("--force needs --check")
        if args.pr and args.check:
            parser.error("--pr and --check can't be used together")
    except SystemExit as e:
        return e.code
    hosts_dir = factory_config.HOSTS_DIR if hosts_dir is None else hosts_dir
    cwd = os.getcwd() if cwd is None else cwd
    if forge is None and (args.check or args.pr or args.request):
        forge = factory_forge.Forge()
    try:
        config = factory_config.load(TOOL, shipped_path, local_path,
                                     factory_config.HostRegistry(hosts_dir))
        if args.check:
            return check(cwd, args.ref, args.from_url, args.base, args.force, config,
                         hosts_dir, forge, out)
        if args.request:
            return request(cwd, args.ref, args.from_url, args.base, config, hosts_dir,
                           forge, out)
        return update(cwd, args.ref, args.from_url, args.base, config, hosts_dir, out,
                      forge if args.pr else None)
    except (UpdateError, factory_config.ConfigError, factory_hosts.HostError,
            factory_gate.GateError, factory_forge.ForgeError, factory_jobs.Refusal) as e:
        message = str(e)
        if not message.startswith(f"{TOOL}: "):
            message = f"{TOOL}: {message}"
        print(one_line(message), file=err)
        return 2
    except Exception as e:  # constitution XII: one line, never a stack trace
        print(one_line(f"{TOOL}: internal error: {type(e).__name__}: {e}"), file=err)
        return 2


if __name__ == "__main__":
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    with contextlib.suppress(Exception):
        sys.stderr.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
