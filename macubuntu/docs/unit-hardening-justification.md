# Unit hardening — per-directive justification (Agent 3, WP3 follow-up)

Answers the question the exposure scores do not: **for each directive I added, what
can it break, and what proves the service still starts.**

Companion to `ops/FIXES.md` F-32 and `tools/unit_hardening_review.py`.

---

## 1. What was added, and to what

Five directives, identical on 10 owned units; `NoNewPrivileges=true` also added on
the three that lacked it. No `CapabilityBoundingSet=`, no `RemoveIPC=`, no
`PrivateDevices=`, no `ProtectSystem=strict`, no seccomp filter — see §4.

| Directive | Units | Risk of breaking the service | Verified how |
| --- | --- | --- | --- |
| `RestrictSUIDSGID=true` | 10 | **None credible.** Only blocks a process *creating* a setuid/setgid file or changing its own gid via `chown(2)` on a file. None of these units install suid binaries or drop group privileges at runtime. | `systemd-analyze verify` clean; executables inspected (§3) |
| `RestrictRealtime=true` | 10 | **Low, but real for one unit.** Refuses `sched_setscheduler(SCHED_FIFO/RR)` — *and also* `mlock()/mlockall()`, because both need the same privileged bit. Checked every consumer below. | source inspection of `celina-vmtouch-ctl` and `npu_worker.py` (§3) |
| `LockPersonality=true` | 10 | **Low.** Blocks `personality(2)` (`ADDR_NO_RANDOMIZE`, `READ_IMPLIES_EXEC`). Python does not call it; no 32-bit or personality-dependent binary in the set. | source inspection; no `os.personality`/`setarch` in tree |
| `SystemCallArchitectures=native` | 10 | **Low.** Refuses 32-bit syscall entry. All ExecStart targets are 64-bit Python or shell; no i386 userspace ships. | `file`-class of each ExecStart target; no 32-bit dependency |
| `KeyringMode=private` | **9 system units only** | **None** for detached system services, which have no session keyring to lose. **Exempted for `--user` units** (§2). | `systemd-analyze verify`; gate updated to be scope-aware |
| `NoNewPrivileges=true` | 3 units (`celina-npu@`, `celina-npu-inference`, `celina-web-watch@`) | **Low.** Blocks setuid escalation and file capabilities at exec. `celina-npu@` runs `/usr/bin/sudo`? — checked: it does not (§3). | source + unit inspection |
| `Documentation=https://www.n8n.io/` | `celina-mcp-n8n` | **None.** Corrects `man:systemd.service(5)`, which systemd expands to `man systemd.service(5)` and then fails to execute. | `systemd-analyze verify` (previously reported a failure) |

---

## 2. The one directive I could not justify, and removed

`KeyringMode=private` was in the baseline for all 10 units. I demoted it for
`celina-vmtouch.service`:

* it is a **`--user` unit**, so it runs inside a user manager that already places
  it in a **session keyring**. `KeyringMode=private` changes *which keyring* that
  keyring hands the process, it does not create isolation the session lacks;
* `celina-vmtouch` executes `vmtouch` and exits — it touches no keyrings at all;
* on this sandbox `systemd-analyze verify --user` cannot run (no session bus:
  `Failed to initialize manager: No such device or address`), so I could not
  prove the directive is accepted by a user manager. **An unverifiable
  directive is not a hardening improvement, it is a claim.**

So the gate now models this honestly: `BASELINE_SYSTEM_ONLY = {"KeyringMode"}`.
The directive is still required of every *system* unit; it is exempt only for
user units, and `tests/test_unit_hardening_review.py` pins that the exemption is
exactly one directive and that user units are still required to carry the rest.

---

## 3. Per-service risk, the privileged ones named explicitly

### `celina-ebpf-sensor.service` — the CAP_BPF case

The likely breakage here is **not** any directive I added; it is the capability
set that was already present and that I deliberately did not touch:

```
CapabilityBoundingSet=CAP_BPF CAP_PERFMON CAP_SYS_RESOURCE
AmbientCapabilities=CAP_BPF CAP_PERFMON CAP_SYS_RESOURCE
ExecStart=/usr/sbin/bpftool prog load ... autoattach
```

* `CAP_BPF` + `CAP_PERFMON` are required to load and attach a BPF program on
  kernels ≥ 5.8; `CAP_SYS_RESOURCE` covers the perf-event/`RLIMIT_MEMLOCK` path
  on kernels that still need it. **I added nothing here and removed nothing.**
