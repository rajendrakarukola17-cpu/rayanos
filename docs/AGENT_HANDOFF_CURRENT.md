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

## Wave 4 T1–T4 (2026-12-07) — on `7e7645e` (`7e7645ebb32c39e6c8ccc62736c186e2e25ce929`, origin/main post-#154+#157)

**Baseline:** `7e7645e` — `git rev-parse origin/main` `7e7645ebb32c39e6c8ccc62736c186e2e25ce929` (PR #157 merge `d8400ea` onto `c4e9569` → `7e7645e`; first-parent `c4e9569` `3647a0d` + `d8400ea`). PR #158 (`0c545f0` D-04/D6) + PR #156 (`0320e71` GNOME compat) still OPEN — documented as pending merge, not yet on `main`.

**Protected gate:** `python3 macubuntu/tools/update_protected_hashes.py --root macubuntu --check` **OK 6/6** before/after + `python3 macubuntu/tools/unit_hardening_review.py --gate` **PASS** (0 unexplained findings, 34 units). Fail-closed kept (`_trusted_issuer_available() == False`, no `--allow-unpinned`).

**T1 LICENSE:** Updated `docs/decisions/LICENSE_PROVENANCE.md` owner-approved wording (provenance NOT ESTABLISHED `14e28d9`, no SPDX, conservatively GPL-2.0-or-later via `imports.gi.Shell`/`imports.ui.*`, root Apache-2.0 compatible via `-or-later`). Committed `LICENSE` Apache-2.0 (12K) + `macubuntu/system/gnome/extensions/celina-island@macubuntu.org/LICENSE` GPL-2.0-or-later (20K, includes full GPL-2 text + RayanOS header, third-party `download-locks.sha256` notices intact) — **W0-01 gate DONE**.

**T2 Truth-sync:** `docs/STATUS.md` header → `7e7645e` `47692552805/802/801/854` `success` + `c4e9569` `47681462624` `success`, prior checkpoints extended to `3647a0d`/`c4e9569`/`d8400ea`/`7e7645e`; G0 now `CONDITIONAL` only on `RY-03` (LICENSE FIXED), G1 reconciled R3-07 stale 24 failures → **5,723 passed / 0 failed** (sandbox 3.11 `numpy==2.4.6` + `requirements-ci.txt` on PATH; expected `5,749` on CI 3.12, delta pyaudio/onnxruntime), `README.md` verdict + `docs/RELEASE_READINESS.md` review date `2026-12-07` + Wave 4 note all updated; **NOT RELEASE-VERIFIED + NO-GO stays** (RY-03/G4).

**FIXED CI-verified on 7e7645e:** L0 exact-tier (`3647a0d` `exact_key` NUL, 41 targeted 41 passed), SQLite WAL helper + lint gate (25 modules, downward baseline), clear-chat 3-action UI (scoped `clear_history(conversation_id)` + new conversation), GNOME 46–49 compat via PR #156 `0320e71` `47683994692` `success` (pending merge, CI-verified on branch), autonomy events + cancellation + RY-06 4 sinks via #157 `d8400ea` `47692552805` `success`, D-04 sender auth `GetConnectionCredentials` + D6 socket activation via PR #158 `0c545f0` `47693580197` `success` (pending merge, CI-verified), `test_broker_unit_install.py` (#146), Dependabot pins 4/4 at target (`pytest-cov` `7.1.0` vs `6.0.0` split noted optional, not blocker).

**OPEN / NOT VERIFIED:** `RY-03` 32 unpinned models (`pins.proposed.json` `BLOCKED`), G4 Ubuntu 26.04 VM + 8 GB hardware + live GNOME 46–49 + live D-04 foreign-UID + live systemd socket activation, `_trusted_issuer_available() == False` (fail-closed pending G4). **Dependabot optional:** `pytest-cov` `6.0.0` → `7.1.0` align across `requirements-ci.txt`/`requirements-dev.txt` (vs `7.1.0` in `audit/requirements-tools.txt`) noted as optional, not blocking.

**T3 Repo tidy:** `git mv` 15 root artifacts → `docs/history/` + `INDEX.md` + `git rm` 2 dead leftovers + `macubuntu-pending-tests/test_manifest_version_mapping.py` archived to `docs/history/` (duplicate of `macubuntu/tests/`), `macubuntu-pending-tests/` removed; **no test breaks** (8 passed for relocated file already in `macubuntu/tests/`). **No branches deleted** — `git push origin --delete` list output for owner only (below).

**T4 RC1 checklist:** Created `docs/RC1_RELEASE_CHECKLIST.md` — 5-step owner gate (branch protection 7 checks, RY-03 runbook, G4 VM/hardware, optional `pytest-cov`/`CODACY_TOKEN`, flip `NOT RELEASE-VERIFIED` → `RELEASE-VERIFIED` + tag `0.1.0-rc1`).

