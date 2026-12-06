"""Tests for the product's shipping manifest (spec 021 FR-006).

The manifest, factory/manifest.txt, lists installed paths (022 US1.2).
Every installed path is also this checkout's path (ADR 0099). The tests read only this checkout's
files: they write nothing and touch no job folder, host run record,
forge or network.
"""

import sys

sys.dont_write_bytecode = True

import json
import os
import stat
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = ROOT / "factory" / "bin"
sys.path.insert(0, str(BIN_DIR))

import factory_gate
import factory_hosts
import factory_update

MANIFEST = ROOT / factory_update.MANIFEST
FACTORY_FOLDER = factory_update.FACTORY_FOLDER
# Never listed (FR-006, 022 US1.3, 021 Assumptions), besides the project-owned
# files: a rule with a slash is one installed path, any other rule is a path
# component. Case is ignored.
NEVER_LISTED = frozenset({
    "tests",                # the product's and the adapter's tests and fixtures
    "evals",                # the eval harness
    "docs",                 # the developer docs
    ".gitignore",           # ignore entries are project-owned (022 US1.3)
    "CHANGELOG.md",         # the changelog is never shipped
    "factory/limits.json",  # the limits recorder's runtime snapshot
    "factory/resume.off",   # the restart off-switch, a local file
    "factory/update.off",   # the update-check off-switch, a local file
})


def adapter():
    """The host adapter that the shipped config names."""
    config = json.loads((ROOT / "factory" / "config.json").read_text(encoding="utf-8"))
    return factory_hosts.load_adapter(config["host"], ROOT / "factory" / "hosts")


def shipped_folders(host_folder):
    """{installed folder: checkout folder}: the same path since promotion."""
    return {host_folder: ROOT / host_folder, FACTORY_FOLDER: ROOT / "factory"}


def files_under(folder):
    """Every file under folder that git doesn't ignore, so runtime state such as
    job folders is left out; every file when the checkout isn't a git work tree."""
    try:
        done = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                               "--", "."], cwd=folder, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return [Path(d) / n for d, _, names in os.walk(folder) for n in names]
    return [folder / name for name in sorted(set(done.stdout.decode("utf-8").split("\0")))
            if name and (folder / name).is_file()]


def product_tree(folders):
    """{installed path: (mode, kind, object)} of every file in the shipped folders."""
    entries = {}
    for top, folder in folders.items():
        if folder.is_dir():
            for path in files_under(folder):
                if path.is_symlink():
                    mode = "120000"
                elif path.stat().st_mode & stat.S_IXUSR:
                    mode = "100755"
                else:
                    mode = "100644"
                entries[f"{top}/{path.relative_to(folder).as_posix()}"] = (mode, "blob", "")
    return entries


def never_listed(path, permissions):
    """The rule that keeps an installed path out of the manifest, or None."""
    folded = path.casefold()
    parts = folded.split("/")
    for rule in sorted(NEVER_LISTED):
        if (folded == rule.casefold()) if "/" in rule else (rule.casefold() in parts):
            return rule
    if factory_update.is_project_owned(path, permissions):
        return "project-owned"
    return None


def duplicates(text):
    """The entry lines that appear more than once."""
    seen, repeated = set(), []
    for line in text.split("\n"):
        entry = line.rstrip("\r")
        if not entry.strip() or entry.lstrip().startswith("#"):
            continue
        if entry in seen and entry not in repeated:
            repeated.append(entry)
        seen.add(entry)
    return repeated


def missing(entries, tree):
    """The listed paths that aren't a regular file in the product."""
    return [e for e in entries if factory_update.regular(tree, e) is None]


def unlisted(entries, tree, permissions):
    """The files in the shipped folders that are neither listed nor never-listed."""
    listed = set(entries)
    return [p for p in sorted(tree) if p not in listed and never_listed(p, permissions) is None]


def forbidden(entries, permissions):
    """'<path> (<rule>)' for every listed path that a never-listed rule matches."""
    return [f"{e} ({rule})" for e in entries
            for rule in [never_listed(e, permissions)] if rule is not None]


def unsafe(entries, host_folder, permissions, tree):
    """'<path>: <reason>' for every entry the updater would refuse (US1.6)."""
    return [f"{e}: {reason}" for e in entries
            for reason in [factory_update.unsafe_reason(e, host_folder, permissions, tree)]
            if reason is not None]


