"""Celina AI (Celly) - Full OS Control, Fast File Search, Document & Messaging Tools (v4.2)
The central execute_tool dispatcher temporarily permits only configured Tier-1
requests classified read-only; other dispatch is denied while the trusted
approval broker is unavailable. Fast intents and direct calls remain separate
paths and have not been fully migrated or isolated.
"""

import atexit
import datetime
import hashlib
import inspect
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

import defusedxml.ElementTree as ET  # defusedxml: prevents XXE and other XML attacks on untrusted input (audit B314)

from .. import (
    api_actuators,
    app_intents,
    approval,
    automation,
    cache,
    calendar_bridge,
    capabilities,
    code_sandbox,
    command_runner,
    computer_use,
    config,
    continuity,
    documents,
    evidence,
    gear0_5_1_mirage,
    guardrails,
    libreoffice_uno,
    mcp_client,
    memory,
    net_policy,
    os_events,
    ponytail_skill,
    privacy,
    skills,
    skilspector_tool,
    spotlight_index,
    state_ops,
    writing_tools,
)
from ..approval_broker import ApprovalProtocolError, canonical_payload

log = logging.getLogger("celina.tools")

# --- Submodule imports (backward-compatible re-export hub) ---
# Domain modules split from this monolith. Importing here makes all public
# names available as ``celina_pkg.tools.<name>``, preserving the existing
# public API surface.
from celina_pkg.tools.clipboard import (  # noqa: E402
    get_clipboard,
    get_highlighted_text,
    set_clipboard,
    set_timer,
)
from celina_pkg.tools.metadata import (  # noqa: E402
    OPT_IN_TOOLS,
    TOOL_METADATA,
    tool,
)
from celina_pkg.tools.process import (  # noqa: E402
    _broker_owned_system_executor_available,
    _clipboard_child_env,
    _run_capture_env,
    _system_executor_denied,
    launch_detached,
    run_capture,
    send_notification,
)
from celina_pkg.tools.safety import (  # noqa: E402
    _CATASTROPHIC_SHELL_PATTERNS,
    _SENSITIVE_FILENAMES,
    _SENSITIVE_PARTS,
    _SKIP_SEARCH_DIRS,
    _filter_rg_output,
    _is_cross_device,
    _is_sensitive_path,
    _is_within_home,
    _rg_sensitive_globs,
    is_catastrophic_command,
)
from celina_pkg.tools.system import (  # noqa: E402
    _celina_hardware,
    _is_public_http_url,
    get_hardware_capabilities,
    get_system_stats,
    route_app_audio,
    set_brightness,
    set_volume,
)
from celina_pkg.tools.media import (  # noqa: E402
    _MPRIS_METHOD_MAP,
    _kick_browser_media_play_async,
    _mpris_dbus_control,
    control_media,
    get_media_title,
)
from celina_pkg.tools.apps import (  # noqa: E402
    _APP_NAP_EXCLUDED,
    _BROWSER_UA,
    _FRUSTRATION_RE,
    _MEDIA_NOISE_TAIL_RE,
    _PLAY_RESUME_ONLY_WORDS,
    _SAFE_APT_PKG_RE,
    _SAFE_DOMAIN_RE,
    _SAFE_FLATPAK_ID_RE,
    _YT_RENDERER_ID_RE,
    _YT_VIDEO_ID_RE,
    app_nap_controller,
    control_connectivity,
    CURATED_APPS,
    CURATED_INSTALLABLE_APPS,
    list_running_apps,
    LOGIN_URLS,
    MEDIA_PLATFORMS,
    open_application,
    open_url_safe,
    SITE_SEARCH_URLS,
    toggle_app_nap,
    WEB_APPS,
)
from celina_pkg.tools.router import (  # noqa: E402
    TOOL_CIRCUIT_BREAKER,
    TOOL_BULKHEAD,
    TOOL_SCHEMAS,
    _coerce_and_filter_tool_args,
    _domain_for_tool,
    _execute_mcp_perception_actuation,
    _lexical_rank_tools,
    _semantic_rank_tools,
    _trigger_matches,
    build_tiered_tool_presentation,
    computer_click,
    computer_type,
    execute_tool,
    get_contextual_tool_schemas,
    get_enabled_tool_schemas,
    ghostdesk_click,
    handle_fast_intent,
    handle_fast_install_intent,
    _check_apt_package,
    _search_flathub_app,
    submit_goal,
    vision_ocr,
    vision_analyze,
    _mirage_vision_triage,
    _trusted_fast_intent_dispatch_available,
    _SemanticToolIndex,
)

