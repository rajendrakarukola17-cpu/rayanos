#!/usr/bin/env bash
# ============================================================================
# ops/bin/preflight.sh — Dependency & environment validator (Batch 1, A.1)
#
# Read-only. Answers "can this machine run the ops layer / the deploy plan?"
# before any install step touches it. Never installs, never edits.
#
# Usage:
#   ./ops/bin/preflight.sh            # warn on optional gaps, fail on blockers
#   ./ops/bin/preflight.sh --strict   # warnings become failures (deploy gate A)
#   ./ops/bin/preflight.sh --brief    # one line per failure/warning group
#   ./ops/bin/preflight.sh --secrets-only
#                                     # ONLY the tracked-secret check, and it is
#                                     # not host-gated: a leaked keyring is a
#                                     # defect on any machine, unlike the OS
#                                     # floor. Used by verify_layer.sh so CI
#                                     # cannot SKIP past it on a 24.04 runner.
#
# Exit: 0 ok · 1 blockers found · 2 strict-mode warnings only
#
# Adapted from the original spec:
#   * python floor raised to 3.12 (pyproject requires-python >=3.12; Celina
#     uses tomllib, stdlib only from 3.11, and is tested on 3.12)
#   * "no secrets tracked" checks the *actual* leaked paths in this repo
#     (.gnupg/, .config/, .celina/ state DBs) rather than a generic list
#   * gsconnect/localsend never appear as required binaries — they are a GNOME
#     extension and a Flatpak app respectively, neither exposes a CLI
# ============================================================================
set -uo pipefail

STRICT=0
BRIEF=0
SECRETS_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --strict) STRICT=1 ;;
    --brief)  BRIEF=1 ;;
    --secrets-only) SECRETS_ONLY=1; BRIEF=1 ;;
    -h|--help) sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  RED=$'\e[31m'; GRN=$'\e[32m'; YLW=$'\e[33m'; DIM=$'\e[2m'; RST=$'\e[0m'
else
  RED=''; GRN=''; YLW=''; DIM=''; RST=''
fi

FAIL=0; WARN=0
ok()   { ((BRIEF)) || printf '%s\n' "${GRN}✔${RST} $*"; }
warn() { printf '%s\n' "${YLW}⚠${RST} $*"; WARN=$((WARN + 1)); }
fail() { printf '%s\n' "${RED}✘${RST} $*"; FAIL=$((FAIL + 1)); }
note() { ((BRIEF)) || printf '%s\n' "${DIM}  $*${RST}"; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

# Sections 1-6 are host-specific: they ask "can THIS machine run the deploy
# plan". They are skipped under --secrets-only, whose whole purpose is to be
# meaningful on a runner that is not and will never be a deployment target.
if ((SECRETS_ONLY == 0)); then
# --- 1. OS ------------------------------------------------------------------
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-}:${VERSION_ID:-}" in
    ubuntu:26.04|ubuntu:26.10|ubuntu:27.*)
      ok "OS: ${PRETTY_NAME:-Ubuntu ${VERSION_ID}}" ;;
    ubuntu:*)
      warn "Ubuntu ${VERSION_ID:-?} found; this layer is validated on 26.04+"
      ((STRICT)) && fail "strict: OS below the 26.04 baseline" ;;
    *)
      fail "expected Ubuntu 26.04+, found ${PRETTY_NAME:-${ID:-unknown}}"
      note "the ops layer installs Ubuntu packages and user systemd units; other distros are unsupported by design" ;;
  esac
else
  fail "cannot read /etc/os-release"
fi

# --- 2. required host tooling ----------------------------------------------
REQUIRED_BINS=(python3 git curl jq)
for b in "${REQUIRED_BINS[@]}"; do
  if command -v "$b" >/dev/null 2>&1; then ok "found: $b ($("$b" --version 2>&1 | head -1 | cut -c1-48))"
  else fail "missing required: $b"
  fi
done

# --- 3. python version ------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
  PYV="$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
  if python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)'; then
    ok "python3 $PYV (>= 3.12)"
  elif python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    warn "python3 $PYV — Celina declares requires-python >=3.12; 3.11 may import-fail on tomllib-dependent paths"
    ((STRICT)) && fail "strict: python3 $PYV < 3.12"
  else
    fail "python3 >= 3.12 required (found $PYV)"
  fi
fi

# --- 4. install-time tooling (only blocking when we would need it) ----------
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  command -v sudo >/dev/null 2>&1 && ok "sudo present" || fail "sudo missing — apt steps cannot run"
  if command -v sudo >/dev/null 2>&1; then
    if sudo -n true >/dev/null 2>&1; then ok "sudo is usable without a prompt (NOPASSWD or cached)"
    else warn "sudo will prompt for a password — expected on a desktop, blocking in automation"
    fi
  fi
fi
command -v apt-get >/dev/null 2>&1 && ok "apt-get present" || fail "apt-get missing"
if command -v systemctl >/dev/null 2>&1; then
  if [[ -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]] || systemctl --user show-environment >/dev/null 2>&1; then
    ok "user systemd bus reachable"
  else
    warn "no --user systemd bus in this shell (SSH/tty without a session) — unit enables will be deferred"
  fi
