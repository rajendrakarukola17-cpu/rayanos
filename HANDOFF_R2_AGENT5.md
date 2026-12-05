# Round 2 Independent Verification — Agent 5 Handoff (`HANDOFF_R2_AGENT5.md`)

- **Agent:** Agent 5 (`A5`, Independent Verifier & Release)
- **Branch / PR:** `arena/8702795e-rayanos` · PR [`#122`](https://github.com/rajendrakarukola17-cpu/rayanos/pull/122)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](docs/BASELINE_792FEB9.md))
- **Prior `main` Checkpoint:** `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`)
- **Current `origin/main` Re-Verified:** `351d41949b3656a4669685e1acf0df8adb093ef4` (`351d419`, PR `#126` merged)
- **Overall Release Verdict:** **`NOT RELEASE-VERIFIED`**
- **Date:** 2026-12-01

---

## 1. Deliverables & Final Verification Pass Summary (Agent 5 Owned Files Only — Zero Product Code Edited)

1. **PR `#128` (`9126e91`, Agent 3 — DRAFT) — Verdict: `Mypy & broker hardening PASS; 1-test fix needed before merge`:**
   - Exact CI 7-file `mypy --strict --follow-imports=skip`: **FAIL** on `351d419` (`tools/__init__.py:314 [no-any-return]`) → **PASS (`Success: no issues found in 7 source files`)** on `9126e91`; `11/11` in `test_agent3_child_env_and_timeouts.py`; `celina-approval-broker.service` now has `SystemCallArchitectures=native`; `tools/unit_hardening_review.py --gate` passes (`CROSS_AGENT_PENDING == {}`).
   - **NEW REGRESSION CAUGHT IN FULL PYTEST:** Emptying `CROSS_AGENT_PENDING` broke `macubuntu/tests/test_unit_hardening_review.py:227` (`TestCrossAgentRequestsStayVisible::test_exempted_gap_is_moved_not_deleted`), which hardcodes `celina-approval-broker.service` against the live dict.
2. **PR `#127` (`0d6e224`, Agent 3 — DRAFT) — Verdict: `PASS (rebase onto #128)`:**
   - `W-1` (per-call-site `WAYLAND_DISPLAY`), `W-2` (stderr only on failure), `W-3` (`LIMITATIONS.md` clipboard residual), and `mypy --strict` PASS (`16/16` tests pass). Conflicts with `#128` on `tools/__init__.py` & `test_agent3_child_env_and_timeouts.py` because both branch from `351d419`; clean vs `#122`.
3. **PR `#123` (`c738c52`, Agent 2 — updated from `851461c`) — Verdict: `PASS (revert 1 formatting-only file vs #128; RY-03 NOT VERIFIED offline)`:**
   - Reverted `telemetry.py`, `dispatch.py`, and `test_agent5_adversarial_verification.py` → **CLEAN** vs `#124` and `#122`.
   - `D-06` (`macubuntu/uninstall.sh`) completed (`bash -n` OK; `celina-ebpf-sensor.service`, `macubuntu-ram-change.service`, `celina-npu@.service`, `ydotoold.service`, `rm -rf "/etc/macubuntu"`, D-Bus/Polkit cleanup); `D-01`/`D-02`/`H-01..03` & `43/43` targeted tests PASS.
   - Independently verified real local HTTP server tests: HTTP `206` missing `Content-Range` (`download_models.py:450`) restarts cleanly (`['bytes=400-', None]`) and clean-FIN premature EOF preserves `.part` & resumes (`[None, 'bytes=700-']`).
   - **Remaining merge hygiene:** Revert formatting-only diff on `macubuntu/tools/unit_hardening_review.py` to avoid conflicting with `#128`. `RY-03` remains `NOT VERIFIED` (offline).
4. **PR `#124` (`bc7e473`, Agent 1 — unchanged since prior pass) — Verdict: `FAIL (1 remaining functional blocker + 1 ownership overlap)`:**
   - `_drain_stderr` OOM & lifecycle fixes PASS (`ops-layer` `47360635542`, `Celina CI` `47360635519`, `Baseline` `47360635528`, `CodeQL` all PASS).
   - **STILL OPEN:** `router.py:4748-4751` `@property def conversation_id` is still dead code inside `_agent4_available_ram_gb()` (`hasattr(CelinaRouter, "conversation_id") == False`) and `router.py:2619, 2620, 2637, 2638` omit `conversation_id=`; fails `test_r2_124_router_exposes_real_conversation_id_and_scopes_writes` in BOTH combined-merge runs. Also revert overlapping edit to `test_agent5_adversarial_verification.py`.
5. **PR `#125` (`ea87904`, Agent 3 docs — updated from `9883b3f`) — Verdict: Design docs `PASS`; Phase 2 `NOT VERIFIED` (awaiting D6):**
   - Pure docs (`HANDOFF_R2_AGENT3.md`, `GATE47_AGENT3_DESIGN.md`, `GATE47_AGENT3_HOST_VERIFICATION.md`); zero code changes (`6/6` hashes OK); clean vs `#128`/`#122`. Owner has not answered D6 yet.
