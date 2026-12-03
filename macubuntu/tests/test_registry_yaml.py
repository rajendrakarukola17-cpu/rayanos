import copy
import logging
from pathlib import Path

import pytest
import yaml

from celina_pkg import specialist_registry as registry


@pytest.fixture
def registry_file(tmp_path, monkeypatch):
    path = tmp_path / "models.yaml"
    path.write_text(registry.REGISTRY_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(registry, "REGISTRY_PATH", path)
    return path


def test_yaml_loads_when_present(registry_file):
    assert registry.reload_registry() == registry._HARDCODED_SPECIALISTS
    assert len(registry.reload_registry()) == 29


def test_falls_back_when_yaml_missing(registry_file):
    registry_file.unlink()
    assert registry.reload_registry() == registry._HARDCODED_SPECIALISTS


def test_falls_back_when_yaml_malformed(registry_file, caplog):
    registry_file.write_text("specialists: [broken", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert registry.reload_registry() == registry._HARDCODED_SPECIALISTS
    assert len(caplog.records) == 1


def test_reload_picks_up_changes(registry_file):
    doc = yaml.safe_load(registry_file.read_text())
    doc["specialists"]["coder"]["enabled"] = False
    registry_file.write_text(yaml.safe_dump(doc), encoding="utf-8")
    changed = registry.reload_registry()
    assert changed["coder"]["enabled"] is False
    assert registry.SPECIALISTS["coder"]["enabled"] is True


def test_save_is_atomic(registry_file, monkeypatch):
    before = registry_file.read_bytes()
    data = copy.deepcopy(registry.SPECIALISTS)
    data["coder"]["enabled"] = False

    def fail(*args):
        raise OSError("replace failed")

    monkeypatch.setattr(registry.os, "replace", fail)
    with pytest.raises(OSError):
        registry.save_registry(data)
    assert registry_file.read_bytes() == before
    assert list(registry_file.parent.glob("*.tmp")) == []


def test_save_rejects_asymmetric_conflicts(registry_file):
    data = copy.deepcopy(registry.SPECIALISTS)
    data["coder"]["conflicts_with"].append("vision")
    before = registry_file.read_bytes()
    with pytest.raises(ValueError, match="conflict"):
        registry.save_registry(data)
    assert registry_file.read_bytes() == before


def test_save_roundtrip_preserves_main_brain(registry_file):
    before = yaml.safe_load(registry_file.read_text())["main_brain"]
    data = copy.deepcopy(registry.SPECIALISTS)
    data["coder"]["enabled"] = False
    registry.save_registry(data)
    assert registry.reload_registry() == data
    assert yaml.safe_load(registry_file.read_text())["main_brain"] == before


def test_yaml_duplicate_keys_rejected(registry_file):
    registry_file.write_text("specialists: {}\nspecialists: {}\nmain_brain: {}\n")
    assert registry.reload_registry() == registry._HARDCODED_SPECIALISTS


def test_disabled_specialists_not_candidates(monkeypatch):
    entries = copy.deepcopy(registry.SPECIALISTS)
    entries["coder"]["enabled"] = False
    monkeypatch.setattr(registry, "SPECIALISTS", entries)
    assert "coder" not in [item["name"] for item in registry.execution_specialists()]


def test_reload_returns_independent_fallback(registry_file):
    registry_file.unlink()
    data = registry.reload_registry()
    data["coder"]["enabled"] = False
    assert registry.reload_registry()["coder"]["enabled"] is True


def test_yaml_rejects_python_object_tags(registry_file, tmp_path):
    marker = tmp_path / "executed"
    registry_file.write_text(
        "!!python/object/apply:os.system ['touch " + str(marker) + "']", encoding="utf-8"
    )
    assert registry.reload_registry() == registry._HARDCODED_SPECIALISTS
    assert not marker.exists()
