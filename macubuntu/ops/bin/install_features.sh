#!/usr/bin/env bash
# ============================================================================
# ops/bin/install_features.sh — Registry-driven feature installer (Part C.2)
#
# Complements (does NOT replace) macubuntu/install.sh, which remains the
# 18-stage system orchestrator. This script installs/removes *optional
# feature* units from ops/features.registry.json and nothing else.
#
# Usage:
#   ./ops/bin/install_features.sh --core-only
#   ./ops/bin/install_features.sh --enable airdrop
#   ./ops/bin/install_features.sh --enable airplay --enable iphone-mirror
#   ./ops/bin/install_features.sh --list
#   ./ops/bin/install_features.sh --dry-run --enable airdrop
#   ./ops/bin/install_features.sh --status
#
# Exit codes:
#   0  success / nothing to do / clean dry-run
#   1  a feature failed (preflight, apt, external binary, post_install, gate)
#   2  misuse (bad flag, unknown feature)
#   3  environment refused (not Ubuntu, not root-run-as-root, preflight hard fail)
#   4  health_check failed after a real (non-dry) install
#
# Test seams: OPS_REGISTRY, OPS_STATE_DIR, OPS_LOG_DIR, XDG_CONFIG_HOME,
#             OPS_SUDO, OPS_ALLOW_ANY_OS=1 (skip OS gate), NO_COLOR
# ============================================================================
set -uo pipefail
umask 077

SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
# shellcheck source=../lib/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib" && pwd)/common.sh"

DRY_RUN="${DRY_RUN:-0}"
CORE_ONLY=0
LIST=0
STATUS=0
NO_GATE=0
SKIP_PREFLIGHT="${OPS_SKIP_PREFLIGHT:-0}"
declare -a FEATURES=()

usage() {
  sed -n '2,24p' "$SELF" | sed 's/^# \{0,1\}//'
}

while (($#)); do
  case "$1" in
    --core-only)      CORE_ONLY=1; shift ;;
    --enable)         [[ $# -ge 2 ]] || die "--enable needs a feature name"; FEATURES+=("$2"); shift 2 ;;
    --enable=*)       FEATURES+=("${1#*=}"); shift ;;
    --dry-run)        DRY_RUN=1; shift ;;
    --list)           LIST=1; shift ;;
    --status)         STATUS=1; shift ;;
    --no-preflight)   SKIP_PREFLIGHT=1; shift ;;
    --no-gate)        NO_GATE=1; shift ;;
    -h|--help)        usage; exit 0 ;;
    *)                bad "unknown argument: $1"; usage >&2; exit 2 ;;
  esac
done
export DRY_RUN

have jq || { EXIT_CODE=3 die "jq is required (apt-get install -y jq)"; }
reg_available || die "registry not readable: $OPS_REGISTRY"
jq -e . "$OPS_REGISTRY" >/dev/null 2>&1 || die "registry is not valid JSON: $OPS_REGISTRY"

# --- list / status are read-only and must work before any gate --------------
if ((LIST)); then
  printf '%-14s %-4s %s\n' FEATURE REQ DESCRIPTION
  while IFS= read -r f; do
    reqs="$(reg_get "$f" '.requires // [] | join(",")')"
    printf '%-14s %-4s %s\n' "$f" "${reqs:-(none)}" "$(reg_get "$f" '.description // ""')"
  done < <(reg_all_names)
  exit 0
fi

if ((STATUS)); then
  # Per-feature: marker, live install_check, apt drift, binaries in use elsewhere.
  printf '%-14s %-9s %-9s %s\n' FEATURE MARKER LIVE NOTE
  drift_total=0
  while IFS= read -r f; do
    if is_installed "$f"; then mk=yes; else mk=no; fi
    chk="$(reg_get "$f" '.install_check // empty')"
    if [[ -z "$chk" ]]; then
      live="?"
    elif bash -c "$chk" >/dev/null 2>&1; then
      live=yes
    else
      live=no
      [[ "$mk" == "yes" ]] && drift_total=$((drift_total + 1))
    fi
    note=""
    if [[ "$mk" == "yes" ]]; then
      v="$(marker_field "$f" '.version')"
      [[ -n "$v" ]] && note="installed $v"
      [[ "$live" == "no" ]] && note="${note:+$note; }live check failing"
    elif [[ "$live" == "no" ]]; then
      # Explain *why* an unmarked feature is not live: a failed probe and an
      # uninstalled feature look identical in the LIVE column otherwise.
      while IFS= read -r b; do
        [[ -z "$b" ]] && continue
        have "$b" || { note="needs: $b"; break; }
      done < <(reg_get "$f" '.external[]?')
      [[ -z "$note" ]] && note="not enabled (ops/bin/install_features.sh --enable $f)"
    fi
    printf '%-14s %-9s %-9s %s\n' "$f" "$mk" "$live" "$note"
  done < <(reg_all_names)
  say ""
  if ((drift_total)); then
    warn "$drift_total installed feature(s) failing their live check — run ops/bin/health_check.sh"
  else
    ok "no install/live drift detected"
  fi
  exit 0
