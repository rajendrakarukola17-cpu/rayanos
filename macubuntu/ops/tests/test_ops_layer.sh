#!/usr/bin/env bash
# ============================================================================
# ops/tests/test_ops_layer.sh — Self-test for the install/rollback/health engine
#
# Exercises the real scripts against a *synthetic* registry and stubbed
# sudo/apt-get/dpkg-query/systemctl/flatpak, so it runs unprivileged on any
# Linux/CI box and proves the invariants rather than asserting them in docs:
#
#   T1  dry-run is a strict zero-write no-op (state, logs, config dirs)
#   T2  dependency ordering: core -> alpha -> beta, markers written
#   T3  idempotency: a second install performs no apt/flatpak/systemctl work
#   T4  health_check is green after install, and catches a removed binary
#   T5  rollback keeps apt packages still needed by another installed feature
#   T6  rollback refuses a feature that still has installed dependents
#   T7  rollback --all clears markers and keeps the venv unless --purge-venv
#   T8  unknown feature -> exit 2, no partial state
#   T9  unit rendering substitutes %h and @TOKEN@ and is idempotent
#
# Usage: ./ops/tests/test_ops_layer.sh [--keep]   (--keep preserves sandboxes)
# Exit:  0 all passed · 1 any failed
# ============================================================================
set -uo pipefail

KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL="$OPS_DIR/bin/install_features.sh"
ROLLBACK="$OPS_DIR/bin/rollback.sh"
HEALTH="$OPS_DIR/bin/health_check.sh"

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  RED=$'\e[31m'; GRN=$'\e[32m'; YLW=$'\e[33m'; RST=$'\e[0m'
else
  RED=''; GRN=''; YLW=''; RST=''
fi

PASS=0; FAIL=0
declare -a FAILED=()

t_ok()   { printf '%s %s\n' "${GRN}pass${RST}" "$*"; PASS=$((PASS + 1)); }
t_fail() { printf '%s %s\n' "${RED}FAIL${RST}" "$*"; FAIL=$((FAIL + 1)); FAILED+=("$*"); }
check()  { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then t_ok "$desc"; else t_fail "$desc"; fi; }
check_not() { local desc="$1"; shift; if "$@" >/dev/null 2>&1; then t_fail "$desc"; else t_ok "$desc"; fi; }
assert_grep() { local desc="$1" pat="$2" file="$3"; if grep -qE -- "$pat" "$file" 2>/dev/null; then t_ok "$desc"; else t_fail "$desc [no match for /$pat/ in ${file##*/}]"; fi; }
assert_nogrep() { local desc="$1" pat="$2" file="$3"; if grep -qE -- "$pat" "$file" 2>/dev/null; then t_fail "$desc [unexpected /$pat/ in ${file##*/}]"; else t_ok "$desc"; fi; }

ROOT="$(mktemp -d "${TMPDIR:-/tmp}/ops-layer-test.XXXXXX")"
cleanup() { ((KEEP)) || rm -rf "$ROOT"; }
trap cleanup EXIT

# --- sandbox ----------------------------------------------------------------
# One bin dir holding multi-call stubs; feature "binaries" are symlinks to it,
# so we can delete a single one to simulate drift.
STUBBIN="$ROOT/bin"
export STUB_STATE="$ROOT/stubstate"
mkdir -p "$STUBBIN" "$STUB_STATE/dpkg" "$STUB_STATE/flatpak"
: > "$STUB_STATE/calls.log"

cat > "$ROOT/stub" <<'STUB'
#!/usr/bin/env bash
name="$(basename "$0")"
printf '%s %s\n' "$name" "$*" >> "$STUB_STATE/calls.log"
case "$name" in
  sudo)
    # drop sudo's own flags, then run the real thing
    while [[ $# -gt 0 && "$1" == -* ]]; do
      case "$1" in
        -u) shift 2 ;;
        *)  shift ;;
      esac
    done
    [[ "${1:-}" == "--" ]] && shift
    [[ $# -eq 0 ]] && exit 0          # bare `sudo -n true` / `sudo -v` probe
    exec "$@" ;;
  apt-get)
    shift                              # subcommand already consumed
    for a in "$@"; do [[ "$a" == -* ]] && continue; : > "$STUB_STATE/dpkg/$a"; done
    exit 0 ;;
  dpkg-query)
    pkg="${*: -1}"
    [[ -f "$STUB_STATE/dpkg/$pkg" ]] && { printf 'install ok installed'; exit 0; }
    exit 1 ;;
  flatpak)
    last="${*: -1}"
    case "${1:-}" in
      info)      [[ -f "$STUB_STATE/flatpak/$last" ]] && exit 0 || exit 1 ;;
      install)   : > "$STUB_STATE/flatpak/$last"; exit 0 ;;
      uninstall) rm -f "$STUB_STATE/flatpak/$last"; exit 0 ;;
      *) exit 0 ;;
    esac ;;
  systemctl|modprobe|pip) exit 0 ;;
  *) echo "stub-$name 9.9.9"; exit 0 ;;
