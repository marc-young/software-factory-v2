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
"$py" -B -m unittest discover -s tests -t .

echo "== no bytecode"
# Constitution XII: tools and tests leave no caches behind.
if find factory tests evals \( -name __pycache__ -o -name '*.pyc' \) -print | grep -q .; then
  echo "factory/checks.sh: bytecode found; set sys.dont_write_bytecode" >&2
  find factory tests evals \( -name __pycache__ -o -name '*.pyc' \) -print >&2
  exit 1
fi

echo "All checks passed."
