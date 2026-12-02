# Project Status (`rayanos` / `macubuntu`)

**Single source of truth for release gates, open P0/P1 defects, and last verified evidence.**
Last independent verification: **2026-12-02** by **Agent 5 (Independent Verifier — Pass 3)** against `origin/main` commit `9db8c38cb6ed15b3103ad43193423f65fbf9719b` (following merged PRs `#42`, `#44`, `#46`–`#65`, and `#82`).

---

## 1. Live Release Gate Status (G0–G4)

| Gate | Scope | Status | Summary & Evidence (`9db8c38`) |
| --- | --- | --- | --- |
| **G0 — Repository Hygiene & Supply Chain** | Clean git tree, no leaked secrets/logs/archives, protected hashes, pinned deps, `pip-audit`, `gitleaks` | **MET** *(local `gitleaks` CI-verified)* | `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**OK `4.4.0`**), `pip-audit --no-deps --disable-pip` (**0 vulnerabilities** across all 4 requirements files including `requirements-dev.txt` with `pytest==9.0.3`), CI `Celina CI / security` (`46914579725`, `gitleaks`) **SUCCESS**, 0 tracked `.log`/`.tar.gz`, 0 `@latest`/placeholder MCP entries, all 3 Dependabot workflows **SUCCESS**. |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | `ruff`, `mypy --strict`, `bandit -ll`, `verify_layer.sh`, `check_imports` (static + runtime), 2x flakiness pytest | **MET** | **3/3 GitHub Actions workflows on `9db8c38` (Ubuntu 24.04, Python 3.12) are `SUCCESS`:**<br>- `macubuntu Security, Reliability & Hardware CI` (`46914579666`): **SUCCESS** (`mypy --strict`, `ruff`, `pip-audit`, `CODEOWNERS`, `protected_hashes`, full pytest + coverage >= 80%).<br>- `ops-layer` (`46914579689`): **SUCCESS** (`verify_layer.sh`, `check_imports.py --static`, **`check_imports.py --runtime`**).<br>- `Celina CI` (`46914579725`): **SUCCESS** (`lint`, `security`, `test`).<br>- Fresh-clone local checks (`uid=1001`, Python 3.11.2): `ruff check` & `ruff format` **PASS** (254 files), `bandit -lll` & **`bandit -ll` PASS** (0 High, 0 Medium), 2x flakiness pytest: **4,348 tests — 4,337 passed, 6 local Python 3.11 Stage 00 preflight fails (0 real `main` failures), 5 skipped, 0 errors; 0 flakiness**. *(CI hygiene follow-up tracked in [#66](https://github.com/rajendrakarukola17-cpu/rayanos/issues/66): remove `\|\| true` from `ops-layer.yml:135` now that the suite is green.)* |
| **G2 — Security & Red-Team Acceptance (Offline Automated)** | Prompt-injection defense, approval broker binding, sandbox isolation, SSRF, file-tool path/symlink defenses | **MET** *(live desktop broker E2E under G4)* | **29/29** Agent 5 adversarial acceptance tests (`tests/acceptance/test_agent5_adversarial_verification.py`) **PASS with 0 xfails and 0 failures**. All red-team defects verified fixed on `9db8c38`: `#34`, `#35`, `#36`, `#40`, `#41`, `#45`, `#49`, `#51`. |
| **G3 — Installer, Upgrade & Rollback Safety (Offline / Dry-Run)** | Dry-run zero side effects, malformed arg rejection, upgrade idempotency, rollback | **MET** *(live host install under G4)* | PR `#61` + PR `#82` (`9db8c38`) fixed all remaining `#37`, `#38`, `#52`, and `#67` items 2–3: malformed/empty `--profile`, unmatched `--only 999`, shell metachars/control chars in `TARGET_USER`/`--name`/`--nickname` all exit 2; 3x offline + read-only HOME dry-run zero mutations; `migrate-memory-v45.py` idempotent across 3 in-place runs with zero FTS row duplication (`78/78` targeted tests PASS). |
| **G4 — Target Host / Hardware / Desktop E2E** | Bare-metal Ubuntu 26.04 LTS install, live `bwrap`, live `celina-approval-broker.service`, Whisper STT, LibreOffice UNO, AT-SPI2, 8 GB OOM/soak | **NOT VERIFIED** | Not executed on real hardware or an Ubuntu 24.04/26.04 LTS desktop VM (`bwrap`, `shellcheck` locally, live broker systemd/socket E2E, desktop D-Bus/Audio/GUI, and 8 GB `tools/hardware-release-gate.sh` soak remain unverified). |

---

## 2. Open GitHub Issues Status (`9db8c38`)

### Remaining Actionable Items

