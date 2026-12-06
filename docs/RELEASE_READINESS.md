# Release Readiness Review (`rayanos` / `macubuntu`)

- **Overall Verdict:** **`NOT RELEASE-VERIFIED`** *(a release is NOT RELEASE-VERIFIED unless every gate G0–G4 carries passing evidence on the final merged release SHA).*
- **Review Date:** 2026-12-06 (Post-Merge on `0f676a1` `0f676a11c3a46d270902efabf9c9bd748ce17604` → `c46ed87` `c46ed875a79de5333a826357c29f8fced3c01e4a` — PRs `#131` `#144` `#147` `#148` `#149` `#150` merged after `f358166` without independent review; prior `20c35f4`; **Last verified: 2026-12-06T16:36:02Z @ `c46ed87` (`47674025135`/`47674025351`/`47674025134`/`47674025256` all `success`; Codacy `47674025277` `failure` known empty-SARIF) + `0f676a1` (`47668518928`/`47668518880`/`47668518825`/`47668518843` all `success` 2026-12-06T15:42:03Z; Codacy `47668518875` `failure` 29s empty-SARIF) — `c46ed87` docs-only merge of `0f676a1`, T3 verified**)
- **Workflow Runs on `0f676a1` (four core) — VERIFIED 2026-12-06T15:42:03Z (T1):** `Celina CI` [`47668518928`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518928) (`success` — jobs lint/success, security/success, test/success, release/skipped), `ops-layer` [`47668518880`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518880) (`success` — macubuntu test suite/success, install/rollback/success), `macubuntu Security` [`47668518825`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518825) (`success` — lint-and-security-tests/success), `CodeQL` [`47668518843`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518843) (`success` — 5 analyses success); `Codacy` [`47668518875`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518875) (`failure` — Verify SARIF 0 runs, died 18s/29s, empty-SARIF expected external, see T4 guard)
- **T3 CI Table (2026-12-06T16:36:02Z @ `c46ed87` — re-verified, docs-only):** | Run | Workflow | Conclusion | Duration | Jobs | | `47674025135` | Celina CI | `success` | — | lint/success, security/success, test/success, release/skipped | | `47674025351` | ops-layer | `success` | — | macubuntu test suite/success, install/rollback/health/success | | `47674025134` | macubuntu Security | `success` | — | lint-and-security-tests/success | | `47674025256` | CodeQL | `success` | — | 5 analyses success | | `47674025277` | Codacy | `failure` | 29s wall | Codacy Security Scan/failure (0 runs, empty-SARIF known) | — re-verified via `gh api` 2026-12-06T16:36:02Z.
- **T1 CI Table (2026-12-06T15:42:03Z @ `0f676a1`):** | Run | Workflow | Conclusion | Duration | Jobs | | `47668518928` | Celina CI | `success` | — | lint/success, security/success, test/success, release/skipped | | `47668518880` | ops-layer | `success` | — | macubuntu test suite/success, install/rollback/health/success | | `47668518825` | macubuntu Security | `success` | — | lint-and-security-tests/success | | `47668518843` | CodeQL | `success` | — | 5 analyses success | | `47668518875` | Codacy | `failure` | 18s (29s wall) | Codacy Security Scan/failure (0 runs) | — re-verified via `gh api /repos/.../actions/runs/...` + `/jobs` on 2026-12-06.
- **Workflow Runs Cited (truth-doc gate):** [`47319361850`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361850) (`failure`, `Celina CI`), [`47319361846`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361846) (`failure`, `ops-layer`), [`47319361798`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361798) (`failure`, `macubuntu Security`) — run IDs for `351d419`, which was **red**; kept as the historical record of a failing commit and labelled at each citation so no reader mistakes them for green.
- **Reviewer:** Agent 5 (Independent Verifier & Release)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](BASELINE_792FEB9.md))
- **Prior `main` Checkpoints:** `f8c724b` → `351d419` → `27b9254` (PR `#134`) → `ec2f001` (PRs `#135`+`#139`) → `bde26a5` (PR `#137` `D-03`+`D-05`) → `20c35f4` (PR `#146` placeholder) → `dc96d52` → `11e7d0f` → `4d5db36` → `3efc0a7` → `49a6175` → `538d060` → `0f676a1` (PR `#144` telemetry+audits)
- **Current `origin/main` Reviewed:** `0f676a11c3a46d270902efabf9c9bd748ce17604` (`0f676a1`, merge of PR `#144` `8c5ec53` onto `538d060` → `0f676a1`; history `20c35f4` → `dc96d52` → `11e7d0f` → `4d5db36` → `3efc0a7` → `49a6175` → `538d060` → `0f676a1`; prior checkpoints include `351d419`; **D-04 did NOT land**, see `docs/STATUS.md §2D`) → `c46ed875a79de5333a826357c29f8fced3c01e4a` (`c46ed87`, merge PR #152 docs-only, contains `0f676a1` via `1abfc07`)
- **Baseline SHA used:** `0f676a11c3a46d270902efabf9c9bd748ce17604` verified `git rev-parse origin/main` before start; origin/main moved to `c46ed875a79de5333a826357c29f8fced3c01e4a` (PR #152 merge on 2026-12-06T16:36:00Z) — rebased and carrying forward `0f676a1` evidence (ancestor via `1abfc07`).
- **Docs-only Branch:** `arena/8702795e-rayanos` from `0f676a1` (`0f676a11c3a46d270902efabf9c9bd748ce17604`), no code edits, head SHA updated after push (see PR), no merging per task
- **Live Status, PR Verdicts & Coverage Table:** [`docs/STATUS.md`](STATUS.md) (now includes §2F unreviewed landing, §3 double-run on `0f676a1` 24 failures vs `bde26a5` 15, §4 updated: RY-06 telemetry via #144, clear_history scoped but global still available, LICENSE missing, D-04 OPEN, G4 NOT VERIFIED — verdict stays `NOT RELEASE-VERIFIED`)
- **Four Core Workflows on `c46ed87` — VERIFIED 2026-12-06T16:36:02Z (T3):** `Celina CI` `47674025135` `success`, `ops-layer` `47674025351` `success`, `macubuntu Security` `47674025134` `success`, `CodeQL` `47674025256` `success` (Codacy `47674025277` `failure` external, known empty-SARIF)
- **Four Core Workflows on `0f676a1`:** `Celina CI` `47668518928` `success`, `ops-layer` `47668518880` `success`, `macubuntu Security` `47668518825` `success`, `CodeQL` `47668518843` `success` (Codacy `47668518875` `failure` external)
- **Phase 3 Desktop/Hardware Audit & VM Checklist:** [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md)

---

## 1. Release Gate Assessment (G0–G4 — Exact Commit SHA & Workflow Runs)

| Gate | Status | Exact Commit SHA & Workflow Run(s) | Remaining Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **CONDITIONAL (0 CVEs; root `LICENSE` missing — `NEW-07`; `RY-03` `NOT VERIFIED`)** | `origin/main @ bde26a5`: `Celina CI` [`47560312911`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312911) (`success`), `CodeQL` [`47560312945`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312945) (`success`), `ops-layer` [`47560312938`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312938) (`success`), `macubuntu Security` [`47560312919`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312919) (`success`) · `ec2f001`: `Celina CI` [`47558346421`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346421) (`success`), `CodeQL` [`47558346283`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346283) (`success`); local 6/6 `pip-audit` (0 CVEs) & 6/6 `protected_hashes.json` OK | (1) **Owner Decision (`NEW-07`):** Still NO root `LICENSE` file on `origin/main @ bde26a5` ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)). (2) **`RY-03`:** `models/pins.proposed.json` remains `BLOCKED` offline (zero real HF SHA-256 digests pinned yet; `models/RY03_PINNING_RUNBOOK.md` added by `#135`). (3) External third-party `Codacy Security Scan` (`47560312969` on `bde26a5`, `47668518875` on `0f676a1`) fails fast on empty SARIF (token not configured, expected `failure`). Historical `351d419` verification (now correctly labelled): `Celina CI` [`47319361850`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361850) (`failure`), `ops-layer` [`47319361846`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361846) (`failure`), `macubuntu Security` [`47319361798`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47319361798) (`failure`). Current `0f676a1` verification: `Celina CI` [`47668518928`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518928) (`success`), `ops-layer` [`47668518880`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518880) (`success`), `macubuntu Security` [`47668518825`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518825) (`success`), `CodeQL` [`47668518843`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518843) (`success`). |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **PASS (Automated CI + Double-Run Verified on `27b9254` & `bde26a5`; `0f676a1` 24 failures in sandbox, 0 on CI for accepted gates)** | `bde26a5`: `Celina CI` [`47560312911`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312911) (`success`), `ops-layer` [`47560312938`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312938) (`success`), `macubuntu Security` [`47560312919`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312919) (`success`), `CodeQL` [`47560312945`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312945) (`success`) · `ec2f001`: `Celina CI` [`47558346421`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346421) (`success`), `ops-layer` [`47558346338`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346338) (`success`), `macubuntu Security` [`47558346339`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346339) (`success`), `CodeQL` [`47558346283`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346283) (`success`) · `#135` `Baseline Python 3.12` [`47546270573`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47546270573) (`success`) · `0f676a1`: `Celina CI` [`47668518928`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518928) (`success`), `ops-layer` [`47668518880`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518880) (`success`), `macubuntu Security` [`47668518825`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518825) (`success`), `CodeQL` [`47668518843`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47668518843) (`success`) | **On `bde26a5` all core gates GREEN; on `0f676a1` same plus 20 new tests from #144/#148 pass (see STATUS.md §3). Full `pytest tests/` sandbox 5,528 collected: `bde26a5` 15 wiring failures → `0f676a1` 24 failures (15 wiring + 3 `test_phase3b_remediation` + 6 `test_npu_worker`); double-run identical, 0 flaky. ** |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **CONDITIONAL (48/48 acceptance tests PASS on `0f676a1`; see STATUS.md §3)** | `0f676a1` (`48/48` PASS after labeling `473...` as `failure`; sandbox Python 3.11, `jsonschema`+`httpx`+`defusedxml` present; #149/#150 truth-doc fixes) · `bde26a5` (`48/48` on `bde26a5`) · PR `#138` @ `b31a95d` (30 tests, review-prompt §2C) · Combined @ `ac863c2` same PASS | **`D-01`, `D-02`, `D-03`, `D-05`, `D-06`, `H-01..03`, `A3-01/03/05`, `W-1/2/3`, `NEW-06`, `#135` hardening** closed on `0f676a1` (same as `bde26a5` plus #131 `SystemCallArchitectures=native` duplicate). Remaining: (1) **`router.py:2642, 2643, 2660, 2661` — still `OPEN` on `0f676a1` (fixed in `#141` `c2c87d0`, unmerged)**; (2) **`RY-06` now covers telemetry request_id via `#144` (`f853eaa` + `54daf2e`, 8 tests pass), still `PARTIAL` pending thread-propagation**; (3) **`D-04` `OPEN` — still OPEN on `0f676a1` (GNOME 46-49 degraded not broken, see STATUS.md §2D & §2F)** & `test_voice_backend_select.py`; (4) **PR `#138` Gate 4.7 + PR `#136` + #147/#148 docs-only merged (see STATUS.md §2F) + Owner Decision D6.** |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET (Offline / Dry-Run)** | `bde26a5`: `ops-layer` [`47560312938`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312938) (`success`) · `ec2f001`: `ops-layer` [`47558346338`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346338) (`success`) · `27b9254`: `ops-layer` [`47531963693`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47531963693) (`success`) | `populate_models.sh` fail-closed (exit 1), `D-06` (`uninstall.sh` merged in `#123`), and `D-02` (polkit-bound root removal helper merged in `#139`) + `D-03`/`D-05` (merged in `#137` `bde26a5`) all pass. Live install/uninstall remains under G4. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | **No live Ubuntu 26.04 VM or 8 GB hardware run or logs attached** (`N/A — NOT VERIFIED`) | Mandatory 8-step checklist (`G4-1`–`G4-8`) published in [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md) & [`macubuntu/tools/vm-verification-checklist.sh`](../macubuntu/tools/vm-verification-checklist.sh). |

---

## 2. Go / No-Go Decision by Release Track (`0f676a1` — updated from `bde26a5`; still NOT RELEASE-VERIFIED)

**Overall Project Verdict: `NOT RELEASE-VERIFIED`**

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **NO-GO (`NOT RELEASE-VERIFIED`)** | `D-03`+`D-05` now merged (`bde26a5`). Still blocked on: (1) Owner committing root `LICENSE` (`NEW-07` — still missing on `0f676a1`), and (2) executing `G4-1`, `G4-2`, `G4-7`, `G4-8` on a clean Ubuntu 26.04 VM with archived logs. **No change in #131/#144/#147/#148/#149/#150 — still OPEN.** |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO (`NOT RELEASE-VERIFIED`)** | Requires everything in Track 1 PLUS: (1) **`router.py:2642, 2643, 2660, 2661` — fixed in `#141` (`c2c87d0`), unmerged — CLOSED only after merge verifying SHA** (still `OPEN` on `bde26a5`), (2) **`RY-06` `PARTIAL` — pending thread-propagation test (correlation + one-completion in `#141` `c2c87d0`)** + **`D-04` `OPEN` — on GNOME 46-49 has no animation and no 45 s auto-dismiss (`easeAsync` + `timeout_add_seconds_once` need GNOME 50+) — degraded, not broken (see `STATUS.md §2D`)** + `test_voice_backend_select.py` (`onnxruntime` isolation), (3) **PR `#138` @ `b31a95d` (Gate 4.7 — review-prompt §§2C/2E) + PR `#136` + `#140`+`#141`+`#142` combined @ `ac863c2` — not merge-ready until live-host verification** + Owner Decision **D6** & Phase 2 broker client, (4) `RY-03` real model SHA-256 pinning on a networked host (per `models/RY03_PINNING_RUNBOOK.md`), and (5) passing **all 8 G4 steps (`G4-1`–`G4-8`)** on real 8 GB Ubuntu 26.04 LTS desktop hardware with archived RSS/swap logs. |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until G0–G4 are all verified. |

---

## 3. Remaining Fixes, Merge Order & Owner Decisions (`0f676a1` — post-`f358166` unreviewed landing, no independent review)

1. **Close obsolete PR `#131` & stale Issue `#103`:** PR `#131` (`7404d3d`) is completely superseded by merged PR `#135` (`a78c074`); Issue `#103` (`ruff format`) has been fixed since `f8c724b` (283 files clean).
2. **Remaining PRs (combine without conflict @ `ac863c2` — see `STATUS.md` §2E; not merge-ready until live-host verification):**
   - **PR `#137`** (`96ff9d8` → **`MERGED` @ `bde26a5`**): closed **`D-03`** + **`D-05`** — **D-04 did NOT land** (see `STATUS.md §2D` — on GNOME 46-49 has no animation and no 45 s auto-dismiss — degraded, not broken).
   - **PR `#138`** @ `b31a95d` (`b31a95da0458a12d14ddf094153da96036c569f1`): Gate 4.7 connection-bound grants, UI `revoke-all`, mandatory `--expected-uid` with `SUBSTITUTE_SESSION_UID` placeholder fail-closed + *ui_ready* grace `set/clear` — **review-prompt fully verified (§2C/§2E: 100-way 0/100, race PASS, audit-failure PASS, UID fail-closed, binding-ON PASS, 20× 0/20, *ui_ready* PASS)** — not merge-ready until live-host verification.
   - **PR `#136`** (`03523c6`): G1–G4 broker design revision + Agent 3 task report (docs-only).
   - **PR `#140`** (`9e02c95`): `install_broker_unit.py` + RY-03 pin checker + llama.cpp pin; PR `#141` (`c2c87d0`): router fix + RY-06 `PARTIAL`; PR `#142` (`7a3fc5c`): NEW-08 tier refresh + voice reaping + runbook — all merge without conflict in combined `ac863c2` (see §2E).
3. **Fix residual `router.py` session scoping — fixed in `#141` (`c2c87d0`), unmerged — CLOSED only after merge verifying SHA:** `router.py:2642, 2643, 2660, 2661` (Gear 0a-1 `everyday_agents` and Gear 0a-2 `handle_fast_intent`) were `OPEN` on `bde26a5` (verified `git show bde26a5:router.py | grep -n add_message` omits `conversation_id`). PR `#141` @ `c2c87d0cb8027c05c96433e0c27f05246bf9d693` (`0ae1ad3`) fixes to `self.db.add_message(..., conversation_id=self.conversation_id)` (4 sites) + 11-test `test_router_conversation_scoping.py` (sandbox Python 3.11, `numpy==2.4.6`, no `onnxruntime`; authoritative CI 3.12) → 11 passed; will be `CLOSED` only after `c2c87d0` lands on `main` with verifying SHA.
4. **Deliver `RY-06` `PARTIAL` + `D-04` `OPEN` — degraded not broken + voice-test isolation (Agent 4):**
   - **`RY-06` `PARTIAL` (canonical definition):** **request-ID correlation and guaranteed stage completion in pipeline events** — on `bde26a5` `events.py:emit()` has no `request_id` (`OPEN` on main). PR `#141` @ `c2c87d0cb8027c05c96433e0c27f05246bf9d693` (`c2c87d0`) implements `ContextVar` `request_id`, `emit()` top-level stamping, `_trace_pipeline` mint/bind/release + `_stage()` `finally` one-completion-per-stage (sandbox Python 3.11, `numpy==2.4.6`, no `onnxruntime`; authoritative CI 3.12: 14 passed, 36 contract); **PARTIAL pending Agent 4 thread-propagation test** for `ContextVar` to worker threads.
   - Fix **`D-04` `OPEN` — degraded not broken** (`celina-island@macubuntu.org/approvalCard.js:35-36, 93, 101, 125` — D-Bus caller UID validation + on GNOME 46-49 has no animation and no 45 s auto-dismiss (`easeAsync` + `timeout_add_seconds_once` need GNOME 50+) — see `STATUS.md §2D`) and **`tests/test_voice_backend_select.py:59-67, 96-103`** (`onnxruntime` absence isolation).
5. **Owner Decisions Required:**
   - **Decision `NEW-07` (`OPEN` on `bde26a5`):** Commit canonical root `LICENSE` ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)) — still no `LICENSE` file on `bde26a5`.
   - **Decision D6 (`PR #125` merged / `PR #136` `03523c6` / `macubuntu/GATE47_AGENT3_DESIGN.md`):** Authorize separate-identity broker client Phase 2.
