#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# The whole gate in one command. CI runs it too. Prints ALL GREEN only when every step passes.
#
#   ./verify.sh            full gate (about 10 minutes)
#   FAST=1 ./verify.sh     smaller fuzz run and no package build, for a quick local pass
#
# Needs: Python 3.10+, uv, Node 20+ (the TypeScript reference), Chromium for Playwright
# (python -m playwright install chromium).
set -euo pipefail
cd "$(dirname "$0")"

PY=${PY:-.venv/bin/python}
FUZZ=${FUZZ:-5000}
[[ "${FAST:-0}" == 1 ]] && FUZZ=400
pass() { printf '  \033[32mok\033[0m  %s\n' "$1"; }
step() { printf '\n== %s\n' "$1"; }
fail() { printf '  \033[31mFAILED\033[0m  %s\n' "$1"; exit 1; }

if [[ ! -x "$PY" ]]; then
  step "environment"
  uv venv --python 3.11 .venv >/dev/null
  uv pip install --python .venv/bin/python -e ".[dev]" >/dev/null
  pass "created .venv with the dev extras"
fi

step "lint and format (ruff)"
"$PY" -m ruff check src tests examples space docs || fail "ruff check"
"$PY" -m ruff format --check src tests examples space docs >/dev/null || fail "ruff format"
pass "ruff clean"

step "types (mypy --strict)"
"$PY" -m mypy || fail "mypy"
pass "mypy strict clean"

step "conformance (spec/fixtures/1.0 at the pinned commit)"
"$PY" -m tests.conformance.harness | tail -1 | tee /tmp/oui-conformance.txt
grep -q "program cases: 59/59   interaction cases: 12/12" /tmp/oui-conformance.txt || fail "conformance"
pass "59/59 program cases, 12/12 interaction cases"

step "differential test against @openuidev/lang-core (every streamed state)"
if [[ ! -d tests/reference/node_modules ]]; then (cd tests/reference && npm ci --silent); fi
"$PY" tests/differential.py --fuzz "$FUZZ" --seed 7 --report .differential/report.json | tail -6
"$PY" - <<'EOF' || fail "differential"
import json, sys
r = json.load(open(".differential/report.json"))
print(f"  {r['states']:,} streamed states, {r['programs']:,} programs, {len(r['mismatched_programs'])} mismatched")
sys.exit(0 if not r["mismatched_programs"] else 1)
EOF
pass "0 mismatches"

step "unit, property and browser tests (pytest, hypothesis, Playwright)"
"$PY" -m pytest tests -q -p no:cacheprovider || fail "pytest"
pass "pytest green"

step "dependencies (pip-audit against the lock file)"
uv pip compile pyproject.toml --extra dev --python-version 3.11 -q -o requirements-dev.lock --no-header >/dev/null
"$PY" -m pip_audit -r requirements-dev.lock --progress-spinner off || fail "pip-audit"
pass "0 known vulnerabilities"

if [[ "${FAST:-0}" != 1 ]]; then
  step "package (wheel, sdist, twine check, clean install)"
  rm -rf dist && "$PY" -m build -q >/dev/null || fail "build"
  "$PY" -m twine check --strict dist/* || fail "twine check"
  tmp=$(mktemp -d)
  uv venv -q "$tmp/venv" --python 3.10
  uv pip install -q --python "$tmp/venv/bin/python" dist/*.whl
  "$tmp/venv/bin/python" - <<'EOF' || fail "clean install"
import openui_gradio as og
from openui_gradio.lang import Runtime
rt = Runtime(og.standard_library())
rt.update('root = Stack([TextContent("ok")])', streaming=False)
assert rt.errors() == [], rt.errors()
assert len(og.COMPONENTS) == 86
print(f"  openui-gradio {og.__version__} imports and renders from a clean Python 3.10 venv")
EOF
  rm -rf "$tmp"
  pass "dist/ ready"
fi

step "hygiene (secrets, home paths, licence headers)"
files=$(git ls-files --cached --others --exclude-standard | grep -v -E '^tests/(corpus/answers.jsonl|reference/package-lock.json)$' || true)
if grep -n -I -E '(sk-[A-Za-z0-9]{20,}|monid_(live|test)_[A-Za-z0-9_-]{16,}|hf_[A-Za-z0-9]{30,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY)' $files; then fail "a key-shaped string"; fi
if grep -n -I -E '/home/[a-z]|/Users/[A-Za-z]' $files | grep -v -E '^verify.sh:'; then fail "a home path"; fi
missing=$(for f in $(echo "$files" | grep -E '\.(py|sh|mjs)$'); do head -3 "$f" | grep -q 'SPDX-License-Identifier: MIT' || echo "$f"; done)
[[ -z "$missing" ]] || { echo "$missing"; fail "SPDX header missing"; }
pass "no keys, no home paths, SPDX headers present"

printf '\n\033[32mALL GREEN\033[0m\n'
