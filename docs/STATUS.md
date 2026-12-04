# Project Status (`rayanos` / `macubuntu`)

**Single source of truth for release gates, open P0/P1 defects, and last verified evidence.**
Last independent verification: **2026-12-03** by **Agent 5 (Independent Verifier — Pass 5)** against fresh-cloned `origin/main` commit `0d63349` (following merged PRs `#101`, `#102`, `#108`, `#110`, `#112`, `#113`, `#114`, `#116`, with PRs `#111` and `#115` still `[OPEN]`).

---

## 1. Live Release Gate Status (G0–G4)

| Gate | Scope | Status | Summary & Evidence (`0d63349`) |
| --- | --- | --- | --- |
| **G0 — Repository Hygiene & Supply Chain** | Clean git tree, no leaked secrets/logs/archives, protected hashes, pinned deps, `pip-audit`, `gitleaks` | **FAIL (1 New CVE Blocker in `requirements-ci.txt`)** | - **Verified fixed since Pass 4:** **[#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104)** (`requests==2.34.2`, PR `#114`) and **[#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105)** (fail-closed `download_models.py --verify-sha` + atomic `.part`, PR `#110`) are **CLOSED & VERIFIED FIXED**; 5 of 6 `requirements*.txt` files pass `pip-audit` with **0 vulnerabilities**; protected hashes (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py` (**OK** `5ebf8fb45183b9a1...`), `check_tool_pins_sync.py` (**OK**), `check_version_consistency.py` (**`4.4.0` OK**).<br>- **Remaining G0 Blocker:** `pip-audit --no-deps --disable-pip -r macubuntu/tools/requirements-ci.txt` **FAILS** with **6 known advisories in `filelock==3.16.1`** (`PYSEC-2026-1374`, `PYSEC-2026-1375`, `CVE-2026-112909`, `CVE-2026-112910`; fix version **`4.2.1`**), causing `macubuntu Security, Reliability & Hardware CI` (`lint-and-security-tests`, `job/144333201839`) to fail on `main` (`0d63349`). |
| **G1 — Static Analysis, Types, Imports & Flake-Free Tests** | `ruff`, `mypy --strict`, `bandit -ll/-lll`, `verify_layer.sh`, `classify_modules.py`, 2x flakiness pytest | **MET** | - **[#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103) VERIFIED FIXED (ready to close):** `Celina CI` (`lint`, `security`, `test`) and `ops-layer` (`install / rollback / health layer`, `macubuntu test suite`) are **ALL `SUCCESS`** on `0d63349`.<br>- Fresh-clone checks on `/tmp/agent5-pass5-clone` (`0d63349`): `ruff check --select F,E9,B` (**PASS**), `ruff format --check` (**280 files formatted**), `bandit -lll` & `bandit -ll` (**0 High / 0 Medium**), `classify_modules.py --check` (**270 modules, 0 boundary violations**), `ops/bin/verify_layer.sh` (**PASS**).<br>- **2x fresh-clone flakiness pytest run:** **5,182 collected — 5,171 passed, 0 failed, 0 errors, 11 skipped** on both Run 1 (138s) and Run 2 (133s) — **0 flakiness**. (5,189 total with the 7 new Pass 5 acceptance tests on this branch.) |
| **G2 — Security & Red-Team Acceptance (Offline Automated)** | Prompt-injection defense, approval broker binding, sandbox isolation, SSRF, file-tool defenses, `#105`–`#107` | **CONDITIONAL (`#106` & `#107` PRs Unmerged)** | - **31/31** core + `#105` adversarial acceptance tests in `tests/acceptance/test_agent5_adversarial_verification.py` **PASS** (29 prior + 2 new `#105` tests permanently locking fail-closed `--verify-sha` and atomic `.part` cleanup).<br>- **5 new strict-xfail (`strict=True`) red-team tests** prove that **[#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106)** (PR `#111` still `[OPEN]`) and **[#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107)** (PR `#115` still `[OPEN]`) remain live on `main` (`0d63349`) until merged. |
| **G3 — Installer, Upgrade & Rollback Safety (Offline / Dry-Run)** | Dry-run zero side effects, malformed arg rejection, upgrade idempotency, rollback | **MET** *(live host install under G4)* | Dry-run zero side effects, exit-2 input validation, and idempotent FTS DB migration remain verified passing within the 2x 5,182-test run on `0d63349`. |
| **G4 — Target Host / Hardware / Desktop E2E** | Bare-metal Ubuntu 26.04 LTS install, live `bwrap`, live `celina-approval-broker.service`, live models/voice, 8 GB OOM/soak | **NOT VERIFIED** | Not executed on real hardware or Ubuntu 24.04/26.04 LTS desktop VM. Real-host runtime is also blocked by unmerged PR `#111` (`#106`) and PR `#115` (`#107`), plus 3 end-to-end wiring gaps identified in the post-Agent-5 wiring audit (dead `l0_cache.check()`, disconnected live voice emotion loop, and split-brain `resolved_at` telemetry). |

---

## 2. GitHub Issues & PRs Status (`0d63349`)

| Issue / PR | Severity | Current State | Pass 5 Verification Verdict |
| --- | --- | --- | --- |
| [#103](https://github.com/rajendrakarukola17-cpu/rayanos/issues/103) | Blocker / CI | `[OPEN]` | **VERIFIED FIXED — READY TO CLOSE.** `ruff format --check` passes across 280 files; `Celina CI` (`lint`, `security`, `test`) is `SUCCESS` on `main` `0d63349`. |
| [#104](https://github.com/rajendrakarukola17-cpu/rayanos/issues/104) (PR `#114`) | High / Supply Chain | `[CLOSED]` | **VERIFIED FIXED** (`requests==2.34.2` clean), **but superseded by a new G0 blocker**: `filelock==3.16.1` in `macubuntu/tools/requirements-ci.txt` fails `pip-audit` with 6 advisories (fix `4.2.1`). |
| [#105](https://github.com/rajendrakarukola17-cpu/rayanos/issues/105) (PR `#110`) | High / Supply Chain | `[CLOSED]` | **VERIFIED FIXED & LOCKED** by 2 new passing red-team tests in `test_agent5_adversarial_verification.py`. |
| [#106](https://github.com/rajendrakarukola17-cpu/rayanos/issues/106) (PR `#111`) | High / Security & Runtime | `[OPEN]` (PR `#111` `[OPEN]`) | **NOT YET MERGED TO `main`.** Confirmed live on `0d63349` via 2 strict-xfail tests (`voice_backends.py` env leak & `"---json"` typo; `gear05._llama_generate()` dropping `keep_alive=0`). |
| [#107](https://github.com/rajendrakarukola17-cpu/rayanos/issues/107) (PR `#115`) | High / Security, OOM & Runtime | `[OPEN]` (PR `#115` `[OPEN]`) | **NOT YET MERGED TO `main`.** Confirmed live on `0d63349` via 3 strict-xfail tests (Git LFS pointers accepted if padded, `server.unload()` not called before `main_brain.wake()`, `prompts.assemble()` lacks untrusted-data framing). |
| PR [#101](https://github.com/rajendrakarukola17-cpu/rayanos/pull/101) | Feature | `[MERGED]` | **MERGED** into `main` prior to `0d63349`. |
| [#10](https://github.com/rajendrakarukola17-cpu/rayanos/issues/10) | Info / Ops | `[OPEN]` | History rewrite notice (informational). |

---

## 3. Last Independent Evidence Run (`0d63349`, 2026-12-03)

- **Target commit:** `origin/main` `0d63349668dbccec7f725b202362e819b674295f`
- **GitHub Actions on `0d63349`:**
  - `Celina CI`: `lint` **SUCCESS**, `security` **SUCCESS**, `test` **SUCCESS** (`release` skipped on non-tag push)
  - `ops-layer`: `install / rollback / health layer` **SUCCESS**, `macubuntu test suite` **SUCCESS**
  - `macubuntu Security, Reliability & Hardware CI`: `lint-and-security-tests` **FAILURE** (`job/144333201839` — failed at `Security: pip-audit vulnerability scan` on `filelock==3.16.1` in `macubuntu/tools/requirements-ci.txt`; ruff, `mypy --strict`, and bandit inside the same job passed)
- **Fresh clone (`/tmp/agent5-pass5-clone`, Python 3.11.2, isolated venv):**
  - 2x `PYTHONPATH=features/celina pytest -q tests/`: **5,182 collected — 5,171 passed, 0 failed, 0 errors, 11 skipped** on Run 1 (138s) and Run 2 (133s); **0 flakiness**.
  - `tests/acceptance/test_agent5_adversarial_verification.py` (with Pass 5 additions): **31 passed, 5 xfailed (`strict=True`), 0 failed**.
  - `ruff check --select F,E9,B` (**PASS**), `ruff format --check` (**280 files formatted**), `bandit -lll` & `bandit -ll` (**0 High / 0 Medium**), `update_protected_hashes.py --check` (**6/6 OK**), `validate_codeowners.py` (**OK**), `validate_configs.py` (**3/3 OK**), `manifest_integrity.py --verify` (**OK**), `ops/bin/check_tool_pins_sync.py` (**OK**), `ops/bin/check_version_consistency.py` (**`4.4.0` OK**), `features/celina/tools/classify_modules.py --check` (**270 modules, 0 violations**), `ops/bin/verify_layer.sh` (**PASS**).
  - `pip-audit --no-deps --disable-pip`: **0 vulnerabilities** on 5 requirements files; **6 vulnerabilities in `filelock==3.16.1`** on `macubuntu/tools/requirements-ci.txt`.

---

## 4. Stale / Scratch Files Inventory (Outside Agent 5 Write Scope)

- Root handoff/scratch files on `main` (recommend moving under `notes/` or pruning before tagging): `HANDOFF_AGENT1.md`–`HANDOFF_AGENT5.md`, `macubuntu-tools-package-plan.md`, `macubuntu-tools-package-proposed.diff`, `macubuntu-pending-tests/`.
- Superseded historical status files: `notes/release/READINESS.md`, `notes/release/STATE.md`, `macubuntu/audit-reports/FINAL.md`.