fi

# --- validate the request first (misuse = 2, before any environment gate) ---
if ((CORE_ONLY == 0)) && ((${#FEATURES[@]})); then
  for f in "${FEATURES[@]}"; do
    jq -e --arg n "$f" 'has($n)' "$OPS_REGISTRY" >/dev/null 2>&1 || {
      bad "unknown feature: $f"
      say "       known: $(reg_all_names | paste -sd' ' -)"
      exit 2
    }
  done
fi

# --- gate -------------------------------------------------------------------
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
fi
if [[ "${OPS_ALLOW_ANY_OS:-0}" != "1" ]]; then
  case "${ID:-}:${VERSION_ID:-}" in
    ubuntu:26.04|ubuntu:26.10|ubuntu:27.*) : ;;
    *) EXIT_CODE=3 die "this layer targets Ubuntu 26.04+; found '${PRETTY_NAME:-unknown}'. Set OPS_ALLOW_ANY_OS=1 to override." ;;
  esac
fi

if [[ "${EUID:-$(id -u)}" -eq 0 && -n "${SUDO_USER:-}" && "${OPS_ALLOW_ROOT:-0}" != "1" ]]; then
  EXIT_CODE=3 die "do NOT run as root — run as your desktop user; sudo is requested per-step"
fi

if ((SKIP_PREFLIGHT == 0)); then
  if [[ -x "$OPS_DIR/bin/preflight.sh" ]]; then
    section "preflight"
    if ! "$OPS_DIR/bin/preflight.sh"; then
      bad "preflight failed — aborting (override with --no-preflight if you are certain)"
      exit 3
    fi
  fi
  if [[ -x "$OPS_DIR/bin/check_deps.py" ]] || [[ -f "$OPS_DIR/bin/check_deps.py" ]]; then
    # Informational only: missing feature binaries are expected before install.
    python3 "$OPS_DIR/bin/check_deps.py" --required-only || true
  fi
fi

# --- logging (skipped entirely in dry-run: strict zero-write) ---------------
LOG_FILE=""
if ! is_dry; then
  mkdir -p "$OPS_LOG_DIR"
  LOG_FILE="$OPS_LOG_DIR/install-$(date +%Y%m%d-%H%M%S).log"
  touch "$LOG_FILE"
  chmod 600 "$LOG_FILE"
  exec > >(tee -a "$LOG_FILE") 2>&1
  say "${C_DIM}log: $LOG_FILE${C_RST}"
fi

# --- feature install --------------------------------------------------------
CURRENT_FEATURE=""

# shellcheck disable=SC2317  # invoked indirectly by on_err trap
on_err() {
  local rc=$1 line=$2
  bad "unexpected failure (rc=$rc) at ${BASH_SOURCE[1]}:$line${CURRENT_FEATURE:+ while installing '$CURRENT_FEATURE'}"
  exit 1
}
trap 'on_err $? $LINENO' ERR

apt_install_all() {
  local -a pkgs=("$@") missing=() p
  ((${#pkgs[@]})) || return 0
  for p in "${pkgs[@]}"; do apt_installed "$p" || missing+=("$p"); done
  ((${#missing[@]})) || { info "apt: all ${#pkgs[@]} package(s) already present"; return 0; }
  say "  apt: ${missing[*]}"
  if is_dry; then dry "apt-get install -y --no-install-recommends ${missing[*]}"; return 0; fi
  if ! as_root apt-get install -y --no-install-recommends "${missing[@]}"; then
    bad "apt install failed for: ${missing[*]}"
    return 1
  fi
}

flatpak_install_all() {
  local -a apps=("$@") p
  ((${#apps[@]})) || return 0
  have flatpak || { bad "flatpak not available but registry lists flatpak apps"; return 1; }
  for p in "${apps[@]}"; do
    if flatpak info --user "$p" >/dev/null 2>&1; then
      info "flatpak: $p already installed"; continue
    fi
    if is_dry; then dry "flatpak install --user -y flathub $p"; continue; fi
    if ! flatpak install --user -y --noninteractive flathub "$p"; then
      bad "flatpak install failed: $p"; return 1
    fi
    ok "flatpak: $p"
  done
}

check_external() {
  local bin missing=()
  while IFS= read -r bin; do
    [[ -z "$bin" ]] && continue
    have "$bin" || missing+=("$bin")
  done < <(reg_get "$1" '.external[]?')
  ((${#missing[@]})) || return 0
  is_dry && { dry "would verify external binaries: ${missing[*]}"; return 0; }
  bad "feature '$1': external binary/binaries still missing after install: ${missing[*]}"
  return 1
}

install_units() {
  local f="$1" n src enabled tok val ab
  local -a args
  while IFS=$'\t' read -r n src enabled; do
    [[ -z "$n" ]] && continue
    [[ "$src" = /* ]] || src="$REPO_DIR/$src"
    args=()
    # 1) literal TOKEN=value pairs declared in the registry
    while IFS= read -r tok; do
      [[ -z "$tok" ]] && continue
      args+=("$tok")
    done < <(reg_get "$f" ".units[]? | select(.name==\"$n\") | .args[]? | select(contains(\"?\") | not)")
    # 2) '?name' tokens resolve to a detector function from macubuntu/core/detect.sh
    #    (reuses the existing backend detection instead of duplicating it).
    while IFS= read -r tok; do
      [[ -z "$tok" ]] && continue
      ab="${tok#\?}"
      val=""
      if declare -F "detect_${ab}" >/dev/null 2>&1; then
        val="$("detect_${ab}" 2>/dev/null)"
      fi
      [[ -z "$val" ]] && { warn "detector detect_${ab} unavailable — using 'pa'"; val="pa"; }
      args+=("$(printf '%s' "$tok" | sed "s/^?[a-z-]*$/$(echo "$ab" | tr '[:lower:]-' '[:upper:]_')=$val/")")
    done < <(reg_get "$f" ".units[]? | select(.name==\"$n\") | .args[]? | select(startswith(\"?\"))")
    unit_install "$n" "$src" "${args[@]}" || return 1
    if [[ "$enabled" == "true" ]]; then
      unit_enable_now "$n" || warn "unit '$n' installed but not enabled (see warning above)"
    fi
  done < <(reg_get "$f" '.units[]? | [.name, .source, (.enable|tostring)] | @tsv')
  return 0
}

enable_units() {
  local f="$1" u
  while IFS= read -r u; do
    [[ -z "$u" ]] && continue
    is_dry && { dry "systemctl --user enable --now $u"; continue; }
    if [[ ! -f "$(unit_dir)/$u" ]]; then
      bad "feature '$f': unit '$u' not installed by 'core' — run --core-only first"; return 1
    fi
    [[ "$u" == *eventd* || "$u" == *celina.service ]] && [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]] && \
      warn "no graphical session detected — user services may fail until you log in to the desktop"
    unit_enable_now "$u" || true
  done < <(reg_get "$f" '.enable_units[]?')
  return 0
}

cleanup_stale_units() {
  local f="$1" u
  while IFS= read -r u; do
    [[ -z "$u" ]] && continue
    unit_disable_remove "$u"
  done < <(marker_field "$f" '.units[]?')
}

install_feature() {
  local name="$1"
  CURRENT_FEATURE="$name"

  if is_installed "$name"; then
    local v; v="$(marker_field "$name" '.version')"
    ok "already installed: $name${v:+ (v$v)} — skipping"
    return 0
  fi

  section "feature: $name"
  say "  $(reg_get "$name" '.description // ""')"

  local -a apt_list=() flatpak_list=()
  mapfile -t apt_list   < <(reg_get "$name" '.apt[]?')
  mapfile -t flatpak_list < <(reg_get "$name" '.flatpak[]?')

  apt_install_all "${apt_list[@]}" || return 1
  flatpak_install_all "${flatpak_list[@]}" || return 1

  # pip: runs inside the Celina venv (created by 'core'), never system pip.
  local -a pip_list=()
  mapfile -t pip_list < <(reg_get "$name" '.pip[]?')
  if ((${#pip_list[@]})); then
    pip_install_into_celina_venv "${pip_list[@]}" || return 1
  fi

  if ! is_dry && [[ ${#apt_list[@]} -gt 0 ]]; then
    # Fail closed if apt silently skipped an unavailable package.
    local p missing=()
    for p in "${apt_list[@]}"; do apt_installed "$p" || missing+=("$p"); done
    if ((${#missing[@]})); then
      bad "feature '$name': apt could not supply: ${missing[*]}"
      [[ "$name" == "airplay" ]] && say "       hint: UxPlay is not packaged for every Ubuntu release; pinned source is in system/download-locks.sha256 (v1.73.7)"
      return 1
    fi
  fi

  check_external "$name" || return 1
  install_units "$name" || return 1
  enable_units "$name" || return 1

  # post_install entries run in an isolated subshell from the repo root so a
  # stray cd/export/exit inside one entry cannot poison this process.
  local cmd
  while IFS= read -r cmd; do
    [[ -z "$cmd" ]] && continue
    say "  post_install: $cmd"
    if is_dry; then
      dry "(cwd=$REPO_DIR bash -c) $cmd"
      continue
    fi
    if ! ( cd "$REPO_DIR" && bash -c "$cmd" ); then
      bad "feature '$name': post_install step failed: $cmd"
      return 1
    fi
  done < <(reg_get "$name" '.post_install[]?')

  # Optional feature-specific probe.
  local chk; chk="$(reg_get "$name" '.install_check // empty')"
  if [[ -n "$chk" ]] && ! is_dry; then
    if bash -c "$chk" >/dev/null 2>&1; then
      ok "install_check passed: $name"
    else
      warn "feature '$name' installed but its live probe failed — health_check will flag it"
    fi
  fi

  local version; version="$(jq -r '._schema_version // "1"' "$OPS_REGISTRY")"
  local unit_json apt_json flat_json
  unit_json="$(reg_get "$name" '.units[]? | .name' | json_array_lines)"
  apt_json="$(printf '%s\n' "${apt_list[@]:-}" | json_array_lines)"
  flat_json="$(printf '%s\n' "${flatpak_list[@]:-}" | json_array_lines)"
  marker_write "$name" "$(jq -n -c \
    --arg f "$name" --arg ts "$(date -Iseconds)" --arg v "$version" \
    --argjson units "$unit_json" --argjson apt "${apt_json:-[]}" --argjson flatpak "${flat_json:-[]}" \
    '{feature:$f, installed_at:$ts, version:$v, units:$units, apt:$apt, flatpak:$flatpak}')"
  ok "installed: $name"
  CURRENT_FEATURE=""
}

# --- selection --------------------------------------------------------------
declare -a REQUESTED=()
if ((CORE_ONLY)); then
  REQUESTED=("core")
elif ((${#FEATURES[@]} == 0)); then
  REQUESTED=("core")
else
  REQUESTED=("${FEATURES[@]}")
fi

for f in "${REQUESTED[@]}"; do
  jq -e --arg n "$f" 'has($n)' "$OPS_REGISTRY" >/dev/null 2>&1 || {
    bad "unknown feature: $f"
    say "       known: $(reg_all_names | paste -sd' ' -)"
    exit 2
  }
done

mapfile -t PLAN < <(reg_order "${REQUESTED[@]}") || exit 2
if ((SKIP_PREFLIGHT == 0)); then
  # drain any per-feature dependency churn before doing work
  :
fi

say ""
section "plan"
for f in "${PLAN[@]}"; do
  if is_installed "$f"; then
    say "  $f ${C_DIM}(already installed)${C_RST}"
  else
    say "  $f"
  fi
done
is_dry && say "  ${C_BLU}dry-run: no apt/pip/flatpak/systemctl/writes will happen${C_RST}"

# sudo: verify up front (once) instead of mid-install, and only when needed.
if ! is_dry; then
  need_sudo=0
  for f in "${PLAN[@]}"; do
    is_installed "$f" && continue
    (($(reg_get "$f" '.apt[]?' | wc -l) + $(reg_get "$f" '.post_install[]?' | grep -c 'sudo' || true))) && need_sudo=1
  done
  if ((need_sudo)); then
    if ! sudo_ready; then
      say ""
      say "sudo is required for apt/post_install steps; you will be prompted once."
      "$OPS_SUDO" -v || die "sudo not granted — aborting before making changes"
    fi
  fi
fi

FAILED=()
for f in "${PLAN[@]}"; do
  if ! install_feature "$f"; then
    FAILED+=("$f")
    break   # stop the chain: later features depend on this one
  fi
done
trap - ERR

say ""
if ((${#FAILED[@]})); then
  bad "install did not complete — failed: ${FAILED[*]}"
  say "       partial state is safe to re-run; or reverse it with: ops/bin/rollback.sh ${FAILED[*]}"
  exit 1
fi

ok "install complete${LOG_FILE:+ — log: $LOG_FILE}"

if ! is_dry; then
  if ((NO_GATE == 0)) && [[ -x "$OPS_DIR/bin/health_check.sh" ]]; then
    section "post-install health gate"
    if ! "$OPS_DIR/bin/health_check.sh" --quiet; then
      bad "health_check reported failures after install (see above)"
      exit 4
    fi
  fi
  say "next: ops/bin/health_check.sh   |   ops/bin/verify_layer.sh"
fi
exit 0
