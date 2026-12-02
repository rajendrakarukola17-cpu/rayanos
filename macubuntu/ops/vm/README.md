# Disposable-VM verification runbook (WP2)

Proves install → reboot → health → upgrade → rollback → uninstall on a throwaway
Ubuntu VM. Nothing in here runs on your working machine: the guest disk is a
qcow2 file and every destructive step happens inside the guest.

## Prerequisites (host)

```bash
sudo apt-get install -y qemu-system-x86 cloud-image-utils openssh-client
ls -l /dev/kvm            # must exist; without KVM the VM is unusably slow
free -g                   # the guest defaults to 8 GB; lower with VM_MEM=4096
```

`VM_MEM` below 8 GB will trip the installer's own RAM gate (WP1c) by design —
that is the gate working, not a harness bug. If you want to test the refusal
path instead, use `--scenario host-prereq-refusal`.

## Quick start

```bash
./ops/vm/vm-run.sh --list
./ops/vm/vm-run.sh --scenario host-prereq-refusal  # no VM needed, fast
./ops/vm/vm-run.sh --scenario fresh-default-8gb
./ops/vm/vm-run.sh --scenario all
```

Exit codes: `0` every scenario PASSED, `1` at least one FAILED, `2` skipped
because prerequisites are missing. **A skipped scenario is never a pass.**

## What each scenario does

| Scenario | Steps |
|---|---|
| `fresh-default-8gb` | dry-run (must be clean) → real install → reboot → `--verify` |
| `fresh-macos-only` | same, `--profile macos-only` (no Celina) |
| `fresh-power-user` | same, `--profile power-user` |
| `reboot-and-health` | install, then reboot twice and require `--verify` to stay green |
| `feature-enable-disable` | install, enable airdrop/airplay/iphone-mirror, disable, re-verify |
| `upgrade-from-previous-tag` | install previous tag, then `--upgrade`, keep user data |
| `rollback-after-injected-failure` | `kill -9` install.sh mid-run, then `--rollback`, reboot, `--verify` |
| `uninstall-and-reinstall` | install → `uninstall.sh` → reinstall → `--verify` |
| `host-prereq-refusal` | unsupported host must refuse with zero writes |

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `VM_DIR` | `../macubuntu-vm` | qcow2 disks, cloud-init seed, pidfiles |
| `EVIDENCE_DIR` | `docs/evidence/vm-run-<date>` | logs and `matrix.txt` |
| `IMAGE_URL` | noble cloud image | any Ubuntu 24.04+ cloud image |
| `DISK_SIZE` | `20G` | guest disk |
| `VM_MEM` | `8192` | guest RAM (MB) |
| `VM_CPUS` | `4` | guest vCPUs |
| `SSH_PORT` | `2222` | host port forwarded to guest :22 |
| `KEEP_VM` | `0` | `1` keeps disks for post-mortem inspection |

## Reading results

`matrix.txt` in the evidence directory is the source of truth:

```
scenario | result | evidence path | note
fresh-default-8gb | PASSED | .../fresh-default-8gb-console.log | install+reboot+verify
rollback-after-injected-failure | FAILED | .../rollback-console.log | system not healthy after rollback
```

Console output for each guest is captured to `<scenario>-console.log`. For a
failed scenario, boot the disk manually to inspect:

```bash
KEEP_VM=1 ./ops/vm/vm-run.sh --scenario fresh-default-8gb
qemu-system-x86_64 -machine q35,accel=kvm -m 8192 -drive file="$VM_DIR/fresh-default-8gb.qcow2",if=virtio -netdev user,id=n0 -device virtio-net-pci,netdev=n0
```

## What this harness does not prove

- **Not a hardware test.** GPU/VAAPI, TPM, Secure Boot/MOK enrollment, real
  audio hardware and actual NPU access cannot be exercised in a VM.
- **Not a performance test.** ZRAM/sched_ext behaviour is visible but not
  measured meaningfully under qemu.
- **Not a signature-provenance test.** `--verify` checks local hashes; it does
  not establish authorship. See `macubuntu-pending-work.md` P2.
- Firmware, dual-boot and LUKS-unlock flows need real hardware or a
  UEFI+TPM-emulating VM configuration that this harness does not build.

## Cleanup

```bash
rm -rf "$VM_DIR"                       # disks, seeds, keys
pkill -f 'qemu-system-x86_64.*macubuntu-vm'   # any stray guests
```
