# Release Readiness Review (`rayanos` / `macubuntu`)

- **Overall Verdict:** **`NOT RELEASE-VERIFIED`** *(a release is NOT RELEASE-VERIFIED unless every gate G0–G4 carries passing evidence on the final merged release SHA).*
- **Review Date:** 2026-12-01 (Round 2 Follow-Up Re-Verification against `main` `351d419` & updated PR heads)
- **Reviewer:** Agent 5 (Independent Verifier & Release)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](BASELINE_792FEB9.md))
- **Prior `main` Checkpoint:** `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`)
- **Current `origin/main` Reviewed:** `351d41949b3656a4669685e1acf0df8adb093ef4` (`351d419`, merge of PR `#126` `a94eb31`)
- **Live Status, PR Verdicts & Coverage Table:** [`docs/STATUS.md`](STATUS.md)
- **Phase 3 Desktop/Hardware Audit & VM Checklist:** [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md)

---

## 1. Release Gate Assessment (G0–G4 — Exact Commit SHA & Workflow Runs)

| Gate | Status | Exact Commit SHA & Workflow Run(s) | Remaining Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **CONDITIONAL (0 CVEs; root `LICENSE` missing)** | `origin/main @ 351d41949b3656a4669685e1acf0df8adb093ef4`: `Celina CI / security` [`47319361850`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361850) (`security`: `success`); prior `f8c724b` [`47283438365`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438365) (`security`: `success`); `792feb9` [`47279420907`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420907) (`security`: `success`); local 6/6 `pip-audit` (0 CVEs) & 6/6 `protected_hashes.json` OK | **Owner Decision (`NEW-07`):** No root `LICENSE` file exists yet ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)). Also **`RY-03`** (real HuggingFace SHA-256 pinning in `download_models.py`) remains `BLOCKED` / `NOT VERIFIED` until run on a networked host. |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **FAIL on `main` (`351d419`); 2 deterministic pytest failures on combined merge** | `351d419`: `Celina CI` [`47319361850`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361850) (`failure`), `ops-layer` [`47319361846`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361846) (`failure`), `macubuntu Security` [`47319361798`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361798) (`failure`: `mypy --strict`) · Combined merge (`351d419 + #128 + #123 + #124 + #125 + #122`) double-run on Python 3.11.2 (`numpy==2.4.6`) | All static gates (`ruff`, `mypy --strict`, `bandit -ll`, 6/6 `pip-audit`, `verify_layer.sh`, `unit_hardening_review --gate`, all governance checks) **PASS** on both combined-merge runs! Remaining 2 deterministic pytest failures: (1) `#124` (`bc7e473`) dead-code `router.py:4748-4751` `conversation_id` (`test_r2_124_router_exposes_real_conversation_id_and_scopes_writes`), (2) `#128` (`9126e91`) `test_unit_hardening_review.py:227` after emptying `CROSS_AGENT_PENDING`. |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **FAIL / CONDITIONAL (47/48 acceptance tests pass on combined merge; 1 blocker in `#124`, 1 test fix in `#128`, `RY-06` & Agent 4 PR open)** | PR `#128` (`9126e91`): `Baseline` [`47379410733`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47379410733) (`pass`), `CodeQL` (`pass`) · PR `#123` (`c738c52`): `Baseline` [`47377835913`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47377835913) (`pass`), `CodeQL` (`pass`) · PR `#124` (`bc7e473`): `ops-layer` [`47360635542`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47360635542) (`pass`), `Celina CI` [`47360635519`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47360635519) (`pass`) · Combined merge double-run (`47 passed, 1 failed, 0 xfailed`) | `A3-01`/`A3-03`/`A3-05` (`#126`), `#126` `mypy --strict` + broker `SystemCallArchitectures=native` (`#128`), and `D-01`/`D-02`/`D-06`/`H-01..03` + HTTP 206 missing `Content-Range` + clean-FIN EOF resume (`#123` `c738c52`) are all verified. Remaining blockers: `#124` (`bc7e473`) `CelinaRouter.conversation_id`, `#128` `test_unit_hardening_review.py:227`, **`RY-06` (`OPEN`: request-ID correlation and guaranteed stage completion in pipeline events)**, and Agent 4 PR for `D-03`/`D-04`/`D-05` + `test_voice_backend_select.py` isolation. |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET (Offline / Dry-Run)** | `351d419`: `ops-layer / install / rollback / health layer` [`47319361846`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361846) (`success`); PR `#123` (`c738c52`): [`47377835941`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47377835941) (`success`); PR `#124` (`bc7e473`): [`47360635542`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47360635542) (`success`) | `populate_models.sh` fails closed cleanly (exit 1) and `D-06` (`uninstall.sh` `rm -rf "/etc/macubuntu"`, `celina-ebpf-sensor.service`, `macubuntu-ram-change.service`, `celina-npu@.service`, `ydotoold.service`, D-Bus/Polkit cleanup) is **FIXED in PR `#123` (`c738c52`)**. Live install/uninstall stays under G4. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | **No live Ubuntu 26.04 VM or 8 GB hardware run or logs attached** (`N/A — NOT VERIFIED`) | Mandatory 8-step checklist (`G4-1`–`G4-8`) published in [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md) & [`macubuntu/tools/vm-verification-checklist.sh`](../macubuntu/tools/vm-verification-checklist.sh). (`H-01`–`H-03` fixed in `#123` `c738c52`.) |

