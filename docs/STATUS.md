# Project Status (`rayanos` / `macubuntu`)

**Single source of truth for release gates, open P0/P1 defects, and last verified evidence.**
Last independent verification: **2026-12-01** by **Agent 5 (Independent Verifier — Round 2 Hardening Audit, `RY-05`)** against `origin/main` commit `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`, 2 commits past audit baseline `792feb9`; following merged PRs `#111`, `#115`, `#117`, `#118`, `#119`, `#120`).

---

## 1. Live Release Gate Status (G0–G4)

| Gate | Scope | Status | Summary & Evidence (`f8c724b`) |
| --- | --- | --- | --- |
| **G0 — Repository Hygiene & Supply Chain** | Clean git tree, no leaked secrets/logs/archives, protected hashes, pinned deps, `pip-audit`, root `LICENSE` | **CONDITIONAL (0 CVEs; root `LICENSE` missing — `NEW-07`)** | - **`pip-audit` clean across all 6/6 `requirements*.txt` files (0 vulnerabilities):** `requests==2.34.2` (`#104`) and `filelock==4.3.2` (`tools/requirements-ci.txt`) pass `pip-audit --no-deps --disable-pip`.<br>- Governance checks verified on `f8c724b`: `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK** `5ebf8fb45183b9a1...`), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**`4.4.0` OK**).<br>- **Open Owner Decision (`NEW-07`):** No root `LICENSE` file exists yet (see `docs/LICENSE_DECISION.md`). |
| **G1 — Static Analysis, Types, Imports & Tests** | `ruff`, `bandit -ll/-lll`, `verify_layer.sh`, `classify_modules.py`, full `pytest` | **FAIL (1 Bandit Medium `B608` on `main`)** | - **Passing on `f8c724b`:** `ruff check --select F,E9,B` (**PASS**), `ruff format --check` (**283 files formatted**), `classify_modules.py --check` (**273 modules, 0 violations**), `ops/bin/verify_layer.sh` (**PASS**; 2 host gates + F-27 Python >= 3.12 skipped on Debian 12 sandbox), `Celina CI / security` (**SUCCESS**), `ops-layer / install / rollback / health layer` (**SUCCESS**).<br>- **Live CI Blocker on `main` (`f8c724b`):** `bandit -r celina_pkg/ -ll` **FAILS** with **1 Medium finding** (`B608:hardcoded_sql_expressions` at `macubuntu/features/celina/celina_pkg/telemetry.py:565` — f-string `{reason_expr}` in SQL query; 0 High), breaking `Celina CI / lint`, `lint-and-security-tests`, and `tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean`. Assigned via handoff to Telemetry/Agent 6–7 (`HANDOFF_R2_AGENT5.md`).<br>- **Resolved on this branch (`RY-05`):** 4 `[XPASS(strict)]` failures in `tests/acceptance/test_agent5_adversarial_verification.py` (from PRs `#111`/`#115` merging ahead of Pass 5 PR `#117`) are resolved; all **37/37** Agent 5 acceptance tests now strictly `PASS` with 0 xfails. |
| **G2 — Security & Red-Team Acceptance (Offline Automated)** | Prompt-injection defense, approval broker binding, sandbox isolation, SSRF, file-tool defenses, `#105`–`#107`, Round 2 audit findings | **CONDITIONAL (37/37 acceptance tests PASS; Round 2 P1 fixes in flight)** | - **[#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105) (PR `#110`), [#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106) (PR `#111`), [#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107) (PR `#115`), and Agent 6's 3 pipeline wiring seams (PR `#119`) are ALL `[MERGED]` into `main` and verified passing** in `tests/acceptance/test_agent5_adversarial_verification.py` (**37 passed, 0 xfailed, 0 failed**).<br>- **Round 2 Hardening Audit:** Open P1 defects `RY-01`–`RY-04`, `RY-06`–`RY-07`, and `NEW-01`–`NEW-06` are being fixed across parallel Round 2 agent branches (e.g., PR `#121` for `RY-01`); `RY-05` is addressed on this branch. |
| **G3 — Installer, Upgrade & Rollback Safety (Offline / Dry-Run)** | Dry-run zero side effects, malformed arg rejection, upgrade idempotency, rollback | **MET** *(live host install under G4)* | Dry-run zero side effects, exit-2 input validation, and idempotent FTS DB migration pass within the full `pytest tests/` suite on `f8c724b`. |
| **G4 — Target Host / Hardware / Desktop E2E** | Bare-metal Ubuntu 26.04 LTS install, live `bwrap`, live `celina-approval-broker.service`, live models/voice, 8 GB OOM/soak | **NOT VERIFIED** | Not executed on real hardware or Ubuntu 24.04/26.04 LTS desktop VM. Note: PR `#119` (Agent 6) sealed the 3 pipeline wiring seams (L0 `l0_cache.check()`, ASR→router→TTS emotion bridge, unified SQLite+JSONL telemetry) under mocks, but real-model / real-hardware execution remains `NOT VERIFIED`. |

---

## 2. GitHub Issues & PRs Status (`f8c724b`)

| Issue / PR | Severity | Current State | Round 2 Verification Verdict |
| --- | --- | --- | --- |
| [#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103) | Blocker / CI | `[OPEN]` | **STALE — READY TO CLOSE.** `ruff format --check` passes across all 283 files; the current `Celina CI / lint` failure is an unrelated Bandit `B608` in `celina_pkg/telemetry.py:565`. |
| [#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104) (PR `#114`) | High / Supply Chain | `[CLOSED]` | **VERIFIED FIXED.** All 6/6 `requirements*.txt` files (including `requests==2.34.2` and `filelock==4.3.2`) pass `pip-audit` with 0 vulnerabilities. |
| [#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105) (PR `#110`) | High / Supply Chain | `[CLOSED]` | **VERIFIED FIXED & LOCKED** by 2 passing red-team tests in `test_agent5_adversarial_verification.py`. |
| [#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106) (PR `#111`) | High / Security & Runtime | `[CLOSED]` (PR `#111` `[MERGED]`) | **VERIFIED FIXED & LOCKED** on `f8c724b` (`voice_backends` env scrubbing + `--json`; `gear05.retry_reasoning()` forwarding `keep_alive=0`). |
| [#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107) (PR `#115`) | High / Security, OOM & Runtime | `[CLOSED]` (PR `#115` `[MERGED]`) | **VERIFIED FIXED & LOCKED** on `f8c724b` (Git LFS pointer rejection in `main_brain` & `dispatch`, `server.unload()` before `main_brain.wake()`, untrusted-data framing in `prompts.assemble()`). |
| PR [#118](https://github.com/rajendrakarukola17-cpu/rayanos/pull/118), [#119](https://github.com/rajendrakarukola17-cpu/rayanos/pull/119), [#120](https://github.com/rajendrakarukola17-cpu/rayanos/pull/120) | Features / Wiring | `[MERGED]` | **MERGED** into `main` at/before `792feb9` (control-centre YAML registry + event tail + `get_trend()`; Agent 6 sealed L0/emotion/telemetry seams; pipeline event coverage). Note: `telemetry.py:565` introduced Bandit Medium `B608`. |
| PR [#121](https://github.com/rajendrakarukola17-cpu/rayanos/pull/121) | P1 / Round 2 (`RY-01`) | `[OPEN]` | Agent 1 fix for `llama_server.sleep()` returning `False` on failure (in review). |
| [#10](https://github.com/rajendrakarukola17-cpu/rayanos/issues/10) | Info / Ops | `[OPEN]` | History rewrite notice (informational). |

---

## 3. Last Independent Evidence Run (`f8c724b`, 2026-12-01)

- **Target commit:** `origin/main` `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1`
- **GitHub Actions on `f8c724b` (before this PR):**
  - `Celina CI`: `security` **SUCCESS**; `lint` **FAILURE** (`Bandit security scan`: `B608` at `celina_pkg/telemetry.py:565`); `test` **SKIPPED** (blocked by `lint`)
  - `ops-layer`: `install / rollback / health layer` **SUCCESS**; `macubuntu test suite` **FAILURE** (4 `[XPASS(strict)]` in `test_agent5_adversarial_verification.py` + `test_bandit_ll_is_clean`)
  - `macubuntu Security, Reliability & Hardware CI`: `lint-and-security-tests` **FAILURE** (`Bandit Medium+` at `celina_pkg/telemetry.py:565`)
- **Local Verification (`/tmp/r2-a5-venv`, Python 3.11.2, `pytest==9.0.3`, `ruff==0.17.6`, `bandit==1.8.0`):**
  - `ruff check --select F,E9,B celina_pkg/ tools/ ../../tools/`: **PASS**
  - `ruff format --check celina_pkg/ tools/`: **PASS** (283 files formatted)
  - `bandit -r celina_pkg/ -ll`: **FAIL** — 1 Medium (`B608` at `celina_pkg/telemetry.py:565`), 0 High (out of Agent 5 write scope; handoff filed in `HANDOFF_R2_AGENT5.md`)
  - `pip-audit --no-deps --disable-pip` across all 6 `requirements*.txt` files: **PASS** (0 vulnerabilities)
  - Governance & ops checks: `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**`4.4.0` OK**), `classify_modules.py --check` (**273 modules, 0 violations**), `ops/bin/verify_layer.sh` (**PASS**).
  - `tests/acceptance/test_agent5_adversarial_verification.py` (with `RY-05` regression test & `#106`/`#107` un-xfailed): **37 passed, 0 failed, 0 xfailed**.
  - Full `pytest -q -W ignore tests/` on this branch: only 1 failure remains across the entire suite (`tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean` from `telemetry.py:565` `B608`; zero new failures introduced).

---

## 4. Stale / Scratch Files Inventory (Outside Agent 5 Write Scope)

- Root handoff/scratch files on `main` (recommend moving under `notes/` or pruning before tagging): `HANDOFF_AGENT1.md`–`HANDOFF_AGENT6.md`, `HANDOFF_AGENT7_SESSION2.md`, `HANDOFF_PIN_DRIFT.md`, `HANDOFF_R2_AGENT*.md`, `macubuntu-tools-package-plan.md`, `macubuntu-tools-package-proposed.diff`, `macubuntu-pending-tests/`.
- Superseded historical status files: `notes/release/READINESS.md`, `notes/release/STATE.md`, `macubuntu/audit-reports/FINAL.md`.