6. **Agent 4 (`RY-06` [`OPEN`] + `D-03`, `D-04`, `D-05`, `test_voice_backend_select.py` isolation):**
   - **`RY-06` is `OPEN`**, defined as **request-ID correlation and guaranteed stage completion in pipeline events** (consistent `request_id` across all emitted pipeline events for a request/turn, plus guaranteed terminal stage completion/error emission even on early return or exception). Not yet delivered in `main` (`351d419`) or any open PR; no Agent 4 PR opened yet for `RY-06` or `D-03`/`D-04`/`D-05`/`test_voice_backend_select.py:62, 94`.
7. **Temporary Combined Merge Double-Run (`351d419 + #128 + #123 + #124 + #125 + #122`):**
   - Executed TWICE in fresh non-root `/tmp/a5-final-pass` (deleted before commit) on Python `3.11.2` (`numpy==2.4.6` vs CI Python `3.12` `numpy==2.5.5`, `onnxruntime` omitted): **IDENTICAL results across Run #1 and Run #2 (0 flakiness)**.
   - **ALL static & governance gates PASS** (`ruff check`/`format`/`S,B,ASYNC`, 7-file `mypy --strict`, `bandit -ll` 0 Medium/High, 6/6 `pip-audit` 0 CVEs, `verify_layer.sh`, `update_protected_hashes` 6/6, `classify_modules` 273, `check_tool_parity --strict` 106, `check_optional_imports --strict` 0, `check_silent_failures --strict` 0, `unit_hardening_review --gate`, `validate_codeowners`, `validate_configs` 3/3, `manifest_integrity`, `check_tool_pins_sync`, `check_version_consistency` `4.4.0`).
   - **Acceptance suite (48 tests):** **47 passed, 1 failed, 0 xfailed** on both runs (every formerly `xfail`-gated `#124` & `#123` test executed strictly; ONLY failure is `#124` `CelinaRouter.conversation_id`).
   - **Full `pytest tests/`:** ONLY **2 deterministic failures** (`#124` `test_r2_124_router_exposes_real_conversation_id_and_scopes_writes` + `#128` `test_unit_hardening_review.py:227`).

---

## 2. Remaining Requests to Other Agents (Outside Agent 5 Write Scope — Per Rule R1)

1. **Agent 3 (`#128` `9126e91` & `#127` `0d6e224`):**
   - Fix `macubuntu/tests/test_unit_hardening_review.py:227` (`TestCrossAgentRequestsStayVisible::test_exempted_gap_is_moved_not_deleted`) in `#128` by patching `CROSS_AGENT_PENDING` with a fixture entry, then un-draft `#128`.
   - Rebase `#127` (`0d6e224`) onto `#128` after `#128` merges.
2. **Agent 1 (`#124` `bc7e473` — 1 blocker + 1 cleanup):**
   - Move `@property def conversation_id(self) -> str:` out of `_agent4_available_ram_gb()` (`router.py:4748-4751`) onto `CelinaRouter`, pass `conversation_id=self.conversation_id` at `router.py:2619, 2620, 2637, 2638`, and test a real `CelinaRouter`.
   - Revert overlapping edits to `macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`.
3. **Agent 2 (`#123` `c738c52` — 1-file conflict cleanup):**
   - Revert formatting-only changes to `macubuntu/tools/unit_hardening_review.py` so `#123` merges cleanly alongside `#128`.
4. **Agent 4 (new PR off `main` `351d419`):**
   - Implement **`RY-06` (`OPEN`)**: **request-ID correlation and guaranteed stage completion in pipeline events** (every pipeline event emitted for a turn/request carries a consistent `request_id`, and every started pipeline stage guarantees a terminal completion/error event even on early return or exception).
   - Fix `D-03` (`apps/macubuntu-center/backend.py:228`), `D-04` (`celina-island@macubuntu.org/approvalCard.js:34-43, 91`), `D-05` (`celina-island@macubuntu.org/metadata.json:15`), and `tests/test_voice_backend_select.py:62, 94` (`onnxruntime` isolation). Do NOT edit `main_brain.py`/`dispatch.py` (`#124` owns those).

---

## 3. Owner Decisions Needed

1. **`NEW-07`:** Commit canonical root `LICENSE` (`docs/LICENSE_DECISION.md`).
2. **Decision D6 (`PR #125` `ea87904`):** Approve separate broker identity design before Agent 3 Phase 2.
3. **Close superseded PR `#121` & stale GitHub Issue `#103`** (both still open).
4. **Merge sequence once the 3 small PR fixes land:** `#128` → `#123` → `#124` → `#125` → `#127` (rebased) → Agent 4 PR → `#122`, then verify all Python 3.12 CI workflows pass on the merged `main` SHA.
5. **Execute `RY-03`** on a networked host and **execute G4 (`G4-1`–`G4-8`)** on a clean 8 GB Ubuntu 26.04 LTS VM / hardware host (`NOT VERIFIED`).
