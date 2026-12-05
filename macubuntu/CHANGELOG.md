# Changelog — `macubuntu`

All notable changes to `macubuntu` (`rayanos`) are documented in this file.
Versioning follows three explicit release tracks defined in [`../docs/RELEASE_READINESS.md`](../docs/RELEASE_READINESS.md):
- **`0.x`** — Ops layer + Installer (`macos-only` / Celina actuation disabled)
- **`1.0.0`** — Celina Core (gated on full G0–G4 closure and production approval broker)
- **Experimental** — Opt-in autonomy / GUI / Tier B Apple research (no stability guarantee)

---

## [Unreleased] — Round 2 Post-Merge & Pre-Release Verification Rerun (`RY-05`, 2026-12-05 — Verdict: `NOT RELEASE-VERIFIED`)

### Post-Merge & Pre-Release Verification Pass (`origin/main` `27b9254` → `ec2f001` & Open PRs `#138`/`#137`/`#136`/`#131`)
- **`origin/main` (`27b9254` → `ec2f001`) — ALL CORE CI WORKFLOWS GREEN:** Verified merged PRs `#121`, `#122`, `#123` (`NEW-06`/HTTP resume/`D-01`/`D-06`/`H-01..03`), `#125` (Gate 4.7 docs), `#127`/`#130` (`W-1`/`W-2`/`W-3`), `#129` (`mypy --strict`), `#132`+`#134` (`llama_server` lifecycle, `telemetry.py` B608), **`#135`** (`a78c074`: empty `CROSS_AGENT_PENDING`, exact-gap exemptions, `celina-approval-broker.service` `SystemCallArchitectures=native`, `unit_hardening_review --gate` in `celina-ci.yml`, `.coderabbit.yaml` root move + schema v2 fix, `#129` mypy regression test, `models/RY03_PINNING_RUNBOOK.md`), and **`#139`** (`ec2f001`: **`D-02` closed** via polkit-bound `/usr/local/libexec/macubuntu-remove-helper` + Codacy fail-fast SARIF).
- **Double-Run Verification (Zero Flakiness):** Full `pytest tests/` on `27b9254` (`5,528` collected tests, Python `3.11.2` `numpy==2.4.6` vs CI `3.12`): **0 failures on BOTH Run #1 and Run #2**, **48/48** acceptance tests PASS (`0 xfailed`), and ALL static/security/governance gates (`ruff`, 7-file `mypy --strict`, `bandit -ll`, 6/6 `pip-audit` 0 CVEs, `verify_layer.sh`, `unit_hardening_review --gate`, `6/6` protected hashes, `273` modules) PASS. Targeted double-run on `ec2f001` (`#135` + `#139` `D-02` + 48 acceptance tests): **97/97 PASS** on both runs.
- **Open PRs Independently Verified (Zero Merge Conflicts):**
  - **PR `#138`** (`f5a0c3f`, DRAFT, Agent 3 — **`PASS`**): Gate 4.7 connection-bound grants, UI `revoke-all`, mandatory `--expected-uid` (deny-only; `13 failed` before → `18 passed` after; all 5 core CI jobs PASS).
  - **PR `#137`** (`96ff9d8`, DRAFT — **`PASS`**): closes **`D-03`** (`apps/macubuntu-center/backend.py` `_llama_socket_path()` + `http://127.0.0.1`) & **`D-05`** (`metadata.json` repo URL; `12/12` PASS; all 5 core CI jobs PASS).
  - **PR `#136`** (`03523c6`, DRAFT, Agent 3 — **`PASS` docs-only**): G1–G4 broker design revision + task report; Phase 2 awaits Owner Decision **D6**.
  - **PR `#131`** (`7404d3d`, DRAFT — **`OBSOLETE / CLOSE`**): superseded by merged PR `#135` (`a78c074`).
- **New Residual Defect Caught on `ec2f001`:** `CelinaRouter.conversation_id` exists (`router.py:536, 550`), **but `router.py:2642, 2643, 2660, 2661`** (Gear 0a-1 `everyday_agents` & Gear 0a-2 `handle_fast_intent`) still call `self.db.add_message(...)` without `conversation_id=self.conversation_id`.

