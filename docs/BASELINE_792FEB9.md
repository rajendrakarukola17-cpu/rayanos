# Phase 1 Baseline Report — `origin/main @ 792feb9`

**Published by:** Agent 5 (Independent Verifier & Release)  
**Shared with:** All Round 2 Agents (A1–A4, A6–A7) and Repository Owner  
**Audit Baseline Commit:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` (`792feb9`, merge of PR `#120`)  
**Current `origin/main` Note:** `main` has since advanced 2 commits to `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`, merge of Pass 5 PR `#117`). Both `792feb9` and `f8c724b` are recorded below so every agent has an unambiguous, falsifiable baseline.

---

## 1. GitHub Actions CI Run IDs (Python 3.12, Non-Root Runners)

### Baseline Commit `792feb9fec32a4a153a4ec0779e62827f536a0ea`
| Workflow | Run ID | Status / Conclusion | Failing Job & Step | URL |
| --- | --- | --- | --- | --- |
| `Celina CI` | **`47279420907`** | `completed/failure` | `security`: `success`; **`lint`** (`job/144861069953`): `failure` at **`Bandit security scan`** (`B608` at `telemetry.py:565`); `test` (`job/144861318873`): `skipped` | [run 47279420907](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420907) |
| `macubuntu Security, Reliability & Hardware CI` | **`47279420783`** | `completed/failure` | **`lint-and-security-tests`** (`job/144861069383`): `failure` at **`Security: bandit Medium+ severity scan`** (`B608` at `telemetry.py:565`) | [run 47279420783](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420783) |
| `ops-layer` | **`47279420855`** | `completed/success` | `install / rollback / health layer` (`job/144861069505`): `success`; `macubuntu test suite` (`job/144861069813`): `success` | [run 47279420855](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47279420855) |

### Current `origin/main` Commit `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1`
| Workflow | Run ID | Status / Conclusion | Failing Job & Step | URL |
| --- | --- | --- | --- | --- |
| `Celina CI` | **`47283438365`** | `completed/failure` | `lint`: `failure` at **`Bandit security scan`** (`B608` at `telemetry.py:565`); `security`: `success`; `test`: `skipped` | [run 47283438365](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438365) |
| `macubuntu Security, Reliability & Hardware CI` | **`47283438367`** | `completed/failure` | `lint-and-security-tests`: `failure` at **`Security: bandit Medium+ severity scan`** (`B608` at `telemetry.py:565`) | [run 47283438367](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438367) |
| `ops-layer` | **`47283438395`** | `completed/failure` | `install / rollback / health layer`: `success`; **`macubuntu test suite`**: `failure` (4 stale `[XPASS(strict)]` tests in `test_agent5_adversarial_verification.py` merged from PR `#117` after PRs `#111`/`#115` had already landed) | [run 47283438395](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47283438395) |

---

## 2. Local Fresh-Clone Verification at `792feb9` (Non-Root, 2x Run)

- **Clone Path:** `/tmp/agent5-baseline-792feb9` (fresh clone, checked out at `792feb9fec32a4a153a4ec0779e62827f536a0ea`, cleaned after run)
- **User:** Non-root `uid=1001(user)`
- **Interpreter / Environment Note (Honest Disclosure):** The local sandbox provides **Python `3.11.2`** (Python 3.12 is not installed in the sandbox container). Python 3.12 non-root execution is provided by GitHub Actions runs `47279420783`, `47279420907`, `47279420855` (and PR `#122` `Baseline Test Suite (Python 3.12 Non-Root)` run `47286029015`).
- **CI Tool Pins Used Locally:** `pytest==9.0.3`, `ruff==0.17.6`, `bandit==1.8.0`, `pip-audit`

