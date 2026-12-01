#!/usr/bin/env bash
# ============================================================================
# ops/lib/common.sh — Shared engine for the registry-driven feature layer
#
# Design invariants (these are enforced here, not in each script):
#   1. NO eval. Registry values are always passed as argv arrays, never
#      re-parsed by the shell. The only shell strings executed are the
#      registry's own `post_install` entries, each run in an isolated
#      `bash -c` subshell so a stray `cd`/`export` cannot poison the caller.
#   2. DRY_RUN=1 is a strict zero-write invariant: no marker, no log dir, no
#      unit file, no apt/pip/flatpak/systemctl call. Read-only probes
#      (dpkg-query, apt-cache, command -v, jq) are still allowed.
#   3. Idempotent: markers gate installs; apt/pip/flatpak/unit writes all
#      detect "already present" and skip. Re-running is always safe.
#   4. Files are written atomically (tmp + mv) and only when content differs,
#      so re-running never churns mtimes on systemd units (no reload storms).
#
# Test seams (all optional, used by ops/tests/test_ops_layer.sh):
#   OPS_REGISTRY            override features.registry.json path
#   OPS_STATE_DIR           override marker dir (default ops/state)
#   OPS_LOG_DIR             override log dir (default ops/logs)
#   XDG_CONFIG_HOME         redirects the systemd user unit dir
#   OPS_SUDO                command used for privilege escalation (default sudo)
# ============================================================================
# shellcheck shell=bash
[[ -n "${_MACUBUNTU_OPS_COMMON:-}" ]] && return 0
_MACUBUNTU_OPS_COMMON=1

# --- Paths ------------------------------------------------------------------
# This file lives at <repo>/macubuntu/ops/lib/common.sh
OPS_DIR="${OPS_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
export OPS_DIR
OPS_REGISTRY="${OPS_REGISTRY:-$OPS_DIR/features.registry.json}"
export OPS_REGISTRY
OPS_MANIFEST="${OPS_MANIFEST:-$OPS_DIR/deps.manifest.json}"
export OPS_MANIFEST
OPS_STATE_DIR="${OPS_STATE_DIR:-$OPS_DIR/state}"
export OPS_STATE_DIR
OPS_LOG_DIR="${OPS_LOG_DIR:-$OPS_DIR/logs}"
export OPS_LOG_DIR
OPS_SUDO="${OPS_SUDO:-sudo}"
export OPS_SUDO

MACUBUNTU_DIR="$(cd "$OPS_DIR/.." && pwd)"
REPO_DIR="$(cd "$MACUBUNTU_DIR/.." && pwd)"
export MACUBUNTU_DIR REPO_DIR

DRY_RUN="${DRY_RUN:-0}"
export DRY_RUN

# Celina runtime locations (kept identical to features/celina/install.sh so the
# ops layer never invents a second layout).
CELINA_VENV="${CELINA_VENV:-$HOME/.local/share/celina/venv}"
CELINA_APP="${CELINA_APP:-$HOME/.local/share/celina/app}"
export CELINA_VENV CELINA_APP

# Hard safety floor: packages that must never be purged by a rollback even if a
# (buggy or user-edited) registry lists them. Fail-safe, not fail-open.
# shellcheck disable=SC2034  # consumed by rollback.sh via the sourced library
OPS_APT_NEVER_REMOVE=(
  python3 python3-pip python3-venv python3-minimal
  sudo systemd dpkg apt bash coreutils
  network-manager gnome-shell pipewire-pulse pipewire
  dbus-user-session avahi-daemon
)

# --- Presentation -----------------------------------------------------------
if [[ -t 1 ]] && [[ "${NO_COLOR:-}" == "" ]]; then
  C_RED=$'\e[31m'; C_GRN=$'\e[32m'; C_YLW=$'\e[33m'; C_BLU=$'\e[34m'; C_DIM=$'\e[2m'; C_RST=$'\e[0m'
else
  C_RED=''; C_GRN=''; C_YLW=''; C_BLU=''; C_DIM=''; C_RST=''
fi

say()  { printf '%s\n' "$*"; }
ok()   { printf '%s\n' "${C_GRN}  OK${C_RST}   $*"; }
warn() { printf '%s\n' "${C_YLW}  WARN${C_RST} $*"; }
bad()  { printf '%s\n' "${C_RED}  FAIL${C_RST} $*" >&2; }
info() { printf '%s\n' "${C_DIM}  ..    $*${C_RST}"; }
dry()  { printf '%s\n' "${C_BLU}  dry${C_RST}  $*"; }

