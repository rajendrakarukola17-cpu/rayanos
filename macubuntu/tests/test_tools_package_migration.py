"""Regression checks for the dispatcher package conversion; no actuator runs."""

from pathlib import Path

import pytest

from celina_pkg import tools
from celina_pkg.selfimprove.l7._sensitive_paths import is_sensitive, load_sensitive_paths


def test_dispatcher_is_a_package_with_existing_tool_exports():
    assert Path(tools.__file__).name == "__init__.py"
    assert callable(tools.execute_tool)
    assert callable(tools.search_in_files)
    assert callable(tools.write_file)
    names = {entry["function"]["name"] for entry in tools.TOOL_SCHEMAS}
    assert len(names) == 106
    assert "write_file" in names
    assert tools._APPROVAL_TOOL_MAP["write_file"] is tools.write_file


def test_dispatcher_functions_resolve_monkeypatched_package_globals(monkeypatch, tmp_path):
    seen = []

    def fake_home_check(path):
        seen.append(path)
        return False

    monkeypatch.setattr(tools, "_is_within_home", fake_home_check)
    assert "inside your home" in tools.search_in_files("needle", str(tmp_path))
    assert seen == [tmp_path.resolve()]


def test_l7_protects_dispatcher_package_and_legacy_module_name():
    files, directories = load_sensitive_paths()
    assert is_sensitive("features/celina/celina_pkg/tools/__init__.py", files, directories)
    assert is_sensitive("features/celina/celina_pkg/tools/future_domain.py", files, directories)
    assert is_sensitive("features/celina/celina_pkg/tools.py", files, directories)
    assert not is_sensitive("features/celina/celina_pkg/tools-extra/new.py", files, directories)


@pytest.mark.real_fail_closed  # asserts the unbacked-callback denial; needs the real fail-closed path
def test_direct_sensitive_write_remains_denied_without_broker(tmp_path, monkeypatch):
    monkeypatch.setattr(tools.config, "HOME", tmp_path)
    monkeypatch.setenv("CELINA_WORKSPACE_DIR", str(tmp_path))
    target = tmp_path / "should-not-exist"
    result = tools.write_file(str(target), "fixture", approval_cb=lambda *_: True)
    assert "denied" in result.lower()
    assert not target.exists()