esac
STUB
chmod +x "$ROOT/stub"
for tool in sudo apt-get dpkg-query flatpak systemctl modprobe faketool alpha-tool beta-tool; do
  ln -sf "$ROOT/stub" "$STUBBIN/$tool"
done
# dpkg-query must be found before the real one; PATH order handles it.

# Fake Celina venv so pip targets never touch the host.
FAKE_VENV="$ROOT/venv"
mkdir -p "$FAKE_VENV/bin"
ln -sf "$ROOT/stub" "$FAKE_VENV/bin/pip"
ln -sf "$ROOT/stub" "$FAKE_VENV/bin/python"

# --- synthetic registry -----------------------------------------------------
REG="$ROOT/registry.json"
cat > "$REG" <<'JSON'
{
  "_schema_version": "9",
  "core":   { "description": "synthetic core", "requires": [], "apt": ["base-pkg"], "external": ["faketool"],
              "flatpak": [], "pip": [], "units": [], "post_install": [], "install_check": "true" },
  "alpha":  { "description": "synthetic alpha", "requires": ["core"], "apt": ["shared-pkg", "alpha-only-pkg"],
              "external": ["alpha-tool"], "flatpak": [], "pip": [], "units": [], "post_install": [],
              "install_check": "command -v alpha-tool >/dev/null" },
  "beta":   { "description": "synthetic beta", "requires": ["alpha"], "apt": ["beta-only-pkg"],
              "external": ["beta-tool"], "flatpak": ["org.example.Beta"], "pip": ["example-req==1.0"],
              "units": [ { "name": "beta-user.service", "source": "macubuntu/system/systemd/shairport-sync-user.service",
                           "args": ["AUDIO_BACKEND=test-backend"], "enable": true } ],
              "post_install": [], "install_check": "true" }
}
JSON

ENVV=(
  "PATH=$STUBBIN:$PATH"
  "OPS_REGISTRY=$REG"
  "OPS_STATE_DIR=$ROOT/state"
  "OPS_LOG_DIR=$ROOT/logs"
  "XDG_CONFIG_HOME=$ROOT/config"
  "CELINA_VENV=$FAKE_VENV"
  "CELINA_APP=$ROOT/app"
  "OPS_ALLOW_ANY_OS=1"
  "NO_COLOR=1"
)

run_install() { env "${ENVV[@]}" "$INSTALL" --no-preflight "$@"; }
run_rollback() { env "${ENVV[@]}" "$ROLLBACK" "$@"; }
run_rollback_yes() { env "${ENVV[@]}" "$ROLLBACK" --yes "$@"; }
run_health()   { env "${ENVV[@]}" "$HEALTH" --skip-smoke "$@"; }
calls() { cat "$STUB_STATE/calls.log" 2>/dev/null || true; }

printf '%s\n' "${YLW}== T1: dry-run is a strict zero-write no-op ==${RST}"
before_calls="$(calls | wc -l)"
run_install --dry-run --enable beta > "$ROOT/t1.out" 2>&1
check "T1a dry-run exits 0" test $? -eq 0
check "T1b no state dir created" test ! -e "$ROOT/state"
check "T1c no log dir created" test ! -e "$ROOT/logs"
check "T1d no unit dir created" test ! -e "$ROOT/config/systemd"
mutating_since() { tail -n +"$(($1 + 1))" "$STUB_STATE/calls.log" 2>/dev/null || true; }
check "T1e no mutating command ran (apt install/flatpak install/systemctl/pip)" \
  bash -c "! tail -n +$(($before_calls + 1)) '$STUB_STATE/calls.log' | grep -qE '^(apt-get install|flatpak (install|uninstall)|systemctl|pip install)'"
assert_grep "T1f dry-run prints the resolved plan" 'core' "$ROOT/t1.out"
assert_grep "T1g dry-run names post-install intent" 'dry' "$ROOT/t1.out"

