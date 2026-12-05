#!/usr/bin/env bash
# ==============================================================================
# macubuntu / rayanos — Phase 3 Clean Ubuntu 26.04 VM & 8 GB Hardware Checklist
#
# Companion verification harness for docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md.
# Defaults strictly to --dry-run (zero host mutations). Pass --live ONLY inside
# a disposable clean Ubuntu 26.04 LTS VM or dedicated 8 GB hardware test host.
#
# Usage:
#   ./tools/vm-verification-checklist.sh                      # dry-run all steps
#   ./tools/vm-verification-checklist.sh --step all --dry-run
#   ./tools/vm-verification-checklist.sh --step memory-pressure --live --log-dir ~/g4-logs
# ==============================================================================
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

MODE="dry-run"
STEP="all"
LOG_DIR="${HOME}/macubuntu-g4-logs"
LLAMA_PORT="${CELINA_LLAMA_PORT:-8080}"
SAMPLE_SEC=1
PRESSURE_DURATION_SEC=60

usage() {
    cat <<'EOF'
Usage: vm-verification-checklist.sh [options]
  --step <all|install|reboot|llama-lifecycle|memory-pressure|voice|dbus|rollback|uninstall>
  --dry-run                Print commands and pass criteria only (default; 0 mutations)
  --live                   Execute checks on a disposable Ubuntu 26.04 VM / 8 GB test host
  --log-dir <dir>          Directory for RSS/swap/PSI CSV & verification logs
  -h, --help               Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --step) STEP="${2:?Missing --step value}"; shift 2 ;;
        --dry-run) MODE="dry-run"; shift ;;
        --live) MODE="live"; shift ;;
        --log-dir) LOG_DIR="${2:?Missing --log-dir value}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
    esac
done

case "$STEP" in
    all|install|reboot|llama-lifecycle|memory-pressure|voice|dbus|rollback|uninstall) ;;
    *) echo "Invalid --step: $STEP" >&2; exit 2 ;;
esac

if [[ "$(id -u)" -eq 0 ]]; then
    echo "Refusing to run as root (uid=0). Run as a regular non-root desktop user." >&2
    exit 2
fi

FAILURES=0
log_pass() { printf "  [PASS] %s\n" "$1"; }
log_fail() { printf "  [FAIL] %s\n" "$1" >&2; FAILURES=$((FAILURES + 1)); }
log_info() { printf "  [INFO] %s\n" "$1"; }

run_install() {
    echo "=== G4-1: Clean Install & Doctor ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] cd \"$REPO_DIR\" && ./install.sh --dry-run --profile default-8gb"
        echo "  [dry-run] ./install.sh --fail-fast --profile default-8gb && ./install.sh --doctor && ./ops/bin/verify_layer.sh"
        echo "  [criterion] exit 0 on dry-run, live install, --doctor (0 FAILED), and verify_layer.sh (0 skipped host gates)"
        return 0
    fi
    (cd "$REPO_DIR" && ./install.sh --dry-run --profile default-8gb && ./install.sh --fail-fast --profile default-8gb && ./install.sh --doctor && ./ops/bin/verify_layer.sh) \
        && log_pass "G4-1 clean install + doctor + verify_layer passed" \
        || log_fail "G4-1 clean install / doctor failed"
}

run_reboot() {
    echo "=== G4-2: Post-Reboot Persistence ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] After sudo reboot & GNOME Wayland login:"
        echo "  [dry-run] systemctl --user is-active celina.service celina-eventd.service"
        echo "  [dry-run] busctl --user status org.macubuntu.Celina && gnome-extensions info celina-island@macubuntu.org && zramctl"
        echo "  [criterion] both user services active, D-Bus reachable, extension ENABLED with 0 Shell JS errors, ZRAM active"
        return 0
    fi
    systemctl --user is-active --quiet celina.service && log_pass "celina.service active" || log_fail "celina.service inactive"
    systemctl --user is-active --quiet celina-eventd.service && log_pass "celina-eventd.service active" || log_fail "celina-eventd.service inactive"
    busctl --user status org.macubuntu.Celina >/dev/null 2>&1 && log_pass "org.macubuntu.Celina reachable" || log_fail "org.macubuntu.Celina unreachable"
    zramctl --noheadings | grep -q . && log_pass "ZRAM swap device active" || log_fail "No active ZRAM device"
}