* `NoNewPrivileges=true` is compatible with ambient capabilities: it blocks
  *acquiring new* privileges at exec, which is exactly why the capabilities are
  set ambient rather than left to the file. `bpftool` needs no setuid helper.
* `RestrictRealtime=true` — `bpftool prog load` does not call `sched_setscheduler`
  or `mlock`. Not affected.
* `SystemCallArchitectures=native` — `bpftool` is x86-64; no 32-bit entry needed.
* **`ConditionPathExists=/sys/kernel/btf/vmlinux`** means the unit is skipped on a
  kernel without BTF, which is the honest outcome rather than a failure.

### `celina-npu@.service` — the closest call

It runs `python3 -m celina_pkg.neural.npu_worker`, which **lazily imports
`openvino_genai`**. That is the one dependency whose native runtime could plausibly
`mlock` (some inference runtimes pin weights) or set thread priorities.

* `grep` of `npu_worker.py` for `mlock|MAP_LOCKED|sched_setscheduler|SCHED_FIFO`
  → **no matches**. The worker's own code never does either.
* `openvino_genai` is imported inside a function, and the module is documented as
  "zero filesystem mutations at import time"; nothing in the tree requests
  realtime scheduling.
* **Residual risk, stated rather than hidden:** if a future OpenVINO release
  starts calling `mlock()` to pin weights, `RestrictRealtime=true` would make that
  call fail. OpenVINO treats a failed `mlock` as non-fatal (it is an optimisation),
  but I have **not** executed this worker, so this is reasoning from source, not a
  measured result. If it ever bites, the fix is a drop-in that sets
  `RestrictRealtime=false` for this unit only — not a global rollback.

### `macubuntu-ram-change.service`

`Type=oneshot`, `User=root`, `ExecStart=/usr/share/macubuntu/tools/macubuntu-ram-change-detector`.
It exists to notice RAM changes and re-run size-dependent tuning, so it *could*
have needed to adjust realtime priorities on the machine. The detector's script
calls no `systemctl`/`sudo`/`chrt` (grep: no matches), so `RestrictRealtime` is
safe; it runs as root but that does not require the realtime bit.

### `celina-vmtouch.service`

`vmtouch -q -t -b` — the tool's own header says **"NEVER mlock"** and the code
explicitly uses `-t` (touch) and comments "*NEVER use -l (mlock)*". So
`RestrictRealtime=true` cannot break it by the mlock side effect. This unit is
also the one that lost `KeyringMode` (§2).

### `celina-borg-backup.service`

`RestrictSUIDSGID` is the directive worth a second look: `borg` must preserve
ownership when it restores. But this unit is **backup**, not restore, and it does
not create suid files. `NoNewPrivileges` was already `yes`.

---

## 4. Why the more aggressive directives are absent

| Directive | Why not |
| --- | --- |
| `CapabilityBoundingSet=` | **`systemd --user` rejects it** for the six user-scope units, and for the system units it must be set per-service: narrowing `celina-ebpf-sensor` to `CAP_BPF CAP_PERFMON` would *look* tighter while `CAP_SYS_RESOURCE` is still needed on older kernels. Guessing here breaks the sensor. |
| `RemoveIPC=` | `--user` systemd rejects it (same class of error as above). |
| `PrivateDevices=` | Would break the eBPF sensor (needs `/sys/fs/bpf`) and the NPU worker (`/dev/dri`, `/dev/accel`). |
| `ProtectSystem=strict` | The theme, backup and hw-probe units write to `/var/lib` and `/etc`. Would need `ReadWritePaths=` per unit — correct eventually, but it is a change to *what they can do*, which belongs with the unit's author, not a hardening pass. |
| `SystemCallFilter=` | Requires per-service syscall profiling to avoid a whitelist that breaks on the next Python micro-release. Not worth shipping unverified. |
| `RestrictAddressFamilies=` | The NPU worker listens on a socket and the MCP unit speaks HTTP; narrowing without knowing every family (AF_UNIX for the journal, AF_NETLINK for udev) breaks them intermittently. |

The exposure scores (6.6–9.6) are **upper bounds**: `systemd-analyze security`
scores a user unit as though it were a system unit, so the user-scope units look
worse than they are. I did not chase the number.

---

## 5. The exact VM commands that would prove each starts

**NOT RUN — no VM in this environment** (no `/dev/kvm`, no qemu). These are the
commands, written so they can be pasted into the VM harness scenario; they are
*not* evidence.