from typing import TypeAlias

from celina_pkg.tools.metadata import ApprovalCallback, StatusCallback, TaskGlowCallback

PrivacyConsentCallback: TypeAlias = privacy.PrivacyConsentCallback


# ============================================================================
# Tier 2: Approval-Gated Full Control (Files, Apps, Messaging, Sandboxed Shell, IoT)
# ============================================================================


# --- Monolith-compat namespace -------------------------------------------
# The split plan keeps this package as the single public namespace: every
# name the old monolith exposed as ``celina_pkg.tools.<name>`` must remain
# reachable (and identical) here. More than that, the monolith resolved
# every cross-reference in one module namespace, and the test suite relies
# on it (``monkeypatch.setattr(tools, "<helper>", fake)`` must change what
# the dispatcher actually calls). To preserve those semantics exactly,
# functions defined in the domain modules are re-created here with this
# package's globals as their globals: there is again exactly one namespace,
# the domain modules are source organisation, not separate worlds. Classes
# and data keep their original objects (dispatch maps stay the same dicts,
# so ``setitem`` patching also behaves as it did in the monolith).
import types as _types  # noqa: E402

from celina_pkg.tools import (  # noqa: E402
    apps as _apps_mod,
    clipboard as _clipboard_mod,
    files as _files_mod,
    identity as _identity_mod,
    media as _media_mod,
    memory as _memory_mod,
    metadata as _metadata_mod,
    process as _process_mod,
    router as _router_mod,
    safety as _safety_mod,
    shell as _shell_mod,
    system as _system_mod,
    vision as _vision_mod,
    web as _web_mod,
)

_DOMAIN_MODULES = (
    _metadata_mod,
    _safety_mod,
    _process_mod,
    _clipboard_mod,
    _files_mod,
    _web_mod,
    _memory_mod,
    _shell_mod,
    _identity_mod,
    _system_mod,
    _media_mod,
    _apps_mod,
    _vision_mod,
    _router_mod,
)

# Data, classes and submodules: share the original objects.
for _mod in _DOMAIN_MODULES:
    for _name in dir(_mod):
        if _name.startswith("__"):
            continue
        if _name not in globals():
            globals()[_name] = getattr(_mod, _name)

