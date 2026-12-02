# Handoff: Agent 2 — Gear 0 Decision Layer

Branch: `arena/2b0c50e0-rayanos` (Agent 1 foundation cherry-picked from
`arena/5e09a2b9-rayanos`: commits `1680ce0`, `63ff305` — see
HANDOFF_AGENT1.md; no `# === AGENT 1: FOUNDATION ===` section was modified).

## route_result dict schema

Produced by `gear0.route(user_input, candidates)` in
`celina_pkg/gear0.py`, stored by the router as `self.route_result`
(append-only `# === AGENT 2: GEAR 0 ===` section in `router.py`; the router
stores it for Agents 3–4 and does NOT dispatch on it).

| key          | type  | meaning                                            |
|--------------|-------|----------------------------------------------------|
| `intent`     | str   | one of the supplied `candidates` (e.g. `"coder"`)  |
| `task_shape` | str   | `coding` \| `math` \| `writing` \| `research` \| `data` \| `chat` \| `general` |
| `confidence` | float | 0.0–1.0                                            |

Example (live output on this branch):
```json
{"intent": "coder", "task_shape": "coding", "confidence": 0.95}
```
for `route("debug my python error", ["coder", "math", "chat"])`.

## l1_cache table schema and DB path

- DB path (must match L0): `$XDG_DATA_HOME/celina/cache/l0_exact.db`
  (`l0_cache._default_l0_db()`; fallback `~/.local/share/celina/cache/l0_exact.db`).
  `gear0.cache_lookup/cache_store` open the exact same file as Agent 1's
  `l0_exact` table — verified by `tests/test_l1_cache.py`.
- Table:
  ```sql
  CREATE TABLE IF NOT EXISTS l1_cache (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      input_hash TEXT NOT NULL,       -- sha256 of normalized input
      embedding BLOB NOT NULL,        -- float32[384] (or JSON when numpy absent)
      response_json TEXT NOT NULL,    -- {"content": "..."}
      created_at REAL NOT NULL
  );
  ```
- Lookup: cosine against the 500 most recent rows; hit when `>= threshold`
  (default 0.92) returns `l0_cache.Response(content=..., source="L1:semantic")`.

## weekly_rollup() after one simulated test run

Simulated run (temp `request_log.db`, 7 rows: 2×L0, 2×L1, 2×L3, 1×L2;
one L3 marked not accepted), via `telemetry.weekly_rollup()`:

```python
{'local_resolution_rate': 0.8571428571428571, 'local_quality': 0.8333333333333334}
```

Gear 0 event telemetry (additive `telemetry.log_event`, `log_request`
signature unchanged) writes `L1_hit` / `L1_miss` / `router_confidence`
rows to a `gear0_events` table in the same `request_log.db`.

## Model backends exercised here — honest status

`gear0.backend_status()` in the build sandbox:
```python
{'embed': 'fallback', 'rerank': 'fallback', 'extract': 'fallback', 'route': 'fallback'}
```
The ONNX/GGUF model files are not present (Hugging Face is unreachable
from the build sandbox), so all tests exercised the deterministic local
fallbacks (hashed stemmed-token embeddings, lexical rerank, rule router,
regex NER). ONNX sessions are load-once/cached and preferred automatically
when the files exist in `models/`. These fallbacks keep Gear 0
always-available; they are not a substitute for the tiny models' quality.

## Substituted model URLs

None substituted yet — `download_models.py` was not run to completion
(HF unreachable from the sandbox, and the Arch-Router GGUF is ~824 MB).
Manifest entries in `download_models.MANIFEST` point at the nearest known
upstream HF repos/files and must be verified (URL liveness + SHA-256 pin)
on a networked host before being trusted; the downloader fails closed on
download error or pinned-hash mismatch and records computed hashes in
`models/SHA256SUMS.gear0`.

## Embeddings compatibility (Step 3)

`embeddings.embed_texts` now routes the former Ollama path through
`gear0.embed()` (Bekko 384-dim). Existing SQLite float16 BLOB storage is
compatible without a `memory.py` migration: `l2_normalize`/`pack_vector`
truncate-or-pad to the configured `EMBED_DIM`, so stored rows keep their
existing dimension and no schema change was needed (memory.py untouched).

## Acceptance gate (this branch)

- New: `tests/test_gear0_embed.py`, `test_gear0_route.py`,
  `test_gear0_rerank.py`, `test_l1_cache.py`, `test_gear0_extract.py`,
  `test_ram_tier.py` — 23 passed.
- Agent 1: `test_l0_cache`, `test_telemetry`, `test_llama_server`,
  `test_llama_l0_telemetry` — 20 passed (plus `test_embeddings_http_retry`).
- Full `macubuntu/tests/` run: failure set identical to the pre-change
  baseline (47 environment failures in the minimal sandbox venv:
  missing yaml/PyGObject, Python 3.11 host gates, installer dry-runs, and
  the known `evidence.py` protected-hash repin item). Zero regressions.
