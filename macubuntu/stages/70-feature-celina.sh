#!/usr/bin/env bash
# ============================================================================
# Stage 70: Built-In Feature — Celina AI (Siri / Apple Intelligence Subsystem)
# ============================================================================
set -Eeuo pipefail
REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
# shellcheck source=../core/common.sh
source "$REPO_DIR/core/common.sh"
init_defaults

section "[70] Built-In Feature: Celina AI (${CELINA_NAME} / ${CELINA_NICKNAME} | ENABLE_CELINA=$ENABLE_CELINA)"

# P0-5: ENABLE_CELINA=false must exit at TOP — zero $HOME or systemd mutations
if ! is_true "$ENABLE_CELINA"; then
    echo "    Skipping built-in Celina feature (ENABLE_CELINA=false)."
    exit 0
fi

# Stop before provisioning or model pulls if the package upgrade needs review.
# The standalone installer repeats this check; neither check is a lock.
bash "$REPO_DIR/features/celina/install.sh" --check-upgrade
init_runtime_state

# --- Hardware-scaled Celina slice + model selection (hardware.json driven) ---
if [[ -f /etc/macubuntu/hardware.json ]] && command -v jq >/dev/null 2>&1; then
    HW_TIER="$(jq -r '.tier // "balanced"' /etc/macubuntu/hardware.json)"
    HW_RAM_MB="$(jq -r '.ram_mb // 0' /etc/macubuntu/hardware.json)"
    HW_VRAM_MB="$(jq -r '.vram_mb // 0' /etc/macubuntu/hardware.json)"
else
    HW_TIER="balanced"
    HW_RAM_MB="$(detect_ram_total_mb 2>/dev/null || echo 8192)"
    HW_VRAM_MB=0
fi

case "$HW_TIER" in
    lite)
        CELINA_MODEL="qwen3:1.7b"
        SLICE_HIGH="3G"; SLICE_MAX="4G"
        SLICE_CPU="40"; SLICE_IO="40"
        echo "    📋 Lite hardware — Celina model: $CELINA_MODEL (1.7B), slice: MemoryHigh=3G MemoryMax=4G"
        ;;
    balanced)
        CELINA_MODEL="qwen3:4b"
        SLICE_HIGH="7G"; SLICE_MAX="9G"
        SLICE_CPU="40"; SLICE_IO="40"
        echo "    📋 Balanced hardware — Celina model: $CELINA_MODEL (4B), slice: MemoryHigh=7G MemoryMax=9G"
        ;;
    workstation)
        CELINA_MODEL="qwen3.5:9b"
        SLICE_HIGH="16G"; SLICE_MAX="22G"
        SLICE_CPU="40"; SLICE_IO="40"
        echo "    📋 Workstation hardware — Celina model: $CELINA_MODEL (9B), slice: MemoryHigh=16G MemoryMax=22G"
        ;;
    *)
        CELINA_MODEL="qwen3:4b"
        SLICE_HIGH="7G"; SLICE_MAX="9G"
        SLICE_CPU="40"; SLICE_IO="40"
        echo "    📋 Unknown hardware — Celina model: $CELINA_MODEL (4B), slice: MemoryHigh=7G MemoryMax=9G"
        ;;
esac

# Parse profile-based slice ceilings if available; do not execute profile shell code.
if [[ -f "$REPO_DIR/profiles/${HW_TIER}.env" ]]; then
    load_hardware_profile "$REPO_DIR/profiles/${HW_TIER}.env"
    SLICE_HIGH="${CELINA_SLICE_HIGH:-$SLICE_HIGH}"
    SLICE_MAX="${CELINA_SLICE_MAX:-$SLICE_MAX}"
fi

# Write hardware-scaled celina-ai.slice for user systemd (Celina AI runtime guard)
if [[ "$DRY_RUN" == "1" ]]; then
    echo "  [dry-run] would write ~/.config/systemd/user/celina-ai.slice (MemoryHigh=$SLICE_HIGH MemoryMax=$SLICE_MAX)"
    echo "  [dry-run] would pull Ollama model: $CELINA_MODEL"
else
    cat <<SLICEEOF | write_user_file "${HOME}/.config/systemd/user/celina-ai.slice" 644
[Unit]
Description=Hardware-scaled Celina AI resource guard (tier=$HW_TIER)
Documentation=file:///usr/share/macubuntu/ARCHITECTURE.md