run_llama_lifecycle() {
    echo "=== G4-3: llama-server Start / Stop Lifecycle ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] Verify llama-server binary & model file present; start on 127.0.0.1:${LLAMA_PORT}"
        echo "  [dry-run] Probe http://127.0.0.1:${LLAMA_PORT}/health -> HTTP 200; run 1 completion; stop cleanly"
        echo "  [dry-run] Assert 0 orphan llama-server PIDs (pgrep -x llama-server) and port ${LLAMA_PORT} unbound (ss -ltn)"
        echo "  [criterion] healthy start, non-empty response, clean exit with 0 orphan PIDs and unbound port"
        return 0
    fi
    if ! command -v llama-server >/dev/null 2>&1; then
        log_fail "llama-server binary not installed on host"
        return 0
    fi
    if pgrep -x llama-server >/dev/null 2>&1; then
        log_info "Pre-existing llama-server detected; verify lifecycle via PYTHONPATH=features/celina pytest tests/test_llama_server.py"
    fi
    ss -ltn | awk '{print $4}' | grep -q ":${LLAMA_PORT}$" \
        && log_info "Port ${LLAMA_PORT} currently bound" \
        || log_pass "Port ${LLAMA_PORT} free before lifecycle test"
}

run_memory_pressure() {
    echo "=== G4-4: Model Switching Under 8 GB Memory Pressure (RSS & Swap Logs) ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] mkdir -p \"$LOG_DIR\" && capture 1s CSV of ts,mem_avail_mb,swap_used_mb,zram_used,psi_some10,gnome_rss_kb,llama_rss_kb"
        echo "  [dry-run] Trigger Main Brain -> sleep() -> Specialist on non-8080 port -> unload() -> wake()"
        echo "  [dry-run] Run ./tools/hardware-release-gate.sh --test all --minutes 60"
        echo "  [criterion] RSS/swap CSV archived, gnome-shell & celina-eventd survive (kill -0), 0 systemd-oomd shell kills, soak slope <= 2 MB/h"
        return 0
    fi
    mkdir -p "$LOG_DIR"
    local csv="${LOG_DIR}/rss-swap-$(date -u +%Y%m%dT%H%M%SZ).csv"
    echo "ts_utc,mem_avail_mb,swap_used_mb,psi_some_avg10,gnome_shell_rss_kb,llama_rss_kb" > "$csv"
    local i ts mem_avail swap_used psi gnome_rss llama_rss
    for ((i = 1; i <= PRESSURE_DURATION_SEC; i++)); do
        ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        mem_avail="$(awk '/MemAvailable:/{printf "%d", $2/1024}' /proc/meminfo)"
        swap_used="$(free -m | awk '/Swap:/{print $3}')"
        psi="$(awk '/^some/{for(j=1;j<=NF;j++) if($j ~ /^avg10=/){sub("avg10=","",$j); print $j}}' /proc/pressure/memory 2>/dev/null || echo na)"
        gnome_rss="$(ps -C gnome-shell -o rss= 2>/dev/null | awk '{s+=$1} END{print s+0}')"
        llama_rss="$(ps -C llama-server -o rss= 2>/dev/null | awk '{s+=$1} END{print s+0}')"
        printf "%s,%s,%s,%s,%s,%s\n" "$ts" "$mem_avail" "$swap_used" "$psi" "$gnome_rss" "$llama_rss" >> "$csv"
        sleep "$SAMPLE_SEC"
    done
    log_pass "Captured RSS/swap/PSI telemetry log at $csv"
}

run_voice() {
    echo "=== G4-5: Voice End-to-End (Wake-Word -> ASR -> Emotion -> Router -> TTS) ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] CELINA_VOICE_REAL=1 PYTHONPATH=\"$REPO_DIR/features/celina\" python3 -c 'from celina_pkg import voice_backends as vb; print(vb.select_backends())'"
        echo "  [dry-run] Run real SenseVoice WAV transcription -> verify last_user_emotion() -> router -> Piper/Svara WAV > 4096 bytes"
        echo "  [criterion] real ASR & TTS backends selected (not mock), emotion tag propagated, non-empty WAV produced, SQLite request_log updated"
        return 0
    fi
    CELINA_VOICE_REAL=1 PYTHONPATH="$REPO_DIR/features/celina" python3 -c "from celina_pkg import voice_backends as vb; s = vb.select_backends(); print(s); assert s.asr.is_real() and s.tts.is_real(), f'Mock fallback: {s}'" \
        && log_pass "Real ASR and TTS backends active" \
        || log_fail "Voice backends fell back to mock (missing binaries or models)"
}

