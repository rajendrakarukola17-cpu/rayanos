# Phase 0 Inventory

**Repository:** `rajendrakarukola17-cpu/rayanos`
**Branch:** `work/rayanos-development`
**Inventory date:** 2026-12-07
**Inventory scope:** read-only; no model downloads, hashes, registry changes, or lifecycle changes were performed.

## 0.1 Manifest inventory

The repository contains the following model-related sources:

- `models/pins.proposed.json` — proposed model provenance/pinning manifest.
- `models/README.md`, `models/PROVENANCE.md`, and `models/RY03_PINNING_RUNBOOK.md` — model policy and pinning documentation.
- `macubuntu/features/celina/models/models.yaml` — specialist execution registry data.
- `macubuntu/releases/SHA256SUMS` — release-artifact checksums; it is not a model manifest.
- `macubuntu/system/capabilities/manifest.sha256` — capability-manifest checksum; it is not a model manifest.
- `macubuntu/system/download-locks.sha256` — download-lock checksum; it is not a model manifest.

`models/pins.proposed.json` contains **32 entries**. Every entry currently has `pinned_sha256_current: null`, `sha256: null`, and `status: BLOCKED`. No hashes were invented or derived from downloads.

| # | Name | Gear/specialist slot | Path/URL | Declared size | Pinned SHA-256 | Currently downloadable? |
|---:|---|---|---|---|---|---|
| 1 | `bekko-embedding-a8m.onnx` | embedding / sensory support | `https://huggingface.co/code-kaito/Bekko-Embedding-v1-a8m/resolve/main/bekko-embedding-a8m.onnx` | not declared | None | Not verified; manifest is BLOCKED |
| 2 | `tinybert-l2-msmarco.int8.onnx` | reranker / sensory support | `https://huggingface.co/cross-encoder/ms-marco-TinyBERT-L-2-v2/resolve/main/tinybert-l2-msmarco.int8.onnx` | not declared | None | Not verified; manifest is BLOCKED |
| 3 | `arch-router-1.5b-q3_k_m.gguf` | router | `https://huggingface.co/LemonadeTile/Arch-Router-1.5B-GGUF/resolve/main/arch-router-1.5b-q3_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 4 | `gliner2-edge-multi.int8.onnx` | extraction / NER | `https://huggingface.co/urchade/gliner2_multi-v1/resolve/main/gliner2-edge-multi.int8.onnx` | not declared | None | Not verified; manifest is BLOCKED |
| 5 | `qwen3.5-0.8b-q5_k_m.gguf` | Gear 0 / small model | `https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/qwen3.5-0.8b-q5_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 6 | `botpsy-0.8b-q4_k_m.gguf` | Gear 0 / small model | `https://huggingface.co/botpsy/BotPsy-0.8B-GGUF/resolve/main/botpsy-0.8b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 7 | `smollm2-135m-q4_k_m.gguf` | Gear 0 / small model | `https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/main/SmolLM2-135M-Instruct-Q4_K_M.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 8 | `lfm2.5-1.2b-thinking-q4_k_m.gguf` | Gear 0 / reasoning | `https://huggingface.co/LiquidAI/LFM2.5-1.2B-Thinking-GGUF/resolve/main/LFM2.5-1.2B-Thinking-Q4_K_M.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 9 | `sensevoice-small-q8_0.gguf` | sensory ASR | `https://huggingface.co/lovemefan/SenseVoice-gguf/resolve/main/sensevoice-small-q8_0.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 10 | `svara-tts-v1.gguf` | sensory TTS | `https://huggingface.co/svara/svara-tts-v1-gguf/resolve/main/svara-tts-v1.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 11 | `qwen3.5-9b-q4_k_m.gguf` | Gear 0.5 / Main Brain candidate | `https://huggingface.co/Qwen/Qwen3.5-9B-GGUF/resolve/main/qwen3.5-9b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 12 | `qwen3.5-9b-q6_k.gguf` | Gear 0.5 / Main Brain candidate | `https://huggingface.co/Qwen/Qwen3.5-9B-GGUF/resolve/main/qwen3.5-9b-q6_k.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 13 | `qwen3.5-32b-q4_k_m.gguf` | Gear 0 / 32B candidate | `https://huggingface.co/Qwen/Qwen3.5-32B-GGUF/resolve/main/qwen3.5-32b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 14 | `qwen3.5-coder-7b-q4.gguf` | `coder` | `https://huggingface.co/Qwen/Qwen3.5-Coder-7B-GGUF/resolve/main/qwen3.5-coder-7b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 15 | `phi-4-mini-3.8b-q4.gguf` | `debugger` | `https://huggingface.co/microsoft/Phi-4-mini-instruct-GGUF/resolve/main/Phi-4-mini-instruct-Q4_K_M.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 16 | `qwen2.5-coder-3b-q4.gguf` | `diagram` | `https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/qwen2.5-coder-3b-instruct-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 17 | `skywork-or1-math-7b-q4.gguf` | `math` | `https://huggingface.co/Skywork/Skywork-OR1-Math-7B-GGUF/resolve/main/skywork-or1-math-7b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 18 | `llama-3.2-3b-sql-instruct-q4.gguf` | `sql` | `https://huggingface.co/brittlewis12/Llama-3.2-3B-Instruct-GGUF/resolve/main/Llama-3.2-3B-Instruct-Q4_K_M.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 19 | `tablegpt2-7b-q4.gguf` | `csv` | `https://huggingface.co/TableGPT/TableGPT2-7B-GGUF/resolve/main/tablegpt2-7b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 20 | `nuextract-1.5-q4.gguf` | `extract` | `https://huggingface.co/numind/NuExtract-1.5-GGUF/resolve/main/NuExtract-1.5-Q4_K_M.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 21 | `qwen3.5-2b-vision-q4.gguf` | `vision` | `https://huggingface.co/Qwen/Qwen3.5-VL-2B-GGUF/resolve/main/qwen3.5-vl-2b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 22 | `paddleocr-vl-0.9b-q4.gguf` | `ocr` | `https://huggingface.co/PaddlePaddle/PaddleOCR-VL-GGUF/resolve/main/paddleocr-vl-0.9b-q4_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 23 | `lfm2.5-vl-3b-q4.gguf` | `gui` | `https://huggingface.co/LiquidAI/LFM2.5-VL-3B-GGUF/resolve/main/LFM2.5-VL-3B-Q4_K_M.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 24 | `yolov11-nano.onnx` | `yolo` | `https://huggingface.co/ultralytics/yolo11/resolve/main/yolov11-nano.onnx` | not declared | None | Not verified; manifest is BLOCKED |
| 25 | `speechbrain-ecapa.onnx` | `biometric` | `https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb/resolve/main/speechbrain-ecapa.onnx` | not declared | None | Not verified; manifest is BLOCKED |
| 26 | `hy-mt3-1.8b-q5_k_m.gguf` | `translate` | `https://huggingface.co/Tencent-Hunyuan/HY-MT3-1.8B-GGUF/resolve/main/hy-mt3-1.8b-q5_k_m.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 27 | `granite-4.2-8b-q4.gguf` | `citation_rag` | `https://huggingface.co/ibm-granite/granite-4.2-8b-GGUF/resolve/main/granite-4.2-8b-q4.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 28 | `readerlm-v2-1.5b-q5.gguf` | `html_clean` | `https://huggingface.co/jinaai/ReaderLM-v2-GGUF/resolve/main/ReaderLM-v2-1.5b-q5.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 29 | `llama-guard-3-1b-q4.gguf` | `safety` | `https://huggingface.co/meta-llama/Llama-Guard-3-1B-GGUF/resolve/main/llama-guard-3-1b-q4.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 30 | `graft-1b-agentic-q6.gguf` | `agentic` | `https://huggingface.co/graft/Graft-1B-Agentic-GGUF/resolve/main/graft-1b-agentic-q6.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 31 | `granite-4.2-3b-q4.gguf` | `json` | `https://huggingface.co/ibm-granite/granite-4.2-3b-GGUF/resolve/main/granite-4.2-3b-q4.gguf` | not declared | None | Not verified; manifest is BLOCKED |
| 32 | `knowledge-moe-32b-q4.gguf` | `knowledge_moe` | `https://huggingface.co/knowledge/moe-32b-GGUF/resolve/main/knowledge-moe-32b-q4.gguf` | not declared | None | Not verified; manifest is BLOCKED |