[Slice]
CPUWeight=${SLICE_CPU}
IOWeight=${SLICE_IO}
CPUQuota=200%
MemoryHigh=${SLICE_HIGH}
MemoryMax=${SLICE_MAX}
MemorySwapMax=2G
ManagedOOMMemoryPressure=kill
SLICEEOF
    if run_as_user systemctl --user daemon-reload 2>/dev/null; then
        echo "      ✅ ~/.config/systemd/user/celina-ai.slice written (tier=$HW_TIER)"
    else
        record_warn "celina-ai.slice user unit written but 'systemctl --user daemon-reload' failed — Celina tier resource limits are not active until the next session"
    fi
fi

# --- XDG-compliant Celina directory provisioning (hardware-adaptive, 0700 private) ---
step "Provisioning XDG-compliant Celina directories (0700 private)..."
CELINA_PRIVATE_DIRS=(
    "${HOME}/.config/celina"
    "${HOME}/.local/share/celina"
    "${HOME}/.local/share/celina/skills/verified"
    "${HOME}/.local/share/celina/skills/quarantine"
    "${HOME}/.local/share/celina/vault"
    "${HOME}/.local/state/celina/audit"
    "${HOME}/.local/state/celina/checkpoints"
    "${HOME}/.local/state/celina/logs"
    "${HOME}/.cache/celina/models"
)
if [[ "$DRY_RUN" == "1" ]]; then
    echo "      [dry-run] would create ${#CELINA_PRIVATE_DIRS[@]} private XDG directories (0700)"
    RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    echo "      [dry-run] would create $RUNTIME_DIR/celina (0700)"
else
    RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    for dir in "${CELINA_PRIVATE_DIRS[@]}"; do
        ensure_private_dir "$dir"
    done
    # Runtime dir under XDG_RUNTIME_DIR (skip if parent doesn't exist)
    if [[ -d "$RUNTIME_DIR" ]]; then
        ensure_private_dir "$RUNTIME_DIR/celina"
    fi
    # chattr +C (nodatacow) on model cache if on btrfs
    if [[ -d "${HOME}/.cache/celina/models" ]] && command -v chattr >/dev/null 2>&1; then
        chattr +C "${HOME}/.cache/celina/models" 2>/dev/null || true
    fi
    echo "      ✅ XDG directories provisioned (0700 private)"
fi

# --- Celina installer must create venv BEFORE voice pipeline (venv order fix) ---
# On first install there is no existing venv, so voice pip installs would skip
# and still claim "configured". Ensure venv exists first; voice step then reports
# honest readiness vs not-ready.
if [[ "$DRY_RUN" == "1" ]]; then
    echo "  [dry-run] would ensure Celina venv exists before voice pipeline"
else
    # Ensure base Celina install (venv + core deps) exists before optional voice
    # The full install is still run at end; this early step only guarantees venv
    # exists so voice pip install can succeed on first install.
    CELINA_VENV_PIP_EARLY="$HOME/.local/share/celina/venv/bin/pip"
    if [[ ! -x "$CELINA_VENV_PIP_EARLY" ]]; then
        if [[ -n "${OLLAMA_MODEL:-}" && "${OLLAMA_MODEL}" != "auto" ]] || [[ -z "${OLLAMA_MODEL:-}" ]]; then
            FINAL_OLLAMA_MODEL_EARLY="${OLLAMA_MODEL:-$CELINA_MODEL}"
            if [[ "$FINAL_OLLAMA_MODEL_EARLY" == "auto" ]]; then FINAL_OLLAMA_MODEL_EARLY="$CELINA_MODEL"; fi
        else
            FINAL_OLLAMA_MODEL_EARLY="$CELINA_MODEL"
        fi
        echo "    ℹ️  Celina venv not present — creating venv first (before voice pipeline)..."
        PYTHONPATH="$REPO_DIR/features/celina" bash "$REPO_DIR/features/celina/install.sh" || record_warn "Early venv creation failed — voice pipeline will report not-ready"
    fi
fi

