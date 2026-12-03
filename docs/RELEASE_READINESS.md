# Release Readiness Review (`rayanos` / `macubuntu`)

- **Review Date:** 2026-12-02 (Deep Independent Verification Pass 4)
- **Reviewer:** Agent 5 (Independent Verifier)
- **Baseline Commit Reviewed:** `origin/main` `43309d1`
- **Live Status Reference:** [`docs/STATUS.md`](STATUS.md)

---

## 1. Release Gate Assessment (G0–G4)

| Gate | Status | Verified Evidence (`43309d1`) | Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **FAIL (Regressed)** | - `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py` (**OK**), `version_consistency` (**`4.4.0` OK**), 0 tracked `.log`/`.tar.gz`, 0 `@latest`/placeholder MCP entries.<br>- 5 of 6 `requirements*.txt` files have 0 `pip-audit` CVEs. | - **[#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104):** `macubuntu/tools/requirements-ci.txt` & `.github/workflows/ci.yml:32` pin vulnerable `requests==2.32.3` (`PYSEC-2026-1872`, `PYSEC-2026-2275`) + 7-package pin drift.<br>- **[#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105):** `download_models.py --verify-sha` fails open when `pinned_sha is None`, uses non-atomic `urlretrieve`, omits 22 unverified models from `UNVERIFIED_FILENAMES`, and `--only` wipes `SHA256SUMS.gear0`. |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **FAIL (Regressed)** | - PR `#88` closed `#66` (removed `\|\| true` at `ops-layer.yml:161`).<br>- Fresh-clone 2x flakiness run: **4,963 tests — 4,953 passed, 0 failed, 0 errors, 10 skipped, 0 flakiness**.<br>- `bandit -lll` & `bandit -ll` (**0 High / 0 Medium**); `ops-layer` (`46937130513`) & `macubuntu Security` (`46937130526`) **SUCCESS**. | - **[#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103):** `Celina CI / lint` fails on `ruff format --check` for 4 PR `#99` files (`briefing.py`, `dispatch.py`, `download_models.py`, `prompts.py`), causing `Celina CI / test` to skip on PRs `#99`/`#100`/`#101` (and cancelled on `main`). |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **CONDITIONAL (New Gaps in PR `#97`/`#99`)** | - Existing **29/29** WP2 adversarial acceptance tests (`test_agent5_adversarial_verification.py`) **PASS (0 xfails)** on core runtime. | - **[#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106):** `voice_backends.py` leaks ambient env secrets to child subprocesses (`#34` regression) & has `"---json"` typo + unguarded `-t` arg.<br>- **[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107):** `prompts.py` lacks prompt-injection sanitization/untrusted-data framing for `evidence` & `web_fetch`/`web_search` `prefetched_tool_results`. |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET** | - Dry-run zero side effects, exit-2 input validation, and idempotent FTS DB migration all pass cleanly inside the 4,963-test suite on `43309d1`. | Live bare-metal Ubuntu install -> `--doctor` -> `uninstall.sh` is tracked under **G4 (`NOT VERIFIED`)**. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | - Unit/mock/dry-run coverage exists for systemd, D-Bus, GNOME Shell ESM, eBPF, NPU/GPU, Secure Boot MOK, broker protocol, voice backends, and escalation. | Not executed on real hardware or Ubuntu desktop VM. Furthermore, **[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107)** and **[#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106)** expose real-host failures hidden by mocks: `parents[3]` wrong model root in `main_brain.py`/`dispatch.py`, missing specialist `load()`/`unload()` (8 GB OOM rule un-enforced), `yolo`/`biometric` ONNX rejected by 100 MB guard, and `gear05.py:retry_reasoning()` dropping `keep_alive=0`. |

---

## 2. Go / No-Go Decision by Release Track (`43309d1`)

| Release Track | Decision | Rationale & Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **HOLD (`NO-GO` until `#103` & `#104` land; `GO for 0.1.0-rc1` immediately once fixed)** | Track 1 previously reached `GO for 0.1.0-rc1` at `9db8c38`, and PR `#88` cleanly removed `ops-layer.yml`'s `\|\| true`. However, PRs `#99`/`#100` broke `Celina CI / lint` (**#103**) and `tools/requirements-ci.txt` carries 2 `requests` CVEs (**#104**). Fixing `#103` + `#104` restores `GO for 0.1.0-rc1` immediately; `0.1.0` GA still requires one real Ubuntu desktop install→`--doctor`→`uninstall.sh` run (G4). |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **NO-GO (`#103`–`#107` + G4 `NOT VERIFIED`)** | Must resolve `#103`–`#107` (CI format, `requests` CVEs, fail-closed `download_models.py`, `voice_backends.py` env scrubbing & `gear05.py` `keep_alive=0`, `main_brain`/`dispatch` root/OOM/ONNX/`prompts.py` injection fixes) **and** pass G4 on real Ubuntu 24.04/26.04 LTS desktop hardware (live `celina-approval-broker.service`, live `bwrap`, 8 GB `tools/hardware-release-gate.sh` soak, live Whisper/LibreOffice/AT-SPI2). |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none` (inert default) and `observe_only=True` until `#105`–`#107` and G4 are verified. |

---

## 3. Exact Remediation & Division of Work (`#103`–`#107`)

| Owner | Issues | Scope |
| --- | --- | --- |
| **Agent 1 (CI & Supply Chain)** | [#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104) | Bump `requests==2.34.2` & resync 7 drifted pins across `tools/requirements-ci.txt`, `requirements-dev.txt`, `ci.yml`, `celina-ci.yml`; add `tools/requirements-ci.txt` to `ci.yml` `pip-audit` & `check_tool_pins_sync.py`. |
| **Agent 2 (Model Supply Chain & Scripts)** | [#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105) | Make `download_models.py --verify-sha` fail closed when `pinned_sha is None` (add `--allow-unpinned`), use atomic `.part` + `os.replace`, populate all 27+ unverified entries in `UNVERIFIED_FILENAMES`, merge `SHA256SUMS.gear0` on `--only`, align `populate_models.sh` flags, and clean root handoff clutter if authorized. |
| **Agent 3 (Gear 0.5 & Voice Backends)** | [#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106) | Scrub child subprocess env in `voice_backends.py`, fix `"---json"` -> `"--json"` and `-t` safety, forward `keep_alive` in `gear05._llama_generate()`, and resolve/document the `execute_short()` seam. |
| **Agent 4 (Main Brain, Dispatch & Escalation)** | [#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103), [#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107) | Run `ruff format` on the 4 files (`#103`), fix `parents[4]` model root & Git LFS pointer rejection in `main_brain.py`/`dispatch.py`, enforce real `load()`/`unload()` in `_run_specialist()`, handle ONNX sizes/runners for `yolo`/`biometric`, sanitize untrusted `evidence`/`prefetched_tool_results` + add untrusted-data rule in `prompts.py`, and rebase PR `#101`. |
| **Agent 5 (Independent Verifier)** | Truth docs & Pass 5 re-audit | Filed `#103`–`#107`, updated `docs/STATUS.md` & `docs/RELEASE_READINESS.md`; after Agents 1–4 merge, run Pass 5 independent verification on fresh `origin/main` + add adversarial acceptance tests for `#105`/`#106`/`#107`. |

---

## 4. Exact Release Cut Commands (Once `#103` & `#104` Land for `v0.1.0-rc1`)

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
ruff check --select F,E9,B features/celina/celina_pkg tools/
ruff format --check features/celina/celina_pkg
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
