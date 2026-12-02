# VM run status — 2026-12-02

**Most of this matrix is NOT RUN.** The authoring environment has no virtualisation:
no `/dev/kvm`, no `qemu-system-x86_64`, no `cloud-localds`. The harness and the
runbook are delivered so the owner can run it on a machine that does.

Nothing below is a claim about an Ubuntu 26.04 (or 24.04) target. Only the row
marked PASSED was actually executed, and it is a *refusal* test that runs on the
current host.

| Scenario | Result | Evidence |
|---|---|---|
| fresh-default-8gb | **NOT RUN** | — |
| fresh-macos-only | **NOT RUN** | — |
| fresh-power-user | **NOT RUN** | — |
| reboot-and-health | **NOT RUN** | — |
| feature-enable-disable | **NOT RUN** | — |
| upgrade-from-previous-tag | **NOT RUN** | — |
| rollback-after-injected-failure | **NOT RUN** | — |
| uninstall-and-reinstall | **NOT RUN** | — |
| host-prereq-refusal | **PASSED** | `host-prereq-refusal-preflight.log` |

## Why the matrix could not run here

```
$ command -v qemu-system-x86_64 cloud-localds
(no output — both absent)
$ ls /dev/kvm
ls: cannot access '/dev/kvm': No such file or directory
```

Building a VM image, booting it, and rebooting it are exactly the operations the
charter forbids on the working machine. So no VM was booted, no installer was
run for real, and no kernel or boot setting was touched.

## What actually ran (host-prereq-refusal)

This scenario needs no VM: it asserts that an unsupported host is refused with a
clear message and zero writes. It exercises the WP1(c) gates end to end.

```
$ ./ops/vm/vm-run.sh --scenario host-prereq-refusal
  PASSED: 1   FAILED: 0

$ grep -E "GATE FAILED|NOTHING HAS BEEN CHANGED" host-prereq-refusal-preflight.log
❌ macubuntu PREFLIGHT GATE FAILED: unsupported Ubuntu version: 12
   NOTHING HAS BEEN CHANGED. Fix the above and re-run.
❌ macubuntu PREFLIGHT GATE FAILED: insufficient RAM: 4 GB detected
   NOTHING HAS BEEN CHANGED. Fix the above and re-run.
```

The sandbox reports itself as Ubuntu 12 with 4 GB RAM; both gates fired and the
stage created no files.

## How to run the rest

See `ops/vm/README.md`. Short version, on a machine with KVM:

```
sudo apt-get install -y qemu-system-x86 cloud-image-utils openssh-client
ops/vm/vm-run.sh --scenario all
```

The harness writes `matrix.txt` and one console log per scenario into this
directory. A scenario that cannot run because prerequisites are missing returns
**SKIPPED/NOT RUN (exit 2)** — it never reports a pass.
