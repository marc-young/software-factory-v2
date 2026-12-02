#!/usr/bin/env bash
# Scaffold checks for the rebuild: copy to factory/checks.sh during install
# (REBUILD.md step 2). Its test commands follow AGENTS.md's Stack section.
#
# The gate runs this script from the main checkout, with a job's worktree as the
# working directory. Keep it fast, deterministic and non-interactive, and never
# let it rewrite files or leave caches in the worktree.
set -euo pipefail

echo "== specs are present"
test -f .specify/memory/constitution.md
test -f specs/README.md

if [ ! -d product ]; then
  echo "no product/ yet; nothing more to check"
  echo "All checks passed."
  exit 0
fi

echo "== product host files stay out of .claude/ until promotion"
if [ -e product/.claude ]; then
  echo "product/.claude exists: use product/claude/ until promotion (REBUILD.md)" >&2
  exit 1
fi

echo "== product agent and skill metadata"
# Constitution quality gate: only known metadata keys, and name == file name.
# The host ignores unknown keys silently. Pure shell + awk, so no runtime is needed.
bad=0
for f in product/claude/agents/*.md product/claude/skills/*/SKILL.md; do
  [ -e "$f" ] || continue
  case "$f" in */SKILL.md) allowed="name description"; want=$(basename "$(dirname "$f")") ;;
               *) allowed="name description tools model hooks"; want=$(basename "$f" .md) ;; esac
  keys=$(awk 'NR==1 && $0!="---"{exit 1} NR>1 && $0=="---"{exit} NR>1 && /^[A-Za-z_-]+:/{sub(/:.*/,""); print}' "$f") \
    || { echo "$f: no frontmatter" >&2; bad=1; continue; }
  for k in $keys; do
    case " $allowed " in *" $k "*) ;; *) echo "$f: unknown key '$k'" >&2; bad=1 ;; esac
  done
  name=$(awk 'NR>1 && $0=="---"{exit} /^name:/{print $2}' "$f")
  [ "$name" = "$want" ] || { echo "$f: name '$name' != '$want'" >&2; bad=1; }
done
[ "$bad" -eq 0 ]

echo "== product tests"
# The product's own tests include the render-freshness check (spec 024 US1.4,
# run with product/claude/ as the target folder) and, from wave 17, the
# host-terms check (024 US5.2), so they need no separate step here.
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

echo "== product Python compiles"
# Compile in memory only: py_compile/compileall would write bytecode.
"$py" -B -c '
import pathlib, sys
bad = 0
for p in sorted(pathlib.Path("product").rglob("*.py")):
    try:
        compile(p.read_text(encoding="utf-8"), str(p), "exec")
    except (SyntaxError, UnicodeDecodeError, ValueError) as e:
        print(f"{p}: {e}", file=sys.stderr)
        bad = 1
sys.exit(bad)
'

echo "== product tests"
# Fail loudly when there are no tests, so nobody mistakes "no tests ran" for
# "tests passed" (Python 3.10 and 3.11 exit 0 when discovery finds nothing).
if ! ls product/tests/test_*.py >/dev/null 2>&1; then
  echo "factory/checks.sh: product/ exists but product/tests/ has no test_*.py" >&2
  exit 1
fi
(cd product && "$py" -B -m unittest discover -s tests -t .)

echo "== no bytecode in product/"
# Constitution XII: tools and tests leave no caches behind.
if find product \( -name __pycache__ -o -name '*.pyc' \) -print | grep -q .; then
  echo "factory/checks.sh: bytecode found under product/; set sys.dont_write_bytecode" >&2
  find product \( -name __pycache__ -o -name '*.pyc' \) -print >&2
  exit 1
fi

echo "All checks passed."