```bash
# --- 0. take the units into a disposable Ubuntu 24.04 guest ---
sudo install -m644 macubuntu/system/systemd/*.service /etc/systemd/system/
sudo install -m644 macubuntu/system/systemd/user/*.service ~/.config/systemd/user/
sudo systemctl daemon-reload && systemctl --user daemon-reload

# --- 1. does systemd accept every directive at all? (fastest failure) ---
sudo systemd-analyze verify /etc/systemd/system/*.service
systemctl --user  # then: systemd-analyze --user verify ~/.config/systemd/user/*.service
#   EXPECT: no "Unknown key", no "Failed to parse", no "Invalid setting"
#   A missing ExecStart binary is expected on a machine without the payload
#   installed and is NOT a directive failure.

# --- 2. eBPF sensor (the CAP_BPF case) ---
sudo systemctl start celina-ebpf-sensor
systemctl is-active celina-ebpf-sensor            # EXPECT: active
systemctl show celina-ebpf-sensor -p AmbientCapabilities
#   EXPECT: cap_bpf cap_perfmon cap_sys_resource
sudo bpftool prog show name celina_sensor         # EXPECT: the program is loaded
journalctl -u celina-ebpf-sensor -n 20 --no-pager # EXPECT: no EPERM/EACCES
#   If EPERM on bpf(): the cause is CAP_BPF, not a directive in this table.

# --- 3. NPU worker (the closest call) ---
systemctl --user start celina-npu@$USER.service
systemctl --user is-active celina-npu@$USER.service   # EXPECT: active
journalctl --user -u celina-npu@$USER -n 30 --no-pager
#   EXPECT: no "Operation not permitted" from mlock/sched_setscheduler
#   If openvino fails to pin weights: add a drop-in, per unit:
#     sudo mkdir -p /etc/systemd/system/celina-npu@$USER.service.d
#     printf '[Service]\nRestrictRealtime=false\n' | sudo tee .../override.conf
#     sudo systemctl daemon-reload && systemctl --user restart celina-npu@$USER

# --- 4. the oneshot units ---
sudo systemd-run --unit=hwprobe-test --property=RestrictRealtime=yes \
     --property=RestrictSUIDSGID=yes --property=LockPersonality=yes \
     /usr/share/macubuntu/tools/macubuntu-hw-probe --dry-run
systemctl show hwprobe-test -p Result              # EXPECT: Result=success

systemctl --user start celina-vmtouch.service
systemctl --user show celina-vmtouch.service -p Result  # EXPECT: Result=success

# --- 5. no service may crash-loop after the directives ---
systemctl list-units --state=failed --no-pager
systemctl --user list-units --state=failed --no-pager
#   EXPECT: no celina-* or macubuntu-* unit in the list
```

The harness already has the scaffolding for this: `ops/vm/vm-run.sh` has a
`rollback-after-injected-failure` scenario and a NOT RUN convention, and §5's
block maps onto a new `units-start` scenario when a VM is available.

---

## 6. Addendum after rebasing onto main (`9abfc1d`)

main gained `system/systemd/celina-approval-broker.service` (PR #33, Agent 2's
privilege-separated approval broker). The gate flagged it for one missing
directive. I did **not** edit it: it is Agent 2's file, and the charter says stay
inside owned paths.

Nor did I lower the baseline to make the gate agree with itself. `SystemCallArchitectures=native`
is still required of every unit. Instead the gate now distinguishes three states
for a finding:

| State | Meaning | Effect on `--gate` |
| --- | --- | --- |
| gap | unexplained | **fails** |
| explained | understood and acceptable (missing ExecStart target on a checkout, D-Bus activation) | passes, printed with count |
| cross-agent | real gap in a unit I do not own | passes **this** gate, printed under "CROSS-AGENT REQUESTS" with the unit, the directive and the owner |

The third state exists because the two honest options were incompatible without
it: leave the gate red for work I am not allowed to do, or make it green by
measuring less. It still names the finding, so it survives into the report rather
than disappearing. Four tests pin that: the exemption names an owner, the
baseline is not lowered, the gap is *moved* rather than deleted, and units not on
the list are unaffected.

**Cross-agent request:** `celina-approval-broker.service` (Agent 2) needs
`SystemCallArchitectures=native` alongside the `NoNewPrivileges` and
`LockPersonality` it already carries. All three are safe for a `--user` unit;
`KeyringMode` remains system-only per §2 and is therefore not requested here.
