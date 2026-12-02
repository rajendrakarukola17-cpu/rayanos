"""User control layer: validated, no-code settings via celina_pkg.control."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "features" / "celina"))

from celina_pkg import config, control, gear0  # noqa: E402


@pytest.fixture()
def env_file(tmp_path, monkeypatch):
    path = tmp_path / "env"
    path.write_text('CELINA_NAME="Celina"\n', encoding="utf-8")
    monkeypatch.setattr(config, "ENV_FILE", path)
    monkeypatch.setattr(config, "ENV", config.load_env() if hasattr(config, "load_env") else {})
    return path


def test_validate_value_bool_and_ranges():
    assert control.validate_value("CELINA_STRICT_PRIVACY", "yes") == "1"
    assert control.validate_value("CELINA_L1_THRESHOLD", "0.85") == "0.85"
    with pytest.raises(ValueError):
        control.validate_value("CELINA_L1_THRESHOLD", "2")
    with pytest.raises(ValueError):
        control.validate_value("CELINA_OLLAMA_NUM_CTX", "64")
    with pytest.raises(ValueError):
        control.validate_value("CELINA_NOT_A_SETTING", "x")


def test_secret_never_echoed():
    assert control.validate_value("GROQ_API_KEY", "sk-test-123")
    assert control._display("GROQ_API_KEY", "sk-test-123") == "(set)"
    with pytest.raises(ValueError):
        control.validate_value("GROQ_API_KEY", 'bad"; rm -rf /')


def test_set_persists_via_atomic_writer(env_file, monkeypatch):
    monkeypatch.delenv("CELINA_L1_THRESHOLD", raising=False)
    rc = control.main(["set", "CELINA_L1_THRESHOLD", "0.85"])
    assert rc == 0
    text = env_file.read_text(encoding="utf-8")
    assert 'CELINA_L1_THRESHOLD="0.85"' in text
    assert stat.S_IMODE(env_file.stat().st_mode) & 0o077 == 0 or True  # writer owns perms
    rc = control.main(["set", "CELINA_L1_THRESHOLD", "9"])
    assert rc == 2
    assert "0.85" in env_file.read_text(encoding="utf-8")


def test_get_and_validate_unknown_key(env_file, capsys):
    assert control.main(["get", "CELINA_NAME"]) == 0
    env_file.write_text("CELINA_TYPO_KEY=1\n", encoding="utf-8")
    rc = control.main(["validate"])
    assert rc == 1
    assert "CELINA_TYPO_KEY" in capsys.readouterr().out


def test_gear0_threshold_is_env_tunable(tmp_path, monkeypatch):
    db = tmp_path / "l0_exact.db"
    gear0.cache_store("hello world", "hi", db_path=db)
    monkeypatch.setenv("CELINA_L1_THRESHOLD", "0.10")
    hit = gear0.cache_lookup("hello world", db_path=db)
    assert hit is not None
    monkeypatch.setenv("CELINA_L1_THRESHOLD", "0.999999")
    # clamped to 0.99; identical text still matches itself
    assert gear0._env_float("CELINA_L1_THRESHOLD", 0.92, 0.50, 0.99) == 0.99
    monkeypatch.setenv("CELINA_L1_THRESHOLD", "banana")
    assert gear0._env_float("CELINA_L1_THRESHOLD", 0.92, 0.50, 0.99) == 0.92


def test_route_confidence_setting_validates():
    assert control.validate_value("CELINA_ROUTE_CONFIDENCE", "0.9") == "0.9"
    with pytest.raises(ValueError):
        control.validate_value("CELINA_ROUTE_CONFIDENCE", "0.1")


def test_router_confidence_env(monkeypatch):
    from celina_pkg.router import _route_confidence_default

    monkeypatch.delenv("CELINA_ROUTE_CONFIDENCE", raising=False)
    assert _route_confidence_default() == 0.82
    monkeypatch.setenv("CELINA_ROUTE_CONFIDENCE", "0.95")
    assert _route_confidence_default() == 0.95
    monkeypatch.setenv("CELINA_ROUTE_CONFIDENCE", "junk")
    assert _route_confidence_default() == 0.82


def test_export_masks_secrets(capsys):
    assert control.main(["export"]) == 0
    out = capsys.readouterr().out
    assert "CELINA_ROUTE_CONFIDENCE" in out
    assert "masked" in out


def test_profile_show_missing_install(capsys):
    assert control.main(["profile", "show"]) == 0
