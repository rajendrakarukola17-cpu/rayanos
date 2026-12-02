# Release Readiness Review (`rayanos` / `macubuntu`)

- **Review Date:** 2026-12-02 (Re-Verification Pass 2)
- **Reviewer:** Agent 5 (Independent Verifier)
- **Baseline Commit Reviewed:** `origin/main` `61a4963498ddaa461d047f77d346256d270c31e9`
- **Live Status Reference:** [`docs/STATUS.md`](STATUS.md)

---

## 1. Release Gate Assessment (G0–G4)

| Gate | Status | Verified Evidence (`61a4963`) | Gaps Blocking `MET` |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **NOT MET** | - PR `#33` removed all ~80 `.log` files & `.tar.gz` archives (**0 tracked**).<br>- PR `#46` removed all `@latest` & placeholder hashes from `mcp-servers.json`.<br>- `validate_configs.py` (3/3 OK), `manifest_integrity.py --verify` (OK), `check_tool_pins_sync.py` (OK), `check_version_consistency.py` (OK `4.4.0`).<br>- CI `Celina CI / security` (`46862345168`, `gitleaks` & `bandit -lll`) -> **success** *(local `gitleaks` `NOT VERIFIED`)*.<br>- `pip-audit`: 0 vulns on `requirements.txt`, `requirements-optional.txt`, `requirements-tier-b.txt`. | 1. **BLOCKER [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49):** `update_protected_hashes.py --check` FAILS — `evidence.py` modified by PR `#48` without re-pinning `protected_hashes.json`.<br>2. **BLOCKER [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50):** `.github/CODEOWNERS` line 57 invalid after PR `#33` moved `dependabot.yml`.<br>3. **MEDIUM [#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53):** `.github/dependabot.yml` missing `/macubuntu/` paths (all 6 Dependabot runs fail) and `requirements-dev.txt` pins `pytest==8.3.4` (`PYSEC-2026-1845`, `pip-audit` exit 1). |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **NOT MET (MAIN CI RED)** | - Fresh-clone 2x flakiness run (`uid=1001`, Python 3.11.2): **4,014 tests — 0 flakiness** (empty diff between Run 1 & Run 2).<br>- `ops/bin/verify_layer.sh`: PASS (CI `ops-layer` `46862345159` pass; local pass with 3 skips).<br>- `bandit -lll`: PASS (0 High). | 1. **BLOCKER [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50):** `macubuntu Security, Reliability & Hardware CI` (`46862345258`) **FAILED** on `CODEOWNERS`.<br>2. **BLOCKER [#51](https://github.com/rajendrakarukola17-cpu/rayanos/issues/51):** `Celina CI / lint` (`46862345168`) **FAILED** on `Ruff F841` (`approval.py:587-588`) + 6 unformatted `celina_pkg` files.<br>3. **BLOCKER [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49) & HIGH [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52):** **6 real tests fail on `main`** (3 protected-core hash tests, `CODEOWNERS`, `test_migrate_memory_idempotent.py` `TypeError`, and `test_installer_rejects_empty_profile_string` `[XPASS(strict)]` — masked in `ops-layer.yml` by `\|\| true`).<br>4. **MEDIUM [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39):** `bandit -ll` exits 1 (`self_heal.py:332` B108).<br>5. `check_imports.py --runtime` remains **`NOT VERIFIED`**. |
| **G2 — Adversarial Security & Red-Team Acceptance** | **NOT MET (3 HIGH FIXED)** | - **Verified FIXED on `61a4963`:** [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34) (scrubbed child env in Landlock/self-healing/MCP), [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35) (connector SSRF IP-pinning & per-hop redirect validation), [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) (HMAC issuer-bound `ApprovalToken` + `approval_broker_daemon.py`), [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36) (zero-width/homoglyph & `</tool_result>` sanitization), [#45](https://github.com/rajendrakarukola17-cpu/rayanos/issues/45) (`gear0_utils` dispatch — 56/56 pass).<br>- Fail-closed defaults, 32-thread replay race, symlink/traversal blocks, EvidenceLedger tamper fail-closed, and concurrent SSRF IP obfuscation checks all pass. | 1. **BLOCKER [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49):** `evidence.py` protected-core hash mismatch must be reviewed and re-pinned.<br>2. **LOW [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40):** `read_file('/tmp/a\x00b')` still raises unhandled `ValueError`.<br>3. Newly added `approval_broker_daemon.py` / `celina-approval-broker.service` live systemd/socket E2E is **`NOT VERIFIED`** on a real Ubuntu desktop host. |
| **G3 — Installer Abuse, Upgrade & Rollback** | **NOT MET** | - PR `#47` fixed `install.sh --profile ''` (now exits 2).<br>- Malformed `--profile` args, unknown flags, 3x offline dry-runs, read-only HOME, and v4.3 secret preservation continue to pass. | 1. **HIGH [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52) & MEDIUM [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37):** `migrate-memory-v45.py:246` STILL crashes on 2nd in-place run (`CREATE VIRTUAL TABLE`), and PR `#47`'s own `test_migrate_memory_idempotent.py` fails with `TypeError`.<br>2. **MEDIUM [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) (partial):** `install.sh --only 999` still exits `0` and `TARGET_USER`/`--name`/`--nickname` still accept shell metacharacters.<br>3. PR `#42` (installer safety / update atomicity / ops runbook) is still open and unmerged. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | - Unit/mock tests cover systemd, D-Bus, GNOME Shell ESM, eBPF, NPU/GPU, Secure Boot MOK, and broker protocol. | **Not executed on real hardware or Ubuntu 26.04 LTS desktop VM:** live `install.sh`, live `celina-approval-broker.service`, live `bwrap`, live Whisper STT, live LibreOffice UNO, live AT-SPI2 clicks, 8 GB `tools/hardware-release-gate.sh` soak, and live rollback. |

---

## 2. Go / No-Go Decision by Release Track (`61a4963`)

| Release Track | Decision | Rationale & Conditions to Flip to GO |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **NO-GO (MAIN CI BROKEN)** | Regressed from Conditional No-Go to **NO-GO** while `main` CI is red on [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49), [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50), [#51](https://github.com/rajendrakarukola17-cpu/rayanos/issues/51), [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52).<br>**To flip to GO (`0.1.0-rc1`):**<br>1. Fix `main` CI blockers: [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49), [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50), [#51](https://github.com/rajendrakarukola17-cpu/rayanos/issues/51), [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52), [#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53).<br>2. Close remaining [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) (`--only 999`, `TARGET_USER`/`--name`) and [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39) (`bandit -ll`).<br>3. Remove `\|\| true` from `.github/workflows/ops-layer.yml` full pytest once green.<br>4. Run one real install -> `--doctor` -> `uninstall.sh` test on Ubuntu 24.04/26.04 LTS (or document G4 `NOT VERIFIED` explicitly for `-rc1`). |
| **Track 2: `1.0` Celina Core (with live actuation)** | **HARD NO-GO** | **Major security progress** (PRs `#46` and `#48` closed High findings `#34`, `#35`, `#41` and Medium `#36`/`#45`, and shipped `approval_broker_daemon.py`), **but `1.0` remains HARD NO-GO until:**<br>1. All `main` CI blockers ([#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49)–[#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53)) are fixed and all 3 CI workflows pass with 0 masked tests.<br>2. [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37) (idempotent DB upgrade), [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38), [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39), and [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) are closed.<br>3. `check_imports.py --runtime` is verified on Python 3.12.<br>4. G4 live desktop/hardware verification passes (including live `celina-approval-broker.service`, `bwrap`, and 8 GB `hardware-release-gate.sh` soak). |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research)** | **LAB-ONLY (OPT-IN, NO SLA)** | Acceptable strictly behind explicit opt-in flags (`observe_only=True` default; `tools/experimental-deep-stack.sh` excluded from `install.sh`; disposable Apple ID guardrail). |

---

## 3. Known Issues Requiring Resolution / Owner Acceptance

| Issue / Item | Severity | Owner | Required Action |
| --- | --- | --- | --- |
| [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49) `evidence.py` protected-core hash mismatch | **Blocker** | Agent 3 / Owner | **Must fix immediately** (blocks `main` & all tracks) |
| [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50) `.github/CODEOWNERS` line 57 invalid | **Blocker** | Agent 4 | **Must fix immediately** (blocks `main` & all PRs) |
| [#51](https://github.com/rajendrakarukola17-cpu/rayanos/issues/51) `approval.py` Ruff F841 + 6 unformatted files | **Blocker** | Agent 2 | **Must fix immediately** (blocks `Celina CI / lint` & all PRs) |
| [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52) `test_migrate_memory_idempotent.py` TypeError + strict XPASS | **High** | Agent 1 | **Must fix** before any cut |
| [#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53) Dependabot paths + `pytest==8.3.4` (`PYSEC-2026-1845`) | **Medium** | Agent 4 | **Must fix** before `0.1.0` |
| [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37), [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) (partial), [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39), [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) | Medium / Low | Agents 1 / 3 / 4 | Fix `#38`/`#39` before `0.1.0`; fix `#37`/`#40` before `1.0` |
| Close verified-fixed GitHub issues (`#34`, `#36`, `#41`, `#45`) & superseded PR `#16` | Hygiene | Maintainer | Verify & close after `#49` re-pin lands |
| Rebase & merge pending PRs `#42` & `#44` | Pending work | Agents 1 / 4 | Rebase after `#49`–`#51` turn `main` green |
| G4 bare-metal Ubuntu 26.04 LTS & 8 GB hardware gate | High (for GA) | Repo Owner | Run `macubuntu/tools/hardware-release-gate.sh` on real hardware before GA |

---

## 4. Exact Release Cut Commands (Once Go Conditions Are Met)

Run from a **clean, fresh clone** of `main` on Python 3.12 after all blocking issues above are closed and ALL CI workflows are green on the target commit:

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
ruff check --select F,E9,B features/celina/celina_pkg tests/
ruff format --check features/celina/celina_pkg tests/
bandit -r features/celina/celina_pkg -ll -q
for req in features/celina/requirements.txt features/celina/requirements-optional.txt requirements-dev.txt tools/requirements-tier-b.txt; do
  pip-audit --no-deps --disable-pip -r "$req"
done
PYTHONPATH=features/celina pytest -q tests/
PYTHONPATH=features/celina pytest -q tests/   # 2nd run: verify zero flakiness
gitleaks detect --source .. --redact --verbose

# 2. Build deterministic release tarball + Debian package (outside git working tree)
VERSION="0.1.0-rc1"   # Replace with approved release tag (0.x or 1.0.0)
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
