# Project Status (`rayanos` / `macubuntu`)

**Single source of truth for release gates, open P0/P1 defects, and last verified evidence.**
Last independent verification: **2026-12-02** by **Agent 5 (Independent Verifier — Re-Run Pass 2)** against `origin/main` commit `61a4963498ddaa461d047f77d346256d270c31e9` (following merged PRs `#43`, `#33`, `#46`, `#47`, `#48`).

---

## 1. Live Release Gate Status (G0–G4)

| Gate | Scope | Status | Summary & Evidence (`61a4963`) |
| --- | --- | --- | --- |
| **G0 — Repository Hygiene & Supply Chain** | Clean git tree, no leaked secrets/logs/archives, protected hashes, pinned deps, `pip-audit`, `gitleaks` | **NOT MET (REGRESSED)** | **Improved since `5613c84`:** PR `#33` deleted all ~80 `.log` files & `notes/macubuntu-step1-backup.tar.gz` (**0 tracked**); PR `#46` eliminated all `@latest` / placeholder hashes in `mcp-servers.json`; CI `security` (`gitleaks` & `bandit -lll`) passed on `61a4963` (`46862345168`).<br>**Blocked by new regressions:** (1) Protected-core hash mismatch on `evidence.py` (`update_protected_hashes.py --check` exit 1, [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49)), (2) `.github/CODEOWNERS` line 57 broken (`validate_codeowners.py` exit 1, [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50)), (3) `.github/dependabot.yml` missing `/macubuntu/` prefix & `requirements-dev.txt` pins `pytest==8.3.4` (`PYSEC-2026-1845`, `pip-audit` exit 1, [#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53)). Local `gitleaks` remains `NOT VERIFIED`. |
| **G1 — Static Analysis, Types & Unit/Acceptance Suites** | `ruff`, `mypy --strict`, `bandit -ll`, `verify_layer.sh`, `check_imports` (static + runtime), 2x flakiness pytest | **NOT MET (MAIN CI RED)** | **Active CI failures on `main` (`61a4963`):**<br>- `macubuntu Security, Reliability & Hardware CI` (`46862345258`): **FAIL** (`CODEOWNERS`, [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50)).<br>- `Celina CI` (`46862345168`): **FAIL** (`Ruff check F841` in `approval.py:587-588` + 6 unformatted `celina_pkg` files, [#51](https://github.com/rajendrakarukola17-cpu/rayanos/issues/51)).<br>- `ops-layer` (`46862345159`): reported `success` ONLY because `ops-layer.yml` runs full pytest with `\|\| true`.<br>- Local fresh-clone 2x flakiness check (`uid=1001`, Python 3.11.2): **4,014 tests — 3,995 passed, 12 failed (6 real `main` failures + 6 local Python 3.11.2 Stage 00 preflight), 7 skipped/xfailed, 0 errors; 0 flakiness**. `bandit -ll` still fails ([#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39)). `check_imports.py --runtime` remains `NOT VERIFIED`. |
| **G2 — Security & Red-Team Acceptance** | Prompt-injection defense, approval broker binding, sandbox isolation, SSRF, file-tool path/symlink defenses | **NOT MET (MAJOR PROGRESS)** | **Verified FIXED on `main` (`61a4963`):** [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34) (scrubbed child env in Landlock/self-healing/MCP), [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35) (connector SSRF IP-pinning & redirect validation — closed), [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) (HMAC issuer-bound `ApprovalToken` + `approval_broker_daemon.py`), [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36) (zero-width/homoglyph & `</tool_result>` sanitization), [#45](https://github.com/rajendrakarukola17-cpu/rayanos/issues/45) (`gear0_utils` dispatch — 56/56 pass).<br>**Remaining blockers:** [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49) (`evidence.py` unpinned protected-core hash), [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) (`read_file` NUL-byte `ValueError`), and live systemd/socket broker E2E verification on Ubuntu desktop. |
| **G3 — Installer, Upgrade & Rollback Safety** | Dry-run zero side effects, malformed arg rejection, upgrade idempotency, rollback | **NOT MET** | PR `#47` fixed `install.sh --profile ''` (exit 2), **but** left `--only 999` exiting `0` and `TARGET_USER`/`--name` metachars unvalidated ([#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38)), broke `test_agent5_adversarial_verification.py::test_installer_rejects_empty_profile_string` via `[XPASS(strict)]`, added a crashing `test_migrate_memory_idempotent.py` (`TypeError`, [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52)), and did **not** fix `migrate-memory-v45.py:246` (`CREATE VIRTUAL TABLE`, [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37)). |
| **G4 — Target Host / Hardware / Desktop E2E** | Bare-metal Ubuntu 26.04 LTS install, live `bwrap`, live broker daemon, Whisper STT, LibreOffice UNO, AT-SPI2, 8 GB OOM/soak | **NOT VERIFIED** | No bare-metal Ubuntu 26.04 LTS desktop VM or 8 GB hardware gate run exists in CI (`bwrap`, `shellcheck`, desktop D-Bus/Audio/GUI/broker daemon live tests are skipped or unexecuted). |

---

## 2. Open Issues (Current Pending Backlog on `61a4963`)

### Active Blockers & Unfixed Defects (Must Fix)

| Issue | Severity | Component | Summary | Owner |
| --- | --- | --- | --- | --- |
| [#49](https://github.com/rajendrakarukola17-cpu/rayanos/issues/49) | **Blocker (P0)** | `evidence.py` / `protected_hashes.json` | PR `#48` modified protected core `evidence.py` without re-pinning `protected_hashes.json`; fails `update_protected_hashes.py --check` + 3 test suites on `main`. | Agent 3 / Core Owner |
| [#50](https://github.com/rajendrakarukola17-cpu/rayanos/issues/50) | **Blocker (P0)** | `.github/CODEOWNERS:57` | Stale pattern `/macubuntu/.github/dependabot.yml` after PR `#33` moved it to root; fails `macubuntu Security, Reliability & Hardware CI` on `main` & all PRs. | Agent 4 |
| [#51](https://github.com/rajendrakarukola17-cpu/rayanos/issues/51) | **Blocker (P0)** | `approval.py:587-588` + 5 `celina_pkg` files | `Ruff check (F841)` and `ruff format` fail on `main` after PR `#46`, breaking `Celina CI / lint` on `main` & all PRs (note `approval.py` is protected core). | Agent 2 |
| [#52](https://github.com/rajendrakarukola17-cpu/rayanos/issues/52) | **High (P1)** | `tests/test_migrate_memory_idempotent.py` & `test_agent5_adversarial_verification.py` | PR `#47`'s own test crashes with `TypeError` on `main`, `#37` remains unfixed, and `test_installer_rejects_empty_profile_string` fails `[XPASS(strict)]`. | Agent 1 |
| [#53](https://github.com/rajendrakarukola17-cpu/rayanos/issues/53) | **Medium (P2)** | `.github/dependabot.yml` & `macubuntu/requirements-dev.txt` | Root Dependabot paths missing `/macubuntu/` prefix (6 failing runs on `main`); `requirements-dev.txt` pins `pytest==8.3.4` (`PYSEC-2026-1845`, `pip-audit` exit 1). | Agent 4 |
| [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37) | **Medium (P2)** | `tools/migrate-memory-v45.py:246` | Still crashes on 2nd in-place run (`table compiled_knowledge_fts already exists` on `CREATE VIRTUAL TABLE`). | Agent 1 / Agent 3 |
| [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) | **Medium (P2)** | `install.sh` *(partially fixed)* | `--profile ''` fixed by PR `#47`, but `--only 999` still exits `0` and `TARGET_USER`/`--name`/`--nickname` still accept shell metacharacters. | Agent 1 |
| [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39) | **Medium (P2)** | `plugins/self_heal.py:332` | `bandit -ll` still exits 1 (`Medium B108`, misaligned `# nosec B108`). | Agent 4 / Agent 3 |
| [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) | **Low (P3)** | `tools/__init__.py:1645` | `read_file('/tmp/a\x00b')` still raises unhandled `ValueError: embedded null byte`. | Agent 3 |
| [#10](https://github.com/rajendrakarukola17-cpu/rayanos/issues/10) | **Info / Ops** | Git history | Notice: history rewritten on 2026-12-01 (secret purge); collaborators must re-clone. | Repo Owner |

### Verified Fixed on `main` (`61a4963`)

| Issue | Status | Fixed By | Verification Evidence (`61a4963`) |
| --- | --- | --- | --- |
| [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34) | Open (verified fixed — ready to close) | PR `#46` (`9abfc1d`) | `test_landlock_subprocess_strips_ambient_secrets_and_loader_vars` & `test_self_healing_sandbox_strips_ambient_secrets` **PASSED**. |
| [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35) | **CLOSED** | PR `#46` (`9abfc1d`) | `test_connector_ssrf_toctou.py` added & verified. |
| [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) | Open (verified fixed — ready to close) | PR `#46` (`9abfc1d`) | `test_self_forged_approval_token_without_broker_rejected` **PASSED**. |
| [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36) | Open (linked to `#49`) | PR `#48` (`61a4963`) | All 3 prompt-injection obfuscation & `</tool_result>` tests **PASSED** *(keep open until `#49` re-pins `evidence.py` hash)*. |
| [#45](https://github.com/rajendrakarukola17-cpu/rayanos/issues/45) | Open (ready to close) | PR `#48` (`61a4963`) | `pytest -k gear0 tests/`: **56/56 PASSED**. |

---

## 3. Open / Untested Pull Requests

| PR | Branch | Status | Assessment |
| --- | --- | --- | --- |
| [#42](https://github.com/rajendrakarukola17-cpu/rayanos/pull/42) | `arena/eec8b006-rayanos` | **OPEN (not merged)** | Agent 1 installer safety / unit hardening / update atomicity / ops runbook. Currently failing CI on inherited `main` breakages (`CODEOWNERS`, `ruff`, `baseline`). Needs rebase once `#49`–`#51` are fixed. |
| [#44](https://github.com/rajendrakarukola17-cpu/rayanos/pull/44) | `arena/fb0eb344-rayanos` | **OPEN (not merged)** | Agent 4 WP2 (module map, boundaries, optional-dep & silent-failure gates, GTK laziness). Passed `ops-layer`; needs rebase on `main` once `#49`–`#51` are fixed. |
| [#16](https://github.com/rajendrakarukola17-cpu/rayanos/pull/16) | `arena/2842532e-rayanos` | **OPEN (superseded)** | Superseded by merged PR `#46` (`9abfc1d`); recommend closing. |

---

## 4. Last Independent Evidence Run (`61a4963`, 2026-12-02)

- **Target commit:** `origin/main` `61a4963498ddaa461d047f77d346256d270c31e9`
- **Fresh clone (`uid=1001`, Debian 12, Python 3.11.2):**
  - `PYTHONPATH=features/celina pytest -q -W ignore tests/` (2 consecutive runs): **4,014 collected — 3,995 passed, 12 failed, 7 skipped/xfailed, 0 errors; 0 flakiness (empty diff between Run 1 & Run 2).**
    - **6 real `main` failures:** 3 protected-core `evidence.py` hash mismatch failures (`#49`), 1 `CODEOWNERS` failure (`#50`), 1 `test_migrate_memory_idempotent.py` `TypeError` (`#52`), 1 `[XPASS(strict)]` on `test_installer_rejects_empty_profile_string` (`#52`).
    - **6 local Python 3.11.2 failures:** Stage 00 Python >= 3.12 preflight (expected on Python 3.11.2).
  - `update_protected_hashes.py --check`: **FAIL (exit 1)** — `evidence.py` hash mismatch (`#49`).
  - `validate_codeowners.py`: **FAIL (exit 1)** — line 57 `/macubuntu/.github/dependabot.yml` (`#50`).
  - `ruff check --select F,E9,B features/celina/celina_pkg`: **FAIL (exit 1)** — 2 `F841` errors in `approval.py:587-588` (`#51`).
  - `ruff format --check features/celina/celina_pkg`: **FAIL (exit 1)** — 6 files unformatted (`#51`).
  - `bandit -lll`: **PASS (0 High)**. **`bandit -ll`: FAIL (exit 1)** — 1 Medium B108 at `plugins/self_heal.py:332` (`#39`).
  - `pip-audit --no-deps --disable-pip`: **0 vulns** on `requirements.txt`, `requirements-optional.txt`, `tools/requirements-tier-b.txt`; **FAIL (exit 1)** on `requirements-dev.txt` (`pytest 8.3.4` `PYSEC-2026-1845`, `#53`).
  - `validate_configs.py` (3/3 OK), `manifest_integrity.py --verify` (OK), `check_tool_pins_sync.py` (OK), `check_version_consistency.py` (OK `4.4.0`), `ops/bin/verify_layer.sh` (PASS with 3 local skips).
  - `check_imports.py --static` / `--runtime`: **EXIT 2 locally** (Python 3.11.2); `--runtime` remains **`NOT VERIFIED`**.
  - `gitleaks`: **NOT VERIFIED locally**; passed in CI `Celina CI / security` (`46862345168`).
- **GitHub Actions on `61a4963` (Ubuntu 24.04, Python 3.12):**
  - `macubuntu Security, Reliability & Hardware CI` (`46862345258`): **FAILURE** (`CODEOWNERS`)
  - `Celina CI` (`46862345168`): **FAILURE** (`lint`: Ruff F841; `security` passed; `test` skipped due to `lint` failure)
  - `ops-layer` (`46862345159`): **SUCCESS** *(note: `macubuntu test suite` masks full pytest failures with `|| true`)*

---

## 5. Stale Status Files Inventory (Outside Agent 5 Write Scope)

- PR `#33` moved several legacy docs into `docs/history/` (`docs/history/macubuntu-pending-work.md`, etc.) and purged all ~80 `.log` files + `notes/macubuntu-step1-backup.tar.gz`.
- Remaining superseded status files outside Agent 5's write scope: `notes/release/READINESS.md`, `notes/release/STATE.md`, `macubuntu/audit-reports/FINAL.md` (claims `0 Medium` Bandit findings, contradicted by `#39`).
