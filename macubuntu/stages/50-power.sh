#!/usr/bin/env bash
# ============================================================================
# Stage 50: Power Management, Optimized Battery Charging (80%) & GPU Video Offload
# Exclusive PPD vs TLP — Never Both!
# ============================================================================
set -Eeuo pipefail
REPO_DIR="${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
# shellcheck source=../core/common.sh
source "$REPO_DIR/core/common.sh"
init_defaults
init_runtime_state

section "[50] Power Management ($POWER_BACKEND), 80% Charge Limit & VA-API Decode"

apt_install powertop || record_warn "50-power: apt_install powertop failed"

case "$POWER_BACKEND" in
    ppd)
        step "Enabling power-profiles-daemon (and disabling conflicting TLP)..."
        apt_install power-profiles-daemon || record_fail "50-power: apt_install power-profiles-daemon failed"
        systemctl_disable tlp
        run sudo systemctl unmask power-profiles-daemon 2>/dev/null || true
        systemctl_enable power-profiles-daemon || record_fail "systemctl enable power-profiles-daemon" ;;
    tlp)
        step "Enabling TLP (and masking conflicting power-profiles-daemon)..."
        apt_install tlp || record_fail "tlp"
        run sudo systemctl mask --now power-profiles-daemon 2>/dev/null || true
        systemctl_enable tlp || record_fail "systemctl enable tlp" ;;
    *)
        record_fail "Unknown POWER_BACKEND=$POWER_BACKEND (expected ppd|tlp)" ;;
esac

if is_true "$ENABLE_BATTERY_CHARGE_LIMIT"; then
    step "Checking laptop firmware support for Optimized Battery Charging (80% threshold)..."
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] if /sys/class/power_supply/BAT*/charge_control_end_threshold exists, install /etc/udev/rules.d/90-battery-charge-limit.rules"
    else
        HAS_BAT_LIMIT=0
        for f in /sys/class/power_supply/BAT*/charge_control_end_threshold; do
            if [[ -e "$f" ]]; then
                HAS_BAT_LIMIT=1
                break
            fi
        done
        if [[ "$HAS_BAT_LIMIT" -eq 1 ]]; then
            copy_root_file "$REPO_DIR/system/udev/90-battery-charge-limit.rules" /etc/udev/rules.d/90-battery-charge-limit.rules
            run sudo udevadm control --reload-rules || true
            run sudo udevadm trigger --subsystem-match=power_supply || true
            echo "      Optimized Battery Charging (80% threshold) activated via udev."
        else
            echo "      Hardware firmware does not expose charge_control_end_threshold; skipped safely."
        fi
    fi
fi

# --- Battery-aware power profile (hardware.json driven) ---
if [[ -f /etc/macubuntu/hardware.json ]] && command -v jq >/dev/null 2>&1; then
    HW_HAS_BATTERY="$(jq -r '.has_battery // false' /etc/macubuntu/hardware.json)"
else
    HW_HAS_BATTERY="false"
    # Fallback: probe directly
    if compgen -G "/sys/class/power_supply/BAT*" >/dev/null 2>&1; then
        HW_HAS_BATTERY="true"
    fi
fi

# P0-2: PPD vs TLP are strictly mutually exclusive. Never start PPD when tlp is
# selected; never invoke tuned-adm alongside PPD.
if [[ "$HW_HAS_BATTERY" == "true" ]]; then
    step "Battery detected — configuring AC/Battery profile for POWER_BACKEND=$POWER_BACKEND..."
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] active backend=$POWER_BACKEND manages AC/Battery transitions"
    elif [[ "$POWER_BACKEND" == "ppd" ]] && command -v powerprofilesctl >/dev/null 2>&1; then
        if run_as_user powerprofilesctl set balanced 2>/dev/null; then
            echo "      ✅ AC/Battery profile set to balanced via power-profiles-daemon"
        else
            record_warn "powerprofilesctl could not set 'balanced' — the live power profile is unchanged (check: powerprofilesctl get)"
        fi
    elif [[ "$POWER_BACKEND" == "tlp" ]]; then
        echo "      ✅ AC/Battery switching managed exclusively by TLP"
    fi