fi

# --- 5. optional feature binaries (informational) ---------------------------
OPTIONAL_BINS=(flatpak uxplay shairport-sync scrcpy adb ifuse idevice_id modprobe)
missing_opt=()
for b in "${OPTIONAL_BINS[@]}"; do
  command -v "$b" >/dev/null 2>&1 || missing_opt+=("$b")
done
if ((${#missing_opt[@]})); then
  note "optional/feature binaries absent (fine unless you enable that feature): ${missing_opt[*]}"
else
  ok "all optional feature binaries present"
fi

# --- 6. repository shape ----------------------------------------------------
for rel in macubuntu/ops/features.registry.json macubuntu/install.sh \
           macubuntu/features/celina/install.sh macubuntu/features/celina/requirements.lock; do
  [[ -e "$REPO_ROOT/$rel" ]] && ok "repo: $rel" || fail "repo: missing $rel"
done
if command -v jq >/dev/null 2>&1 && [[ -f "$REPO_ROOT/macubuntu/ops/features.registry.json" ]]; then
  if jq -e . "$REPO_ROOT/macubuntu/ops/features.registry.json" >/dev/null 2>&1; then
    ok "registry is valid JSON ($(jq -r 'keys | map(select(startswith("_")|not)) | length' "$REPO_ROOT/macubuntu/ops/features.registry.json") features)"
  else
    fail "registry is not valid JSON"
  fi
fi

fi

# --- 7. secrets tracked in git ---------------------------------------------
# This section is the one part of preflight that is NOT host-specific: a
# tracked keyring or state DB is a defect whether the machine is Ubuntu 26.04
# or a CI runner. `--secrets-only` runs just this and exits, so verify_layer.sh
# can gate on it unconditionally instead of routing it through host_gate.
if command -v git >/dev/null 2>&1 && [[ -d "$REPO_ROOT/.git" ]]; then
  # `.env.example` is a template with empty values and is tracked on purpose
  # (`.gitignore` re-includes it at line 19). The `\.env\.[a-z]+$` arm below
  # matches it, so it is filtered out first. Without this, the check reported a
  # false positive for as long as the file has existed -- invisible until the
  # ten genuinely-tracked files ahead of it in the same list were purged.
  tracked_secret_paths="$(cd "$REPO_ROOT" && git ls-files 2>/dev/null \
    | grep -v '\.env\.example$' \
    | grep -E '(^|/)(\.gnupg|\.ssh|\.celina)/|(^|/)(id_rsa|id_ed25519)(\.|$)|(^|/)(memory|habits|routines|self_heal|cache)\.db$|evidence_anchors/|\.pem$|\.key$|(^|/)\.env$|(^|/)\.env\.[a-z]+$|(^|/)credentials\.json$' || true)"
  if [[ -n "$tracked_secret_paths" ]]; then
    fail "secret-like paths are TRACKED in git ($(printf '%s\n' "$tracked_secret_paths" | wc -l) files)"
    note "paths only (contents never read):"
    printf '%s\n' "$tracked_secret_paths" | sed 's/^/        /'
    note "fix: add to .gitignore, then 'git rm -r --cached <paths>'"
  else
    ok "no tracked secret-like paths"
  fi
  if [[ -f "$REPO_ROOT/.gitignore" ]] && grep -qE '^\.gnupg/?$' "$REPO_ROOT/.gitignore"; then
    ok ".gitignore covers .gnupg/"
  else
    warn ".gitignore does not cover .gnupg/ — a local keyring could be committed"
  fi
  if [[ -f "$REPO_ROOT/.gitignore" ]] && grep -qE '^\.celina/?$' "$REPO_ROOT/.gitignore"; then
    ok ".gitignore covers .celina/ (Celina state DBs)"
  else
    warn ".gitignore does not cover .celina/ — local memory DBs could be committed"
  fi
fi

if ((SECRETS_ONLY)); then
  echo
  if ((FAIL)); then
    echo "${RED}preflight --secrets-only: ${FAIL} failure(s)${RST}"
    exit 1
  fi
  echo "${GRN}preflight --secrets-only: no tracked secrets${RST}"
  exit 0
fi

# --- 8. installer state -----------------------------------------------------
STATE_DIR="$REPO_ROOT/macubuntu/ops/state"
if [[ -d "$STATE_DIR" ]]; then
  n=$(find "$STATE_DIR" -maxdepth 1 -name '*.installed' 2>/dev/null | wc -l)
  ok "ops state: $n installed feature marker(s)"
else
  note "ops state: none yet (clean machine for this layer)"
fi

# --- summary ----------------------------------------------------------------
echo
if ((FAIL)); then
  echo "${RED}preflight: ${FAIL} failure(s), ${WARN} warning(s) — NOT READY${RST}"
  exit 1
fi
if ((STRICT)) && ((WARN)); then
  echo "${YLW}preflight: 0 failures, ${WARN} warning(s) — strict mode treats warnings as failures${RST}"
  exit 2
fi
echo "${GRN}preflight: 0 failures, ${WARN} warning(s) — OK${RST}"
exit 0
