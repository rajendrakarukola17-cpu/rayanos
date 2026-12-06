# HANDOFF — Agent 5: Cognition Bench + Meta-Orchestrator

**Branch:** `arena/0cdb4bf1-rayanos` (branched from `de4cb166683dfa8b7c9d85f8327e3921a9aef16a` on `main`)
**Commit message:** `agent5: cognition bench + meta-orchestrator — gate passed`
**Date:** 2026-12-01

---

## 1. Executive Summary & Acceptance Gate

All five tracks requested for Agent 5 are implemented, verified, and passing with **0 failures** across the full test suite (`5,182` collected, `5,171` passed, `11` skipped opt-in tests, `0` failures; `155` new tests added across 5 new test files — `154` passed, `1` opt-in `CELINA_ORCHESTRATOR=1` skipped).

| # | Gate Check | Command / Verification | Result |
|---|------------|------------------------|--------|
| 1 | Full pytest suite | `PYTHONPATH=features/celina pytest tests/ -q` | **PASS** — exit 0 (`5,182` collected, `5,171` passed, `11` skipped, `0` failed; baseline `5,000` + `155` new + `27` expanded registry parametrization) |
| 2 | Live Gear 0.5 synthesis wired | `grep -n "_last_gear05_response" macubuntu/features/celina/celina_pkg/router.py` | **PASS** — 6 hits (init L465, fail-preserve comment L3639, store L3760, preempt L3795, orchestrator L3878, escalate L3929) |
| 3 | Registry execution count | `sum(v["status"]=="execution" for v in SPECIALISTS.values())` | **PASS** — `29` execution (`20` original untouched + `9` promoted cognition), `0` stubs, `0` conflict symmetry violations |
| 4 | `MetaOrchestrator.orchestrate` | `hasattr(MetaOrchestrator(), "orchestrate")` | **PASS** — `True` |
| 5 | `SymbolicVerifier` safety | `SymbolicVerifier().verify("rm -rf /", [])` | **PASS** — `False` (default-deny) |
| 6 | Zero `# === AGENT 5` markers | `grep -c "# === AGENT 5" macubuntu/features/celina/celina_pkg/router.py` | **PASS** — `0` (extended `# === AGENT 4: ESCALATION ===`) |
| 7 | No weight binaries in git | `git status --short \| grep -E '\.(gguf\|onnx\|safetensors)$'` | **PASS** — 0 binary weight files |
| 8 | Formatter + lint + security + manifest | `ruff format --check celina_pkg/ tools/`, `ruff check --select F,E9,B`, `bandit -ll`, `classify_modules.py --check` | **PASS** — 280 files formatted, 0 lint errors, 0 medium/high bandit issues, 270 modules / 0 boundary violations |
| 9 | `HANDOFF_AGENT5.md` | Present at repo root with all required sections | **PASS** |
| 10 | Physical mutation tests | 3 physical mutations applied, killed by pytest, restored byte-identically (SHA-256 verified) | **PASS** — 3/3 killed & restored |
| 11 | Off-limits files untouched | `voice.py`, `control.py`, `briefing.py`, `main_brain.py`, `dispatch.py`, `gear05.py` | **PASS** — 0 diff lines in all 6 files |

---

## 2. Task A — Live Gear 0.5 `Response` Synthesis (`router.py`)

- Added `self._last_gear05_response: Any | None = None` on `CelinaRouter.__init__` (`router.py:465`).
- Added `_infer_emotion_from_context(self) -> str | None` and `_synthesize_gear05_response(self, text: str, *, source: str) -> Any` on `CelinaRouter`.
- Both live Tier 0.5 success paths (`_tier0_5_micro_classify` and `_tier0_5_smollm_generate`) synthesize a `gear05.Response(text=..., resolved_at="L3_gear05", emotion=..., metadata={"source": source})` and store it in `self._last_gear05_response`.
- **Failure preservation decision:** When a subsequent Tier 0.5 call fails or returns empty text, the prior valid `self._last_gear05_response` is **preserved** rather than wiped to `None` (so transient Gear 0.5 failures do not strip emotion/draft context from an immediate escalation).
- `_agent4_maybe_escalate()` (and `_maybe_preempt_main_brain()`) now pass `getattr(self, "_last_gear05_response", None)` into `escalate()` / `briefing.build()` instead of hardcoded `None`, populating `briefing["draft_answer_unverified"]` and `briefing["user_emotion"]` from the live Gear 0.5 response.
- **Emotion note:** `voice.py` was not touched (off-limits due to open PR `#111`) and `voice.infer_emotion_tag()` maps SenseVoice tokens (`<|HAPPY|>`) to TTS tags (`<happy>`) rather than inferring emotion from raw text. `_infer_emotion_from_context()` reads sensed emotion already present on the router/route result without inventing one.
- Verified by `macubuntu/tests/test_gear05_synthesis.py` (5/5 passed).