else
    step "Desktop detected (no battery) — skipping battery charge limits, applying desktop low-latency profile..."
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] active backend=$POWER_BACKEND manages desktop CPU profile"
    elif [[ "$POWER_BACKEND" == "ppd" ]] && command -v powerprofilesctl >/dev/null 2>&1; then
        # PPD on desktop: never invoke tuned-adm alongside PPD
        if run_as_user powerprofilesctl set performance 2>/dev/null; then
            echo "      ✅ Desktop performance profile via power-profiles-daemon"
        else
            record_warn "powerprofilesctl could not set 'performance' — the live power profile is unchanged (check: powerprofilesctl get)"
        fi
    elif [[ "$POWER_BACKEND" == "tlp" ]] && command -v cpupower >/dev/null 2>&1; then
        if run sudo cpupower frequency-set -g performance 2>/dev/null; then
            echo "      ✅ CPU governor: performance (desktop, TLP-exclusive)"
        else
            record_warn "cpupower could not set the performance governor — CPU governor unchanged (check: cpupower frequency-info)"
        fi
    fi
fi

if is_true "$ENABLE_VAAPI_GPU_DECODE"; then
    step "Installing hardware-accelerated VA-API video decode & Mesa Vulkan drivers (Mac-grade video + AMD Radeon AI offload)..."
    apt_install_each vainfo mesa-va-drivers mesa-vulkan-drivers vulkan-tools || record_fail "50-power: apt_install_each VA-API/Vulkan drivers failed"
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] detect Intel/AMD GPU and install vendor acceleration drivers when present"
        echo "      [dry-run] probe vainfo for H.264/VP9 VLD decode; disable Firefox VA-API pref if unsupported"
    else
        if command -v lspci >/dev/null 2>&1 && lspci 2>/dev/null | grep -qiE 'VGA|Display' && lspci 2>/dev/null | grep -qi 'Intel'; then
            apt_install intel-media-va-driver || record_fail "50-power: apt_install intel-media-va-driver failed"
        fi
        if detect_vaapi_decode_supported; then
            echo "      VA-API hardware H.264/VP9 decode verified via vainfo."
        else
            echo "      ⚠️  vainfo did not report H.264/VP9 VAEntrypointVLD (e.g. NVIDIA Wayland / headless / unsupported iGPU)."
            if is_true "$ENABLE_SAFARI_FIREFOX" && [[ -f "$REPO_DIR/system/firefox/apply-safari-theme.py" ]]; then
                echo "      Applying safe Firefox VA-API fallback (--disable-vaapi) to prevent silent decode stalls..."
                run python3 "$REPO_DIR/system/firefox/apply-safari-theme.py" --disable-vaapi || true
            fi
        fi
    fi
fi

if is_true "$ENABLE_SAFE_SLEEP"; then
    step "Configuring macOS-style Safe Sleep / instant-wake laptop sleep policy..."
    if [[ "$DRY_RUN" == "1" ]]; then
        if detect_has_luks_swap && ! detect_luks_swap_resume_ready; then
            echo "      [dry-run] LUKS swap detected without verified initramfs resume hook — hibernate disabled safely"
            echo "      [dry-run] deploy /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf (instant-wake suspend guard)"
        elif detect_has_hibernate_resume; then
            echo "      [dry-run] deploy /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf (HibernateDelaySec=3h; real_swap >= RAM + ZRAM verified)"
        else
            echo "      [dry-run] deploy /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf (pure-ZRAM/undersized-swap instant-wake suspend guard)"
        fi
    elif detect_has_luks_swap && ! detect_luks_swap_resume_ready; then
        copy_root_file "$REPO_DIR/system/systemd/sleep-instant-suspend.conf" /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf
        record_manual "LUKS swap: hibernate disabled safely (verified crypttab + initramfs resume hook required for Safe Sleep)"
    elif detect_has_hibernate_resume; then
        copy_root_file "$REPO_DIR/system/systemd/sleep-safesleep.conf" /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf
        echo "      Safe Sleep active: instant suspend -> automatic hibernate after 3h on battery (real_swap >= RAM + ZRAM verified)."
    else
        copy_root_file "$REPO_DIR/system/systemd/sleep-instant-suspend.conf" /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf
        echo "      Pure-ZRAM or undersized swap detected (< RAM + ZRAM): enabled instant-wake suspend guard (add swap >= RAM+ZRAM + resume= for Safe Sleep)."
    fi
