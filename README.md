# rayanos (`macubuntu`)

An Ubuntu desktop customization, continuity, and local-first AI assistant (**Celina**) repository rooted in [`macubuntu/`](macubuntu/).

> **Current Release Verdict (2026-12-07, Post-Merge on `66eb457` — PRs `#155` `d13aeaa` + `#156` `8726258` + `#154` `c4e9569` + `#157` `7e7645e` + `#158` `a77caae` + `#163` `66eb457` merged, `0f676a1`→`66eb457` chain green, `origin/main` `66eb45707fdd4ec2ab0021e836e0d0f87a11afc6`):** **`NOT RELEASE-VERIFIED`** — **NO-GO for `0.1.0-rc1` and `1.0.0` GA.** **LICENSE FIXED W0-01** (root Apache-2.0 + extension GPL-2.0-or-later, provenance NOT ESTABLISHED `14e28d9`); **L0/SQLite/clear-chat/GNOME/autonomy/RY-06/D-04/D6 FIXED CI-verified MERGED** (`66eb457` `47834559008`/`091`/`59144` `success`/`in_progress`, `a77caae` `47696879277`/`300`/`268`/`280` `success` + `8726258` `0320e71` + `c4e9569` `47681462624` `success`; `5,767 passed / 0 failed` with `requirements-ci.txt` on PATH — R3-07 closed per #163); all core `main` CI green except `macubuntu Security` `in_progress` (was `success` on `a77caae`). **Release still blocked on:** (1) **`RY-03` 32 unpinned models** (`models/pins.proposed.json` `BLOCKED`, runbook `models/RY03_PINNING_RUNBOOK.md`, no `--allow-unpinned`), and (2) **G4 Ubuntu 26.04 VM + 8 GB hardware** (live GNOME 46–49 + live D-04 foreign-UID + live systemd socket activation — see `docs/RC1_RELEASE_CHECKLIST.md` + `docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`); `_trusted_issuer_available() == False` stays fail-closed (W0-02/W0-03 code MERGED `66eb457`, live host pending G4). See `docs/STATUS.md` §§1–4 + `docs/RELEASE_READINESS.md` for gates, `docs/BASELINE_792FEB9.md` baseline, `docs/RC1_RELEASE_CHECKLIST.md` owner steps.
> **Verified evidence (`792feb9` → `bde26a5` → `ac863c2` combined):** `pip-audit` clean across all 6/6 `requirements*.txt` files (0 CVEs), 6/6 protected hashes OK, `unit_hardening_review --gate` enforced in CI, `D-01`/`D-02`/`D-03`/`D-05`/`D-06`/`H-01..03`/`A3-01,03,05`/`W-1,2,3`/`NEW-06` merged on `main` (`bde26a5`), and full PR verdicts + #138 review-prompt on `b31a95d` (100-way, race, audit, UID, binding, *ui_ready*, 20×) + combined `ac863c2` + D-04 GNOME 46-49 degraded-not-broken analysis + coverage table published in **[`docs/STATUS.md`](docs/STATUS.md)**, **[`docs/RELEASE_READINESS.md`](docs/RELEASE_READINESS.md)**, **[`docs/BASELINE_792FEB9.md`](docs/BASELINE_792FEB9.md)**, and **[`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md)** (all local counts sandbox Python 3.11, `numpy==2.4.6`, no `onnxruntime`; authoritative CI 3.12).

---

## Honest Feature Matrix

Every capability below is classified strictly as **`Stable`**, **`Experimental (off by default)`**, or **`Not available`**, backed by real verification evidence at `origin/main` commit `bde26a5`.

| Capability | Status | Evidence / Notes |
| --- | --- | --- |
| **Ops layer verification (`verify_layer.sh`, `preflight.sh`, `check_deps.py`, `rollback.sh`)** | **Stable** (CI-verified on Ubuntu 24.04; bare-metal Ubuntu 26.04 `NOT VERIFIED`) | CI [`ops-layer`](.github/workflows/ops-layer.yml) `install / rollback / health layer` **SUCCESS** on `f8c724b`; `classify_modules.py --check` (**273 modules**) & `verify_layer.sh` pass. |
| **Installer dry-run, input validation & rollback (`install.sh --dry-run`, `uninstall.sh --dry-run`)** | **Stable** (dry-run/CLI fully verified; live Ubuntu 26.04 install `NOT VERIFIED`) | All malformed/empty `--profile`, unmatched `--only`, and shell-metacharacter rejections exit 2 on `f8c724b`. |
| **macOS desktop theming & continuity (`--profile macos-only`, LocalSend, GSConnect, UxPlay, Shairport-Sync)** | **Stable** (installer scripts & pinned lockfiles verified; live desktop/hardware `NOT VERIFIED` in CI) | Pinned SHAs in [`macubuntu/system/download-locks.sha256`](macubuntu/system/download-locks.sha256). Hardware AirPlay/ANCS/VA-API require a real Ubuntu desktop host. |
| **Celina Core — read-only, offline tools, hybrid memory, evidence ledger, v4.4→v4.5 DB migration** | **Stable** (unit/acceptance verified; Python >= 3.12 required) | `ruff check`/`format` (`283` files), 7-file `mypy --strict`, `bandit -ll` (`0` Medium/High), `unit_hardening_review --gate`, and 6/6 `pip-audit` (`0` CVEs) ALL PASS on `bde26a5` (sandbox Python 3.11, `numpy==2.4.6`, no `onnxruntime`; authoritative CI 3.12); `router.py:2642, 2643, 2660, 2661` — fixed in `#141` (`c2c87d0`), unmerged — CLOSED only after merge verifying SHA, missing `LICENSE` (`NEW-07`), **`RY-06` `PARTIAL`**, and **`D-04` `OPEN` — degraded not broken on GNOME 46-49 (see §2D)** tracked in [`docs/STATUS.md`](docs/STATUS.md) §2D/§4. |
| **Celina Tier-2 Actuation (file writes, shell/sandbox execution, messaging, webhooks, GUI clicks)** | **Experimental (off by default — fail-closed without live broker daemon)** | HMAC issuer-bound tokens + `approval_broker_daemon.py` (`celina-approval-broker.service`) verified in unit/red-team tests (`37/37` pass). Remains fail-closed when the broker daemon is absent/down; live systemd/socket E2E on Ubuntu desktop is `NOT VERIFIED` (G4). |
| **Celina Autonomy / Proactive Daemon / Main Brain Escalation & Cognition Bench (`CELINA_ESCALATION=none`)** | **Experimental (off by default)** | Defaults to `observe_only=True`, `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset. `#105`–`#107` and Agent 6 wiring seams (PR `#119`) merged; keep opt-in escalation disabled on production hosts until Round 2 P1s and G4 hardware verification pass. |
| **External Web Comms (`web_comms.enabled`) & MCP Servers (`mcp-servers.json`)** | **Experimental (off by default)** | `web_comms.enabled=false` with empty `allowed_hosts` by default. All `mcp-servers.json` entries use pinned SHA-256 digests (0 `@latest` or placeholder hashes). |
| **Tier B Apple Protocol Research (`tools/experimental-deep-stack.sh`: AWDL `owl`, `opendrop`, `FindMy.py`)** | **Experimental (off by default — lab-only)** | Strictly excluded from `install.sh`. Requires supported Wi-Fi chipset (`ath9k`/`mt76`) and **disposable Apple ID only**. See [`macubuntu/LIMITATIONS.md`](macubuntu/LIMITATIONS.md). |
| **Native iMessage / FaceTime / Apple Secure Enclave / True Tone RGB Sensor / macOS `.app` GUI binaries** | **Not available** (hardware/cryptographic ceiling) | Cannot be emulated natively on Linux without Apple silicon/SEP. See [`macubuntu/LIMITATIONS.md`](macubuntu/LIMITATIONS.md) and [`macubuntu/docs/imessage-safe-path.md`](macubuntu/docs/imessage-safe-path.md). |
| **Cross-Device Multi-Node Actuation (mTLS gRPC)** | **Not available** (planned roadmap only) | Spec-only in [`macubuntu/docs/v5-roadmap-cross-device-actuation.md`](macubuntu/docs/v5-roadmap-cross-device-actuation.md). |

---

## Plain-Language Security Model

1. **What Celina can do by default:** Answer questions using a local Ollama model, run read-only OS/status queries inside your home directory (excluding sensitive credential paths like `~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.netrc`), search local SQLite/FTS5 memory, and run read-only diagnostics.
2. **What Celina refuses by default:**
   - **All mutating / Tier-2 actions in production** (writing/editing/moving/trashing files, running sandboxed code, sending messages, invoking webhooks, clicking GUI elements) are **denied fail-closed** until a trusted out-of-process approval broker is implemented and enabled.
   - **Outbound network access (`web_comms`)** is **off by default** (`enabled=false`, `allowed_hosts=[]`). Even when enabled, `net_policy.py` blocks private, loopback, link-local, metadata (`169.254.169.254`), non-HTTPS, and embedded-credential URLs.
   - **Symlinks and path traversal** targeting sensitive credential files or outside `$HOME` are blocked in file tools.
   - **Tampered or deleted audit logs** fail closed on startup (`EvidenceIntegrityError`).
3. **How approvals work:** Every Tier-2 tool requires a single-use `ApprovalToken` bound to the exact tool name and SHA-256 hash of its arguments (`approval.py`). Currently, **no trusted issuer is available in production**, so callbacks cannot authorize mutations. (See [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) for in-process forgery hardening required before enabling a broker.)
4. **Where your data lives (all `0700` dirs / `0600` files):**
   - Configuration & optional env secrets: `~/.config/celina/` (`env` provisioned from [`macubuntu/features/celina/config/env.template`](macubuntu/features/celina/config/env.template); desktop keyring preferred over plaintext files)
   - Evidence ledger anchor: `~/.config/celina/evidence_anchors/`
   - Local SQLite databases, undo snapshots & hash-chained evidence log: `~/.local/share/celina/` (`memory.db`, `evidence/ledger.jsonl`, `undo/`)
   - Runtime/install state: `~/.local/state/macubuntu/`

---

## Getting Started (Safe Read-Only First)

**Requirements:** Ubuntu 24.04 / 26.04 LTS (x86_64, 8 GB+ RAM recommended), **Python >= 3.12** (hard requirement enforced by Stage 00 preflight and `ops/bin/check_imports.py`), non-root user account.

```bash
git clone https://github.com/rajendrakarukola17-cpu/rayanos.git
cd rayanos/macubuntu

# 1. Read-only preflight & health validation (zero system writes)
./ops/bin/preflight.sh --strict
python3 ops/bin/check_deps.py
./ops/tests/smoke_test.sh

# 2. Preview installer actions with zero side effects
./install.sh --dry-run --profile macos-only      # Desktop + continuity only (Celina disabled)
./install.sh --dry-run --profile default-8gb     # Includes Celina (requires Python >= 3.12)

# 3. Preview modular feature install, then apply (only on a machine with backups)
./ops/bin/install_features.sh --dry-run --core-only
./ops/bin/install_features.sh --core-only

# 4. Verify live health
./install.sh --doctor
./ops/bin/health_check.sh
```

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `Stage 00` or `check_imports.py` exits with `Python >= 3.12 required` | Host default `python3` is 3.11 or older (e.g., Debian 12) | Install Python 3.12+ or use Ubuntu 24.04/26.04 LTS. For desktop-only dry-run without Celina, use `--profile macos-only`. |
| Celina responds `"Denied: trusted approval issuer unavailable."` | Expected production fail-closed behavior | No production approval broker is shipped yet; read-only tools remain available. Tracked in [`docs/RELEASE_READINESS.md`](docs/RELEASE_READINESS.md). |
| `v4l2loopback` fails with `Key was rejected by service` | UEFI Secure Boot requires DKMS MOK enrollment | Run `./tools/enroll-mok.sh`, reboot to enroll MOK, then verify with `./tools/enroll-mok.sh --verify`. Never disable Secure Boot. |
| `EvidenceIntegrityError` on startup | `~/.local/share/celina/evidence/ledger.jsonl` was edited, truncated, or deleted while anchored | Inspect tampering (`celina evidence verify`), export audit trail, or explicitly reset anchor only after investigation. |
| `migrate-memory-v45.py` upgrade preview | Want to inspect v4.4 → v4.5 DB migration before writing | Back up first (`celina-export`) and run `python3 macubuntu/tools/migrate-memory-v45.py --dry-run`; in-place migration is idempotent across repeated runs as of `9db8c38`. |

---

## Uninstall & Rollback

Always preview with `--dry-run` before rolling back:

```bash
cd macubuntu

# Modular feature rollback
./ops/bin/rollback.sh <feature> --dry-run
./ops/bin/rollback.sh <feature>

# Full macubuntu uninstall (keeps ~/.config/celina & ~/.local/share/celina by default)
./uninstall.sh --dry-run
./uninstall.sh

# Full uninstall INCLUDING personal Celina data & configs (irreversible — export backup first!)
./uninstall.sh --purge-data
```

---

## Versioning & Documentation Map

- **Versioning scheme:** Semantic Versioning across three distinct release tracks — **`0.x`** (`0.1.0`, etc.) for Ops + Installer with Celina actuation disabled, **`1.0.0`** for Celina Core only after all G0–G4 gates and production approval broker pass, and **`Experimental`** (`0.x-exp` / opt-in flags) with no stability guarantee.
- **Live Status & Gate Truth:** [`docs/STATUS.md`](docs/STATUS.md)
- **Release Readiness Review (G0–G4 & Go/No-Go):** [`docs/RELEASE_READINESS.md`](docs/RELEASE_READINESS.md)
- **Release Notes Template:** [`docs/RELEASE_NOTES_TEMPLATE.md`](docs/RELEASE_NOTES_TEMPLATE.md)
- **Deep Technical Docs (`macubuntu/`):** [`macubuntu/README.md`](macubuntu/README.md) · [`macubuntu/ARCHITECTURE.md`](macubuntu/ARCHITECTURE.md) · [`macubuntu/LIMITATIONS.md`](macubuntu/LIMITATIONS.md) · [`macubuntu/COMPATIBILITY.md`](macubuntu/COMPATIBILITY.md) · [`macubuntu/CHANGELOG.md`](macubuntu/CHANGELOG.md) · [`macubuntu/ops/DEPLOY.md`](macubuntu/ops/DEPLOY.md)

## Contributing & Verification

```bash
cd macubuntu
./ops/bin/verify_layer.sh
PYTHONPATH=features/celina pytest -q tests/
```

## License

TBD.