| Issue | Severity | Status on `9db8c38` | Action Needed |
| --- | --- | --- | --- |
| [#66](https://github.com/rajendrakarukola17-cpu/rayanos/issues/66) | **Low / CI Hygiene** | Open (now unblocked!) | Full pytest is now green on Python 3.12 (`46914579666`); remove `\|\| true` at `.github/workflows/ops-layer.yml:135` so `ops-layer` enforces full pytest directly. |
| [#10](https://github.com/rajendrakarukola17-cpu/rayanos/issues/10) | **Info / Ops** | Open (informational) | Notice: history rewritten on 2026-12-01 (secret purge); collaborators must re-clone. |

### Verified Fixed on `main` (`9db8c38`) — Open GitHub Issues Ready for Maintainer to Close

| Issue | Fixed By | Verification Evidence (`9db8c38`) |
| --- | --- | --- |
| [#67](https://github.com/rajendrakarukola17-cpu/rayanos/issues/67) | PR `#65` (`53cb6a2`) + PR `#82` (`9db8c38`) | `macubuntu Security, Reliability & Hardware CI` (`46914579666`), `ops-layer` (`46914579689`), `Celina CI` (`46914579725`) all **SUCCESS**; 78/78 migrate + installer + WP2 tests PASS; 0 real failures across 4,348 tests. |
| [#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53) | PR `#65` (`53cb6a2`) | All 3 Dependabot workflows **SUCCESS**; `pip-audit` on `requirements-dev.txt` (`pytest==9.0.3`) **0 vulnerabilities**. |
| [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50) | PR `#65` (`53cb6a2`) | `python3 tools/validate_codeowners.py` **OK** (exit 0). |
| [#45](https://github.com/rajendrakarukola17-cpu/rayanos/issues/45) | PR `#48` (`61a4963`) | `gear0` tests **56/56 PASS**. |
| [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) | PR `#46` (`9abfc1d`) | `test_self_forged_approval_token_without_broker_rejected` **PASS** (HMAC issuer-bound tokens + broker daemon). |
| [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34) | PR `#46` (`9abfc1d`) | `test_landlock_subprocess_strips_ambient_secrets_and_loader_vars` & `test_self_healing_sandbox_strips_ambient_secrets` **PASS**. |

*(Already closed on GitHub and re-verified on `9db8c38`: `#35`, `#36`, `#37`, `#38`, `#39`, `#40`, `#49`, `#51`, `#52`.)*

---

## 3. Open Pull Requests (`9db8c38`)

- **Non-Dependabot open PRs:** Only superseded **PR [#16](https://github.com/rajendrakarukola17-cpu/rayanos/pull/16)** (`arena/2842532e-rayanos`, `CONFLICTING`, superseded by merged PR `#46` — recommend closing).
- **Dependabot PRs:** `#68`–`#81` (automated dependency bumps opened after PR `#65` fixed `.github/dependabot.yml` paths).

---

## 4. Last Independent Evidence Run (`9db8c38`, 2026-12-02)

- **Target commit:** `origin/main` `9db8c38cb6ed15b3103ad43193423f65fbf9719b`
- **GitHub Actions on `9db8c38` (Ubuntu 24.04, Python 3.12) — 3/3 SUCCESS:**
  - `macubuntu Security, Reliability & Hardware CI` (`46914579666`): **SUCCESS** (0 failed steps)
  - `ops-layer` (`46914579689`): **SUCCESS** (`verify_layer.sh`, `check_imports.py --static`, `check_imports.py --runtime`, `macubuntu test suite`)
  - `Celina CI` (`46914579725`): **SUCCESS** (`lint`, `security` incl. `gitleaks` & `bandit`, `test`)
- **Fresh clone (`uid=1001`, Debian 12, Python 3.11.2, exact `requirements-dev.txt` + `tools/requirements-ci.txt` pins):**
  - `PYTHONPATH=features/celina pytest -q -W ignore tests/` (2 consecutive runs): **4,348 collected — 4,337 passed, 6 failed (all 6 are expected local Python 3.11.2 Stage 00 Python >= 3.12 preflight checks; 0 real `main` failures), 5 skipped, 0 errors; 0 flakiness (empty set-diff between Run 1 & Run 2).**
  - `tests/acceptance/test_agent5_adversarial_verification.py`: **29 passed, 0 failed, 0 xfailed**.
  - `tests/test_migrate_memory_idempotent.py` + `tests/test_migrate_memory_idempotent_v45.py` + `tests/test_installer_input_validation.py` + `tests/acceptance/test_agent5_adversarial_verification.py`: **78/78 passed**.
  - `ruff check --select F,E9,B features/celina/celina_pkg tools/`: **PASS**; `ruff format --check features/celina/celina_pkg`: **PASS** (254 files).
  - `bandit -lll` & **`bandit -ll`**: **PASS** (0 High, 0 Medium).
  - `pip-audit --no-deps --disable-pip`: **0 vulnerabilities** across all 4 requirements files.
  - `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**OK `4.4.0`**), `ops/bin/verify_layer.sh` (**PASS**, 3 local non-target skips).
  - Tracked `.log` / `.tar.gz` count: **0**.
  - `gitleaks`: **NOT VERIFIED locally** (binary absent); **PASS** in CI `Celina CI / security` (`46914579725`).

---

## 5. Stale Status Files Inventory (Outside Agent 5 Write Scope)

- Legacy pending logs and archives were purged in PR `#33`.
- Remaining superseded status files outside Agent 5's write scope: `notes/release/READINESS.md`, `notes/release/STATE.md`, `macubuntu/audit-reports/FINAL.md`.
