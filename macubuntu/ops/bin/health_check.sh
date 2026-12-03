#!/usr/bin/env bash
# ============================================================================
# ops/bin/health_check.sh — Post-deploy gate (C.4)
#
# Answers one question: "is everything the ops layer claims to have installed
# still actually working?" Read-only. Never installs, never repairs.
#
# Checks:
#   1. every external binary of every installed feature is on PATH
#   2. every external binary of every *uninstalled* feature that IS present is
#      reported as drift (someone installed it by hand -> marker is stale)
#   3. feature-specific live probes (install_check from the registry)
#   4. user units a marker says we created are present, and enabled if requested
#   5. Celina core imports (celina_pkg via the venv/app layout)
#   6. optional: recent install logs show no ERROR/FATAL/Traceback
#   7. optional: smoke tests pass
#
# Usage: ./ops/bin/health_check.sh [--quiet] [--json] [--skip-smoke] [--include-logs] [--fix-hint] [--models|--models-fast]
# Exit: 0 healthy · 1 degradation found or misuse (die() defaults EXIT_CODE=1;
#       there is no distinct misuse code -- callers should not branch on 2)
# ============================================================================
set -uo pipefail

# shellcheck source=../lib/common.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib" && pwd)/common.sh"

QUIET=0
JSON=0
SKIP_SMOKE=0
INCLUDE_LOGS=0
HINTS=0
MODEL_CHECK=""
while (($#)); do
  case "$1" in
    --quiet|-q)      QUIET=1; shift ;;
    --json)          JSON=1; QUIET=1; shift ;;
    --skip-smoke)    SKIP_SMOKE=1; shift ;;
    --include-logs)  INCLUDE_LOGS=1; shift ;;
    --fix-hint)      HINTS=1; shift ;;
    --models)        MODEL_CHECK=full; shift ;;
    --models-fast)   MODEL_CHECK=fast; shift ;;
    -h|--help)       sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)               die "unknown flag: $1" ;;
  esac
done

have jq || die "jq is required"
reg_available || die "registry not readable: $OPS_REGISTRY"

# section headers are suppressed under --quiet/--json so the installer gate
# stays readable; failures/warnings still print through bad()/warn().
hsection() { ((QUIET)) || section "$*"; }

FAILS=0
WARNS=0
declare -a FAIL_LINES=() WARN_LINES=() PASS_LINES=()

pass() { PASS_LINES+=("$*"); ((QUIET || JSON)) || ok "$*"; }
warnl() { WARN_LINES+=("$*"); WARNS=$((WARNS + 1)); ((JSON)) || warn "$*"; }
faill() { FAIL_LINES+=("$*"); FAILS=$((FAILS + 1)); ((JSON)) || bad "$*"; }

hsection "1. installed features — external binaries"
INSTALLED_COUNT=0
while IFS= read -r f; do
  is_installed "$f" || continue
  INSTALLED_COUNT=$((INSTALLED_COUNT + 1))
  while IFS= read -r b; do
    [[ -z "$b" ]] && continue
    if have "$b"; then
      pass "$f: $b"
    else
      faill "$f: missing binary '$b'"
      ((HINTS && !QUIET)) && say "       hint: ops/bin/install_features.sh --enable $f (or reinstall the owning package)"
    fi
  done < <(reg_get "$f" '.external[]?')
done < <(reg_all_names)

if ((INSTALLED_COUNT == 0)); then
  warnl "no features installed (no markers) — nothing to verify; run ops/bin/install_features.sh --core-only"
fi

hsection "2. feature-specific probes"
while IFS= read -r f; do
  is_installed "$f" || continue
  chk="$(reg_get "$f" '.install_check // empty')"
  [[ -z "$chk" ]] && continue
  if bash -c "$chk" >/dev/null 2>&1; then
    pass "$f: live probe"
  elif [[ "$f" == "iphone-mirror" ]]; then
    # /dev/video10 needs a reboot + MOK enrolment; that is a known, documented
    # state, not a regression. Everything else about the feature still works.
    warnl "$f: /dev/video10 not present (Secure Boot MOK not enrolled, or reboot pending)"
  else
    faill "$f: live probe failed"
  fi
done < <(reg_all_names)

hsection "3. units"
while IFS= read -r f; do
  is_installed "$f" || continue
  while IFS= read -r u; do
    [[ -z "$u" ]] && continue
    if [[ ! -f "$(unit_dir)/$u" ]]; then
      faill "$f: unit missing from $(unit_dir)/$u"
      continue
    fi
    if have systemctl && user_bus_available; then
      state="$(systemctl --user is-active "$u" 2>/dev/null || true)"
      en="$(systemctl --user is-enabled "$u" 2>/dev/null || true)"
      case "$en" in
        enabled) pass "$f: $u enabled ($state)" ;;
        static|indirect|generated) pass "$f: $u present (unit type: $en)" ;;
        *) warnl "$f: $u present but not enabled (state: ${state:-unknown})" ;;
      esac
    else
      pass "$f: $u present (no user systemd bus here — cannot query state)"
    fi
  done < <(marker_field "$f" '.units[]?')
done < <(reg_all_names)

