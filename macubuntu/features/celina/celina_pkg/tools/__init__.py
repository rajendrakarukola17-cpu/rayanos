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

ApprovalCallback: TypeAlias = Callable[[str, str], bool]
StatusCallback: TypeAlias = Callable[[str], None]
PrivacyConsentCallback: TypeAlias = privacy.PrivacyConsentCallback
TaskGlowCallback: TypeAlias = Callable[[bool], None]


def _resolve_search_base(directory: str) -> Path:
    """Resolve a search root using Celina's configured home directory.

    ``config.HOME`` can intentionally differ from the process ``HOME`` (for
    example in the isolated test harness and managed profiles).  Expanding
    ``~`` through ``Path.expanduser`` would then validate one directory while
    searching another, so the application default must use the configured
    root explicitly.
    """
    raw = str(directory)
    if raw == "~":
        return config.HOME.resolve()
    return Path(raw).expanduser().resolve()


def search_files(query: str, directory: str = "~", extension: str = "") -> str:
    """Ultra-fast file search inside $HOME (<50ms via fd-find/fd, with bounded os.walk fallback)."""
    needle = query.strip()
    ext = extension.strip().lstrip(".")
    if not needle and not ext:
        return "Please provide a filename query or extension."
    try:
        base = _resolve_search_base(directory)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base) or not base.exists():
        return "Error: Search directory must exist inside your home folder."

    # Prefer Rust fd-find (0 MB idle RAM, blazing fast)
    fd_bin = shutil.which("fdfind") or shutil.which("fd")
    if fd_bin:
        cmd = [fd_bin, "--type", "f", "--max-results", "30", "--ignore-case"]
        if ext:
            cmd.extend(["--extension", ext])
        cmd.extend(["--", needle or ".", str(base)])
        res = run_capture(cmd, timeout=5)
        filtered = [ln for ln in res.splitlines() if ln and not _is_sensitive_path(Path(ln))]
        return "\n".join(filtered) if filtered else f"No files matching '{query}' found in {base}."

    # Portable Python fallback
    low_needle = needle.lower()
    low_ext = f".{ext.lower()}" if ext else ""
    matches: list[str] = []
    visited = 0
    for root, dirs, files in os.walk(base):
        visited += 1
        if visited > 3000:
            break
        dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS and not d.startswith(".")]
        for fname in files:
            low_f = fname.lower()
            if low_ext and not low_f.endswith(low_ext):
                continue
            if not low_needle or low_needle in low_f:
                full = Path(root) / fname
                if not _is_sensitive_path(full):
                    matches.append(str(full))
                    if len(matches) >= 30:
                        return "\n".join(matches) + "\n...(capped at 30 results)"
    return "\n".join(matches) if matches else f"No files matching '{query}' found in {base}."


def search_in_files(text: str, directory: str = "~") -> str:
    """Fast content grep across text/code files inside $HOME (uses ripgrep when installed)."""
    needle = text.strip()
    if not needle:
        return "Provide text to search for."
    try:
        base = _resolve_search_base(directory)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base) or not base.exists():
        return "Error: Search directory must exist inside your home folder."

    if shutil.which("rg"):
        cmd = [
            "rg",
            "--no-heading",
            "--line-number",
            "--ignore-case",
            "--fixed-strings",
            "--max-count",
            "3",
            "--max-filesize",
            "2M",
        ]
        cmd.extend(_rg_sensitive_globs())
        cmd.extend([needle, str(base)])
        out = run_capture(cmd, timeout=6)
        out = _filter_rg_output(out)
        lines = [ln for ln in out.splitlines() if ln][:25]
        return "\n".join(lines) if lines else f"No matches for '{needle}' in {base}."

    # Bounded Python fallback
    hits: list[str] = []
    low_q = needle.lower()
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS and not d.startswith(".")]
        for fname in files:
            fpath = Path(root) / fname
            if _is_sensitive_path(fpath) or fpath.suffix.lower() in {
                ".png",
                ".jpg",
                ".pdf",
                ".zip",
                ".onnx",
            }:
                continue
            try:
                if fpath.stat().st_size > 512_000:
                    continue
                for idx, line in enumerate(
                    fpath.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
                ):
                    if low_q in line.lower():
                        hits.append(f"{fpath}:{idx}: {line.strip()[:120]}")
                        if len(hits) >= 25:
                            return "\n".join(hits) + "\n...(capped at 25 matches)"
                        break
            except OSError:
                continue
    return "\n".join(hits) if hits else f"No matches for '{needle}' in {base}."


def read_file(path: str, max_chars: int = 3500) -> str:
    """Reads plain text or routes Office/PDF files through documents.read_document."""
    # Issue #40: pathlib raises ValueError("embedded null byte") from the
    # underlying os call, so a malformed argument escaped as an unhandled
    # exception while every other path refusal in this module returns a string
    # beginning "Error:". write_file already had this guard; the rest did not.
    if "\x00" in str(path):
        return "Error: Invalid path (contains a NUL byte)."
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: Invalid path: {exc}"
    if target.suffix.lower() in {".docx", ".odt", ".xlsx", ".pptx", ".pdf"}:
        return documents.read_document(str(target), max_chars=max_chars)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    if not _is_within_home(target):
        return "Error: Read access is limited to files inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Access to sensitive credential/key files is blocked."
    if not target.is_file():
        return f"Error: File not found: {target}"
    try:
        cap = max(200, min(8000, int(max_chars)))
        text = target.read_text(encoding="utf-8", errors="replace")
        return text[:cap] + (f"\n...[truncated at {cap} chars]" if len(text) > cap else "")
    except Exception as exc:
        return f"Error reading file: {exc}"


def list_files(path: str, pattern: str = "*") -> str:
    """List directory contents inside $HOME with bounded results (ReAct explorer).

    Returns directory entries as 'name/' for directories, 'name' for files.
    Capped at 100 entries. Respects hard_blocked_paths and never_exposed_paths.
    """
    try:
        base = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base):
        return "Error: Listing is limited to directories inside your home folder."
    if _is_sensitive_path(base):
        return "Error: Access to sensitive credential/key directories is blocked."
    if not base.is_dir():
        return f"Error: Not a directory: {base}"
    try:
        import fnmatch

        entries: list[str] = []
        count = 0
        for child in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if _is_sensitive_path(child):
                continue
            if not fnmatch.fnmatch(child.name, pattern):
                continue
            prefix = "/" if child.is_dir() else ""
            entries.append(child.name + prefix)
            count += 1
            if count >= 100:
                entries.append("...[capped at 100 entries]")
                break
        if not entries:
            return f"No entries matching '{pattern}' in {base}."
        return "\n".join(entries)
    except Exception as exc:
        return f"Error listing directory: {exc}"


def read_function_signatures(file: str) -> str:
    """Extract function/class signatures from a Python file via AST (~5% of file size).

    Returns 'def name(args)' / 'class Name:' lines only — ideal for ReAct navigation
    without dumping the whole file. Respects hard_blocked_paths.
    """
    try:
        target = Path(file).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(target):
        return "Error: Access is limited to files inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Access to sensitive credential/key files is blocked."
    if not target.is_file():
        return f"Error: File not found: {target}"
    if target.suffix.lower() != ".py":
        return "Error: Only .py files are supported for signature extraction."
    # Cap file size to prevent OOM on multi-GB files (P0 hardening, audit item 9).
    try:
        fsize = target.stat().st_size
    except OSError:
        return f"Error: Cannot stat file: {target}"
    if fsize > _MAX_EDIT_FILE_BYTES:
        return (
            f"Error: File too large for signature extraction ({fsize / 1024 / 1024:.1f} MB > "
            f"{_MAX_EDIT_FILE_BYTES / 1024 / 1024:.0f} MB cap)."
        )
    try:
        import ast as _ast

        src = target.read_text(encoding="utf-8", errors="replace")
        tree = _ast.parse(src)
        lines: list[str] = []
        for node in tree.body:
            if isinstance(node, _ast.FunctionDef):
                args = ", ".join(a.arg for a in node.args.args)
                ret = (
                    f" -> {node.returns.id}"
                    if node.returns and isinstance(node.returns, _ast.Name)
                    else ""
                )
                lines.append(f"def {node.name}({args}){ret}")
            elif isinstance(node, _ast.ClassDef):
                bases = ", ".join(b.id if isinstance(b, _ast.Name) else str(b) for b in node.bases)
                lines.append(f"class {node.name}({bases})")
        if not lines:
            return f"No functions or classes found in {target.name}."
        return "\n".join(lines)
    except SyntaxError as exc:
        return f"Error parsing Python file: {exc}"
    except Exception as exc:
        return f"Error reading signatures: {exc}"


