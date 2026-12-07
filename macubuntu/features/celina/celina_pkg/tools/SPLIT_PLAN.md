# Monolith Split Plan — `tools/__init__.py` (6,977 LOC → domain modules)

## Strategy

Split `tools/__init__.py` into domain-specific modules, keeping `__init__.py`
as a backward-compatible re-export hub. All existing imports from
`celina_pkg.tools` continue to work unchanged.

## Target Modules

| Module | Approx. Lines | Contents |
|--------|--------------|----------|
| `tools/__init__.py` | ~200 | Re-exports from submodules + public API surface |
| `tools/metadata.py` | ~80 | `tool()` decorator, `TOOL_METADATA`, `OPT_IN_TOOLS`, type aliases |
| `tools/safety.py` | ~200 | Path safety: `_SENSITIVE_*`, `_is_sensitive_path`, `_is_within_home`, `_is_cross_device`, `_rg_sensitive_globs`, `_filter_rg_output`, `is_catastrophic_command` |
| `tools/process.py` | ~120 | `run_capture`, `_run_capture_env`, `_clipboard_child_env`, `launch_detached`, `send_notification`, broker executor seams |
| /tools/system.py | ~150 | `get_system_stats`, `_is_public_http_url`, `get_hardware_capabilities`, `route_app_audio`, `set_volume`, `set_brightness` |
| `tools/media.py` | ~120 | `_MPRIS_METHOD_MAP`, `_mpris_dbus_control`, `_kick_browser_media_play_async`, `control_media`, `get_media_title` |
| `tools/apps.py` | ~250 | `AppNapController`, `toggle_app_nap`, `control_connectivity`, media URL resolution, `open_url_safe`, `open_application`, `list_running_apps` |
| `tools/files.py` | ~500 | File search/read/write/edit/move/trash, `_validate_target_for_write`, `_open_tmp_nosymlink`, `_workspace_write_target`, `close_application` |
| `tools/web.py` | ~180 | `_DDGParser`, `_PlainTextParser`, search helpers, `web_search`, `fetch_webpage`, `fetch_url_text`, `get_weather`, `get_news_headlines`, `get_current_time_zone` |
| `tools/memory.py` | ~180 | Cache ops, MCP list/call, `remember_fact`, `link_knowledge`, `manage_goal`, `search_memory` |
| `tools/shell.py` | ~250 | `is_catastrophic_command`, `_build_bwrap_command`, `_can_use_bwrap`, `run_shell_command`, `run_python_sandbox` |
| `tools/identity.py` | ~120 | `transcribe_system_audio_tool`, `set_assistant_identity`, `save_workspace_snapshot`, `trigger_iot_webhook` |
| `tools/vision.py` | ~300 | `submit_goal`, `_execute_mcp_perception_actuation`, `computer_click`, `computer_type`, `_mirage_vision_triage`, `vision_ocr`, `vision_analyze`, `ghostdesk_click` |
| `tools/router.py` | ~900 | `TOOL_SCHEMAS`, tool ranking (`_trigger_matches`, `_lexical_rank_tools`, `_SemanticToolIndex`, `_semantic_rank_tools`, `_coerce_and_filter_tool_args`, `get_contextual_tool_schemas`, `build_tiered_tool_presentation`), `ToolCircuitBreaker`, `TOOL_CIRCUIT_BREAKER`, `TOOL_BULKHEAD`, `_domain_for_tool`, `execute_tool`, fast intent (`_trusted_fast_intent_dispatch_available`, `handle_fast_intent`), install intent (`_search_flathub_app`, `_check_apt_package`, `handle_fast_install_intent`) |
| `tools/clipboard.py` | ~60 | `get_clipboard`, `get_highlighted_text`, `set_clipboard`, `set_timer` |

## Dependencies Between Modules

```
metadata.py    → celina_pkg (approval, config, etc.)
safety.py      → celina_pkg.config
process.py     → celina_pkg.config, shutil, subprocess
system.py      → celina_pkg.config, celina_pkg.os_events, celina_hardware, command_runner
media.py       → celina_pkg (gi/Gio for D-Bus)
apps.py        → celina_pkg.config, celina_hardware, command_runner
files.py       → celina_pkg.config, celina_pkg.approval, command_runner
web.py         → celina_pkg.net_policy, defusedxml, HTMLParser
memory.py      → celina_pkg.config, celina_pkg.mcp_client
shell.py       → celina_pkg.config, shutil, subprocess, tempfile
identity.py    → celina_pkg.config, celina_pkg.net_policy
vision.py      → celina_pkg.config, celina_pkg.approval, celina_pkg.memory
router.py      → celina_pkg.* (many), celina_pkg.approval_broker, celina_pkg.guardrails
clipboard.py   → celina_pkg.config, shutil, subprocess
```

## Implementation Order (safest first)

1. `tools/metadata.py` — pure decorator/metadata, no dependencies on other tools modules
2. `tools/clipboard.py` — small, self-contained
3. `tools/safety.py` — only depends on `config`
4. `tools/process.py` — depends on `config`, `shutil`, `subprocess`
5. `tools/system.py` — depends on `config`, `os_events`, `celina_hardware`, `command_runner`
6. `tools/media.py` — depends on `gi` (PyGObject), conditional import
7. `tools/apps.py` — depends on `config`, `celina_hardware`, `command_runner`
8. `tools/files.py` — depends on `config`, `approval`, `command_runner`
9. `tools/web.py` — depends on `net_policy`, `defusedxml`, `HTMLParser`
10. `tools/memory.py` — depends on `config`, `mcp_client`
11. `tools/shell.py` — depends on `config`, `shutil`, `subprocess`, `tempfile`
12. `tools/identity.py` — depends on `config`, `net_policy`
13. `tools/vision.py` — depends on `config`, `approval`, `memory`
14. `tools/router.py` — largest, depends on everything

## Backward Compatibility

`__init__.py` will import from all submodules and re-export every public name
that existed before. The module-level `TOOL_METADATA`, `OPT_IN_TOOLS`,
`TOOL_SCHEMAS`, `TOOL_CIRCUIT_BREAKER`, `TOOL_BULKHEAD`, and `log` objects
remain accessible as `celina_pkg.tools.<name>`.

## Verification

After each module is created, verify:
- `python3 -c "from celina_pkg.tools import execute_tool, run_capture, ...` works
- All existing imports of `from celina_pkg.tools import X` still resolve
- No circular imports introduced
