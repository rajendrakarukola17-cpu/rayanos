# Round 2 Hardening Audit — Agent 5 Handoff (`HANDOFF_R2_AGENT5.md`)

- **Agent:** Agent 5 (`A5`, Independent Verifier & Release Gatekeeper)
- **Branch:** `arena/8702795e-rayanos`
- **Baseline Verified:** `origin/main` `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`, 2 commits past Round 2 audit baseline `792feb9`)
- **Date:** 2026-12-01
- **Assigned Finding:** **`RY-05`** (P1 — stale baseline & superseded defect descriptions in `docs/STATUS.md` and `docs/RELEASE_READINESS.md`) — **CONFIRMED & FIXED**

---

## 1. Summary of Changes Made (Agent 5 Scope Only)

1. **`docs/STATUS.md` & `docs/RELEASE_READINESS.md` (`RY-05`):**
   - Updated verified baseline from stale `0d63349` (formerly `43309d1`) to `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (post-`792feb9`).
   - Recorded already-merged fixes honestly: `#104` (`requests==2.34.2` + `filelock==4.3.2` — all 6/6 `requirements*.txt` files pass `pip-audit` with 0 CVEs), `#105` (PR `#110`), `#106` (PR `#111`), `#107` (PR `#115`), Agent 6's 3 pipeline wiring seams (PR `#119`), and PRs `#118`/`#120`.
   - Documented actual live CI failures on `f8c724b`: Bandit Medium `B608` at `macubuntu/features/celina/celina_pkg/telemetry.py:565` and the 4 `[XPASS(strict)]` failures in `test_agent5_adversarial_verification.py` (fixed on this branch).
   - Preserved honest **`HOLD`** on `0.1.0-rc1`, **`STRICT NO-GO`** on `1.0.0` GA, and **`NOT VERIFIED`** on G4.
2. **Supporting Truth Docs Kept Consistent:** `README.md`, `macubuntu/README.md`, `macubuntu/LIMITATIONS.md`, `macubuntu/CHANGELOG.md`.
3. **Regression & Acceptance Tests (`macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`):**
   - Added permanent regression test `test_ry05_status_and_release_readiness_docs_are_not_stale` (verified FAIL before fix, PASS after fix).
   - Removed the 5 stale `@pytest.mark.xfail(strict=True)` decorators on the `#106`/`#107` tests (which were failing CI with `[XPASS(strict)]` after PRs `#111` & `#115` merged) and fixed the `dispatch._model_ready` → `dispatch._model_exists` symbol name in the Git LFS pointer test. All **37/37** Agent 5 acceptance tests now strictly `PASS` with 0 xfails.

---

## 2. Requests to Other Agents (Outside Agent 5 Write Scope — Per Rule R1)

### Request 1 (BLOCKER / CI-RED on `main`): Bandit Medium `B608` in `celina_pkg/telemetry.py:565`
- **Target Owner:** Telemetry / Agent 6–7 (whoever owns `macubuntu/features/celina/celina_pkg/telemetry.py`)
- **File & Line:** `macubuntu/features/celina/celina_pkg/telemetry.py:565`
- **Reproduced Command & Output:**
  ```text
  bandit -r macubuntu/features/celina/celina_pkg -ll -q
  >> Issue: [B608:hardcoded_sql_expressions] Possible SQL injection vector through string-based query construction.
     Severity: Medium   Confidence: Medium
     CWE: CWE-89 (https://cwe.mitre.org/data/definitions/89.html)
     Location: macubuntu/features/celina/celina_pkg/telemetry.py:565:20
  564                 rows = conn.execute(
  565                     f"SELECT ts, resolved_at, router_confidence, latency_ms, user_accepted, {reason_expr} "
  566                     "FROM request_log WHERE ts >= ? AND ts < ?",
  567                     (start, end),
  ```
- **CI Impact:** Currently breaks **3 gates on `main` (`f8c724b`)**:
  1. `Celina CI / lint` (`Bandit security scan`), which also causes `Celina CI / test` to be skipped.
  2. `macubuntu Security, Reliability & Hardware CI / lint-and-security-tests` (`Security: bandit Medium+ severity scan`).
  3. `macubuntu/tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean` (the sole remaining failure in the full pytest suite once this PR merges).
- **Suggested Minimal Fix (no `# nosec` per Rule R4):** Replace the interpolated `f"SELECT ... {reason_expr} ..."` with static literal SQL strings selected via an `if/else` branch on the schema column check (e.g., one static query selecting `escalation_reason` and one selecting `NULL AS escalation_reason` / `'' AS escalation_reason`). Add/run `tests/test_bandit_nosec_and_url_scheme.py::test_bandit_ll_is_clean` to verify 0 Medium+ Bandit findings.

---

## 3. Found, Not Fixed (Out of Agent 5 Scope)

1. **`celina_pkg/telemetry.py:565` — Bandit Medium `B608`** (detailed in Section 2 above; NOT edited by A5 per Rule R1).
2. **Parallel Round 2 P1 Audit Findings (`RY-01`–`RY-04`, `RY-06`–`RY-07`, `NEW-01`–`NEW-06`):** Owned by other Round 2 agents (e.g., PR `#121` open for `RY-01`).
3. **Root scratch/handoff files on `main`:** `HANDOFF_AGENT*.md`, `HANDOFF_PIN_DRIFT.md`, `HANDOFF_R2_AGENT*.md`, `macubuntu-tools-package-plan.md`, `macubuntu-tools-package-proposed.diff`, `macubuntu-pending-tests/` should be archived under `notes/` or cleaned before cutting a public release tag.

---

## 4. Owner Decisions Needed

1. **`NEW-07` — Root `LICENSE` file missing:** Confirmed absent at repository root (`/home/user/rayanos/LICENSE` does not exist; `docs/LICENSE_DECISION.md` is present). Owner must choose and commit the canonical root `LICENSE` before tagging `v0.1.0-rc1` or `1.0.0`.
2. **Close stale GitHub Issue `#103`:** `#103` ("4 unformatted files in `celina_pkg`") is verified fixed (`ruff format --check` passes across all 283 files); the current `Celina CI / lint` failure is the unrelated `telemetry.py:565` Bandit `B608` above.
3. **G4 Real-Hardware / Desktop VM Execution (`NOT VERIFIED`):** Bare-metal Ubuntu 24.04/26.04 LTS install → `--doctor` → `uninstall.sh`, live `celina-approval-broker.service`, live `bwrap`, real downloaded GGUF/SenseVoice models, and 8 GB `tools/hardware-release-gate.sh` soak remain mandatory before `0.1.0` GA / `1.0.0` GA.