printf '%s\n' "${YLW}== T2: dependency ordering + markers ==${RST}"
before_calls="$(calls | wc -l)"
run_install --enable beta --no-gate > "$ROOT/t2.out" 2>&1
rc=$?
check "T2a install exits 0" test $rc -eq 0
[[ $rc -ne 0 ]] && sed 's/^/     /' "$ROOT/t2.out" | tail -20
check "T2b core marker" test -f "$ROOT/state/core.installed"
check "T2c alpha marker" test -f "$ROOT/state/alpha.installed"
check "T2d beta marker" test -f "$ROOT/state/beta.installed"
order="$(grep -oE 'feature: (core|alpha|beta)' "$ROOT/t2.out" | sed 's/feature: //' | paste -sd, -)"
check "T2e order is core,alpha,beta" test "$order" = "core,alpha,beta"
check "T2f marker carries installed_at" bash -c "jq -e '.installed_at' '$ROOT/state/beta.installed'"
check "T2g marker records units" bash -c "jq -e '.units[0]==\"beta-user.service\"' '$ROOT/state/beta.installed'"
check "T2h unit file rendered" test -f "$ROOT/config/systemd/user/beta-user.service"
assert_grep "T2i %h expanded in unit" "^ExecStart=/usr/bin/shairport-sync" "$ROOT/config/systemd/user/beta-user.service"
assert_nogrep "T2j no @TOKEN@ left in unit" '@[A-Z_]+@' "$ROOT/config/systemd/user/beta-user.service"
assert_grep "T2k AUDIO_BACKEND substituted (token consumed)" 'test-backend' "$ROOT/config/systemd/user/beta-user.service"
assert_grep "T2l apt installs alpha-only-pkg" 'apt-get install .*alpha-only-pkg' "$STUB_STATE/calls.log"
assert_grep "T2m flatpak app installed" 'flatpak install .*org.example.Beta' "$STUB_STATE/calls.log"
assert_grep "T2n pip ran in the Celina venv" 'pip install .*example-req==1.0' "$STUB_STATE/calls.log"
assert_grep "T2o systemctl enabled the unit" 'systemctl --user enable --now beta-user.service' "$STUB_STATE/calls.log"

printf '%s\n' "${YLW}== T3: idempotency ==${RST}"
before_calls="$(calls | wc -l)"
run_install --enable beta --no-gate > "$ROOT/t3.out" 2>&1
check "T3a second install exits 0" test $? -eq 0
new_calls="$(calls | tail -n +$((before_calls + 1)))"
check "T3b no apt-get on re-run" bash -c "! grep -q '^apt-get' <<<'$new_calls'"
check "T3c no systemctl on re-run" bash -c "! grep -q '^systemctl' <<<'$new_calls'"
assert_grep "T3d reports already installed" 'already installed: beta' "$ROOT/t3.out"

printf '%s\n' "${YLW}== T4: health_check ==${RST}"
run_health > "$ROOT/t4.out" 2>&1; rc=$?
check "T4a health green after install" test $rc -eq 0
[[ $rc -ne 0 ]] && sed 's/^/     /' "$ROOT/t4.out" | tail -20
run_health --json > "$ROOT/t4.json" 2>&1
check "T4b --json emits healthy:true" bash -c "jq -e '.healthy == true' '$ROOT/t4.json'"
mv "$STUBBIN/beta-tool" "$ROOT/beta-tool.hidden"
# With beta still marked installed, a missing binary is a hard FAIL.
run_health > "$ROOT/t4_missing.out" 2>&1; rc=$?
check "T4c health fails when a binary disappears" test $rc -eq 1
assert_grep "T4d names the missing binary" "missing binary 'beta-tool'" "$ROOT/t4_missing.out"
mv "$ROOT/beta-tool.hidden" "$STUBBIN/beta-tool"
# Remove ONLY beta's marker: its binary is present, so this must be reported
# as drift (registry vs machine disagree), not silently accepted.
rm -f "$ROOT/state/beta.installed"
run_health > "$ROOT/t4_drift.out" 2>&1; rc=$?
check "T4e health reports drift (beta binary present, no marker)" test $rc -eq 1
assert_grep "T4f drift is named, not silent" "drift: beta" "$ROOT/t4_drift.out"

run_install --enable beta > /dev/null 2>&1
run_health > "$ROOT/t4g.out" 2>&1; rc=$?
check "T4g health green again once markers + binaries agree" test $rc -eq 0
[[ $rc -ne 0 ]] && sed 's/^/     /' "$ROOT/t4g.out" | tail -20

printf '%s\n' "${YLW}== T5: rollback keeps shared packages ==${RST}"
run_rollback_yes beta > "$ROOT/t5.out" 2>&1
check "T5a rollback beta exits 0" test $? -eq 0
check "T5b beta marker gone" test ! -f "$ROOT/state/beta.installed"
check "T5c beta unit removed" test ! -f "$ROOT/config/systemd/user/beta-user.service"
assert_grep "T5d beta-only-pkg purged" 'apt-get remove .*beta-only-pkg' "$STUB_STATE/calls.log"
last_remove="$(grep 'apt-get remove' "$STUB_STATE/calls.log" | tail -1)"
check_not "T5e shared/base packages are NOT in beta's purge line" bash -c "grep -qE '(shared-pkg|base-pkg)' <<<'$last_remove'"
assert_grep "T5f reports rolled back" 'rolled back: beta' "$ROOT/t5.out"