---

## 2. Go / No-Go Decision by Release Track (`351d419`)

**Overall Project Verdict: `NOT RELEASE-VERIFIED`**

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **NO-GO (`NOT RELEASE-VERIFIED`)** | Blocked on: (1) fixing `#128` `test_unit_hardening_review.py:227`, (2) fixing `#124` (`bc7e473`) `router.py` `conversation_id`, (3) reverting `#123`'s formatting-only `unit_hardening_review.py` diff and merging `#128`, `#123`, `#124`, `#122`, (4) Owner committing root `LICENSE` (`NEW-07`), and (5) executing `G4-1`, `G4-2`, `G4-7`, `G4-8` on a clean Ubuntu 26.04 VM. |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO (`NOT RELEASE-VERIFIED`)** | Requires everything in Track 1 PLUS: (1) **`RY-06` (`OPEN`: request-ID correlation and guaranteed stage completion in pipeline events)** + Agent 4 PR for `D-03` (`backend.py:228`), `D-04` (`approvalCard.js`), `D-05` (`metadata.json:15`), and `test_voice_backend_select.py` isolation, (2) rebasing/merging `#127` (`W-1`/`W-2`/`W-3`) onto `#128`, (3) Owner Decision **D6** & Gate 4.7 separate-identity approval broker client (`PR #125` `ea87904` Phase 2), (4) `RY-03` real model SHA-256 pinning on a networked host, and (5) passing **all 8 G4 steps (`G4-1`–`G4-8`)** on real 8 GB Ubuntu 26.04 LTS desktop hardware with archived RSS/swap logs. |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until G0–G4 are all verified. |

---

## 3. Required Fixes, Merge Order & Owner Decisions (`351d419`)

1. **Fix 1 test in PR `#128` (`9126e91`, Agent 3) & merge first:** Update `macubuntu/tests/test_unit_hardening_review.py:227` (`TestCrossAgentRequestsStayVisible::test_exempted_gap_is_moved_not_deleted`) to patch `CROSS_AGENT_PENDING` with a synthetic fixture entry instead of relying on the now-empty live dict, un-draft, and merge `#128` (restores `mypy --strict` on `main` + adds `SystemCallArchitectures=native` to `celina-approval-broker.service`).
2. **Fix 1 blocker in PR `#124` (`bc7e473`, Agent 1):** Move `@property def conversation_id(self) -> str:` out of `_agent4_available_ram_gb()` (`router.py:4748-4751`) onto `CelinaRouter`, pass `conversation_id=self.conversation_id` at every `self.db.add_message(...)` call (`router.py:2619, 2620, 2637, 2638`), test a real `CelinaRouter`, and revert overlapping edits to `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`.
3. **Revert 1 formatting-only file in PR `#123` (`c738c52`, Agent 2):** Revert `macubuntu/tools/unit_hardening_review.py` so `#123` merges cleanly with `#128` (all `NEW-06`, `D-01`/`D-02`/`D-06`/`H-01..03`, HTTP 206 missing `Content-Range`, and clean-FIN EOF fixes are verified PASS).
4. **Rebase PR `#127` (`0d6e224`, Agent 3)** onto `#128` after `#128` merges (`W-1`/`W-2`/`W-3`).
5. **Deliver `RY-06` (`OPEN`) & Agent 4 PR:**
   - **`RY-06` (OPEN — canonical definition):** **request-ID correlation and guaranteed stage completion in pipeline events** (every pipeline event carries a consistent `request_id`, and every started pipeline stage is guaranteed to emit a terminal completion/error event even on early return or exception).
   - Also fix `D-03` (`apps/macubuntu-center/backend.py:228`), `D-04` (`approvalCard.js:34-43, 91`), `D-05` (`metadata.json:15`), and `test_voice_backend_select.py:62, 94` (`onnxruntime` isolation). Do NOT overlap `#124`'s `main_brain.py`/`dispatch.py` edits.