### Remaining Blockers & G4 (`NOT VERIFIED`)
- **Product, PR & Owner Items Required:** Un-draft/merge `#137`, `#138`, `#136` and close obsolete `#131` & stale Issue `#103`; fix residual `router.py:2642, 2643, 2660, 2661` `conversation_id=` scoping; deliver **`RY-06` (`OPEN`: request-ID correlation and guaranteed stage completion in pipeline events)** + `D-04` (`approvalCard.js`) + `test_voice_backend_select.py` (`onnxruntime` isolation); commit root `LICENSE` (`NEW-07`) & Owner Decision **D6**; pin `RY-03` HF SHA-256 digests on a networked host (per `models/RY03_PINNING_RUNBOOK.md`).
- **G4 (`NOT VERIFIED`):** All 8 live Ubuntu 26.04 VM / 8 GB hardware checks (`G4-1`–`G4-8`) remain mandatory before any release is marked release-verified.

---

## [4.4.0] — 2026-11-15 (Feature-Frozen Release Candidate)

### Audit Closure & Release-Gate Hardening (`0 P0`, `0 P1`, `24` Test Suites)
- **P0 Fixed — Landlock Live Kernel Execution (`celina_pkg/landlock_policy.py`, `config/policies/celina-files-office.policy.json`):** Added ELF dynamic linker directories (`/lib`, `/lib64`, `/usr/lib`, `/usr/lib64`) to `files_office_policy()` `exec_paths` (and system read-only runtime paths to `read_paths`), verified live on Linux kernel Landlock ABI 2 (inside `docs_dir` allowed; outside writes kernel-denied with `EACCES`).
- **P1 Fixed — `systemd-analyze security` Hardening (`< 5.0` Across All Services):** Hardened `ollama-hardening.conf` (**`1.1 OK`**) and all 4 `--user` units (`celina-eventd`: **`3.8 OK`**, `celina-voice`: **`3.8 OK`**, opt-in `celina-mcp-n8n`: **`4.0 OK`**, `celina`: **`4.1 OK`**) using strictly Ubuntu 26.04 userns-safe directives (zero `ProtectSystem=strict`/`ProtectHome=yes`/`RestrictNamespaces=yes`/`MemoryDenyWriteExecute=yes` on user units).
- **P1 Fixed — Fail-Closed Evidence Ledger Anchor (`celina_pkg/evidence.py`):** Added `EvidenceIntegrityError` and external `0600` anchor files (`~/.config/celina/evidence_anchors/<sha>.anchor`) verified on open and `verify_chain()`, refusing startup on ledger deletion, truncation, or tip-hash tampering, with explicit `reset_anchor(confirm=True)`.
- **P1 Fixed — `TaskGraph` Crash Recovery (`celina_pkg/planner/task_graph.py`, `celina_pkg/autonomy/engine.py`):** Added `PRAGMA wal_checkpoint(PASSIVE)` after every synchronous `TaskGraph.mark()` commit plus `TaskGraph.recover_on_startup()` invoked automatically in `AutonomyEngine.__init__` so tasks stuck in `running` after `kill -9` resume cleanly from `pending`.
- **P1 Fixed — Gear 0 Eval-Free AST Math (`celina_pkg/router.py`):** Added `_safe_math_eval()` + `try_gear0_math()` solving arithmetic (`sqrt(144)`, `what is 12 * 12?`, `2^8`) in `0` LLM tokens across both `ask()` and `route_for_autonomy()` with exponent-DoS bounds and zero `eval()`.
- **8 GB Real-Hardware Release Gate (`tools/hardware-release-gate.sh`) & v4.5 Roadmap (`docs/v4.5-roadmap.md`):** Added single-command runner for the 3 mandatory 8 GB hardware tests (model-load + `systemd-oomd`, 1-hour `celina-eventd` RSS/FD/D-Bus soak, 100-thread concurrent `memory.db` writes under active Ollama generation) and parked post-v4.4.0 architectural seams cleanly for v4.5.
- **99-Tool Final Inventory & Ecosystem Polish:** Verified **99 tools** (`60` Tier-1 + `39` Tier-2; **`92` offline-capable** / **`7` web-gated**), 11-server curated MCP catalog, 17 production capabilities, 8-layer OS kernel hardening (with `SchedExtWatchdog` + native EEVDF `scxctl stop` reversion), unified SQLite WAL hybrid memory (`memory.db`), 20/10/30/50 upgrades (Quiet Brain BM25 compilation, hybrid tiered tools, `@reliable` + `GuardLoop`, single-pass MARS reflection, 0.82 confidence gate, `autotune`), and macOS muscle-memory & Ubuntu 26.04 cross-tool contracts (`macos_glue.py`, diff-gated 10-min `celina-auto-theme.sh`, `celina-borg-backup.timer` `RandomizedDelaySec=3h`, `BackupHealthMonitor`, `gnome-sushi >= 50.0` check).

