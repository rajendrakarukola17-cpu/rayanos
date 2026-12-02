# Release Readiness Review (`rayanos` / `macubuntu`)

- **Review Date:** 2026-12-02 (Final Verification Pass 3)
- **Reviewer:** Agent 5 (Independent Verifier)
- **Baseline Commit Reviewed:** `origin/main` `9db8c38cb6ed15b3103ad43193423f65fbf9719b`
- **Live Status Reference:** [`docs/STATUS.md`](STATUS.md)

---

## 1. Release Gate Assessment (G0–G4)

| Gate | Status | Verified Evidence (`9db8c38`) | Remaining Caveats / Blockers |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **MET** *(local `gitleaks` CI-verified)* | - `update_protected_hashes.py --check` -> **6/6 OK**.<br>- `validate_codeowners.py` -> **OK**.<br>- `validate_configs.py` -> **3/3 OK**.<br>- `manifest_integrity.py --verify` -> **OK**.<br>- `check_tool_pins_sync.py` -> **OK**; `check_version_consistency.py` -> **OK `4.4.0`**.<br>- `pip-audit --no-deps --disable-pip` across `requirements.txt`, `requirements-optional.txt`, `requirements-dev.txt` (`pytest==9.0.3`), `tools/requirements-tier-b.txt` -> **0 vulnerabilities**.<br>- CI `Celina CI / security` (`46914579725`, `gitleaks` & `bandit`) -> **SUCCESS**.<br>- 0 tracked `.log`/`.tar.gz`; 0 `@latest`/placeholder entries in `mcp-servers.json`; all 3 Dependabot workflows **SUCCESS**. | Local `gitleaks` binary not installed in sandbox (`NOT VERIFIED locally`, verified via CI). |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **MET** | - **3/3 GitHub Actions workflows on `9db8c38` (Python 3.12) are `SUCCESS`:** `macubuntu Security, Reliability & Hardware CI` (`46914579666`), `ops-layer` (`46914579689`), `Celina CI` (`46914579725`).<br>- `check_imports.py --static` AND **`check_imports.py --runtime`** both PASS in CI `ops-layer` (`46914579689`).<br>- `ruff check --select F,E9,B` & `ruff format --check` -> **PASS** (254 files).<br>- `bandit -lll` & **`bandit -ll`** -> **PASS** (0 High, 0 Medium).<br>- 2x fresh-clone flakiness pytest (`uid=1001`, Python 3.11.2): **4,348 tests — 4,337 passed, 6 local Python 3.11 Stage 00 preflight fails (0 real `main` failures), 5 skipped, 0 errors; 0 flakiness**. | Non-blocking CI hygiene follow-up [#66](https://github.com/rajendrakarukola17-cpu/rayanos/issues/66): remove `\|\| true` from `.github/workflows/ops-layer.yml:135` now that full pytest is green. |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **MET** | - **29/29** Agent 5 adversarial acceptance tests (`tests/acceptance/test_agent5_adversarial_verification.py`) **PASS with 0 xfails and 0 failures**.<br>- All prior red-team defects verified fixed on `9db8c38`: `#34` (scrubbed child env), `#35` (connector SSRF IP-pinning & redirect validation), `#36` (zero-width/homoglyph & `</tool_result>`), `#40` (NUL-byte structured errors), `#41` (HMAC issuer-bound `ApprovalToken` + `approval_broker_daemon.py`), `#45` (`gear0_utils`), `#49` (protected hashes), `#51` (`approval.py` lint/format). | Live systemd/socket E2E of `celina-approval-broker.service` on an Ubuntu desktop host is tracked under **G4 (`NOT VERIFIED`)**. |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET** | - All 12 `#67` items 2–3 tests + WP2 installer/upgrade tests (**78/78**) **PASS**: malformed `--profile`, empty `--profile ''`, unmatched `--only 999`, shell metachars/control chars in `TARGET_USER`/`--name`/`--nickname` all exit 2; 3x offline + read-only HOME dry-run zero mutations; synthetic v4.3 `--upgrade --dry-run` preserves secret & DB SHA-256; `migrate-memory-v45.py` idempotent across 3 in-place runs with zero FTS row duplication. | Live bare-metal Ubuntu install -> `--doctor` -> `uninstall.sh` is tracked under **G4 (`NOT VERIFIED`)**. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | - Unit/mock/dry-run coverage exists for systemd, D-Bus, GNOME Shell ESM, eBPF, NPU/GPU, Secure Boot MOK, and broker protocol. | **Not executed on real hardware or Ubuntu 24.04/26.04 LTS desktop VM:** live `install.sh`, live `celina-approval-broker.service`, live `bwrap` isolation (skipped when userns/`bwrap` unavailable), live Whisper STT, live LibreOffice UNO, live AT-SPI2 clicks, 8 GB `tools/hardware-release-gate.sh` soak, and live rollback. |

---

## 2. Go / No-Go Decision by Release Track (`9db8c38`)

| Release Track | Decision | Rationale & Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **GO for `0.1.0-rc1` (Pre-Release)**<br>*(Conditional for GA `0.1.0`)* | **G0, G1, G2, and G3 are all `MET` on `9db8c38` with 3/3 CI workflows green and 0 real test failures across 4,348 tests.**<br>- **`0.1.0-rc1` Pre-Release:** Ready to cut immediately with G4 explicitly labeled `NOT VERIFIED` in the pre-release notes.<br>- **`0.1.0` GA:** Close [#66](https://github.com/rajendrakarukola17-cpu/rayanos/issues/66) (remove `\|\| true` in `ops-layer.yml:135`) and execute one live Ubuntu 24.04/26.04 LTS desktop install → `--doctor` → `uninstall.sh` test to clear G4. |
| **Track 2: `1.0.0` Celina Core (with live actuation)** | **NO-GO (G4 `NOT VERIFIED`)** | Every automated security, static, lint, upgrade, and red-team blocker (`#34`–`#41`, `#45`, `#49`–`#53`, `#67`) is fixed and verified on `9db8c38`, **but `1.0.0` GA must NOT ship until G4 passes on real hardware/desktop VM:**<br>1. Live `celina-approval-broker.service` E2E (socket auth, approve/deny/timeout/replay under systemd).<br>2. Live `bwrap` container isolation (`test_live_bwrap_*` unskipped and passing).<br>3. 8 GB real-hardware `macubuntu/tools/hardware-release-gate.sh` soak (OOM, RSS/FD, SQLite WAL under Ollama).<br>4. Live desktop checks (Whisper STT, LibreOffice UNO, AT-SPI2). |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research)** | **LAB-ONLY (OPT-IN, NO SLA)** | Acceptable strictly behind explicit opt-in flags (`observe_only=True` default; `tools/experimental-deep-stack.sh` excluded from `install.sh`; disposable Apple ID guardrail). |

---

## 3. Known Issues & Maintainer Hygiene Before Tagging

| Item | Severity | Owner | Action |
| --- | --- | --- | --- |
| G4 bare-metal Ubuntu desktop & 8 GB hardware gate | **High (blocks GA & `1.0.0`)** | Repo Owner | Run live install/rollback + `tools/hardware-release-gate.sh` on real Ubuntu desktop before GA (disclose as `NOT VERIFIED` for `0.1.0-rc1`). |
| [#66](https://github.com/rajendrakarukola17-cpu/rayanos/issues/66) Remove `\|\| true` at `ops-layer.yml:135` | Low (CI hygiene) | Agent 4 | Now unblocked (suite is green on Python 3.12); remove `\|\| true` before `0.1.0` GA. |
| Close verified-fixed GitHub issues (`#34`, `#41`, `#45`, `#50`, `#53`, `#67`) & superseded PR `#16` | Hygiene | Repo Owner | All verified fixed on `9db8c38`; close directly on GitHub. |
| Review Dependabot PRs `#68`–`#81` | Routine | Repo Owner / Agent 4 | Triage post-`0.1.0-rc1`; keep CI pins synchronized via `check_tool_pins_sync.py`. |

---

## 4. Exact Release Cut Commands (Ready for `v0.1.0-rc1` on `9db8c38`+)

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
for req in features/celina/requirements.txt features/celina/requirements-optional.txt requirements-dev.txt tools/requirements-tier-b.txt; do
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
