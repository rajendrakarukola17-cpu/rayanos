#!/usr/bin/env bash
# ============================================================================
# ops/bin/rollback.sh — Reverse a feature, or the whole ops-layer install (C.3)
#
# Only touches what a marker proves this layer created. apt removal is limited
# to packages that no *other* still-installed feature lists, and is refused for
# a hard safety floor of packages (OPS_APT_NEVER_REMOVE in ops/lib/common.sh).
#
# Usage:
#   ./ops/bin/rollback.sh <feature>
#   ./ops/bin/rollback.sh <feature> --dry-run
#   ./ops/bin/rollback.sh --all [--dry-run] [--purge-venv]
#
# Flags:
#   --dry-run     Show exactly what would be removed; change nothing.
#   --purge-venv  With --all, also delete ~/.local/share/celina/venv (default:
#                 keep it — it is expensive to rebuild and holds no user data).
#   --purge-data  DANGEROUS: with --all, delete ~/.local/share/celina (memory.db,
#                 evidence ledger, vault, skills). Requires typing DELETE twice.
#   --keep-pkgs   Never apt-remove anything (markers/units still removed).
#   --yes         Non-interactive confirmation (required when stdin is not a tty).
#
# Exit codes: 0 ok · 1 partial failure · 2 misuse
# ============================================================================
set -uo pipefail
umask 077

# shellcheck source=../lib/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib" && pwd)/common.sh"

DRY_RUN=0
PURGE_VENV=0
PURGE_DATA=0
KEEP_PKGS=0
ASSUME_YES=0
ALL=0
TARGET=""

while (($#)); do
  case "$1" in
    --all)        ALL=1; shift ;;
    --dry-run)    DRY_RUN=1; shift ;;
    --purge-venv) PURGE_VENV=1; shift ;;
    --purge-data) PURGE_DATA=1; shift ;;
    --keep-pkgs)  KEEP_PKGS=1; shift ;;
    --yes|-y)     ASSUME_YES=1; shift ;;
    -h|--help)    sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*)           die "unknown flag: $1" ;;
    *)            [[ -z "$TARGET" ]] || die "only one feature at a time (got '$TARGET' and '$1')"
                  TARGET="$1"; shift ;;
  esac
done

have jq || die "jq is required"
reg_available || die "registry not readable: $OPS_REGISTRY"
export DRY_RUN

if ((ALL == 0)) && [[ -z "$TARGET" ]]; then
  die "usage: rollback.sh <feature>|--all [--dry-run] [--purge-venv] [--keep-pkgs]"
fi

# --- what is installed ------------------------------------------------------
declare -a INSTALLED=()
while IFS= read -r f; do is_installed "$f" && INSTALLED+=("$f"); done < <(reg_all_names)