section() {
  printf '\n%s\n' "${C_BLU}=== $* ===${C_RST}"
}

die() {
  # Honours the documented per-script exit contract: set EXIT_CODE=3 (or 2)
  # before calling die() to signal "environment refused" or "misuse".
  bad "$*"
  exit "${EXIT_CODE:-1}"
}

is_dry() { [[ "$DRY_RUN" == "1" ]]; }

# Run a command unless dry-run. Never uses a shell string.
do_or_dry() {
  if is_dry; then dry "$*"; return 0; fi
  "$@"
}

have() { command -v "$1" >/dev/null 2>&1; }

# --- Registry access --------------------------------------------------------
reg_available() { [[ -r "$OPS_REGISTRY" ]]; }

reg_all_names() {
  # Feature names only; keys beginning with "_" are metadata (schema_version...).
  jq -r 'to_entries[] | select(.key | startswith("_") | not) | .key' "$OPS_REGISTRY"
}

reg_has() {
  jq -e --arg n "$1" 'has($n) and (.key | startswith("_") | not)' "$OPS_REGISTRY" >/dev/null 2>&1 \
    && jq -e --arg n "$1" 'has($n)' "$OPS_REGISTRY" >/dev/null 2>&1
}

# reg_get <feature> <jq-suffix>   e.g. reg_get core '.apt[]?'
reg_get() {
  jq -r --arg n "$1" "if has(\$n) then .[\$n]${2} else empty end" "$OPS_REGISTRY"
}

reg_str() { reg_get "$1" "${2} // empty"; }

# Prints the resolved install order for the requested features: dependencies
# first, duplicates collapsed, core included when anything depends on it.
declare -gA _REG_COLOR=()
declare -ga _REG_OUT=()

_reg_visit() {
  local n="$1" d
  case "${_REG_COLOR[$n]:-}" in
    done) return 0 ;;
    grey) bad "dependency cycle through '$n'"; return 1 ;;
  esac
  if ! jq -e --arg n "$n" 'has($n)' "$OPS_REGISTRY" >/dev/null 2>&1; then
    bad "unknown feature '$n' (not in $OPS_REGISTRY)"
    return 1
  fi
  _REG_COLOR[$n]="grey"
  while IFS= read -r d; do
    [[ -z "$d" ]] && continue
    _reg_visit "$d" || return 1
  done < <(reg_get "$n" '.requires[]?')
  _REG_COLOR[$n]="done"
  _REG_OUT+=("$n")
}

