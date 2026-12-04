# Release Readiness Review (`rayanos` / `macubuntu`)

- **Overall Verdict:** **`NOT RELEASE-VERIFIED`** *(a release is NOT RELEASE-VERIFIED unless every gate G0–G4 carries passing evidence on the final merged release SHA).*
- **Review Date:** 2026-12-01 (Round 2 Independent Verification — Phases 1–4)
- **Reviewer:** Agent 5 (Independent Verifier & Release)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](BASELINE_792FEB9.md))
- **Current `origin/main` Reviewed:** `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`)
- **Live Status & Coverage Table:** [`docs/STATUS.md`](STATUS.md)
- **Phase 3 Desktop/Hardware Audit & VM Checklist:** [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md)

---

## 1. Release Gate Assessment (G0–G4 — Exact Commit SHA & Workflow Runs)

| Gate | Status | Exact Commit SHA & Workflow Run(s) | Remaining Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **CONDITIONAL (0 CVEs; root `LICENSE` missing)** | `f8c724b`: `Celina CI / security` [`47283438365`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438365) (`success`); `792feb9`: [`47279420907`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420907) (`security`: `success`); local 6/6 `pip-audit` (0 CVEs) & 6/6 `protected_hashes.json` OK | **Owner Decision (`NEW-07`):** No root `LICENSE` file exists yet ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)). Also **`RY-03`** (real HuggingFace SHA-256 pinning in `download_models.py`) remains `BLOCKED` / `NOT VERIFIED` until run on a networked host. |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **FAIL on `main` (green once `#122` + `#124` merge)** | `792feb9`: `Celina CI` [`47279420907`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420907) (`failure`), `macubuntu Security` [`47279420783`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420783) (`failure`), `ops-layer` [`47279420855`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420855) (`success`) · `f8c724b`: [`47283438365`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438365) (`failure`), [`47283438367`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438367) (`failure`), [`47283438395`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438395) (`failure`) · PR `#124` (`6ea0622`): all 4 workflows `success` (`47301615269`, `47301615253`, `47301615234`, `47301615102`) | `main` (`f8c724b`) is red on `celina_pkg/telemetry.py:565` Bandit `B608` (fixed in PR `#124`) and 4 `[XPASS(strict)]` tests (fixed in PR `#122`). 2x fresh-clone run on `792feb9` showed 0 flakiness (`test_voice_backend_select.py` has 2 env-sensitive tests when `onnxruntime` is installed). |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **CONDITIONAL (Round 2 PRs unmerged; new P1s open)** | PR `#122` (`4a1116c`): `Baseline Test Suite (Python 3.12 Non-Root)` [`47286029015`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47286029015) (`success`); PR `#124` (`6ea0622`): `macubuntu Security` [`47301615234`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47301615234) (`success`) | Merge `#122`, `#123` (rebased), `#124` (resolving overlap with `#122`), and close superseded `#121`. Fix newly surfaced P1s: **`A3-01`** (`tools/__init__.py:294` `run_capture()` leaks `CELINA_APPROVAL_ISSUER_KEY`), **`D-01`/`D-02`** (`macubuntu-center/installer.py`), **`D-04`** (`approvalCard.js`), and **`D-06`** (`uninstall.sh`). |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET (Offline / Dry-Run)** | `f8c724b`: `ops-layer / install / rollback / health layer` [`47283438395`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438395) (`success`); PR `#122` (`4a1116c`): `ops-layer` [`47286029046`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47286029046) (`success`) | Fix `D-06` (`uninstall.sh:165` `rm -f /etc/macubuntu/` missing `-r` + `celina-ebpf-sense.service`/`ydotool.service` typos) before executing live G4 uninstall. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | **No live Ubuntu 26.04 VM or 8 GB hardware run executed** (`N/A — NOT VERIFIED`) | Mandatory 8-step checklist (`G4-1`–`G4-8`) published in [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md) & [`macubuntu/tools/vm-verification-checklist.sh`](../macubuntu/tools/vm-verification-checklist.sh). Also address `H-01`–`H-03` in `hardware-release-gate.sh`. |

---

## 2. Go / No-Go Decision by Release Track (`f8c724b`)

**Overall Project Verdict: `NOT RELEASE-VERIFIED`**

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **NO-GO (`NOT RELEASE-VERIFIED`)** | Blocked on: (1) merging PR `#124` (`telemetry.py:565` B608 + lifecycle fixes) & PR `#122` (`RY-05` + acceptance tests) and re-running all gates on the final merged SHA, (2) fixing `D-06` in `uninstall.sh` (`rm -f /etc/macubuntu/` bug & unit typos), (3) Owner committing root `LICENSE` (`NEW-07`), and (4) for `0.1.0` GA (beyond `-rc1`), executing `G4-1`, `G4-2`, `G4-7`, `G4-8` on a clean Ubuntu 26.04 VM. |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO (`NOT RELEASE-VERIFIED`)** | Requires everything in Track 1 PLUS: (1) fixing `A3-01` (`run_capture()` secret leak), `D-01`/`D-02` (`macubuntu-center/installer.py`), `D-04` (`approvalCard.js`), (2) Owner Decision D1 & Gate 4.7 approval broker client (`PR #125` Phase 2), (3) `RY-03` real model SHA-256 pinning on a networked host, and (4) passing **all 8 G4 steps (`G4-1`–`G4-8`)** on real 8 GB Ubuntu 26.04 LTS desktop hardware with archived RSS/swap logs. |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until G0–G4 are all verified. |

---

## 3. Merge Order & Owner Decisions Required

1. **Close superseded PR `#121`** (fully superseded by PR `#124`).
2. **Merge PR `#124` + PR `#122`** (reconciling the single overlapping file `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py` — keep PR `#122`'s version, which un-xfails all 5 `#106`/`#107` tests including the `_model_exists` fix AND adds the `RY-05` / Phase 1–4 regression tests).
3. **Rebase & merge PR `#123`** onto merged `main` (PR `#122` already updated `test_pass5_105_download_all_leaves_no_partial_file_on_failure` to patch both `urlretrieve` and `urlopen` so `#123` will not silently bypass it).
4. **Owner Decision D1 (`PR #125` / `macubuntu/GATE47_AGENT3_DESIGN.md`):** Authorize Agent 3 Phase 2 (`approval_broker_client.py` + `approval.py` hash update) and prioritize fixing **`A3-01`** (`tools/__init__.py:294`).
5. **Owner Decision `NEW-07`:** Commit root `LICENSE` ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)) and close stale issue **[#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103)**.
6. **Re-run all CI & local gates on the final merged SHA**, then execute **Phase 3 G4 Checklist (`G4-1`–`G4-8`)** on a clean Ubuntu 26.04 LTS VM / 8 GB hardware host.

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