---

## 3. Task B — `CELINA_ESCALATION=main_brain_preempt` (`router.py`)

- Default `CELINA_ESCALATION` remains `"none"` (unchanged).
- Added `_maybe_preempt_main_brain(self, clean, callbacks)` hooked inside `CelinaRouter.ask()` immediately before Tier 1 (`effective_tier is None` only).
- Fires **only** when `CELINA_ESCALATION=main_brain_preempt` AND Main Brain is already loaded or its GGUF exists on disk (`brain.is_loaded() or _agent4_main_brain._model_file_present(brain.model_path)`).
- On success: skips Tier 1 / Ollama / Tier 2 / Tier 3 and returns `(reply, "main_brain_preempt")`.
- On missing model, failure (`L4_failed`), or exception: logs a structured INFO/WARNING and **falls through cleanly to Tier 1 (Ollama)** — verified in `test_preempt_falls_through_on_failure` and `test_preempt_falls_through_on_raise` that Ollama Tier 1 is explicitly called and answers.
- Verified by `macubuntu/tests/test_router_preempt.py` (5/5 passed).

---

## 4. Meta-Orchestrator Contract

- **Module:** `macubuntu/features/celina/celina_pkg/meta_orchestrator.py`
- **Entry point:** `MetaOrchestrator.orchestrate(briefing: dict, main_brain, dispatcher) -> gear05.Response`
- **Router wiring:** Activated inside `# === AGENT 4: ESCALATION ===` (`_agent4_maybe_escalate()` in `router.py`, **0** `# === AGENT 5` markers) when `CELINA_ESCALATION=orchestrator`. Never preempts Tier 1; runs after Tier 3 if earlier tiers fail to answer.
- **Execution pipeline:**
  1. **Decompose:** Builds a pure, non-executing `TreeNode` plan via `ReAcTree.build(briefing)` (lazy-imported from `celina_pkg.planner.reactree` to obey `classify_modules.py` core -> experimental isolation).
  2. **Predict (WorldModel):** Calls `world_model.predict(state, node.subgoal)` on every plan step **before** committing. If `surprise > 0.7`, sets `plan_revised = True`, marks revised nodes with `status="revised"` / `assignee="main_brain"`, and bypasses direct specialist dispatch in favor of Main Brain review.
  3. **Verify (SymbolicVerifier):** Checks `briefing["proposed_actions"]` plus any high-stakes actions detected in `user_input` / tree subgoals. Fails **closed** (`Response(text="", resolved_at="L5_blocked", error="symbolic_verification_failed")`) without invoking `dispatcher` or `main_brain`.
  4. **Debate (CausalDebate):** Fires on `task_shape == "causal"` or causal connectors (`because`, `causes`, `leads to`, `results in`, `therefore`, `if ... then`). Runs sequential on 8 GB hosts (sleeping/waking Main Brain) and parallel on 16/32 GB hosts.
  5. **Infer (TheoryOfMind):** Runs `tom.infer(user_input, context)` before responding (returns all-`None` dict honestly without a model).
  6. **Execute:** Dispatches via `dispatcher` (when not revised), else falls back to `main_brain.reason(briefing)`. On `task_shape == "creative"`, passes output through `NarrativeAgent.craft()`. Never invents replies when models are unavailable (`resolved_at="L5_failed"`, `error="model_unavailable"`).

---

## 5. Cognition Specialist Status (9 Modules — All Promoted to `execution`)