reg_order() {
  _REG_COLOR=(); _REG_OUT=()
  local n
  for n in "$@"; do _reg_visit "$n" || return 1; done
  ((${#_REG_OUT[@]})) && printf '%s\n' "${_REG_OUT[@]}"
}

# --- Markers ----------------------------------------------------------------
marker_of() { printf '%s/%s.installed' "$OPS_STATE_DIR" "$1"; }

is_installed() { [[ -f "$(marker_of "$1")" ]]; }

marker_field() {
  # marker_field <feature> <jq-suffix>  -> empty when marker is legacy/plain text
  local m; m="$(marker_of "$1")"
  [[ -f "$m" ]] || return 0
  jq -r "if type == \"object\" then ${2} // empty else empty end" "$m" 2>/dev/null || true
}

marker_write() {
  # marker_write <feature> <json-object>
  local feature="$1" body="$2" m tmp
  is_dry && { dry "marker $feature = $body"; return 0; }
  m="$(marker_of "$feature")"
  mkdir -p "$OPS_STATE_DIR"
  tmp="${m}.tmp.$$"
  printf '%s\n' "$body" > "$tmp"
  mv -f "$tmp" "$m"
}

marker_remove() {
  local m; m="$(marker_of "$1")"
  is_dry && { dry "rm $m"; return 0; }
  rm -f "$m"
}

# --- apt / dpkg -------------------------------------------------------------
apt_installed() {
  dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -qx 'install ok installed'
}

apt_available() {
  apt-cache show "$1" >/dev/null 2>&1
}

# --- pip --------------------------------------------------------------------
celina_venv_python() { printf '%s/bin/python' "$CELINA_VENV"; }

pip_install_into_celina_venv() {
  # pip_install_into_celina_venv <requirement>...
  local -a reqs=("$@")
  ((${#reqs[@]})) || return 0
  if ! is_dry && [[ ! -x "$(celina_venv_python)" ]]; then
    bad "Celina venv missing at $CELINA_VENV — install the 'core' feature first"
    return 1
  fi
  say "  pip: ${reqs[*]}"
  if is_dry; then dry "pip install ${reqs[*]} (venv: $CELINA_VENV)"; return 0; fi
  "$CELINA_VENV/bin/pip" install --quiet --disable-pip-version-check "${reqs[@]}"
}

# --- files / systemd --------------------------------------------------------
unit_dir() { printf '%s/systemd/user' "${XDG_CONFIG_HOME:-$HOME/.config}"; }

user_bus_available() {
  [[ -n "${XDG_RUNTIME_DIR:-}" && -S "${XDG_RUNTIME_DIR}/bus" ]] && return 0
  have systemctl && systemctl --user show-environment >/dev/null 2>&1
}

# write_if_changed <src> <dst> <mode>  -> 0 written, 1 unchanged, 2 dry-run
write_if_changed() {
  local src="$1" dst="$2" mode="${3:-644}" tmp
  if is_dry; then dry "write $dst (mode $mode)"; return 2; fi
  if [[ -f "$dst" ]] && cmp -s "$src" "$dst"; then return 1; fi
  mkdir -p "$(dirname "$dst")"
  tmp="${dst}.tmp.$$"
  install -m "$mode" "$src" "$tmp" && mv -f "$tmp" "$dst"
}

# render_unit <src-template> <dst> [TOKEN=value ...]
# Substitutions: %h -> $HOME, @TOKEN@ -> value. Escape-safe (literal sed).
render_unit() {
  local src="$1" dst="$2"; shift 2
  local -a sed_args=(-e "s|%h|${HOME}|g")
  local kv k v
  for kv in "$@"; do
    k="${kv%%=*}"; v="${kv#*=}"
    sed_args+=(-e "s|@${k}@|${v}|g")
  done
  local tmp; tmp="$(mktemp "${TMPDIR:-/tmp}/ops-unit.XXXXXX")"
  sed "${sed_args[@]}" "$src" > "$tmp"
  write_if_changed "$tmp" "$dst" 644
  local rc=$?
  rm -f "$tmp"
  return $rc
}

# unit_install <name> <source-file> [TOKEN=value ...]
unit_install() {
  local name="$1" src="$2"; shift 2
  local dst; dst="$(unit_dir)/$name"
  [[ -f "$src" ]] || { bad "unit template missing: $src"; return 1; }
  local rc=0
  render_unit "$src" "$dst" "$@" || rc=$?
  case $rc in
    0) ok "unit written: $name" ;;
    1) info "unit unchanged: $name" ;;
    2) return 0 ;;
    *) bad "unit render failed: $name"; return 1 ;;
  esac
  is_dry && return 0
  have systemctl && systemctl --user daemon-reload 2>/dev/null || true
}

unit_enable_now() {
  local name="$1"
  if is_dry; then dry "systemctl --user enable --now $name"; return 0; fi
  if ! have systemctl; then warn "systemctl absent — cannot enable $name"; return 1; fi
  if ! user_bus_available; then warn "no user systemd bus — skipping 'enable --now $name' (enable it after login)"; return 1; fi
  systemctl --user enable --now "$name" 2>/dev/null && ok "enabled: $name"
}

unit_disable_remove() {
  local name="$1" dst; dst="$(unit_dir)/$name"
  if is_dry; then dry "systemctl --user disable --now $name; rm $dst"; return 0; fi
  if have systemctl && user_bus_available; then
    systemctl --user disable --now "$name" 2>/dev/null || true
  fi
  [[ -f "$dst" ]] && rm -f "$dst" && info "unit removed: $name"
  have systemctl && systemctl --user daemon-reload 2>/dev/null || true
  return 0
}

# --- generic helpers --------------------------------------------------------
as_root() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then "$@"; else "$OPS_SUDO" "$@"; fi
}

sudo_ready() {
  [[ "${EUID:-$(id -u)}" -eq 0 ]] && return 0
  have "$OPS_SUDO" && "$OPS_SUDO" -n true >/dev/null 2>&1
}

json_array_lines() {
  # Reads newline-separated items from stdin, emits one compact JSON array.
  # Safe for names with spaces; empty input -> [].
  jq -R -s -c 'split("\n") | map(select(length > 0))'
}
