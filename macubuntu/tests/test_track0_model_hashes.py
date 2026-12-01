"""Offline tests for mandatory signed model digests; no real model is loaded."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from celina_pkg import gear0_5_micro as micro
from celina_pkg import gear0_5_smolLM as smollm
from celina_pkg import model_integrity


@pytest.fixture
def signed_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Test-only ephemeral signer; never configure it as a deployment key."""
    private = tmp_path / "test-private.pem"
    public = tmp_path / "test-public.pem"
    manifest = tmp_path / "model-digests.json"
    signature = tmp_path / "model-digests.sig"
    subprocess.run(["/usr/bin/openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)], check=True, capture_output=True)
    subprocess.run(["/usr/bin/openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)], check=True, capture_output=True)
    monkeypatch.setattr(model_integrity, "MODEL_MANIFEST", manifest)
    monkeypatch.setattr(model_integrity, "MODEL_SIGNATURE", signature)
    monkeypatch.setattr(model_integrity, "PINNED_MODEL_PUBLIC_KEY", public.read_bytes())

    def sign(entries: dict[str, str]) -> None:
        manifest.write_text(json.dumps(entries, sort_keys=True), encoding="utf-8")
        subprocess.run(["/usr/bin/openssl", "pkeyutl", "-sign", "-inkey", str(private), "-rawin", "-in", str(manifest), "-out", str(signature)], check=True, capture_output=True)

    return sign


def _fake_loader(monkeypatch: pytest.MonkeyPatch, module: str, calls: list[str]) -> None:
    def load(*_args: object, **_kwargs: object) -> object:
        calls.append("called")
        return object()
    fake = SimpleNamespace(load_model=load, AutoModelForCausalLM=SimpleNamespace(from_pretrained=load))
    monkeypatch.setitem(sys.modules, module, fake)


@pytest.mark.parametrize("backend,module", [("fasttext", "fasttext"), ("smollm", "ctransformers")])
def test_micro_missing_hash_rejects_before_model_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, module: str,
) -> None:
    """An unprovisioned signing root cannot reach the model loader."""
    path = tmp_path / "model.bin"
    path.write_bytes(b"not a real model")
    calls: list[str] = []
    _fake_loader(monkeypatch, module, calls)
    monkeypatch.setattr(model_integrity, "PINNED_MODEL_PUBLIC_KEY", None)
    router = micro.Gear05MicroRouter(backend=backend, model_path=path)
    with pytest.raises(model_integrity.ModelIntegrityError):
        router.initialize()
    assert router._model is None
    assert calls == []


@pytest.mark.parametrize("backend,lock_id,env_var,module", [
    ("fasttext", "intent-fasttext", "CELINA_FASTTEXT_SHA256", "fasttext"),
    ("smollm", "smollm-135m-q4", "CELINA_SMOLLM_135M_SHA256", "ctransformers"),
])
def test_micro_hash_matches_or_rejects_before_fake_loader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signed_manifest,
    backend: str, lock_id: str, env_var: str, module: str,
) -> None:
    """Wrong signed digest and conflicting restrictions reject; valid signature permits only a fake."""
    path = tmp_path / "model.bin"
    path.write_bytes(b"dummy model")
    calls: list[str] = []
    _fake_loader(monkeypatch, module, calls)
    monkeypatch.delenv(env_var, raising=False)
    signed_manifest({lock_id: "0" * 64})
    with pytest.raises(model_integrity.ModelIntegrityError):
        micro.Gear05MicroRouter(backend=backend, model_path=path).initialize()
    assert calls == []
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    signed_manifest({lock_id: digest})
    monkeypatch.setenv(env_var, "not-a-digest")
    with pytest.raises(model_integrity.ModelIntegrityError):
        micro.Gear05MicroRouter(backend=backend, model_path=path).initialize()
    assert calls == []
    monkeypatch.setenv(env_var, digest)
    assert micro.Gear05MicroRouter(backend=backend, model_path=path).initialize() is True
    assert calls == ["called"]


def test_smollm_missing_hash_and_mismatch_rejects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signed_manifest,
) -> None:
    """The separate CLI runner also needs a matching signed entry."""
    path = tmp_path / "model.gguf"
    path.write_bytes(b"dummy model")
    runner = object.__new__(smollm.SmolLMRunner)
    lock_id = smollm.SMOLLM_MODELS[smollm.SMOLLM_MODEL]["lock_id"]
    env_var = smollm.SMOLLM_MODELS[smollm.SMOLLM_MODEL].get("digest_env")
    if env_var:
        monkeypatch.delenv(env_var, raising=False)
    signed_manifest({})
    with pytest.raises(model_integrity.ModelIntegrityError):
        runner._verify_model_hash(path)
    signed_manifest({lock_id: "0" * 64})
    with pytest.raises(model_integrity.ModelIntegrityError):
        runner._verify_model_hash(path)
    signed_manifest({lock_id: hashlib.sha256(path.read_bytes()).hexdigest()})
    assert runner._verify_model_hash(path) is True


def test_legacy_voice_boolean_interface_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unprovisioned key rejects a voice model without raising from legacy callers."""
    from celina_pkg import voice

    monkeypatch.setattr(model_integrity, "PINNED_MODEL_PUBLIC_KEY", None)
    monkeypatch.setattr(voice.config, "VOICES_DIR", tmp_path)
    monkeypatch.setattr(voice.config, "get_voice_for_lang", lambda _lang: "en_US-amy-medium")
    path = tmp_path / "en_US-amy-medium.onnx"
    path.write_bytes(b"dummy model")
    assert model_integrity.verify_model_hash(path, lock_id="piper-en_US-amy-medium-onnx") is False
    assert voice._piper_model_for_lang("en") is None


def test_legacy_boolean_interface_accepts_only_signed_matching_digest(
    tmp_path: Path, signed_manifest,
) -> None:
    path = tmp_path / "model"
    path.write_bytes(b"dummy model")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    signed_manifest({"fixture": digest})
    assert model_integrity.verify_model_hash(path, lock_id="fixture") is True
    path.write_bytes(b"changed")
    assert model_integrity.verify_model_hash(path, lock_id="fixture") is False