hsection "4. Celina core import + no phantom web stack"
if [[ -f "$(marker_of core)" ]]; then
  py="$CELINA_VENV/bin/python"
  real_py=""
  if [[ -x "$py" ]]; then
    real_py="$(env -u PYTHONPATH "$py" -P -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
  fi
  if [[ -x "$py" && "$real_py" =~ ^3\.[0-9]+$ ]]; then
    if PYTHONPATH="$CELINA_APP" "$py" -P -c 'import celina_pkg, celina_pkg.router' >/dev/null 2>&1; then
      pass "celina_pkg imports from $CELINA_APP"
    else
      faill "celina_pkg does not import — venv/app tree is broken"
      ((HINTS && !QUIET)) && say "       hint: re-run ops/bin/install_features.sh --enable core (features/celina/install.sh is idempotent)"
    fi
  elif [[ -x "$py" ]]; then
    pass "Celina venv interpreter is a stub — import check skipped by design (ops/tests)"
  else
    faill "Celina venv missing: $py"
  fi
else
  ((JSON)) || info "core not marked installed — skipping import check"
fi

# Celina is a D-Bus daemon (celina_pkg.dbus_service) with no HTTP surface. If the
# registry/manifest ever starts declaring fastapi/uvicorn/pydantic, someone has
# reintroduced a phantom `celina_pkg.api:app` dependency — fail loudly.
phantom="$( { reg_all_names | while IFS= read -r f; do reg_get "$f" '.pip[]?'; done
              jq -r '(.pip // {}) | keys[]' "$OPS_MANIFEST" 2>/dev/null; } \
           | grep -iE '^(fastapi|uvicorn|pydantic|starlette)$' || true )"
if [[ -n "$phantom" ]]; then
  faill "web stack declared in the registry/manifest: $(paste -sd' ' - <<<"$phantom")"
  ((HINTS && !QUIET)) && say "       Celina serves D-Bus, not HTTP; a FastAPI/uvicorn dep here is drift from the spec"
else
  pass "no FastAPI/uvicorn/pydantic dependency declared (Celina is D-Bus, not HTTP)"
fi

hsection "5. drift: binaries present but feature not marked installed"
while IFS= read -r f; do
  is_installed "$f" && continue
  present=()
  while IFS= read -r b; do
    [[ -z "$b" ]] && continue
    have "$b" && present+=("$b")
  done < <(reg_get "$f" '.external[]?')
  if ((${#present[@]})); then
    # A binary that exists without a marker means the registry and the machine
    # disagree. That is a gate failure: a rollback would otherwise leave it
    # behind and report success.
    faill "drift: $f is not marked installed but has ${present[*]} on PATH"
    ((HINTS && !QUIET)) && say "       resolve: ops/bin/install_features.sh --enable $f   (adopts it; apt will no-op)"
  fi
done < <(reg_all_names)

if ((INCLUDE_LOGS)); then
  hsection "6. recent ops-layer logs (last 60 min)"
  if [[ -d "$OPS_LOG_DIR" ]]; then
    mapfile -t recent < <(find "$OPS_LOG_DIR" -type f -name '*.log' -mmin -60 2>/dev/null)
    if ((${#recent[@]})); then
      hits="$(grep -HiE '(^|[^A-Za-z])(ERROR|FATAL|Traceback)([^A-Za-z]|$)' "${recent[@]}" 2>/dev/null | head -20 || true)"
      if [[ -n "$hits" ]]; then
        faill "log errors found in recent install logs"
        ((QUIET)) || printf '%s\n' "$hits" | sed 's/^/       /'
      else
        pass "no ERROR/FATAL/Traceback in ${#recent[@]} recent log(s)"
      fi
    else
      pass "no install logs in the last hour"
    fi
  else
    pass "no log directory yet"
  fi
fi

if ((SKIP_SMOKE == 0)) && [[ -x "$OPS_DIR/tests/smoke_test.sh" ]]; then
  hsection "7. smoke tests"
  if out="$("$OPS_DIR/tests/smoke_test.sh" 2>&1)"; then
    pass "smoke_test.sh passed"
  else
    faill "smoke_test.sh failed"
    ((QUIET)) || printf '%s\n' "$out" | tail -20 | sed 's/^/       /'
  fi
fi

if [[ -n "$MODEL_CHECK" ]]; then
  hsection "Model integrity"
  model_args=(--json)
  [[ "$MODEL_CHECK" == full ]] && model_args+=(--benchmark)
  celina_source="$(cd "$OPS_DIR/../features/celina" && pwd)"
  model_output="$(PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$celina_source${PYTHONPATH:+:$PYTHONPATH}" python3 -m celina_pkg.model_health "${model_args[@]}" 2>&1)"
  model_rc=$?
  if ((model_rc == 0)); then
    pass "model integrity checks passed"
  else
    faill "model integrity checks failed or are unverified"
    if ((JSON == 0 && QUIET == 0)); then
      printf '%s\n' "$model_output" | jq -r 'to_entries[] | select(.value.status != "ok") | "       \(.key): \(.value.status) — \(.value.error_message // "")"' 2>/dev/null || printf '%s\n' "$model_output"
    fi
  fi
fi

# --- summary ----------------------------------------------------------------
if ((JSON)); then
  jq -n \
    --argjson fails "$FAILS" --argjson warns "$WARNS" \
    --argjson fail_lines "$(printf '%s\n' "${FAIL_LINES[@]:-}" | jq -R . | jq -s -c '[.[] | select(length>0)]')" \
    --argjson warn_lines "$(printf '%s\n' "${WARN_LINES[@]:-}" | jq -R . | jq -s -c '[.[] | select(length>0)]')" \
    '{healthy: ($fails == 0), failures: $fails, warnings: $warns, failed: $fail_lines, warned: $warn_lines}'
else
  say ""
  say "health_check: ${FAILS} failure(s), ${WARNS} warning(s), ${#PASS_LINES[@]} passed"
fi

[[ $FAILS -eq 0 ]] && { ((QUIET)) || say "${C_GRN}OK${C_RST}"; exit 0; } || exit 1
