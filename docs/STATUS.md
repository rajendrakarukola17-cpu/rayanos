# Project Status (`rayanos` / `macubuntu`)

**Single source of truth for release gates, open P0/P1 defects, and last verified evidence.**
Last independent verification: **2026-12-02** by **Agent 5 (Independent Verifier — Pass 4 Deep Audit)** against `origin/main` commit `43309d1` (following merged PRs `#84`–`#100`, with PR `#101` open).

---

## 1. Live Release Gate Status (G0–G4)

| Gate | Scope | Status | Summary & Evidence (`43309d1`) |
| --- | --- | --- | --- |
| **G0 — Repository Hygiene & Supply Chain** | Clean git tree, no leaked secrets/logs/archives, protected hashes, pinned deps, `pip-audit`, `gitleaks` | **FAIL (Regressed)** | Protected hashes (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py` (**OK**), `version_consistency` (**`4.4.0` OK**), 0 tracked `.log`/`.tar.gz`, 0 `@latest`/placeholder MCP entries.<br>**Regressions / Gaps blocking G0:**<br>1. **[#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104):** `pip-audit --no-deps --disable-pip -r macubuntu/tools/requirements-ci.txt` **FAILS** with **2 CVEs** in `requests==2.32.3` (`PYSEC-2026-1872`, `PYSEC-2026-2275`, also hardcoded in `.github/workflows/ci.yml:32`) + 7-package CI pin drift omitted from `check_tool_pins_sync.py`.<br>2. **[#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105):** `download_models.py --verify-sha` fails **open** when `pinned_sha is None` (all 27+ models), downloads non-atomically, omits 22 Agent 4 models from `UNVERIFIED_FILENAMES`, and `--only` wipes `SHA256SUMS.gear0`. |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | `ruff`, `mypy --strict`, `bandit -ll`, `verify_layer.sh`, `check_imports` (static + runtime), 2x flakiness pytest | **FAIL (Regressed)** | - **Huge wins since Pass 3:** PR `#88` (`#66`) removed `\|\| true` from `.github/workflows/ops-layer.yml:161`; fresh-clone 2x flakiness run on `43309d1` executed **4,963 tests: 4,953 passed, 0 failed, 0 errors, 10 skipped, 0 flakiness** (even on Python 3.11.2); `bandit -ll` **0 High / 0 Medium**; `ops-layer` (`46937130513`) & `macubuntu Security, Reliability & Hardware CI` (`46937130526`) **SUCCESS**.<br>- **Regression blocking G1 — [#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103):** PRs `#99` & `#100` were merged with `Celina CI / lint` **FAILING** (`ruff format --check` fails on `briefing.py`, `dispatch.py`, `download_models.py`, `prompts.py`) and `Celina CI / test` **SKIPPED**. `Celina CI` on `main` (`04f35cb`, `43309d1`) was **CANCELLED** and has not passed since PR `#98` (`1e4bdb1`). |
| **G2 — Security & Red-Team Acceptance (Offline Automated)** | Prompt-injection defense, approval broker binding, sandbox isolation, SSRF, file-tool path/symlink defenses | **CONDITIONAL / NEW GAPS** | All **29/29** existing Agent 5 adversarial acceptance tests (`tests/acceptance/test_agent5_adversarial_verification.py`) **PASS (0 xfails)** for the core runtime.<br>**New defects in PR `#97`/`#99`/`#100` opt-in paths:**<br>- **[#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106):** `voice_backends.py` leaks ambient secrets to child subprocesses (`#34` regression), passes typo `"---json"`, and has unguarded `-t` arg.<br>- **[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107):** `prompts.py` dumps untrusted `evidence` & `web_fetch`/`web_search` `prefetched_tool_results` straight into `user` JSON without prompt-injection sanitization or an untrusted-data system rule. |
| **G3 — Installer, Upgrade & Rollback Safety (Offline / Dry-Run)** | Dry-run zero side effects, malformed arg rejection, upgrade idempotency, rollback | **MET** *(live host install under G4)* | Dry-run zero side effects, exit-2 input validation, and idempotent FTS DB migration remain verified passing within the 4,963-test suite on `43309d1`. |
| **G4 — Target Host / Hardware / Desktop E2E** | Bare-metal Ubuntu 26.04 LTS install, live `bwrap`, live `celina-approval-broker.service`, Whisper STT, LibreOffice UNO, AT-SPI2, 8 GB OOM/soak | **NOT VERIFIED** | Not executed on real hardware or an Ubuntu 24.04/26.04 LTS desktop VM. In addition, code inspection of the new escalation layer (**[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107)**) revealed runtime bugs that will break real-host runs: wrong repo root (`parents[3]` vs `parents[4]`), missing specialist `load()`/`unload()` (8 GB OOM rule un-enforced), and `yolo`/`biometric` ONNX specialists permanently rejected by the 100 MB guard. |

---

## 2. Open GitHub Issues Status (`43309d1`)

| Issue | Severity | Owner | Summary |
| --- | --- | --- | --- |
| [#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103) | **Blocker / CI** | Agent 4 | `Celina CI / lint` red on `main` (`43309d1`): 4 unformatted files (`briefing.py`, `dispatch.py`, `download_models.py`, `prompts.py`) cause `Celina CI / test` to skip (PR `#101` also red). |
| [#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104) | **High / Supply Chain** | Agent 1 | `tools/requirements-ci.txt` & `ci.yml:32` pin vulnerable `requests==2.32.3` (`PYSEC-2026-1872`, `PYSEC-2026-2275`); 7-package CI pin drift; `tools/requirements-ci.txt` omitted from `ci.yml` `pip-audit` loop. |
| [#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105) | **High / Supply Chain** | Agent 2 | `download_models.py --verify-sha` fails open on `pinned_sha=None`, non-atomic `urlretrieve`, incomplete `UNVERIFIED_FILENAMES` (22 missing), `--only` wipes `SHA256SUMS.gear0`, broken `populate_models.sh` flags. |
| [#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106) | **High / Security & Runtime** | Agent 3 | `voice_backends.py` leaks ambient env to subprocesses (`#34` regression) & passes `"---json"` typo; `gear05.py:retry_reasoning()` drops `keep_alive=0`; unwired `execute_short()` seam. |
| [#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107) | **High / Security, OOM & Runtime** | Agent 4 | `main_brain.py`/`dispatch.py` wrong repo root (`parents[3]` vs `parents[4]`) + Git LFS pointer bug; `dispatch.py` never calls `server.load()`/`unload()` (8 GB OOM rule un-enforced); `yolo`/`biometric` ONNX permanently blocked; `prompts.py` missing prompt-injection boundary. |
| [#10](https://github.com/rajendrakarukola17-cpu/rayanos/issues/10) | **Info / Ops** | Maintainer | Notice: history rewritten on 2026-12-01 (secret purge); collaborators must re-clone. |

*(All Pass 1–3 issues `#34`–`#41`, `#45`, `#49`–`#53`, `#66`, `#67` and superseded PR `#16` are **CLOSED** and verified fixed on `43309d1`.)*

---

## 3. Open Pull Requests (`43309d1`)

- **PR [#101](https://github.com/rajendrakarukola17-cpu/rayanos/pull/101)** (`arena/40bc6006-rayanos` — `agent4: wire escalate() as additive fallback`): **HOLD** — currently **RED on `Celina CI / lint`** (`46941385818`) and should wait for `#103` & `#107` fixes.

---

## 4. Last Independent Evidence Run (`43309d1`, 2026-12-02)

- **Target commit:** `origin/main` `43309d1`
- **GitHub Actions on `43309d1` (Ubuntu 24.04, Python 3.12):**
  - `macubuntu Security, Reliability & Hardware CI` (`46937130526`): **SUCCESS**
  - `ops-layer` (`46937130513`, with `\|\| true` removed by PR `#88`): **SUCCESS**
  - `Celina CI` (`46937130563`): **CANCELLED** (and **FAILED** at `Ruff format check` on PR `#99` `46937314055`, PR `#100` `46938331277`, PR `#101` `46941385818`)
- **Fresh clone (`uid=1001`, Debian 12, Python 3.11.2):**
  - `PYTHONPATH=features/celina pytest -q -W ignore tests/` (2 consecutive runs): **4,963 collected — 4,953 passed, 0 failed, 0 errors, 10 skipped; 0 flakiness**.
  - `tests/acceptance/test_agent5_adversarial_verification.py`: **29/29 passed**.
  - `ruff check --select F,E9,B features/celina/celina_pkg tools/`: **PASS**; `ruff format --check features/celina/celina_pkg`: **FAIL** (4 files: `briefing.py`, `dispatch.py`, `download_models.py`, `prompts.py`).
  - `bandit -lll` & `bandit -ll`: **PASS** (0 High, 0 Medium).
  - `pip-audit --no-deps --disable-pip`: **PASS** on 5 requirements files, **FAIL (2 CVEs)** on `macubuntu/tools/requirements-ci.txt` (`requests==2.32.3`).
  - `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `check_tool_pins_sync.py` (**OK** — misses `tools/requirements-ci.txt`), `check_version_consistency.py` (**OK `4.4.0`**), `ops/bin/verify_layer.sh` (**PASS**).

---

## 5. Stale / Scratch Files Inventory (Outside Agent 5 Write Scope)

- Root scratch/handoff files committed to `main` (recommend moving under `notes/` or deleting before tagging): `HANDOFF_AGENT1.md`–`HANDOFF_AGENT4.md`, `macubuntu-tools-package-plan.md`, `macubuntu-tools-package-proposed.diff`, `macubuntu-pending-tests/`.
- Remaining superseded status files: `notes/release/READINESS.md`, `notes/release/STATE.md`, `macubuntu/audit-reports/FINAL.md`.