# --- Voice pipeline upgrade: Kokoro-82M TTS + parakeet-rs ASR + Silero VAD ---
# Full-duplex local voice with conversational turn-taking & barge-in
# (replaces batch Whisper + Piper TTS for Jarvis-like live partner feel)
if is_true "$ENABLE_VOICE_PIPELINE_UPGRADE"; then
    step "Deploying full-duplex voice pipeline (Kokoro-82M TTS + parakeet-rs ASR + Silero VAD)..."
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] pip install into Celina venv: kokoro-onnx openwakeword parakeet-rs silero-vad onnxruntime"
        echo "      [dry-run] download Kokoro-82M model (82M params, Apache 2.0, 24 kHz natural cadence)"
        echo "      [dry-run] configure streaming ASR with parakeet-rs + OpenWakeWord wake phrase"
    else
        VOICE_DIR="$HOME/.local/share/celina/voice"
        ensure_private_dir "$VOICE_DIR"
        VOICE_READY=true
        VOICE_REASONS=()
        # Install voice pipeline Python dependencies into Celina venv (never bare system pip3)
        CELINA_VENV_PIP="$HOME/.local/share/celina/venv/bin/pip"
        if [[ -x "$CELINA_VENV_PIP" ]]; then
            if ! pip_install "$CELINA_VENV_PIP" kokoro-onnx openwakeword parakeet-rs silero-vad onnxruntime; then
                echo "      ⚠️  Some voice packages unavailable via pip — install manually"
                VOICE_READY=false
                VOICE_REASONS+=("pip install failed")
            fi
        elif command -v pip3 >/dev/null 2>&1; then
            echo "      ⚠️  Celina venv not found — skipping system pip3 install (PEP 668 externally-managed-environment)"
            VOICE_READY=false
            VOICE_REASONS+=("venv missing (PEP 668)")
        else
            VOICE_READY=false
            VOICE_REASONS+=("no pip available")
        fi
        # Check Kokoro-82M model
        if [[ ! -f "$VOICE_DIR/kokoro-v0_19.onnx" ]]; then
            echo "      ℹ️  Kokoro-82M model not found — download from https://github.com/thewh1tespider/kokoro-onnx"
            echo "      ℹ️  Place kokoro-v0_19.onnx + voices/ in $VOICE_DIR/"
            VOICE_READY=false
            VOICE_REASONS+=("Kokoro model missing")
        else
            echo "      ✅ Kokoro-82M model present"
        fi
        if [[ "$VOICE_READY" == true ]]; then
            echo "      ✅ Voice pipeline configured (Kokoro-82M TTS + parakeet-rs ASR + Silero VAD + OpenWakeWord)"
        else
            echo "      ⚠️  Voice pipeline NOT READY: ${VOICE_REASONS[*]} — voice features disabled until resolved"
            record_warn "Voice pipeline not ready: ${VOICE_REASONS[*]}"
        fi
    fi
else
    echo "    ℹ️  Voice pipeline upgrade skipped (ENABLE_VOICE_PIPELINE_UPGRADE=false)"
fi

# --- Ollama model pull: single hardware-matched pull (deduplicated), report failure ---
if [[ -z "${OLLAMA_MODEL:-}" || "${OLLAMA_MODEL}" == "auto" ]]; then
    FINAL_OLLAMA_MODEL="$CELINA_MODEL"
else
    FINAL_OLLAMA_MODEL="$OLLAMA_MODEL"
fi

if [[ "$DRY_RUN" == "1" ]]; then
    echo "  [dry-run] ollama pull ${FINAL_OLLAMA_MODEL} (hardware-matched: $CELINA_MODEL)"
else
    if [[ -n "$FINAL_OLLAMA_MODEL" && "$FINAL_OLLAMA_MODEL" != "auto" ]]; then
        echo "  [real] ollama pull ${FINAL_OLLAMA_MODEL}"
        if ! ollama pull "${FINAL_OLLAMA_MODEL}" 2>&1; then
            record_warn "ollama pull $FINAL_OLLAMA_MODEL failed — Celina chat model not ready"
            echo "      ⚠️  ollama pull failed for $FINAL_OLLAMA_MODEL — install manually: ollama pull $FINAL_OLLAMA_MODEL"
        else
            # Record pulled digest for doctor.sh verification
            DIGESTS_FILE="$HOME/.config/celina/model-digests.sha256"
            ensure_private_dir "$HOME/.config/celina"
            if command -v ollama >/dev/null 2>&1; then
                DIGEST="$(ollama show "${FINAL_OLLAMA_MODEL}" 2>/dev/null | grep -i 'digest:' | awk '{print $2}' || true)"
                if [[ -n "$DIGEST" ]]; then
                    echo "${DIGEST}  ${FINAL_OLLAMA_MODEL}" | write_user_file "$DIGESTS_FILE" 600
                    echo "      ✅ Recorded model digest to $DIGESTS_FILE (0600)"
                fi
            fi
        fi
    fi
fi

# --- Celina package install (staged, verified, atomic) ---
if [[ "${DRY_RUN:-0}" == "1" ]]; then
    PYTHONPATH="$REPO_DIR/features/celina" bash "$REPO_DIR/features/celina/install.sh" --dry-run
else
    PYTHONPATH="$REPO_DIR/features/celina" bash "$REPO_DIR/features/celina/install.sh"
fi
