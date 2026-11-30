#!/usr/bin/env bash
# Local check: must pass before every push. Mirrors CI.
# Usage: ./scripts/check.sh            (full check)
#        ./scripts/check.sh --api-only | --web-only
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-all}"

if [ -x "$ROOT/apps/api/.venv/bin/python" ]; then
  PY="$ROOT/apps/api/.venv/bin/python"
elif [ -x "$ROOT/apps/api/.venv/Scripts/python.exe" ]; then
  PY="$ROOT/apps/api/.venv/Scripts/python.exe"
else
  PY="${PYTHON:-python3}"
fi

step() { printf '\n==> %s\n' "$*"; }

step "Name check"
"$PY" "$ROOT/scripts/ci/check_names.py"

if [ "$MODE" != "--web-only" ]; then
  cd "$ROOT/apps/api"
  # One command per line: set -e ignores a failure that isn't last in an && list.
  step "ruff check";  "$PY" -m ruff check --output-format concise . ../../scripts
  step "ruff format"; "$PY" -m ruff format --check . ../../scripts
  step "mypy";      "$PY" -m mypy adjudicator
  step "catalogs";  "$PY" -m adjudicator.cli catalog validate
  step "pytest";    "$PY" -m pytest -q
  step "bandit";    "$PY" -m bandit -q -c pyproject.toml -r adjudicator
  step "pip-audit"; "$PY" -m pip_audit -r requirements.txt
fi

if [ "$MODE" != "--web-only" ]; then
  # The collector's Pester tests (Pester 5.7.1 is downloaded once into .tools, hash-checked).
  if command -v pwsh >/dev/null 2>&1; then PS_SHELL=pwsh
  elif command -v powershell.exe >/dev/null 2>&1; then PS_SHELL=powershell.exe
  else PS_SHELL=""; fi
  step "collector (Pester)"
  if [ -n "$PS_SHELL" ]; then
    PS_TESTS="$ROOT/collectors/tests/Run-Tests.ps1"
    if command -v cygpath >/dev/null 2>&1; then PS_TESTS="$(cygpath -w "$PS_TESTS")"; fi
    "$PS_SHELL" -NoProfile -ExecutionPolicy Bypass -File "$PS_TESTS" -Install
  else
    echo "SKIPPED: no PowerShell (pwsh) on this machine; CI runs these tests."
  fi
fi

if [ "$MODE" != "--api-only" ]; then
  cd "$ROOT/apps/web"
  step "eslint";    npm run -s lint
  step "web tests"; npm test
  step "next build"; npm run -s build
  step "npm audit"; npm audit --omit=dev
fi

printf '\nAll checks passed.\n'