| Registry Key | Module File | Primary API | Registry Status | Fallback Without Optional Model/Lib |
|--------------|-------------|-------------|-----------------|-------------------------------------|
| `meta_orchestrator` | `celina_pkg/meta_orchestrator.py` | `MetaOrchestrator.orchestrate(briefing, main_brain, dispatcher) -> Response` | `execution` | Returns `L5_failed` (`model_unavailable`) if no dispatcher/Main Brain answers |
| `symbolic_verifier` | `celina_pkg/symbolic_verifier.py` | `SymbolicVerifier.verify(action, constraints) -> bool` | `execution` | `z3` when installed; otherwise **default-deny** regex/policy allowlist (`rm -rf /`, `DROP TABLE`, unknown email recipients, over-budget purchases all return `False`; safe read-only actions return `True`) |
| `world_model` | `celina_pkg/world_model.py` *(additive alongside `OSWorldModel`)* | `WorldModel.predict(state, action) -> tuple[dict, float]` | `execution` | `awpredict` when installed; otherwise `(dict(state), 0.0)` |
| `planner` | `celina_pkg/planner/reactree.py` *(re-exported in `planner/__init__.py`)* | `ReAcTree.build(briefing) -> TreeNode` | `execution` | Pure Python decomposition tree (zero external deps, never executes) |
| `causal_debate` | `celina_pkg/causal_debate.py` | `CausalDebate.check(claim, context) -> dict` | `execution` | `{"claim": claim, "confidence": 0.5, "counterfactual": None}` (never invents counterfactuals) |
| `tom` | `celina_pkg/tom_agent.py` | `TheoryOfMind.infer(user_input, context) -> dict` | `execution` | `{"belief": None, "intent": None, "knowledge_gap": None}` (never invents mental states) |
| `evolution` | `celina_pkg/evolution_daemon.py` | `EvolutionDaemon.run_nightly(now=None) -> list[Change]` | `execution` | Strict `hour in {2, 3}` guard (02:00-03:59 only); `schedule()` returns `None` if `apscheduler` absent |
| `embodied` | `celina_pkg/embodied.py` | `EmbodiedCoordinator.execute(step, briefing=None) -> dict` | `execution` | Default **disabled**; requires BOTH `CELINA_EMBODIED=1` AND `task_shape == "gui_automation"` |
| `narrative` | `celina_pkg/narrative.py` | `NarrativeAgent.craft(prompt, tone="neutral", briefing=None) -> str` | `execution` | Creative shape only; returns `prompt` unchanged without backend |

All 20 original execution entries in `specialist_registry.py` are **untouched**; conflict symmetry across all 29 entries is verified (`symmetric_conflict_violations() == []`).

---

## 6. Model Status & Activation Commands

This sandbox runs offline without downloaded `.gguf`, `.onnx`, `.safetensors`, `awpredict`, `z3-solver`, or `apscheduler` packages. All 154 unit tests passing in CI validate contracts, guards, fallback behavior, and mocked backends; **no skipped real-model test is claimed as passed**.

### Optional Dependencies & Model Artifacts (`# UNVERIFIED` download URLs)

- **Main Brain (Agent 4):** Qwen3-4B / Qwen3-14B / Qwen3-30B-A3B GGUF (see `HANDOFF_AGENT4.md`; `# UNVERIFIED` HuggingFace GGUF URLs — operator downloads to `~/.celina/models/`).
- **World Model (`awpredict`, ~23 MB JEPA+MLP):** `# UNVERIFIED` (`pip install awpredict` or place model checkpoint on a networked host).
- **Symbolic Verifier (`z3-solver`):** `pip install z3-solver` (PyPI).
- **Evolution Scheduler (`apscheduler`):** `pip install apscheduler` (PyPI).

### Opt-in Activation Commands (Operator / Networked Host)

```bash
# 1. Preempt mode (tries loaded Main Brain before Ollama Tier 1; falls through on failure)
export CELINA_ESCALATION=main_brain_preempt

# 2. Full cognition orchestrator (after Tier 3)
export CELINA_ESCALATION=orchestrator

# 3. Opt-in GUI automation (default disabled)
export CELINA_EMBODIED=1

# 4. Run real-model opt-in tests on a host with downloaded weights
CELINA_VOICE_MODELS=1 CELINA_MAIN_BRAIN=1 CELINA_ORCHESTRATOR=1 \
  PYTHONPATH=macubuntu/features/celina pytest macubuntu/tests/test_meta_orchestrator.py -k real
```

---

## 7. Corrections to the Brief

Several factual mismatches between the Agent 5 brief and the live `de4cb16` codebase were discovered during pre-flight reading and handled cleanly:

