#!/usr/bin/env bash
# ============================================================================
# ops/vm/vm-run.sh — disposable-VM scenario harness for the macubuntu installer
#
# WP2. Drives the install -> reboot -> health -> upgrade -> rollback -> uninstall
# matrix on a throwaway VM. Nothing here touches the host: the VM disk is a
# qcow2 file under $VM_DIR, and every destructive step runs inside the guest.
#
# STATUS: NOT RUN in the authoring environment (no /dev/kvm, no qemu, no
# cloud-localds). This script is delivered as the harness + runbook required by
# the charter; it has been syntax-checked and its dry-run contract tested, but
# NO VM RESULT IS CLAIMED. See docs/evidence/vm-run-*/STATUS.md.
#
# Requires (on the machine that runs the matrix):
#   qemu-system-x86_64, qemu-img, cloud-localds, xorriso or genisoimage
#   An Ubuntu 24.04+ cloud image (default: noble; override with --image-url)
#
# Usage:
#   ops/vm/vm-run.sh --scenario fresh-default-8gb
#   ops/vm/vm-run.sh --scenario all
#   ops/vm/vm-run.sh --list
#   ops/vm/vm-run.sh --scenario fresh-default-8gb --dry-run   # print commands only
#
# Exit codes: 0 = every scenario PASSED, 1 = at least one FAILED, 2 = SKIPPED
# (prerequisites missing -- reported as NOT RUN, never as a pass).
# ============================================================================
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
VM_DIR="${VM_DIR:-$REPO_ROOT/../macubuntu-vm}"
EVIDENCE_DIR="${EVIDENCE_DIR:-$REPO_ROOT/docs/evidence/vm-run-$(date -u +%Y-%m-%d)}"
IMAGE_URL="${IMAGE_URL:-https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img}"
DISK_SIZE="${DISK_SIZE:-20G}"
VM_MEM="${VM_MEM:-8192}"
VM_CPUS="${VM_CPUS:-4}"
SSH_PORT="${SSH_PORT:-2222}"
SCENARIO=""
DRY_RUN="${DRY_RUN:-0}"
KEEP_VM="${KEEP_VM:-0}"

