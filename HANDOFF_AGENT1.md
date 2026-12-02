# Handoff: Agent 1 — Foundation

## 1. `llama-server` Binary Path
- Default install prefix: `/usr/local/bin/llama-server` (via `macubuntu/ops/bin/install_llama_cpp.sh`, built with `-DGGML_AVX2=ON` and `-DLLAMA_BUILD_SERVER=ON`).
- `LlamaServer` in `macubuntu/features/celina/celina_pkg/llama_server.py` resolves `shutil.which("llama-server") or "/usr/local/bin/llama-server"`.

## 2. `models/` Directory Structure
- Located at repo root: `models/README.md`
- Expected GGUF filenames:
  - `qwen3-1.7b-q4_k_m.gguf` (8 GB RAM tier / Fast)
  - `qwen3-4b-q4_k_m.gguf` (16 GB RAM tier / Tactical)
  - `qwen3-8b-q4_k_m.gguf` (32 GB RAM tier / Deep)
  - `nomic-embed-text-v1.5.q8_0.gguf` (Local embeddings)

## 3. `resolved_at` Enum Values (`telemetry.log_request`)
- `"L0"` — Deterministic L0 cache (regex pattern, SQLite `l0_exact`, SymPy/math, JSON-schema helper)
- `"L1"` — Local fast model (`llama-server` Gear 1)
- `"L2"` — Cloud / frontier escalation
- `"L3"` — Local tactical/deep model (`llama-server` Gear 2/3)
- `weekly_rollup()` computes `local_resolution_rate` as the fraction where `resolved_at in {"L0", "L1", "L3"}`.

## 4. Exact Flag Set Used for Sleep Mode
```text
llama-server -m <model> -c <ctx> --port 8080 --sleep-idle-seconds 60 --models-memory-margin 256
```
