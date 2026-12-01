"""Offline migration regressions; signatures use only temporary keys and fixtures."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from celina_pkg.selfimprove.l7._sensitive_paths import is_sensitive, load_sensitive_paths

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "features/celina/config/celina-capabilities.json"
CHECKSUM = ROOT / "features/celina/config/celina-capabilities.sha256"
LEGACY = ROOT / "system/capabilities/celina-capabilities.json"


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_only_one_project_capability_json_and_matching_raw_checksum():
    assert CANONICAL.is_file()
    assert not LEGACY.exists()
    manifests = {
        p
        for p in ROOT.rglob("celina-capabilities.json")
        if "audit-reports" not in p.relative_to(ROOT).parts
    }
    assert manifests == {CANONICAL}
    assert CHECKSUM.read_text(encoding="ascii").strip() == _digest(CANONICAL)


def test_new_checksum_and_reserved_legacy_path_are_l7_sensitive():
    files, directories = load_sensitive_paths()
    for path in (
        "features/celina/config/celina-capabilities.sha256",
        "system/capabilities/manifest.sha256",
        "system/capabilities/celina-capabilities.json",
    ):
        assert is_sensitive(path, files, directories)


@pytest.fixture
def verifier(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "capability_verifier_migration_test", ROOT / "tools/manifest_integrity.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = tmp_path / "celina-capabilities.json"
    checksum = tmp_path / "celina-capabilities.sha256"
    manifest.write_bytes(CANONICAL.read_bytes())
    checksum.write_text(_digest(manifest) + "\n", encoding="ascii")
    monkeypatch.setattr(module, "MANIFEST", manifest, raising=False)
    monkeypatch.setattr(module, "RAW_CHECKSUM", checksum, raising=False)
    monkeypatch.setattr(module, "VERSION_TOML", tmp_path / "no-version.toml")
    return module, manifest, checksum


def test_verifier_accepts_valid_canonical_fixture(verifier):
    module, _, _ = verifier
    ok, messages = module.verify()
    assert ok, messages


@pytest.mark.parametrize("mode", ["missing", "malformed", "wrong", "raw-drift", "missing-manifest"])
def test_verifier_rejects_missing_or_corrupt_raw_inputs(verifier, mode):
    module, manifest, checksum = verifier
    if mode == "missing":
        checksum.unlink()
    elif mode == "malformed":
        checksum.write_text("not-a-digest\n", encoding="ascii")
    elif mode == "wrong":
        checksum.write_text("0" * 64 + "\n", encoding="ascii")
    elif mode == "raw-drift":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    else:
        manifest.unlink()
    ok, messages = module.verify()
    assert not ok, messages


def test_internal_hash_still_checked_if_raw_checksum_recomputed(verifier):
    module, manifest, checksum = verifier
    data = json.loads(manifest.read_text())
    data["celina_version"] = "9.9"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    checksum.write_text(_digest(manifest) + "\n", encoding="ascii")
    ok, messages = module.verify()
    assert not ok
    assert any("canonical hash mismatch" in message for message in messages)


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_signature_rejects_tampering_even_if_both_hashes_are_recomputed(verifier, tmp_path):
    module, manifest, checksum = verifier
    private, public, signature = (
        tmp_path / name for name in ("private.pem", "public.pem", "manifest.sig")
    )
    for command in (
        ["openssl", "genpkey", "-algorithm", "Ed25519", "-out", str(private)],
        ["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
        [
            "openssl",
            "pkeyutl",
            "-sign",
            "-inkey",
            str(private),
            "-rawin",
            "-in",
            str(manifest),
            "-out",
            str(signature),
        ],
    ):
        subprocess.run(command, check=True, capture_output=True, timeout=30)
    ok, messages = module.verify(pubkey=public, sig=signature)
    assert ok, messages
    data = json.loads(manifest.read_text())
    data["celina_version"] = "9.9"
    data["integrity"]["sha256"] = module.canonical_hash(data)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    checksum.write_text(_digest(manifest) + "\n", encoding="ascii")
    ok, messages = module.verify(pubkey=public, sig=signature)
    assert not ok
    assert any("signature verification FAILED" in message for message in messages)


def test_selfimprove_probe_detects_raw_drift_and_degraded_checker(tmp_path):
    from celina_pkg.selfimprove.wiring._eval_config import _manifest_copies

    def run(argv, *, cwd, timeout):
        return subprocess.run(argv, cwd=cwd, timeout=timeout, text=True, capture_output=True)

    def fake_clean(argv, *, cwd, timeout):
        return subprocess.CompletedProcess(argv, 0, "all clear", "")

    assert _manifest_copies(tmp_path / "real", ROOT, run).passed
    assert not _manifest_copies(tmp_path / "fake", ROOT, fake_clean).passed


def test_preflight_keeps_raw_checksum_and_semantic_checks(tmp_path):
    # Execute only the Python parity gate, never host installation stages.
    repo = tmp_path / "repo"
    dest = repo / "features/celina"
    dest.parent.mkdir(parents=True)
    shutil.copytree(ROOT / "features/celina", dest, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / "version.toml", repo / "version.toml")
    home = tmp_path / "home"
    home.mkdir()
    env = os.environ.copy()
    env.update(
        REPO_DIR=str(repo),
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local/share"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    text = (ROOT / "stages/00-preflight.sh").read_text(encoding="utf-8")
    # Split on the heredoc opener only. The interpreter is deliberately not part
    # of the anchor: Stage 00 runs the gate through $PY_BIN (which defaults to
    # python3 but is overridable), and this test only cares about the Python
    # body being exercised.
    script = text.split("- <<'PY' || gate_rc=$?\n", 1)[1].split("\nPY\n", 1)[0]

    def gate():
        return subprocess.run(
            [sys.executable, "-c", script],
            cwd=repo,
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
        )

    clean = gate()
    assert clean.returncode == 0, clean.stderr
    path = dest / "config/celina-capabilities.json"
    digest = path.with_suffix(".sha256")
    original = path.read_bytes()
    path.write_bytes(original + b"\n")
    changed = gate()
    assert changed.returncode != 0 and "raw checksum mismatch" in changed.stderr
    data = json.loads(original)
    tool = next(iter(data["tools"]))
    data["tools"][tool]["fs_scope"] = "proc_sys_ro"
    obj = {key: value for key, value in data.items() if key != "integrity"}
    data["integrity"]["sha256"] = hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    path.write_text(json.dumps(data), encoding="utf-8")
    digest.write_text(_digest(path) + "\n", encoding="ascii")
    rejected = gate()
    assert rejected.returncode != 0 and "fs_scope vocabulary" in rejected.stderr


def test_full_config_validator_checks_checksum_without_altering_file_mode(tmp_path):
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    shutil.copyfile(ROOT / "tools/validate_configs.py", repo / "tools/validate_configs.py")
    (repo / "features/celina").mkdir(parents=True)
    shutil.copytree(ROOT / "features/celina/config", repo / "features/celina/config")
    script = repo / "tools/validate_configs.py"

    def validate():
        return subprocess.run(
            [sys.executable, str(script)], cwd=repo, text=True, capture_output=True, timeout=30
        )

    clean = validate()
    assert clean.returncode == 0, clean.stderr
    path = repo / "features/celina/config/celina-capabilities.json"
    path.write_bytes(path.read_bytes() + b"\n")
    drift = validate()
    assert drift.returncode != 0 and "raw checksum mismatch" in drift.stderr
    path.with_suffix(".sha256").unlink()
    missing = validate()
    assert (
        missing.returncode != 0 and "cannot read capability manifest or checksum" in missing.stderr
    )


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_signature_checks_same_bytes_as_hashes_even_if_path_is_replaced(
    verifier, tmp_path, monkeypatch
):
    module, manifest, checksum = verifier
    private, public, signature = (
        tmp_path / name for name in ("race-private.pem", "race-public.pem", "race.sig")
    )
    for command in (
        ["openssl", "genpkey", "-algorithm", "Ed25519", "-out", str(private)],
        ["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
        [
            "openssl",
            "pkeyutl",
            "-sign",
            "-inkey",
            str(private),
            "-rawin",
            "-in",
            str(manifest),
            "-out",
            str(signature),
        ],
    ):
        subprocess.run(command, check=True, capture_output=True, timeout=30)
    signed_bytes = manifest.read_bytes()
    data = json.loads(signed_bytes)
    data["celina_version"] = "9.9"
    data["integrity"]["sha256"] = module.canonical_hash(data)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    checksum.write_text(_digest(manifest) + "\n", encoding="ascii")
    original_run = subprocess.run

    def replace_manifest_then_verify(argv, **kwargs):
        manifest.write_bytes(signed_bytes)
        return original_run(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", replace_manifest_then_verify)
    ok, messages = module.verify(pubkey=public, sig=signature)
    assert not ok, messages
    assert any("signature verification FAILED" in message for message in messages)