**Manifest totals:** 32 entries; 0 entries with a pinned SHA-256; 32 entries blocked/unverified. Declared model sizes are not present in `pins.proposed.json`; sizes exist separately in `models.yaml` for registry entries.

## 0.2 Blueprint-versus-manifest inventory

No single file named `v3 blueprint` was found in the repository. The closest blueprint sources are `models/README.md`, `models/PROVENANCE.md`, `macubuntu/features/celina/models/models.yaml`, the 29 files under `models/specialists/`, and `celina_pkg/specialist_registry.py`. Therefore, a definitive comparison against an external v3 blueprint cannot be claimed from repository evidence alone.

The repository-local comparison is:

- **Present and unpinned:** all 20 model-backed execution specialists whose filenames appear in both `pins.proposed.json` and `specialist_registry.py`: `coder`, `debugger`, `diagram`, `math`, `sql`, `csv`, `extract`, `vision`, `ocr`, `gui`, `yolo`, `biometric`, `translate`, `citation_rag`, `html_clean`, `safety`, `agentic`, `json`, `knowledge_moe`, plus their corresponding model entries. The sensory `sensevoice-small-q8_0.gguf` and `svara-tts-v1.gguf` entries are also present and unpinned.
- **Present but not model-backed:** 9 registry names (`memory_daemon`, `world_model`, `causal_debate`, `tom`, `evolution`, `planner`, `symbolic_verifier`, `embodied`, `meta_orchestrator`, `narrative`) are represented as runtime/cognition stubs with empty model paths or zero size; this is a registry/documentation mismatch because the module comment says there are 9 reserved cognition stubs while the imported fallback registry reports them as `execution`.
- **Absent:** no repository-local v3 blueprint file was found, so absence against the requested 20-specialist external roster cannot be proven. The inventory must not invent missing model names or hashes.
- **Name/size mismatches:** size comparison cannot be completed because the manifest has no declared sizes. The registry uses estimated sizes, not manifest declarations.

