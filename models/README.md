# Celina Local Models (`models/`)

Place GGUF model files in this directory for `llama-server` (`LlamaServer`).

## Expected GGUF Filenames

- `qwen3-1.7b-q4_k_m.gguf` — Fast / Gear 1 local model (8 GB RAM tier)
- `qwen3-4b-q4_k_m.gguf` — Tactical / Gear 2 local model (16 GB RAM tier)
- `qwen3-8b-q4_k_m.gguf` — Deep / Gear 3 local model (32 GB RAM tier)
- `nomic-embed-text-v1.5.q8_0.gguf` — Local embeddings model

## Gear 0 Decision-Layer Models (Agent 2)

Tiny CPU models (~1.25 GB total), warm at all times; fetched by
`macubuntu/features/celina/celina_pkg/download_models.py` and verified
(SHA-256 + size) into this directory:

- `bekko-embedding-a8m.onnx` — Bekko-Embedding-v1-a8m (ONNX INT8, ~124 MiB), multilingual 384-dim embedder
- `tinybert-l2-msmarco.int8.onnx` — ms-marco-TinyBERT-L-2-v2 (INT8 ONNX, ~4.3 MB), reranker
- `arch-router-1.5b-q3_k_m.gguf` — Arch-Router-1.5B (GGUF Q3_K_M, ~824 MB), intent/task-shape router (via llama-server)
- `gliner2-edge-multi.int8.onnx` — GLiNER2 Edge (ONNX INT8, ~280 MiB), zero-shot NER / PII / relations

## Gear 0.5 Execution-Layer + Voice Sensory Models (Agent 3)

Always-hot short-task workers plus the two sensory channels that must never
go offline (hearing and speaking). Fetched by the same
`download_models.py` and verified (size + SHA-256) into this directory.

**None of these files are committed.** They are LFS-tracked by
`.gitattributes` and pulled on a networked host with
`./populate_models.sh` — see `HANDOFF_AGENT3.md`.

### Gear 0.5 short-task workers

- `qwen3.5-0.8b-q5_k_m.gguf` — Qwen3.5-0.8B Q5_K_M (~650 MB), general short
  generation and JSON mode
- `botpsy-0.8b-q4_k_m.gguf` — BotPsy-0.8B Q4_K_M (~530 MB), agentic tool
  calling (BFCL 44.0)
- `smollm2-135m-q4_k_m.gguf` — SmolLM2-135M Q4_K_M (~101 MB), cleanup and
  normalization
- `lfm2.5-1.2b-thinking-q4_k_m.gguf` — LFM2.5-1.2B-Thinking Q4_K_M (~1 GB),
  short reasoning retry (loaded on demand, `keep_alive=0`)

### Voice senses

- `sensevoice-small-q8_0.gguf` — SenseVoiceSmall Q8_0 (~254 MB), ASR +
  emotion + audio-event tags
- `svara-tts-v1.gguf` — Svara-TTS v1 (~500 MB), Telugu / Hindi /
  Indian-English with emotion tags

Absent these files the voice pipeline runs on deterministic mocks
(`MockASRBackend`, `MockTTSBackend`) so nothing raises and the interface
stays exercisable in CI. Selection is driven by **file presence**, not by
code — dropping the files into this directory activates the real backends
with no code change.

## Main Brain Models (Agent 4)

The escalation target for requests Gear 0.5 cannot serve. Loaded by
`celina_pkg/main_brain.py`; the tier is chosen by `llama_server.detect_ram_tier()`,
not by a flag.

- `qwen3.5-9b-q4_k_m.gguf` — 9B Q4_K_M (~5.1 GB), **8 GB tier**, `keep_alive=0`
- `qwen3.5-9b-q6_k.gguf` — 9B Q6_K (~7.4 GB), **16 GB tier**, `keep_alive=600`
- `qwen3.5-32b-q4_k_m.gguf` — 32B Q4_K_M (~18.1 GB), **32 GB tier**, `keep_alive=-1`

`keep_alive=0` on the 8 GB tier is not a tuning preference: the Main Brain must
release its memory immediately so a specialist can be loaded beside it.

## Specialist Models (Agent 4)

Twenty execution specialists plus nine cognition stubs. One file per entry in
`models/specialists/<name>.md`, describing the expected filename, quantisation,
minimum RAM, conflicts and task shapes.

The registry (`celina_pkg/specialist_registry.py`) is **inert**: it holds no
model files, loads nothing, and imports no inference backend. Dispatch checks
file presence at request time, so dropping the GGUFs in activates them with
**zero code change**.

The nine cognition stubs (`world_model`, `causal_debate`, `tom`, `evolution`,
`planner`, `symbolic_verifier`, `embodied`, `meta_orchestrator`, `narrative`)
carry `status="reserved_for_agent_5"` and are never selected by dispatch.

### Filenames

- `qwen3.5-coder-7b-q4.gguf` — coder
- `phi-4-mini-3.8b-q4.gguf` — debugger
- `qwen2.5-coder-3b-q4.gguf` — diagram
- `skywork-or1-math-7b-q4.gguf` — math
- `llama-3.2-3b-sql-instruct-q4.gguf` — sql
- `tablegpt2-7b-q4.gguf` — csv
- `nuextract-1.5-q4.gguf` — extract
- `qwen3.5-2b-vision-q4.gguf` — vision
- `paddleocr-vl-0.9b-q4.gguf` — ocr
- `lfm2.5-vl-3b-q4.gguf` — gui
- `yolov11-nano.onnx` — yolo
- `speechbrain-ecapa.onnx` — biometric
- `hy-mt3-1.8b-q5_k_m.gguf` — translate
- `granite-4.2-8b-q4.gguf` — citation_rag
- `readerlm-v2-1.5b-q5.gguf` — html_clean
- `llama-guard-3-1b-q4.gguf` — safety
- `graft-1b-agentic-q6.gguf` — agentic
- `granite-4.2-3b-q4.gguf` — json
- `knowledge-moe-32b-q4.gguf` — knowledge_moe

`memory_daemon` has no model of its own: it runs on the Main Brain slot.

**None of these files are committed.** GGUF/ONNX/Safetensors are LFS-tracked
by `.gitattributes` but must never be merged into git history; fetch them on a
networked host with `./populate_models.sh`.
