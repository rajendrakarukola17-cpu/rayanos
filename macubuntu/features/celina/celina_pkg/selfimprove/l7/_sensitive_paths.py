# Copyright 2026 Celina contributors.
"""Fail-closed L7 inventory for security-owned files and directory prefixes."""

from __future__ import annotations

import json
from pathlib import Path

from ._diff_parser import PolicyViolationError, validate_path

_ROOT = Path(__file__).resolve().parents[5]
_INVENTORY = _ROOT / "selfimprove/l7_sensitive_paths.json"
# Some security-owned paths live above _ROOT: commit 6a713b3 moved the GitHub
# workflows out of macubuntu/.github/workflows into the repository root
# .github/workflows so GitHub would actually execute them. Inventory entries
# carrying this prefix resolve against the repository root instead, so the
# layer keeps protecting a real path. Entries without it are unchanged.
_REPO_PREFIX = "repo:"
# Reserved names are deliberately absent from the on-disk inventory.
_RESERVED = frozenset(
    {
        ".github/CODEOWNERS",
        "features/celina/celina_pkg/selfimprove/protected_hashes.json",
        "features/celina/celina_pkg/tools.py",
        "system/capabilities/celina-capabilities.json",
    }
)
# Enforcement modules that must stay protected even if the inventory omits
# them: without these the inventory stops being enforceable at all. Kept here
# (not in the JSON) so the rule cannot be edited away by a patch that is only
# allowed to touch the inventory. Explicit files, not the whole package, so
# component-boundary semantics stay exact.
_L7_PKG = "features/celina/celina_pkg/selfimprove/l7"
_MANDATORY_FILES = frozenset(
    f"{_L7_PKG}/{name}"
    for name in (
        "_diff_parser.py",
        "_sensitive_paths.py",
        "patcher.py",
        "policy.py",
        "worktree.py",
    )
)


def _canonical(name: str) -> str:
    """Strip the repository-root prefix so matching uses repository paths."""
    return name[len(_REPO_PREFIX) :] if name.startswith(_REPO_PREFIX) else name


def _resolve(root: Path, name: str) -> tuple[Path, str]:
    """Map an inventory entry to its filesystem target and canonical repo path."""
    if name.startswith(_REPO_PREFIX):
        base = root.parent if root == _ROOT else root
        return base / name[len(_REPO_PREFIX) :], name[len(_REPO_PREFIX) :]
    return root / name, name


def _entries(root: Path, raw: object, *, directories: bool) -> frozenset[str]:
    if not isinstance(raw, list) or not raw or any(not isinstance(item, str) for item in raw):
        message = "invalid sensitive path entries"
        raise PolicyViolationError(message)
    if len(set(raw)) != len(raw):
        message = "duplicate sensitive path"
        raise PolicyViolationError(message)
    for name in raw:
        target, canonical = _resolve(root, name)
        # Validate the canonical (prefix-stripped) path: the prefix itself is
        # repository metadata, not part of the path a diff could target.
        validate_path(canonical)
        if any(path.is_symlink() for path in (target, *target.parents) if path != root.parent):
            message = "symlink in sensitive path"
            raise PolicyViolationError(message)
        if not (target.is_dir() if directories else target.is_file()):
            message = "missing sensitive path"
            raise PolicyViolationError(message)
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
    if not isinstance(data, dict) or set(data) - {"root_directories"} != {"files", "directories"}:
        message = "invalid sensitive path manifest"
        raise PolicyViolationError(message)
    files = _entries(_ROOT, data["files"], directories=False)
    # `root_directories` is the explicit, reviewable escape hatch for paths
    # that resolve above _ROOT. It is optional and validated exactly like
    # `directories`, then merged so is_sensitive() stays a flat lookup.
    root_directories = (
        _entries(_ROOT, data.get("root_directories"), directories=True)
        if data.get("root_directories") is not None
        else frozenset()
    )
    directories = _entries(_ROOT, data["directories"], directories=True) | root_directories
    # Strip the resolver prefix; downstream matching uses repository paths.
    stripped_files = frozenset(_canonical(name) for name in files)
    stripped_directories = frozenset(_canonical(name) for name in directories)
    if "selfimprove/l7_sensitive_paths.json" not in stripped_files or (
        stripped_files & stripped_directories
    ):
        message = "invalid sensitive inventory membership"
        raise PolicyViolationError(message)
    return stripped_files | _RESERVED | _MANDATORY_FILES, stripped_directories


def is_sensitive(path: str, files: frozenset[str], directories: frozenset[str]) -> bool:
    """Reject protected exact paths and every descendant of a protected directory."""
    return path in files or any(
        path == prefix or path.startswith(prefix + "/") for prefix in directories
    )