### Added
- **Celina v5 Autonomous Core (Layered on v4.4.0 without Breaking Tier A/B Firewall, Parity, or Sandbox):**
  - **Durable Autonomous TaskGraph & Tamper-Evident Evidence (`celina_pkg/schemas/autonomy_schema.sql`, `celina_pkg/planner/{tree_planner.py,task_graph.py,control_flow.py}`):** Dedicated SQLite WAL `tasks.db` (`memory.db` untouched) storing hierarchical ReAcTree task graphs (`Sequence`, `Branch`, `Loop`, `Retry` with hard bounds), SHA-256 hash-chained `evidence` rows with tamper detection, and staged overnight `proposals`.
  - **Fail-Closed Autonomy Engine, Checkpoints & Self-Healing Executor (`celina_pkg/autonomy/{engine.py,self_healing.py,checkpoint.py}`):** Background task-graph worker defaulting to safe `observe_only=True` (`CELINA_AUTONOMY_OBSERVE_ONLY=1`), fail-closed `ApprovalEngine.request_sync()` Tier-2 enforcement, SHA-256 pre-execution undo snapshots, and optional Legato GUI recovery (`CELINA_LEGATO_ENABLED=1` + VA-API preflight) with native fallback.
  - **Proactive World Model Daemon (`celina_pkg/proactive/{daemon.py,rules.json}`):** Event-driven sensor consumer (`poll_ebpf_once`, Focus/battery/memory/camera rules) restricted to a hardcoded `SAFE_PROACTIVE_ALLOWLIST` for auto-execution, automatically downgrading all non-allowlisted or Tier-2 actions to Dynamic Island suggestions.
  - **Guarded PCEC Self-Improver (`celina_pkg/learning/self_improve.py`):** Nightly failure-cluster analyzer (`celina-self-improve.timer`) generating skills/patches/rules tested inside Bubblewrap sandboxes, rejecting Tier-2 downgrades and path traversal, and staging results as `pending` human review only.
  - **D-Bus Autonomy Interface, GNOME Dynamic Island Live Status, `Super+Shift+A` & 89-Tool 7-Way Parity:** Exposes `org.macubuntu.Celina.Autonomy` (`SubmitGoal`, `GetTaskGraph`, `CancelTask`, `TaskStateChanged`) with `GetConnectionUnixUser` peer-UID verification; wires `AutonomyProxy` into `celina-island@macubuntu.org/{dbus.js,extension.js}`; registers `submit_goal` as Tier-2 tool #89 (`56` T1 + `33` T2) across all 7 registries; adds `CelinaRouter.route_for_autonomy()`, `celina autonomy --status/--submit/--cancel/--proposals` in `state_ops.py`, `Super+Shift+A` GNOME shortcut, and Ubuntu 26.04 userns-safe systemd units (`celina-autonomy.service`, `celina-proactive.service`, `celina-self-improve.{service,timer}`).