def read_lines(file: str, start: int = 1, end: int = 60) -> str:
    """Read a bounded slice of lines from a text file inside $HOME.

    Default 60 lines. Max 120 lines per call. Enforces hard_blocked_paths and
    never_exposed_paths. ReAct-friendly: never dumps whole files.
    """
    try:
        target = Path(file).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(target):
        return "Error: Read access is limited to files inside your home directory."
    if _is_sensitive_path(target):
        return "Error: Access to sensitive credential/key files is blocked."
    if not target.is_file():
        return f"Error: File not found: {target}"
    # Cap file size to prevent OOM on multi-GB files (P0 hardening, audit item 9).
    try:
        fsize = target.stat().st_size
    except OSError:
        return f"Error: Cannot stat file: {target}"
    if fsize > _MAX_EDIT_FILE_BYTES:
        return (
            f"Error: File too large for bounded line read ({fsize / 1024 / 1024:.1f} MB > "
            f"{_MAX_EDIT_FILE_BYTES / 1024 / 1024:.0f} MB cap). "
            "Use a line-range tool on a smaller segment."
        )
    try:
        s = max(1, int(start))
        e = max(s, min(int(end), s + 119))  # cap at 120 lines total
        text = target.read_text(encoding="utf-8", errors="replace")
        all_lines = text.splitlines()
        total = len(all_lines)
        if s > total:
            return f"Error: start line {s} exceeds file length ({total} lines)."
        selected = all_lines[s - 1 : e]
        numbered = [f"{i + s:4d}  {line}" for i, line in enumerate(selected)]
        truncated_note = ""
        if e < total:
            truncated_note = f"\n...[{total - e} more lines, use read_lines with higher start]"
        return "\n".join(numbered) + truncated_note
    except Exception as exc:
        return f"Error reading lines: {exc}"


def grep_code(pattern: str, path: str = "~", file_glob: str = "*.py") -> str:
    """Grep for a code pattern inside text files under $HOME (ReAct explorer).

    Uses ripgrep when available, bounded Python fallback. Capped at 50 matches.
    Respects hard_blocked_paths and never_exposed_paths.
    """
    needle = pattern.strip()
    if not needle:
        return "Provide a pattern to search for."
    try:
        base = _resolve_search_base(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(base) or not base.exists():
        return "Error: Search directory must exist inside your home folder."
    try:
        if shutil.which("rg"):
            cmd = [
                "rg",
                "--no-heading",
                "--line-number",
                "--max-count",
                "50",
                "--max-filesize",
                "1M",
                "--glob",
                file_glob,
            ]
            cmd.extend(_rg_sensitive_globs())
            cmd.extend([needle, str(base)])
            out = run_capture(cmd, timeout=8)
            out = _filter_rg_output(out)
            lines = [ln for ln in out.splitlines() if ln][:50]
            return "\n".join(lines) if lines else f"No matches for '{needle}' in {base}."
        # Python fallback
        import fnmatch as _fnmatch

        low_q = needle.lower()
        hits: list[str] = []
        count = 0
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS and not d.startswith(".")]
            for fname in files:
                if not _fnmatch.fnmatch(fname, file_glob):
                    continue
                fpath = Path(root) / fname
                if _is_sensitive_path(fpath):
                    continue
                try:
                    if fpath.stat().st_size > 1_000_000:
                        continue
                    for idx, line in enumerate(
                        fpath.read_text(encoding="utf-8", errors="ignore").splitlines(),
                        1,
                    ):
                        if low_q in line.lower():
                            hits.append(f"{fpath}:{idx}: {line.strip()[:140]}")
                            count += 1
                            if count >= 50:
                                return "\n".join(hits) + "\n...(capped at 50 matches)"
                                break
                except OSError:
                    continue
        return "\n".join(hits) if hits else f"No matches for '{needle}' in {base}."
    except Exception as exc:
        return f"Error searching code: {exc}"


class _DDGParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._cur_title = ""
        self._cur_href = ""
        self._cur_snippet = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title = True
            self._cur_title = ""
            raw_href = attr_map.get("href") or ""
            if "uddg=" in raw_href:
                qs = parse_qs(urlparse(raw_href).query)
                uddg_vals = qs.get("uddg", [raw_href])
                self._cur_href = unquote(str(uddg_vals[0]) if uddg_vals else raw_href)
            else:
                self._cur_href = raw_href
        elif tag in {"a", "div", "span"} and "result__snippet" in cls:
            self._in_snippet = True
            self._cur_snippet = ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
            self.results.append(
                {"title": self._cur_title.strip(), "url": self._cur_href.strip(), "snippet": ""},
            )
        elif self._in_snippet and tag in {"a", "div", "span"}:
            self._in_snippet = False
            if self.results:
                self.results[-1]["snippet"] = self._cur_snippet.strip()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._cur_title += data
        elif self._in_snippet:
            self._cur_snippet += data


class _PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self.chunks.append(text)


_BROWSER_UA = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:136.0) Gecko/20100101 Firefox/136.0"


def _search_ddg_html(q: str) -> list[dict[str, str]]:
    headers = {
        "User-Agent": _BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    }
    for endpoint in ("https://html.duckduckgo.com/html/", "https://lite.duckduckgo.com/lite/"):
        try:
            url_with_q = f"{endpoint}?q={quote(q)}"
            resp = net_policy.safe_get(
                url_with_q,
                allow_redirects=False,
                max_bytes=500_000,
                timeout=(5.0, 8.0),
                allowed_content_types={"text/html", "application/xhtml+xml"},
                headers=headers,
            )
            body = resp.text or ""
            low = body.lower()
            if (
                resp.status_code != 200
                or "anomaly-modal" in low
                or "challenge-form" in low
                or "botnet" in low
            ):
                continue
            parser = _DDGParser()
            parser.feed(body)
            top = [r for r in parser.results if r.get("title")][:5]
            if top:
                return top
        except Exception:  # noqa: S112  # Intentional: catch-and-continue for optional dependency; failure is non-fatal
            continue
    return []


def _search_fallback_apis(q: str) -> list[dict[str, str]]:
    """Zero-key fallbacks (Wikipedia Opensearch + HN Algolia) via centralized SSRF-safe net_policy."""
    headers = {"User-Agent": _BROWSER_UA, "Accept": "application/json"}
    results: list[dict[str, str]] = []
    # 1. Wikipedia Opensearch
    try:
        wiki_url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={quote(q)}&limit=3&namespace=0&format=json"
        r = net_policy.safe_get(
            wiki_url,
            allow_redirects=False,
            max_bytes=250_000,
            timeout=(4.0, 6.0),
            allowed_content_types={"application/json"},
            headers=headers,
        )
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and len(data) >= 4:
                titles, descs, urls = data[1], data[2], data[3]
                for title, desc, url in zip(titles, descs, urls, strict=False):  # noqa: B905  # zip of JSON array slices may differ in length; intentional non-strict zip
                    results.append(
                        {
                            "title": f"{title} (Wikipedia)",
                            "url": str(url),
                            "snippet": str(desc or ""),
                        }
                    )
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass

    # 2. HackerNews Algolia
    try:
        hn_url = f"https://hn.algolia.com/api/v1/search?query={quote(q)}&hitsPerPage=3&tags=story"
        r = net_policy.safe_get(
            hn_url,
            allow_redirects=False,
            max_bytes=250_000,
            timeout=(4.0, 6.0),
            allowed_content_types={"application/json"},
            headers=headers,
        )
        if r.status_code == 200:
            for hit in (r.json().get("hits") or [])[:3]:
                title = (hit.get("title") or "").strip()
                url = (
                    hit.get("url")
                    or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}"
                ).strip()
                if title:
                    results.append(
                        {
                            "title": title,
                            "url": url,
                            "snippet": f"HN discussion ({hit.get('points', 0)} pts, {hit.get('num_comments', 0)} comments)",
                        },
                    )
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass
    return results[:5]


