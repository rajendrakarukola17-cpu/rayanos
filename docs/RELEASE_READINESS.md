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
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **FAIL on `main` (`351d419`) AND on temporary merge** | `351d419`: `Celina CI` [`47319361850`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361850) (`failure`), `ops-layer` [`47319361846`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361846) (`failure`), `macubuntu Security` [`47319361798`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361798) (`failure`: `mypy --strict`) · Prior `792feb9`: [`47279420907`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420907), [`47279420783`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420783), [`47279420855`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420855) · `pr-124` (`e63013a`): `Celina CI` [`47340044492`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47340044492) (`success`), `macubuntu Security` [`47340044584`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47340044584) (`failure`), `ops-layer` [`47340044439`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47340044439) (`failure`: 47m `Pytest` hang) | Three distinct G1 blockers: (1) **NEW regression on `main` (`351d419`, PR `#126`):** `mypy --strict --follow-imports=skip` fails on `features/celina/celina_pkg/tools/__init__.py:314 [no-any-return]`; (2) `main` (`351d419`) still carries `telemetry.py:565` Bandit `B608` (fixed in `#124`) & 4 stale `XPASS(strict)` tests (fixed in `#122`); (3) **NEW blocker in PR `#124` (`e63013a`):** `_drain_stderr` (`llama_server.py:66-76`) spins infinitely on mocked `MagicMock` `proc.stderr`, hanging `ops-layer / macubuntu test suite` (`47340044439`) for 47 minutes. |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **FAIL / CONDITIONAL (2 new blockers in `#124`; `RY-06` undelivered)** | PR `#124` (`e63013a`): `Baseline Python 3.12` [`47340044459`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47340044459) (`success`), `ops-layer` [`47340044439`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47340044439) (`failure`) · PR `#123` (`99a2164`): `Baseline Python 3.12` [`47320131451`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47320131451) (`success`) · Local temporary merge (`351d419 + 99a2164 + e63013a + #122`) on Python 3.11.2 (`numpy==2.4.6`) | `A3-01`/`A3-03`/`A3-05` are fixed on `main` (`351d419` via `#126`, pending `mypy --strict` fix). **`#124` (`e63013a`) FAILS verification** due to: (a) `router.py:4748-4751` dead-code `@property def conversation_id` inside `_agent4_available_ram_gb()` (`hasattr(CelinaRouter, "conversation_id") == False`) + `router.py:2619-2638` `add_message()` omitting `conversation_id=`; (b) `_drain_stderr` infinite loop on `MagicMock`. **Agent 4 `RY-06` is still NOT delivered.** Open Phase 3 P1s remain: `D-01`/`D-02`, `D-04`, `D-06`. |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET (Offline / Dry-Run)** | `351d419`: `ops-layer / install / rollback / health layer` [`47319361846`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361846) (`success`); PR `#124` (`e63013a`): `install / rollback / health layer` [`47340044439`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47340044439) (`success`) | `populate_models.sh` (no args) fails closed cleanly (exit 1) on `#123` (`99a2164`); `install.sh` and `stages/*` do not invoke `download_models`. Fix `D-06` (`uninstall.sh:165` `rm -f /etc/macubuntu/` missing `-r` + `celina-ebpf-sense.service`/`ydotool.service` typos) before executing live G4 uninstall. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | **No live Ubuntu 26.04 VM or 8 GB hardware run executed** (`N/A — NOT VERIFIED`) | Mandatory 8-step checklist (`G4-1`–`G4-8`) published in [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md) & [`macubuntu/tools/vm-verification-checklist.sh`](../macubuntu/tools/vm-verification-checklist.sh). Also address `H-01`–`H-03` in `hardware-release-gate.sh`. |

---

## 2. Go / No-Go Decision by Release Track (`351d419`)

**Overall Project Verdict: `NOT RELEASE-VERIFIED`**

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **NO-GO (`NOT RELEASE-VERIFIED`)** | Blocked on: (1) fixing `#126`'s `mypy --strict` regression on `main` (`tools/__init__.py:314`), (2) fixing `#124`'s 2 blockers (`router.py` `conversation_id` + `llama_server.py` `_drain_stderr` `MagicMock` loop) and merging `#124`, `#123`, `#122`, (3) fixing `D-06` in `uninstall.sh`, (4) Owner committing root `LICENSE` (`NEW-07`), and (5) executing `G4-1`, `G4-2`, `G4-7`, `G4-8` on a clean Ubuntu 26.04 VM. |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO (`NOT RELEASE-VERIFIED`)** | Requires everything in Track 1 PLUS: (1) **Agent 4 delivering `RY-06`** (still undelivered), (2) fixing `D-01`/`D-02` (`macubuntu-center/installer.py`) and `D-04` (`approvalCard.js`), (3) Owner Decision **D6** & Gate 4.7 separate-identity approval broker client (`PR #125` `9883b3f` Phase 2), (4) `RY-03` real model SHA-256 pinning on a networked host, and (5) passing **all 8 G4 steps (`G4-1`–`G4-8`)** on real 8 GB Ubuntu 26.04 LTS desktop hardware with archived RSS/swap logs. |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until G0–G4 are all verified. |

---

## 3. Required Fixes, Merge Order & Owner Decisions (`351d419`)

1. **Fix `#126` `mypy --strict` regression on `main` (`351d419`):** Type-narrow the return of `_run_capture_env()` at `macubuntu/features/celina/celina_pkg/tools/__init__.py:314` so `mypy --strict --follow-imports=skip` passes again.
2. **Fix remaining blocker in PR `#124` (`bc7e473` — `_drain_stderr` OOM already fixed in `d0b7c04`):**
   - Move `@property def conversation_id(self) -> str:` out of `_agent4_available_ram_gb()` (`router.py:4748-4751`) onto `CelinaRouter`, pass `conversation_id=self.conversation_id` at every `self.db.add_message(...)` call (`router.py:2619, 2620, 2637, 2638`), and test a real `CelinaRouter`.
   - Revert overlapping edit to `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`.
3. **Clean up scope overlap & finish `D-06` in PR `#123` (`851461c`):**
   - Revert scope-overlapping edits to `telemetry.py`, `dispatch.py`, and `test_agent5_adversarial_verification.py` (which conflict with `#124` and `#122`).
   - Fix remaining typo `celina-ebpf-sense.service` → `celina-ebpf-sensor.service` (`macubuntu/uninstall.sh:166`) and add `celina-npu@.service` + `macubuntu-ram-change.service`.
   - Optional resilience polish: reject missing/empty `Content-Range` on HTTP `206` at `download_models.py:450` and handle clean-FIN premature EOF before deleting `.part`.
4. **Close superseded PR `#121`**, merge fixed `#126`-followup, `#124`, `#123`, `#125` (`9883b3f`), and `#122` (keeping `#122`'s `test_agent5_adversarial_verification.py`).
5. **Deliver Agent 4 `RY-06`** (still not delivered anywhere on `main` or open PRs).
6. **Owner Decisions Required:**
   - **Decision D6 (`PR #125` `9883b3f` / `macubuntu/GATE47_AGENT3_DESIGN.md`):** Authorize separate-identity broker client Phase 2.
   - **Decision `NEW-07`:** Commit root `LICENSE` ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)) and close stale issue **[#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103)**.
7. **Re-run all CI & local gates on the final merged Python 3.12 SHA**, then execute **Phase 3 G4 Checklist (`G4-1`–`G4-8`)** on a clean Ubuntu 26.04 LTS VM / 8 GB hardware host.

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