# Functions: re-create with this package's globals (see header note).
__all__ = [
    "_APP_NAP_EXCLUDED",
    "_broker_owned_system_executor_available",
    "_BROWSER_UA",
    "_CATASTROPHIC_SHELL_PATTERNS",
    "_celina_hardware",
    "_check_apt_package",
    "_clipboard_child_env",
    "_coerce_and_filter_tool_args",
    "_domain_for_tool",
    "_execute_mcp_perception_actuation",
    "_filter_rg_output",
    "_FRUSTRATION_RE",
    "_is_cross_device",
    "_is_public_http_url",
    "_is_sensitive_path",
    "_is_within_home",
    "_kick_browser_media_play_async",
    "_lexical_rank_tools",
    "_MEDIA_NOISE_TAIL_RE",
    "_mirage_vision_triage",
    "_mpris_dbus_control",
    "_MPRIS_METHOD_MAP",
    "_PLAY_RESUME_ONLY_WORDS",
    "_rg_sensitive_globs",
    "_run_capture_env",
    "_SAFE_APT_PKG_RE",
    "_SAFE_DOMAIN_RE",
    "_SAFE_FLATPAK_ID_RE",
    "_search_flathub_app",
    "_semantic_rank_tools",
    "_SemanticToolIndex",
    "_SENSITIVE_FILENAMES",
    "_SENSITIVE_PARTS",
    "_SKIP_SEARCH_DIRS",
    "_system_executor_denied",
    "_trigger_matches",
    "_trusted_fast_intent_dispatch_available",
    "_YT_RENDERER_ID_RE",
    "_YT_VIDEO_ID_RE",
    "Any",
    "api_actuators",
    "app_intents",
    "app_nap_controller",
    "approval",
    "ApprovalCallback",
    "ApprovalProtocolError",
    "atexit",
    "automation",
    "build_tiered_tool_presentation",
    "cache",
    "calendar_bridge",
    "Callable",
    "canonical_payload",
    "capabilities",
    "code_sandbox",
    "command_runner",
    "computer_click",
    "computer_type",
    "computer_use",
    "config",
    "continuity",
    "control_connectivity",
    "control_media",
    "CURATED_APPS",
    "CURATED_INSTALLABLE_APPS",
    "datetime",
    "documents",
    "ElementTree",
    "ET",
    "evidence",
    "execute_tool",
    "gear0_5_1_mirage",
    "get_clipboard",
    "get_contextual_tool_schemas",
    "get_enabled_tool_schemas",
    "get_hardware_capabilities",
    "get_highlighted_text",
    "get_media_title",
    "get_system_stats",
    "ghostdesk_click",
    "guardrails",
    "handle_fast_install_intent",
    "handle_fast_intent",
    "hashlib",
    "HTMLParser",
    "inspect",
    "is_catastrophic_command",
    "json",
    "launch_detached",
    "libreoffice_uno",
    "list_running_apps",
    "LOGIN_URLS",
    "mcp_client",
    "MEDIA_PLATFORMS",
    "memory",
    "net_policy",
    "open_application",
    "open_url_safe",
    "OPT_IN_TOOLS",
    "os",
    "os_events",
    "parse_qs",
    "Path",
    "ponytail_skill",
    "quote",
    "re",
    "route_app_audio",
    "run_capture",
    "send_notification",
    "set_brightness",
    "set_clipboard",
    "set_timer",
    "set_volume",
    "shutil",
    "signal",
    "SITE_SEARCH_URLS",
    "skills",
    "skilspector_tool",
    "spotlight_index",
    "state_ops",
    "StatusCallback",
    "submit_goal",
    "subprocess",
    "sys",
    "TaskGlowCallback",
    "tempfile",
    "threading",
    "time",
    "toggle_app_nap",
    "tool",
    "TOOL_BULKHEAD",
    "TOOL_CIRCUIT_BREAKER",
    "TOOL_METADATA",
    "TOOL_SCHEMAS",
    "unquote",
    "urlparse",
    "vision_analyze",
    "vision_ocr",
    "WEB_APPS",
    "writing_tools",
    "ZoneInfo",
]

_recreated: dict[str, _types.FunctionType] = {}
for _mod in _DOMAIN_MODULES:
    for _name, _obj in vars(_mod).items():
        if _name.startswith("__") or _name in _recreated:
            continue
        if isinstance(_obj, _types.FunctionType) and _obj.__module__ == _mod.__name__:
            _nf = _types.FunctionType(
                _obj.__code__, globals(), _obj.__name__, _obj.__defaults__, _obj.__closure__
            )
            _nf.__kwdefaults__ = _obj.__kwdefaults__
            _nf.__annotations__ = _obj.__annotations__
            _nf.__dict__.update(_obj.__dict__)
            _nf.__qualname__ = _obj.__qualname__
            _nf.__doc__ = _obj.__doc__
            _nf.__module__ = __name__
            _recreated[_name] = _nf
globals().update(_recreated)


# Classes: re-create with this package's globals as well (their methods
# resolve the same patchable names — e.g. AppNapController checks
# _broker_owned_system_executor_available). Only plain classes are
# re-created; anything with a custom metaclass keeps its original class.
def _recreate_function(_obj: _types.FunctionType) -> _types.FunctionType:
    _nf = _types.FunctionType(
        _obj.__code__, globals(), _obj.__name__, _obj.__defaults__, _obj.__closure__
    )
    _nf.__kwdefaults__ = _obj.__kwdefaults__
    _nf.__annotations__ = _obj.__annotations__
    _nf.__dict__.update(_obj.__dict__)
    _nf.__qualname__ = _obj.__qualname__
    _nf.__doc__ = _obj.__doc__
    _nf.__module__ = __name__
    return _nf