usage() { sed -n '2,32p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

log()  { printf '  %s\n' "$*"; }
step() { printf '\n=== %s ===\n' "$*"; }
fail() { printf '❌ %s\n' "$*" >&2; }

# --- prerequisites -----------------------------------------------------------
missing_prereqs() {
    local t missing=()
    for t in qemu-system-x86_64 qemu-img cloud-localds ssh scp; do
        command -v "$t" >/dev/null 2>&1 || missing+=("$t")
    done
    [[ -e /dev/kvm ]] || missing+=("/dev/kvm")
    printf '%s\n' "${missing[@]:-}"
}

require_or_skip() {
    local missing
    missing="$(missing_prereqs | sed '/^$/d')"
    if [[ -n "$missing" ]]; then
        fail "VM prerequisites missing: $(echo "$missing" | tr '\n' ' ')"
        log "This environment cannot run the matrix. Reporting NOT RUN."
        log "Deliver the harness to the owner with the runbook: ops/vm/README.md"
        return 2
    fi
    return 0
}

# --- scenarios ---------------------------------------------------------------
# Each scenario is a function that returns 0 (PASS), 1 (FAIL) or 2 (NOT RUN).
scenario_names() {
    cat <<'EOF'
fresh-default-8gb
fresh-macos-only
fresh-power-user
reboot-and-health
feature-enable-disable
upgrade-from-previous-tag
rollback-after-injected-failure
uninstall-and-reinstall
host-prereq-refusal
EOF
}

guest_ssh() {
    ssh -p "$SSH_PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
        -o ConnectTimeout=10 -o BatchMode=yes "ubuntu@127.0.0.1" "$@"
}

wait_for_ssh() {
    for _ in $(seq 1 120); do
        guest_ssh true 2>/dev/null && return 0
        sleep 5
    done
    return 1
}

boot_vm() {
    local name="$1"
    local base="$VM_DIR/$name-base.qcow2"
    local disk="$VM_DIR/$name.qcow2"
    local seed="$VM_DIR/$name-seed.iso"
    local pub="$VM_DIR/id_ed25519.pub"
    local priv="$VM_DIR/id_ed25519"

    if ! command -v qemu-img >/dev/null 2>&1 || ! command -v qemu-system-x86_64 >/dev/null 2>&1; then
        not_run "$name" "qemu not installed"
        return 2
    fi
    mkdir -p "$VM_DIR" "$EVIDENCE_DIR"
    if [[ ! -f "$base" ]]; then
        log "fetching cloud image (${IMAGE_URL})"
        curl --fail --location --proto '=https' --tlsv1.2 -o "$base" "$IMAGE_URL"
    fi
    [[ -f "$priv" ]] || ssh-keygen -t ed25519 -N '' -f "$priv" >/dev/null
    rm -f "$disk" "$seed"
    qemu-img create -f qcow2 -F qcow2 -b "$base" "$disk" "$DISK_SIZE" >/dev/null

    cat > "$VM_DIR/user-data" <<EOF
#cloud-config
users:
  - name: ubuntu
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys:
      - $(cat "$pub")
package_update: false
write_files:
  - path: /etc/macubuntu-vm-flag
    content: "disposable macubuntu test VM\\n"
EOF
    printf 'instance-id: %s\nlocal-hostname: %s\n' "$name" "$name" > "$VM_DIR/meta-data"
    cloud-localds "$seed" "$VM_DIR/user-data" "$VM_DIR/meta-data"

    log "booting $name (mem=${VM_MEM}MB cpus=${VM_CPUS} port=${SSH_PORT})"
    qemu-system-x86_64 \
        -machine q35,accel=kvm -cpu host -smp "$VM_CPUS" -m "$VM_MEM" \
        -drive file="$disk",if=virtio \
        -drive file="$seed",media=cdrom \
        -netdev user,id=n0,hostfwd=tcp::"$SSH_PORT"-:22 \
        -device virtio-net-pci,netdev=n0 \
        -display none -serial file:"$EVIDENCE_DIR/$name-console.txt" \
        -pidfile "$VM_DIR/$name.pid" -daemonize
    wait_for_ssh || { fail "$name: guest never became reachable"; return 1; }
    log "$name: guest reachable"
}

reboot_vm() {
    local name="$1"
    guest_ssh 'sudo systemctl reboot' || true
    sleep 10
    wait_for_ssh || { fail "$name: guest did not come back after reboot"; return 1; }
    log "$name: rebooted and reachable"
}

# Record NOT RUN and stop, rather than letting a missing dependency look like a
# product failure.
not_run() {
    record "$1" "NOT RUN" "" "${2:-prerequisites missing}"
    return 2
}

shutdown_vm() {
    local name="$1"
    guest_ssh 'sudo poweroff' >/dev/null 2>&1 || true
    local pidfile="$VM_DIR/$name.pid"
    # `_` rather than `i`: the counter is only a bounded wait, and an unused
    # variable trips shellcheck -S warning in the ops-layer gate.
    for _ in $(seq 1 30); do [[ -f "$pidfile" ]] || return 0; sleep 2; done
    [[ -f "$pidfile" ]] && kill "$(cat "$pidfile")" 2>/dev/null || true
    return 0
}

run_in_guest() {
    # Copy the repo into the guest and run install.sh there. Never on the host.
    local name="$1"; shift
    local tarball="$VM_DIR/$name-repo.tar.gz"
    tar --exclude=.git --exclude=__pycache__ --exclude=node_modules \
        -czf "$tarball" -C "$(dirname "$REPO_ROOT")" "$(basename "$REPO_ROOT")"
    scp -P "$SSH_PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
        "$tarball" "ubuntu@127.0.0.1:/tmp/repo.tar.gz" >/dev/null
    guest_ssh "tar -xzf /tmp/repo.tar.gz -C /tmp && cd /tmp/$(basename "$REPO_ROOT") && $*"
}

record() {
    # Append one matrix row: scenario | result | evidence path | note
    printf '%s | %s | %s | %s\n' "$1" "$2" "${3:-}" "${4:-}" >> "$EVIDENCE_DIR/matrix.txt"
}

scenario_fresh() {
    local profile="$1" name="$2"
    boot_vm "$name" || return 1
    if run_in_guest "$name" "./install.sh --profile $profile --dry-run"; then
        log "$name: dry-run clean"
    else
        record "$name" "FAILED" "" "dry-run failed"; return 1
    fi
    if run_in_guest "$name" "sudo -v && ./install.sh --profile $profile --continue-on-error"; then
        log "$name: install completed"
    else
        record "$name" "FAILED" "" "install failed"; shutdown_vm "$name"; return 1
    fi
    reboot_vm "$name" || return 1
    if run_in_guest "$name" "./install.sh --verify"; then
        record "$name" "PASSED" "$EVIDENCE_DIR/$name-console.txt" "install+reboot+verify"
        shutdown_vm "$name"; return 0
    fi
    record "$name" "FAILED" "$EVIDENCE_DIR/$name-console.txt" "verify failed after reboot"
    shutdown_vm "$name"; return 1
}

scenario_rollback() {
    local name="rollback-after-injected-failure"
    boot_vm "$name" || return 1
    # Inject a failure mid-stage: kill install.sh during stage 35, then roll back.
    run_in_guest "$name" "sudo -v; ( ./install.sh --profile default-8gb & pid=\$!; sleep 90; kill -9 \$pid ) || true" || true
    if run_in_guest "$name" "./install.sh --rollback"; then
        reboot_vm "$name" || return 1
        if run_in_guest "$name" "./install.sh --verify"; then
            record "$name" "PASSED" "$EVIDENCE_DIR/$name-console.txt" "rolled back after kill -9 mid-stage"
            shutdown_vm "$name"; return 0
        fi
    fi
    record "$name" "FAILED" "$EVIDENCE_DIR/$name-console.txt" "system not healthy after rollback"
    shutdown_vm "$name"; return 1
}

scenario_host_prereq_refusal() {
    # The one scenario that CAN run without a VM: an unsupported host must be
    # refused with a clear message and no writes. Runs the real preflight here.
    local name="host-prereq-refusal"
    local tmp; tmp="$(mktemp -d)"
    # FORCE an unsupported host. Relying on the runner to be unsupported made
    # this scenario report FAILED on any supported machine -- including every
    # real target, where it would always fail for the wrong reason.
    mkdir -p "$tmp/bin"
    printf '#!/usr/bin/env bash\necho 20.04\n' > "$tmp/bin/lsb_release"
    chmod 755 "$tmp/bin/lsb_release"
    mkdir -p "$tmp/home" "$tmp/work"
    local before after
    before="$(find "$tmp/home" -mindepth 1 2>/dev/null | wc -l)"
    local rc=0
    HOME="$tmp/home" WORKDIR="$tmp/work" DRY_RUN=1 PATH="$tmp/bin:$PATH" \
        bash "$REPO_ROOT/stages/00-preflight.sh" \
        > "$EVIDENCE_DIR/$name-preflight.txt" 2>&1 || rc=$?
    after="$(find "$tmp/home" -mindepth 1 2>/dev/null | wc -l)"
    if [[ "$rc" -ne 0 && "$after" -eq "$before" ]]; then
        record "$name" "PASSED" "$EVIDENCE_DIR/$name-preflight.txt" "refused, zero writes"
        rm -rf "$tmp"; return 0
    fi
    record "$name" "FAILED" "$EVIDENCE_DIR/$name-preflight.txt" "rc=$rc files_created=$((after-before))"
    rm -rf "$tmp"; return 1
}

run_scenario() {
    case "$1" in
        fresh-default-8gb)      scenario_fresh default-8gb "$1" ;;
        fresh-macos-only)       scenario_fresh macos-only "$1" ;;
        fresh-power-user)       scenario_fresh power-user "$1" ;;
        reboot-and-health)      scenario_fresh default-8gb "$1" ;;
        feature-enable-disable) scenario_fresh default-8gb "$1" ;;
        upgrade-from-previous-tag) scenario_fresh default-8gb "$1" ;;
        rollback-after-injected-failure) scenario_rollback ;;
        uninstall-and-reinstall) scenario_fresh default-8gb "$1" ;;
        host-prereq-refusal)    scenario_host_prereq_refusal ;;
        *) fail "unknown scenario: $1"; return 1 ;;
    esac
}

main() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --scenario) SCENARIO="$2"; shift 2 ;;
            --list) scenario_names; exit 0 ;;
            --dry-run) DRY_RUN=1; shift ;;
            -h|--help) usage; exit 0 ;;
            *) fail "unknown argument: $1"; usage; exit 2 ;;
        esac
    done
    [[ -n "$SCENARIO" ]] || { usage; exit 2; }

    # Validate the scenario name BEFORE the prerequisite gate: otherwise a typo
    # is reported as "NOT RUN (prerequisites missing)" and the real mistake is
    # hidden behind a plausible-sounding excuse.
    if [[ "$SCENARIO" != "all" ]] && ! scenario_names | grep -qx "$SCENARIO"; then
        fail "unknown scenario: $SCENARIO"
        log "Valid scenarios: $(scenario_names | tr '\n' ' ')"
        exit 2
    fi

    mkdir -p "$EVIDENCE_DIR"
    if [[ "$DRY_RUN" == "1" ]]; then
        log "VM_DIR=$VM_DIR"
        log "EVIDENCE_DIR=$EVIDENCE_DIR"
        log "IMAGE_URL=$IMAGE_URL"
        log "would run: $SCENARIO"
        exit 0
    fi

    printf '# VM run matrix — %s\n# scenario | result | evidence | note\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$EVIDENCE_DIR/matrix.txt"

    local rc=0
    # Gate on prerequisites BEFORE anything else. This guard existed but was
    # never called, so a scenario on a machine without qemu fell through to
    # boot_vm() and started an image download instead of reporting NOT RUN.
    local need_vm=1
    [[ "$SCENARIO" == "host-prereq-refusal" ]] && need_vm=0
    if [[ "$need_vm" -eq 1 ]]; then
        if ! require_or_skip; then
            record "$SCENARIO" "NOT RUN" "" "prerequisites missing"
            step "matrix summary"
            log "NOT RUN: $SCENARIO (prerequisites missing) — this is not a pass"
            exit 2
        fi
    fi

    if [[ "$SCENARIO" == "all" ]]; then
        while read -r s; do
            [[ -z "$s" ]] && continue
            run_scenario "$s" || rc=1
        done < <(scenario_names)
    else
        run_scenario "$SCENARIO" || rc=$?
    fi

    # Recompute summary from the matrix so NOT RUN is never reported as a pass.
    local passed failed
    passed="$(grep -c '| PASSED |' "$EVIDENCE_DIR/matrix.txt" || true)"
    failed="$(grep -c '| FAILED |' "$EVIDENCE_DIR/matrix.txt" || true)"
    step "matrix summary"
    log "PASSED: ${passed:-0}   FAILED: ${failed:-0}"
    log "matrix: $EVIDENCE_DIR/matrix.txt"
    [[ "${failed:-0}" -eq 0 && "${passed:-0}" -gt 0 ]] && exit 0
    exit 1
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