def web_search(query: str) -> str:
    q = query.strip()
    if not q:
        return "Provide a search query."
    net_policy.check_web_comms_allowed("web_search", q)
    sc = cache.get_cache()
    hit = sc.get("web_search", q)
    if hit is not None:
        return hit[0]  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    try:
        top = _search_ddg_html(q)
        if not top:
            top = _search_fallback_apis(q)
        if not top:
            return f"No web results found for '{q}'."
        result = "\n".join(
            f"{idx}. {r['title']}\n   URL: {r['url']}\n   {r['snippet']}"
            for idx, r in enumerate(top, 1)
        )
        sc.set("web_search", q, result)
        return result
    except Exception as exc:
        return f"Web search failed: {exc}"


@tool(name="fetch_webpage", tier=1, domain="web_comms", opt_in=True)
def fetch_webpage(url: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Fetches a public HTTPS webpage strictly via centralized net_policy (opt-in web_comms + anti-SSRF)."""
    net_policy.check_web_comms_allowed("fetch_webpage", url)
    try:
        net_policy.validate_public_url(url, resolver=resolver)
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    sc = cache.get_cache()
    hit = sc.get("fetch_webpage", url)
    if hit is not None:
        return hit[0]  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=True,
            max_redirects=3,
            max_bytes=512_000,
            timeout=(5.0, 10.0),
            allowed_content_types={
                "text/html",
                "text/plain",
                "application/xhtml+xml",
                "application/json",
                "text/markdown",
            },
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code >= 400:
            return f"Failed to fetch webpage: HTTP {resp.status_code}"
        parser = _PlainTextParser()
        parser.feed(resp.text[:150000])
        text = " ".join(parser.chunks)
        result = text[:3500] + ("...[truncated]" if len(text) > 3500 else "")
        sc.set("fetch_webpage", url, result)
        return result
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception as exc:
        return f"Failed to fetch webpage: {exc}"


@tool(name="fetch_url_text", tier=1, domain="web_comms", opt_in=True)
def fetch_url_text(url: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches cleaned plain text from a public HTTPS URL via net_policy."""
    net_policy.check_web_comms_allowed("fetch_url_text", url)
    return fetch_webpage(url, resolver=resolver)  # type: ignore[no-any-return]  # returns Any from external API; cast at call site


@tool(name="get_weather", tier=1, domain="web_comms", opt_in=True)
def get_weather(city: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches live weather conditions for a city over HTTPS."""
    clean_city = (city or "").strip()
    if not clean_city:
        return "Provide a city name for weather lookup."
    url = f"https://wttr.in/{quote(clean_city)}?format=j1"
    net_policy.check_web_comms_allowed("get_weather", url)
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=False,
            max_bytes=256_000,
            timeout=(5.0, 10.0),
            allowed_content_types={"application/json", "text/plain"},
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code >= 400:
            return f"Weather lookup failed: HTTP {resp.status_code}"
        data = resp.json()
        cur = (data.get("current_condition") or [{}])[0]
        temp_c = cur.get("temp_C", "?")
        feels_c = cur.get("FeelsLikeC", temp_c)
        hum = cur.get("humidity", "?")
        wind = cur.get("windspeedKmph", "?")
        desc_list = cur.get("weatherDesc") or [{}]
        desc = (
            desc_list[0].get("value", "Unknown")
            if isinstance(desc_list[0], dict)
            else str(desc_list[0])
        )
        return f"Weather in {clean_city}: {desc}, {temp_c}°C (feels like {feels_c}°C), humidity {hum}%, wind {wind} km/h."
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception as exc:
        return f"Weather lookup failed: {exc}"


@tool(name="get_news_headlines", tier=1, domain="web_comms", opt_in=True)
def get_news_headlines(topic: str = "world", resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches top recent news headlines for a topic over HTTPS RSS."""
    clean_topic = (topic or "world").strip() or "world"
    url = f"https://news.google.com/rss/search?q={quote(clean_topic)}&hl=en-US&gl=US&ceid=US:en"
    net_policy.check_web_comms_allowed("get_news_headlines", url)
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=True,
            max_redirects=2,
            max_bytes=512_000,
            timeout=(5.0, 10.0),
            allowed_content_types={
                "application/rss+xml",
                "application/xml",
                "text/xml",
                "text/html",
            },
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code >= 400:
            return f"News lookup failed: HTTP {resp.status_code}"
        root = ET.fromstring(resp.text)
        items = root.findall(".//item")[:5]
        if not items:
            return f"No news headlines found for '{clean_topic}'."
        lines = [f"Top headlines for '{clean_topic}':"]
        for idx, item in enumerate(items, 1):
            title = (item.findtext("title") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            lines.append(f"{idx}. {title}" + (f" ({pub})" if pub else ""))
        return "\n".join(lines)
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception as exc:
        return f"News lookup failed: {exc}"


_CITY_TIMEZONE_MAP: dict[str, str] = {
    "hyderabad": "Asia/Kolkata",
    "bengaluru": "Asia/Kolkata",
    "bangalore": "Asia/Kolkata",
    "mumbai": "Asia/Kolkata",
    "delhi": "Asia/Kolkata",
    "kolkata": "Asia/Kolkata",
    "chennai": "Asia/Kolkata",
    "london": "Europe/London",
    "new york": "America/New_York",
    "san francisco": "America/Los_Angeles",
    "los angeles": "America/Los_Angeles",
    "tokyo": "Asia/Tokyo",
    "singapore": "Asia/Singapore",
    "sydney": "Australia/Sydney",
    "paris": "Europe/Paris",
    "berlin": "Europe/Berlin",
    "dubai": "Asia/Dubai",
    "utc": "UTC",
}


@tool(name="get_current_time_zone", tier=1, domain="web_comms", opt_in=True)
def get_current_time_zone(city: str, resolver: net_policy.ResolverFn | None = None) -> str:
    """Opt-in live-data tool: fetches live current time & time zone details for a city/IANA zone."""
    clean_city = (city or "").strip()
    if not clean_city:
        return "Provide a city or IANA timezone name (e.g. 'Tokyo' or 'Asia/Kolkata')."
    tz_name = _CITY_TIMEZONE_MAP.get(clean_city.lower(), clean_city)
    url = f"https://timeapi.io/api/time/current/zone?timeZone={quote(tz_name)}"
    net_policy.check_web_comms_allowed("get_current_time_zone", url)
    try:
        resp = net_policy.safe_get(
            url,
            allow_redirects=False,
            max_bytes=64_000,
            timeout=(5.0, 10.0),
            allowed_content_types={"application/json", "text/plain"},
            headers={"User-Agent": _BROWSER_UA},
            resolver=resolver,
        )
        if resp.status_code < 400:
            data = resp.json()
            dt_str = (
                data.get("dateTime") or f"{data.get('date', '')} {data.get('time', '')}".strip()
            )
            resolved_tz = data.get("timeZone") or tz_name
            return f"Current time in {clean_city} ({resolved_tz}): {dt_str}"
    except net_policy.URLPolicyError as exc:
        return f"Blocked by network policy: {exc}"
    except Exception:  # noqa: S110  # Intentional: catch-and-swallow for optional dependency; failure is non-fatal
        pass
    try:
        now = datetime.datetime.now(ZoneInfo(tz_name))
        return f"Current time in {clean_city} ({tz_name}): {now.strftime('%Y-%m-%d %H:%M:%S %Z (UTC%z)')}"
    except Exception as exc:
        return f"Time zone lookup failed for '{clean_city}': {exc}"


def _cached_read_document(path: str, max_chars: int = 4000) -> str:
    fp = cache.file_fingerprint(path)
    key = f"{Path(path).expanduser().resolve()}:{fp}:{max_chars}"
    sc = cache.get_cache()
    if fp != "missing":
        hit = sc.get("document", key)
        if hit is not None:
            return hit[0]  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    res = documents.read_document(path, max_chars=max_chars)
    if fp != "missing":
        sc.set("document", key, res)
    return res  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def cache_status() -> str:
    return cache.get_cache().format_stats()  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def clear_cache() -> str:
    cache.get_cache().clear()
    return "Smart cache cleared and compacted (0 KB)."


def mcp_list_servers() -> str:
    return mcp_client.get_mcp().list_servers()  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def mcp_list_tools(server_name: str) -> str:
    return mcp_client.get_mcp().list_tools(server_name)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def mcp_call_tool(
    server_name: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    return mcp_client.get_mcp().call_tool(  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        server_name=server_name,
        tool_name=tool_name,
        arguments=arguments,
        approval_cb=approval_cb,
    )


def remember_fact(key: str, value: str) -> str:
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    memory.get_db().set_fact(key, value)
    return f"Saved to long-term memory: {key.strip()} = {value.strip()}"


def link_knowledge(
    subject: str = "",
    predicate: str = "",
    obj: str = "",
    query_entity: str = "",
) -> str:
    """Adds a Semantic Knowledge Graph triple (Subject -> Predicate -> Object) or queries 2-hop links."""
    read_only_query = bool(
        query_entity.strip() and not (subject.strip() and predicate.strip() and obj.strip())
    )
    if not read_only_query and not _broker_owned_system_executor_available():
        return _system_executor_denied()
    db = memory.get_db()
    if read_only_query:
        links = db.query_knowledge_graph(query_entity.strip(), hops=2, limit=12, cloud_only=False)
        if not links:
            return f"No Knowledge Graph links found for '{query_entity.strip()}'."
        lines = [
            f"- [hop {r['hop']}] {r['subject']} --[{r['predicate']}]--> {r['object']}"
            for r in links
        ]
        return f"Knowledge Graph links for '{query_entity.strip()}':\n" + "\n".join(lines)

    if not (subject.strip() and predicate.strip() and obj.strip()):
        return "Error: Provide subject, predicate, and obj to add a link, or query_entity to inspect the graph."
    res = db.add_knowledge_triple(subject, predicate, obj)
    return f"Saved Knowledge Graph link: {res['subject']} --[{res['predicate']}]--> {res['object']}"


def manage_goal(
    action: str = "upsert",
    goal_id: str = "",
    title: str = "",
    status: str = "active",
    sub_tasks: list[str] | None = None,
    deadline: str = "",
) -> str:
    """Creates, updates, lists, or completes persistent multi-step goals across sessions."""
    act = (action or "upsert").strip().lower()
    if act != "list" and not _broker_owned_system_executor_available():
        return _system_executor_denied()
    db = memory.get_db()
    if act == "list":
        goals = db.list_goals(status=status or "active", limit=10, cloud_only=False)
        if not goals:
            return f"No goals found (status={status or 'active'})."
        lines = []
        for g in goals:
            due = f" | due {g['deadline']}" if g["deadline"] else ""
            subs = f"\n  sub-tasks: {', '.join(g['sub_tasks'])}" if g["sub_tasks"] else ""
            lines.append(f"- [{g['status'].upper()}] {g['goal_id']}: {g['title']}{due}{subs}")
        return "Persistent Goals:\n" + "\n".join(lines)

    if act == "complete":
        gid = goal_id.strip() or title.strip()
        if not gid:
            return "Error: Provide goal_id or title to mark completed."
        g = db.upsert_goal(goal_id=gid, title=title or gid, status="completed")
        return f"✅ Marked goal '{g['goal_id']}' ({g['title']}) as COMPLETED."

    if not (title.strip() or goal_id.strip()):
        return "Error: Provide a goal title or goal_id."
    g = db.upsert_goal(
        goal_id=goal_id or title,
        title=title or goal_id,
        status=status or "active",
        sub_tasks=sub_tasks,
        deadline=deadline,
    )
    return (
        f"🎯 Goal saved: [{g['status'].upper()}] {g['goal_id']} — {g['title']}"
        + (f" (due {g['deadline']})" if g["deadline"] else "")
        + (f" [{len(g['sub_tasks'])} sub-task(s)]" if g["sub_tasks"] else "")
    )


def search_memory(query: str) -> str:
    db = memory.get_db()
    recalled_facts, recalled_eps = db.recall_relevant(
        query, max_facts=6, max_episodes=4, cloud_only=False
    )
    kg_hits = db.recall_knowledge_triples(query, limit=6, cloud_only=False)
    history = db.search_history(query, limit=6)
    parts: list[str] = []
    if recalled_facts:
        parts.append(
            "Matching facts (FTS5 BM25):\n" + "\n".join(f"- {k}: {v}" for k, v in recalled_facts)
        )
    if kg_hits:
        parts.append("Matching Knowledge Graph links:\n" + "\n".join(f"- {k}" for k in kg_hits))
    if recalled_eps:
        parts.append("Matching past episodes:\n" + "\n".join(f"- {ep}" for ep in recalled_eps))
    if history:
        parts.append(
            "Matching recent history:\n"
            + "\n".join(f"[{h['time']}] {h['role']}: {h['content'][:160]}" for h in history),
        )
    return "\n\n".join(parts) if parts else f"No memory entries found matching '{query}'."


# ============================================================================
# Tier 2: Approval-Gated Full Control (Files, Apps, Messaging, Sandboxed Shell, IoT)
# ============================================================================


def is_catastrophic_command(command: str) -> bool:
    return any(pat.search(command) for pat in _CATASTROPHIC_SHELL_PATTERNS)


def _build_bwrap_command(
    cmd: str,
    *,
    allow_network: bool = False,
    work_dir: Path | None = None,
) -> list[str]:
    """Capability-Based Bubblewrap Sandbox (Phase 5 Item 11):
    - Read-only root filesystem (`--ro-bind / /`)
    - NO full `$HOME` read-write bind! Mounts ONLY an isolated writable `/work` directory
      (or explicitly scoped work_dir) while masking `$HOME` with empty tmpfs so browser
      profiles, keyrings, `.ssh`, `.gnupg`, `.aws`, `.kube`, `.config/celina`, `.netrc`,
      `.git-credentials`, and `.password-store` are completely unreachable!
    - Network disabled by default (`--unshare-net` unless explicitly allowed)
    - Isolated PID, IPC, UTS namespaces (`--unshare-pid --unshare-ipc --unshare-uts`)
    - Cleared environment (`--clearenv`) with NO API keys, NO host D-Bus, NO session sockets
    - Resource limits via ulimit (CPU 15s, file size 32MB, max processes 64)
    """
    scoped_work = (work_dir or Path(tempfile.gettempdir())).resolve()
    home_resolved = config.HOME.resolve()
    bwrap_args = [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--tmpfs",
        str(home_resolved),
        "--tmpfs",
        "/tmp",  # nosec B108 — bwrap sandbox tmpfs mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
        "--tmpfs",
        "/run",
        "--bind",
        str(scoped_work),
        "/work",
        "--chdir",
        "/work",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--die-with-parent",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/local/bin:/usr/bin:/bin",
        "--setenv",
        "HOME",
        "/work",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "TERM",
        "xterm",
    ]
    if not allow_network:
        bwrap_args.append("--unshare-net")

    wrapped = f"ulimit -t 15 -f 65536 -u 64 2>/dev/null || true; {cmd}"
    bwrap_args.extend(["bash", "-c", wrapped])
    return bwrap_args


_BWRAP_AVAILABLE: bool | None = None


def _can_use_bwrap() -> bool:
    """Runtime probe for Ubuntu 24.04/26.04 AppArmor unprivileged userns & symlinked mount restrictions.
    Probes the actual tmpfs/namespace configuration so runtime EPERM or mount errors are caught upfront.
    """
    global _BWRAP_AVAILABLE
    if _BWRAP_AVAILABLE is not None:
        return _BWRAP_AVAILABLE
    if not shutil.which("bwrap"):
        _BWRAP_AVAILABLE = False
        return False
    try:
        home_resolved = config.HOME.resolve()
        probe = subprocess.run(  # noqa: S603  # shell=False; bwrap is allowlisted sandbox utility; validated via shutil.which
            [  # noqa: S607  # Intentional: executable validated via shutil.which before subprocess call
                "bwrap",
                "--ro-bind",
                "/",
                "/",
                "--tmpfs",
                str(home_resolved),
                "--tmpfs",
                "/tmp",  # nosec B108 — bwrap sandbox tmpfs mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--unshare-pid",
                "--unshare-ipc",
                "--unshare-uts",
                "--unshare-net",
                "true",
            ],
            capture_output=True,
            timeout=3,
        )
        _BWRAP_AVAILABLE = probe.returncode == 0
    except Exception:
        _BWRAP_AVAILABLE = False
    return _BWRAP_AVAILABLE


def run_shell_command(
    command: str,
    sandbox: bool = True,
    allow_network: bool = False,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Runs a shell command with exact argument-bound approval and capability-based Bubblewrap
    sandboxing. If bwrap is unavailable when sandbox=True, NEVER silently executes unsandboxed:
    displays a prominent UNSANDBOXED HOST SHELL warning and requires an explicit second
    confirmation bound to the exact unsandboxed host execution mode!
    """
    cmd = command.strip()
    if not cmd:
        return "Error: Empty command."
    if is_catastrophic_command(cmd):
        return "Blocked: Command matched catastrophic safety denylist."
    if approval_cb is None:
        return "Denied: Shell commands require interactive user approval."

    bwrap_ok = _can_use_bwrap() if sandbox else False
    use_bwrap = bool(sandbox and bwrap_ok)

    if use_bwrap:
        args = {"command": cmd, "mode": "bwrap_sandbox", "allow_network": bool(allow_network)}
        token, deny_err = approval.request_bound_approval(
            "run_shell_command",
            args,
            approval_cb,
            title="Approve Sandboxed Shell Command (Bubblewrap)?",
            target="bwrap(/work, no-home, no-dbus"
            + (", net-on" if allow_network else ", net-off")
            + ")",
        )
        if deny_err:
            return (
                deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
            )
        ok, err = approval.verify_and_consume(token, "run_shell_command", args)
        if not ok:
            return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        with tempfile.TemporaryDirectory(prefix="celina_sandbox_") as tmp_work:
            os.chmod(tmp_work, 0o700)
            exec_cmd = _build_bwrap_command(
                cmd, allow_network=allow_network, work_dir=Path(tmp_work)
            )
            res = command_runner.run_command(exec_cmd, timeout=20.0)
        out = (
            (res.stdout or "")
            + (
                f"\nSTDERR:\n{getattr(res, 'error', None) or res.stderr}"
                if getattr(res, "error", None) or res.stderr
                else ""
            )
        ).strip() or "(No output)"
        if len(out) > 3000:
            out = out[:3000] + "\n...[truncated]"
        if res.timed_out:
            return "Error: Sandboxed shell command timed out after 20s."
        return f"[bwrap sandbox] Exit code: {res.returncode}\n{out}"

    # Unsandboxed host shell path: prominent warning + explicit confirmation (and second confirmation if sandbox was requested!)
    if sandbox and not bwrap_ok:
        first_args = {"command": cmd, "mode": "sandbox_unavailable_ack"}
        t1, err1 = approval.request_bound_approval(
            "run_shell_command",
            first_args,
            approval_cb,
            title="WARNING: Bubblewrap Sandbox Unavailable — Run UNSANDBOXED on Host?",
            target="HOST SHELL (UNSANDBOXED)",
            extra_warning=(
                "Bubblewrap (bwrap) is unavailable or blocked by OS AppArmor userns. "
                "Continuing will run DIRECTLY ON YOUR HOST with full user permissions!"
            ),
        )
        if err1:
            return f"Refused unsandboxed fallback: {err1}"
        ok1, verr1 = approval.verify_and_consume(t1, "run_shell_command", first_args)
        if not ok1:
            return verr1  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    host_args = {"command": cmd, "mode": "unsandboxed_host_shell"}
    t2, err2 = approval.request_bound_approval(
        "run_shell_command",
        host_args,
        approval_cb,
        title="CONFIRM UNSANDBOXED HOST SHELL EXECUTION",
        target="HOST SHELL (UNSANDBOXED)",
        extra_warning="FINAL CONFIRMATION: This command runs UNSANDBOXED directly on your host OS.",
    )
    if err2:
        return err2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok2, verr2 = approval.verify_and_consume(t2, "run_shell_command", host_args)
    if not ok2:
        return verr2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    res = command_runner.run_command(["bash", "-lc", cmd], timeout=20.0)
    if res.timed_out:
        return "Error: Host shell command timed out after 20s."
    out = (
        (res.stdout or "")
        + (
            f"\nSTDERR:\n{getattr(res, 'error', None) or res.stderr}"
            if getattr(res, "error", None) or res.stderr
            else ""
        )
    ).strip() or "(No output)"
    if len(out) > 3000:
        out = out[:3000] + "\n...[truncated]"
    return f"[UNSANDBOXED HOST SHELL] Exit code: {res.returncode}\n{out}"


def run_python_sandbox(
    code: str,
    timeout: int = 5,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Self-Verifying Code Execution Sandbox for The Coder / Engineer swarm role (v4.4):
    - Runs Python snippets inside Bubblewrap (`bwrap --unshare-net --unshare-pid --ro-bind / /
      --tmpfs <HOME> --tmpfs /tmp --bind <work> /work --clearenv`) with 1..15s timeout.
    - Never exposes host files, API keys, or network.
    - On non-zero exit / Traceback, returns `Error (Python sandbox exit=N): ...` so
      router.py's Critic Verifier automatically feeds stderr back to Engineer for self-repair!
    """
    src = (code or "").strip()
    if not src:
        return "Error: Empty Python code snippet."
    if len(src) > 16384:
        return "Error: Python snippet exceeds 16 KB sandbox limit."
    if approval_cb is None:
        return "Denied: Sandboxed Python execution requires interactive user approval."

    sec = max(1, min(15, int(timeout)))
    bwrap_ok = _can_use_bwrap()
    mode = "bwrap_python_sandbox" if bwrap_ok else "isolated_python_no_bwrap"
    args = {"code": src, "timeout": sec, "mode": mode}

    if bwrap_ok:
        token, deny_err = approval.request_bound_approval(
            "run_python_sandbox",
            args,
            approval_cb,
            title=f"Approve Sandboxed Python Execution ({sec}s, no-net)?",
            target="bwrap(python3 -I, no-net, no-home)",
        )
        if deny_err:
            return (
                deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
            )
        ok, err = approval.verify_and_consume(token, "run_python_sandbox", args)
        if not ok:
            return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        with tempfile.TemporaryDirectory(prefix="celina_pysandbox_") as tmp_work:
            work_path = Path(tmp_work).resolve()
            script_file = work_path / "snippet.py"
            script_file.write_text(src + "\n", encoding="utf-8")
            home_resolved = config.HOME.resolve()
            sandbox_py = shutil.which("python3", path="/usr/bin:/bin") or "/usr/bin/python3"
            cmd = [
                "bwrap",
                "--ro-bind",
                "/",
                "/",
                "--tmpfs",
                str(home_resolved),
                "--tmpfs",
                "/tmp",  # nosec B108 — bwrap sandbox tmpfs mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--tmpfs",
                "/run",
                "--bind",
                str(work_path),
                "/tmp/work",  # nosec B108 — bwrap sandbox bind mount, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--chdir",
                "/tmp/work",  # nosec B108 — bwrap sandbox chdir target, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--dev",
                "/dev",
                "--proc",
                "/proc",
                "--unshare-net",
                "--unshare-pid",
                "--unshare-ipc",
                "--unshare-uts",
                "--die-with-parent",
                "--clearenv",
                "--setenv",
                "PATH",
                "/usr/local/bin:/usr/bin:/bin",
                "--setenv",
                "HOME",
                "/tmp/work",  # nosec B108 — bwrap sandbox env var, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
                "--setenv",
                "PYTHONDONTWRITEBYTECODE",
                "1",
                "--setenv",
                "LANG",
                "C.UTF-8",
                sandbox_py,
                "-I",
                "/tmp/work/snippet.py",  # nosec B108 — bwrap sandbox script path, not temp file creation  # noqa: S108  # Intentional: bwrap sandbox /tmp mount reference, not temp file creation
            ]
            res = command_runner.run_command(cmd, timeout=float(sec))
    else:
        # Unsandboxed fallback: two explicit confirmations (fail-closed by default,
        # requires user to opt into UNSANDBOXED host execution).
        first_args = {"command": src, "mode": "sandbox_unavailable_ack"}
        t1, err1 = approval.request_bound_approval(
            "run_python_sandbox",
            first_args,
            approval_cb,
            title="WARNING: Bubblewrap Unavailable — Run UNSANDBOXED Python on Host?",
            target="HOST PYTHON (UNSANDBOXED)",
            extra_warning=(
                "Bubblewrap (bwrap) is unavailable or blocked by OS AppArmor userns. "
                "Continuing will run Python DIRECTLY ON YOUR HOST with full user permissions!"
            ),
        )
        if err1:
            return f"Refused unsandboxed fallback: {err1}"
        ok1, verr1 = approval.verify_and_consume(t1, "run_python_sandbox", first_args)
        if not ok1:
            return verr1  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        second_args = {"command": src, "mode": "unsandboxed_host_python"}
        t2, err2 = approval.request_bound_approval(
            "run_python_sandbox",
            second_args,
            approval_cb,
            title="CONFIRM UNSANDBOXED HOST PYTHON EXECUTION",
            target="HOST PYTHON (UNSANDBOXED)",
            extra_warning="FINAL CONFIRMATION: This script runs UNSANDBOXED directly on your host OS.",
        )
        if err2:
            return err2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        ok2, verr2 = approval.verify_and_consume(t2, "run_python_sandbox", second_args)
        if not ok2:
            return verr2  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

        with tempfile.TemporaryDirectory(prefix="celina_pysandbox_") as tmp_work:
            script_file = Path(tmp_work) / "snippet.py"
            script_file.write_text(src + "\n", encoding="utf-8")
            clean_env = {
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "HOME": str(tmp_work),
                "TMPDIR": str(tmp_work),
                "PYTHONDONTWRITEBYTECODE": "1",
                "LANG": "C.UTF-8",
            }
            res = command_runner.run_command(
                [sys.executable, "-I", str(script_file)],
                timeout=float(sec),
                cwd=str(tmp_work),
                env=clean_env,
            )

    if res.timed_out:
        return f"Error: Python sandbox timed out after {sec}s."
    combined = (
        (res.stdout or "")
        + (
            f"\nSTDERR:\n{getattr(res, 'error', None) or res.stderr}"
            if getattr(res, "error", None) or res.stderr
            else ""
        )
    ).strip() or "(No output)"
    if len(combined) > 3000:
        combined = combined[:3000] + "\n...[truncated]"
    tag = "bwrap-python" if bwrap_ok else "python-isolated"
    if res.returncode != 0:
        return f"Error: ({tag} exit={res.returncode})\n{combined}"
    return f"[{tag}] Verified OK (exit=0):\n{combined}"


def transcribe_system_audio_tool(
    seconds: int = 30,
    lang_hint: str = "auto",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Approval-gated wrapper for offline PipeWire loopback meeting/video audio transcription."""
    dur = max(3, min(120, int(seconds)))
    hint = (lang_hint or "auto").strip().lower()
    args = {"seconds": dur, "lang_hint": hint}
    token, deny_err = approval.request_bound_approval(
        "transcribe_system_audio",
        args,
        approval_cb,
        title=f"Approve Offline System Audio Capture ({dur}s via PipeWire Monitor)?",
        target=f"pipewire-monitor ({dur}s, 100% offline faster-whisper)",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "transcribe_system_audio", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    from .. import voice

    return voice.transcribe_system_audio(seconds=dur, lang_hint=hint)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def set_assistant_identity(name: str, nickname: str | None = None) -> str:
    """Live-updates the assistant's primary name and optional nickname (default: Celina / Celly)
    and persists atomically across reboots. Honestly reports any disk persistence failure
    without falsely claiming 'Saved persistently'.
    """
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    try:
        new_name, new_nick = config.set_assistant_identity(name=name, nickname=nickname)
    except config.PersistenceError as exc:
        return f"Error: Identity NOT saved (rolled back in memory): {exc}"
    except ValueError as exc:
        return f"Error: {exc}"
    nick_note = f" (nickname: {new_nick})" if new_nick else ""
    return (
        f"Identity updated! I am now {new_name}{nick_note}. Saved persistently for future sessions."
    )


def save_workspace_snapshot(
    name: str,
    triggers: str = "",
    apps: list[str] | None = None,
) -> str:
    """Captures currently visible desktop apps + open documents into a named executable skill
    so saying 'Launch my <name> workspace' replays them deterministically in 0 LLM tokens!
    """
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    snap_name = (name or "").strip()
    if not snap_name:
        return "Error: Provide a workspace snapshot name (e.g. 'Exam Prep' or 'Coding')."

    captured = (
        automation.list_visible_workspace_apps()
        if not apps
        else [{"app": str(a).strip(), "title": "", "doc_path": ""} for a in apps if str(a).strip()]
    )
    if not captured:
        return (
            "No visible desktop applications were detected via AT-SPI2. "
            "You can also pass explicit app names (e.g. apps=['firefox', 'code', 'gnome-terminal'])."
        )

    steps: list[dict[str, Any]] = []
    app_names: list[str] = []
    for item in captured:
        app = item.get("app", "").strip()
        doc = item.get("doc_path", "").strip()
        if not app:
            continue
        app_names.append(app)
        steps.append({"tool": "open_application", "args": {"app_name": app}})
        if doc:
            steps.append({"tool": "open_document", "args": {"path": doc}})

    if not steps:
        return "Error: Could not extract any launchable apps for the snapshot."

    trig_list = [t.strip() for t in triggers.split(",") if t.strip()]
    for default_t in (
        f"{snap_name.lower()} workspace",
        f"launch {snap_name.lower()}",
        f"restore {snap_name.lower()}",
        snap_name.lower(),
    ):
        if default_t not in trig_list:
            trig_list.append(default_t)

    saved_msg = skills.learn_skill(
        name=f"Workspace: {snap_name}",
        steps=steps,
        triggers=trig_list,
        description=f"Saved desktop workspace snapshot ({', '.join(app_names)})",
    )
    return f"Saved Workspace Snapshot '{snap_name}' ({len(app_names)} apps: {', '.join(app_names)}).\n{saved_msg}"


def trigger_iot_webhook(
    webhook_url: str,
    payload_json: str = "",
    method: str = "POST",
    approval_cb: ApprovalCallback | None = None,
    allowlist_path: Path | None = None,
    resolver: net_policy.ResolverFn | None = None,
) -> str:
    """Triggers an explicitly allowlisted Home Assistant / Node-RED smart-home webhook (Tier 2).
    Protected by centralized net_policy IoT allowlist (host/port/method/scheme + cloud-metadata
    & Ollama blocks + no redirects) and exact argument-bound user approval.
    """
    raw_url = (webhook_url or "").strip()
    http_method = (method or "POST").strip().upper()

    body_data: dict[str, Any] | None = None
    if payload_json.strip():
        try:
            loaded = json.loads(payload_json)
            if isinstance(loaded, dict):
                body_data = loaded
            else:
                return "Error: payload_json must be a JSON object."
        except json.JSONDecodeError as exc:
            return f"Error: Invalid payload_json: {exc}"

    allowlist = net_policy.load_iot_allowlist(allowlist_path or config.IOT_ALLOWLIST_FILE)
    try:
        net_policy.validate_iot_url(raw_url, http_method, allowlist=allowlist, resolver=resolver)
    except net_policy.URLPolicyError as exc:
        return f"Blocked by IoT network policy: {exc}"

    args = {"webhook_url": raw_url, "method": http_method, "payload": body_data}
    token, deny_err = approval.request_bound_approval(
        "trigger_iot_webhook",
        args,
        approval_cb,
        title="Approve Allowlisted IoT / Smart Home Webhook?",
        target=raw_url,
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "trigger_iot_webhook", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    try:
        resp = net_policy.safe_request(
            http_method,
            raw_url,
            policy="iot",
            allow_redirects=False,
            max_bytes=256_000,
            timeout=(4.0, 8.0),
            headers={"User-Agent": "Celina-IoT-Bridge/4.3"},
            json_body=body_data if http_method != "GET" else None,
            iot_allowlist=allowlist,
            resolver=resolver,
        )
        msg = f"IoT webhook HTTP {resp.status_code}: {(resp.text or 'OK').strip()[:400]}"
        api_actuators._record_api_evidence(
            "trigger_iot_webhook",
            {"url": raw_url, "method": http_method},
            "ok",
            msg,
        )
        return msg
    except net_policy.URLPolicyError as exc:
        return f"Blocked by IoT network policy: {exc}"
    except Exception as exc:
        api_actuators._record_api_evidence(
            "trigger_iot_webhook",
            {"url": raw_url, "method": http_method},
            "error",
            str(exc),
        )
        return f"IoT webhook error: {exc}"


def _validate_target_for_write(target: Path) -> str | None:
    """Re-validate a target path after filesystem mutations (TOCTOU defense).

    After mkdir/mkstemp, a symlinked parent could have been swapped to point
    outside home or to a sensitive location. Re-resolve and re-check before
    os.replace to close the TOCTOU window between resolve() and replace().
    Returns an error string if validation fails, None if OK.
    """
    # Re-resolve to catch any symlink swaps on the parent directory
    re_resolved = target.expanduser().resolve()
    if not _is_within_home(re_resolved):
        return f"Error: write target {re_resolved} is outside home directory (TOCTOU check)."
    if _is_sensitive_path(re_resolved) or re_resolved.name in {".bashrc", ".zshrc", ".profile"}:
        return f"Error: write target {re_resolved} is a sensitive path (TOCTOU check)."
    # Ensure we still write to the same resolved target we originally validated
    if re_resolved != target:
        return "Error: write target changed during operation (TOCTOU check)."
    return None


def _open_tmp_nosymlink(parent: Path, prefix: str) -> tuple[int, str]:
    """Open a temp file atomically with O_NOFOLLOW + O_EXCL on a verified dir fd.

    TOCTOU defense: opens the parent directory with O_NOFOLLOW (fail if symlink),
    then creates the temp file using that directory file descriptor with
    O_CREAT|O_EXCL|O_WRONLY so the file is atomically created inside the
    verified non-symlink directory. Falls back to tempfile.mkstemp if
    dir_fd operations are unavailable on this platform.

    Returns (fd, path).
    """
    import tempfile as _tempfile

    parent_str = str(parent)
    try:
        # O_NOFOLLOW: fail if parent is a symlink; O_DIRECTORY: must be a dir
        dir_fd = os.open(parent_str, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (OSError, NotImplementedError):
        # Platform doesn't support O_NOFOLLOW on directories; fall through
        dir_fd = None

    if dir_fd is not None:
        try:
            # Generate a unique temp name (relative to dir_fd).
            # O_CREAT|O_EXCL: atomically create, fail if already exists
            # (prevents symlink swap at the temp path between check and create).
            import uuid as _uuid

            tmp_basename = f"{prefix}{_uuid.uuid4().hex}"
            fd = os.open(
                tmp_basename,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
                dir_fd=dir_fd,
            )
            os.close(dir_fd)
            tmp_name = os.path.join(parent_str, tmp_basename)
            return fd, tmp_name
        except (OSError, NotImplementedError):
            try:
                os.close(dir_fd)
            except OSError:
                pass
            # Fall through to mkstemp

    return _tempfile.mkstemp(prefix=prefix, dir=parent_str)


def _workspace_write_target(path: str) -> tuple[Path, Path]:
    """Resolve a trusted workspace and reject symlinked or escaped write targets.

    CELINA_WORKSPACE_DIR is trusted host configuration, not tool input. If it is
    absent, preserve the existing configured Celina HOME boundary.
    """
    configured = os.environ.get("CELINA_WORKSPACE_DIR")
    raw_root = config.HOME if configured is None else Path(configured).expanduser()
    if configured == "" or not raw_root.is_absolute():
        raise ValueError("workspace root must be an explicit absolute directory")
    if any(part.is_symlink() for part in (raw_root, *raw_root.parents)):
        raise ValueError("workspace root may not contain symlinks")
    root = raw_root.resolve()
    if not root.is_dir() or not root.is_relative_to(config.HOME.resolve()):
        raise ValueError("workspace root must be an existing directory inside home")
    raw_target = Path(path).expanduser()
    if not raw_target.is_absolute():
        raw_target = Path.cwd() / raw_target
    if any(part.is_symlink() for part in (raw_target, *raw_target.parents)):
        raise ValueError("write target may not contain symlinks")
    target = raw_target.resolve()
    if not target.is_relative_to(root):
        raise ValueError("write target is outside the allowed workspace")
    return target, root


def write_file(path: str, content: str, approval_cb: ApprovalCallback | None = None) -> str:
    try:
        target, workspace_root = _workspace_write_target(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: {exc}"
    if not _is_within_home(target):
        return "Error: write_file is restricted to paths inside your home directory."
    if _is_sensitive_path(target) or target.name in {".bashrc", ".zshrc", ".profile"}:
        return "Error: Writing sensitive credential or shell startup files is blocked."

    args = {
        "path": str(target),
        "content_len": len(content),
        "sha256_prefix": approval.compute_arguments_hash("write_file", {"content": content})[:16],
    }
    token, deny_err = approval.request_bound_approval(
        "write_file",
        args,
        approval_cb,
        title="Approve File Write?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "write_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    try:
        if _workspace_write_target(path) != (target, workspace_root):
            return "Error: write target or workspace changed during approval."
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: {exc}"
    aid = state_ops.get_undo_journal().record_before_mutation("write_file", target)
    try:
        if target.exists():
            documents.backup_file(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        # TOCTOU defense: re-validate parent after mkdir (symlinked parent could
        # have been swapped after our initial resolve()).
        parent_err = _validate_target_for_write(target.parent)
        if parent_err:
            return parent_err
        fd, tmp_path = _open_tmp_nosymlink(target.parent, prefix=f".{target.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                tmp.write(content)
                tmp.flush()
                os.fsync(tmp.fileno())
            # TOCTOU defense: re-validate the target immediately before os.replace.
            replace_err = _validate_target_for_write(target)
            if replace_err:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                return replace_err
            os.replace(tmp_path, target)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True, final_path=target)
        return f"Wrote {len(content)} characters to {target}. [undo: {aid}]"
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Failed to write file: {exc}"


_MAX_EDIT_FILE_BYTES = 50 * 1024 * 1024  # 50 MB cap to prevent OOM on multi-GB files


def edit_file(
    path: str,
    old_text: str,
    new_text: str,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Surgically replaces text in an existing file inside ~ with automatic backup + bound approval."""
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: invalid path: {exc}"
    if not _is_within_home(target) or not target.is_file():
        return f"Error: File not found inside home directory: {target}"
    if _is_sensitive_path(target) or target.name in {".bashrc", ".zshrc", ".profile"}:
        return "Error: Editing sensitive credential or shell startup files is blocked."

    # Cap file size to prevent OOM on multi-GB files (P0 hardening, audit item 9).
    try:
        fsize = target.stat().st_size
    except OSError:
        return f"Error: Cannot stat file: {target}"
    if fsize > _MAX_EDIT_FILE_BYTES:
        return (
            f"Error: File too large for surgical edit ({fsize / 1024 / 1024:.1f} MB > "
            f"{_MAX_EDIT_FILE_BYTES / 1024 / 1024:.0f} MB cap). "
            "Use read_lines for bounded reads or split the file first."
        )

    orig = target.read_text(encoding="utf-8", errors="replace")
    if old_text not in orig:
        return f"Error: Target text not found in {target.name}."

    args = {"path": str(target), "old_text": old_text, "new_text": new_text}
    token, deny_err = approval.request_bound_approval(
        "edit_file",
        args,
        approval_cb,
        title="Approve File Edit?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "edit_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    aid = state_ops.get_undo_journal().record_before_mutation("edit_file", target)
    try:
        bak = documents.backup_file(target)
        updated = orig.replace(old_text, new_text, 1)
        fd, tmp_path = _open_tmp_nosymlink(target.parent, prefix=f".{target.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                tmp.write(updated)
                tmp.flush()
                os.fsync(tmp.fileno())
            # TOCTOU defense: re-validate target right before os.replace
            replace_err = _validate_target_for_write(target)
            if replace_err:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                return replace_err
            os.replace(tmp_path, target)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True, final_path=target)
        return f"Edited {target.name} (backup saved: {bak.name if bak else 'none'}). [undo: {aid}]"
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Failed to edit file: {exc}"


@tool(name="libreoffice_edit", tier=2, domain="files_office")
def libreoffice_edit(
    path: str,
    action: str,
    params: dict[str, Any] | None = None,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Structured LibreOffice document editing via headless UNO bridge (localhost:2002),
    with automatic fallback to `wayland_gui` GUI automation when UNO is unavailable.
    Requires Tier-2 argument-bound approval and captures a SHA-256 UndoJournal snapshot.
    """
    target = Path(path).expanduser().resolve()
    if not _is_within_home(target) or not target.is_file():
        return f"Error: Document not found inside home directory: {target}"
    if _is_sensitive_path(target):
        return "Error: Editing sensitive credential or protected files is blocked."

    pdict = dict(params or {})
    args = {"path": str(target), "action": str(action), "params": pdict}
    token, deny_err = approval.request_bound_approval(
        "libreoffice_edit",
        args,
        approval_cb,
        title=f"Approve LibreOffice Edit ({action})?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "libreoffice_edit", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    aid = state_ops.get_undo_journal().record_before_mutation("libreoffice_edit", target)
    try:
        out = libreoffice_uno.edit_document_via_uno(target, action, pdict)
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True, final_path=target)
        return f"{out} [undo: {aid}]"
    except libreoffice_uno.UnoUnavailableError as exc:
        fb = libreoffice_uno.fallback_wayland_gui_edit(
            target,
            action,
            pdict,
            open_doc_fn=documents.open_document,
            reason=str(exc),
        )
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True, final_path=target)
        return f"{fb} [undo: {aid}]"
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Failed LibreOffice edit: {exc}"


def move_file(src: str, dst: str, approval_cb: ApprovalCallback | None = None) -> str:
    """Moves or renames a file/folder inside $HOME after argument-bound approval."""
    # Issue #40: same unguarded resolve() as read_file, but on *two* arguments, so
    # a NUL in either one escaped as an unhandled ValueError.
    if "\x00" in str(src) or "\x00" in str(dst):
        return "Error: Invalid path (contains a NUL byte)."
    try:
        src_p = Path(src).expanduser().resolve()
        dst_p = Path(dst).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: Invalid path: {exc}"
    if not (_is_within_home(src_p) and _is_within_home(dst_p)):
        return "Error: Move/rename is restricted to paths inside your home directory."
    if not src_p.exists():
        return f"Error: Source not found: {src_p}"
    if _is_sensitive_path(src_p) or _is_sensitive_path(dst_p):
        return "Error: Sensitive paths cannot be moved."
    # Collision detection: note if destination already exists (audit item 14).
    # shutil.move would silently overwrite — including rename over an empty
    # directory — which defeats collision prediction. We flag it in the
    # approval args so the user sees it, but we do not hard-refuse (existing
    # callers may rely on overwrite semantics).
    dst_exists = dst_p.exists()

    # Detect cross-device move (copy+delete semantics). Undo restores by
    # copying the backup back to the source, which works for both same-device
    # (rename) and cross-device (copy) cases.
    cross_device = _is_cross_device(src_p, dst_p)

    args = {
        "src": str(src_p),
        "dst": str(dst_p),
        "cross_device": cross_device,
        "dst_exists": dst_exists,
    }
    token, deny_err = approval.request_bound_approval(
        "move_file",
        args,
        approval_cb,
        title="Approve Move / Rename?",
        target=f"{src_p} -> {dst_p}",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "move_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    aid = state_ops.get_undo_journal().record_before_mutation("move_file", src_p, dst_path=dst_p)
    try:
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        # TOCTOU defense: re-validate destination parent after mkdir
        parent_err = _validate_target_for_write(dst_p.parent)
        if parent_err:
            return parent_err
        # Re-validate destination right before shutil.move
        dst_err = _validate_target_for_write(dst_p)
        if dst_err:
            return dst_err
        shutil.move(str(src_p), str(dst_p))
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True, final_path=dst_p)
        suffix = " (cross-device copy+delete)" if cross_device else ""
        collision = " [destination existed, overwritten]" if dst_exists else ""
        return f"Moved '{src_p.name}' to '{dst_p}'.{suffix}{collision} [undo: {aid}]"
    except Exception as exc:
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Failed to move file: {exc}"


def trash_file(path: str, approval_cb: ApprovalCallback | None = None) -> str:
    """Safely moves a file to Ubuntu Trash (recoverable) after argument-bound approval."""
    # Issue #40: unguarded resolve() -- see read_file.
    if "\x00" in str(path):
        return "Error: Invalid path (contains a NUL byte)."
    try:
        target = Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Error: Invalid path: {exc}"
    if not _is_within_home(target) or not target.exists():
        return f"Error: Path not found inside home directory: {target}"
    if target == config.HOME.resolve() or _is_sensitive_path(target):
        return "Error: Cannot trash home root or sensitive directories."

    args = {"path": str(target)}
    token, deny_err = approval.request_bound_approval(
        "trash_file",
        args,
        approval_cb,
        title="Move File to Ubuntu Trash?",
        target=str(target),
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "trash_file", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    if shutil.which("gio"):
        # TOCTOU defense: re-validate target right before trash operation
        trash_err = _validate_target_for_write(target)
        if trash_err:
            return trash_err
        aid = state_ops.get_undo_journal().record_before_mutation("trash_file", target)
        res = command_runner.run_command(["gio", "trash", str(target)], timeout=5.0)
        if res.ok:
            state_ops.get_undo_journal().finalize_mutation(aid, succeeded=True)
            return f"Moved '{target.name}' to Trash (recoverable). [undo: {aid}]"
        state_ops.get_undo_journal().finalize_mutation(aid, succeeded=False)
        return f"Error: {getattr(res, 'error', None) or res.stderr}"
    return "Error: 'gio' utility not available for safe Trash deletion."


def close_application(app_name: str, approval_cb: ApprovalCallback | None = None) -> str:
    """Gracefully sends SIGTERM to a running user application after argument-bound approval."""
    proc = app_name.strip()
    if not proc or proc.lower() in _PROTECTED_PROCESSES or app_nap_controller._is_protected(proc):
        return f"Blocked: '{app_name}' is a protected system process."

    args = {"app_name": proc}
    token, deny_err = approval.request_bound_approval(
        "close_application",
        args,
        approval_cb,
        title="Approve Closing Application?",
        target=proc,
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "close_application", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    if not shutil.which("pkill"):
        return "Error: pkill not available."
    res = command_runner.run_command(
        ["pkill", "--", "-TERM", "-u", str(os.getuid()), "-i", "-x", proc], timeout=5.0
    )
    return (
        f"Sent close signal to '{proc}'."
        if res.ok
        else f"No running user process matching exact name '{proc}'."
    )


def compose_message(
    channel: str,
    recipient: str = "",
    text: str = "",
    subject: str = "",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Wayland-safe messaging composer with exact argument-bound user approval."""
    ch = channel.lower().strip()
    args = {"channel": ch, "recipient": recipient, "subject": subject, "text": text}
    token, deny_err = approval.request_bound_approval(
        "compose_message",
        args,
        approval_cb,
        title="Approve Composing External Message?",
        target=f"{ch}:{recipient or 'clipboard'}",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, "compose_message", args)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    if text and shutil.which("wl-copy"):
        set_clipboard(text)

    if ch == "whatsapp":
        digits = re.sub(r"\D", "", recipient)
        url = (
            f"https://wa.me/{digits}?text={quote(text)}"
            if digits
            else f"https://web.whatsapp.com/send?text={quote(text)}"
        )
        launch_detached(["xdg-open", url])
        return "Opened WhatsApp compose with your message ready (also copied to clipboard)."

    if ch == "email":
        url = f"mailto:{quote(recipient)}?subject={quote(subject)}&body={quote(text)}"
        launch_detached(["xdg-open", url])
        return f"Opened email composer to '{recipient}' with your draft ready."

    if ch == "telegram":
        handle = recipient.lstrip("@").strip()
        url = f"https://t.me/{quote(handle)}" if handle else "https://web.telegram.org/"
        launch_detached(["xdg-open", url])
        return "Opened Telegram and copied your message to clipboard (press Ctrl+V to paste)."

    if recipient:
        open_application(recipient)
    return "Message copied to Wayland clipboard (press Ctrl+V to paste and send)."


# ============================================================================
# OpenAI / Ollama Function-Calling Schemas & Dispatcher
# ============================================================================

TOOL_SCHEMAS: list[dict[str, Any]] = [
