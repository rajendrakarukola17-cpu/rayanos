# Handoff: Round 2 — Agent 1 (RayanOS Hardening)

- **Baseline SHA**: `ff4e28b31ac913a3c7d35444384e60aacc3d3557`
- **Branch**: `arena/24477946-rayanos`

## Findings Status

| ID | Pri | Status | Files:Lines | Test Name | Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| RY-01 | P1 | **FIXED** | `macubuntu/features/celina/celina_pkg/llama_server.py:121-135` | `test_sleep_returns_false_when_nothing_listening`, `test_main_brain_sleep_returns_bool` | Previously `sleep()` caught `URLError`/`TimeoutError`/`OSError` and returned `True`. Now returns `False` and keeps `_sleeping = False`. 7/7 tests pass (`0.022s`). |
| NEW-01 | P1 | **NOT VERIFIED** | `llama_server.py:121-170` | — | Requires pinned `llama-server` binary to verify whether `POST /sleep` & `POST /wake` exist vs `--sleep-idle-seconds` & `/props` `is_sleeping`. |
| NEW-02 | P1 | **CONFIRMED** | `macubuntu/features/celina/celina_pkg/dispatch.py` | — | `already_asleep` path still needs guard so `ram_footprint_gb` is not added when Main Brain was never loaded. |
| NEW-03 | P1 | **CONFIRMED** | `llama_server.py:55`, `dispatch.py` | — | Both Main Brain and specialist `LlamaServer` default to port `8080`. Needs distinct port allocation. |
| RY-02 | P1 | **CONFIRMED** | `llama_server.py:88-100` | — | `load()` returns immediately after `Popen` with `DEVNULL`. Needs readiness poll (`/health`) and stderr capture. |
| RY-07 | P2 | **CONFIRMED** | `llama_server.py`, `llm/lifecycle_router.py` | — | Lifecycle state is inferred locally; should verify via `/models` and `/props`. |
| NEW-04 | P2 | **CONFIRMED** | `llama_server.py`, `main_brain.py`, `dispatch.py` | — | No `threading.Lock` around `load()`/`sleep()`/`wake()`/`chat()`. |
| NEW-05 | P2 | **NOT VERIFIED** | `llama_server.py:56` | — | Idle sleep (60s) unloads model & KV cache per upstream docs; multi-turn/race with #29689 needs live binary test. |

## NOT VERIFIED (requires real hardware / pinned `llama-server` binary)
- Live `llama-server` binary behaviour for `/sleep`, `/wake`, `/props`, and `--sleep-idle-seconds 60`.
- `ruff==0.17.6`, `bandit==1.8.0`, `pytest==9.0.3` (not installed in sandbox; run in CI).