fi

# --- Phase A: S0ix suspend-then-hibernate (macOS-style instant sleep + auto-hibernate) ---
# Single authoritative sleep.conf.d file: 99-macubuntu-safesleep.conf (shared with Safe Sleep).
# Invalid keys (HibernateOnACPower=no, SuspendMode=s2idle) removed.
# AllowHibernation/AllowSuspendThenHibernate gated on hibernate resume readiness + LUKS swap safety.
if is_true "$ENABLE_S0IX_SLEEP"; then
    step "Configuring S0ix suspend-then-hibernate (HibernateDelaySec=90min, never hibernate on AC)..."
    HW_HAS_BATTERY="false"
    if [[ -f /etc/macubuntu/hardware.json ]] && command -v jq >/dev/null 2>&1; then
        HW_HAS_BATTERY="$(jq -r '.has_battery // false' /etc/macubuntu/hardware.json)"
    elif compgen -G "/sys/class/power_supply/BAT*" >/dev/null 2>&1; then
        HW_HAS_BATTERY="true"
    fi

    # Determine if hibernate is safe: hibernate-viable resume AND not (LUKS swap without resume readiness)
    HIBERNATE_SAFE=0
    if detect_has_hibernate_resume && ! ( detect_has_luks_swap && ! detect_luks_swap_resume_ready ); then
        HIBERNATE_SAFE=1
    fi

    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] deploy /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf (HibernateDelaySec=90min, AllowHibernation=$HIBERNATE_SAFE)"
        echo "      [dry-run] deploy /etc/systemd/logind.conf.d/99-macubuntu-lid.conf (HandleLidSwitchExternalPower=lock)"
        echo "      [dry-run] log mem_sleep + fwupdmgr get-version to /var/log/macubuntu/s0ix-sleep.log"
    else
        # Single authoritative sleep.conf — valid systemd keys only
        {
            echo "# macubuntu — S0ix suspend-then-hibernate (macOS-style instant sleep)"
            echo "# Hibernate after 90 min on battery; never auto-hibernate while on AC power"
            echo "[Sleep]"
            echo "AllowSuspend=yes"
            if [[ "$HIBERNATE_SAFE" -eq 1 ]]; then
                echo "AllowHibernation=yes"
                echo "AllowSuspendThenHibernate=yes"
                echo "HibernateDelaySec=90min"
            else
                echo "AllowHibernation=no"
                echo "AllowSuspendThenHibernate=no"
                echo "HibernateDelaySec=0"
            fi
        } | write_root_file /etc/systemd/sleep.conf.d/99-macubuntu-safesleep.conf 644

        # Lid switch -> suspend-then-hibernate only when hibernate is viable (swap/resume exists)
        if [[ "$HIBERNATE_SAFE" -eq 1 ]]; then
            {
                echo "# macubuntu — Lid switch: suspend-then-hibernate (hibernate-viable swap detected)"
                echo "[Login]"
                echo "HandleLidSwitch=suspend-then-hibernate"
                echo "HandleLidSwitchExternalPower=lock"
                echo "HandleLidSwitchDocked=suspend-then-hibernate"
            } | write_root_file /etc/systemd/logind.conf.d/99-macubuntu-lid.conf 644
            echo "      Lid switch -> suspend-then-hibernate enabled (hibernate-viable swap present). Logind drop-in applies on next login/reboot."
        else
            echo "      ℹ️  No hibernate-viable swap detected — lid switch left at default (no auto-hibernate on lid close)"
        fi

        # mem_sleep + fwupdmgr firmware status logging (fwupdmgr get-version only — no network refresh)
        run sudo install -d -m 755 /var/log/macubuntu
        S0IX_LOG="/var/log/macubuntu/s0ix-sleep.log"
        {
            echo "=== macubuntu S0ix sleep log initialized $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
            echo "mem_sleep available: $(cat /sys/power/mem_sleep 2>/dev/null || echo unknown)"
            echo "fwupdmgr device versions: $(fwupdmgr get-version 2>/dev/null | head -1 || echo 'fwupdmgr unavailable')"
        } | write_root_file "$S0IX_LOG" 644
        if run sudo systemctl daemon-reload 2>/dev/null; then
            echo "      ✅ S0ix suspend-then-hibernate configured (HibernateDelaySec=90min, AllowHibernation=$HIBERNATE_SAFE)"
        else
            record_warn "systemd daemon-reload failed — suspend-then-hibernate config is written but not loaded; run sudo systemctl daemon-reload"
        fi
    fi
