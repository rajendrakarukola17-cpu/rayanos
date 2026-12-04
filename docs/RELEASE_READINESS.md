# Release Readiness Review (`rayanos` / `macubuntu`)

- **Review Date:** 2026-12-01 (Round 2 Hardening Audit — `RY-05`)
- **Reviewer:** Agent 5 (Independent Verifier & Release Gatekeeper)
- **Baseline Commit Reviewed:** `origin/main` `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`, 2 commits past Round 2 audit baseline `792feb9`)
- **Live Status Reference:** [`docs/STATUS.md`](STATUS.md)

---

## 1. Release Gate Assessment (G0–G4)

| Gate | Status | Verified Evidence (`f8c724b`) | Remaining Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **CONDITIONAL (0 CVEs; root `LICENSE` missing)** | - All **6/6** `requirements*.txt` files pass `pip-audit --no-deps --disable-pip` with **0 vulnerabilities** (`requests==2.34.2`, `filelock==4.3.2`).<br>- `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**`4.4.0` OK**). | - **Owner Decision (`NEW-07`):** No root `LICENSE` file exists yet (see [`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)); required before tagging a public release. |
| **G1 — Static Analysis, Types, Imports & Tests** | **FAIL (1 Bandit Medium `B608` on `main`)** | - `ruff check --select F,E9,B`, `ruff format --check` (283 files), `classify_modules.py --check` (273 modules, 0 violations), and `ops/bin/verify_layer.sh` all **PASS**.<br>- Agent 5 acceptance suite (`test_agent5_adversarial_verification.py`): **37/37 PASS** on this branch (4 `[XPASS(strict)]` failures from merged PRs `#111`/`#115` resolved + `RY-05` regression test added). | - **Live CI Blocker (`telemetry.py:565`):** `bandit -r celina_pkg/ -ll` reports **1 Medium (`B608:hardcoded_sql_expressions`)** in `macubuntu/features/celina/celina_pkg/telemetry.py:565` (0 High), failing `Celina CI / lint`, `lint-and-security-tests`, and `test_bandit_ll_is_clean`. Handoff request filed in `HANDOFF_R2_AGENT5.md`. |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **CONDITIONAL (37/37 acceptance tests PASS; Round 2 P1s in flight)** | - `#105` (PR `#110`), `#106` (PR `#111`), `#107` (PR `#115`), and Agent 6's 3 pipeline seams (PR `#119`) are **all merged & verified passing** (**37 passed, 0 xfailed, 0 failed**). | - Round 2 P1 findings (`RY-01`–`RY-04`, `RY-06`–`RY-07`, `NEW-01`–`NEW-06`) are open across parallel Round 2 agent PRs (e.g., PR `#121` for `RY-01`). |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET** | - Dry-run zero side effects, exit-2 input validation, and idempotent FTS DB migration pass on `f8c724b`. | Live bare-metal Ubuntu install → `--doctor` → `uninstall.sh` is tracked under **G4 (`NOT VERIFIED`)**. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | - Unit/mock/dry-run coverage exists for systemd, D-Bus, GNOME Shell ESM, eBPF, NPU/GPU, Secure Boot MOK, broker protocol, voice backends, escalation, control-centre registry/event tail/trends, and cognition bench. | Not executed on real hardware or Ubuntu 24.04/26.04 LTS desktop VM. Real-model voice/brain paths and `tools/hardware-release-gate.sh` remain **`NOT VERIFIED`**. |

---

## 2. Go / No-Go Decision by Release Track (`f8c724b`)

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **HOLD (`NO-GO` until `telemetry.py:565` Bandit `B608` is fixed, this PR merges, and root `LICENSE` is added)** | `pip-audit` is now clean (0/6 requirements vulns) and **G3 is MET**. Track 1 is currently blocked by (1) `celina_pkg/telemetry.py:565` Bandit Medium `B608` breaking `Celina CI / lint` & `lint-and-security-tests`, (2) merging this PR to clear the 4 `[XPASS(strict)]` failures in `macubuntu test suite`, and (3) adding root `LICENSE` (`NEW-07`). Once those land and all 3 CI workflows are green, `0.1.0-rc1` can be cut; `0.1.0` GA still requires one real Ubuntu desktop install→`--doctor`→`uninstall.sh` run (**G4**). |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO** | Requires: (1) fixing `telemetry.py:565` Bandit `B608` and adding root `LICENSE` (`NEW-07`), (2) landing all Round 2 P1 hardening fixes (`RY-01`–`RY-07`, `NEW-01`–`NEW-06`) and confirming all 3 CI workflows green with 2x flake-free full pytest, and (3) passing **G4** on real Ubuntu 24.04/26.04 LTS desktop hardware (`celina-approval-broker.service`, live `bwrap`, 8 GB `tools/hardware-release-gate.sh` soak, live models/voice/LibreOffice/AT-SPI2). |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until Round 2 P1s and G4 real-hardware verification pass. |

---

## 3. Issues Ready to Close vs. Action Required

- **Ready to close now:**
  - **[#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103)** — Stale (`ruff format --check` clean across 283 files).
  - *(Already closed & verified fixed: [#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104), [#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105), [#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106) via PR `#111`, [#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107) via PR `#115`; Agent 6 wiring seams closed via PR `#119`.)*
- **Required before `0.1.0-rc1`:**
  - Fix Bandit Medium `B608` at `macubuntu/features/celina/celina_pkg/telemetry.py:565` (replace f-string SQL construction with static queries; see `HANDOFF_R2_AGENT5.md`).
  - Merge this PR (`RY-05`) to clear the 4 `[XPASS(strict)]` CI failures and refresh truth docs.
  - Owner decision on root `LICENSE` (`NEW-07`, `docs/LICENSE_DECISION.md`).
- **Required before `1.0.0` GA:**
  - Merge Round 2 P1 fixes (`RY-01`–`RY-07`, `NEW-01`–`NEW-06`).
  - Complete **G4** bare-metal Ubuntu 24.04/26.04 LTS desktop & 8 GB hardware verification (`NOT VERIFIED`).

---

## 4. Exact Release Cut Commands (Once Blockers Above Clear for `v0.1.0-rc1`)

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

# 2. Build deterministic release tarball + Debian package (outside git working tree)
VERSION="0.1.0-rc1"   # Use 0.1.0 / 1.0.0 only after G4 real-host verification passes
./tools/build-release.sh
./tools/build-deb.sh

# 3. Generate SHA-256 checksums and detached GPG signature
cd releases
sha256sum macubuntu-*.tar.gz macubuntu_*.deb > SHA256SUMS
gpg --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS

# 4. Create signed annotated git tag and push ONLY after verification passes
cd ../..
git tag -s "v${VERSION}" -m "Release v${VERSION} (see docs/RELEASE_READINESS.md)"
git push origin "v${VERSION}"

# 5. Create GitHub Release with release notes from docs/RELEASE_NOTES_TEMPLATE.md
gh release create "v${VERSION}" \
  macubuntu/releases/macubuntu-*.tar.gz \
  macubuntu/releases/macubuntu_*.deb \
  macubuntu/releases/SHA256SUMS \
  macubuntu/releases/SHA256SUMS.asc \
  --title "rayanos v${VERSION}" \
  --notes-file /path/to/filled-release-notes.md \
  --prerelease   # Remove --prerelease only when Track passes full G0-G4 GA
```