- **6 Native OS & Hardware Integration Layers (First-Class Ubuntu Citizen):**
  - **Layer 1 — `systemd` User Control-Plane Services (`system/systemd/{celina.service,celina-strict-fs.conf,celina-npu-inference.service,ollama-amd-rocm.conf}`):** Runs Celina as a proper user-session systemd daemon (`Restart=on-failure`, `NoNewPrivileges=true`, `UMask=0077`, seccomp `SystemCallFilter=@system-service`, `RestrictAddressFamilies=`) with root-only `CapabilityBoundingSet=` (`218/CAPABILITIES`) excluded and opt-in `celina-strict-fs.conf` (`ProtectSystem=strict`/`ProtectHome=read-only`/`PrivateTmp=yes`) isolated cleanly against Ubuntu 26.04 `apparmor_restrict_unprivileged_userns=1` (`status=226/NAMESPACE`) regressions.
  - **Layer 2 — Session D-Bus Nervous System (`system/dbus/org.macubuntu.Celina.{conf,service}`, `celina_pkg/dbus_service.py`):** Exposes `org.macubuntu.Celina` on the user session bus with `GetConnectionUnixUser` peer-UID verification, `GetStatus`/`GetPrivacyDots`/`SetFocusMode`/`UndoLast`/`AskPrompt` (fail-closed Tier-2 gating), and `StatusChanged`/`PrivacyDotsChanged` signals.
  - **Layer 3 — Native GNOME Shell 48/49/50 ESM Extension (`system/gnome/extensions/celina-island@macubuntu.org/`):** Registers a native top-panel Dynamic Island pill via `Main.panel.addToStatusArea`, subscribes to compositor workspace/window signals (`global.workspace_manager`, `global.display`), renders live mic/cam privacy dots and Focus Mode menu backed by `org.macubuntu.Celina` D-Bus + GSettings schema (`glib-compile-schemas --strict` verified), with leak-free `disable()` cleanup.
  - **Layer 4 — CO-RE eBPF Kernel Sensor & Optional Fail-Open LSM (`system/ebpf/{celina_sensor.bpf.c,celina-ebpf-sensor.service}`, `tools/build-ebpf.sh`, `celina_pkg/ebpf_sensor.py`):** Privilege-separated ring-buffer (`BPF_MAP_TYPE_RINGBUF`) exec/openat sensor and opt-in fail-open `lsm/socket_connect` Focus Mode hook running under isolated `CAP_BPF`/`CAP_PERFMON` while keeping Celina's Python agent 100% unprivileged, with automatic fallback to D-Bus/inotify `os_events.py` when BTF is absent.
  - **Layer 5 — Hardware Compute Offload (`celina_hardware/compute.py`, `tools/detect-compute.sh`, `celina_pkg/{config.py,net_policy.py}`):** Discovers `/dev/accel/accel*` NPUs (Intel OpenVINO / AMD XDNA) and `/dev/dri/renderD*` GPUs (NVIDIA CUDA / AMD ROCm+Vulkan / Intel Vulkan), routing NPU workloads to decoupled `celina-npu-inference.service` (`127.0.0.1:11435`, preventing Ollama `status=2` crashes) with transparent fallback to `ollama.service` (`127.0.0.1:11434`) and SSRF blocking on both ports.
  - **Layer 6 — Native Debian `.deb` Package (`tools/build-deb.sh` → `releases/macubuntu_4.4.0_all.deb`):** Standards-compliant FHS `.deb` package shipping systemd units, D-Bus session policy/activation, pre-compiled GNOME Shell extension, `/usr/share/macubuntu/`, `/usr/bin/{macubuntu-install,macubuntu-doctor,macubuntu-compute,celina-dbus}`, and safe `DEBIAN/{control,conffiles,postinst,prerm,postrm}` maintainer scripts.
- **AI-Native OS Boundaries, Secure Boot MOK, Semantic Blueprints & Evidence Ledger:**
  - **UEFI Secure Boot & MOK Enrollment (`core/detect.sh`, `tools/enroll-mok.sh`, Stages `00`/`40`/`99`, `tools/doctor.sh`):** Detects Secure Boot & DKMS MOK enrollment in Stage 00 & `--doctor`, catches `Key was rejected by service` on Stage 40 `v4l2loopback-dkms`, ships `./tools/enroll-mok.sh` (`--dry-run`, enroll, `--verify`) so users NEVER disable Secure Boot or TPM, and adds a stage-by-stage Secure Boot table in `COMPATIBILITY.md`.
  - **LUMOS-Style Semantic Blueprint Perception (`celina_pkg/semantic_blueprint.py`, `automation.py`, `computer_use.py`):** Upgrades `wayland_gui` from screenshot+OCR scraping to structured accessibility blueprints with deterministic stable element IDs (`el_<8hex>`), values, states, action affordances, and per-app caching invalidated on window changes or actuation. Skips OCR when `>= 3` native controls exist (cutting latency/tokens and pixel prompt-injection) and tags fallback OCR explicitly as `# UNTRUSTED_OCR_FALLBACK`.
  - **OS-Level Capability Manifest (`system/capabilities/celina-capabilities.json`, `celina_pkg/capabilities.py`, `system/systemd/celina-eventd.service`):** Binds all 88 Celina tools to declarative filesystem, network, D-Bus, PipeWire, and kernel boundaries enforced via Bubblewrap namespaces (`build_bwrap_command`), hardened `celina-eventd.service` (`RestrictAddressFamilies=AF_UNIX`, `RestrictSUIDSGID`, `LockPersonality`), runtime fail-closed enforcement, and an upgraded **7-way Stage 00 parity gate** (`0` Shadow-AI Tier-1 escalations, `0` credential-access tools). Inspect via `celina capabilities --audit`.
  - **Tamper-Evident Hash-Chained Agent Evidence Ledger (`celina_pkg/evidence.py`, `tools.py`, `router.py`, `state_ops.py`):** Separate append-only `~/.local/share/celina/evidence/ledger.jsonl` (`0600`) hash-chaining every Tier-2 execution (timestamp, tool, arguments hash, undo ID, redacted outcome, `/why` reasoning, capability profile). Verify & export via `celina evidence verify|list|export`.
  - **v5 Cross-Device Actuation Spec (`docs/v5-roadmap-cross-device-actuation.md`):** Documents the Hub-and-Spoke mTLS gRPC architecture planned for v5 without overclaiming single-node v4.4 capabilities.