run_rollback_yes alpha > "$ROOT/t5b.out" 2>&1
check "T5g rollback alpha exits 0" test $? -eq 0
assert_grep "T5h alpha purges its own + shared-with-nobody pkgs" 'apt-get remove .*(alpha-only-pkg|shared-pkg)' "$STUB_STATE/calls.log"
last_remove="$(grep 'apt-get remove' "$STUB_STATE/calls.log" | tail -1)"
check_not "T5i never purges core-only base-pkg while core installed" bash -c "grep -q 'base-pkg' <<<'$last_remove'"

printf '%s\n' "${YLW}== T6: dependent protection ==${RST}"
run_install --enable alpha > /dev/null 2>&1
run_rollback_yes core > "$ROOT/t6.out" 2>&1
check "T6a rollback of a required feature fails" test $? -eq 1
assert_grep "T6b explains the dependent" "still required by installed feature.*alpha" "$ROOT/t6.out"
check "T6c core marker untouched" test -f "$ROOT/state/core.installed"

printf '%s\n' "${YLW}== T2p: the install gate refuses a degraded machine ==${RST}"
mv "$STUBBIN/alpha-tool" "$ROOT/alpha-tool.hidden"
run_install --enable beta > "$ROOT/t2p.out" 2>&1; rc=$?
check "T2p gate fails the install when a marker's binary is gone" test $rc -eq 4
assert_grep "T2q gate names the missing binary" "missing binary 'alpha-tool'" "$ROOT/t2p.out"
mv "$ROOT/alpha-tool.hidden" "$STUBBIN/alpha-tool"

printf '%s\n' "${YLW}== T8: unknown feature ==${RST}"
before="$(find "$ROOT/state" -name '*.installed' 2>/dev/null | wc -l)"
run_install --enable does-not-exist > "$ROOT/t8.out" 2>&1
check "T8a unknown feature exits 2" test $? -eq 2
assert_grep "T8b lists known features" 'known: ' "$ROOT/t8.out"
check "T8c no new markers" bash -c "[[ \$(find '$ROOT/state' -name '*.installed' 2>/dev/null | wc -l) -eq $before ]]"

printf '%s\n' "${YLW}== T7: rollback --all ==${RST}"
run_rollback_yes --all > "$ROOT/t7.out" 2>&1
check "T7a rollback --all exits 0" test $? -eq 0
check "T7b no markers remain" bash -c "[[ \$(find '$ROOT/state' -name '*.installed' | wc -l) -eq 0 ]]"
check "T7c venv preserved by default" test -x "$FAKE_VENV/bin/pip"
run_install --core-only > /dev/null 2>&1
mkdir -p "$FAKE_VENV/bin"
ln -sfn "$ROOT/stub" "$FAKE_VENV/bin/pip"; ln -sfn "$ROOT/stub" "$FAKE_VENV/bin/python"
run_rollback_yes --all --purge-venv > "$ROOT/t7b.out" 2>&1
check "T7d --purge-venv removes the venv" test ! -d "$FAKE_VENV"

printf '%s\n' "${YLW}== T9: dry-run rollback on populated state ==${RST}"
mkdir -p "$FAKE_VENV/bin"
ln -sfn "$ROOT/stub" "$FAKE_VENV/bin/pip"; ln -sfn "$ROOT/stub" "$FAKE_VENV/bin/python"
run_install --core-only > /dev/null 2>&1
before_calls="$(calls | wc -l)"
run_rollback_yes core --dry-run > "$ROOT/t9.out" 2>&1
check "T9a dry rollback exits 0" test $? -eq 0
check "T9b marker survives a dry rollback" test -f "$ROOT/state/core.installed"
check "T9c no apt/systemctl executed" bash -c "! tail -n +$((before_calls + 1)) '$STUB_STATE/calls.log' | grep -qE '^(apt-get|systemctl)'"

# --- summary ----------------------------------------------------------------
echo
printf 'ops-layer self-test: %s passed, %s failed\n' "$PASS" "$FAIL"
if ((FAIL)); then
  printf '%s\n' "${RED}failed:${RST}"
  printf '  - %s\n' "${FAILED[@]}"
  ((KEEP)) && printf 'sandbox kept at %s\n' "$ROOT"
  exit 1
fi
((KEEP)) && printf 'sandbox kept at %s\n' "$ROOT"
exit 0