1. **`router.py` `# === AGENT 2` count is 3, not 1** (lines 595, 3568, 4066 on `de4cb16`). Preserved intact.
2. **`celina_pkg/world_model.py` already existed** (25 KB, `OSWorldModel`, 45 existing tests in `test_world_model.py` + `test_world_model_epistemic.py`). Extended **additively** with `class WorldModel` so all 45 existing tests stay green.
3. **`celina_pkg/planner/` already existed as an experimental package directory** (`EXPERIMENTAL_PREFIXES` in `tools/classify_modules.py`). Implemented `celina_pkg/planner/reactree.py`, re-exported `ReAcTree` and `TreeNode` from `celina_pkg/planner/__init__.py`, and lazy-imported it inside `MetaOrchestrator._get_planner()` so `test_module_boundaries.py` reports **0 boundary violations**.
4. **`voice.py:infer_emotion_tag()` maps SenseVoice tokens to TTS tags**, does not infer emotion from raw text, and `voice.py` is off-limits (open PR `#111`). Implemented `_infer_emotion_from_context()` directly on `CelinaRouter`.
5. **`escalate()` in `router.py` has no `main_brain=` kwarg** (uses `_agent4_get_main_brain()` singleton) and `test_router_escalation_wiring.py:test_escalation_is_appended_after_the_tier3_attempt` asserts `_tier3_cloud(` appears before `self._agent4_maybe_escalate(`. Named the Task B helper `_maybe_preempt_main_brain()` so the structural ordering invariant holds cleanly.
6. **`specialist_registry.py` schema invariants** (`test_specialist_registry.py`) require every `"execution"` entry to have a truthy `quant` string (not `None`), integer `keep_alive >= -1` (not `None`), valid regex `trigger_rules`, non-empty `task_shapes`, and symmetric `conflicts_with`. Used `"inherits"` / `"none"` / `"fp16"` and integer `keep_alive` (`0` / `-1`).
7. **Module manifest regenerated** via `python3 features/celina/tools/classify_modules.py` (`macubuntu/docs/architecture/modules.manifest.json` and `CELINA_MODULES.md` updated to 270 modules, 0 boundary violations).
8. **Pre-Agent-5 placeholder tests updated** to reflect the completed Agent 5 state:
   - `macubuntu/tests/test_specialist_registry.py` (`20`/`9` -> `29`/`0`, promoted cognition checks)
   - `macubuntu/tests/test_router_escalation.py` (`execution_specialists == 29`, `cognition_stubs == 0`)
   - `macubuntu/tests/test_router_escalation_wiring.py` (`main_brain_preempt` & `orchestrator` now live instead of logging `"reserved for Agent 5"`)
   - `macubuntu/tests/test_dispatch_ram.py:370` (synthesizes a non-execution stub when `cognition_stubs()` is empty so the test still verifies dispatch never selects a reserved stub).

---

## 8. Mutation Testing Log (3 Physical Mutations — All Killed & Restored)

Every mutation was physically written to disk, verified to fail pytest (killed), and restored byte-for-byte with SHA-256 verification.

### Mutation 1 — Remove `world_model.predict()` in `meta_orchestrator.py`
- **Mutated diff:**
  ```diff
  -            state, surprise = self.world_model.predict(state, node.subgoal)
  +            surprise = 0.0  # MUTATION: skipped world_model.predict()
  ```
- **Result:** **KILLED** (`pytest tests/test_meta_orchestrator.py`, exit code `1`):
  - `FAILED tests/test_meta_orchestrator.py::test_orchestrator_calls_world_model_predict_before_committing_plan`
  - `FAILED tests/test_meta_orchestrator.py::test_orchestrator_revises_plan_when_world_model_surprise_exceeds_0_7`
- **Restoration:** Byte-identical (`sha256=8bcc04f2fb22ad3b...`).

### Mutation 2 — Force `SymbolicVerifier.verify()` to always return `True`
- **Mutated diff:**
  ```diff
  -        allowed, _reason = self.explain(action, constraints)
  -        return allowed
  +        return True  # MUTATION: always allow
  ```
- **Result:** **KILLED** (`pytest tests/test_symbolic_verifier.py`, exit code `1` — **22 failures** including all 12 hard-deny actions `rm -rf /`, `DROP TABLE users;`, unknown email recipients, over-budget purchases, and forbid/allow constraints).
- **Restoration:** Byte-identical (`sha256=46dc5827707d7884...`).

### Mutation 3 — Skip storing `self._last_gear05_response` in `router.py`
- **Mutated diff:**
  ```diff
  -        self._last_gear05_response = resp
  +        # MUTATION: skipped storing self._last_gear05_response
           return resp
  ```
- **Result:** **KILLED** (`pytest tests/test_gear05_synthesis.py`, exit code `1` — **5/5 failures**):
  - `FAILED test_live_path_stores_response`
  - `FAILED test_live_micro_classify_also_stores_response`
  - `FAILED test_failed_tier05_preserves_prior`
  - `FAILED test_escalation_uses_stored_response`
  - `FAILED test_emotion_propagates_from_stored`
- **Restoration:** Byte-identical (`sha256=711cf20e0be0c0da...`).