class ManifestTest(unittest.TestCase):
    """The real manifest against the real product files."""

    @classmethod
    def setUpClass(cls):
        found = adapter()
        cls.host_folder = found.declarations["render"]["host_folder"]
        cls.permissions = factory_gate.permission_settings(found)
        cls.tree = product_tree(shipped_folders(cls.host_folder))
        cls.text = MANIFEST.read_bytes().decode("utf-8")
        cls.entries = factory_update.manifest_entries(cls.text)

    def test_is_utf8_with_unique_entries(self):
        self.assertTrue(self.entries, f"{MANIFEST} lists nothing")
        self.assertEqual([], duplicates(self.text),
                         f"listed more than once: {', '.join(duplicates(self.text))}")

    def test_every_listed_path_exists(self):
        found = missing(self.entries, self.tree)
        self.assertEqual([], found, f"listed but not a file in the checkout: {', '.join(found)}")

    def test_every_shipped_file_is_listed(self):
        found = unlisted(self.entries, self.tree, self.permissions)
        self.assertEqual([], found, f"shipped but not listed in {MANIFEST.name}: "
                                    f"{', '.join(found)}")

    def test_lists_no_never_listed_file(self):
        found = forbidden(self.entries, self.permissions)
        self.assertEqual([], found, f"listed but never shipped: {', '.join(found)}")

    def test_every_entry_passes_the_updater_safety_rules(self):
        found = unsafe(self.entries, self.host_folder, self.permissions, self.tree)
        self.assertEqual([], found, f"unsafe entries: {'; '.join(found)}")


class ManifestCheckTest(unittest.TestCase):
    """The checks name the offending path, on in-memory inputs."""

    HOST = ".host"
    PERMS = ".host/perms.json"

    def tree(self, *paths, mode="100644"):
        return {p: (mode, "blob", "") for p in paths}

    def test_missing_names_a_bogus_entry(self):
        tree = self.tree("factory/bin/tool.py")
        self.assertEqual(["factory/bin/nope.py"],
                         missing(["factory/bin/tool.py", "factory/bin/nope.py"], tree))

    def test_missing_names_a_symlink_entry(self):
        tree = self.tree("factory/link.py", mode="120000")
        self.assertEqual(["factory/link.py"], missing(["factory/link.py"], tree))

    def test_unlisted_names_a_new_shipped_file(self):
        tree = self.tree("factory/bin/tool.py", "factory/bin/new_tool.py", ".host/agents/a.md")
        self.assertEqual(["factory/bin/new_tool.py"],
                         unlisted(["factory/bin/tool.py", ".host/agents/a.md"], tree, self.PERMS))

    def test_unlisted_skips_never_listed_files(self):
        tree = self.tree(
            "factory/hosts/h/tests/test_x.py", "factory/hosts/h/tests/fixtures/a/b.json",
            "factory/docs/decisions/0001-x.md", "factory/evals/case.md", "factory/.gitignore",
            "factory/CHANGELOG.md", "factory/limits.json", "factory/checks.sh",
            "factory/metrics.sh", "factory/rerun.sh", "factory/config.local.json",
            "factory/local/builder.md", "factory/UPSTREAM",
        )
        self.assertEqual([], unlisted([], tree, self.PERMS))

    def test_forbidden_names_each_never_listed_entry(self):
        entries = ["factory/bin/tool.py", "factory/checks.sh", "factory/metrics.sh",
                   "factory/hosts/h/tests/test_x.py", "factory/evals/case.md",
                   "factory/docs/x.md", "factory/.gitignore", "factory/limits.json",
                   "factory/CHANGELOG.md", "factory/config.json", self.PERMS]
        self.assertEqual([
            "factory/checks.sh (project-owned)", "factory/metrics.sh (project-owned)",
            "factory/hosts/h/tests/test_x.py (tests)", "factory/evals/case.md (evals)",
            "factory/docs/x.md (docs)", "factory/.gitignore (.gitignore)",
            "factory/limits.json (factory/limits.json)", "factory/CHANGELOG.md (CHANGELOG.md)",
        ], forbidden(entries, self.PERMS))

    def test_unsafe_names_each_refused_entry(self):
        tree = self.tree("factory/bin/tool.py", "product/factory/bin/tool.py")
        found = unsafe(["factory/bin/tool.py", "/factory/bin/tool.py",
                        "product/factory/bin/tool.py", "factory/bin/gone.py"],
                       self.HOST, self.PERMS, tree)
        self.assertEqual(["/factory/bin/tool.py", "product/factory/bin/tool.py",
                          "factory/bin/gone.py"], [f.split(": ")[0] for f in found])

    def test_duplicates_names_a_repeated_entry(self):
        self.assertEqual(["factory/a.py"],
                         duplicates("# header\n\nfactory/a.py\nfactory/b.py\nfactory/a.py\n"))


if __name__ == "__main__":
    unittest.main()
