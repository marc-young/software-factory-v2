"""The host-terms check (spec 024 User Story 5.2, SC-002, ADR 0056).

No core file names a host term of the active adapter, the `host` of the
shipped configuration (factory/config.json, read with no local override).
Core files are every file under factory/bin/, factory/agents/ and tests/
(fixtures included), plus factory/dashboard.html. The adapters' folder
(factory/hosts/), the rendered files, factory/config.json,
factory/manifest.txt, docs/ and evals/ are not core.

A term matches case-insensitively, and only when no letter or digit comes
directly before or after it. This module names no term: it reads them from the
adapter.
"""

import sys

sys.dont_write_bytecode = True

import json
import re
import tempfile
import unittest
from pathlib import Path

PRODUCT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT_DIR / "factory" / "bin"))

import factory_hosts

CORE_FOLDERS = ("factory/bin", "factory/agents", "tests")
CORE_FILES = ("factory/dashboard.html",)


def core_files(product_dir):
    """Every core file under product_dir, sorted."""
    product_dir = Path(product_dir)
    files = [product_dir / name for name in CORE_FILES if (product_dir / name).is_file()]
    for folder in CORE_FOLDERS:
        files.extend(path for path in (product_dir / folder).rglob("*") if path.is_file())
    return sorted(files)


def term_hits(terms, files):
    """(path, line number, term) for every term in every file."""
    # [^\W_] is a letter or a digit: an underscore or a dash next to a term still matches.
    patterns = [(term, re.compile(rf"(?<![^\W_]){re.escape(term)}(?![^\W_])", re.IGNORECASE))
                for term in terms]
    hits = []
    for path in files:
        text = Path(path).read_bytes().decode("utf-8", errors="replace")
        for number, line in enumerate(text.split("\n"), start=1):
            for term, pattern in patterns:
                if pattern.search(line):
                    hits.append((path, number, term))
    return hits


def report(product_dir, terms):
    """One `<path>:<line>: <term>` line per hit in the core, paths relative to product_dir."""
    product_dir = Path(product_dir)
    return [f"{path.relative_to(product_dir).as_posix()}:{number}: {term}"
            for path, number, term in term_hits(terms, core_files(product_dir))]


def active_terms():
    config = json.loads((PRODUCT_DIR / "factory" / "config.json").read_text(encoding="utf-8"))
    return factory_hosts.load_adapter(config["host"]).declarations["host_terms"]


class HostTermsTest(unittest.TestCase):
    def test_sc002_core_names_no_host_term(self):
        terms = active_terms()
        self.assertTrue(terms)
        hits = report(PRODUCT_DIR, terms)
        self.assertEqual(hits, [], "host terms in core files:\n" + "\n".join(hits))


class MatchingTest(unittest.TestCase):
    """US5.2 on a temporary core-like tree, with made-up terms."""

    TERMS = ["acme", "Widget Tool"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def plant(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def test_us5_2_planted_term_names_file_line_and_term(self):
        self.plant("factory/bin/tool.py", "import os\n# runs on acme\n")
        self.assertEqual(report(self.root, self.TERMS), ["factory/bin/tool.py:2: acme"])

    def test_every_core_folder_and_the_dashboard_are_checked(self):
        for relative in ("factory/bin/a.py", "factory/agents/b.md", "tests/c.py", "tests/fixtures/x/d.json",
                         "factory/dashboard.html"):
            self.plant(relative, "x\nacme\n")
        self.assertEqual(report(self.root, self.TERMS), [
            "factory/agents/b.md:2: acme", "factory/bin/a.py:2: acme", "factory/dashboard.html:2: acme",
            "tests/c.py:2: acme", "tests/fixtures/x/d.json:2: acme"])

    def test_a_match_in_a_different_case_is_reported(self):
        self.plant("tests/a.md", "ACME.md\nthe widget tool\n")
        self.assertEqual(report(self.root, self.TERMS), ["tests/a.md:1: acme", "tests/a.md:2: Widget Tool"])

    def test_dash_underscore_and_punctuation_are_boundaries(self):
        self.plant("tests/a.py", "acme-code\nACME_CONFIG_DIR\n`acme`\nx.acme\n")
        self.assertEqual([hit.split(":")[1] for hit in report(self.root, self.TERMS)], ["1", "2", "3", "4"])

    def test_a_term_inside_a_longer_word_is_not_reported(self):
        self.plant("tests/a.py", "acmes\nxacme\nacme2\n2acme\nwidget tools\n")
        self.assertEqual(report(self.root, self.TERMS), [])

    def test_a_file_in_a_not_core_folder_is_not_reported(self):
        for relative in ("factory/hosts/acme/adapter.json", "acme/agents/a.md", "factory/config.json",
                         "factory/manifest.txt", "docs/decisions/0001-a.md", "evals/README.md"):
            self.plant(relative, "acme\n")
        self.assertEqual(report(self.root, self.TERMS), [])


if __name__ == "__main__":
    unittest.main()
