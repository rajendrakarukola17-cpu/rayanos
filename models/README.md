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
