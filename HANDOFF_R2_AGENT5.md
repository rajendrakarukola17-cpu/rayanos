# Round 2 Independent Verification — Agent 5 Handoff (`HANDOFF_R2_AGENT5.md`)

- **Agent:** Agent 5 (`A5`, Independent Verifier & Release)
- **Branch / PR:** `arena/8702795e-rayanos` · PR [`#122`](https://github.com/rajendrakarukola17-cpu/rayanos/pull/122)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](docs/BASELINE_792FEB9.md))
- **Current `origin/main`:** `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`)
- **Overall Release Verdict:** **`NOT RELEASE-VERIFIED`**
- **Date:** 2026-12-01

---

## 1. Deliverables Produced (Agent 5 Owned Files Only — Zero Product Code Edited)

1. **Phase 1 Baseline (`docs/BASELINE_792FEB9.md`):** Fresh-clone non-root 2x gate run on `792feb9` (0 flakiness), exact CI workflow run IDs (`47279420783`, `47279420907`, `47279420855`, `47283438365`, `47283438367`, `47283438395`), and explicit separation of product defects (`telemetry.py:565` B608) from environment causes (`test_voice_backend_select.py` when `onnxruntime` is installed; Python 3.11.2 sandbox vs CI Python 3.12).
2. **Phase 2 Independent PR Audits (in `docs/STATUS.md` & `docs/RELEASE_READINESS.md`):**
   - **PR `#121` (A1 early `RY-01`):** **`FAIL (Superseded)`** — close in favor of `#124`.
   - **PR `#124` (A1 8 findings + `telemetry.py` B608):** **`PASS` (offline unit/CI)** — independently reproduced 8 fails before → 107 passes after; 6/6 protected hashes OK; all 4 CI workflows green. Scope-overlap note: edits `test_agent5_adversarial_verification.py` (keep `#122`'s version when merging) and `telemetry.py` (clean static-SQL fix, no `# nosec`). Real `llama-server` binary remains `NOT VERIFIED`.
   - **PR `#123` (A2 `NEW-06` + prereq matrix; `RY-03` blocked):** **`NEW-06` & prereq matrix `PASS` (after rebase); `RY-03` `NOT VERIFIED` (blocked offline)** — independently reproduced 8 fails before → 20 passes after; 0 invented SHA-256 values (`pins.proposed.json` honestly marks `sha256: null`). Caught merge-interaction issue where switching `urlretrieve` → `urlopen` bypassed Agent 5's `#105` partial-file test; hardened `#105` test on PR `#122` to patch both.
   - **PR `#125` (A3 Gate 4.7 design + security audit):** **Design & `RY-04` disposition `PASS`; Phase 2 broker client & `A3-01` fix `NOT VERIFIED` (unimplemented / awaiting D1)** — zero code/protected-file edits.
   - *Post-merge final SHA re-run:* **PENDING MERGE (`NOT VERIFIED` until `#122`, `#123`, `#124`, `#125` merge).**
3. **Phase 3 Desktop/Hardware Audit & VM Checklist (`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md` + `macubuntu/tools/vm-verification-checklist.sh`):** Audited `apps/macubuntu-center`, `celina-island@macubuntu.org`, D-Bus, systemd (34 units), uninstall/rollback, accessibility, and `tools/hardware-release-gate.sh`; authored 8-step Ubuntu 26.04 VM / 8 GB hardware checklist & dry-run-safe harness.
4. **Phase 4 Truth Docs & Acceptance Tests:** Synced `docs/STATUS.md`, `docs/RELEASE_READINESS.md`, `README.md`, `macubuntu/README.md`, `macubuntu/LIMITATIONS.md`, `macubuntu/CHANGELOG.md` with exact commit SHAs, CI workflow run IDs, code review coverage table, and **`NOT RELEASE-VERIFIED`** verdict. Updated `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py` (all tests strictly `PASS`, 0 xfails).

---

## 2. Requests to Other Agents (Outside Agent 5 Write Scope — Per Rule R1)

1. **Telemetry / Agent 6–7 (already fixed in open PR `#124`):** `macubuntu/features/celina/celina_pkg/telemetry.py:565` Bandit Medium `B608` (`f"SELECT ts, resolved_at, router_confidence, latency_ms, user_accepted, {reason_expr} FROM request_log WHERE ts >= ? AND ts < ?"`). Merge PR `#124` (or equivalent static-SQL `if/else` fix, zero `# nosec`).
2. **Agent 3 / Security Core (P1 surfaced in PR `#125`):** **`A3-01`** — `macubuntu/features/celina/celina_pkg/tools/__init__.py:294` (`run_capture()`) passes no scrubbed `env=`, leaking `CELINA_APPROVAL_ISSUER_KEY`, `GITHUB_TOKEN`, `AWS_SECRET_ACCESS_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` to child processes.
3. **Agent 2 / Installer & Ops (P1 — Phase 3 Finding `D-06`):** `macubuntu/uninstall.sh`:
   - Line `165`: `run sudo rm -f /etc/macubuntu/` fails on a directory (needs `rm -rf`).
   - Line `167`: typo `/etc/systemd/system/celina-ebpf-sense.service` (actual file: `celina-ebpf-sensor.service`).
   - Line `52`: typo `ydotool.service` (actual file: `ydotoold.service`).
   - Missing cleanup for `celina-approval-broker.service`, `celina-npu@.service`, `celina-web-watch@.{service,timer}`, `macubuntu-ram-change.service`, `/etc/dbus-1/session.d/org.macubuntu.Celina*.conf`, `/usr/share/dbus-1/services/org.macubuntu.Celina.service`, and `/usr/share/polkit-1/actions/org.macubuntu.center.policy`.
4. **Desktop / Center Owner (P1 — Phase 3 Findings `D-01`, `D-02`, `D-03`):**
   - `macubuntu/apps/macubuntu-center/installer.py:100-130`: `download_file()` lacks SHA-256 verification and `net_policy` checks, and calls `os.fsync()` per 8 KiB chunk.
   - `macubuntu/apps/macubuntu-center/installer.py:765-780, 824-833`: invokes `pkexec rm -rf <path>` directly instead of a scoped Polkit helper matching `org.macubuntu.center.policy`, and only checks leaf symlink (`not p.is_symlink()`).
   - `macubuntu/apps/macubuntu-center/backend.py:228`: hardcodes placeholder `base_url="http://llama.local"`.
5. **GNOME Shell Extension Owner (P1 — Phase 3 Findings `D-04`, `D-05`):**
   - `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/approvalCard.js:34-43, 91`: exports `/org/macubuntu/CelinaIsland` without D-Bus policy in `org.macubuntu.Celina.conf` or peer-UID check, and calls GNOME 50-only `card.easeAsync(...)` while `metadata.json` declares `shell-version` `"46"`–`"51"`.
   - `metadata.json:15`: stale repo URL `https://github.com/raj32/macubuntu`.
6. **Hardware Release Gate Owner (P1/P2 — Phase 3 Findings `H-01`, `H-02`, `H-03`):**
   - `macubuntu/tools/hardware-release-gate.sh`: add `llama-server` / `main_brain` / `dispatch` switching gate (`H-01`), invoke `zramctl` & RSS/swap logging in live `run_model_load_gate()` (`H-02`), and update `v4.4.0` branding (`H-03`).
7. **Voice Test Owner (P2 — Phase 1 Env Isolation):** `macubuntu/tests/test_voice_backend_select.py:62, 94` assumes `onnxruntime` is uninstalled in the host venv; mock `onnxruntime` absence explicitly so tests are deterministic with `requirements.txt` installed.
8. **Approval Broker Systemd Owner (P2):** `macubuntu/system/systemd/celina-approval-broker.service` lacks `SystemCallArchitectures=native` (reported by `tools/unit_hardening_review.py`).

---

## 3. Owner Decisions Needed

1. **`NEW-07`:** Choose and commit a canonical root `LICENSE` file (`docs/LICENSE_DECISION.md`).
2. **Decision D1 (PR `#125`):** Approve Agent 3 Phase 2 (`approval_broker_client.py` + `approval.py` hash update) and prioritize `A3-01`.
3. **PR Merge Sequence:** Close superseded `#121`; merge `#124` + `#122` (keeping `#122`'s `test_agent5_adversarial_verification.py`); rebase & merge `#123`; re-run all gates on final merged SHA.
4. **Close stale GitHub Issue `#103`** (`ruff format --check` clean across 284 files).
5. **Execute G4 (`G4-1`–`G4-8`)** on a clean 8 GB Ubuntu 26.04 LTS VM / hardware host (`NOT VERIFIED`).
