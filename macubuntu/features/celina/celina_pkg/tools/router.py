"""Tool schemas, ranking, and dispatch (extracted from tools/__init__.py).

Provides TOOL_SCHEMAS, tool ranking (_trigger_matches, _lexical_rank_tools,
_SemanticToolIndex, _semantic_rank_tools, _coerce_and_filter_tool_args,
get_contextual_tool_schemas, build_tiered_tool_presentation),
ToolCircuitBreaker, execute_tool, fast intent dispatch, and install intent.
All names are re-exported from ``celina_pkg.tools.__init__`` for backward
compatibility.
"""

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any

from collections.abc import Callable

from celina_pkg import (
    app_intents,
    approval,
    automation,
    calendar_bridge,
    capabilities,
    code_sandbox,
    command_runner,
    computer_use,
    config,
    continuity,
    documents,
    embeddings,
    evidence,
    gear0_5_1_mirage,
    guardrails,
    memory,
    net_policy,
    os_events,
    ponytail_skill,
    privacy,
    skills,
    skilspector_tool,
    spotlight_index,
    writing_tools,
)
from celina_pkg.tools.metadata import ApprovalCallback, StatusCallback, TaskGlowCallback
from celina_pkg.privacy import PrivacyConsentCallback
from celina_pkg.tools.apps import (
    _FRUSTRATION_RE,
    _SAFE_APT_PKG_RE,
    _SAFE_FLATPAK_ID_RE,
    _clean_media_query,
    _get_preferred_music_platform,
    _open_media_play,
    control_connectivity,
    list_running_apps,
    open_application,
    open_url_safe,
    toggle_app_nap,
)
from celina_pkg.tools.clipboard import (
    get_clipboard,
    get_highlighted_text,
    set_clipboard,
    set_timer,
)
import datetime
import inspect
import os
import shutil
import time
from urllib.parse import quote

from celina_pkg.tools.apps import (
    CURATED_INSTALLABLE_APPS,
    LOGIN_URLS,
    MEDIA_PLATFORMS,
    SITE_SEARCH_URLS,
    WEB_APPS,
    _PLAY_RESUME_ONLY_WORDS,
)
from celina_pkg.tools.files import (
    close_application,
    compose_message,
    edit_file,
    grep_code,
    libreoffice_edit,
    list_files,
    move_file,
    read_file,
    read_function_signatures,
    read_lines,
    search_files,
    search_in_files,
    trash_file,
    write_file,
)
from celina_pkg.tools.identity import (
    save_workspace_snapshot,
    set_assistant_identity,
    transcribe_system_audio_tool,
    trigger_iot_webhook,
)
from celina_pkg.tools.media import (
    control_media,
)
from celina_pkg.tools.memory import (
    _cached_read_document,
    cache_status,
    clear_cache,
    link_knowledge,
    manage_goal,
    mcp_call_tool,
    mcp_list_servers,
    mcp_list_tools,
    remember_fact,
    search_memory,
)
from celina_pkg.tools.process import (
    launch_detached,
)
from celina_pkg.tools.shell import (
    run_python_sandbox,
    run_shell_command,
)
from celina_pkg.tools.system import (
    get_hardware_capabilities,
    get_system_stats,
    route_app_audio,
    set_brightness,
    set_volume,
)
from celina_pkg.tools.web import (
    fetch_url_text,
    fetch_webpage,
    get_current_time_zone,
    get_news_headlines,
    get_weather,
    web_search,
)
from celina_pkg.approval_broker import ApprovalProtocolError, canonical_payload
from celina_pkg.autonomy import mcp_loader
from celina_pkg.tools.process import run_capture
from celina_pkg.tools.safety import is_catastrophic_command

try:
    from .. import embeddings  # noqa: PLC0415
except Exception:  # noqa: S110  # embeddings optional in some layouts
    embeddings = None  # type: ignore[assignment]

try:
    from ..planner.task_graph import TaskGraph  # noqa: PLC0415
    from ..planner.tree_planner import TreePlanner  # noqa: PLC0415
except Exception:  # noqa: S110  # planner optional in some layouts
    TaskGraph = None  # type: ignore[assignment]
    TreePlanner = None  # type: ignore[assignment]

