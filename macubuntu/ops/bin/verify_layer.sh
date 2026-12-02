#!/usr/bin/env bash
# ============================================================================
# ops/bin/verify_layer.sh — Static + behavioural gate for the ops layer
#
# Everything that must be true before a merge, without needing a real Ubuntu
# host. CI runs exactly this plus the scripts it calls.
#
#   1. every shell file parses (bash -n)
#   2. shellcheck -S warning on every file (skipped if shellcheck is absent)
#   3. every JSON file is valid and registry cross-references resolve
#   4. check_deps.py --required-only
#   5. preflight.sh (non-strict)
#   6. ops/tests/test_ops_layer.sh (behavioural, stubbed)
#   7. ops/tests/smoke_test.sh
#
# Usage: ./ops/bin/verify_layer.sh [--fast]     (--fast skips 6)
# Exit:  0 all gates passed · 1 any gate failed
# ============================================================================
set -uo pipefail

FAST=0
[[ "${1:-}" == "--fast" ]] && FAST=1

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$OPS_DIR" || exit 1

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  GRN=$'\e[32m'; RED=$'\e[31m'; YLW=$'\e[33m'; RST=$'\e[0m'
else
  GRN=''; RED=''; YLW=''; RST=''
fi
FAILS=0
SKIPS=0
gate() {
  local name="$1"; shift
  printf '%-46s' "• $name"
  if out="$("$@" 2>&1)"; then
    printf '%s\n' "${GRN}PASS${RST}"
  else
    printf '%s\n' "${RED}FAIL${RST}"
    printf '%s\n' "$out" | tail -25 | sed 's/^/    /'
    FAILS=$((FAILS + 1))
  fi
}
# Host-readiness gates (python floor, installed packages) can only be judged on
# a real deployment target. On a scratch/CI box they are reported, not fatal —
# otherwise CI on any non-Ubuntu-26.04 runner could never go green.
IS_TARGET_HOST=0
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-}:${VERSION_ID:-}" in ubuntu:26.04|ubuntu:26.10|ubuntu:27.*) IS_TARGET_HOST=1 ;; esac
fi
host_gate() {
  local name="$1"; shift
  if ((IS_TARGET_HOST)); then
    gate "$name" "$@"
  else
    printf '%-46s' "• $name"
    if out="$("$@" 2>&1)"; then
      printf '%s\n' "${GRN}PASS${RST}"
    else
      printf '%s\n' "${YLW}SKIP${RST} (not a deployment target: ${PRETTY_NAME:-unknown})"
      SKIPS=$((SKIPS + 1))
    fi
  fi
}

mapfile -t SH_FILES < <(find "$OPS_DIR" -type f -name '*.sh' | sort)
mapfile -t JSON_FILES < <(find "$OPS_DIR" -type f -name '*.json' | sort)

gate "bash -n: ${#SH_FILES[@]} shell files" bash -c 'rc=0; for f in "$@"; do bash -n "$f" || rc=1; done; exit $rc' _ "${SH_FILES[@]}"

if command -v shellcheck >/dev/null 2>&1; then
  # ShellCheck knows shell only; Python files have their own syntax gate.
  gate "shellcheck -S warning" shellcheck -S warning "${SH_FILES[@]}"
else
  printf '%-46s%s\n' "• shellcheck" "${YLW}SKIP${RST} (not installed)"
fi

gate "python: files compile" bash -c 'rc=0; for f in "$@"; do python3 -m py_compile "$f" || rc=1; done; exit $rc' _ "$OPS_DIR"/bin/*.py

gate "JSON: ${#JSON_FILES[@]} files valid" bash -c 'rc=0; for f in "$@"; do jq -e . "$f" >/dev/null || { echo "invalid: $f"; rc=1; }; done; exit $rc' _ "${JSON_FILES[@]}"

# F-27: import integrity. Static tier only — no third-party packages needed,
# so this is honest on a bare runner. It needs 3.12 to parse PEP 701 f-strings;
# where 3.12 is absent it reports SKIP rather than pretending to pass.
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
  PY312="$(command -v python3)"
else
  PY312="$(command -v python3.12 2>/dev/null || true)"
fi
if [[ -n "$PY312" ]]; then
  gate "imports: celina_pkg internal resolution (F-27)" \
    "$PY312" "$OPS_DIR/bin/check_imports.py" --static
else
  printf '%-46s%s\n' "• imports: celina_pkg internal resolution (F-27)" \
    "${YLW}SKIP${RST} (needs python >= 3.12)"
fi

gate "registry: requires[] all resolve" bash -c '
  set -e
  reg="$1"
  jq -r "keys[] | select(startswith(\"_\")|not)" "$reg" | while IFS= read -r f; do
    jq -r --arg n "$f" ".[\$n].requires[]?" "$reg" | while IFS= read -r d; do
      jq -e --arg n "$d" "has(\$n)" "$reg" >/dev/null || { echo "$f requires unknown $d"; exit 1; }
    done
  done' _ "$OPS_DIR/features.registry.json"

gate "registry: unit sources exist" bash -c '
  set -e
  jq -r ".[] | .units[]?.source // empty" "$1" | while IFS= read -r s; do
    [[ "$s" = /* ]] && p="$s" || p="$(cd "$1/../.." && pwd)/$s"
    [[ -f "$p" ]] || { echo "missing unit template: $s"; exit 1; }
  done' _ "$OPS_DIR/features.registry.json"

# Tracked secrets are NOT host-specific: a committed keyring or state DB is a
# defect on an ubuntu-24.04 runner exactly as much as on a 26.04 host. This is
# deliberately `gate`, not `host_gate` -- routing it through host_gate is what
# let 11 tracked files pass CI while the check reported FAIL on any dev box.
gate "secrets: none tracked in git" \
  "$OPS_DIR/bin/preflight.sh" --secrets-only

host_gate "python: check_deps.py --required-only" python3 "$OPS_DIR/bin/check_deps.py" --required-only
host_gate "preflight.sh" "$OPS_DIR/bin/preflight.sh"

if ((FAST == 0)); then
  gate "self-test: stubbed install/rollback/health" "$OPS_DIR/tests/test_ops_layer.sh"
fi

# Solution-level python gates (need pytest; skipped cleanly when absent).
if command -v python3 >/dev/null 2>&1 && python3 -c 'import pytest' >/dev/null 2>&1 && [[ -z "${OPS_NO_PYTEST:-}" ]]; then
  PY_EXE="$(command -v python3)"
  gate "pytest: unit↔code parity" bash -c 'cd "$1/.." && PYTHONPATH=features/celina "$2" -m pytest -q tests/test_unit_codeparity.py' _ "$OPS_DIR" "$PY_EXE"
  gate "pytest: embeddings HTTP retry" bash -c 'cd "$1/.." && PYTHONPATH=features/celina "$2" -m pytest -q tests/test_embeddings_http_retry.py' _ "$OPS_DIR" "$PY_EXE"
else
  printf '%-46s%s\n' "• pytest suites" "${YLW}SKIP${RST} (pytest not installed)"
fi
gate "version consistency" python3 "$OPS_DIR/bin/check_version_consistency.py"
gate "tool pins sync" python3 "$OPS_DIR/bin/check_tool_pins_sync.py"
gate "smoke tests" "$OPS_DIR/tests/smoke_test.sh"

echo
if ((FAILS)); then
  printf '%s\n' "${RED}verify_layer: ${FAILS} gate(s) failed${RST}"
  exit 1
fi
printf '%s\n' "${GRN}verify_layer: all gates passed${RST}${SKIPS:+ (${SKIPS} host gate(s) skipped — not a target host)}"