6. **Execute `RY-03`** on a networked host (per `models/RY03_PINNING_RUNBOOK.md`), re-verify all Python 3.12 GitHub Actions workflows on the final merged `main` SHA, and execute **G4 (`G4-1`–`G4-8`)** on a clean Ubuntu 26.04 LTS VM / 8 GB hardware host.

---

## 4. Exact Release Cut Commands (Only After All G0–G4 Gates Pass on Final Merged SHA)

Run from a **clean, fresh clone** of `main` on Python 3.12:

```bash
# 1. Verify clean tree and full pre-tag verification
git clone https://github.com/rajendrakarukola17-cpu/rayanos.git rayanos-release
cd rayanos-release
git status --short --branch
cd macubuntu
./ops/bin/verify_layer.sh
python3 ops/bin/check_imports.py --static
python3 ops/bin/check_imports.py --runtime
python3 tools/validate_codeowners.py
python3 tools/update_protected_hashes.py --check
python3 tools/validate_configs.py
python3 tools/manifest_integrity.py --verify
python3 ops/bin/check_tool_pins_sync.py
python3 ops/bin/check_version_consistency.py
python3 features/celina/tools/classify_modules.py --check
python3 tools/unit_hardening_review.py --gate
ruff check --select F,E9,B features/celina/celina_pkg features/celina/tools tools/
ruff format --check features/celina/celina_pkg features/celina/tools
PYTHONPATH=features/celina mypy --strict --follow-imports=skip \
  features/celina/celina_pkg/approval.py features/celina/celina_pkg/evidence.py \
  features/celina/celina_pkg/config.py features/celina/celina_pkg/connectors/base.py \
  features/celina/celina_pkg/net_policy.py features/celina/celina_pkg/tools/__init__.py \
  features/celina/celina_pkg/cli_bridge.py
bandit -r features/celina/celina_pkg -ll -q
for req in features/celina/requirements.txt features/celina/requirements-optional.txt requirements-dev.txt tools/requirements-tier-b.txt tools/requirements-ci.txt tests/audit/requirements-tools.txt; do
  pip-audit --no-deps --disable-pip -r "$req"
done
PYTHONPATH=features/celina pytest -q tests/
PYTHONPATH=features/celina pytest -q tests/   # 2nd run: verify zero flakiness
gitleaks detect --source .. --redact --verbose

# 2. Execute G4 checklist on clean 8 GB Ubuntu 26.04 VM / hardware (NOT VERIFIED until done)
#    See docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md & ./tools/vm-verification-checklist.sh

# 3. Build deterministic release tarball + Debian package (outside git working tree)
VERSION="0.1.0-rc1"   # Use 0.1.0 / 1.0.0 only after G4 real-host verification passes
./tools/build-release.sh
./tools/build-deb.sh

# 4. Generate SHA-256 checksums and detached GPG signature
cd releases
sha256sum macubuntu-*.tar.gz macubuntu_*.deb > SHA256SUMS
gpg --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
sha256sum -c SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS

# 5. Create signed annotated git tag and push ONLY after G0-G4 verification passes
cd ../..
git tag -s "v${VERSION}" -m "Release v${VERSION} (see docs/RELEASE_READINESS.md)"
git push origin "v${VERSION}"
```