- **Operational Trust, Disaster Recovery & Rollback (`celina_pkg/state_ops.py`, `LIMITATIONS.md`):**
  - **`celina-export` & `celina-import`:** Versioned, tamper-evident `.tar.gz` (`0600`) backup/restore of Celina's complete identity (online WAL-safe `sqlite3.Connection.backup()` of `memory.db`/`cache.db`/`spotlight_index.db`, KG, goals, trusted & quarantined skills, Astra checkpoints, undo history, and `neural-schema.json`) with `MANIFEST.json` SHA-256 verification, Tar-Slip rejection, excluded secrets by default (`--include-secrets` opt-in), `--dry-run`, and automatic pre-import safety backup.
  - **`celina undo` (`UndoJournal`):** Automatic SHA-256 pre-execution snapshots (`~/.local/share/celina/undo/`, `0700`/`0600`) for all 7 `files_office` Tier-2 mutation tools (`write_file`, `edit_file`, `move_file`, `trash_file`, `create_document`, `edit_document`, `convert_document`), tamper-verified atomic rollback (`celina undo --list`, `celina undo --last`, `celina undo <action_id>`), and `[undo: <action_id>]` handles in tool receipts.
  - **Project Astra Durable Step Checkpointing:** `computer_use.py` persists PII-redacted step checkpoints (`~/.local/share/celina/checkpoints/<task_id>.json`, `0600`) after every step and marks suspend/crash interruptions (`celina checkpoints [--show <id>]`, plus `resume_checkpoint_id`).
  - **`celina migrate [--dry-run]` & `--dry-run --upgrade` Simulation Diff:** Reports exact schema version transition, tools added/removed, Tier 1 ↔ Tier 2 promotions (enforcing fail-closed Tier-2 precedence), GNOME `extensions.lock` pin diff, and OS drop-in SHA-256 diff with zero disk writes.
  - **Locale & Accessibility Audit (`./install.sh --locale`):** Audits `at-spi2-core.mo` / `gtk40.mo` availability for the user's locale in Stage 00, warns explicitly about the Ubuntu 24.04/26.04 missing `.mo` gap, and hardens `automation.py` to resolve canonical AT-SPI2 Role enums (`Atspi.role_get_name`).
  - **Public Boundaries Contract (`LIMITATIONS.md`):** Plain-language documentation of ECID/SEP hardware ceilings, iMessage Mac/VM requirement, True Tone sensor limits, AWDL Wi-Fi chipsets, AirPlay 2 fragility, and Tier B disposable Apple ID rules.
- **Supply-Chain Completion:**
  - Pinned `dadoum/anisette-v3-server` multi-arch OCI manifest index digest (`sha256:d551c75454bcbee68dc262d4247d5f87fa309dfc8f2125644d333c648596e3c7`) in `system/download-locks.sha256` & `tools/experimental-deep-stack.sh`.
  - Added immutable GNOME Shell extension version lockfile (`system/gnome/extensions.lock` covering GNOME 48/49/50) enforced by `install_ext()` in `core/common.sh`.
  - Recorded pulled Ollama model SHA-256 digests in `~/.config/celina/model-digests.sha256` (`0600`) with `./install.sh --verify-models` verification in Stage 99.
- **Diagnostics, Concurrency & Multi-User Controls:**
  - Added read-only fast-path `./install.sh --doctor` (`tools/doctor.sh`) checking 16 real-world failure modes with copy-pasteable fixes (zero sudo/writes).
  - Added `flock -n` install concurrency lock, structured JSONL + `systemd-cat` stage telemetry (`emit_stage_event`), multi-user detection warnings, `--system-only` / `--user-only` split flags, `--upgrade`, `--replace-swap` (preserving existing disk swap by default), and opt-in `--accessibility` (`orca` + `kmag` + `at-spi2-core`).
