# Release Readiness Review (`rayanos` / `macubuntu`)

- **Overall Verdict:** **`NOT RELEASE-VERIFIED`** *(a release is NOT RELEASE-VERIFIED unless every gate G0–G4 carries passing evidence on the final merged release SHA).*
- **Review Date:** 2026-12-06 (Post-Merge Rebase on `bde26a5` — PR `#137` `D-03`+`D-05` merged — + #138 review-prompt deep verification)
- **Reviewer:** Agent 5 (Independent Verifier & Release)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](BASELINE_792FEB9.md))
- **Prior `main` Checkpoints:** `f8c724b` → `351d419` → `27b9254` (PR `#134`) → `ec2f001` (PRs `#135`+`#139`)
- **Current `origin/main` Reviewed:** `bde26a5b257b157984565512a93b092166fbd1b8` (`bde26a5`, merge of PR `#137` `96ff9d8` onto `ec2f001` — **D-04 did NOT land**, see `docs/STATUS.md §2D`)
- **Live Status, PR Verdicts & Coverage Table:** [`docs/STATUS.md`](STATUS.md)
- **Phase 3 Desktop/Hardware Audit & VM Checklist:** [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md)

---

## 1. Release Gate Assessment (G0–G4 — Exact Commit SHA & Workflow Runs)

