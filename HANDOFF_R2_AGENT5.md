# Round 2 Independent Verification — Agent 5 Handoff (`HANDOFF_R2_AGENT5.md`)

- **Agent:** Agent 5 (`A5`, Independent Verifier & Release)
- **Branch / PR:** `arena/8702795e-rayanos` · PR [`#122`](https://github.com/rajendrakarukola17-cpu/rayanos/pull/122)
- **Phase 1 Audit Baseline:** `792feb9fec32a4a153a4ec0779e62827f536a0ea` ([`docs/BASELINE_792FEB9.md`](docs/BASELINE_792FEB9.md))
- **Prior `main` Checkpoint:** `f8c724bd8ba4e95b35bdd34e0e4510a340938ed1` (`f8c724b`)
- **Current `origin/main` Re-Verified:** `351d41949b3656a4669685e1acf0df8adb093ef4` (`351d419`, PR `#126` merged)
- **Overall Release Verdict:** **`NOT RELEASE-VERIFIED`**
- **Date:** 2026-12-01

---

## 1. Deliverables & Follow-Up Re-Verification Summary (Agent 5 Owned Files Only — Zero Product Code Edited)

1. **Merged PR `#126` (`351d419`, Agent 3 `A3-01`/`A3-03`/`A3-05`):**
   - Functional fails-before/passes-after: **5 failed** on `f8c724b` → **10 passed** on `351d419`; `6/6` protected hashes OK; `273` modules OK.
   - **CI REGRESSION CAUGHT ON `main` (`351d419`):** `mypy --strict --follow-imports=skip` fails at `macubuntu/features/celina/celina_pkg/tools/__init__.py:314: error: Returning Any from function declared to return "dict[str, str]" [no-any-return]`, breaking `macubuntu Security` CI (`47319361798` on `main` and `47340044584` on `#124`).
2. **PR `#124` (`bc7e473`, Agent 1 — updated from `e63013a`) — Verdict: `FAIL` (1 blocker fixed, 1 blocker remains):**
   - **FIXED (`d0b7c04`):** `_drain_stderr` infinite-spin / OOM on `MagicMock` is fixed (`ops-layer` `47360635542`, `Celina CI` `47360635519`, `Baseline Python 3.12` `47360635528`, and `CodeQL` all **PASS** on `bc7e473`). All 4 real-fake-subprocess lifecycle tests **PASS**.
   - **REMAINING BLOCKER (`router.py` broken session scoping):** `router.py:4748-4751` `@property def conversation_id(self) -> str:` is **still** pasted inside module-level `_agent4_available_ram_gb()` after `return 0.0` (dead code; AST verified `CelinaRouter` has no `conversation_id`), and `router.py:2619, 2620, 2637, 2638` still call `self.db.add_message(...)` without `conversation_id=`. Also revert overlapping edit to `test_agent5_adversarial_verification.py`.
   - **Scope note:** **Agent 4's `RY-06` is still NOT delivered.**
3. **PR `#123` (`851461c`, Agent 2 — updated from `99a2164`) — Verdict: `NEW-06`/resume/`416` & `D-01`/`D-02`/`H-01..03` `PASS`; needs conflict cleanup + `uninstall.sh:166` typo fix; `RY-03` `NOT VERIFIED` (offline):**
   - `ops-layer` (`47359401115`), `Celina CI` (`47359400928`), `Baseline Python 3.12` (`47359400829`), and `CodeQL` **PASS** on `851461c` (only `macubuntu Security` `47359401031` fails on inherited `#126` `mypy --strict`).
   - Added `D-01`/`D-02` (`apps/macubuntu-center/installer.py`), `H-01..H-03` (`hardware-release-gate.sh`), and partial `D-06` (`uninstall.sh`), **but**: (a) conflicts with `#124`/`#122` on `telemetry.py`, `dispatch.py`, and `test_agent5_adversarial_verification.py`; (b) `macubuntu/uninstall.sh:166` still has typo `celina-ebpf-sense.service` (should be `celina-ebpf-sensor.service`) and omits `celina-npu@.service` + `macubuntu-ram-change.service`; (c) 2 non-blocking `download_models.py` resilience edge cases remain (`206` missing `Content-Range` at line `450`, clean-FIN premature EOF).
4. **PR `#125` (`9883b3f`, Agent 3 docs) — Verdict: Design docs `PASS`; Phase 2 `NOT VERIFIED` (awaiting D6):**
   - Corrected the false "orphan commit / GC'd `792feb9`" baseline claim, narrowed `A3-05`, fixed test count, and revised Gate 4.7 design for separate broker identity (D6 open & blocking).
5. **Temporary Combined Merge (`main 351d419 + #123 99a2164 + #124 e63013a + #122`):**
   - Merged cleanly with **0 conflicts** in `/tmp/agent5-verify` (deleted before commit).
   - Sandbox Python `3.11.2` (`numpy==2.4.6` substituted for `numpy==2.5.5`, `onnxruntime` omitted; CI runs Python `3.12`): `ruff check`/`format`, `ruff S,B,ASYNC`, `bandit -ll` (0 Medium/High), `pip-audit` (0 CVEs), `verify_layer.sh`, all governance scripts, and `137` targeted/acceptance pytest tests **PASSED** (confirming `#105` partial-file cleanup test genuinely exercises `urlopen`, NOT `urlretrieve`).
   - **Failed gates on temporary merge:** (1) `mypy --strict` at `tools/__init__.py:314` (`#126` regression on `main`), (2) full `pytest tests/` hang/OOM (`#124` `_drain_stderr` on `MagicMock`), and (3) Agent 5's 2 new `#124` defect-catching acceptance tests.
6. **New Acceptance Tests (`macubuntu/tests/acceptance/test_agent5_adversarial_verification.py`):**
   - Hardened `#105` unpinned test to patch both `urlretrieve` and `urlopen`.
   - Added 6 independent tests: 4 real-fake-subprocess (`sys.executable` HTTP child) tests for stderr pipe flood, `load()` timeout hang, unconfirmed `sleep()`, and served-model mismatch; plus 2 regression tests that hard-fail on `e63013a`'s dead-code `conversation_id` and `_drain_stderr` `MagicMock` infinite loop.

---

## 2. Requests to Other Agents (Outside Agent 5 Write Scope — Per Rule R1)

1. **Agent 3 (`#126` follow-up on `main` `351d419` — P1 CI regression):** Fix `mypy --strict --follow-imports=skip` failure at `macubuntu/features/celina/celina_pkg/tools/__init__.py:314` (`Returning Any from function declared to return "dict[str, str]" [no-any-return]`).
2. **Agent 1 (`#124` `e63013a` — 2 P1 blockers):**
   - Move `@property def conversation_id(self) -> str:` out of `_agent4_available_ram_gb()` (`router.py:4748-4751`) onto `CelinaRouter`, pass `conversation_id=self.conversation_id` in all `self.db.add_message(...)` calls (`router.py:2619-2638`), and test a real `CelinaRouter`.
   - Guard `_drain_stderr` (`llama_server.py:66-76`) with `if not isinstance(chunk, (bytes, bytearray, memoryview)): break` to eliminate the `MagicMock` infinite spin / 47-minute `ops-layer` CI hang.
3. **Agent 4 (`RY-06` — still NOT delivered):** Deliver `RY-06` (`main_brain.py` / RAM guardrail work) as a separate PR; it is NOT in `#124` or `main`.
4. **Agent 2 (`#123` `99a2164` polish + Phase 3 `D-06`):**
   - Optional resilience polish: reject missing/empty `Content-Range` on HTTP `206` at `download_models.py:450` (`if not content_range.startswith(...)`), and consider detecting premature EOF (`received < Content-Length`) before deleting `.part`.
   - Fix Phase 3 `D-06` in `macubuntu/uninstall.sh` (`rm -f /etc/macubuntu/` missing `-r`, `celina-ebpf-sense.service` & `ydotool.service` typos, missing service/D-Bus/polkit cleanup).
5. **Desktop / GNOME / Hardware Owners (Phase 3 Findings `D-01`–`D-05`, `H-01`–`H-03`):**
   - `D-01`/`D-02`/`D-03` (`apps/macubuntu-center/{installer.py,backend.py}`), `D-04`/`D-05` (`celina-island@macubuntu.org/{approvalCard.js,metadata.json}`), `H-01`–`H-03` (`tools/hardware-release-gate.sh`), `test_voice_backend_select.py` (`onnxruntime` isolation), and `celina-approval-broker.service` (`SystemCallArchitectures=native`).

---

## 3. Owner Decisions Needed

1. **`NEW-07`:** Choose and commit a canonical root `LICENSE` file (`docs/LICENSE_DECISION.md`).
2. **Decision D6 (`PR #125` `9883b3f`):** Approve separate broker identity design before Agent 3 Phase 2.
3. **PR Sequence:** Fix `#126` `mypy --strict` on `main`; fix `#124`'s 2 blockers; close superseded `#121`; merge `#123`, `#124`, `#125`, `#122`; deliver Agent 4 `RY-06`; re-run all gates on final Python 3.12 merged SHA.
4. **Close stale GitHub Issue `#103`** (`ruff format --check` clean across 283 files).
5. **Execute G4 (`G4-1`–`G4-8`)** on a clean 8 GB Ubuntu 26.04 LTS VM / hardware host (`NOT VERIFIED`).