### Static & Governance Gates on Fresh Clone `792feb9`
| Gate | Result | Output / Detail |
| --- | --- | --- |
| `ruff check --select F,E9,B features/celina/celina_pkg features/celina/tools tools/` | **PASS** | `All checks passed!` |
| `ruff format --check features/celina/celina_pkg features/celina/tools` | **PASS** | `283 files already formatted` |
| `bandit -r features/celina/celina_pkg -lll -q` (High+) | **PASS** | `0 High` |
| `bandit -r features/celina/celina_pkg -ll -q` (Medium+) | **FAIL** | **1 Medium (`B608`)** at `features/celina/celina_pkg/telemetry.py:565:20` |
| `pip-audit --no-deps --disable-pip` (all 6 `requirements*.txt`) | **PASS** | **0 vulnerabilities** across all 6 files (`requests==2.34.2`, `filelock==4.3.2`) |
| `bash ops/bin/verify_layer.sh` | **PASS** | All non-host gates pass (`F-27` skipped: needs Python >= 3.12; 2 host gates skipped: Debian 12, not Ubuntu deployment target) |
| `python3 tools/update_protected_hashes.py --check` | **PASS** | `OK: all 6 protected hashes match.` |
| `python3 tools/validate_codeowners.py` | **PASS** | `CODEOWNERS OK` |
| `python3 tools/validate_configs.py` | **PASS** | `All 3 config file(s) passed integrity validation.` |
| `python3 tools/manifest_integrity.py --verify` | **PASS** | `Manifest canonical hash OK (5ebf8fb45183b9a1...)` |
| `python3 ops/bin/check_tool_pins_sync.py` | **PASS** | `tool_pins_sync: OK` |
| `python3 ops/bin/check_version_consistency.py` | **PASS** | `version_consistency: OK (4.4.0)` |
| `python3 features/celina/tools/classify_modules.py --check` | **PASS** | `[PASS] module map is current (273 modules)` |

### 2x Flakiness Full Pytest Run on Fresh Clone `792feb9`
- **Run 1 (`PYTHONPATH=features/celina pytest -q -W ignore --tb=no tests/`):** **3 failures**, 0 flakiness
- **Run 2 (`PYTHONPATH=features/celina pytest -q -W ignore --tb=no tests/`):** **Exact same 3 failures**, **0 flakiness**

---

## 3. Exact Failure List — Separated into Product Defects vs. Environment Causes

| # | Test / Gate | Classification | Exact Cause & Owner |
| --- | --- | --- | --- |
| **1** | `tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean` + `bandit -r celina_pkg -ll` (CI runs `47279420783`, `47279420907`) | **PRODUCT DEFECT (P1 / CI Blocker)** | `macubuntu/features/celina/celina_pkg/telemetry.py:565` builds SQL via f-string (`f"SELECT ... {reason_expr} FROM request_log ..."`), triggering Bandit Medium `B608`. Reproduces identically in local Python 3.11.2 and GitHub Actions Python 3.12. *(Fixed cleanly in open PR `#124` without `# nosec`.)* |
| **2** | `tests/test_voice_backend_select.py::TestModelFileDriven::test_models_alone_are_not_enough_without_a_runtime` | **ENVIRONMENT / TEST-ISOLATION CAUSE** | Line 62 assumes `# onnxruntime is genuinely absent in this environment`. When `features/celina/requirements.txt` installs `onnxruntime` into the venv, the factory finds a Python runtime without a binary and does not raise `ModelNotAvailable`. Does **not** fail in `ops-layer` CI (`47279420855`) where `onnxruntime` is absent. Test should mock `onnxruntime` absence rather than relying on host venv state. |
| **3** | `tests/test_voice_backend_select.py::TestModelFileDriven::test_non_executable_binary_is_ignored` | **ENVIRONMENT / TEST-ISOLATION CAUSE** | Same cause as #2: when `onnxruntime` is installed in the test venv, ignoring the non-executable binary falls back to `onnxruntime` instead of raising `ModelNotAvailable`. |
| **4** | `pip install -r features/celina/requirements.txt` (`numpy==2.5.5`) & `verify_layer.sh` `F-27` (`check_imports.py`) | **ENVIRONMENT CAUSE (Sandbox Python 3.11.2 < 3.12)** | `numpy==2.5.5` specifies `Requires-Python >=3.12`, and `check_imports.py` enforces Python >= 3.12. Passes on GitHub Actions Python 3.12 runners (`47279420855`, `47286029015`). |
| **5** | *(Only on `f8c724b`, NOT `792feb9`)* 4 `[XPASS(strict)]` tests in `tests/acceptance/test_agent5_adversarial_verification.py` (CI run `47283438395`) | **PRODUCT / TEST-MARKER STALENESS (Fixed in PR `#122`)** | PR `#111` (`#106`) and PR `#115` (`#107`) merged into `main` before Pass 5 PR `#117`, turning 4 `xfail(strict=True)` markers into strict errors; the 5th LFS test called `dispatch._model_ready` instead of `dispatch._model_exists`. Resolved in PR `#122` (`ops-layer` run `47286029046` `SUCCESS`). |