- **Platform Edge Cases & Celina Resilience:**
  - Added X11 session detection notice in Stage 00, LUKS swap crypttab + initramfs resume verification (`detect_luks_swap_resume_ready`) in Stage 50, and dual-boot Windows `GRUB_DISABLE_OS_PROBER=false` preservation (`detect_dualboot_windows`).
  - Added `PRAGMA busy_timeout=5000;` + `RLock` thread safety to `SpotlightIndex`, per-tool `ToolCircuitBreaker` (3 consecutive errors → 60s cooldown) in `tools.py`, and Suite 8 (`tests/test_soak_and_concurrency.py`) with 4-thread SQLite WAL stress + accelerated FD/memory soak tests.
- **Hard Pre-Flight Security Gate (`stages/00-preflight.sh`, `install.sh`):** Runs a zero-side-effect 6-way 88-tool parity verification (schemas = handlers = config = disk policy = domains = `approval.TOOL_RISK_MAP`) and locks all 7 `files_office` mutation tools to Tier-2 approval before Stage 10 can execute. Stage 00 failures abort unconditionally even under `--continue-on-error`.
- **Pinned PyPI Dependencies & Hash-Lock Support:** Added `features/celina/requirements.txt`, `features/celina/requirements-optional.txt`, and `tools/requirements-tier-b.txt` with automatic `pip install --require-hashes -r *.lock` enforcement whenever an ABI-specific `requirements.lock` is generated.
- **Tier B Experimental Apple Protocol Research Sandbox (`ARCHITECTURE.md`, `tools/experimental-deep-stack.sh`):** Strictly isolated `0700` opt-in research workspace (`~/.local/share/celina/apple-research`, never invoked by `install.sh`), pinning live PGP/SSH-verified commits for `seemoo-lab/owl`, `seemoo-lab/opendrop`, and `malmeloo/FindMy.py` in `system/download-locks.sha256`, enforcing localhost-only Anisette (`127.0.0.1:6969:6969`), opt-in non-impersonating local lab keys (`--generate-test-keys`), and a hard pre-flight GNOME Keyring guardrail blocking execution when primary Apple/iCloud tokens are detected.
- **7 OS-Level macOS Parity Layers:** Persistent `/dev/video10` `v4l2loopback` Continuity Camera, `systemd-resolved` `MulticastDNS=no` Avahi fix, WirePlumber 0.5+ AirPods AAC/LDAC/SBC-XQ & PipeWire 44.1/48/96 kHz clock, MacBook trackpad & Mutter window physics, hardware-aware Safe Sleep (`real_swap >= RAM + ZRAM` invariant) + opt-in `--silent-boot`, Btrfs `grub-btrfs` APFS-style snapshot detection, and live `os_events.get_os_parity_health()` telemetry.
- **Documentation & Release Engineering:** Added `COMPATIBILITY.md` (GPU/VA-API, laptop 80% battery sysfs, 8 GB ZRAM/OOM, iOS 16–18 BLE ANCS, AirPlay 2 caveats, Wayland clipboard, Tier B Wi-Fi chipsets), `docs/imessage-safe-path.md` (BlueBubbles bridge vs. Tier B), ECID/SEP hardware ceiling notes in `ARCHITECTURE.md`, and deterministic release packager `tools/build-release.sh` (`macubuntu-v4.4.0.tar.gz` + `SHA256SUMS`).

