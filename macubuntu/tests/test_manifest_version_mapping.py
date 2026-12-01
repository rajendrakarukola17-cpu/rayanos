"""Offline regression checks for the version-to-manifest field mapping."""
import importlib.util
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def verifier(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / "tools" / "manifest_integrity.py"
    spec = importlib.util.spec_from_file_location("manifest_integrity_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = {
        "celina_version": "4.4", "manifest_version": "1.0",
        "integrity": {"signed_by": "test", "schema_version": "1.0", "default_policy": "deny"},
    }
    manifest["integrity"]["sha256"] = module.canonical_hash(manifest)
    manifest_path = tmp_path / "a.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    checksum = tmp_path / "a.sha256"
    checksum.write_text(hashlib.sha256(manifest_path.read_bytes()).hexdigest() + "\n", encoding="ascii")
    (tmp_path / "version.toml").write_text(
        '[celina]\nversion = "4.4"\n[manifest]\nversion = "1.0"\n', encoding="utf-8",
    )
    monkeypatch.setattr(module, "MANIFEST", manifest_path)
    monkeypatch.setattr(module, "RAW_CHECKSUM", checksum)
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
    assert sum(field in msg and "version drift" in msg for msg in messages) == 1


def test_hash_tampering_still_fails(verifier):
    module, tmp_path = verifier
    manifest = json.loads((tmp_path / "a.json").read_text())
    manifest["celina_version"] = "9.9"
    manifest_path = tmp_path / "a.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    checksum = tmp_path / "a.sha256"
    checksum.write_text(hashlib.sha256(manifest_path.read_bytes()).hexdigest() + "\n", encoding="ascii")
    ok, messages = module.verify()
    assert not ok
    assert any("canonical hash mismatch" in message for message in messages)


def test_invalid_version_toml_is_reported_without_changing_integrity_result(verifier):
    module, tmp_path = verifier
    (tmp_path / "version.toml").write_text("[bad", encoding="utf-8")
    ok, messages = module.verify()
    assert ok
    assert any("Could not check version.toml" in msg for msg in messages)


def test_incomplete_signature_request_still_fails(verifier, tmp_path):
    module, _ = verifier
    ok, messages = module.verify(pubkey=tmp_path / "missing.pem")
    assert not ok
    assert any("--pubkey and --sig must both" in msg for msg in messages)


def test_missing_manifest_or_checksum_fails_closed(verifier, tmp_path):
    module, _ = verifier
    (tmp_path / "a.sha256").unlink()
    ok, messages = module.verify()
    assert not ok
    assert any("checksum" in message for message in messages)
    (tmp_path / "a.json").unlink()
    ok, messages = module.verify()
    assert not ok
    assert any("manifest" in message.lower() for message in messages)


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_valid_signature_and_recomputed_hash_tampering(verifier, tmp_path):
    module, _ = verifier
    private, public, signature = (tmp_path / name for name in ("private.pem", "public.pem", "manifest.sig"))
    for command in (
        ["openssl", "genpkey", "-algorithm", "Ed25519", "-out", str(private)],
        ["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
        ["openssl", "pkeyutl", "-sign", "-inkey", str(private), "-rawin", "-in", str(module.MANIFEST), "-out", str(signature)],
    ):
        subprocess.run(command, check=True, capture_output=True, timeout=30)
    ok, messages = module.verify(pubkey=public, sig=signature)
    assert ok, messages
    data = json.loads(module.MANIFEST.read_text())
    data["celina_version"] = "9.9"
    data["integrity"]["sha256"] = module.canonical_hash(data)
    module.MANIFEST.write_text(json.dumps(data), encoding="utf-8")
    module.RAW_CHECKSUM.write_text(hashlib.sha256(module.MANIFEST.read_bytes()).hexdigest() + "\n", encoding="ascii")
    ok, messages = module.verify(pubkey=public, sig=signature)
    assert not ok
    assert any("signature verification FAILED" in message for message in messages)
