# Fixes — rayanos / macubuntu

## P0 — Invert conftest default (fail-closed by default) — DONE
- [x] P0-1: `tests/conftest.py` — inverted autouse fixture: production fail-closed is now DEFAULT under test; legacy tests opt in via `@pytest.mark.legacy_in_process`. Removed `fail_closed_boundary` marker, added `legacy_in_process`.
- [x] `pytest.ini` — replaced `fail_closed_boundary` marker with `legacy_in_process` + added `structural` marker.

## P1 — Security/assurance hardening — DONE
- [x] P1-2: `.github/workflows/codacy.yml` — graceful skip when `CODACY_PROJECT_TOKEN` missing (was permanently red).
- [x] P1-3: `ci.yml` + `celina-ci.yml` — `ruff check` without `--select`, so `pyproject.toml`'s `select=["ALL"]` is source of truth.
- [x] P1-4: `pytest.ini` — added `structural` marker for source-text assertion tests.
- [x] P1-6: Removed redundant `sys.path.insert` from 5 test files.
- [x] P1-7: Added `pytest-timeout==2.3.1` + `--timeout=60` to CI and pytest.ini.
- [x] P1-5: Split `tools/__init__.py` (6,977 → 2,114 lines) into 14 domain modules:
  - `metadata.py` — `@tool` decorator, `TOOL_METADATA`, `OPT_IN_TOOLS`
  - `safety.py` — path safety, catastrophic command patterns
  - `process.py` — `run_capture`, `launch_detached`, `send_notification`, broker seams
  - `system.py` — system stats, hardware, volume, brightness
  - `clipboard.py` — clipboard, timer
  - `media.py` — MPRIS media control, playerctl fallback
  - `apps.py` — app launch, URL open, App Nap, connectivity, site URLs
  - `web.py` — DuckDuckGo search, webpage fetch, weather, news, time zone
  - `memory.py` — cache, MCP, persistent memory (facts, goals, knowledge)
  - `shell.py` — bwrap sandbox, run_shell_command, run_python_sandbox
  - `identity.py` — transcribe audio, assistant identity, workspace snapshot, IoT webhook
  - `files.py` — file search/read/write/edit/move/trash, close_application, compose_message
  - `vision.py` — submit_goal, MCP perception/actuation, computer_click/type, vision OCR
  - `router.py` — TOOL_SCHEMAS, tool ranking, execute_tool, fast intent
  - `__init__.py` — backward-compatible re-export hub

## P1 — Deferred (requires Ubuntu / Python test runner)
- [ ] P1-9: Containerized integration tests for broker daemon + systemd socket activation.

## P2 — Maintainability / docs — DONE
- [x] P2-10: Fixed docs contradictions (99→106 tools across 5 docs; suite passing not failing)
- [x] P2-8: Assertion quality guidelines in CONTRIBUTING.md
- [~] P2-9: Doc consolidation — identified duplicates, plan needed

## Commit
- [ ] Commit all fixes and push to feature branch
