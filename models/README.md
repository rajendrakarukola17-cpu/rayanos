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
