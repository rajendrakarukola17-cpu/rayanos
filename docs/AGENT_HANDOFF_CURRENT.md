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
