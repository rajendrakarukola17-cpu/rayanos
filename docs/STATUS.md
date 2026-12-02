# Project Status (`rayanos` / `macubuntu`)

**Single source of truth for release gates, open P0/P1 defects, and last verified evidence.**
Last independent verification: **2026-12-01** by **Agent 5 (Independent Verifier)** against `origin/main` commit `5613c845508d735065631bf57ece84283b7d88d9`.

---

## 1. Live Release Gate Status (G0–G4)

| Gate | Scope | Status | Summary & Evidence |
| --- | --- | --- | --- |
| **G0 — Repository Hygiene & Supply Chain** | Clean git tree, no leaked secrets/logs/archives, protected hashes, pinned deps, `pip-audit`, `gitleaks` | **NOT MET** (locally `gitleaks` `NOT VERIFIED`; open PR `#33` stages `.log`/`.tar.gz`; MCP entries still `@latest`) | Protected hashes 6/6 OK, `validate_configs.py` 3/3 OK, `manifest_integrity.py` OK, `validate_codeowners.py` OK, `pip-audit` 0 vulns across 4 requirements files, CI `celina-ci` `gitleaks` pass (`46839411275`). Open gaps: 8 disabled MCP entries contain `@latest`/`sha256:placeholder-verify-before-enable`; `bandit -ll` fails on `plugins/self_heal.py:332` ([#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39)). |
| **G1 — Static Analysis, Types & Unit/Acceptance Suites** | `ruff`, `mypy --strict`, `bandit -ll`, `verify_layer.sh`, `check_imports` (static + runtime), 2x flakiness pytest | **NOT MET** | CI Python 3.12 workflows all green on `5613c84` (`CI` `46839411310`, `ops-layer` `46839411366`, `celina-ci` `46839411275`). **Fails G1 because:** (1) `bandit -ll` exits 1 (1 Medium B108 in `self_heal.py:332`, [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39)), (2) `check_imports.py --runtime` is not run in CI and requires Python >= 3.12 (`NOT VERIFIED`), (3) local sandbox runs Python 3.11.2 (6 Stage 00 Python >= 3.12 preflight failures; 0 flakiness across 2 full runs of 3,879 tests). |
| **G2 — Security & Red-Team Acceptance** | Prompt-injection defense, approval broker binding, sandbox isolation, SSRF, file-tool path/symlink defenses | **NOT MET** | Core fail-closed defaults hold (`_trusted_issuer_available() == False`, symlink/traversal blocked, 32-thread replay race allows <= 1, EvidenceLedger tamper fails closed). **Blocked by 3 HIGH and 2 MEDIUM findings:** [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34), [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35), [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41), [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36), [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40). |
| **G3 — Installer, Upgrade & Rollback Safety** | Dry-run zero side effects, malformed arg rejection, upgrade idempotency, rollback | **NOT MET** | `install.sh --dry-run --profile macos-only` is idempotent with zero HOME mutation (3x offline + read-only HOME) and preserves v4.3 secrets. **Blocked by:** [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37) (`migrate-memory-v45.py` crashes on 2nd in-place run) and [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) (`install.sh` accepts empty `--profile`, metachars in `TARGET_USER`/`--name`, and unmatched `--only 999`). |
| **G4 — Target Host / Hardware / Desktop E2E** | Bare-metal Ubuntu 26.04 LTS install, live `bwrap`, live Whisper STT, live LibreOffice UNO, live AT-SPI2, 8 GB OOM/soak | **NOT VERIFIED** | No bare-metal Ubuntu 26.04 LTS desktop VM or 8 GB hardware gate run exists in CI (`bwrap`, `shellcheck`, desktop D-Bus/Audio/GUI tests are skipped or unexecuted). |

---

## 2. Open Issues (P0 / P1 / P2 Backlog)

| Issue | Severity | Component | Summary | Owner |
| --- | --- | --- | --- | --- |
| [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34) | **High (P1)** | `landlock_policy.py`, `self_healing.py`, `mcp_loader.py` | Ambient `os.environ` (API secrets, `PYTHONSTARTUP`, `LD_PRELOAD`) leaks into sandboxed child subprocesses. | Agent 2 / Agent 3 |
| [#35](https://github.com/rajendrakarukola17-cpu/rayanos/issues/35) | **High (P1)** | `connectors/base.py` *(protected core)* | `_http_request()` lacks resolved-IP pinning (DNS rebinding TOCTOU) and per-hop SSRF validation when `allow_redirects=True`. | Agent 2 |
| [#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41) | **High (P1)** | `approval.py` *(protected core)* | `ApprovalToken` lacks HMAC/broker issuer binding; self-constructed in-process tokens pass `verify_and_consume()`. | Agent 2 |
| [#36](https://github.com/rajendrakarukola17-cpu/rayanos/issues/36) | **Medium (P2)** | `evidence.py`, `router.py` | Zero-width chars (`\u200b`) and Cyrillic homoglyphs evade `detect_prompt_injection()`; `</tool_result>` unescaped in `_sanitize_tool_prompt_content()`. | Agent 2 / Agent 3 |
| [#37](https://github.com/rajendrakarukola17-cpu/rayanos/issues/37) | **Medium (P2)** | `tools/migrate-memory-v45.py` | Second in-place run crashes (`sqlite3.OperationalError: table compiled_knowledge_fts already exists`) because `CREATE VIRTUAL TABLE` is missed. | Agent 1 / Agent 3 |
| [#38](https://github.com/rajendrakarukola17-cpu/rayanos/issues/38) | **Medium (P2)** | `install.sh` | Accepts `--profile ''`, shell metacharacters in `TARGET_USER`/`--name`/`--nickname`, and unmatched `--only 999` without error. | Agent 1 |
| [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39) | **Medium (P2)** | `plugins/self_heal.py:332` | `bandit -ll` exits 1 (`Medium B108`) because Ruff moved `# nosec B108` to line 333. | Agent 4 / Agent 3 |
| [#40](https://github.com/rajendrakarukola17-cpu/rayanos/issues/40) | **Low (P3)** | `tools/__init__.py` | `read_file('/tmp/a\x00b')` raises unhandled `ValueError: embedded null byte` instead of returning `"Error: ..."`. | Agent 3 |
| [#10](https://github.com/rajendrakarukola17-cpu/rayanos/issues/10) | **Info / Ops** | Git history | Notice: history rewritten on 2026-12-01 (secret purge); collaborators must re-clone. | Repo Owner |

---

## 3. Open / Untested Pull Requests

| PR | Branch | Status | Assessment |
| --- | --- | --- | --- |
| [#33](https://github.com/rajendrakarukola17-cpu/rayanos/pull/33) | `arena/8de258f9-rayanos` | **OPEN (not merged, not tested on `main`)** | **Do NOT merge as-is:** commits ~80 raw `.log` files and `notes/macubuntu-step1-backup.tar.gz`, violating the no-logs/no-archives policy. |
| [#16](https://github.com/rajendrakarukola17-cpu/rayanos/pull/16) | `arena/2842532e-rayanos` | **OPEN (not merged, superseded)** | Superseded by later merged broker/fail-closed PRs on `main`; recommend closing. |

---

## 4. Last Independent Evidence Run

- **Target commit:** `origin/main` `5613c845508d735065631bf57ece84283b7d88d9`
- **Local fresh clone (`uid=1001`, Debian 12, Python 3.11.2, `pytest-asyncio==0.24.0`):**
  - `PYTHONPATH=features/celina pytest -q -W ignore tests/` (2 consecutive runs): **3,879 collected — 3,869 passed, 6 failed (all Stage 00 Python >= 3.12 preflight), 4 skipped, 0 errors; 0 flakiness (empty diff between Run 1 & Run 2).**
  - WP2 adversarial suite (`tests/acceptance/test_agent5_adversarial_verification.py`): **121 passed, 10 strict xfailed (tracking `#34`, `#36`–`#38`, `#40`, `#41`), 0 failed** across `tests/acceptance/`.
  - `ruff check --select F,E9,B` & `ruff format --check`: **PASS** (250 files).
  - `bandit -lll`: **PASS** (0 High). **`bandit -ll`: FAIL** (exit 1, 1 Medium B108 at `plugins/self_heal.py:332`).
  - `pip-audit --no-deps --disable-pip`: **0 vulnerabilities** across all 4 requirements files.
  - `update_protected_hashes.py --check`: **6/6 OK**; `validate_configs.py`: **3/3 OK**; `manifest_integrity.py --verify`: **OK**; `validate_codeowners.py`: **OK**.
  - `ops/bin/verify_layer.sh`: **PASS** (3 skipped locally: `shellcheck`, `check_imports` Python >= 3.12, Debian 12 host gates).
  - `check_imports.py --static` / `--runtime`: **EXIT 2 locally** (requires Python >= 3.12); `--runtime` `NOT VERIFIED` anywhere.
  - `gitleaks`: **NOT VERIFIED locally** (binary absent); passed in CI `celina-ci.yml`.
- **GitHub Actions on `5613c84` (Ubuntu 24.04, Python 3.12):**
  - `CI` (`46839411310`): **success**
  - `ops-layer` (`46839411366`): **success**
  - `macubuntu Security, Reliability & Hardware CI` (`46839411275`): **success**

---

## 5. Stale Status Files Inventory (Outside Agent 5 Write Scope)

The following files predate commit `5613c84` and contain superseded metrics or contradictory claims. They live outside Agent 5's owned documentation paths and should be archived or deleted by the repository owner / Agent 4:

- `macubuntu-pending-work.md` (stale pre-hardening backlog)
- `macubuntu-pending-tests` (stale test tracking artifact)
- `notes/macubuntu-pending-test-failures.csv` (superseded failure log)
- `notes/release/READINESS.md` & `notes/release/STATE.md` (superseded by `docs/RELEASE_READINESS.md` & `docs/STATUS.md`)
- `macubuntu/audit-reports/FINAL.md` (claims `0 Medium` Bandit findings — contradicted by [#39](https://github.com/rajendrakarukola17-cpu/rayanos/issues/39) — and predates Agent 5 red-team findings [#34](https://github.com/rajendrakarukola17-cpu/rayanos/issues/34)–[#41](https://github.com/rajendrakarukola17-cpu/rayanos/issues/41))
