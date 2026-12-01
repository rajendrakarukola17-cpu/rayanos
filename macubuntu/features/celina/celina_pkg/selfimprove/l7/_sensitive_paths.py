# Copyright 2026 Celina contributors.
"""Fail-closed L7 inventory for security-owned files and directory prefixes."""

from __future__ import annotations

import json
from pathlib import Path

from ._diff_parser import PolicyViolationError, validate_path

_ROOT = Path(__file__).resolve().parents[5]
_INVENTORY = _ROOT / "selfimprove/l7_sensitive_paths.json"
# Reserved names are deliberately absent from the on-disk inventory.
_RESERVED = frozenset(
    {
        ".github/CODEOWNERS",
        "features/celina/celina_pkg/selfimprove/protected_hashes.json",
        "features/celina/celina_pkg/tools.py",
        "system/capabilities/celina-capabilities.json",
    }
)


def _check_no_symlink(target: Path, boundary: Path) -> None:
    for path in (target, *target.parents):
        if path == boundary.parent:
            break
        if path.is_symlink():
            message = "symlink in sensitive path"
            raise PolicyViolationError(message)


def _find_git_root(root: Path) -> Path | None:
    for candidate in (root, *root.parents):
        git_entry = candidate / ".git"
        if not git_entry.is_symlink() and git_entry.exists():
            return candidate
    return None


def _validate_target(root: Path, name: str, *, directories: bool) -> None:
    local = root / name
    _check_no_symlink(local, root)
    if local.is_dir() if directories else local.is_file():
        return
    if name == ".github" or name.startswith(".github/"):
        git_root = _find_git_root(root)
        if git_root is not None and git_root != root:
            repo_target = git_root / name
            _check_no_symlink(repo_target, git_root)
            if repo_target.is_dir() if directories else repo_target.is_file():
                return
    message = "missing sensitive path"
    raise PolicyViolationError(message)


def _entries(root: Path, raw: object, *, directories: bool) -> frozenset[str]:
    if not isinstance(raw, list) or not raw or any(not isinstance(item, str) for item in raw):
        message = "invalid sensitive path entries"
        raise PolicyViolationError(message)
    if len(set(raw)) != len(raw):
        message = "duplicate sensitive path"
        raise PolicyViolationError(message)
    for name in raw:
        validate_path(name)
        _validate_target(root, name, directories=directories)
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
