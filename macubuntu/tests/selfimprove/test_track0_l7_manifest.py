# Copyright 2026 Celina contributors.
"""L7 path inventory and protected directory enforcement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from celina_pkg.selfimprove.l7 import _sensitive_paths
from celina_pkg.selfimprove.l7.policy import PolicyViolationError, validate_patch_proposal
from celina_pkg.selfimprove.l7.types import PatchPolicyConfig, PatchProposal

ROOT = Path(__file__).resolve().parents[2]
PATH_MANIFEST = ROOT / "selfimprove/l7_sensitive_paths.json"


def _resolve(root: Path, path: str) -> Path:
    """Resolve an inventory entry against the project root or the checkout root."""
    target = root / path
    if target.exists():
        return target
    for candidate in root.parents:
        if (candidate / ".git").exists():
            return candidate / path
    return target


def _patch(path: str) -> PatchProposal:
    patch = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+new\n"
    return PatchProposal("track0", patch, "test protected path")


def test_path_inventory_covers_security_owners_and_existing_core() -> None:
    """Every protected entry exists in the L7 inventory."""
    data = json.loads(PATH_MANIFEST.read_text(encoding="utf-8"))
    files, directories = set(data["files"]), set(data["directories"])
    assert all(_resolve(ROOT, path).is_file() for path in files)
    assert all(_resolve(ROOT, path).is_dir() for path in directories)
    assert "selfimprove/l7_sensitive_paths.json" in files
    hashes = json.loads((ROOT / "selfimprove/protected_hashes.json").read_text())
    assert set(hashes) <= files


def _codeowners_literal_path(pattern: str) -> str | None:
    """Return the fixed path prefix of a CODEOWNERS pattern, or None.

    Only used to sanity-check that a rule names something real. Patterns with
    wildcards are reduced to their longest leading literal directory (e.g.
    `/macubuntu/*.sh` -> `macubuntu`); a bare `*` has no literal part.
    """
    p = pattern.lstrip("/")
    parts = []
    for chunk in p.split("/"):
        if any(ch in chunk for ch in "*?["):
            break
        parts.append(chunk)
    literal = "/".join(parts).rstrip("/")
    return literal or None


def test_github_reads_a_codeowners_and_it_covers_the_ci_workflows() -> None:
    """The CODEOWNERS GitHub actually reads must own the CI gates.

    This used to be folded into the L7 inventory test, which checked
    `macubuntu/CODEOWNERS` for `@security-core` rules and required every path to
    be an L7-protected entry. That could never hold after the workflows moved:

      - `macubuntu/CODEOWNERS` is not one of the three paths GitHub reads, so
        none of its rules were enforced;
      - its patterns are relative to `macubuntu/`, but GitHub matches from the
        repository root;
      - `@security-core` is a team handle, and this repository is owned by a
        user account, where team handles resolve to nothing.

    So the test asserted ownership of a file that was never read, using an owner
    that never resolved. It now checks the file that is actually in effect.
    """
    repo_root = ROOT.parent
    codeowners = repo_root / ".github" / "CODEOWNERS"
    assert codeowners.is_file(), (
        "GitHub only reads .github/CODEOWNERS, CODEOWNERS or docs/CODEOWNERS; "
        "none of those exist, so no review requirement can be enforced"
    )

    patterns = []
    for line in codeowners.read_text().splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        pattern = parts[0]
        patterns.append(pattern)
        # Every rule must name something that exists at the repository root.
        # Main asserted this against the L7 inventory's directories/files, which
        # only covers macubuntu/-relative entries -- root paths like
        # /.github/workflows/ are out of that scope by construction (see
        # ROOT_PATHS_OUT_OF_L7_SCOPE below), so resolve against the real tree.
        literal = _codeowners_literal_path(pattern)
        if literal is not None:
            assert (repo_root / literal).exists(), (
                f"CODEOWNERS pattern {pattern!r} matches nothing at the repo root"
            )

    # The gates that judge every other change must not be mergeable on their own
    # authority.
    assert "/.github/workflows/" in patterns
    assert "/.github/CODEOWNERS" in patterns

    # Owners must be resolvable user handles. A team handle on a user-owned
    # repository matches nobody, which would make the file inert again.
    owners = {
        token
        for line in codeowners.read_text().splitlines()
        for token in line.split()[1:]
        if token.startswith("@") and not token.startswith("#")
    }
    assert owners, "CODEOWNERS declares no owners"
    assert not any(o in {"@security-core", "@audit"} for o in owners), (
        "team handles do not resolve on a user-owned repository"
    )


ROOT_PATHS_OUT_OF_L7_SCOPE = [
    # The L7 patch policy is rooted at `macubuntu/`: `_sensitive_paths._ROOT` is
    # macubuntu/ and `_diff_parser.validate_path` rejects any `..` component, so
    # no inventory entry can name a path above it. A patch to a root-level path
    # is not refused -- it is simply uncovered, and L7 allows it. The
    # repository-root CI workflows are protected by `/.github/CODEOWNERS`
    # instead -- see test_github_reads_a_codeowners_and_it_covers_the_ci_workflows.
    #
    # Kept here, marked, rather than deleted: these were the only cases that
    # recorded the gap, and deleting them would leave the limit undocumented.
    ".github/workflows/ci.yml",
    ".github/workflows/new-workflow.yml",
]


@pytest.mark.parametrize(
    "path",
    [
        "CODEOWNERS",
        "selfimprove/l7_sensitive_paths.json",
        "features/celina/celina_pkg/selfimprove/protected_hashes.json",
        "features/celina/celina_pkg/tools.py",
        "features/celina/celina_pkg/tools/__init__.py",
        "features/celina/celina_pkg/tools/future_domain.py",
        "features/celina/config/celina-capabilities.sha256",
        "system/capabilities/manifest.sha256",
        "system/capabilities/celina-capabilities.json",
    ],
)
def test_protected_files_directories_and_reserved_paths_fail_closed(
    tmp_path: Path,
    path: str,
) -> None:
    """Existing and new targets cannot bypass the inventory or reserved names."""
    manifest = tmp_path / "hashes.json"
    manifest.write_text(json.dumps({"custom/locked.py": "a" * 64}))
    with pytest.raises(PolicyViolationError, match="protected"):
        validate_patch_proposal(_patch(path), manifest, PatchPolicyConfig())


@pytest.mark.parametrize("path", [".github/CODEOWNERS"])
def test_reserved_names_are_enforced_without_inventory_entries(tmp_path: Path, path: str) -> None:
    """`_RESERVED` protects names the inventory cannot express.

    `.github/CODEOWNERS` lives at the repository root, outside the manifest's
    `macubuntu/` root, but the code keeps it in `_RESERVED` -- so it is refused
    by the policy even though no inventory entry could name it. This is the one
    root-level path that is genuinely enforced, and it is enforced in code
    rather than data.
    """
    manifest = tmp_path / "hashes.json"
    manifest.write_text(json.dumps({"custom/locked.py": "a" * 64}))
    with pytest.raises(PolicyViolationError, match="protected"):
        validate_patch_proposal(_patch(path), manifest, PatchPolicyConfig())


@pytest.mark.parametrize("path", ROOT_PATHS_OUT_OF_L7_SCOPE)
def test_root_paths_are_out_of_l7_scope_by_construction(tmp_path: Path, path: str) -> None:
    """L7 passes repository-root paths through; this pins that limit.

    Not a rejection -- an absence of policy. The inventory is rooted at
    `macubuntu/` and `validate_path` rejects `..`, so no entry can name a path
    above it. A patch to a root-level CI workflow is therefore *allowed*: the
    policy has no opinion on it.

    That is the precise shape of the gap. `.github/workflows/ci.yml` is not
    "protected but unreachable" -- it is simply not covered, which is why
    `/.github/CODEOWNERS` now carries the protection instead.

    If L7 ever learns to cover the root, this test fails, which is the signal to
    move the cases above back into the enforcing test.
    """
    manifest = tmp_path / "hashes.json"
    manifest.write_text(json.dumps({"custom/locked.py": "a" * 64}))
    assert validate_patch_proposal(_patch(path), manifest, PatchPolicyConfig()).allowed


@pytest.mark.parametrize(
    "target",
    [
        # .github/workflows/new.yml and .github/CODEOWNERS moved to
        # test_root_paths_are_out_of_l7_scope_by_construction: L7 cannot express a
        # target above macubuntu/, so a "protected" assertion here could only pass by
        # accident.
        "features/celina/celina_pkg/selfimprove/protected_hashes.json",
        "selfimprove/l7_sensitive_paths.json",
    ],
)
def test_rename_onto_protected_or_reserved_path_is_rejected(tmp_path: Path, target: str) -> None:
    """Rename metadata cannot move a safe file onto protected paths."""
    manifest = tmp_path / "hashes.json"
    manifest.write_text(json.dumps({"custom/locked.py": "a" * 64}))
    patch = (
        f"diff --git a/safe.py b/{target}\nsimilarity index 100%\n"
        f"rename from safe.py\nrename to {target}\n"
    )
    with pytest.raises(PolicyViolationError, match="protected"):
        validate_patch_proposal(
            PatchProposal("rename", patch, "test"),
            manifest,
            PatchPolicyConfig(),
        )


def test_directory_prefix_does_not_overblock_siblings(tmp_path: Path) -> None:
    """A textual prefix outside the protected directory is not the directory."""
    manifest = tmp_path / "hashes.json"
    manifest.write_text(json.dumps({"custom/locked.py": "a" * 64}))
    assert validate_patch_proposal(
        _patch(".github/workflows-extra/file.yml"),
        manifest,
        PatchPolicyConfig(),
    ).allowed


@pytest.mark.parametrize(
    "content",
    [
        "{",
        "[]",
        "{}",
        '{"files": [], "directories": []}',
        '{"files": [1], "directories": ["dir"]}',
        '{"files": ["file", "file"], "directories": ["dir"]}',
        '{"files": ["missing"], "directories": ["dir"]}',
    ],
)
def test_invalid_sensitive_inventory_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str,
) -> None:
    """Missing, malformed, duplicated and nonexistent entries cannot disable policy."""
    manifest = tmp_path / "inventory.json"
    manifest.write_text(content)
    monkeypatch.setattr(_sensitive_paths, "_INVENTORY", manifest)
    monkeypatch.setattr(_sensitive_paths, "_ROOT", tmp_path)
    with pytest.raises(PolicyViolationError):
        _sensitive_paths.load_sensitive_paths()


def test_inventory_cannot_omit_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A manifest that excludes its own path cannot authorize patches."""
    (tmp_path / "file").write_text("x")
    (tmp_path / "dir").mkdir()
    manifest = tmp_path / "inventory.json"
    manifest.write_text(json.dumps({"files": ["file"], "directories": ["dir"]}))
    monkeypatch.setattr(_sensitive_paths, "_INVENTORY", manifest)
    monkeypatch.setattr(_sensitive_paths, "_ROOT", tmp_path)
    with pytest.raises(PolicyViolationError, match="membership"):
        _sensitive_paths.load_sensitive_paths()


def test_symlink_inventory_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inventory symlink is rejected before it is read."""
    path = tmp_path / "actual.json"
    path.write_text("{}")
    link = tmp_path / "link.json"
    link.symlink_to(path)
    monkeypatch.setattr(_sensitive_paths, "_INVENTORY", link)
    with pytest.raises(PolicyViolationError, match="symlink"):
        _sensitive_paths.load_sensitive_paths()


def test_symlink_sensitive_entry_fails_closed(tmp_path: Path) -> None:
    """Existing entries cannot follow symlinks."""
    target = tmp_path / "real"
    target.write_text("x")
    (tmp_path / "link").symlink_to(target)
    with pytest.raises(PolicyViolationError, match="symlink"):
        _sensitive_paths._entries(tmp_path, ["link"], directories=False)  # noqa: SLF001
