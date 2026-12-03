# Agent 6 Handoff — Seal the Three Pipeline Seams

After this work: Q3 = YES, meaning the pipeline from wake-word → ASR → emotion capture → router → gear0.5 / escalation → response with emotion → TTS with emotion → telemetry is wired end-to-end. This has been verified with mocks only in the sandbox; the real-model path requires `./populate_models.sh` on a networked host and `CELINA_VOICE_REAL=1` / `CELINA_MAIN_BRAIN=1` opt-in test runs to confirm.

## What was broken (recap from audit)

1. **Seam 1 (L0 deterministic fast path unwired):** `CelinaRouter.ask()` never called `l0_cache.check(clean)`. Only `l0_cache.lookup()` (the separate LLM completion cache) existed in `_call_local_llm()`.
2. **Seam 2 (Emotion bridge severed at both ends):** `voice.listen_and_transcribe()` only called `transcribe_in_subprocess()` (faster-whisper) and never invoked `transcribe_with_emotion()` or populated `_LAST_USER_EMOTION`. On the router side, `CelinaRouter.ask()` never read `voice.last_user_emotion()` into `self.route_result["user_emotion"]`, and none of the 3 `voice.speak_text()` call sites in `router.py` passed `emotion_tag=`.
3. **Seam 3 (Telemetry split-brain):** The 3 `telemetry.log_request()` calls in `router.py` (L0 completion cache hit, llama.cpp ok, llama.cpp error) wrote only to `request_telemetry.py` (JSONL), which does not record `resolved_at`. Meanwhile `telemetry.weekly_rollup()` reads SQLite `request_log`, which only saw L1 hits and returned `{'local_resolution_rate': 0.0, 'local_quality': 0.0}` on mixed traffic.

## What was fixed

- **Fix 1 (L0 deterministic path wired):** Imported `l0_cache` in `celina_pkg/router.py` and wired `l0_cache.check(clean)` directly into `CelinaRouter.ask()` immediately after input cleanup and before Tier 0 / L1 semantic cache lookup. On a hit, `ask()` returns `_l0_hit.content` with `_l0_hit.source` (`L0:pattern`, `L0:exact`, `L0:math`, `L0:json_schema`) via `_finalize_reply()`. Because `l0_cache.check()` already writes the `resolved_at="L0"` row to SQLite `telemetry.log_request`, `router.py` does not double-log it. The separate `get_l0_cache().lookup()` completion cache was preserved untouched.
- **Fix 2 (Emotion bridge reconnected at both ends):** Updated `voice.listen_and_transcribe()` in `celina_pkg/voice.py` to read the recorded WAV bytes and call `transcribe_with_emotion(audio_bytes)` first, setting `_LAST_USER_EMOTION = result.get("emotion") or "<|NEUTRAL|>"`. When SenseVoice is unavailable, it logs at `INFO`, explicitly sets `_LAST_USER_EMOTION = "<|NEUTRAL|>"`, and falls back to `transcribe_in_subprocess()`. In `celina_pkg/router.py`, `CelinaRouter.ask()` (and `main()` after `--voice` transcription) now reads `voice.last_user_emotion()` into `self.route_result["user_emotion"]`, preserving it across `_agent2_gear0_decide()`. Added `_resolve_speak_emotion(cr)` (which prefers `cr._last_gear05_response.emotion` over `voice.infer_emotion_tag(user_emotion)`) and passed `emotion_tag=_resolve_speak_emotion(cr)` to all 3 `voice.speak_text()` call sites.
- **Fix 3 (Unified telemetry logging):** Added `_log_resolved(...)` in `celina_pkg/router.py` to dual-write to both SQLite `telemetry.log_request` (canonical for `weekly_rollup`) and JSONL `get_request_telemetry().log_request` (when `request_id` is present for live dashboard streaming). Replaced the 3 JSONL-only call sites (`L0`, `L3`, `L4`) with `_log_resolved(...)` and also wired `_log_resolved` on Tier 0.5 local resolutions (`resolved_at="L3"`) and Main Brain escalation (`resolved_at="L4"`).

## Integration gate results

```text
=== Gate 1: L0 wired ===
3612:        _l0_hit = l0_cache.check(clean)

=== Gate 2a: ASR emotion captured ===
37:_LAST_USER_EMOTION: str | None = None
843:    tag = emotion_tag if emotion_tag is not None else infer_emotion_tag(_LAST_USER_EMOTION)
1511:    global _LAST_USER_EMOTION
1515:            result = transcribe_with_emotion(audio_bytes)
1516:            _LAST_USER_EMOTION = result.get("emotion") or "<|NEUTRAL|>"
1520:            _LAST_USER_EMOTION = "<|NEUTRAL|>"
1530:def transcribe_with_emotion(audio_bytes: bytes) -> dict[str, Any]:
1539:    global _LAST_USER_EMOTION
1550:    _LAST_USER_EMOTION = emotion or None
1558:    return _LAST_USER_EMOTION
1563:    global _LAST_USER_EMOTION
1564:    _LAST_USER_EMOTION = None

=== Gate 2b: router passes emotion to TTS ===
4264:                emotion_tag=_resolve_speak_emotion(cr),
4285:                emotion_tag=_resolve_speak_emotion(cr),
4324:                    emotion_tag=_resolve_speak_emotion(cr),

=== Gate 2c: router reads ASR emotion ===
3605:        _user_emotion = voice.last_user_emotion()
4244:        _user_emotion = voice.last_user_emotion()

=== Gate 3: telemetry unified ===
{'local_resolution_rate': 0.6, 'local_quality': 1.0}
PASS: weekly_rollup measures mixed traffic

=== Gate 4: end-to-end integration test ===
tests/test_router_integration_e2e.py .                                   [100%]
1 passed in 0.44s
```