### Hardened
- **8 GB OOM & Daemon Resilience:** Set `OOMScoreAdjust=-300` + `MemoryHigh=96M` / `MemoryMax=384M` on `celina-eventd.service` (headroom for Systemd Crash Doctor journal analysis) and `OOMScoreAdjust=300` + `ManagedOOMMemoryPressure=kill` on `ollama-8gb-ram.conf` so an oversized 4B+ model spike reaps Ollama cleanly instead of killing GNOME Shell.
- **Hibernate + ZRAM Swap Invariant (`core/detect.sh`, `stages/50-power.sh`):** Added `check_hibernate_swap_capacity_kb` ensuring `HibernateDelaySec=3h` is enabled only when `real_swap_kb >= ram_kb + zram_kb`.
- **Firefox VA-API Hardware Fallback (`system/firefox/apply-safari-theme.py`, `stages/50-power.sh`, `stages/99-verify.sh`):** Added `vainfo` H.264/VP9 VLD detection (`detect_vaapi_decode_supported`) with automatic `--disable-vaapi` fallback when hardware VA-API decode profiles are missing.
- **AirPlay 2 Handshake Diagnostics (`celina_pkg/continuity.py`):** Added `check_airplay_handshake_health()` to surface recent `uxplay-user.service` / `shairport-sync-user.service` pair-verify/FairPlay handshake warnings in `get_continuity_status()`.
- **Extended AST Static Security Hygiene (`tests/test_installer_dryrun_rollback.py`, `config.py`):** Enforces 0 bare `except:`, 0 `BaseException`/`SystemExit` catches, 0 `shell=True`, 0 untimed or `timeout=None` `subprocess` calls across all 34 Python modules, and 0 broad `except Exception: pass` across all 6 security-critical modules.

### Core Celina v4.4 Intelligence (88 Tools / 8 Domains)
- Hybrid Semantic & Embedding Engine (`embeddings.py`, `float16` BLOBs + RRF k=60 across Memory, 88-tool Semantic Router, Language-Partitioned Paraphrase Cache, and Hybrid CoreSpotlight).
- Ebbinghaus temporal memory decay & KG functional-predicate contradiction resolution, 0-token `prepare_meeting_context`, offline PipeWire loopback meeting transcription (`transcribe_system_audio`), self-verifying `bwrap` Python sandbox, Systemd Crash Doctor, UDisks2 USB Guard, Secret Service Vault check, and MIME default app manager.

---

## Minor-Version Upgrade Procedures (Safe, Auditable & Idempotent)

Before any upgrade, back up Celina's state independently of OS snapshots:
```bash
celina-export ~/celina-pre-upgrade.tar.gz
./install.sh --dry-run --upgrade    # apt --simulate style diff (0 disk writes)
```

### Upgrading from `v4.3` → `v4.4`
1. **Preview the Exact Diff (Zero Writes):**
   - Run `./install.sh --dry-run --upgrade` to inspect:
     - `celina migrate --dry-run` (schema `4.3 -> 4.4`, newly registered tools, and promotion of all 7 `files_office` mutation tools to Tier-2 approval),
     - Pinned GNOME extension versions in `system/gnome/extensions.lock` vs. currently installed versions,
     - OS config drop-ins (`NEW` / `MODIFIED` / `unchanged`).
2. **Apply In-Place:**
   - Run `./install.sh --upgrade` (or `./install.sh --profile default-8gb`).
   - **SQLite Schemas:** `memory.db`, `cache.db`, and `spotlight_index.db` run non-destructive `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE` migrations automatically via `celina migrate` (enabling WAL + `busy_timeout=5000`, `doc_chunks`, `float16` embeddings, and `lang_prefix`) without wiping memories, KG triples, or goals.
   - **Celina Tools & Tiers:** `celina migrate` merges new v4.4 tools/domains into `~/.config/celina/neural-schema.json`, enforces fail-closed Tier-2 precedence (removing promoted tools from `tier1_auto_tools`), and preserves custom persona names, nicknames, secrets (`~/.config/celina/env`), IoT allowlists, and trusted/quarantined skills.
   - **GNOME Extensions:** `install_ext()` replaces unpinned copies of the 8 managed extensions with the exact GNOME 48/49/50 pinned `version_tag` in `system/gnome/extensions.lock`; unrelated user-installed GNOME extensions coexist untouched.
3. **Post-Upgrade Verification:**
   ```bash
   ./install.sh --doctor
   ./install.sh --locale
   ./install.sh --verify
   ```

### Upgrading from `v4.2` → `v4.3` (or `v4.2` → `v4.4` Direct)
1. **State Backup:** Run `celina-export` (if v4.4 tools are present) or archive `~/.local/share/celina` and `~/.config/celina`.
2. **Legacy JSON Graph Migration:** Existing `semantic_memory.json` files from v4.2 are preserved alongside the upgraded SQLite `memory.db` (FTS5 + Ebbinghaus temporal decay + KG).
3. **Direct Jump Supported:** You do not need to install v4.3 first—running `./install.sh --upgrade` from v4.2 jumps directly to v4.4 and migrates `neural-schema.json` + all 3 SQLite DBs in one idempotent pass.