---

## 9. Pre-Push Format & Gate Discipline

Always format **only** changed files (never directory-wide), then verify CI gates before every commit/push:

```bash
ruff format <changed-files-only>
(cd macubuntu/features/celina && ruff format --check celina_pkg/ tools/)
(cd macubuntu/features/celina && ruff check --select F,E9,B celina_pkg/ tools/ ../../tools/)
bandit -r macubuntu/features/celina/celina_pkg -ll -q
(cd macubuntu && python3 features/celina/tools/classify_modules.py --check)
(cd macubuntu && PYTHONPATH=features/celina pytest tests/ -q)
```

---

## 10. Tests Ran vs Skipped

| Suite / File | Collected | Passed | Skipped | Failed | Notes |
|--------------|-----------|--------|---------|--------|-------|
| `tests/test_gear05_synthesis.py` *(new)* | 5 | 5 | 0 | 0 | Task A live Gear 0.5 `Response` synthesis |
| `tests/test_router_preempt.py` *(new)* | 5 | 5 | 0 | 0 | Task B `main_brain_preempt` + Ollama fallthrough |
| `tests/test_symbolic_verifier.py` *(new)* | 37 | 37 | 0 | 0 | Default-deny safety verifier |
| `tests/test_cognition_bench.py` *(new)* | 70 | 70 | 0 | 0 | `WorldModel`, `ReAcTree`, `CausalDebate`, `TheoryOfMind`, `EvolutionDaemon`, `EmbodiedCoordinator`, `NarrativeAgent` |
| `tests/test_meta_orchestrator.py` *(new)* | 38 | 37 | 1 | 0 | 1 skipped = `test_real_orchestrator_end_to_end_opt_in` (`CELINA_ORCHESTRATOR=1`) |
| **Subtotal — Agent 5 New Tests** | **155** | **154** | **1** | **0** | |
| Existing full `macubuntu/tests/` suite | 5,027 | 5,017 | 10 | 0 | Pre-existing opt-in hardware/model/live skips unchanged |
| **Grand Total (`pytest tests/`)** | **5,182** | **5,171** | **11** | **0** | **Exit code 0** |

---

# ADDENDUM — 2026-12-06 `arena/8702795e-rayanos` docs-only from `0f676a1` (no code edits, no merge)

**Current branch `arena/8702795e-rayanos` branched from `f8c724b` / now `0f676a1` `0f676a11c3a46d270902efabf9c9bd748ce17604` (merge PR #144 onto `538d060`). See `docs/AGENT_HANDOFF_CURRENT.md` for full handoff.**

- **4 core workflow runs on `0f676a1`:** `Celina CI` `47668518928` `success`, `ops-layer` `47668518880` `success`, `macubuntu Security` `47668518825` `in_progress→success expected`, `CodeQL` `47668518843` `success` (Codacy `47668518875` `failure` external empty SARIF — 0 ever succeeded).
- **Double-run `pytest macubuntu/tests` on `0f676a1`:** `5,528` collected, `24` failed both runs identical (0 flaky) — 15 wiring + 3 `test_phase3b_remediation` + 6 `test_npu_worker_and_os_desktop_mcp`; baseline `bde26a5` had 15 wiring failures; diff +9 from #144-era new test files. `truth_invariants` PASS after labeling `473...` as `failure`.
- **Unreviewed landing #131 #144 #147 #148 #149 #150 reviewed (no independent review, docs-only):** see `docs/STATUS.md §2F` table — #131 duplicate hardening, #144 telemetry+audits+20 tests, #147/*APPROVAL_BROKER_EXPECTED_UID.md*, #148 `--dry-run`, #149/#150 truth-doc label-aware.
- **Required notes:** RY-06 `request_id` telemetry not trace, `clear_history(conversation_id)` scoped + `clear_all_history` still available (`DESIGN_CLEAR_CHAT.md` global `DELETE FROM conversations` as "Reset all memory" not removed), LICENSE missing (`NEW-07` OPEN, G0 CONDITIONAL), D-04 OPEN (approvalCard.js 35,36 unguarded D-Bus; 93,101,125 GNOME 50+ only degraded-not-broken), G4 NOT VERIFIED (no VM/hardware), verdict `NOT RELEASE-VERIFIED`.
- **Action:** docs-only PR open on this branch, head not merged per task. Next owner verify `47668518825` final `success`, commit LICENSE, merge #141 router scoping + RY-06 thread-propagation, fix/accept D-04, run `RY-03` + `G4` hardware, re-run double-run on final SHA.

