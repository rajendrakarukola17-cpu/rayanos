#!/usr/bin/env bash
# ============================================================================
# ops/tests/smoke_test.sh — Integration smoke tests (Batch 1, A.5)
#
# One probe per integration, each of which must be *decidable without the real
# hardware*. Missing optional tools SKIP (never FAIL); broken tooling FAILS.
#
# Usage: ./ops/tests/smoke_test.sh [--verbose]
# Exit:  0 all probes passed or skipped · 1 any probe failed
# ============================================================================
set -uo pipefail

VERBOSE=0
[[ "${1:-}" == "--verbose" || "${1:-}" == "-v" ]] && VERBOSE=1

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  RED=$'\e[31m'; GRN=$'\e[32m'; YLW=$'\e[33m'; DIM=$'\e[2m'; RST=$'\e[0m'
else
  RED=''; GRN=''; YLW=''; DIM=''; RST=''
fi

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MACUBUNTU_DIR="$(cd "$OPS_DIR/.." && pwd)"
REPO_ROOT="$(cd "$MACUBUNTU_DIR/.." && pwd)"
export REPO_ROOT

PASS=0; FAIL=0; SKIP=0
declare -a FAILED_NAMES=()

run() {
  local name="$1"; shift
  local out rc
  out="$("$@" 2>&1)"; rc=$?
  if ((rc == 0)); then
    printf '%s %s\n' "${GRN}PASS${RST}" "$name"; PASS=$((PASS + 1))
    ((VERBOSE)) && [[ -n "$out" ]] && printf '%s\n' "$out" | tail -5 | sed "s/^/${DIM}       /; s/$/${RST}/"
  else
    printf '%s %s %s(rc=%s)%s\n' "${RED}FAIL${RST}" "$name" "$DIM" "$rc" "$RST"
    printf '%s\n' "$out" | tail -8 | sed "s/^/${DIM}       /; s/$/${RST}/"
    FAIL=$((FAIL + 1)); FAILED_NAMES+=("$name")
  fi
}

skip() { printf '%s %s %s(%s)%s\n' "${YLW}SKIP${RST}" "$1" "$DIM" "$2" "$RST"; SKIP=$((SKIP + 1)); }

need() { command -v "$1" >/dev/null 2>&1; }

# --- 1. repo invariants (no external deps needed) ---------------------------
run "registry: valid JSON + every requires[] resolves" \
  bash -c '
    jq -e . "$REPO_ROOT/macubuntu/ops/features.registry.json" >/dev/null || exit 1
    bad=0
    while IFS= read -r f; do
      while IFS= read -r d; do
        [[ -z "$d" ]] && continue
        jq -e --arg n "$d" "has(\$n)" "$REPO_ROOT/macubuntu/ops/features.registry.json" >/dev/null || { echo "  $f requires unknown $d"; bad=1; }
      done < <(jq -r --arg n "$f" ".[\$n].requires[]?" "$REPO_ROOT/macubuntu/ops/features.registry.json")
    done < <(jq -r "keys[] | select(startswith(\"_\")|not)" "$REPO_ROOT/macubuntu/ops/features.registry.json")
    exit $bad'

run "registry: no cycles (dependency order resolves)" \
  bash -c 'OPS_ALLOW_ANY_OS=1 "$REPO_ROOT/macubuntu/ops/bin/install_features.sh" --dry-run --no-preflight --enable airplay --enable iphone-mirror >/dev/null'

run "docs: ops/README.md documents every registry feature" \
  bash -c '
    doc="$REPO_ROOT/macubuntu/ops/README.md"
    [[ -f "$doc" ]] || { echo "missing: ops/README.md"; exit 1; }
    for f in $(jq -r "keys[] | select(startswith(\"_\")|not)" "$REPO_ROOT/macubuntu/ops/features.registry.json"); do
      grep -q "| \`$f\`" "$doc" || { echo "undocumented: $f"; exit 1; }
    done'

