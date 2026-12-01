"""Gate 47: direct skill replay must not accept a Boolean as authority."""

import pytest

pytestmark = pytest.mark.fail_closed_boundary

from celina_pkg import skills


def test_unbacked_skill_callback_denies_before_store_and_executor(monkeypatch):
    """A true callback cannot touch the store, callback or fake executor."""
    calls = []

    def forbidden(*_args, **_kwargs):
        calls.append("called")
        raise AssertionError("guard ran too late")

    monkeypatch.setattr(skills.memory, "get_db", forbidden)
    result = skills.run_skill("fixture", forbidden, approval_cb=lambda *_: calls.append("callback") or True)
    assert "denied" in result.lower()
    assert calls == []