6. **Close superseded PR `#121` & stale Issue `#103`**, merge `#128`, `#123`, `#124`, `#125` (`ea87904`), `#127`, Agent 4's PR, and `#122`.
7. **Owner Decisions Required:**
   - **Decision D6 (`PR #125` `ea87904` / `macubuntu/GATE47_AGENT3_DESIGN.md`):** Authorize separate-identity broker client Phase 2.
   - **Decision `NEW-07`:** Commit root `LICENSE` ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)).
8. **Re-run all Python 3.12 GitHub Actions workflows on the final merged `main` SHA**, execute `RY-03` on a networked host, and execute **G4 (`G4-1`–`G4-8`)** on a clean Ubuntu 26.04 LTS VM / 8 GB hardware host.

---

## 4. Exact Release Cut Commands (Only After All G0–G4 Gates Pass on Final Merged SHA)

Run from a **clean, fresh clone** of `main` on Python 3.12:

```bash
# 1. Verify clean tree and full pre-tag verification
git clone https://github.com/rajendrakarukola17-cpu/rayanos.git rayanos-release
cd rayanos-release
git status --short --branch
cd macubuntu
./ops/bin/verify_layer.sh
python3 ops/bin/check_imports.py --static
python3 ops/bin/check_imports.py --runtime
python3 tools/validate_codeowners.py
python3 tools/update_protected_hashes.py --check
python3 tools/validate_configs.py
python3 tools/manifest_integrity.py --verify
python3 ops/bin/check_tool_pins_sync.py
python3 ops/bin/check_version_consistency.py
python3 features/celina/tools/classify_modules.py --check
ruff check --select F,E9,B features/celina/celina_pkg features/celina/tools tools/
ruff format --check features/celina/celina_pkg features/celina/tools
PYTHONPATH=features/celina mypy --strict --follow-imports=skip \
  features/celina/celina_pkg/approval.py features/celina/celina_pkg/evidence.py \
  features/celina/celina_pkg/config.py features/celina/celina_pkg/connectors/base.py \
  features/celina/celina_pkg/net_policy.py features/celina/celina_pkg/tools/__init__.py \
  features/celina/celina_pkg/cli_bridge.py
bandit -r features/celina/celina_pkg -ll -q
for req in features/celina/requirements.txt features/celina/requirements-optional.txt requirements-dev.txt tools/requirements-tier-b.txt tools/requirements-ci.txt tests/audit/requirements-tools.txt; do
  pip-audit --no-deps --disable-pip -r "$req"
done
PYTHONPATH=features/celina pytest -q tests/
PYTHONPATH=features/celina pytest -q tests/   # 2nd run: verify zero flakiness
gitleaks detect --source .. --redact --verbose

# 2. Execute G4 checklist on clean 8 GB Ubuntu 26.04 VM / hardware (NOT VERIFIED until done)
#    See docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md & ./tools/vm-verification-checklist.sh

# 3. Build deterministic release tarball + Debian package (outside git working tree)
VERSION="0.1.0-rc1"   # Use 0.1.0 / 1.0.0 only after G4 real-host verification passes
./tools/build-release.sh
./tools/build-deb.sh

# 4. Generate SHA-256 checksums and detached GPG signature
cd releases
sha256sum macubuntu-*.tar.gz macubuntu_*.deb > SHA256SUMS
gpg --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS

# 5. Create signed annotated git tag and push ONLY after G0-G4 verification passes
cd ../..
git tag -s "v${VERSION}" -m "Release v${VERSION} (see docs/RELEASE_READINESS.md)"
git push origin "v${VERSION}"
```