_recreated_classes: dict[str, type] = {}
for _mod in _DOMAIN_MODULES:
    for _name, _obj in vars(_mod).items():
        if _name.startswith("__") or _name in _recreated_classes:
            continue
        if isinstance(_obj, type) and _obj.__module__ == _mod.__name__ and type(_obj) is type:
            _ns: dict[str, object] = {}
            for _k, _v in vars(_obj).items():
                if _k in ("__dict__", "__weakref__"):
                    continue
                if isinstance(_v, _types.FunctionType):
                    _ns[_k] = _recreate_function(_v)
                elif isinstance(_v, (classmethod, staticmethod)):
                    if isinstance(_v.__func__, _types.FunctionType):
                        _ns[_k] = type(_v)(_recreate_function(_v.__func__))
                elif isinstance(_v, property):
                    _ns[_k] = property(
                        _recreate_function(_v.fget)
                        if isinstance(_v.fget, _types.FunctionType)
                        else None,
                        _recreate_function(_v.fset)
                        if isinstance(_v.fset, _types.FunctionType)
                        else None,
                        _recreate_function(_v.fdel)
                        if isinstance(_v.fdel, _types.FunctionType)
                        else None,
                        _v.__doc__,
                    )
                else:
                    _ns[_k] = _v
            _new_cls = type(_name, _obj.__bases__, _ns)
            # Zero-arg super() reads the __class__ closure cell, which
            # still points at the original class; re-point it at the
            # re-created class or super() raises TypeError.
            for _k, _v in list(vars(_new_cls).items()):
                _fn = getattr(_v, "__func__", _v)
                if isinstance(_fn, _types.FunctionType) and _fn.__closure__:
                    if "__class__" in _fn.__code__.co_freevars:
                        _cells = tuple(
                            _types.CellType(_new_cls) if _var == "__class__" else _cell
                            for _var, _cell in zip(
                                _fn.__code__.co_freevars, _fn.__closure__, strict=True
                            )
                        )
                        _patched = _types.FunctionType(
                            _fn.__code__,
                            globals(),
                            _fn.__name__,
                            _fn.__defaults__,
                            _cells,
                        )
                        _patched.__kwdefaults__ = _fn.__kwdefaults__
                        _patched.__annotations__ = _fn.__annotations__
                        _patched.__dict__.update(_fn.__dict__)
                        _patched.__qualname__ = _fn.__qualname__
                        _patched.__doc__ = _fn.__doc__
                        _patched.__module__ = __name__
                        _patched_obj: object = _patched
                        if isinstance(_v, (classmethod, staticmethod)):
                            _patched_obj = type(_v)(_patched)
                        setattr(_new_cls, _k, _patched_obj)
            _recreated_classes[_name] = _new_cls
globals().update(_recreated_classes)

# Module-level instances of re-created classes (e.g. app_nap_controller):
# rebind to the re-created class when a fresh instance is state-identical,
# so their methods resolve this namespace too.
for _name, _obj in list(globals().items()):
    if type(_obj) in _recreated_classes.values():
        try:
            _fresh = type(_obj)()
        except Exception:  # noqa: S112  # Intentional: a class whose constructor needs arguments keeps its domain-module instance; rebinding is best-effort.
            continue
        if _fresh.__dict__ == _obj.__dict__:
            globals()[_name] = _fresh
del _recreated_classes

# Dispatch maps must point at the re-created functions so that
# ``tools._APPROVAL_TOOL_MAP["write_file"] is tools.write_file`` holds.
_AUTO_TOOL_MAP: dict[str, Callable[..., Any]] = globals().get("_AUTO_TOOL_MAP", {})
_APPROVAL_TOOL_MAP: dict[str, Callable[..., Any]] = globals().get("_APPROVAL_TOOL_MAP", {})
for _map_name in ("_AUTO_TOOL_MAP", "_APPROVAL_TOOL_MAP"):
    _tool_map = globals().get(_map_name)
    if isinstance(_tool_map, dict):
        for _tool_name, _fn in list(_tool_map.items()):
            if isinstance(_fn, _types.FunctionType) and _fn.__name__ in _recreated:
                _tool_map[_tool_name] = _recreated[_fn.__name__]
del _mod, _name, _obj, _nf, _tool_map, _tool_name, _fn, _map_name

# Name-collision repair: importing the split submodule celina_pkg.tools.memory
# rebinds this package's ``memory`` attribute to the split module, but the
# monolith namespace (and the functions re-created above) mean
# ``celina_pkg.memory`` — the memory store — by that name. Restore it; the
# split module stays reachable as celina_pkg.tools.memory via sys.modules.
from celina_pkg import memory as _celina_memory  # noqa: E402

globals()["memory"] = _celina_memory
del _celina_memory
