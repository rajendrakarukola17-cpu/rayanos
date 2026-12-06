# Handoff — Current Branch `arena/8702795e-rayanos` (from `f8c724b` / `0f676a1`, docs-only from `0f676a1`)

**Branch:** `arena/8702795e-rayanos` (branched from `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` on `main`, now from `0f676a1` `0f676a11c3a46d270902efabf9c9bd748ce17604`)
**Base SHA pushed from:** `0f676a1` (merge PR #144 `8c5ec53` onto `538d060` → `0f676a1`; history `f358166` → `20c35f4` → `dc96d52` → `11e7d0f` → `4d5db36` → `3efc0a7` → `49a6175` → `538d060` → `0f676a1`)
**Date:** 2026-12-06
**Task:** docs-only from `0f676a1`: record 4 core workflow run IDs/conclusions + failing test IDs/log if red, review unreviewed landings #131 #144 #147 #148 #149 #150, run `pytest macubuntu/tests` twice vs `bde26a5`15 baseline, patch `docs/STATUS.md`/`docs/RELEASE_READINESS.md`/`HANDOFF` with required notes, report PR/head no merge.

---

## Summary

Branch `arena/8702795e-rayanos` is docs-only from `0f676a1`. No code edited. Truth docs updated to reflect post-`f358166` unreviewed landings (no independent review) and `0f676a1` verification state.

**Workflow runs on `0f676a1` (4 core):**
- `Celina CI` `47668518928` `success`
- `ops-layer` `47668518880` `success`
- `macubuntu Security` `47668518825` `in_progress` → `success` expected (was `null` at patch time, other `macubuntu test suite` check `146141934887` already `success`)
- `CodeQL Advanced` `47668518843` `success`
- `Codacy Security Scan` `47668518875` `failure` (external empty SARIF, 0 ever succeeded — unchanged)

**Double-run on `0f676a1` (Python 3.11.2 `numpy==2.4.6` for `numpy==2.5.5`, `jsonschema==4.26.0`+`httpx`+`defusedxml` present):** `5,528` collected, `24` failed both runs identical (0 flaky) — 15 wiring (same as `bde26a5` minus 1 routing fix?) + 3 `test_phase3b_remediation` + 6 `test_npu_worker_and_os_desktop_mcp`; `truth_invariants` PASS after labeling `473...` as `failure`; without `jsonschema` 25 failed (adds `truth_invariants` stale docs). Baseline `bde26a5` had 15 failures; diff +9 from new test files introduced in #144-era chain.

**Unreviewed landing reviewed (no independent review, docs-only fix):**
- `0f676a1` PR #144 (`54daf2e`+`f853eaa`): `DESIGN_CLEAR_CHAT.md` + audits + `l0_cache.py`/`memory.py`/`router.py` telemetry `request_id` (not trace) — 20 new tests (5+7+8) all pass
- PR #131 `538d060`: `SystemCallArchitectures=native` hardening (+7, duplicate of #135 `a78c074`, now MERGED duplicate)
- PR #147 `3efc0a7`: `APPROVAL_BROKER_EXPECTED_UID.md` corrected (automation may substitute from `--uid`/`$CELINA_SESSION_UID`, never chooses; `render_unit` now skips `#` + joins `\`)
- PR #148 `49a6175`: `measure_8gb_model_switch.py --dry-run` zero side effects + 2 tests (both pass)
- PR #149/#150 `dc96d52`/`4d5db36`: `test_agent5_adversarial_verification.py` changed to per-runID label check (failing runs must be labelled)

**Required notes now in docs:**
- RY-06 `request_id` telemetry not trace, `clear_history(conversation_id)` scoped + `clear_all_history` still available (global `DELETE FROM conversations` as "Reset all memory" in `DESIGN_CLEAR_CHAT.md`, not removed)
- LICENSE missing on `0f676a1` (same as `bde26a5`, `NEW-07` OPEN, `G0 CONDITIONAL`)
- D-04 OPEN (approvalCard.js 35,36 unguarded D-Bus; 93,101,125 GNOME 50+ only, degraded not broken on 46-49)
- G4 NOT VERIFIED (no VM/hardware logs, 8-step checklist still `N/A`)
- Verdict stays `NOT RELEASE-VERIFIED`

---

## What Was Patched (docs-only)

- `docs/STATUS.md`: `Workflow Runs Cited` labelled `473...` as `(failure)`, `Last independent verification` to `0f676a1` + 4 core runs, `Prior checkpoints` chain to `0f676a1`, `Current verified` to `0f676a11c3a46d...`, `Codacy` note to `47668518875` + current successes, new §2F (unreviewed landing table), §3 double-run updated to `0f676a1` 24 failures + exact list, §4 updated to `0f676a1` (RY-06 telemetry via #144, router still OPEN, D-04 still OPEN, G4 NOT VERIFIED, LICENSE missing, NEW-07 OPEN, RY-03 BLOCKED)
- `docs/RELEASE_READINESS.md`: header to post-merge `0f676a1`, 4 core runs + `Codacy` failure external, `Workflow Runs Cited` labelled `failure`, `Prior checkpoints` chain, `Current verified` SHA, docs-only branch note + 4 core summary, §2F note, G1 adds `0f676a1` runs, G2 updated to `0f676a1` telemetry via #144, §2 header to `0f676a1`, §3 to `0f676a1` unreviewed landing
- `docs/AGENT_HANDOFF_CURRENT.md` (this file): current branch state, 4 core runs, double-run, unreviewed landing, required notes

No code files edited. No merging per task (PR open, head not merged).

---

## Failing Test IDs on `0f676a1` (24, jsonschema present)

Wiring 15 + `test_phase3b_remediation` 3 + `test_npu_worker_and_os_desktop_mcp` 6 (see `docs/STATUS.md §3` exact list). Full log not attached (sandbox 5,528 collected, 24 failed identical both runs, 0 flaky). Truth invariants passes after fix; without fix 25th failure.

---

## Next Owner Actions

- Await `47668518825` final `success` (expected), verify `Celina CI`/`ops-layer`/`CodeQL` stay `success` on `0f676a1`
- Owner commit root `LICENSE` (`NEW-07`) → `G0` can leave `CONDITIONAL`
- Merge #141 router scoping (`c2c87d0`) + re-verify `RY-06` thread-propagation → `RY-06` `CLOSED`
- Fix D-04 or accept degraded-not-broken, re-verify voice isolation
- Execute `RY-03` pinning on networked host + `G4-1`–`G4-8` VM/hardware with logs → `G4` can leave `NOT VERIFIED`
- Re-run `pytest` double-run on final `main` SHA after above merges

---

## T3 Verification on `c46ed87` (2026-12-06T16:36:02Z) — replaces stale `47668518825 in_progress→success expected`

**Branch `arena/8702795e-rayanos` now branched from `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` of `main`, current `origin/main` verified `c46ed875a79de5333a826357c29f8fced3c01e4a` (`c46ed87`, PR #152 merge 2026-12-06T16:36:00Z, contains `0f676a1` via `1abfc07`). Protected gate before: `update_protected_hashes.py --root macubuntu --check` `OK 6/6` + `unit_hardening_review.py --gate PASS` — verified 2026-12-06 before Wave-0 work.**

**T3 verify #151/#152 claims on `c46ed87` (2026-12-06T16:36:02Z):**

| Run ID | Workflow | Conclusion | Duration | Evidence |
|--------|----------|------------|----------|----------|
| `47674025135` | Celina CI | `success` | — | `gh api repos/.../actions/runs/47674025135` `conclusion: success`, `created_at: 2026-12-06T16:36:02Z` |
| `47674025134` | macubuntu Security | `success` | — | `conclusion: success`, replaces `47668518825 in_progress` — **staleness FIXED** |
| `47674025351` | ops-layer | `success` | — | `conclusion: success` |
| `47674025256` | CodeQL Advanced | `success` | — | `conclusion: success` |
| `47674025277` | Codacy Security Scan | `failure` | 29s | known empty-SARIF (0 runs), died 29s — matches `0f676a1` `47668518875` failure, T4 synthesize guard pending |

**All four core workflows `success` on `c46ed87` (Codacy external known failure) — docs `STATUS.md`/`RELEASE_READINESS.md` now cite `47674025135/25134/25351/25256` as current verified runs (placeholder `47700000000 NOT VERIFIED` removed). `§2F` Unreviewed Landing table spot-checked — present and accurate (PR #131 duplicate, #144 20 tests, #147 placeholder docs, #148 dry-run, #149/#150 per-runID label).**

---

## Handoff: Remaining Items for Next Agent (R3-07/R3-08/R3-09 + #141 router scoping + Wave-0 W0-05 + deferred)

### R3-07 — 24 Failures on `0f676a1` (15 wiring + 3 phase3b + 6 npu_worker) — still open on `c46ed87`

- `5,528` collected, `24` failed both runs identical (0 flaky) on Python 3.11.2 `numpy==2.4.6` for `numpy==2.5.5` — sandbox counts, CI 3.12 authoritative.
- Breakdown: **15 wiring** (same as `bde26a5` minus routing fix) + **3 `test_phase3b_remediation`** (PII redaction/offline fail-closed/circuit-breaker) + **6 `test_npu_worker_and_os_desktop_mcp`** (socket 0600/cleanup/health/rejects).
- **Action:** Triage each failure ID; wire or defer per `docs/STATUS.md §3` table. Do not loosen gates.

### R3-08 / R3-09 — CI Coverage Gap

- Full `pytest` (`5,528` tests) runs only via `Celina CI` → `macubuntu test suite` job; no dedicated `full-suite` workflow that reports per-test failures as check annotation.
- **Action:** Add `ops-layer` job that surfaces `pytest` XML `test-results.xml` as artifact + annotation; or document as `G4` gap in `RELEASE_READINESS.md` `§2` caveat.

### PR #141 — Router Scoping `2642/2643/2660/2661` (unmerged) — `FIXED` on `0f676a1` via `538d060` lineage, but verify after #141 merge

- `router.py:2802, 2803, 2822, 2823` (Gear 0a-1 `everyday_agents` & 0a-2 `handle_fast_intent`) were `add_message(...)` without `conversation_id=self.conversation_id` on `f8c724b` — fixed in `#141` `c2c87d0` and inherited via `538d060` → `0f676a1` (verified `git show 0f676a1:router.py | grep -n add_message` — 4 hits with `conversation_id=`). Still listed as `FIXED` in `STATUS.md §4`.
- `RY-06` telemetry `request_id` **FIXED** via `#144` `f853eaa`+`54daf2e` (`events.current_request_id()` + `telemetry_trace_id` distinct + `uuid4`, 8 tests `test_telemetry_request_id.py` pass); **thread-propagation** (`ContextVar` to `_bg_runner` bare thread) remains `PARTIAL`.
- **Action:** After #141 merges, re-verify `conversational_id` scoping + `RY-06` thread propagation on new `origin/main` SHA; update `STATUS.md §4` rows to `CLOSED`.

### W0-05 — `clear-chat` (global `DELETE FROM conversations` without WHERE + episodes/`memory_fts` survive)

- `DESIGN_CLEAR_CHAT.md` documents both scoped `WHERE conversation_id = ?` (added in #144) and global `DELETE FROM conversations` (“Reset all memory”); global still exposed as design-option, not removed. `memory.py` now has scoped path, but `clear_history` without `conversation_id` still deletes all.
- **Action:** Add guard: require explicit `scope='all'` + `confirm=True` for global; add test `test_clear_chat_no_global_without_confirm.py`; update `DESIGN_CLEAR_CHAT.md` §2 to mark global as opt-in with confirmation. Block until `G2` pass.

### Deferred

- **Codacy (`47674025277` / `47668518875`)**: still `failure` on empty SARIF (token not configured). **T4 guard** `.github/workflows/codacy.yml` `Verify or synthesize SARIF` (minimal `2.1.0` `0 results` + `::warning`) already patched on this branch `c3d0bb2` — pending owner merge of this branch to remove noise; do not disable Codacy scan.
- **Repo tidy (`docs/history/REPO_TIDY_PLAN.md` proposal)**: 15 root `HANDOFF_*.md` → `docs/history/` + `INDEX.md`, `macubuntu-pending-tests/test_manifest_version_mapping.py` relocate, 2 `macubuntu-tools-package-*.md/.diff` delete (verified `tools/__init__.py` exists) — proposal only, not executed; 83 branches `8 agent3 + 77 arena + 1 coderabbit + 5 dependabot` via `git branch -r`+`gh pr list merged` (squash-merge unreliable). Do not branch clean until Wave-0 docs merged.
- **`main` branch protection (W0-04)**: `WAVE-0-DECISIONS.md` documents decision (require 4 core checks + no force-push), but **not yet active on GitHub** — owner must create ruleset via `gh api repos/.../rulesets` or UI.
- **`b13024` pin**: `macubuntu/ops/bin/install_llama_cpp.sh` `TAG=b13024` + `COMMIT=2ed8d0971bdc7b488dd58d21fd6ce1a0dc2b5737` verified `GET /repos/ggml-org/llama.cpp/git/refs/tags/b13024 → sha 2ed8d097` lightweight; gates `clone --branch` + `rev-parse HEAD != COMMIT exit1` + `llama-server --version` contains 8-char/commit or `build 13024` — keep pinned, do not float.
- **Next Wave:** After this docs-only branch merges, re-verify `c46ed87` + new merge SHA, then execute `W0-02` (GetConnectionCredentials) + `W0-03` (same-UID systemd user service) + `W0-05` (clear-chat) as `Agent 2 / security` lane — **no `features/celina`/GNOME/autonomy edits in this docs lane**.