## Q3 verdict (before → after)

| Question | Before | After |
|---|---|---|
| Q3: Does the pipeline from wake-word through TTS actually chain calls end-to-end? | **NO** | **YES** (mock-verified) |

Phase 3 wiring trace:
- 3.1 (L0 → L1 → Tier 0.5 / Escalation): **PASS**
- 3.10 (ASR emotion → router → TTS emotion_tag → telemetry): **PASS**
- 3.7 (model path note): unchanged, non-blocking

## Corrections to the brief

1. **`l0_cache.Response` fields:** `l0_cache.check()` returns `Response(content=..., source="L0:...", latency_ms=...)`, not `.text` / `.resolved_at`. It also already logs `resolved_at="L0"` to SQLite `telemetry.log_request()`, so `router.py` does not log a duplicate row.
2. **`transcribe_with_emotion` signature:** Accepts `audio_bytes: bytes` (not `wav_path: str`), so `listen_and_transcribe()` reads `Path(wav_path).read_bytes()` before calling it.
3. **`speak_text` signature:** Already accepted `emotion_tag: str | None = None` in `voice.py`.
4. **Tests directory path:** Tests live under `macubuntu/tests/`, not `macubuntu/features/celina/tests/`.
5. **Mixed-traffic arithmetic:** 6 L3 + 4 L4 + 2 L0 = 8 local out of 12 total (`8/12 ≈ 0.6667`, not `0.8`). `test_weekly_rollup_reflects_mixed_traffic` asserts `pytest.approx(8 / 12)`.

## Tests added

15 new tests across 4 files (all passing in `0.81s`):
- `macubuntu/tests/test_router_l0_wiring.py` (5 tests): math, exact cache, regex, miss fallthrough to L1, SQLite telemetry row.
- `macubuntu/tests/test_router_voice_emotion_bridge.py` (4 tests): SenseVoice emotion capture, `<|NEUTRAL|>` fallback, router → TTS `emotion_tag`, preference for `response.emotion`.
- `macubuntu/tests/test_router_telemetry_unified.py` (5 tests): L0, L1, Tier 0.5 (`L3`), escalation (`L4`) SQLite rows, and `weekly_rollup()` mixed-traffic calculation.
- `macubuntu/tests/test_router_integration_e2e.py` (1 test): full end-to-end mock-verified voice ASR → emotion capture → router → TTS → telemetry → `weekly_rollup()`.

## Mutation testing log

All 3 required mutations were injected, verified to fail their targeted test, and restored byte-identically:
1. **M1 (`_l0_hit = l0_cache.check(clean)` → `_l0_hit = None`):** `test_l0_fires_on_math` failed (`exit=1`). Restored byte-identically.
2. **M2 (skip `_LAST_USER_EMOTION = ...` in `listen_and_transcribe`):** `test_listen_populates_last_emotion_from_sensevoice` failed (`exit=1`). Restored byte-identically.
3. **M3 (omit `emotion_tag=` at `speak_text`):** `test_router_passes_emotion_to_speak` failed (`exit=1`). Restored byte-identically.

## ⚠️ What is still unverified

- Real-model execution with SenseVoiceSmall, Piper/Kokoro TTS, and local GGUF/ONNX weights could not be run in this sandbox (no network access to `huggingface.co`, no `.onnx`/`.gguf` weights on disk).
- Subprocess-based tests in the pre-existing suite that spawn a clean-`HOME` `python3` without `--user` site-packages (e.g. `test_hardware_release_gate_dry_run_and_v45_roadmap`) require system-installed dependencies from `requirements.txt`.

## Activation for networked host

```bash
cd macubuntu/features/celina
./populate_models.sh
cd /home/user/rayanos/macubuntu
CELINA_VOICE_REAL=1 CELINA_MAIN_BRAIN=1 pytest tests/test_router_integration_e2e.py -v
```

## Follow-up — escalation_reason

- **Schema migration approach:** `_ensure_request_log_table()` in `celina_pkg/telemetry.py` includes `escalation_reason TEXT DEFAULT NULL` in the `CREATE TABLE IF NOT EXISTS request_log` DDL and guards existing databases with a `PRAGMA table_info(request_log)` check that runs `ALTER TABLE request_log ADD COLUMN escalation_reason TEXT DEFAULT NULL` only when the column is absent (idempotent; historical rows are not backfilled and remain `NULL`).
- **Router & telemetry wiring:** Extended `telemetry.log_request()` and `router._log_resolved()` with optional `escalation_reason: str | None = None`. Only the L4 escalation call site in `router.py` populates `escalation_reason` (from `_last_briefing["escalation_reason"]` or `route_result["escalation_reason"]`, defaulting to `"unknown"`); L0/L1/L3 call sites were left untouched.
- **5 new tests (`macubuntu/tests/test_telemetry_escalation_reason.py`):**
  - `test_escalation_reason_persisted`
  - `test_l3_rows_have_null_reason`
  - `test_escalation_reason_optional`
  - `test_schema_migration_idempotent`
  - `test_get_trend_histogram_populated`
- **Mutation test:** Removing `escalation_reason=str(_esc_reason)` from the L4 call site caused `test_escalation_reason_persisted` to fail (`exit=1`); restored byte-identically.
- **Note for Agent 7:** `get_trend()['escalation_reasons']` will now populate for L4 rows on new traffic. Historical rows are `NULL`.
