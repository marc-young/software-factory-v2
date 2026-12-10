"""Entry points print LF-only UTF-8 output (issue #128).

Every entry point, a `.py` file directly in factory/bin/, evals/bin/ or an
adapter's folder under factory/hosts/ with a main block, reconfigures standard
output and standard error to UTF-8 with newline="\\n" before it calls main. The
static check reads the source, so it fails on every OS when that setup is
removed. The byte check runs only invocations that write nothing and touch no
job folder, host record or forge, and finds no carriage return in their output.
"""

import sys

sys.dont_write_bytecode = True

import ast
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_BLOCK = 'if __name__ == "__main__":'
STREAMS = ("stdout", "stderr")

ARGPARSE_ENTRY_POINTS = (
    "factory/bin/factory_contract.py",
    "factory/bin/factory_gate.py",
    "factory/bin/factory_health.py",
    "factory/bin/factory_install.py",
    "factory/bin/factory_ledger.py",
    "factory/bin/factory_nudge.py",
    "factory/bin/factory_render.py",
    "factory/bin/factory_route.py",
    "factory/bin/factory_update.py",
    "evals/bin/eval_grade.py",
    "evals/bin/eval_prepare.py",
)

# (arguments, the stream that must not be empty). An unknown option is a usage
# error: one stderr line and a non-zero exit (eval_grade exits 1, the others 2).
# `eval_prepare.py --list` is left out: this repository has no eval cases in
# evals/reviewers/, so it prints nothing and its stdout can't be non-empty.
INVOCATIONS = (
    [([path, "--help"], "stdout") for path in ARGPARSE_ENTRY_POINTS]
    + [([path, "--no-such-option"], "stderr") for path in ARGPARSE_ENTRY_POINTS]
    + [(["factory/bin/factory_resume.py", "extra"], "stderr")]
)


def entry_points(root=ROOT):
    """Every entry point under root, as sorted paths relative to root."""
    root = Path(root)
    folders = [root / "factory" / "bin", root / "evals" / "bin"]
    folders.extend(sorted(path for path in (root / "factory" / "hosts").iterdir() if path.is_dir()))
    found = []
    for folder in folders:
        for path in sorted(folder.glob("*.py")):
            if MAIN_BLOCK in path.read_text(encoding="utf-8"):
                found.append(path.relative_to(root).as_posix())
    return sorted(found)


def main_block(tree):
    """The module's `if __name__ == "__main__":` statement, or None."""
    for node in tree.body:
        test = node.test if isinstance(node, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == "__name__" and len(test.comparators) == 1
                and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == "__main__"):
            return node
    return None


def calls_main(statement):
    return any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
               and node.func.id == "main" for node in ast.walk(statement))


def reconfigured_stream(node):
    """The stream name when node is sys.<stream>.reconfigure(encoding="utf-8", newline="\\n")."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "reconfigure"):
        return None
    target = node.func.value
    if not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
            and target.value.id == "sys" and target.attr in STREAMS):
        return None
    keywords = {keyword.arg: keyword.value for keyword in node.keywords}
    for name, value in (("encoding", "utf-8"), ("newline", "\n")):
        constant = keywords.get(name)
        if not (isinstance(constant, ast.Constant) and constant.value == value):
            return None
    return target.attr


def streams_set_before_main(source):
    """The streams the main block reconfigures before its first call of main."""
    block = main_block(ast.parse(source))
    if block is None:
        return set()
    streams = set()
    for statement in block.body:
        if calls_main(statement):
            break
        for node in ast.walk(statement):
            stream = reconfigured_stream(node)
            if stream:
                streams.add(stream)
    return streams


class EntryPointNewlinesTest(unittest.TestCase):
    def test_discovery_finds_the_entry_points(self):
        found = entry_points()
        for path in ("factory/bin/factory_ledger.py", "factory/bin/factory_limits.py",
                     "evals/bin/eval_prepare.py"):
            self.assertIn(path, found)
        self.assertTrue(any(path.startswith("factory/hosts/") for path in found))
        self.assertFalse(any("/tests/" in path for path in found))

    def test_every_entry_point_reconfigures_both_streams_before_main(self):
        for path in entry_points():
            with self.subTest(path=path):
                source = (ROOT / path).read_text(encoding="utf-8")
                streams = streams_set_before_main(source)
                for stream in STREAMS:
                    self.assertIn(stream, streams,
                                  f"{path}: sys.{stream} is not reconfigured to UTF-8 with "
                                  f"newline=\"\\n\" before main")

    def test_the_static_check_notices_a_missing_stream(self):
        source = ('if __name__ == "__main__":\n'
                  '    sys.stdout.reconfigure(encoding="utf-8", newline="\\n")\n'
                  '    sys.exit(main())\n'
                  '    sys.stderr.reconfigure(encoding="utf-8", newline="\\n")\n')
        self.assertEqual(streams_set_before_main(source), {"stdout"})

    def test_output_has_no_carriage_return(self):
        for args, stream in INVOCATIONS:
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, "-B", *args], cwd=ROOT,
                                        capture_output=True, timeout=60)
                self.assertNotIn(b"\r", result.stdout)
                self.assertNotIn(b"\r", result.stderr)
                self.assertNotEqual(getattr(result, stream), b"")
                if stream == "stderr":
                    self.assertNotEqual(result.returncode, 0)
                else:
                    self.assertEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
