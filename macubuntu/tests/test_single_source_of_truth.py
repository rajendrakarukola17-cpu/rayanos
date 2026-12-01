"""Static checks for single-source project assets."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_celina_island_extension_has_one_canonical_source():
    canonical = ROOT / "system/gnome/extensions/celina-island@macubuntu.org"
    legacy = ROOT / "extensions/celina-island@macubuntu"
    assert canonical.is_dir()
    assert (canonical / "extension.js").is_file()
    assert (canonical / "approvalCard.js").is_file()
    assert not legacy.exists(), "remove the redundant legacy extension source"


def test_no_orphan_root_celina_tree():
    assert not (ROOT / "celina").exists()


def test_active_protected_hashes_match_without_removing_audit_evidence():
    manifest = ROOT / "selfimprove/protected_hashes.json"
    pins = json.loads(manifest.read_text(encoding="utf-8"))
    assert len(pins) == 6
    for path, expected in pins.items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected, path
    # Audit artifacts are historical evidence, not active runtime manifests.
    active = {path for path in ROOT.rglob("protected_hashes.json")
              if "audit-reports" not in path.relative_to(ROOT).parts}
    assert active == {manifest}


def test_autonomy_self_healing_has_canonical_module():
    autonomy = ROOT / "features/celina/celina_pkg/autonomy"
    assert (autonomy / "self_healing.py").is_file()
    assert list(autonomy.rglob("self_healing.py")) == [autonomy / "self_healing.py"]


def test_per_tool_registry_is_retained_as_registry_not_json_checksum():
    path = ROOT / "system/capabilities/manifest.sha256"
    rows = [line.split("|") for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]
    assert rows and all(len(row) == 6 for row in rows)
    assert any(row[0].strip() == "approve_quarantined_skill" for row in rows)