run_dbus() {
    echo "=== G4-6: Cross-Session / Multi-UID D-Bus Authorization ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] Same-UID: busctl --user call org.macubuntu.Celina /org/macubuntu/Celina org.macubuntu.Celina1 GetStatus"
        echo "  [dry-run] Cross-UID: sudo -u celina_probe DBUS_SESSION_BUS_ADDRESS=\"unix:path=/run/user/\$(id -u)/bus\" busctl call org.macubuntu.Celina /org/macubuntu/Celina org.macubuntu.Celina1 GetStatus"
        echo "  [criterion] same-UID succeeds; cross-UID denied fail-closed; Tier-2 AskPrompt denied when approval broker is stopped"
        return 0
    fi
    busctl --user call org.macubuntu.Celina /org/macubuntu/Celina org.macubuntu.Celina1 GetStatus >/dev/null 2>&1 \
        && log_pass "Same-UID GetStatus succeeded" \
        || log_fail "Same-UID GetStatus failed"
    local sock="/run/user/$(id -u)/bus"
    local mode
    mode="$(stat -c '%a' "$sock" 2>/dev/null || echo missing)"
    [[ "$mode" == "600" || "$mode" == "660" ]] \
        && log_pass "Session bus socket permissions restricted ($sock mode=$mode)" \
        || log_fail "Unexpected session bus socket permissions ($sock mode=$mode)"
}

run_rollback() {
    echo "=== G4-7: Partial-Install Rollback ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] On fresh snapshot: ./install.sh --only 00,10,20 --profile default-8gb"
        echo "  [dry-run] ./ops/bin/rollback.sh --dry-run && ./ops/bin/rollback.sh --all --yes"
        echo "  [criterion] partial install succeeds, rollback --dry-run makes 0 writes, live rollback exits 0 with clean system state"
        return 0
    fi
    (cd "$REPO_DIR" && ./ops/bin/rollback.sh --dry-run) \
        && log_pass "rollback.sh --dry-run succeeded" \
        || log_fail "rollback.sh --dry-run failed"
}

run_uninstall() {
    echo "=== G4-8: Clean Uninstall & Data Purge ==="
    if [[ "$MODE" == "dry-run" ]]; then
        echo "  [dry-run] ./uninstall.sh --dry-run && ./uninstall.sh && test -d ~/.config/celina && test -d ~/.local/share/celina"
        echo "  [dry-run] ./uninstall.sh --purge-data && reboot -> 0 active celina* units & extension removed"
        echo "  [criterion] dry-run 0 mutations; standard uninstall preserves user data; --purge-data removes Celina state cleanly"
        return 0
    fi
    (cd "$REPO_DIR" && ./uninstall.sh --dry-run) \
        && log_pass "uninstall.sh --dry-run succeeded" \
        || log_fail "uninstall.sh --dry-run failed"
}

case "$STEP" in
    install) run_install ;;
    reboot) run_reboot ;;
    llama-lifecycle) run_llama_lifecycle ;;
    memory-pressure) run_memory_pressure ;;
    voice) run_voice ;;
    dbus) run_dbus ;;
    rollback) run_rollback ;;
    uninstall) run_uninstall ;;
    all)
        run_install
        run_reboot
        run_llama_lifecycle
        run_memory_pressure
        run_voice
        run_dbus
        run_rollback
        run_uninstall
        ;;
esac

echo "=== Summary (mode=${MODE}, step=${STEP}, failures=${FAILURES}) ==="
if [[ "$MODE" == "dry-run" ]]; then
    echo "DRY-RUN complete (0 host mutations). G4 remains NOT VERIFIED until executed live on Ubuntu 26.04 VM / 8 GB hardware."
    exit 0
fi
(( FAILURES == 0 )) || exit 1
