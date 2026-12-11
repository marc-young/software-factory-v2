#!/usr/bin/env bash
# The factory's own checks (the checks contract in factory/INSTALL.md).
#
# The gate runs this script from the main checkout, with a job's worktree as the
# working directory, and FACTORY_CHECKS=full; the builder's finish nudge runs it
# with FACTORY_CHECKS=fast. Both run everything: the suite is the contract.
# Keep it deterministic and non-interactive, and never let it rewrite files or
# leave caches in the worktree.
set -euo pipefail

echo "== specs are present"
test -f .specify/memory/constitution.md
test -f specs/README.md

# Stack (AGENTS.md): Python 3.10+, standard library only, unittest, no bytecode.
export PYTHONDONTWRITEBYTECODE=1

# Find a real Python 3.10+. On Windows, python3 may be the Store stub, which
# exists on PATH but can't run code; the version probe rejects it.
py=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 &&
     "$cand" -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    py=$cand; break
  fi
done
[ -n "$py" ] || { echo "factory/checks.sh: needs Python 3.10 or later as python3 or python" >&2; exit 1; }

echo "== Python compiles"
# Compile in memory only: py_compile/compileall would write bytecode.
"$py" -B -c '
import pathlib, sys
bad = 0
for top in ("factory", "tests", "evals"):
    for p in sorted(pathlib.Path(top).rglob("*.py")):
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except (SyntaxError, UnicodeDecodeError, ValueError) as e:
            print(f"{p}: {e}", file=sys.stderr)
            bad = 1
sys.exit(bad)
'

echo "== tests"
# The tests include the render-freshness check, the agent contract, the
# manifest, the host adapter conformance suite and the host-terms check.
# Fail loudly when there are no tests, so nobody mistakes "no tests ran" for
# "tests passed" (Python 3.10 and 3.11 exit 0 when discovery finds nothing).
if ! ls tests/test_*.py >/dev/null 2>&1; then
  echo "factory/checks.sh: tests/ has no test_*.py" >&2
  exit 1
fi
# Each tests/test_*.py module runs in its own process, FACTORY_TEST_WORKERS at
# a time (default: the CPU count), the slowest modules first so they don't
# finish last. Output is printed once every module is done, so it is the same
# on every run: an ok line per passing module in start order, then each failing
# module's full unittest output (its FAIL:/ERROR: headers unchanged), then the
# total, then a line naming the failing modules, last, where the Gate record's
# tail shows it. A module that exits non-zero or runs no test fails.
# FACTORY_TEST_WORKERS=1 runs the suite in one process, as before.
"$py" -B -c '
import os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# The slowest modules, started first. Update it when the seconds on the ok
# lines show a module has become one of the slowest or stopped being one.
SLOW = ("test_gate_update", "test_update_steps", "test_update_applied",
        "test_update_check", "test_update", "test_gate", "test_next",
        "test_ledger_merge")

value = os.environ.get("FACTORY_TEST_WORKERS", "")
if value == "":
    workers = os.cpu_count() or 1
elif value.isascii() and value.isdigit() and int(value) >= 1:
    workers = int(value)
else:
    print(f"factory/checks.sh: FACTORY_TEST_WORKERS must be a positive integer, not {value!r}",
          file=sys.stderr)
    sys.exit(2)

env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
if workers == 1:
    sys.exit(subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        env=env, stdin=subprocess.DEVNULL).returncode)

names = sorted(p.stem for p in Path("tests").glob("test_*.py"))
names = [n for n in SLOW if n in names] + [n for n in names if n not in SLOW]
ran = re.compile(r"^Ran (\d+) tests?\b", re.MULTILINE)

def run(name):
    start = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "tests." + name],
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    counts = ran.findall(done.stdout)
    return done.stdout, done.returncode, int(counts[-1]) if counts else 0, time.monotonic() - start

print(f"{len(names)} test modules, {workers} at a time", flush=True)
start = time.monotonic()
with ThreadPoolExecutor(max_workers=workers) as pool:
    results = list(pool.map(run, names))
total = 0
failing = []
for name, (output, code, tests, seconds) in zip(names, results):
    total += tests
    if code != 0 or tests == 0:
        failing.append((name, output))
    else:
        print(f"ok tests.{name} ({tests} tests, {seconds:.1f}s)")
for name, output in failing:
    print(f"\n==== FAILED tests.{name}\n{output.rstrip()}")
print(f"\nRan {total} tests in {time.monotonic() - start:.1f}s")
if failing:
    print("tests: failing modules: " + ", ".join("tests." + n for n, _ in failing))
    sys.exit(1)
print("OK")
'

echo "== no bytecode"
# Constitution XII: tools and tests leave no caches behind.
if find factory tests evals \( -name __pycache__ -o -name '*.pyc' \) -print | grep -q .; then
  echo "factory/checks.sh: bytecode found; set sys.dont_write_bytecode" >&2
  find factory tests evals \( -name __pycache__ -o -name '*.pyc' \) -print >&2
  exit 1
fi

echo "All checks passed."
