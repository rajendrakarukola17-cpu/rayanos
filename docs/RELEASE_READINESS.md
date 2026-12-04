# Release Readiness Review (`rayanos` / `macubuntu`)

- **Review Date:** 2026-12-03 (Independent Verification Pass 5)
- **Reviewer:** Agent 5 (Independent Verifier & Release Gatekeeper)
- **Baseline Commit Reviewed:** `origin/main` `0d63349668dbccec7f725b202362e819b674295f`
- **Live Status Reference:** [`docs/STATUS.md`](STATUS.md)

---

## 1. Release Gate Assessment (G0–G4)

| Gate | Status | Verified Evidence (`0d63349`) | Remaining Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **FAIL (1 New CVE Blocker)** | - **Closed since Pass 4:** `#104` (`requests==2.34.2`, PR `#114`) and `#105` (fail-closed `download_models.py --verify-sha` + atomic `.part`, PR `#110`) verified fixed.<br>- `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**`4.4.0` OK**).<br>- 5 of 6 `requirements*.txt` files have **0 `pip-audit` CVEs**. | - **New Blocker (`filelock==3.16.1` in `macubuntu/tools/requirements-ci.txt`):** `pip-audit --no-deps --disable-pip` reports **6 advisories** (`PYSEC-2026-1374`, `PYSEC-2026-1375`, `CVE-2026-112909`, `CVE-2026-112910`; fix **`4.2.1`**), causing `macubuntu Security, Reliability & Hardware CI` (`lint-and-security-tests`) to fail on `main` (`0d63349`). |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **MET** | - **`#103` verified fixed (ready to close):** `Celina CI` (`lint`, `security`, `test`) and `ops-layer` (`install / rollback / health layer`, `macubuntu test suite`) are **SUCCESS** on `0d63349`.<br>- Fresh-clone 2x flakiness run: **5,182 tests — 5,171 passed, 0 failed, 0 errors, 11 skipped, 0 flakiness**.<br>- `ruff check --select F,E9,B`, `ruff format --check` (280 files), `bandit -lll` & `bandit -ll` (0 High / 0 Medium), `classify_modules.py --check` (270 modules, 0 violations), and `ops/bin/verify_layer.sh` all **PASS**. | None on static/unit gates. |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **CONDITIONAL (`#106` & `#107` Unmerged)** | - **31/31** adversarial acceptance tests pass on core runtime + `#105` (`test_agent5_adversarial_verification.py`). | - **5 new `xfail(strict=True)` red-team tests** prove **[#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106)** (PR `#111` still `[OPEN]`) and **[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107)** (PR `#115` still `[OPEN]`) are not yet merged to `main`. |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET** | - Dry-run zero side effects, exit-2 input validation, and idempotent FTS DB migration all pass across 2 consecutive fresh-clone runs on `0d63349`. | Live bare-metal Ubuntu install → `--doctor` → `uninstall.sh` is tracked under **G4 (`NOT VERIFIED`)**. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | - Unit/mock/dry-run coverage exists for systemd, D-Bus, GNOME Shell ESM, eBPF, NPU/GPU, Secure Boot MOK, broker protocol, voice backends, escalation, and cognition bench. | Not executed on real hardware or Ubuntu desktop VM. Additionally blocked by unmerged PRs `#111` (`#106`) & `#115` (`#107`), plus 3 end-to-end wiring gaps (dead `l0_cache.check()`, disconnected live voice emotion bridge, and split-brain `resolved_at` telemetry). |

---

## 2. Go / No-Go Decision by Release Track (`0d63349`)

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **HOLD (`NO-GO` until `filelock>=4.2.1` fixes `pip-audit`; `GO for 0.1.0-rc1` immediately once green)** | `#103`, `#104` (`requests`), and `#105` are all verified fixed and **G1 + G3 are MET** (2x 5,182 tests flake-free). The sole remaining Track 1 blocker is `filelock==3.16.1` in `macubuntu/tools/requirements-ci.txt` failing `pip-audit` (`lint-and-security-tests`). Bumping `filelock>=4.2.1` and confirming all 3 CI workflows green restores **`GO for 0.1.0-rc1`** immediately. `0.1.0` GA still requires one real Ubuntu desktop install→`--doctor`→`uninstall.sh` run (G4). |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO** | Requires: (1) `filelock>=4.2.1` clearing G0, (2) merging PR `#111` (`#106`) and PR `#115` (`#107`) and flipping the 5 strict-xfail acceptance tests to standard `PASS`, (3) closing the 3 end-to-end wiring gaps (`l0_cache.check()`, live voice emotion bridge, unified `telemetry.log_request(resolved_at=...)`), and (4) passing **G4** on real Ubuntu 24.04/26.04 LTS desktop hardware (`celina-approval-broker.service`, live `bwrap`, 8 GB `tools/hardware-release-gate.sh` soak, live Whisper/LibreOffice/AT-SPI2). |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until `#106`–`#107`, end-to-end wiring, and G4 are verified. |

---

## 3. Issues Ready to Close vs. Action Required

- **Ready to close now:**
  - **[#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103)** — Verified fixed on `0d63349` (`ruff format --check` clean on 280 files; `Celina CI` `lint`/`security`/`test` all `SUCCESS`).
  - *(Already closed & verified fixed: [#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104) via PR `#114`, [#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105) via PR `#110`.)*
- **Still open / required before `0.1.0-rc1`:**
  - **New supply-chain fix:** Bump `filelock==3.16.1` → `>=4.2.1` in `macubuntu/tools/requirements-ci.txt` (and any synced pin file) so `pip-audit` passes 0/6 requirements files and `macubuntu Security, Reliability & Hardware CI` turns `SUCCESS`.
- **Still open / required before `1.0.0` GA:**
  - **Merge PR [#111](https://github.com/rajendrakarukola17-cpu/rayanos/pull/111)** (after `filelock` fix unblocks its CI) to close **[#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106)**.
  - **Merge PR [#115](https://github.com/rajendrakarukola17-cpu/rayanos/pull/115)** to close **[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107)**.
  - Remove `@pytest.mark.xfail(strict=True)` from the 5 Pass 5 tests in `tests/acceptance/test_agent5_adversarial_verification.py` once PRs `#111` & `#115` merge (`strict=True` will enforce this automatically).
  - Complete G4 bare-metal Ubuntu 24.04/26.04 LTS desktop verification.

---

## 4. Exact Release Cut Commands (Once `filelock>=4.2.1` Clears G0 for `v0.1.0-rc1`)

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
