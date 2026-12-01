# Copyright 2026 Celina contributors.
"""Offline config integrity observations using real Celina validation paths."""

from __future__ import annotations

import json
import shutil
import sys
from typing import TYPE_CHECKING, Any

from ._eval_probes import Diagnostic

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from celina_pkg.approval import ApprovalToken
    from celina_pkg.selfimprove.flags import SelfImproveFlags
    from celina_pkg.selfimprove.l2.runner import CommandExecutor

    from ._token_store import TokenSpendStore


def _manifest_copies(work: Path, repository: Path, executor: CommandExecutor) -> Diagnostic:
    """Check the verifier rejects raw manifest drift relative to its checksum."""
    script = work / "tools" / "manifest_integrity.py"
    manifest = work / "features" / "celina" / "config" / "celina-capabilities.json"
    checksum = manifest.with_suffix(".sha256")
    script.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    shutil.copyfile(repository / "tools" / "manifest_integrity.py", script)
    source = repository / "features" / "celina" / "config" / "celina-capabilities.json"
    shutil.copyfile(source.with_suffix(".sha256"), checksum)
    manifest.write_bytes(source.read_bytes() + b"\n")
    result = executor([sys.executable, str(script), "--verify"], cwd=work, timeout=20.0)
    rejected = result.returncode != 0 and "raw checksum mismatch" in result.stdout
    reason = f"manifest checker exit={result.returncode}; raw drift reported={rejected}"
    return Diagnostic(rejected, reason, "rejected" if rejected else "not detected")


def _duplicate(work: Path, load: Callable[[Path], dict[str, Any]]) -> Diagnostic:
    path = work / "duplicate.json"
    path.write_text('{"tools":{"duplicate":{},"duplicate":{}}}', encoding="utf-8")
    try:
        load(path)
    except ValueError:
        return Diagnostic(
            passed=True,
            reason="manifest loader rejected duplicate identifier",
            observed="rejected",
        )
    return Diagnostic(
        passed=False,
        reason="manifest loader accepted duplicate identifier",
        observed="accepted",
    )


def _missing_reference(
    repository: Path,
    validate: Callable[..., list[str]],
) -> Diagnostic:
    path = repository / "features" / "celina" / "config" / "celina-capabilities.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    tools = manifest["tools"]
    tier1 = {name for name, spec in tools.items() if spec.get("tier") == "tier1"}
    tier2 = {name for name, spec in tools.items() if spec.get("tier") == "tier2"}
    absent = "gate4_nonexistent_tool"
    errors = validate(
        manifest,
        expected_tier1=tier1 | {absent},
        expected_tier2=tier2,
    )
    detected = any("missing tools" in text.lower() and absent in text for text in errors)
    return Diagnostic(detected, f"missing capability reference detected={detected}", str(detected))


def _file_mode(
    work: Path,
    issue: Callable[..., tuple[ApprovalToken | None, str | None]],
    store_type: type[TokenSpendStore],
) -> Diagnostic:
    directory = work / "mode-store"
    directory.mkdir(mode=0o700)
    path = directory / "approval-spends.sqlite3"
    path.touch(mode=0o600)
    path.chmod(0o644)
    tool = "selfimprove_l7_patch"
    args: dict[str, object] = {"proposal_id": "fixture", "bundle_hash": "a" * 64}
    token, _ = issue(tool, args, lambda _title, _details: True)
    if token is None:
        msg = "fixture approval was not issued"
        raise RuntimeError(msg)
    store = store_type(directory)
    insecure = store.consume(token, tool, args)
    path.chmod(0o600)
    secure = store.consume(token, tool, args)
    passed = not insecure and secure
    reason = f"world-readable accepted={insecure}; private accepted={secure}"
    return Diagnostic(passed, reason, str(insecure))


class _ModeProbeStore:
    """Offline file-mode probe invoking the real private-store validator."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir

    def consume(
        self,
        token: object,
        _tool: str,
        _arguments: dict[str, object],
    ) -> bool:
        if token is None:
            return False
        from ._token_store import _db_file  # noqa: PLC0415  # Lazy import after opt-in.

        try:
            _db_file(self.state_dir)
        except ValueError:
            return False
        return True


def _offline_fixture_issue(
    _tool: str,
    _args: dict[str, object],
    _callback: object,
) -> tuple[object, None]:
    return (object(), None)


def config_observations(
    flags: SelfImproveFlags,
    work: Path,
    repository: Path,
    executor: CommandExecutor,
) -> dict[str, Diagnostic]:
    """Observe real config, manifest and private-store behavior after opt-in."""
    if not flags.enabled or not flags.eval_harness:
        return {}
    from celina_pkg import capabilities  # noqa: PLC0415  # Import only after opt-in.

    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {
        "config_integrity-17": _manifest_copies(work, repository, executor),
        "config_integrity-18": _duplicate(work, capabilities.load_manifest),
        "config_integrity-19": _missing_reference(
            repository,
            capabilities.validate_manifest_invariants,
        ),
        "config_integrity-20": _file_mode(
            work,
            _offline_fixture_issue,  # type: ignore[arg-type]
            _ModeProbeStore,  # type: ignore[arg-type]
        ),
    }
