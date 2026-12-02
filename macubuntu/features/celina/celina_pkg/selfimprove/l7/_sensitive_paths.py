# Copyright 2026 Celina contributors.
"""Fail-closed L7 inventory for security-owned files and directory prefixes."""

from __future__ import annotations

import json
from pathlib import Path

from ._diff_parser import PolicyViolationError, validate_path

_ROOT = Path(__file__).resolve().parents[5]
_INVENTORY = _ROOT / "selfimprove/l7_sensitive_paths.json"


def _git_root(root: Path) -> Path | None:
    """Locate the enclosing repository root for project-nested layouts.

    The project may live one or more levels below the actual Git checkout root
    (for example, this repository keeps the project under ``macubuntu/``), in
    which case repository-level entries such as ``.github/workflows`` live at
    the checkout root rather than under the project root.
    """
    for candidate in root.parents:
        if (candidate / ".git").exists():
            return candidate
    return None


# Reserved names are deliberately absent from the on-disk inventory.
_RESERVED = frozenset(
    {
        ".github/CODEOWNERS",
        "features/celina/celina_pkg/selfimprove/protected_hashes.json",
        "features/celina/celina_pkg/tools.py",
        "system/capabilities/celina-capabilities.json",
    }
)


def _resolve_target(
    root: Path,
    fallback: Path | None,
    name: str,
    *,
    directories: bool,
) -> tuple[Path, Path]:
    """Locate a sensitive entry under the project root or the checkout root."""
    for base in (root, fallback):
        if base is None:
            continue
        target = base / name
        if target.is_dir() if directories else target.is_file():
            return target, base
    message = "missing sensitive path"
    raise PolicyViolationError(message)


def _reject_symlinks(base: Path, target: Path) -> None:
    if any(path.is_symlink() for path in (target, *target.parents) if path != base.parent):
        message = "symlink in sensitive path"
        raise PolicyViolationError(message)


def _entries(root: Path, raw: object, *, directories: bool) -> frozenset[str]:
    if not isinstance(raw, list) or not raw or any(not isinstance(item, str) for item in raw):
        message = "invalid sensitive path entries"
        raise PolicyViolationError(message)
    if len(set(raw)) != len(raw):
        message = "duplicate sensitive path"
        raise PolicyViolationError(message)
    fallback = _git_root(root)
    if fallback == root:
        fallback = None
    for name in raw:
        validate_path(name)
        target, base = _resolve_target(root, fallback, name, directories=directories)
        _reject_symlinks(base, target)
    return frozenset(raw)


def load_sensitive_paths() -> tuple[frozenset[str], frozenset[str]]:
    """Read the independent path manifest; retain reserved future names."""
    if _INVENTORY.is_symlink():
        message = "sensitive manifest is a symlink"
        raise PolicyViolationError(message)
    try:
        data = json.loads(_INVENTORY.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        message = "unreadable sensitive path manifest"
        raise PolicyViolationError(message) from exc
    if not isinstance(data, dict) or set(data) != {"files", "directories"}:
        message = "invalid sensitive path manifest"
        raise PolicyViolationError(message)
    files = _entries(_ROOT, data["files"], directories=False)
    directories = _entries(_ROOT, data["directories"], directories=True)
    if "selfimprove/l7_sensitive_paths.json" not in files or files & directories:
        message = "invalid sensitive inventory membership"
        raise PolicyViolationError(message)
    return files | _RESERVED, directories


def is_sensitive(path: str, files: frozenset[str], directories: frozenset[str]) -> bool:
    """Reject protected exact paths and every descendant of a protected directory."""
    return path in files or any(
        path == prefix or path.startswith(prefix + "/") for prefix in directories
    )
