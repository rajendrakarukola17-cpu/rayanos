"""Offline regression checks for the version-to-manifest field mapping."""
import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def verifier(tmp_path, monkeypatch):
    path = Path("/home/user/macubuntu/tools/manifest_integrity.py")
    spec = importlib.util.spec_from_file_location("manifest_integrity_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = {
        "celina_version": "4.4", "manifest_version": "1.0",
        "integrity": {"signed_by": "test", "schema_version": "1.0", "default_policy": "deny"},
    }
    manifest["integrity"]["sha256"] = module.canonical_hash(manifest)
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "version.toml").write_text(
        '[celina]\nversion = "4.4"\n[manifest]\nversion = "1.0"\n', encoding="utf-8",
    )
    monkeypatch.setattr(module, "MANIFEST_A", tmp_path / "a.json")
    monkeypatch.setattr(module, "MANIFEST_B", tmp_path / "b.json")
    monkeypatch.setattr(module, "VERSION_TOML", tmp_path / "version.toml")
    return module, tmp_path


def test_distinct_correct_versions_do_not_report_drift(verifier):
    module, _ = verifier
    ok, messages = module.verify()
    assert ok
    assert not any("version drift" in message for message in messages)


@pytest.mark.parametrize(("section", "new_version", "field"), [
    ("celina", "4.5", "celina_version"), ("manifest", "1.1", "manifest_version"),
])
def test_real_field_version_mismatch_is_still_reported(verifier, section, new_version, field):
    module, tmp_path = verifier
    versions = {"celina": "4.4", "manifest": "1.0"}
    versions[section] = new_version
    (tmp_path / "version.toml").write_text(
        ''.join(f'[{key}]\nversion = "{value}"\n' for key, value in versions.items()), encoding="utf-8",
    )
    ok, messages = module.verify()
    assert ok  # Version drift remains a warning, not an integrity failure.
    assert sum(field in msg and "version drift" in msg for msg in messages) == 2


def test_hash_tampering_still_fails(verifier):
    module, tmp_path = verifier
    manifest = json.loads((tmp_path / "a.json").read_text())
    manifest["celina_version"] = "9.9"
    for name in ("a.json", "b.json"):
        (tmp_path / name).write_text(json.dumps(manifest), encoding="utf-8")
    ok, messages = module.verify()
    assert not ok
    assert any("canonical hash mismatch" in message for message in messages)