| Gate | Status | Exact Commit SHA & Workflow Run(s) | Remaining Blockers / Caveats |
| --- | --- | --- | --- |
| **G0 — Supply Chain, Secrets & Protected Core** | **CONDITIONAL (0 CVEs; root `LICENSE` missing — `NEW-07`; `RY-03` `NOT VERIFIED`)** | `origin/main @ bde26a5`: `Celina CI` [`47560312911`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312911) (`success`), `CodeQL` [`47560312945`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312945) (`success`), `ops-layer` [`47560312938`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312938) (`success`), `macubuntu Security` [`47560312919`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312919) (`success`) · `ec2f001`: `Celina CI` [`47558346421`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346421) (`success`), `CodeQL` [`47558346283`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346283) (`success`); local 6/6 `pip-audit` (0 CVEs) & 6/6 `protected_hashes.json` OK | (1) **Owner Decision (`NEW-07`):** Still NO root `LICENSE` file on `origin/main @ bde26a5` ([`docs/LICENSE_DECISION.md`](LICENSE_DECISION.md)). (2) **`RY-03`:** `models/pins.proposed.json` remains `BLOCKED` offline (zero real HF SHA-256 digests pinned yet; `models/RY03_PINNING_RUNBOOK.md` added by `#135`). (3) External third-party `Codacy Security Scan` (`47560312969` on `bde26a5`) fails fast on empty SARIF. |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | **PASS (Automated CI + Double-Run Verified on `27b9254` & `bde26a5`)** | `bde26a5`: `Celina CI` [`47560312911`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312911) (`success`), `ops-layer` [`47560312938`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312938) (`success`), `macubuntu Security` [`47560312919`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312919) (`success`), `CodeQL` [`47560312945`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312945) (`success`) · `ec2f001`: `Celina CI` [`47558346421`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346421) (`success`), `ops-layer` [`47558346338`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346338) (`success`), `macubuntu Security` [`47558346339`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346339) (`success`), `CodeQL` [`47558346283`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346283) (`success`) · `#135` `Baseline Python 3.12` [`47546270573`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47546270573) (`success`) | **All core static, type, lint, Bandit, governance, and pytest gates are GREEN on `bde26a5`!** Double-run on `27b9254` (Python 3.11.2, `numpy==2.4.6` vs CI Python 3.12 `numpy==2.5.5`): **5,528 collected tests, 0 failures across BOTH Run #1 and Run #2**, `48/48` acceptance tests pass (`0 xfailed`). Double-run on `ec2f001`: `97/97` targeted tests (`#135` + `#139` `D-02` + 48 acceptance tests) pass on both runs. |
| **G2 — Adversarial Security & Red-Team Acceptance (Offline Automated)** | **CONDITIONAL (48/48 acceptance tests PASS; 4 open code/governance items remain)** | `bde26a5` (`48/48` acceptance tests PASS; `#137` `D-03`+`D-05` merged) · Open PR `#138` (`f5a0c3f`, `18/18` PASS, all 5 core CI workflows PASS — full review-prompt: 100-way 0/100, race PASS, audit-failure PASS, `SUBSTITUTE_SESSION_UID` fail-closed, binding-ON PASS, 20× 0/20) | **`D-01`, `D-02`, `D-03`, `D-05`, `D-06`, `H-01..03`, `A3-01/03/05`, `W-1/2/3`, `NEW-06`, `#135` unit hardening gate** are ALL closed on `main` (`bde26a5`). Remaining open items: (1) **`router.py:2642, 2643, 2660, 2661` (`OPEN`)** (`self.db.add_message(...)` omits `conversation_id=self.conversation_id` — re-confirmed on `bde26a5`); (2) **`RY-06` (`OPEN`)**: request-ID correlation and guaranteed stage completion; (3) **`D-04` (`OPEN`)** (`approvalCard.js` caller check + GNOME 46-49 animation dead — #137 did NOT land D-04, see `STATUS.md §2D`) & **`test_voice_backend_select.py`** (`onnxruntime` isolation); (4) ready PRs **`#138`** (Gate 4.7 — review-prompt fully verified) + **`#136`** + Owner Decision **D6**. |
| **G3 — Installer Abuse, Upgrade & Rollback (Offline / Dry-Run)** | **MET (Offline / Dry-Run)** | `bde26a5`: `ops-layer` [`47560312938`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47560312938) (`success`) · `ec2f001`: `ops-layer` [`47558346338`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47558346338) (`success`) · `27b9254`: `ops-layer` [`47531963693`](https://github.com/rajendrakarukola17-cpu/rayanos/actions/runs/47531963693) (`success`) | `populate_models.sh` fail-closed (exit 1), `D-06` (`uninstall.sh` merged in `#123`), and `D-02` (polkit-bound root removal helper merged in `#139`) + `D-03`/`D-05` (merged in `#137` `bde26a5`) all pass. Live install/uninstall remains under G4. |
| **G4 — Target Host / Hardware / Desktop E2E** | **NOT VERIFIED** | **No live Ubuntu 26.04 VM or 8 GB hardware run or logs attached** (`N/A — NOT VERIFIED`) | Mandatory 8-step checklist (`G4-1`–`G4-8`) published in [`docs/VM_HARDWARE_VERIFICATION_CHECKLIST.md`](VM_HARDWARE_VERIFICATION_CHECKLIST.md) & [`macubuntu/tools/vm-verification-checklist.sh`](../macubuntu/tools/vm-verification-checklist.sh). |

---

## 2. Go / No-Go Decision by Release Track (`ec2f001`)

**Overall Project Verdict: `NOT RELEASE-VERIFIED`**

| Release Track | Decision | Rationale & Exact Conditions |
| --- | --- | --- |
| **Track 1: `0.x` Ops + Installer (Celina actuation disabled / `--profile macos-only`)** | **NO-GO (`NOT RELEASE-VERIFIED`)** | `D-03`+`D-05` now merged (`bde26a5`). Still blocked on: (1) Owner committing root `LICENSE` (`NEW-07`), and (2) executing `G4-1`, `G4-2`, `G4-7`, `G4-8` on a clean Ubuntu 26.04 VM with archived logs. |
| **Track 2: `1.0.0` Celina Core (with live actuation / escalation)** | **STRICT NO-GO (`NOT RELEASE-VERIFIED`)** | Requires everything in Track 1 PLUS: (1) fixing residual `router.py:2642, 2643, 2660, 2661` `self.db.add_message(..., conversation_id=self.conversation_id)` (`OPEN` — `bde26a5` still omits), (2) delivering **`RY-06` (`OPEN`)** + **`D-04` (`OPEN` — #137 did NOT land caller-check/animation fix; card renders without fade/timeout on GNOME 46-49, see `STATUS.md §2D`)** + `test_voice_backend_select.py` (`onnxruntime` isolation), (3) un-drafting/merging ready PRs **`#138`** (Gate 4.7 — review-prompt fully verified §2C) & **`#136`** + Owner Decision **D6** & Phase 2 broker client, (4) `RY-03` real model SHA-256 pinning on a networked host (per `models/RY03_PINNING_RUNBOOK.md`), and (5) passing **all 8 G4 steps (`G4-1`–`G4-8`)** on real 8 GB Ubuntu 26.04 LTS desktop hardware with archived RSS/swap logs. |
| **Track 3: Experimental Channel (Autonomy / GUI / Tier B Apple Research / `CELINA_ESCALATION`)** | **LAB-ONLY (OPT-IN, NO SLA)** | Keep `CELINA_ESCALATION=none`, `CELINA_EMBODIED` unset, and `observe_only=True` until G0–G4 are all verified. |

---

## 3. Remaining Fixes, Merge Order & Owner Decisions (`ec2f001`)

1. **Close obsolete PR `#131` & stale Issue `#103`:** PR `#131` (`7404d3d`) is completely superseded by merged PR `#135` (`a78c074`); Issue `#103` (`ruff format`) has been fixed since `f8c724b` (283 files clean).
2. **Un-draft & merge remaining ready PRs (ZERO conflicts verified via pairwise & octopus merge + `bde26a5` merge test):**
   - **PR `#137`** (`96ff9d8` → **`MERGED` @ `bde26a5`**): closed **`D-03`** + **`D-05`** — **D-04 did NOT land** (see `STATUS.md §2D`).
   - **PR `#138`** (`f5a0c3f`): Gate 4.7 connection-bound grants, UI `revoke-all`, mandatory `--expected-uid` with `SUBSTITUTE_SESSION_UID` placeholder fail-closed — **review-prompt fully verified (§2C: 100-way 0/100, race PASS, audit-failure PASS, UID fail-closed, binding-ON PASS, 20× 0/20)**.
   - **PR `#136`** (`03523c6`): G1–G4 broker design revision + Agent 3 task report (docs-only).
3. **Fix residual `router.py` session scoping (Agent 1) — `OPEN` on `bde26a5`:** Pass `conversation_id=self.conversation_id` at `macubuntu/features/celina/celina_pkg/router.py:2642, 2643, 2660, 2661` (Gear 0a-1 `everyday_agents` and Gear 0a-2 `handle_fast_intent`) so zero `CelinaRouter` writes bleed into `"default"` (re-confirmed `bde26a5`: `git show` still omits).
4. **Deliver `RY-06` (`OPEN`) + `D-04` (`OPEN` — #137 did NOT land) + voice-test isolation (Agent 4):**
   - **`RY-06` (`OPEN` — canonical definition):** **request-ID correlation and guaranteed stage completion in pipeline events** (every pipeline event carries a consistent `request_id`, and every started pipeline stage is guaranteed to emit a terminal completion/error event even on early return or exception; `bde26a5` `events.py:emit()` has neither `request_id`).
   - Fix **`D-04` (`OPEN`)** (`celina-island@macubuntu.org/approvalCard.js:35-36, 93, 101, 125` — D-Bus caller UID validation + GNOME 46-49 `easeAsync`/`timeout_add_seconds_once` fallback — see `STATUS.md §2D`) and **`tests/test_voice_backend_select.py:59-67, 96-103`** (`onnxruntime` absence isolation).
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