# Lexical stopwords for zero-dependency BM25-like retrieval
_LEX_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "or",
        "but",
        "in",
        "on",
        "at",
        "to",
        "for",
        "of",
        "with",
        "by",
        "from",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "could",
        "should",
        "may",
        "might",
        "can",
        "a",
        "an",
        "this",
        "that",
        "these",
        "those",
        "i",
        "you",
        "he",
        "she",
        "it",
        "we",
        "they",
        "what",
        "which",
        "who",
        "when",
        "where",
        "why",
        "how",
        "all",
        "each",
        "every",
        "some",
        "any",
        "no",
        "not",
        "only",
        "own",
        "same",
        "so",
        "than",
        "too",
        "very",
        "just",
        "now",
        "then",
        "here",
        "there",
    }
)
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_system_stats",
            "description": "Check uptime, RAM, ZRAM compression, battery level, and top CPU processes.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_volume",
            "description": "Set audio volume percentage (0-100), adjust relative delta, or mute/unmute.",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Absolute volume percentage 0-100"},
                    "delta": {
                        "type": "integer",
                        "description": "Relative volume change (e.g. +10 or -10)",
                    },
                    "mute": {
                        "type": "boolean",
                        "description": "True to mute audio, False to unmute",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_brightness",
            "description": "Set screen brightness percentage (5 to 100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {
                        "type": "integer",
                        "description": "Target screen brightness percentage 5-100",
                    }
                },
                "required": ["level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_media",
            "description": "Control media playback or query the active playing track.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play-pause", "next", "previous", "stop", "status"],
                        "description": "Playback command or 'status' for current track",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_connectivity",
            "description": "Check status or turn Wi-Fi or Bluetooth on/off.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "enum": ["wifi", "bluetooth"],
                        "description": "Radio interface",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["status", "on", "off"],
                        "description": "Radio action",
                    },
                },
                "required": ["target", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_application",
            "description": "Launch ANY installed desktop app, GNOME Settings panel (e.g. 'wifi settings'), website, login page, or full URL/search URL (e.g. 'https://open.spotify.com/search/telugu%20songs', 'https://www.youtube.com/results?search_query=lofi', 'spotify web', 'youtube', 'gmail', 'firefox', 'terminal').",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Desktop app name, GNOME settings panel, website name, or full http(s) URL (including search/login/media URLs)",
                    }
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_app_nap",
            "description": "macOS-style App Nap for 8GB RAM: freeze ('nap') a background app like Firefox/Chrome/VS Code to 0% CPU via SIGSTOP so ZRAM compresses its memory, or 'wake' it instantly via SIGCONT with zero data loss.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "User application process name (e.g. 'firefox', 'chrome', 'code').",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["nap", "wake"],
                        "description": "'nap' to pause/freeze or 'wake' to resume.",
                    },
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_document",
            "description": "Open any document in LibreOffice Writer/Calc/Impress or the default desktop app.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_running_apps",
            "description": "List running user applications and their CPU/RAM consumption.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Fast search for files by name or extension inside the user's home folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "directory": {"type": "string"},
                    "extension": {
                        "type": "string",
                        "description": "Optional extension like docx, pdf, odt, xlsx.",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_in_files",
            "description": "Fast grep search for text inside files under the user's home folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "directory": {"type": "string"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read text/code from a file inside the user's home directory.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "max_chars": {"type": "integer"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List directory contents inside the user's home folder (ReAct explorer). Returns names with '/' suffix for directories. Capped at 100 entries.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory path (default ~)"},
                    "pattern": {
                        "type": "string",
                        "description": "Filename glob pattern (default '*')",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_function_signatures",
            "description": "Extract function/class signatures from a .py file via AST (~5% of file size). ReAct navigation without dumping whole files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file": {"type": "string", "description": "Path to a .py file inside home"}
                },
                "required": ["file"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_lines",
            "description": "Read a bounded slice of lines from a text file inside home. Default 60 lines, max 120 per call.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file": {"type": "string", "description": "Path to a text file inside home"},
                    "start": {"type": "integer", "description": "Starting line number (1-based)"},
                    "end": {"type": "integer", "description": "Ending line number (inclusive)"},
                },
                "required": ["file"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_code",
            "description": "Grep for a code pattern inside text files under home. Capped at 50 matches. ReAct navigation without whole-file dumps.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Search pattern (literal string)"},
                    "path": {"type": "string", "description": "Directory to search (default ~)"},
                    "file_glob": {
                        "type": "string",
                        "description": "File glob pattern (default '*.py')",
                    },
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_document",
            "description": "Extract text/tables/sheets/slides from .docx, .odt, .xlsx, .pptx, or .pdf documents.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "max_chars": {"type": "integer"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_document",
            "description": "Create a formatted .docx, .odt, .xlsx, .pptx, or .md document (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_document",
            "description": "Surgically edit .docx, .odt, .xlsx, or .pptx (find/replace, append text, or set spreadsheet cell) with auto-backup and user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "find_text": {"type": "string"},
                    "replace_text": {"type": "string"},
                    "append_text": {"type": "string"},
                    "sheet": {"type": "string"},
                    "cell": {"type": "string"},
                    "cell_value": {"type": "string"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "convert_document",
            "description": "Convert a document via LibreOffice headless (e.g. docx -> pdf, odt -> docx) after user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "target_format": {
                        "type": "string",
                        "enum": ["pdf", "docx", "odt", "xlsx", "ods", "pptx", "txt"],
                    },
                },
                "required": ["path", "target_format"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_clipboard",
            "description": "Read current text stored in the Wayland clipboard (Ctrl+C).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_highlighted_text",
            "description": "Read text currently highlighted/selected with the mouse in any window (Wayland primary selection, no Ctrl+C needed). Use when the user asks to summarize, translate, explain, or debug 'this' or highlighted text.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_clipboard",
            "description": "Copy text to the Wayland clipboard.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_timer",
            "description": "Set a countdown timer or reminder that triggers a desktop notification.",
            "parameters": {
                "type": "object",
                "properties": {"seconds": {"type": "integer"}, "message": {"type": "string"}},
                "required": ["seconds", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the live web for current news, weather, facts, or documentation.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": "Read clean text content from a public webpage URL.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Save a persistent preference or fact about the user into long-term memory.",
            "parameters": {
                "type": "object",
                "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": "Search saved user facts and past conversations.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a text/code file inside ~ (requires user approval).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Surgically replace old_text with new_text in a file inside ~ (auto-backup + user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_file",
            "description": "Move or rename a file/folder inside ~ (requires user approval).",
            "parameters": {
                "type": "object",
                "properties": {"src": {"type": "string"}, "dst": {"type": "string"}},
                "required": ["src", "dst"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trash_file",
            "description": "Move a file to Ubuntu Trash (recoverable, requires user approval).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_application",
            "description": "Gracefully close a running user application by process name (requires user approval).",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compose_message",
            "description": "Draft and open a message in WhatsApp, Email, Telegram, or clipboard (asks user approval before opening).",
            "parameters": {
                "type": "object",
                "properties": {
                    "channel": {
                        "type": "string",
                        "enum": ["whatsapp", "email", "telegram", "clipboard"],
                    },
                    "recipient": {
                        "type": "string",
                        "description": "Phone number, email, username, or app name.",
                    },
                    "text": {"type": "string"},
                    "subject": {"type": "string"},
                },
                "required": ["channel", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell_command",
            "description": "Run a bash command inside Ubuntu's zero-RAM Bubblewrap (bwrap) namespace sandbox by default (read-only root, hidden API/SSH secrets). Always requires user click-to-approve confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "sandbox": {
                        "type": "boolean",
                        "description": "Default true (runs inside bwrap sandbox). Set false only if system-wide host mutation is strictly required.",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "trigger_iot_webhook",
            "description": "Trigger a Home Assistant, Node-RED, or smart-home LAN/HTTPS webhook (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "webhook_url": {
                        "type": "string",
                        "description": "Full http:// or https:// webhook URL.",
                    },
                    "payload_json": {
                        "type": "string",
                        "description": "Optional JSON object string to send.",
                    },
                    "method": {"type": "string", "enum": ["POST", "PUT", "GET"]},
                },
                "required": ["webhook_url"],
            },
        },
    },
    # --- Wayland Offline OCR & GUI Automation ---
    {
        "type": "function",
        "function": {
            "name": "read_screen",
            "description": "Capture screen (or just active window for faster OCR) and read visible text + coordinates using offline Tesseract OCR.",
            "parameters": {
                "type": "object",
                "properties": {
                    "max_chars": {"type": "integer"},
                    "active_window_only": {
                        "type": "boolean",
                        "description": "Crop OCR to only the active focused window for faster CPU execution.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_text_on_screen",
            "description": "Locate exact screen (x, y) coordinates of a visible button, label, or phrase via offline OCR.",
            "parameters": {
                "type": "object",
                "properties": {"target_text": {"type": "string"}},
                "required": ["target_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_on_text",
            "description": "Find visible text/button on screen via offline OCR and click it natively on Wayland (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_text": {"type": "string"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "double_click": {"type": "boolean"},
                    "occurrence": {
                        "type": "integer",
                        "description": "1-based match index if text appears multiple times.",
                    },
                },
                "required": ["target_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_position",
            "description": "Move pointer and click exact screen (x, y) coordinates on Wayland (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "double_click": {"type": "boolean"},
                },
                "required": ["x", "y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text (English, Telugu, Hindi, or code) into the active GUI window (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_hotkey",
            "description": "Send a keyboard shortcut like 'ctrl+s', 'ctrl+c', 'alt+tab', 'enter', or 'esc' (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {"keys": {"type": "string"}},
                "required": ["keys"],
            },
        },
    },
    # --- Autonomous Skill Learning, Recording & Replay ---
    {
        "type": "function",
        "function": {
            "name": "learn_skill",
            "description": "Save a permanent named multi-step automation skill/routine to SQLite. Each step is {'tool': '<name or wait>', 'args': {...}} and may contain {{variable}} placeholders.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "steps": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tool": {"type": "string"},
                                "args": {"type": "object"},
                            },
                            "required": ["tool"],
                        },
                    },
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "description": {"type": "string"},
                },
                "required": ["name", "steps"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_last_actions_as_skill",
            "description": "Save the exact sequence of actions Celina just performed as a reusable learned skill.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "description": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_recording",
            "description": "Begin interactive Learning/Recording mode so subsequent actions are recorded into a named skill.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "description": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_recording",
            "description": "Stop active Learning/Recording mode and permanently save the recorded skill to SQLite.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_skills",
            "description": "List all learned automation skills, step previews, and run counts.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_skill",
            "description": "Modify or refine a learned skill (replace step at 1-based replace_index, append_step, or replace full steps).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "steps": {"type": "array", "items": {"type": "object"}},
                    "append_step": {"type": "object"},
                    "replace_index": {"type": "integer"},
                    "new_step": {"type": "object"},
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "description": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "forget_skill",
            "description": "Delete a saved skill from Celina's memory.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_skill",
            "description": "Replay a learned multi-step skill by name with optional {{variable}} params (shows full plan for 1-click approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "params": {
                        "type": "object",
                        "description": "Optional key/value replacements for {{placeholders}}.",
                    },
                },
                "required": ["name"],
            },
        },
    },
    # --- Open-Source MCP Connectors, Community SKILL.md & Smart Cache ---
    {
        "type": "function",
        "function": {
            "name": "mcp_list_servers",
            "description": "List configured open-source MCP connectors (git, sqlite, playwright, context7, github, linear, notion) and their status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mcp_list_tools",
            "description": "Inspect available tools exposed by an enabled MCP server.",
            "parameters": {
                "type": "object",
                "properties": {"server_name": {"type": "string"}},
                "required": ["server_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mcp_call_tool",
            "description": "Invoke a tool on an enabled MCP server (lazy-started, auto-offloaded when idle, approval-gated for writes).",
            "parameters": {
                "type": "object",
                "properties": {
                    "server_name": {"type": "string"},
                    "tool_name": {"type": "string"},
                    "arguments": {"type": "object"},
                },
                "required": ["server_name", "tool_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "install_community_skill",
            "description": "Download & install an open-source SKILL.md file (agentskills.io / GitHub) into ~/.local/share/celina/skills/ after user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "name": {"type": "string"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cache_status",
            "description": "Show Smart Cache size, hit rate, RAM hot items, and offload status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_cache",
            "description": "Immediately wipe and compact the Smart Cache.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    # --- Project Astra Live UI Tree, Human Scroll/Drag & Autonomous Computer-Use ---
    {
        "type": "function",
        "function": {
            "name": "inspect_ui_elements",
            "description": "Inspect live interactive buttons, text boxes, tabs, and visible text via GNOME AT-SPI2 + offline OCR.",
            "parameters": {
                "type": "object",
                "properties": {"max_chars": {"type": "integer"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_screen",
            "description": "Scroll the mouse wheel up, down, left, or right on Wayland (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                    "amount": {"type": "integer"},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
                "required": ["direction"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "drag_and_drop",
            "description": "Click-drag smoothly from (x1, y1) to (x2, y2) on Wayland (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "x1": {"type": "integer"},
                    "y1": {"type": "integer"},
                    "x2": {"type": "integer"},
                    "y2": {"type": "integer"},
                },
                "required": ["x1", "y1", "x2", "y2"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "autonomous_gui_task",
            "description": "Project Astra autonomous computer-use loop: observe screen via AT-SPI2 + offline OCR (optional vision), decide next click/type/scroll/drag/hotkey step, verify screen change, and loop until any human computer goal is completed (1-click mission approval + Esc abort).",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {
                        "type": "string",
                        "description": "High-level human computer task to complete.",
                    },
                    "max_steps": {"type": "integer"},
                    "use_vision": {
                        "type": "boolean",
                        "description": "Set true only if visual non-text icons/images require cloud vision (privacy-gated).",
                    },
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "link_knowledge",
            "description": "Add a Semantic Knowledge Graph link (Subject -> Predicate -> Object) or traverse 2-hop connections for query_entity.",
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {"type": "string"},
                    "predicate": {"type": "string"},
                    "obj": {"type": "string"},
                    "query_entity": {
                        "type": "string",
                        "description": "Optional entity name to query 1-hop & 2-hop links.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_goal",
            "description": "Create, update, list, or complete persistent multi-step goals with sub-tasks and deadlines across sessions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["upsert", "list", "complete"]},
                    "goal_id": {"type": "string"},
                    "title": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["active", "completed", "paused", "cancelled", "all"],
                    },
                    "sub_tasks": {"type": "array", "items": {"type": "string"}},
                    "deadline": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_workspace_snapshot",
            "description": "Capture currently open visible desktop apps and documents as a named reusable workspace skill (e.g. 'Exam Prep', 'Coding'). Saying 'Launch my <name> workspace' later restores them.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Workspace name (e.g. 'Exam Prep', 'Coding')",
                    },
                    "triggers": {
                        "type": "string",
                        "description": "Optional extra comma-separated trigger phrases",
                    },
                    "apps": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional explicit list of app names to save instead of live AT-SPI2 capture",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_assistant_identity",
            "description": "Update the assistant's primary name and optional nickname (defaults: Celina / Celly) and save persistently across reboots.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "New primary assistant name (e.g. 'Celina', 'Aria', 'Nova')",
                    },
                    "nickname": {
                        "type": "string",
                        "description": "Optional nickname (e.g. 'Celly', 'Ari'). Pass empty string to clear.",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_hardware_capabilities",
            "description": "Inspect live UPower battery, PipeWire audio, NetworkManager Wi-Fi, BlueZ Bluetooth, GNOME portal, and capability-gated biometric hardware status.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_quarantined_skills",
            "description": "List downloaded community SKILL.md files currently held in quarantine/ awaiting user review.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "approve_quarantined_skill",
            "description": "Verify SHA-256 checksum and promote a reviewed community skill from quarantine/ to trusted/ after explicit user approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string", "description": "Quarantined skill slug"},
                    "expected_sha256": {
                        "type": "string",
                        "description": "Optional expected SHA-256 hex digest to verify",
                    },
                },
                "required": ["slug"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reject_quarantined_skill",
            "description": "Delete an untrusted skill from quarantine/ without activating it.",
            "parameters": {
                "type": "object",
                "properties": {"slug": {"type": "string"}},
                "required": ["slug"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_goal",
            "description": "Hand a multi-step long-horizon goal to the Celina v5 Autonomy Engine (persisted in SQLite TaskGraph). Returns the root task ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {
                        "type": "string",
                        "description": "High-level multi-step goal to decompose and queue.",
                    },
                    "priority": {
                        "type": "integer",
                        "description": "Task priority (1=highest, 10=lowest, default 5).",
                    },
                },
                "required": ["goal"],
            },
        },
    },
    # --- MCP Perception & Actuation Stack (Tier-2 by definition) ---
    {
        "type": "function",
        "function": {
            "name": "computer_click",
            "description": "Click a Wayland UI element semantically or by coordinates via @agent-sh/computer-use-linux MCP server (Tier-2 approval required).",
            "parameters": {
                "type": "object",
                "properties": {
                    "selector": {
                        "type": "string",
                        "description": "Semantic UI selector or accessibility label to click.",
                    },
                    "x": {"type": "integer", "description": "Optional screen X coordinate."},
                    "y": {"type": "integer", "description": "Optional screen Y coordinate."},
                    "button": {
                        "type": "string",
                        "description": "Mouse button (left, right, middle; default left).",
                    },
                },
                "required": ["selector"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "computer_type",
            "description": "Type text into a Wayland UI target via @agent-sh/computer-use-linux MCP server (Tier-2 approval required).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to type."},
                    "selector": {
                        "type": "string",
                        "description": "Optional target selector to focus before typing.",
                    },
                    "submit": {
                        "type": "boolean",
                        "description": "Press Enter after typing (default false).",
                    },
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "vision_ocr",
            "description": "Extract structured screen text via local Shadow Vision MCP server backed by Ollama (no screenshot leaves host; Tier-2 approval required).",
            "parameters": {
                "type": "object",
                "properties": {
                    "region": {
                        "type": "string",
                        "description": "Optional screen region ('full', 'active_window', or 'x,y,w,h').",
                    },
                    "language": {
                        "type": "string",
                        "description": "Optional language hint (e.g. 'en', 'te', 'hi').",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "vision_analyze",
            "description": "Analyze the screen with a local Ollama VLM via Shadow Vision MCP server and return a structured UI map (Tier-2 approval required).",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "Visual perception question or UI elements to locate.",
                    },
                    "region": {
                        "type": "string",
                        "description": "Optional screen region ('full' or 'active_window').",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ghostdesk_click",
            "description": "Click an element inside the isolated GhostDesk Docker virtual desktop via Streamable HTTP MCP on localhost:3000 (Tier-2 approval required).",
            "parameters": {
                "type": "object",
                "properties": {
                    "selector": {
                        "type": "string",
                        "description": "Semantic selector or element description inside GhostDesk.",
                    },
                    "x": {
                        "type": "integer",
                        "description": "Optional X coordinate in the GhostDesk virtual display.",
                    },
                    "y": {
                        "type": "integer",
                        "description": "Optional Y coordinate in the GhostDesk virtual display.",
                    },
                },
                "required": ["selector"],
            },
        },
    },
    # --- macOS-Level OS Integration, Continuity Hub, Focus Modes & CoreSpotlight ---
    {
        "type": "function",
        "function": {
            "name": "set_focus_mode",
            "description": "Switch or inspect macOS-style Focus Modes (default, work, coding, presentation, sleep, status) coordinating Do-Not-Disturb, Night Light, and power profile.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["status", "default", "work", "coding", "presentation", "sleep"],
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spotlight_query",
            "description": "Instant CoreSpotlight resolver: safe AST math calculations, unit conversions, GNOME settings deep-links, and private FTS5 file search.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "route_app_audio",
            "description": "Route a running application's PipeWire audio output to a specific device/sink (e.g. Bluetooth headphones or HDMI).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "Application or stream name (e.g. 'firefox', 'spotify')",
                    },
                    "output_device": {
                        "type": "string",
                        "description": "Target sink name substring or ID (e.g. 'bluez', 'hdmi', 'analog')",
                    },
                },
                "required": ["app_name", "output_device"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_continuity_status",
            "description": "Check live cross-platform continuity status across Android (scrcpy/GSConnect), iPhone/Mac (LocalSend/AirPlay Audio+Video), Windows/Linux (Deskflow/Syncthing), Sidecar RDP, and Mesh VPN.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "audit_app_permissions",
            "description": "macOS TCC-style privacy auditor showing live active mic/camera/screen-share apps, broad Flatpak sandbox overrides, and login autostart entries.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_active_app_menus",
            "description": "macOS Help-Menu-Search equivalent: searches live AT-SPI2 menus and actions inside the currently active window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_android_mirror",
            "description": "Launch 60fps USB/Wireless Android screen mirroring via Genymobile scrcpy (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "serial": {
                        "type": "string",
                        "description": "Optional ADB device serial or IP:port",
                    },
                    "turn_screen_off": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_airplay_mirror",
            "description": "Start, stop, or inspect AirPlay 2 Video+Audio screen mirroring receiver (UxPlay) for iPhone/iPad/Mac (asks user approval to start/stop).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["status", "start", "stop"]},
                },
            },
        },
    },
    # --- Apple Intelligence Writing Tools, Live Text OCR & Native Calendar App Intents ---
    {
        "type": "function",
        "function": {
            "name": "writing_tool_transform",
            "description": "Apple Intelligence Writing Tools (100% local Ollama): proofread, rewrite, condense, adjust tone, summarize, extract key points, or tabulate provided text or the current Wayland selection.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": [
                            "proofread",
                            "rewrite",
                            "concise",
                            "friendly",
                            "professional",
                            "summarize",
                            "key_points",
                            "table",
                        ],
                    },
                    "text": {
                        "type": "string",
                        "description": "Optional text; if omitted, reads current Wayland selection/clipboard.",
                    },
                    "copy_result": {"type": "boolean"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "live_text_ocr",
            "description": "macOS Live Text equivalent: interactively snip a screen region, extract text via local Tesseract OCR, copy to Wayland clipboard, and delete the temporary screenshot immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "copy_to_clipboard": {"type": "boolean"},
                    "lang": {
                        "type": "string",
                        "description": "Tesseract language code (e.g. 'eng', 'eng+tel', 'eng+hin')",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_upcoming_events",
            "description": "Read upcoming events natively from GNOME Calendar / local RFC 5545 (.ics) calendar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "Number of days ahead to inspect (default 7)",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_calendar_event",
            "description": "Create a native calendar event in GNOME Calendar / local .ics (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "start_time": {
                        "type": "string",
                        "description": "Start time in 'YYYY-MM-DD HH:MM' format",
                    },
                    "duration_minutes": {"type": "integer"},
                    "location": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["title", "start_time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_contacts",
            "description": "Search GNOME Contacts (Evolution addressbook) and local vCard (.vcf) files by name, email, phone, or organization (read-only).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_browser_bookmarks",
            "description": "Search local Firefox, Chrome, Chromium, and Brave bookmarks read-only (zero access to passwords, cookies, or browsing history).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    # --- v4.4 Cognitive Intelligence, Deeper Ubuntu 26.04 OS Integration & Complete iOS Continuity ---
    {
        "type": "function",
        "function": {
            "name": "prepare_meeting_context",
            "description": "Zero-LLM-token compound App Intent brief (<35ms): reads next upcoming Calendar event, matches attendee Contacts, recalls relevant Ebbinghaus Memory/KG facts, and finds related local docs in one call.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Optional meeting title, person name, or topic filter",
                    },
                    "days": {
                        "type": "integer",
                        "description": "Days ahead to search calendar (default 7)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "transcribe_system_audio",
            "description": "100% offline PipeWire loopback meeting/video transcriber: records @DEFAULT_AUDIO_SINK@.monitor for N seconds and transcribes via local faster-whisper (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "seconds": {
                        "type": "integer",
                        "description": "Capture duration in seconds (3 to 120, default 30)",
                    },
                    "lang_hint": {
                        "type": "string",
                        "description": "Optional language hint: 'auto', 'en', 'te', or 'hi'",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python_sandbox",
            "description": "Execute a Python snippet inside an offline Bubblewrap sandbox (no network, no $HOME secrets, 1-15s timeout) to verify math, data processing, or generated code before answering (asks user approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python 3 source code to run and verify",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Execution timeout in seconds (1 to 15, default 5)",
                    },
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "diagnose_systemd_service",
            "description": "Systemd Crash & Journal Doctor: list failed user services or inspect systemctl status & secret-redacted journalctl logs for a specific systemd --user unit.",
            "parameters": {
                "type": "object",
                "properties": {
                    "unit_name": {
                        "type": "string",
                        "description": "User service name (e.g. 'uxplay-user.service', 'syncthing.service'); leave empty to list failed units",
                    },
                    "lines": {
                        "type": "integer",
                        "description": "Number of recent journal lines to inspect (5-60, default 20)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_secret_vault_status",
            "description": "Check GNOME Keyring / KeePassXC Freedesktop Secret Service lock state without ever reading any passwords. Optionally trigger the native OS unlock dialog.",
            "parameters": {
                "type": "object",
                "properties": {
                    "unlock": {
                        "type": "boolean",
                        "description": "Set true to trigger the native OS vault unlock prompt if locked",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_default_apps",
            "description": "Inspect ('get') or switch ('set', asks approval) Ubuntu GNOME default MIME handlers via gio/xdg-mime (e.g. web, pdf, mail, files).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["get", "set"],
                        "description": "'get' to inspect current default, 'set' to change it",
                    },
                    "mime_type": {
                        "type": "string",
                        "description": "MIME type or alias: 'web', 'pdf', 'mail', 'files', 'image', 'video', or 'application/pdf'",
                    },
                    "desktop_id": {
                        "type": "string",
                        "description": "Target .desktop ID when action='set' (e.g. 'firefox.desktop', 'org.gnome.Evince.desktop')",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mount_ios_device",
            "description": "Check USB iPhone/iPad status or mount/unmount it into ~/iPhone via libimobiledevice + ifuse so DCIM photos and files appear natively in Nautilus Finder (asks approval to mount/unmount).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["status", "mount", "unmount"],
                        "description": "Action to perform",
                    },
                    "mount_dir": {
                        "type": "string",
                        "description": "Target mount folder inside $HOME (default '~/iPhone')",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_ios_continuity_camera",
            "description": "macOS Continuity Camera equivalent: launch or stop UxPlay piping iPhone AirPlay video into a v4l2loopback virtual webcam (/dev/video10) for Zoom, Meet, OBS, and Firefox (asks approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "video_device": {
                        "type": "string",
                        "description": "V4L2 loopback webcam node (default '/dev/video10')",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["start", "stop"],
                        "description": "'start' (default) or 'stop' Continuity Camera",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_ipad_sidecar_weylus",
            "description": "Inspect, start, or stop Weylus iPad Sidecar (60 FPS PipeWire second display + Apple Pencil pressure/multi-touch right in iPad Safari; asks approval to start/stop).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["status", "start", "stop"],
                        "description": "Control action",
                    },
                    "web_port": {
                        "type": "integer",
                        "description": "LAN HTTP port for iPad Safari (default 1701)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "respond_ios_notification",
            "description": "Trigger Apple BLE ANCS action on the latest iPhone notification or incoming call: accept/answer or dismiss/decline (asks approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["accept", "dismiss"],
                        "description": "'accept' to answer/accept or 'dismiss' to decline/dismiss",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Opt-in live web_comms tool: fetch current weather conditions for a city (requires web_comms.enabled=true and internet).",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name (e.g. 'Hyderabad', 'London')",
                    },
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_news_headlines",
            "description": "Opt-in live web_comms tool: fetch top live news headlines for a topic (requires web_comms.enabled=true and internet).",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Topic or query (default 'world')"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_current_time_zone",
            "description": "Opt-in live web_comms tool: fetch live current time and timezone info for a city or IANA timezone (requires web_comms.enabled=true and internet).",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City or IANA timezone (e.g. 'Tokyo', 'Asia/Kolkata')",
                    },
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url_text",
            "description": "Opt-in live web_comms tool: fetch cleaned plain text from a public HTTPS URL (requires web_comms.enabled=true and internet).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public https:// URL to fetch"},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "libreoffice_edit",
            "description": "Edit a LibreOffice document (.odt/.docx/.ods/.xlsx) structurally via the headless UNO bridge (localhost:2002) with automatic fallback to wayland_gui automation (Tier-2 approval + SHA-256 undo).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Document path inside $HOME"},
                    "action": {
                        "type": "string",
                        "enum": ["replace_text", "append_text", "set_cell", "export_pdf"],
                        "description": "Structured LibreOffice edit action",
                    },
                    "params": {
                        "type": "object",
                        "description": "Action parameters (e.g. find/replace, text, sheet/cell/value, output_path)",
                    },
                },
                "required": ["path", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "code_sandbox",
            "description": "Run Python or Bash code snippets in an isolated sandbox (Bubblewrap when available). Supports data analysis, calculations, file format conversion, and automation scripts. All execution is local with no network access.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python or Bash source code to execute.",
                    },
                    "language": {
                        "type": "string",
                        "enum": ["python", "bash"],
                        "description": "Language of the code snippet. Default 'python'.",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Seconds before hard kill (1-15 for Python, 1-20 for Bash). Default 5.",
                    },
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ponytail_evaluate",
            "description": "Apply Ponytail decision ladder to evaluate whether code should be written. Asks six questions to minimize unnecessary code generation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_description": {
                        "type": "string",
                        "description": "Description of the coding task to evaluate.",
                    },
                },
                "required": ["task_description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skilspector_scan",
            "description": "Scan an AI agent skill or MCP server for security vulnerabilities using SkillSpector.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_path": {
                        "type": "string",
                        "description": "Path to skill directory, SKILL.md file, or git repo URL.",
                    },
                    "llm_enabled": {
                        "type": "boolean",
                        "description": "Enable LLM-based semantic analysis.",
                    },
                    "recursive": {
                        "type": "boolean",
                        "description": "Scan subdirectories recursively.",
                    },
                },
                "required": ["skill_path"],
            },
        },
    },
]

_AUTO_TOOL_MAP: dict[str, Callable[..., Any]] = {
    "get_system_stats": get_system_stats,
    "get_hardware_capabilities": get_hardware_capabilities,
    "set_focus_mode": os_events.set_focus_mode,
    "diagnose_systemd_service": os_events.diagnose_systemd_service,
    "get_secret_vault_status": os_events.get_secret_vault_status,
    "spotlight_query": spotlight_index.spotlight_query,
    "route_app_audio": route_app_audio,
    "get_continuity_status": continuity.get_continuity_status,
    "audit_app_permissions": continuity.audit_app_permissions,
    "search_active_app_menus": continuity.search_active_app_menus,
    "writing_tool_transform": writing_tools.writing_tool_transform,
    "live_text_ocr": writing_tools.live_text_ocr_region,
    "get_upcoming_events": calendar_bridge.get_upcoming_events,
    "search_contacts": app_intents.search_contacts,
    "search_browser_bookmarks": app_intents.search_browser_bookmarks,
    "prepare_meeting_context": app_intents.prepare_meeting_context,
    "set_volume": set_volume,
    "set_brightness": set_brightness,
    "control_media": control_media,
    "control_connectivity": control_connectivity,
    "open_application": open_application,
    "toggle_app_nap": toggle_app_nap,
    "open_document": documents.open_document,
    "list_running_apps": list_running_apps,
    "search_files": search_files,
    "search_in_files": search_in_files,
    "read_file": read_file,
    "list_files": list_files,
    "read_function_signatures": read_function_signatures,
    "read_lines": read_lines,
    "grep_code": grep_code,
    "read_document": _cached_read_document,
    "get_clipboard": get_clipboard,
    "get_highlighted_text": get_highlighted_text,
    "set_clipboard": set_clipboard,
    "set_timer": set_timer,
    "web_search": web_search,
    "fetch_webpage": fetch_webpage,
    "fetch_url_text": fetch_url_text,
    "get_weather": get_weather,
    "get_news_headlines": get_news_headlines,
    "get_current_time_zone": get_current_time_zone,
    "remember_fact": remember_fact,
    "search_memory": search_memory,
    "link_knowledge": link_knowledge,
    "manage_goal": manage_goal,
    "save_workspace_snapshot": save_workspace_snapshot,
    "set_assistant_identity": set_assistant_identity,
    "read_screen": automation.read_screen,
    "find_text_on_screen": automation.find_text_on_screen,
    "inspect_ui_elements": automation.inspect_ui_elements,
    "learn_skill": skills.learn_skill,
    "save_last_actions_as_skill": skills.save_last_actions_as_skill,
    "start_recording": skills.start_recording,
    "stop_recording": skills.stop_recording,
    "list_skills": skills.list_skills,
    "list_quarantined_skills": skills.list_quarantined_skills,
    "reject_quarantined_skill": skills.reject_quarantined_skill,
    "update_skill": skills.update_skill,
    "forget_skill": skills.forget_skill,
    "mcp_list_servers": mcp_list_servers,
    "mcp_list_tools": mcp_list_tools,
    "cache_status": cache_status,
    "clear_cache": clear_cache,
}


def submit_goal(
    goal: str,
    priority: int = 5,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Hand a multi-step goal to the Celina v5 Autonomy Engine (`tasks.db`). Returns root task ID.

    submit_goal is a Tier-2 tool (in _APPROVAL_TOOL_MAP). The approval_cb
    parameter is accepted for interface compatibility with execute_tool's
    approval-gated call path; the actual consent check is performed by
    execute_tool before dispatching here.
    """
    clean = (goal or "").strip()
    if not clean:
        return "Error: goal must not be empty."
    from ..planner.task_graph import TaskGraph
    from ..planner.tree_planner import TreePlanner

    graph = TaskGraph(config.BASE_DIR / "tasks.db")
    try:
        planner = TreePlanner(llm_client=None, graph=graph)
        available = sorted(config.TIER1_AUTO_TOOLS | config.TIER2_APPROVAL_TOOLS)
        root_id = planner.plan(clean, available_tools=available, priority=int(priority))
        return f"Submitted autonomous goal (root_task_id={root_id}): {clean}"
    finally:
        graph.close()


def _execute_mcp_perception_actuation(
    celina_tool_name: str,
    arguments: dict[str, Any],
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Routes the 5 Tier-2 `mcp_perception_actuation` tools through approval + MCPLoader."""
    from ..autonomy import mcp_loader

    route = mcp_loader.MCP_TOOL_ROUTING[celina_tool_name]
    server = route["server"]
    transport = route["transport"]
    token, deny_err = approval.request_bound_approval(
        celina_tool_name,
        arguments,
        approval_cb,
        title=f"Approve MCP {celina_tool_name} ({server})?",
        target=f"mcp://{server}/{route['remote_tool']} ({transport})",
        extra_warning="External MCP server call — Tier-2 approval required by policy.",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, celina_tool_name, arguments)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    receipt = mcp_loader.get_mcp_loader().execute_domain_tool(celina_tool_name, arguments)
    if not receipt.ok:
        return f"Error: MCP {server}.{route['remote_tool']} failed ({receipt.mcp_transport}): {receipt.error}"
    return receipt.output  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def computer_click(
    selector: str,
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    args: dict[str, Any] = {"selector": str(selector), "button": str(button or "left")}
    if x is not None:
        args["x"] = int(x)
    if y is not None:
        args["y"] = int(y)
    return _execute_mcp_perception_actuation("computer_click", args, approval_cb=approval_cb)


def computer_type(
    text: str,
    selector: str = "",
    submit: bool = False,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    args: dict[str, Any] = {"text": str(text), "submit": bool(submit)}
    if selector:
        args["selector"] = str(selector)
    return _execute_mcp_perception_actuation("computer_type", args, approval_cb=approval_cb)


def _mirage_vision_triage(
    image_path: Path,
    *,
    prompt: str | None = None,
    lang: str = "en",
    ram_tier: str = "16gb",
) -> tuple[Any | None, Any | None]:
    """Try 22 MB Mirage CPU vision triage first (fast, local, no GPU).
    Returns (mirage_result_text, mirage_result_obj) or (None, None) if Mirage
    is unavailable or signals escalation to a heavy VLM.
    """
    try:
        from .. import config as _config

        mirage = gear0_5_1_mirage.get_gear051_mirage()
        tier = getattr(_config, "RAM_TIER", None) or ram_tier
        result = mirage.perceive(image_path, lang=lang, ram_tier=tier)
        if not result.ok:
            return None, result
        # Mirage succeeded without escalation — return compact record
        return result.to_compact_llm_record(), result
    except Exception:
        return None, None


def vision_ocr(
    region: str = "full",
    language: str = "en",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    # Gear 0.5.1: Try 22 MB Mirage CPU OCR first (fast, local, ~0 MB idle RAM)
    try:
        import tempfile

        fd, tmp_path = tempfile.mkstemp(prefix="celina_vision_", suffix=".png")
        os.close(fd)
        try:
            from ..automation import capture_screenshot

            err = capture_screenshot(Path(tmp_path))
            if err:
                # Screenshot failed — fall through to MCP
                pass
            else:
                mirage_record, mirage_result = _mirage_vision_triage(
                    Path(tmp_path),
                    lang=language,
                    ram_tier="16gb",
                )
                if mirage_record is not None and mirage_result is not None:
                    if not mirage_result.escalate_to_vlm:
                        # Mirage OCR was sufficient — return compact record
                        import json as _json

                        return _json.dumps(mirage_record, ensure_ascii=False)
                    # Mirage signals escalation — fall through to MCP/heavy VLM
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        # Mirage not available or any error — fall through to MCP
        pass

    args = {"region": str(region or "full"), "language": str(language or "en")}
    return _execute_mcp_perception_actuation("vision_ocr", args, approval_cb=approval_cb)


def vision_analyze(
    prompt: str,
    region: str = "full",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    # Gear 0.5.1: Try 22 MB Mirage CPU vision triage first (fast, local, ~0 MB idle RAM)
    try:
        import tempfile

        fd, tmp_path = tempfile.mkstemp(prefix="celina_vision_", suffix=".png")
        os.close(fd)
        try:
            from ..automation import capture_screenshot

            err = capture_screenshot(Path(tmp_path))
            if err:
                pass
            else:
                mirage_record, mirage_result = _mirage_vision_triage(
                    Path(tmp_path),
                    prompt=prompt,
                    lang="en",
                    ram_tier="16gb",
                )
                if mirage_record is not None and mirage_result is not None:
                    if not mirage_result.escalate_to_vlm:
                        import json as _json

                        return _json.dumps(mirage_record, ensure_ascii=False)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass

    args = {"prompt": str(prompt), "region": str(region or "full")}
    return _execute_mcp_perception_actuation("vision_analyze", args, approval_cb=approval_cb)


def ghostdesk_click(
    selector: str,
    x: int | None = None,
    y: int | None = None,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    args: dict[str, Any] = {"selector": str(selector)}
    if x is not None:
        args["x"] = int(x)
    if y is not None:
        args["y"] = int(y)
    return _execute_mcp_perception_actuation("ghostdesk_click", args, approval_cb=approval_cb)


_APPROVAL_TOOL_MAP: dict[str, Callable[..., Any]] = {
    "submit_goal": submit_goal,
    "computer_click": computer_click,
    "computer_type": computer_type,
    "vision_ocr": vision_ocr,
    "vision_analyze": vision_analyze,
    "ghostdesk_click": ghostdesk_click,
    "write_file": write_file,
    "edit_file": edit_file,
    "edit_document": documents.edit_document,
    "create_document": documents.create_document,
    "convert_document": documents.convert_document,
    "libreoffice_edit": libreoffice_edit,
    "move_file": move_file,
    "trash_file": trash_file,
    "close_application": close_application,
    "compose_message": compose_message,
    "run_shell_command": run_shell_command,
    "run_python_sandbox": run_python_sandbox,
    "code_sandbox": code_sandbox.code_sandbox,
    "transcribe_system_audio": transcribe_system_audio_tool,
    "manage_default_apps": os_events.manage_default_apps,
    "click_on_text": automation.click_on_text,
    "click_position": automation.click_position,
    "scroll_screen": automation.scroll_screen,
    "drag_and_drop": automation.drag_and_drop,
    "type_text": automation.type_text,
    "press_hotkey": automation.press_hotkey,
    "mcp_call_tool": mcp_call_tool,
    "install_community_skill": skills.install_community_skill,
    "approve_quarantined_skill": skills.approve_quarantined_skill,
    "trigger_iot_webhook": trigger_iot_webhook,
    "launch_android_mirror": continuity.launch_android_mirror,
    "control_airplay_mirror": continuity.control_airplay_mirror,
    "mount_ios_device": continuity.mount_ios_device,
    "start_ios_continuity_camera": continuity.start_ios_continuity_camera,
    "start_ipad_sidecar_weylus": continuity.start_ipad_sidecar_weylus,
    "respond_ios_notification": continuity.respond_ios_notification,
    "create_calendar_event": calendar_bridge.create_calendar_event,
    "ponytail_evaluate": ponytail_skill.PonytailSkill.evaluate_code_need,
    "skilspector_scan": skilspector_tool.SkillSpectorTool.scan_skill,
}


def get_enabled_tool_schemas() -> list[dict[str, Any]]:
    allowed = config.TIER1_AUTO_TOOLS | config.TIER2_APPROVAL_TOOLS
    if not allowed:
        return TOOL_SCHEMAS
    return [t for t in TOOL_SCHEMAS if t["function"]["name"] in allowed]


_TOOL_SCHEMA_BY_NAME: dict[str, dict[str, Any]] = {
    t["function"]["name"]: t["function"] for t in TOOL_SCHEMAS
}
_LEX_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "your",
        "have",
        "what",
        "can",
        "you",
        "please",
        "tell",
        "show",
        "about",
        "into",
        "using",
        "give",
        "want",
        "need",
        "make",
        "just",
        "all",
        "are",
        "how",
        "now",
        "one",
        "set",
    }
)


def _trigger_matches(trigger: str, text_low: str) -> bool:
    """Word-boundary match for ASCII single-word triggers (prevents 'read' matching 'proofread')."""
    tr = trigger.strip().lower()
    if not tr:
        return False
    if " " not in tr and tr.isascii() and tr.isalnum():
        return bool(re.search(rf"\b{re.escape(tr)}\b", text_low))
    return tr in text_low


def _lexical_rank_tools(prompt: str, schemas: list[dict[str, Any]], top_k: int = 5) -> list[str]:
    """Zero-dependency BM25-like lexical tool retriever over tool names, descriptions & params."""
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", (prompt or "").lower())
        if tok not in _LEX_STOPWORDS
    }
    if not tokens:
        return []
    scored: list[tuple[float, str]] = []
    for item in schemas:
        fn = item["function"]
        tname = fn["name"]
        name_toks = set(re.findall(r"[a-z0-9]{2,}", tname.lower().replace("_", " ")))
        desc_toks = set(re.findall(r"[a-z0-9]{3,}", str(fn.get("description", "")).lower()))
        props = (fn.get("parameters") or {}).get("properties", {})
        param_toks: set[str] = set()
        for pk, pv in props.items():
            param_toks.update(re.findall(r"[a-z0-9]{3,}", pk.lower().replace("_", " ")))
            if isinstance(pv, dict) and pv.get("description"):
                param_toks.update(re.findall(r"[a-z0-9]{3,}", str(pv["description"]).lower()))
        score = (
            3.0 * len(tokens & name_toks)
            + 1.5 * len(tokens & desc_toks)
            + 0.75 * len(tokens & param_toks)
        )
        if score >= 3.0:
            scored.append((score, tname))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [name for _s, name in scored[:top_k]]


class _SemanticToolIndex:
    """Lazy, disk-cached semantic index over all 88 TOOL_SCHEMAS (~45 KB JSON/base64).
    Automatically invalidates when TOOL_SCHEMAS or embedding model fingerprint changes.
    """

    def __init__(self, cache_path: Path = config.BASE_DIR / "tool_vectors.json"):
        self.cache_path = Path(cache_path)
        self._lock = threading.Lock()
        self._fingerprint: str = ""
        self._blobs: list[tuple[str, bytes]] = []

    def invalidate(self) -> None:
        with self._lock:
            self._fingerprint = ""
            self._blobs = []

    def _compute_fingerprint(self, schemas: list[dict[str, Any]], model_fp: str) -> str:
        raw = json.dumps(
            [(t["function"]["name"], t["function"].get("description", "")) for t in schemas],
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(f"{model_fp}::{raw}".encode()).hexdigest()[:24]

    def _ensure_loaded(self, schemas: list[dict[str, Any]]) -> list[tuple[str, bytes]]:
        import base64

        from .. import embeddings

        eng = embeddings.get_engine()
        fp = self._compute_fingerprint(schemas, eng.model_fingerprint)
        with self._lock:
            if self._fingerprint == fp and self._blobs:
                return self._blobs
            # Try disk cache first (only for non-custom persistent engines)
            if not eng.model_fingerprint.startswith("custom:") and self.cache_path.exists():
                try:
                    data = json.loads(self.cache_path.read_text(encoding="utf-8"))
                    if data.get("fp") == fp and isinstance(data.get("items"), dict):
                        self._blobs = [
                            (str(k), base64.b64decode(v.encode("ascii")))
                            for k, v in data["items"].items()
                        ]
                        self._fingerprint = fp
                        return self._blobs
                except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
                    pass

        # Embed all tool summaries in one batch outside lock
        names: list[str] = []
        texts: list[str] = []
        for item in schemas:
            fn = item["function"]
            tname = str(fn["name"])
            desc = str(fn.get("description", ""))
            props = (fn.get("parameters") or {}).get("properties", {})
            p_desc = " ".join(
                f"{pk} {pv.get('description', '')}"
                for pk, pv in props.items()
                if isinstance(pv, dict)
            )
            names.append(tname)
            texts.append(f"{tname.replace('_', ' ')}: {desc} {p_desc}".strip())

        vecs = eng.embed_texts(texts, timeout=15.0)
        if not vecs or len(vecs) != len(names):
            return []
        blobs = [
            (names[i], embeddings.pack_vector(vecs[i], target_dim=config.EMBED_DIM))
            for i in range(len(names))
        ]
        with self._lock:
            self._fingerprint = fp
            self._blobs = blobs
            if not eng.model_fingerprint.startswith("custom:"):
                try:
                    payload = {
                        "fp": fp,
                        "items": {k: base64.b64encode(b).decode("ascii") for k, b in blobs},
                    }
                    config.atomic_write_private_text(self.cache_path, json.dumps(payload) + "\n")
                except OSError:
                    pass
            return self._blobs

    def search(
        self,
        prompt: str,
        schemas: list[dict[str, Any]],
        *,
        top_k: int = 5,
        min_sim: float | None = None,
    ) -> list[str]:
        from .. import embeddings

        q_vec = embeddings.get_engine().embed_one(prompt, timeout=2.0)
        if not q_vec:
            return []
        blobs = self._ensure_loaded(schemas)
        if not blobs:
            return []
        threshold = config.TOOL_ROUTER_SEMANTIC_MIN_SIM if min_sim is None else float(min_sim)
        ranked = embeddings.rank_vector_blobs(q_vec, blobs, top_k=top_k, min_sim=threshold)
        return [name for name, _sim in ranked]


_SEMANTIC_TOOL_INDEX = _SemanticToolIndex()


def _semantic_rank_tools(prompt: str, schemas: list[dict[str, Any]], top_k: int = 5) -> list[str]:
    return _SEMANTIC_TOOL_INDEX.search(prompt, schemas, top_k=top_k)


def _coerce_and_filter_tool_args(
    name: str,
    fn: Callable[..., Any],
    raw_args: dict[str, Any],
) -> dict[str, Any]:
    """Small-model BFCL reliability guard:
    1. Coerces stringified ints/floats/bools ("60" -> 60, "true" -> True) per TOOL_SCHEMAS types.
    2. Strips hallucinated extra kwargs when the target handler doesn't accept **kwargs.
    """
    schema_fn = _TOOL_SCHEMA_BY_NAME.get(name) or {}
    props = (schema_fn.get("parameters") or {}).get("properties", {})

    coerced: dict[str, Any] = {}
    for k, v in raw_args.items():
        spec = props.get(k) if isinstance(props, dict) else None
        ptype = spec.get("type") if isinstance(spec, dict) else None
        if v is not None and ptype == "integer" and not isinstance(v, bool):
            if isinstance(v, (int, float)):
                v = int(v)
            elif isinstance(v, str):
                s = v.strip().rstrip("%")
                try:
                    v = int(float(s))
                except ValueError:
                    pass
        elif v is not None and ptype == "number" and not isinstance(v, bool):
            if isinstance(v, str):
                try:
                    v = float(v.strip().rstrip("%"))
                except ValueError:
                    pass
        elif v is not None and ptype == "boolean":
            if isinstance(v, str):
                sl = v.strip().lower()
                if sl in {"true", "1", "yes", "on"}:
                    v = True
                elif sl in {"false", "0", "no", "off"}:
                    v = False
            elif isinstance(v, (int, float)) and v in (0, 1):
                v = bool(v)
        coerced[k] = v

    try:
        sig = inspect.signature(fn)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if not has_varkw:
            valid_params = set(sig.parameters.keys())
            coerced = {k: v for k, v in coerced.items() if k in valid_params}
    except (TypeError, ValueError):
        pass
    return coerced


def get_contextual_tool_schemas(
    prompt: str,
    gear: str = "tactical",
    active_window: str = "",
    is_recording: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Hybrid Domain + Lexical Tool Router (v4.3):
    1. Matches word-boundary domain triggers (EN / TE / HI) & active window hints across 8 focused domains.
    2. Runs a zero-dependency lexical fallback scorer over all 78 tool names/descriptions when phrasing
       is unexpected so NO valid tool is silently pruned out, while keeping prompt tokens lean for 1.7B–4B models.
    Returns (pruned_schemas, active_domain_names).
    """
    all_enabled = get_enabled_tool_schemas()
    domains = config.TOOL_DOMAINS
    if not domains:
        return all_enabled, ["all"]

    low = (prompt or "").lower()
    win_low = (active_window or "").lower()
    selected_tools: set[str] = set()
    active_domains: list[str] = []

    matched_non_core = False
    for dname, dcfg in domains.items():
        if dcfg.get("always_active"):
            continue
        triggers = [str(t) for t in dcfg.get("triggers", [])]
        win_hints = [str(w).lower() for w in dcfg.get("window_hints", [])]
        prompt_hit = any(_trigger_matches(tr, low) for tr in triggers)
        win_hit = bool(win_low and gear != "fast" and any(wh in win_low for wh in win_hints))
        if prompt_hit or win_hit:
            matched_non_core = True
            active_domains.append(dname)
            selected_tools.update(dcfg.get("tools", []))

    if is_recording:
        for dname in ("skills_memory", "wayland_gui"):
            if dname in domains and dname not in active_domains:
                active_domains.append(dname)
                selected_tools.update(domains[dname].get("tools", []))

    # Lexical top-K rescue for unseen phrasing / synonyms not listed verbatim in triggers
    lex_hits = _lexical_rank_tools(prompt, all_enabled, top_k=5)
    if lex_hits:
        new_lex = [n for n in lex_hits if n not in selected_tools]
        if new_lex:
            selected_tools.update(new_lex)
            active_domains.append("lexical_top")

    # Semantic top-K rescue via pre-cached tool embeddings (0 ms no-op if embed engine inactive)
    sem_hits = _semantic_rank_tools(prompt, all_enabled, top_k=5)
    if sem_hits:
        new_sem = [n for n in sem_hits if n not in selected_tools]
        if new_sem:
            selected_tools.update(new_sem)
            active_domains.append("semantic_top")

    # Always include core os_hardware (lean core_fast_tools on Gear 1 fast; full domain otherwise)
    os_cfg = domains.get("os_hardware") or {}
    if gear == "fast" and not matched_non_core and os_cfg.get("core_fast_tools"):
        selected_tools.update(os_cfg["core_fast_tools"])
        active_domains.insert(0, "os_hardware(fast)")
    else:
        selected_tools.update(os_cfg.get("tools", []))
        active_domains.insert(0, "os_hardware")

    # On deep queries with no specific domain keyword, include web_comms + files_office + skills_memory
    if gear == "deep" and not matched_non_core:
        for fallback_d in ("files_office", "web_comms", "skills_memory"):
            if fallback_d in domains and fallback_d not in active_domains:
                active_domains.append(fallback_d)
                selected_tools.update(domains[fallback_d].get("tools", []))

    pruned = [t for t in all_enabled if t["function"]["name"] in selected_tools]

    # D3: Filter presentation by capability boundary — never show tools
    # the OS capability manifest says cannot run (fail-closed).
    presentable = []
    for t in pruned:
        name = t["function"]["name"]
        is_tier2 = name in config.TIER2_APPROVAL_TOOLS
        cap_ok, _ = capabilities.check_tool_execution_boundary(name, is_tier2=is_tier2)
        if cap_ok:
            presentable.append(t)
    if presentable:
        pruned = presentable

    return (pruned or all_enabled), active_domains


def build_tiered_tool_presentation(
    prompt: str,
    *,
    gear: str = "tactical",
    active_window: str = "",
    is_recording: bool = False,
    detailed_k: int = 8,
) -> dict[str, Any]:
    """Tier-Based Hybrid Tool Presentation (+10pp accuracy on 1.5B-3B models,
    83-92% fewer prompt tokens vs sending all full JSON schemas):
      - `detailed_schemas`: Top `detailed_k` (default 8) most relevant tool schemas
        in full OpenAI/Ollama JSON schema detail.
      - `name_only_tools`: All remaining enabled tool names as a compact catalog
        (e.g., `read_calendar, set_brightness, ...`) so small models keep full OS
        awareness without drowning their context window.
    """
    all_enabled = get_enabled_tool_schemas()
    contextual, active_domains = get_contextual_tool_schemas(
        prompt,
        gear=gear,
        active_window=active_window,
        is_recording=is_recording,
    )
    k = max(1, int(detailed_k))

    lex_order = _lexical_rank_tools(prompt, all_enabled, top_k=k * 2)
    contextual_names = [t.get("function", {}).get("name", "") for t in contextual]
    ordered_names: list[str] = []
    for n in lex_order + contextual_names:
        if n and n in _TOOL_SCHEMA_BY_NAME and n not in ordered_names:
            ordered_names.append(n)
    for t in all_enabled:
        if len(ordered_names) >= k:
            break
        n = t.get("function", {}).get("name", "")
        if n and n not in ordered_names:
            ordered_names.append(n)

    detailed_names = ordered_names[:k]
    detailed_set = set(detailed_names)
    detailed_schemas = [
        {"type": "function", "function": _TOOL_SCHEMA_BY_NAME[n]}
        for n in detailed_names
        if n in _TOOL_SCHEMA_BY_NAME
    ]
    name_only_tools = [
        t.get("function", {}).get("name", "")
        for t in all_enabled
        if t.get("function", {}).get("name", "") not in detailed_set
    ]

    full_chars = len(json.dumps(all_enabled))
    compact_catalog = "Other available tools (name-only): " + ", ".join(name_only_tools)
    tiered_chars = len(json.dumps(detailed_schemas)) + len(compact_catalog)
    savings_pct = round(max(0.0, (1.0 - (tiered_chars / max(1, full_chars))) * 100.0), 1)

    return {
        "detailed_schemas": detailed_schemas,
        "detailed_names": detailed_names,
        "name_only_tools": name_only_tools,
        "name_only_prompt_block": compact_catalog,
        "active_domains": active_domains,
        "total_enabled_tools": len(all_enabled),
        "estimated_token_savings_pct": savings_pct,
    }


class ToolCircuitBreaker:
    """Thread-safe per-tool circuit breaker (Capability #4):
    - Prevents runaway retry loops when a subsystem is down.
    - Tracks consecutive SAME-ERROR-CODE failures: after `threshold` consecutive
      failures with the same error code, disables that tool for the session
      (`session_disabled`).
    - When called without an explicit error_code/error_text, opens for `cooldown_sec`.
    - User approval denials (`Denied:` / `Cancelled`) do NOT trip the breaker.
    """

    def __init__(self, threshold: int = 3, cooldown_sec: float = 60.0):
        self.threshold = max(1, int(threshold))
        self.cooldown_sec = max(1.0, float(cooldown_sec))
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._last_error_code: dict[str, str] = {}
        self._same_code_streak: dict[str, int] = {}
        self._open_until: dict[str, float] = {}
        self._session_disabled: dict[str, str] = {}

    def is_session_disabled(self, tool_name: str) -> str | None:
        with self._lock:
            return self._session_disabled.get(tool_name)

    def check_open(self, tool_name: str, now: float | None = None) -> float | None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            if tool_name in self._session_disabled:
                return float("inf")
            until = self._open_until.get(tool_name, 0.0)
            if until > ts:
                return until - ts
            if until > 0.0:
                self._open_until.pop(tool_name, None)
                self._failures.pop(tool_name, None)
            return None

    def record_success(self, tool_name: str) -> None:
        with self._lock:
            self._failures.pop(tool_name, None)
            self._last_error_code.pop(tool_name, None)
            self._same_code_streak.pop(tool_name, None)
            self._open_until.pop(tool_name, None)

    def record_failure(
        self,
        tool_name: str,
        now: float | None = None,
        *,
        error_code: str | None = None,
        error_text: str = "",
    ) -> bool:
        ts = time.monotonic() if now is None else now
        with self._lock:
            cnt = self._failures.get(tool_name, 0) + 1
            self._failures[tool_name] = cnt

            if error_code is not None or error_text:
                code = (error_code or guardrails.extract_error_code(error_text)).strip().lower()
                if self._last_error_code.get(tool_name) == code:
                    streak = self._same_code_streak.get(tool_name, 0) + 1
                else:
                    self._last_error_code[tool_name] = code
                    streak = 1
                self._same_code_streak[tool_name] = streak
                if streak >= self.threshold:
                    self._session_disabled[tool_name] = (
                        f"session-disabled after {streak} consecutive '{code}' failures"
                    )
                    return True

            if cnt >= self.threshold:
                self._open_until[tool_name] = ts + self.cooldown_sec
                return True
            return False

    def snapshot(self) -> dict[str, dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            keys = sorted(set(self._failures) | set(self._open_until) | set(self._session_disabled))
            return {
                k: {
                    "consecutive_failures": self._failures.get(k, 0),
                    "same_error_code": self._last_error_code.get(k, ""),
                    "same_error_streak": self._same_code_streak.get(k, 0),
                    "session_disabled": k in self._session_disabled,
                    "session_disabled_reason": self._session_disabled.get(k, ""),
                    "open_remaining_sec": (
                        None
                        if k in self._session_disabled
                        else round(max(0.0, self._open_until.get(k, 0.0) - now), 1)
                    ),
                }
                for k in keys
            }

    def reset(self, tool_name: str | None = None) -> None:
        with self._lock:
            if tool_name is None:
                self._failures.clear()
                self._last_error_code.clear()
                self._same_code_streak.clear()
                self._open_until.clear()
                self._session_disabled.clear()
            else:
                self._failures.pop(tool_name, None)
                self._last_error_code.pop(tool_name, None)
                self._same_code_streak.pop(tool_name, None)
                self._open_until.pop(tool_name, None)
                self._session_disabled.pop(tool_name, None)


TOOL_CIRCUIT_BREAKER = ToolCircuitBreaker(threshold=3, cooldown_sec=60.0)
TOOL_BULKHEAD = guardrails.ToolBulkhead()


def _domain_for_tool(tool_name: str) -> str:
    for dname, dcfg in (config.TOOL_DOMAINS or {}).items():
        if tool_name in (dcfg.get("tools") or ()):
            return str(dname)
    return "os_hardware"


def execute_tool(
    name: str,
    arguments: dict[str, Any],
    approval_cb: ApprovalCallback | None = None,
    status_cb: StatusCallback | None = None,
    consent_cb: PrivacyConsentCallback | None = None,
    task_glow_cb: TaskGlowCallback | None = None,
) -> str:
    # Legacy boolean callbacks cannot authorize execution in the absence of a
    # protected broker. Snapshot before classification so later caller changes
    # cannot change the arguments reaching the selected handler.
    try:
        frozen = canonical_payload(
            name, arguments, "tool-dispatch", "classification", "tool-dispatch"
        )
        args = json.loads(frozen)["arguments"]
        risk = approval.classify_risk(name, args)
    except (ApprovalProtocolError, TypeError, ValueError, RecursionError):
        return "Denied: invalid or unsupported tool request."
    is_t2 = name in config.TIER2_APPROVAL_TOOLS
    # Broker-mandatory Tier-2 gate: Tier-2 tools may execute only through the
    # trusted approval broker. Broker down or disabled => deny, always.
    if is_t2 and not approval.approval_broker_available():
        return (
            f"Denied: Tier-2 tool '{name}' requires the approval broker, which is down or disabled."
        )
    if (
        is_t2
        or name not in config.TIER1_AUTO_TOOLS
        or name in _APPROVAL_TOOL_MAP
        or name in {"run_skill", "autonomous_gui_task"}
        or risk != approval.RiskLevel.READ_ONLY
    ):
        return "Denied: this tool requires a trusted approval broker, which is not available."

    cap_ok, cap_err = capabilities.check_tool_execution_boundary(name, is_tier2=is_t2)
    if not cap_ok:
        if is_t2:
            try:
                evidence.get_evidence_ledger().record_execution(
                    tool_name=name,
                    arguments=arguments if isinstance(arguments, dict) else {},
                    result_text=cap_err,
                    why_reasoning=evidence.get_current_why_context(),
                )
            except OSError:
                pass
        return cap_err  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    rem = TOOL_CIRCUIT_BREAKER.check_open(name)
    if rem is not None:
        disabled_reason = TOOL_CIRCUIT_BREAKER.is_session_disabled(name)
        if disabled_reason:
            return f"Error: Circuit breaker open for '{name}' ({disabled_reason})."
        return (
            f"Error: Circuit breaker open for '{name}' after {TOOL_CIRCUIT_BREAKER.threshold} "
            f"consecutive failures (cooling down for {int(rem) + 1}s)."
        )

    def _record_t2(result_str: str) -> str:
        if is_t2:
            try:
                evidence.get_evidence_ledger().record_execution(
                    tool_name=name,
                    arguments=args,
                    result_text=result_str,
                    why_reasoning=evidence.get_current_why_context(),
                )
            except OSError:
                pass
        return result_str

    known_tool = (
        name in _AUTO_TOOL_MAP
        or name in _APPROVAL_TOOL_MAP
        or name in {"run_skill", "autonomous_gui_task"}
    )
    if known_tool:
        names_ok, names_err = guardrails.validate_tool_argument_names(
            name,
            args,
            _TOOL_SCHEMA_BY_NAME,
        )
        if not names_ok:
            return _record_t2(f"Tool argument error ({name}): {names_err}")

    try:
        with TOOL_BULKHEAD.acquire(_domain_for_tool(name), timeout=2.0):
            if name == "run_skill":
                return _record_t2(
                    str(
                        skills.run_skill(
                            name=str(args.get("name", "")),
                            executor=lambda tn, ta, acb: execute_tool(
                                tn,
                                ta,
                                approval_cb=acb,
                                status_cb=status_cb,
                                consent_cb=consent_cb,
                                task_glow_cb=task_glow_cb,
                            ),
                            params=args.get("params")
                            if isinstance(args.get("params"), dict)
                            else None,
                            approval_cb=approval_cb,
                            status_cb=status_cb,
                        ),
                    ),
                )
            if name == "autonomous_gui_task":
                return _record_t2(
                    str(
                        computer_use.autonomous_gui_task(
                            goal=str(args.get("goal", "")),
                            executor=lambda tn, ta, acb: execute_tool(
                                tn,
                                ta,
                                approval_cb=acb,
                                status_cb=status_cb,
                                consent_cb=consent_cb,
                            ),
                            max_steps=int(
                                args.get(
                                    "max_steps", config.AUTOMATION_CFG.get("astra_max_steps", 10)
                                )
                            ),
                            use_vision=bool(args.get("use_vision", False)),
                            approval_cb=approval_cb,
                            consent_cb=consent_cb,
                            status_cb=status_cb,
                            task_glow_cb=task_glow_cb,
                        ),
                    ),
                )
            if name in _APPROVAL_TOOL_MAP:
                target_fn = _APPROVAL_TOOL_MAP[name]
                clean_args = _coerce_and_filter_tool_args(name, target_fn, args)
                clean_args.pop("approval_cb", None)
                val_ok, val_err = guardrails.validate_tool_arguments(
                    name, clean_args, _TOOL_SCHEMA_BY_NAME
                )
                if not val_ok:
                    return _record_t2(f"Tool argument error ({name}): {val_err}")
                # Only pass approval_cb if the target function accepts it (P1: prevent TypeError crash
                # for ponytail_evaluate / skilspector_scan that may not accept approval_cb).
                try:
                    _sig = inspect.signature(target_fn)
                    _accepts_approval_cb = any(
                        p.kind == inspect.Parameter.VAR_KEYWORD or p.name == "approval_cb"
                        for p in _sig.parameters.values()
                    )
                except (TypeError, ValueError):
                    _accepts_approval_cb = False
                call_kwargs = {"approval_cb": approval_cb} if _accepts_approval_cb else {}
                out = str(target_fn(**clean_args, **call_kwargs))
            else:
                fn = _AUTO_TOOL_MAP.get(name)
                if not fn:
                    return f"Error: Unknown tool '{name}'."
                clean_args = _coerce_and_filter_tool_args(name, fn, args)
                val_ok, val_err = guardrails.validate_tool_arguments(
                    name, clean_args, _TOOL_SCHEMA_BY_NAME
                )
                if not val_ok:
                    return _record_t2(f"Tool argument error ({name}): {val_err}")
                out = str(fn(**clean_args))

        if out.startswith(("Error:", "Tool execution error")):
            TOOL_CIRCUIT_BREAKER.record_failure(name, error_text=out)
        elif not out.startswith(
            ("Blocked:", "Denied:", "Cancelled", "Tool ", "Automation stopped")
        ):
            TOOL_CIRCUIT_BREAKER.record_success(name)
            # Automatically capture successful actions into the learning trace & active recorder!
            skills.recorder.record_step(name, args)
        return _record_t2(out)
    except guardrails.BulkheadRejectedError as exc:
        return _record_t2(f"Error: {exc}")
    except net_policy.OfflineError as exc:
        return _record_t2(f"Offline fallback ({name}): {exc}")
    except TypeError as exc:
        return _record_t2(f"Tool argument error ({name}): {exc}")
    except Exception as exc:
        TOOL_CIRCUIT_BREAKER.record_failure(name, error_text=str(exc))
        return _record_t2(f"Tool execution error ({name}): {exc}")


# ============================================================================
# Tier 0: Zero-Latency Multilingual Fast-Path Intents (EN / TE / HI)
# ============================================================================


def _trusted_fast_intent_dispatch_available() -> bool:
    """No authenticated fast-intent actuator is wired yet.

    Do not enable legacy branches by toggling this return value: replace direct
    actuation with broker-owned execution first. This guard is not OS isolation.
    """
    return False


def handle_fast_intent(text: str, approval_cb: ApprovalCallback | None = None) -> str | None:
    low = text.lower().strip()

    if low in {
        "time",
        "what time is it",
        "what time is it?",
        "current time",
        "time entha",
        "samayam entha",
        "టైమ్ ఎంత",
        "సమయం ఎంత",
        "samay kya hua",
        "time kya hua",
        "समय क्या हुआ",
        "टाइम क्या है",
    }:
        now_str = datetime.datetime.now().strftime("%I:%M %p")
        if any("\u0c00" <= c <= "\u0c7f" for c in text):
            return f"ఇప్పుడు సమయం {now_str}."
        if any("\u0900" <= c <= "\u097f" for c in text):
            return f"अभी समय {now_str} है।"
        return f"It is currently {now_str}."

    # Preserve pure conversions/calculations while direct actuator paths are
    # disabled. None means "not handled"; other router paths still need audit.
    if not _trusted_fast_intent_dispatch_available():
        conv = spotlight_index.convert_units(text)
        if conv:
            return f"🔄 {conv}"
        if (
            any(ch.isdigit() for ch in text)
            and any(op in text for op in "+-*/^")
            and re.fullmatch(r"[0-9a-zA-Z\.\s\+\-\*\/\%\^\(\),]+", text.strip())
        ):
            calc = spotlight_index.safe_calculate(text)
            if calc is not None:
                return f"🧮 {text.strip()} = {calc}"
        return None

    if low in {
        "unmute",
        "unmute audio",
        "unmute volume",
        "అన్‌మ్యూట్",
        "అన్మ్యూట్",
        "अनम्यूट",
        "आवाज़ चालू करो",
    }:
        return set_volume(mute=False)
    if low in {"mute", "mute audio", "mute volume", "మ్యూట్", "आवाज़ बंद करो", "आवाज़ बंद", "म्यूट"}:
        return set_volume(mute=True)

    m_vol = re.fullmatch(r"(?:set\s+)?(?:volume|వాల్యూమ్|आवाज़|वॉल्यूम)(?:\s+to)?\s+(\d{1,3})%?", low)
    if m_vol:
        return set_volume(level=int(m_vol.group(1)))
    if low in {
        "volume up",
        "louder",
        "increase volume",
        "volume penchu",
        "వాల్యూమ్ పెంచు",
        "awaz badhao",
        "आवाज़ बढ़ाओ",
    }:
        return set_volume(delta=10)
    if low in {
        "volume down",
        "quieter",
        "decrease volume",
        "volume tagginchu",
        "వాల్యూమ్ తగ్గించు",
        "awaz kam karo",
        "आवाज़ कम करो",
    }:
        return set_volume(delta=-10)

    m_bri = re.fullmatch(r"(?:set\s+)?(?:brightness|బ్రైట్‌నెస్|ब्राइटनेस)(?:\s+to)?\s+(\d{1,3})%?", low)
    if m_bri:
        return set_brightness(int(m_bri.group(1)))

    if low in {
        "pause music",
        "play music",
        "toggle media",
        "play pause",
        "play/pause",
        "పాట ఆపు",
        "పాట ప్లే చేయి",
        "गाना रोको",
        "गाना चलाओ",
    }:
        return control_media("play-pause")
    if low in {"next track", "skip song", "next song", "తదుపరి పాట", "अगला गाना"}:
        return control_media("next")
    if low in {"previous track", "prev track", "previous song", "మునుపటి పాట", "पिछला गाना"}:
        return control_media("previous")
    if low in {"what's playing", "whats playing", "media status"}:
        return control_media("status")

    # Instant macOS Focus Modes, Continuity/AirPods, Calendar, Privacy Audit & CoreSpotlight Math/Units
    m_focus = re.fullmatch(
        r"(?:enable|set|switch to|start|turn on)?\s*(work|coding|sleep|presentation|default)\s+(?:focus\s*)?mode",
        low,
    )
    if m_focus:
        return os_events.set_focus_mode(m_focus.group(1))  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if low in {"focus status", "what focus mode", "current focus mode", "focus mode status"}:
        return os_events.set_focus_mode("status")  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if low in {
        "continuity status",
        "iphone status",
        "airpods battery",
        "bluetooth battery",
        "check airpods battery",
        "check continuity",
    }:
        return continuity.get_continuity_status()  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if low in {
        "upcoming events",
        "my calendar",
        "today's schedule",
        "todays schedule",
        "calendar events",
        "check my calendar",
        "నా క్యాలెండర్",
        "मेरा कैलेंडर",
    }:
        return calendar_bridge.get_upcoming_events(days=7)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if low in {
        "privacy audit",
        "audit app permissions",
        "check app permissions",
        "who is using my mic",
        "who is using my camera",
    }:
        return continuity.audit_app_permissions()  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if low in {"hardware status", "biometrics status", "touch id status", "face id status"}:
        return get_hardware_capabilities()

    # Instant Dark / Light Mode, Lock Screen & Screenshot controls
    if low in {"dark mode", "enable dark mode", "switch to dark mode", "turn on dark mode"}:
        if shutil.which("gsettings"):
            command_runner.run_command(
                ["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "prefer-dark"],
                timeout=4.0,
            )
            return "Switched desktop to Dark Mode."
    if low in {"light mode", "enable light mode", "switch to light mode", "turn on light mode"}:
        if shutil.which("gsettings"):
            command_runner.run_command(
                ["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "default"],
                timeout=4.0,
            )
            return "Switched desktop to Light Mode."
    if low in {"lock screen", "lock my screen", "lock pc", "lock my pc", "lock laptop"}:
        if shutil.which("loginctl"):
            command_runner.run_command(["loginctl", "lock-session"], timeout=4.0)
            return "Locked screen."
    if low in {"take screenshot", "take a screenshot", "screenshot"}:
        if shutil.which("gnome-screenshot") and launch_detached(["gnome-screenshot", "-i"]):
            return "Opened Screenshot tool."

    # Instant Wi-Fi & Bluetooth toggles
    m_radio = re.fullmatch(
        r"(?:turn\s+)?(on|off|enable|disable)\s+(wifi|wi-fi|bluetooth)|(?:turn\s+)?(wifi|wi-fi|bluetooth)\s+(on|off|status)",
        low,
    )
    if m_radio:
        act_raw = (m_radio.group(1) or m_radio.group(4) or "status").lower()
        tgt_raw = (m_radio.group(2) or m_radio.group(3) or "wifi").lower().replace("-", "")
        act = (
            "on"
            if act_raw in {"on", "enable"}
            else ("off" if act_raw in {"off", "disable"} else "status")
        )
        return control_connectivity(tgt_raw, act)

    # Instant Universal Web / Site Search ("search google/youtube/spotify/amazon/flipkart/github/wikipedia/maps/flathub/reddit for ...")
    site_alts = "|".join(sorted(SITE_SEARCH_URLS.keys(), key=len, reverse=True))
    m_search = re.fullmatch(
        rf"(?:(?:search|look up)\s+(?:on\s+|in\s+|the\s+)?({site_alts})\s+(?:for\s+)?|(google|youtube)\s+)(.+)",
        low,
    )
    if m_search:
        site = (m_search.group(1) or m_search.group(2) or "google").strip()
        q = m_search.group(3).strip()
        tmpl = SITE_SEARCH_URLS.get(site)
        if q and tmpl:
            return open_url_safe(tmpl.format(q=quote(q)))

    # Instant Multi-Clause "open <site> and search/find/look up <query>"
    m_open_search = re.fullmatch(
        rf"(?:please\s+)?(?:open|go\s+to|launch)\s+({site_alts})(?:\s+(?:in\s+web|web|website|app))?\s+(?:and|then|,)\s*(?:search|find|look\s+up)(?:\s+for)?\s+(.+)",
        low,
    )
    if m_open_search:
        site = m_open_search.group(1).strip()
        q = m_open_search.group(2).strip().rstrip(".!?")
        tmpl = SITE_SEARCH_URLS.get(site)
        if q and tmpl:
            return open_url_safe(tmpl.format(q=quote(q)))

    # Universal Natural Play / Watch / Listen (supports single-clause & multi-clause like
    # "play dude telugu songs", "play dude songs in youtube now", "play dude song in youtube stupid",
    # "do login in spotify if alreday login done play dude telugu songs")
    if (
        len(low) <= 180
        and not re.match(
            r"^(?:how|what|why|when|where|who|explain|tell\s+me|can\s+you\s+explain|define)\b", low
        )
        and not any(
            bad in low
            for bad in (
                "play a game",
                "play chess",
                "play with ",
                "play football",
                "play cricket",
                "watch out",
            )
        )
    ):
        m_play_clause = re.search(r"\b(?:play|watch|listen\s+to)\s+(.+)$", low)
        if m_play_clause:
            raw_q, inline_plat = _clean_media_query(m_play_clause.group(1))
            chosen_plat: str | None = inline_plat
            if not chosen_plat:
                for p in MEDIA_PLATFORMS:
                    if re.search(rf"\b{re.escape(p)}\b", low):
                        chosen_plat = p
                        break
            frustrated = bool(_FRUSTRATION_RE.search(low))
            if not raw_q or raw_q.lower() in _PLAY_RESUME_ONLY_WORDS:
                return _open_media_play(
                    chosen_plat or _get_preferred_music_platform(), "", frustrated=frustrated
                )
            if not raw_q.startswith(("my file", "the file", "local ", "/")):
                login_req = bool(re.search(r"\b(?:log\s*in|sign\s*in|signin|login)\b", low))
                return _open_media_play(
                    chosen_plat or _get_preferred_music_platform(),
                    raw_q,
                    login_requested=login_req,
                    frustrated=frustrated,
                    approval_cb=approval_cb,
                )

    # Universal Natural Login ("login to/in <site>", "sign in to <site>", "do login in <site>")
    m_login = re.fullmatch(
        r"(?:please\s+)?(?:do\s+)?(?:log\s*in|sign\s*in|signin|login)(?:\s+(?:to|in|into|on))?\s+([a-z0-9][a-z0-9 ._+-]{1,40}?)(?:\s+(?:account|web|website|app))?",
        low,
    )
    if m_login:
        site = m_login.group(1).strip().rstrip(".!?")
        if site in LOGIN_URLS:
            opened = open_url_safe(LOGIN_URLS[site])
            return (
                f"🔐 {opened}\n"
                f"• Enter your credentials directly in your browser (Celina never reads or stores passwords for security)."
            )
        if site in WEB_APPS:
            opened = open_url_safe(WEB_APPS[site])
            return (
                f"🔐 {opened}\n"
                f"• Sign in directly in your browser (Celina never touches passwords for security)."
            )
        opened = open_application(f"{site} in web")
        return (
            f"🔐 {opened}\n"
            f"• Sign in directly in your browser (Celina never touches passwords for security)."
        )

    # Instant Universal App / Website Launch ("open <any app or website>", "open <anything> in web", "open https://...")
    m_open = re.fullmatch(r"(?:please\s+)?(?:open|launch|start|go\s+to)\s+(.+)", low)
    if m_open:
        target = m_open.group(1).strip().rstrip(".!?")
        # Avoid intercepting multi-step or document/file prompts that need full LLM reasoning
        if (
            target
            and len(target) <= 80
            and not any(
                tok in f" {target} "
                for tok in (
                    " and ",
                    " then ",
                    " file ",
                    " document ",
                    " folder ",
                    " pdf ",
                    " docx ",
                    " xlsx ",
                )
            )
            and not target.startswith(("my ", "the file ", "the document ", "a ", "/", "~/"))
        ):
            res = open_application(target)
            if not res.startswith("Application '"):
                return res

    conv = spotlight_index.convert_units(text)
    if conv:
        return f"🔄 {conv}"
    if (
        any(ch.isdigit() for ch in text)
        and any(op in text for op in "+-*/^")
        and re.fullmatch(r"[0-9a-zA-Z\.\s\+\-\*\/\%\^\(\),]+", text.strip())
    ):
        calc = spotlight_index.safe_calculate(text)
        if calc is not None:
            return f"🧮 {text.strip()} = {calc}"

    return None


def _search_flathub_app(query: str) -> tuple[str, str] | None:
    """Dynamically searches Flathub for ANY desktop app via `flatpak search` and returns (Name, AppID)."""
    if not shutil.which("flatpak"):
        return None
    q = query.strip()
    if not q or len(q) > 50:
        return None
    res = command_runner.run_command(
        ["flatpak", "search", "--columns=application,name", q],
        timeout=12.0,
    )
    if not res.ok or not res.stdout.strip():
        return None
    q_low = q.lower()
    best: tuple[int, str, str] | None = None
    for line in res.stdout.splitlines():
        parts = [p.strip() for p in line.split("\t") if p.strip()]
        if len(parts) < 2:
            continue
        app_id, app_name = parts[0], parts[1]
        if not _SAFE_FLATPAK_ID_RE.fullmatch(app_id):
            continue
        name_low = app_name.lower()
        tail_low = app_id.rsplit(".", 1)[-1].lower()
        score = 0
        if name_low == q_low or tail_low == q_low:
            score = 100
        elif name_low.startswith(q_low) or tail_low.startswith(q_low):
            score = 70
        elif q_low in name_low or q_low in app_id.lower():
            score = 40
        if score > 0 and (best is None or score > best[0]):
            best = (score, app_name, app_id)
    if best is None:
        return None
    return best[1], best[2]


def _check_apt_package(query: str) -> str | None:
    """Checks if an exact Ubuntu APT package exists for CLI/system tools (e.g. ffmpeg, htop, mpv, neovim)."""
    if not shutil.which("apt-cache"):
        return None
    pkg = query.strip().lower().replace(" ", "-")
    if not _SAFE_APT_PKG_RE.fullmatch(pkg):
        return None
    res = command_runner.run_command(["apt-cache", "show", pkg], timeout=6.0)
    if res.ok and "Package:" in res.stdout:
        return pkg
    return None


def handle_fast_install_intent(
    text: str,
    *,
    approval_cb: ApprovalCallback | None = None,
    status_cb: Callable[[str], None] | None = None,
    dry_run: bool = False,
) -> str | None:
    """Recognize install requests; only dry-run simulation is currently enabled.

    Live installation and lookup are denied pending broker-owned execution.
    A legacy boolean callback is not sufficient authorization.
    """
    low = text.lower().strip().rstrip(".!?")
    m = re.fullmatch(
        r"(?:please\s+)?(?:download|install)\s+(?:the\s+)?([a-z0-9][a-z0-9 ._+-]{0,40}?)(?:\s+(?:app|desktop|desktop app|package|via flatpak|from flathub|via apt))?",
        low,
    )
    if not m:
        return None
    raw_name = m.group(1).strip()
    if any(
        w in raw_name.split()
        for w in (
            "and",
            "then",
            "file",
            "video",
            "song",
            "mp3",
            "pdf",
            "youtube",
            "pip",
            "npm",
            "this",
            "it",
        )
    ):
        return None
    if not dry_run:
        return "Denied: installation requires a trusted approval broker, which is not available."

    # 1. Curated instant Flathub match, else dynamic live Flathub search
    match = CURATED_INSTALLABLE_APPS.get(raw_name)
    source = "flathub"
    apt_pkg: str | None = None
    if match is None and not dry_run:
        if status_cb:
            status_cb(f"Searching Flathub & APT for '{raw_name}'...")
        match = _search_flathub_app(raw_name)
        if match is None:
            apt_pkg = _check_apt_package(raw_name)
            if apt_pkg:
                source = "apt"
    elif match is None and dry_run:
        return (
            f"🧪 Dry-Run Simulation: Would dynamically search Flathub/APT for '{raw_name}', "
            f"ask approval, and install (or open https://flathub.org/apps/search?q={quote(raw_name)})."
        )

    # 2. Flathub installation path (covers curated + ALL 2,500+ Flathub apps!)
    if source == "flathub" and match is not None:
        display_name, app_id = match
        cmd_list = ["flatpak", "install", "-y", "--noninteractive", "flathub", app_id]
        cmd_str = " ".join(cmd_list)
        if dry_run:
            return f"🧪 Dry-Run Simulation: Would ask approval and run `{cmd_str}` to install {display_name}."
        if not shutil.which("flatpak"):
            url = f"https://flathub.org/apps/{app_id}"
            opened = open_url_safe(url)
            return f"Flatpak is not installed on this system. {opened}"
        if approval_cb is None:
            return f"Installing {display_name} requires interactive confirmation. Run in terminal:\n  {cmd_str}"

        args = {"command": cmd_str, "app_id": app_id, "mode": "flathub_install"}
        token, deny_err = approval.request_bound_approval(
            "run_shell_command",
            args,
            approval_cb,
            title=f"Install {display_name} from Flathub?",
            target=f"flathub:{app_id}",
        )
        if deny_err:
            return (
                deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
            )
        ok, err = approval.verify_and_consume(token, "run_shell_command", args)
        if not ok:
            return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        if status_cb:
            status_cb(f"Installing {display_name} ({app_id}) from Flathub...")
        res = command_runner.run_command(cmd_list, timeout=300.0)
        if res.ok:
            return f"✅ Installed {display_name} ({app_id}). Say 'open {raw_name}' anytime to launch it."
        err_detail = (
            getattr(res, "error", None) or res.stderr or res.stdout or "unknown error"
        ).strip()[-400:]
        return f"Failed to install {display_name} ({app_id}): {err_detail}\nManual command: `{cmd_str}`"

    # 3. Exact APT package installation path (CLI/system apps like ffmpeg, htop, neovim, mpv, krita...)
    if source == "apt" and apt_pkg is not None:
        elevator = (
            "pkexec"
            if (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
            and shutil.which("pkexec")
            else "sudo"
        )
        cmd_list = [elevator, "apt-get", "install", "-y", apt_pkg]
        cmd_str = f"sudo apt-get install -y {apt_pkg}"
        if approval_cb is None:
            return f"Installing APT package '{apt_pkg}' requires confirmation. Run in terminal:\n  {cmd_str}"

        args = {"command": cmd_str, "package": apt_pkg, "mode": "apt_install"}
        token, deny_err = approval.request_bound_approval(
            "run_shell_command",
            args,
            approval_cb,
            title=f"Install Ubuntu package '{apt_pkg}' via APT?",
            target=f"apt:{apt_pkg}",
        )
        if deny_err:
            return (
                deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
            )
        ok, err = approval.verify_and_consume(token, "run_shell_command", args)
        if not ok:
            return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        if status_cb:
            status_cb(f"Installing '{apt_pkg}' via APT...")
        res = command_runner.run_command(cmd_list, timeout=300.0)
        if res.ok:
            return f"✅ Installed '{apt_pkg}' via APT. Say 'open {raw_name}' or run `{apt_pkg}`."
        err_detail = (
            getattr(res, "error", None) or res.stderr or res.stdout or "unknown error"
        ).strip()[-400:]
        return f"Failed to install '{apt_pkg}': {err_detail}\nManual command: `{cmd_str}`"

    # 4. Fallback: open Flathub search page immediately
    url = f"https://flathub.org/apps/search?q={quote(raw_name)}"
    opened = open_url_safe(url)
    return (
        f"No exact Flathub or APT package matched '{raw_name}'. {opened}\n"
        f"Or search manually: `flatpak search {raw_name}`"
    )


handle_intent = handle_fast_intent