## 0.3 Lifecycle code inventory

### `LlamaServer.load()`

`macubuntu/features/celina/celina_pkg/llama_server.py:260-359` currently:

1. Calls `unload()` and requires confirmed cleanup.
2. Sets `STATE_STARTING`, starts `llama-server` with captured stderr, and drains stderr in a thread.
3. Polls process liveness and `ready_for(model_path)` until a configurable deadline. `ready_for()` checks `/health`, then `/props` or `/v1/models` for model identity when available.
4. On early process exit or timeout, records diagnostics, terminates/reaps the process, sets `STATE_FAILED`, and raises a typed `RuntimeError` or `TimeoutError`.
5. On confirmed readiness, sets `STATE_READY` and registers cleanup with `atexit`.

This is a bounded readiness loop with process and HTTP checks; the polling interval is adaptive from 0.05s to 0.5s rather than the blueprint's exact fixed 0.5s.

### `LlamaServer.sleep()`

`llama_server.py:535+` sends `POST /sleep` and treats only HTTP 200/204 as confirmed release. HTTP errors and transport failures leave the server in the ready/non-sleeping state and return `False`. The current API returns `bool`, not the blueprint's proposed structured `SleepResult`.

### `LlamaServer.unload()`

`llama_server.py:386-409` terminates the child, waits up to five seconds, kills and reaps after timeout, joins the stderr-drain thread, clears process state, sets `STATE_STOPPED`, unregisters `atexit`, and returns `True`.

### `MainBrain.sleep()` and `MainBrain.unload()`

`macubuntu/features/celina/celina_pkg/main_brain.py:233-270` propagates the transport's sleep result, only clears `_loaded` and sets `_slept_by_us` when release is confirmed, and otherwise keeps the model marked resident. `main_brain.py:327-335` clears local flags only after confirmed unload.

### Dispatcher RAM-reclaim decision

`macubuntu/features/celina/celina_pkg/dispatch.py` documents the order `sleep(main) -> load(specialist) -> run -> unload(specialist) -> wake(main)`. The `DispatchResult` records `slept_main_brain`; the dispatcher checks the boolean returned by `MainBrain.sleep()` before treating the Main Brain as reclaimed. A failed sleep becomes a dispatch failure/fallback rather than a specialist load. The focused lifecycle tests in the current branch cover this behavior.

### `add_message()` call sites

`memory.py:616` defines `add_message()`. Current repository search found four router call sites, all passing `conversation_id=self.conversation_id`:

- `router.py:2802` — user message, conversation ID passed.
- `router.py:2803` — assistant message, conversation ID passed.
- `router.py:2822` — user message, conversation ID passed.
- `router.py:2823` — assistant message, conversation ID passed.

No call site without a conversation ID was found by the repository search used for this inventory.

## 0.4 Summary and contradictions

- **Specialist registry entries:** 29 total.
- **Model-backed execution entries:** 20.
- **Reserved/runtime entries:** 9 names are intended by the module documentation to be cognition stubs, but the fallback import output labels them `execution` and some have empty model paths.
- **Manifest entries:** 32.
- **Manifest entries with pinned SHA-256:** 0.
- **Manifest entries currently downloadable:** not verified; all are explicitly `BLOCKED` and no model files were downloaded during Phase 0.
- **Blueprint contradictions found:**
  1. The requested v3 blueprint is not present as a repository file, preventing a complete authoritative roster diff.
  2. The registry module documentation describes 9 reserved cognition stubs, while the fallback registry output marks those entries as `execution`; this can cause dispatch/registry semantics to diverge depending on YAML availability.
  3. The blueprint asks for declared model sizes and size mismatch classification, but `pins.proposed.json` contains no declared sizes; registry estimates cannot substitute for manifest declarations.
  4. The blueprint proposes a structured `SleepResult`, while the current lifecycle interface remains a boolean. Current behavior is fail-closed, but API shape is not yet aligned.

## Evidence and next work

Evidence commands used for this inventory included `find`, `grep`, the JSON manifest count script, registry import output, and direct source inspection of `llama_server.py`, `main_brain.py`, `dispatch.py`, and `memory.py`. No model hash was fabricated, no external download was treated as evidence, and no real-hardware/G4 claim is made.

Next work units should remain separately committed and tested: PR #115 residual robustness (model-root variants, Git LFS pointer variants, ONNX dispatch, and prompt-injection adversarial coverage), then the remaining cache/telemetry/approval/release/G4 audit items. Real hardware, clean VM, external model provenance, and upstream workflow evidence remain execution-dependent and cannot be verified in this sandbox.
