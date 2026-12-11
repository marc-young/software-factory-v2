"""Build a test class's git fixture once and give each test its own copy.

A test's setUp calls from_template(self, self.make_repos) instead of
self.make_repos(). The first test of the class runs make_repos once, with
self.dir pointing at a class temporary folder (removed by a class cleanup);
every test, the first included, then gets a copy of that folder in its own
self.dir. The attributes make_repos set are set again on each test, with paths
inside the template moved to the test's folder. Git keeps absolute paths in a
repository's config (remote URLs), a worktree's .git file and the main
repository's worktrees/<name>/gitdir; the copy points them at the test's
folder, so no test's repositories reach another test's.

make_repos must build the same repositories for every test of the class: it
may read only what setUp sets the same way for every test.

stage_index records many index entries with two git calls instead of two per
file. no_maintenance turns off git's automatic maintenance in a fixture
repository. The helpers only save git process starts; the tests check what
they checked before.
"""

import sys

sys.dont_write_bytecode = True

import copy
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

# The files in which git writes absolute paths: a repository's config, a
# worktree's .git file and a linked worktree's gitdir file.
PATH_FILES = ("config", ".git", "gitdir")

# Git starts a maintenance process after commits, fetches and merges, and
# garbage collection in a repository that receives a push, unless these are off.
NO_MAINTENANCE = (("maintenance.auto", "false"), ("receive.autogc", "false"))


def from_template(test, build, key=()):
    """Copy the repositories build() makes into test.dir, building them once per class.

    key tells apart the builds of one class that differ (for example by build's
    arguments): each key gets its own template.
    """
    cls = type(test)
    if "_repo_templates" not in cls.__dict__:
        cls._repo_templates = {}
    template = cls._repo_templates.get(key)
    if template is None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.addClassCleanup(cls._repo_templates.pop, key, None)
        folder = Path(tmp.name).resolve()
        own = test.dir
        before = dict(vars(test))
        test.dir = folder
        try:
            build()
        finally:
            test.dir = own
        attributes = {name: value for name, value in vars(test).items()
                      if name != "dir" and (name not in before or before[name] is not value)}
        template = (folder, attributes)
        cls._repo_templates[key] = template
    folder, attributes = template
    copy_folder(folder, test.dir)
    for name, value in attributes.items():
        if isinstance(value, Path) and value.is_relative_to(folder):
            value = test.dir / value.relative_to(folder)
        setattr(test, name, copy.deepcopy(value))


def stage_index(repo, files):
    """Record {path: (bytes, mode)} in repo's index exactly as given, in two git calls.

    The blobs are written with hash-object (no filters) from a temporary folder,
    then the entries go in with update-index --index-info: the same index as
    one hash-object and one update-index --add --cacheinfo per path.
    """
    if not files:
        return
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for number, (text, _) in enumerate(files.values()):
            path = Path(tmp) / str(number)
            path.write_bytes(text)
            paths.append(str(path))
        shas = run_git(repo, ["hash-object", "-w", "--no-filters", "--stdin-paths"],
                       "".join(f"{path}\n" for path in paths).encode()).decode().split()
    info = b"".join(f"{mode} {sha}\t".encode() + name.encode() + b"\0"
                    for (name, (_, mode)), sha in zip(files.items(), shas))
    run_git(repo, ["update-index", "--add", "-z", "--index-info"], info)


def no_maintenance(repo):
    """Turn off git's automatic maintenance and garbage collection in repo."""
    for key, value in NO_MAINTENANCE:
        run_git(repo, ["config", key, value], None)


def run_git(repo, args, data):
    done = subprocess.run(["git", "-C", str(repo)] + args, input=data, capture_output=True)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr.decode()}")
    return done.stdout


def copy_folder(source, target):
    """Copy the folder source into target, pointing git's absolute paths at target."""
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("*.sample"))
    forms = [(str(source), str(target)), (source.as_posix(), target.as_posix()),
             (str(source).replace("\\", "\\\\"), str(target).replace("\\", "\\\\"))]
    for dirpath, _, filenames in os.walk(target):
        for name in filenames:
            if name not in PATH_FILES:
                continue
            path = Path(dirpath) / name
            data = path.read_bytes()
            text = data
            for old, new in forms:
                text = text.replace(old.encode(), new.encode())
            if text != data:
                # Rewrite in place: Windows refuses to replace a hidden file,
                # and git hides a worktree's .git file.
                with open(path, "r+b") as file:
                    file.write(text)
                    file.truncate()