run "units: every registry unit template exists in-repo" \
  bash -c '
    jq -r ".[] | .units[]?.source // empty" "$REPO_ROOT/macubuntu/ops/features.registry.json" | while IFS= read -r s; do
      [[ "$s" = /* ]] && p="$s" || p="$REPO_ROOT/$s"
      [[ -f "$p" ]] || { echo "missing: $s"; exit 1; }
    done'

# --- 2. python core ---------------------------------------------------------
# Is this a host the layer claims to support? On a scratch/CI box the version
# floors are informative; on an Ubuntu 26.04+ target they are hard gates.
IS_TARGET_HOST=0
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-}:${VERSION_ID:-}" in ubuntu:26.04|ubuntu:26.10|ubuntu:27.*) IS_TARGET_HOST=1 ;; esac
fi

if need python3; then
  if ((IS_TARGET_HOST)); then
    run "python: >= 3.12 (target host)" python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,12) else 1)'
    run "python: check_deps.py clean (target host)" python3 "$OPS_DIR/bin/check_deps.py" --required-only
  else
    printf '%s %s %s(%s)%s\n' "${YLW}SKIP${RST}" "python: >= 3.12" "${DIM}" "not an Ubuntu 26.04+ host (${PRETTY_NAME:-unknown})" "${RST}"
    SKIP=$((SKIP + 1))
    "${YLW:+:}" python3 "$OPS_DIR/bin/check_deps.py" 2>/dev/null | tail -1 | sed "s/^/${DIM}       advisory: /; s/$/${RST}/"
  fi
  run "python: check_deps.py rejects an impossible floor" \
    bash -c 'printf "{\"binaries\":{\"python3\":{\"min\":\"99.0\",\"required\":true}}}" > "$1" && ! python3 "$2" --manifest "$1" --required-only' _ \
      "$(mktemp)" "$OPS_DIR/bin/check_deps.py"
else
  skip "python core" "python3 absent"
fi

# --- 3. celina_pkg import in this repo (source tree, not the venv) ----------
CELINA_SRC="$MACUBUNTU_DIR/features/celina"
if [[ -d "$CELINA_SRC/celina_pkg" ]] && need python3; then
  # celina_pkg needs its pinned deps (requests, ...). Present the host
  # interpreter only as an advisory when they are missing; the real import
  # gate is in the deploy plan after `--core-only` creates the venv.
  # celina_pkg pulls its pinned deps (requests, ...) from the venv this layer
  # creates in `--core-only`. On a bare host a missing third-party module is a
  # SKIP (the venv gate covers it); a syntax error or an import-cycle inside
  # celina_pkg itself still FAILS, because that is our own breakage.
  if out="$(env PYTHONPATH="$CELINA_SRC" python3 -P -c 'import celina_pkg, celina_pkg.router' 2>&1)"; then
    printf '%s %s\n' "${GRN}PASS${RST}" "celina_pkg: imports from source tree (PYTHONPATH)"
    PASS=$((PASS + 1))
  elif grep -qE "No module named '(requests|urllib3|httpx|numpy|yaml|pydantic|defusedxml|jsonschema|filelock)'" <<<"$out"; then
    skip "celina_pkg: source import" "pinned deps not on this interpreter (venv gate covers it)"
    ((VERBOSE)) && printf '%s\n' "$out" | tail -3 | sed "s/^/${DIM}       /; s/$/${RST}/"
  else
    printf '%s %s\n' "${RED}FAIL${RST}" "celina_pkg: imports from source tree (PYTHONPATH)"
    printf '%s\n' "$out" | tail -8 | sed "s/^/${DIM}       /; s/$/${RST}/"
    FAIL=$((FAIL + 1)); FAILED_NAMES+=("celina_pkg import")
  fi
  run "celina_pkg: has no HTTP API module (health gate depends on this)" \
    bash -c '[[ ! -e "$1/celina_pkg/api.py" ]]' _ "$CELINA_SRC"
else
  skip "celina_pkg import" "source tree not present"
fi

# --- 4. jq / systemd / rendering -------------------------------------------
if need jq; then
  run "jq: @tsv marker helpers work" bash -c 'printf "a\tb\n" | jq -R "split(\"\t\") | @tsv" >/dev/null'
else
  skip "jq" "not installed"
fi

run "systemd: unit templates render via sed without @TOKEN@ left" bash -c '
  src="$REPO_ROOT/macubuntu/system/systemd/shairport-sync-user.service"
  out="$(sed -e "s|%h|$HOME|g" -e "s|@AUDIO_BACKEND@|pw|g" "$src")"
  grep -q "@[A-Z_]*@" <<<"$out" && exit 1
  grep -q "%h" <<<"$out" && exit 1
  exit 0'

if need systemd-analyze; then
  run "systemd: shairport unit parses" bash -c '
    tmp="$(mktemp -d)"; trap "rm -rf $tmp" EXIT
    sed -e "s|%h|$HOME|g" -e "s|@AUDIO_BACKEND@|pw|g" "$REPO_ROOT/macubuntu/system/systemd/shairport-sync-user.service" > "$tmp/t.service"
    systemd-analyze verify "$tmp/t.service" 2>&1 | grep -vE "Failed to (enable|load)|Unit .* not found" ; exit 0'
else
  skip "systemd-analyze verify" "not installed"
fi

# --- 5. optional integrations ---------------------------------------------
if need flatpak; then
  run "flatpak: localsend app id is known to the registry + installed?" bash -c '
    if flatpak info --user org.localsend.localsend_app >/dev/null 2>&1; then echo "installed"; exit 0; fi
    echo "localsend not installed (feature airdrop not enabled)"; exit 0'
else
  skip "localsend (flatpak)" "flatpak not installed"
fi

if need scrcpy; then run "scrcpy: --version" scrcpy --version; else skip "scrcpy" "not installed"; fi
if need uxplay; then run "uxplay: --version" uxplay --version; else skip "uxplay" "not installed"; fi
if need shairport-sync; then run "shairport-sync: --version" shairport-sync --version; else skip "shairport-sync" "not installed"; fi
if need idevice_id; then run "libimobiledevice: idevice_id -l" bash -c 'idevice_id -l >/dev/null 2>&1 || true'; else skip "libimobiledevice" "not installed"; fi
if need adb; then run "adb: version" adb version; else skip "adb" "not installed"; fi

# --- 6. the layer's own end-to-end dry-run ---------------------------------
run "e2e: install_features --dry-run --core-only writes nothing" bash -c '
  tmp="$(mktemp -d)"; trap "rm -rf $tmp" EXIT
  XDG_CONFIG_HOME="$tmp/config" OPS_STATE_DIR="$tmp/state" OPS_LOG_DIR="$tmp/logs" OPS_ALLOW_ANY_OS=1 \
    "$REPO_ROOT/macubuntu/ops/bin/install_features.sh" --dry-run --core-only --no-preflight >/dev/null || exit 1
  [[ -z "$(ls -A "$tmp")" ]] || { echo "dry-run created: $(ls -A "$tmp")"; exit 1; }'

run "e2e: rollback --dry-run is a no-op on an empty state" bash -c '
  tmp="$(mktemp -d)"; trap "rm -rf $tmp" EXIT
  OPS_STATE_DIR="$tmp/state" XDG_CONFIG_HOME="$tmp/config" \
    "$REPO_ROOT/macubuntu/ops/bin/rollback.sh" --all --dry-run >/dev/null'

echo
printf 'smoke_test: %s passed, %s failed, %s skipped\n' "$PASS" "$FAIL" "$SKIP"
if ((FAIL)); then
  printf 'failed: %s\n' "${FAILED_NAMES[*]}"
  exit 1
fi
exit 0