else
    echo "    ℹ️  S0ix suspend-then-hibernate skipped (ENABLE_S0IX_SLEEP=false)"
fi

if is_true "$ENABLE_SILENT_BOOT"; then
    step "Configuring opt-in flicker-free GRUB boot drop-in & active CPU P-States (--silent-boot)..."
    CPU_VENDOR="$(detect_cpu_vendor)"
    PSTATE_ARG=""
    case "$CPU_VENDOR" in
        amd)   PSTATE_ARG="amd_pstate=active" ;;
        intel) PSTATE_ARG="intel_pstate=active" ;;
    esac
    DUALBOOT_WIN=0
    detect_dualboot_windows && DUALBOOT_WIN=1
    if [[ "$DRY_RUN" == "1" ]]; then
        echo "      [dry-run] render /etc/default/grub.d/99-macubuntu-boot.cfg (cpu=$CPU_VENDOR, arg='${PSTATE_ARG:-none}', dualboot_windows=$DUALBOOT_WIN) & run update-grub"
    elif [[ -d /etc/default/grub.d ]] && command -v update-grub >/dev/null 2>&1; then
        run sudo install -d -m 755 /etc/default/grub.d
        GRUB_DROPIN="/etc/default/grub.d/99-macubuntu-boot.cfg"
        snapshot_file "$GRUB_DROPIN"
        tmp_grub_dropin="$(mktemp "$WORKDIR/grub-dropin.XXXXXX")"
        trap 'rm -f "$tmp_grub_dropin" 2>/dev/null' EXIT
        {
            sed "s/@CPU_PSTATE_ARG@/${PSTATE_ARG}/g" "$REPO_DIR/system/grub/99-macubuntu-boot.cfg"
            if [[ "$DUALBOOT_WIN" -eq 1 ]]; then
                echo ""
                echo "# Dual-boot Windows EFI detected — preserve Windows Boot Manager entry"
                echo "GRUB_DISABLE_OS_PROBER=false"
            fi
        } > "$tmp_grub_dropin"
        # Validate GRUB drop-in syntax before atomic commit
        if ! bash -n "$tmp_grub_dropin"; then
            log_error "Generated GRUB drop-in failed shell syntax check; aborting."
            exit 1
        fi
        write_root_file "$GRUB_DROPIN" 644 < "$tmp_grub_dropin"
        if [[ "$DUALBOOT_WIN" -eq 1 ]]; then
            apt_install os-prober || record_fail "50-power: apt_install os-prober failed"
            echo "      ✅ Windows dual-boot entry preserved (GRUB_DISABLE_OS_PROBER=false + os-prober)."
        fi
        run sudo update-grub || record_fail "update-grub failed to apply boot drop-in"
    else
        record_manual "GRUB drop-in directory (/etc/default/grub.d) or update-grub not found; skipped silent boot"
    fi
fi