if ((${#INSTALLED[@]} == 0)); then
  ok "nothing to roll back (no markers in ${OPS_STATE_DIR#*/macubuntu/})"
  exit 0
fi

DEPENDENTS_OF() {
  # Features (currently installed) that name $1 as a requirement.
  local target="$1" f
  for f in "${INSTALLED[@]}"; do
    [[ "$f" == "$target" ]] && continue
    reg_get "$f" '.requires[]?' | grep -qx "$target" && printf '%s\n' "$f"
  done
}

# --- ask --------------------------------------------------------------------
if ! is_dry && ((ASSUME_YES == 0)); then
  say ""
  if ((ALL)); then
    warn "this will disable/remove units and markers for: ${INSTALLED[*]}"
    ((PURGE_VENV)) && warn "and DELETE the Celina venv: $CELINA_VENV"
    ((PURGE_DATA)) && warn "and DELETE user data: $HOME/.local/share/celina (memory.db, evidence ledger, vault)"
  else
    warn "this will roll back: $TARGET"
  fi
  # Refuse (non-zero) when there is no interactive answer: a pipeline or CI
  # caller must opt in explicitly with --yes, never by accident.
  if ! read -r -p "continue? [y/N] " reply; then
    say "no confirmation possible (non-interactive stdin) — pass --yes to proceed"
    exit 1
  fi
  [[ "$reply" =~ ^[Yy]$ ]] || { say "aborted by user"; exit 1; }
fi

# --- apt: what may we safely remove? ---------------------------------------
# Build "in use" from every installed feature except the one(s) being removed.
APT_IN_USE=""
build_in_use() {
  local -a removing=("$@") f p exclude
  local keep=()
  for f in "${INSTALLED[@]}"; do
    exclude=0
    for p in "${removing[@]}"; do [[ "$f" == "$p" ]] && exclude=1; done
    ((exclude)) || keep+=("$f")
  done
  {
    for f in "${keep[@]}"; do reg_get "$f" '.apt[]?'; done
    printf '%s\n' "${OPS_APT_NEVER_REMOVE[@]}"
  } | sort -u
}

is_protected() {
  local p="$1" q
  for q in "${OPS_APT_NEVER_REMOVE[@]}"; do [[ "$p" == "$q" ]] && return 0; done
  return 1
}

remove_feature() {
  local name="$1" rc=0
  local skip_dep_check="${2:-0}"

  if ! is_installed "$name"; then
    info "not installed (no marker): $name"
    return 0
  fi

  section "rollback: $name"

  # 1) dependents that are still installed block removal unless they go too.
  #    Under --all every dependent is being removed as well, so the check is
  #    deliberately skipped there (otherwise 'core' can never be rolled back).
  local deps; deps=""
  ((skip_dep_check)) || deps="$(DEPENDENTS_OF "$name" | paste -sd' ' -)"
  if [[ -n "$deps" ]]; then
    bad "'$name' is still required by installed feature(s): $deps"
    say "       roll those back first: ops/bin/rollback.sh ${deps// / ; ops/bin/rollback.sh }"
    return 1
  fi

  # 2) units this feature's marker says we created (or that it lists).
  local u
  while IFS= read -r u; do
    [[ -z "$u" ]] && continue
    unit_disable_remove "$u"
  done < <(marker_field "$name" '.units[]?')

  # 3) apt packages no other installed feature needs.
  if ((KEEP_PKGS == 0)); then
    local -a to_remove=() own=()
    mapfile -t own < <(marker_field "$name" '.apt[]?')
    ((${#own[@]})) || mapfile -t own < <(reg_get "$name" '.apt[]?')
    local p
    for p in "${own[@]}"; do
      [[ -z "$p" ]] && continue
      grep -qxF "$p" <<<"$APT_IN_USE" && { info "apt keep (in use elsewhere): $p"; continue; }
      is_protected "$p" && { info "apt keep (protected core package): $p"; continue; }
      apt_installed "$p" && to_remove+=("$p")
    done
    if ((${#to_remove[@]})); then
      say "  apt remove: ${to_remove[*]}"
      if is_dry; then
        dry "apt-get remove -y --purge ${to_remove[*]}"
      else
        if ! as_root apt-get remove -y --purge "${to_remove[@]}"; then
          # fall back to one-by-one so a single held package cannot block the rest
          for p in "${to_remove[@]}"; do
            as_root apt-get remove -y --purge "$p" || warn "could not purge $p (held or in use)"
          done
        fi
      fi
    else
      info "apt: nothing to remove"
    fi
  else
    info "apt: skipped (--keep-pkgs)"
  fi

  # 4) flatpak apps recorded in the marker.
  local fp
  while IFS= read -r fp; do
    [[ -z "$fp" ]] && continue
    if have flatpak && flatpak info --user "$fp" >/dev/null 2>&1; then
      if is_dry; then dry "flatpak uninstall --user -y $fp"; else
        flatpak uninstall --user -y "$fp" || { warn "flatpak uninstall failed: $fp"; rc=1; }
      fi
    fi
  done < <(marker_field "$name" '.flatpak[]?')

  # 5) drop the marker last: if we die here, the marker still shows work to do.
  marker_remove "$name"
  ok "rolled back: $name"
  return $rc
}

RC=0
if ((ALL)); then
  build_in_use
  # Dependents before their dependencies: install order reversed.
  local_rev=()
  for ((i = ${#INSTALLED[@]} - 1; i >= 0; i--)); do local_rev+=("${INSTALLED[$i]}"); done
  for f in "${local_rev[@]}"; do
    remove_feature "$f" 1 || RC=1
  done

  if ((PURGE_VENV)); then
    if [[ -d "$CELINA_VENV" ]]; then
      say ""
      say "  venv: $CELINA_VENV"
      if is_dry; then dry "rm -rf $CELINA_VENV"; else rm -rf "$CELINA_VENV" && ok "venv removed"; fi
    fi
  elif [[ -d "$CELINA_VENV" ]]; then
    info "kept Celina venv at $CELINA_VENV (use --purge-venv to remove; no user data lives there)"
  fi

  if ((PURGE_DATA)); then
    DATA_DIR="$HOME/.local/share/celina"
    if [[ -d "$DATA_DIR" ]]; then
      warn "PURGE DATA: $DATA_DIR contains memory.db, the evidence ledger, vault and skills"
      if is_dry || ((ASSUME_YES)); then
        is_dry && { dry "rm -rf $DATA_DIR"; } || { rm -rf "$DATA_DIR" && ok "user data removed"; }
      else
        read -r -p "type DELETE to permanently remove $DATA_DIR: " one
        read -r -p "type DELETE again to confirm: " two
        if [[ "$one" == "DELETE" && "$two" == "DELETE" ]]; then
          rm -rf "$DATA_DIR" && ok "user data removed"
        else
          warn "data purge skipped (confirmation not given)"
        fi
      fi
    fi
  fi
else
  # Single feature: exclude it (and nothing else) from the in-use set.
  build_in_use "$TARGET"
  remove_feature "$TARGET" || RC=1
fi

say ""
if ((RC == 0)); then
  ok "rollback complete$(is_dry && echo ' (dry-run: nothing was changed)')"
  say "verify: ops/bin/healthy 2>/dev/null || ops/bin/health_check.sh"
else
  bad "rollback finished with errors — fix the items above and re-run"
fi
exit $RC
