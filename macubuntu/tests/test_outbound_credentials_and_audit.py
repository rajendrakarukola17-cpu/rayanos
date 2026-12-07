"""Exercise the cloud consent boundary and the local Gear 0 audit readers."""

import os
import stat

import pytest

from celina_pkg import gear0_audit, gear0_status, privacy


@pytest.mark.parametrize("strict,choice", [(True, "allow"), (True, "redact"), (False, "allow")])
@pytest.mark.parametrize(
    "payload,secret",
    [
        ('{"password":"synthetic value with spaces"}', "spaces"),
        (r'{"access_token":"test\"credential with spaces"}', "credential"),
        ("Authorization: Bearer example.test-token", "test-token"),
        ('{"Authorization": "Basic dGVzdDphYmM="}', "dGVzdDphYmM"),
        ("-----BEGIN PRIVATE KEY-----\nsynthetic_key_material", "synthetic_key_material"),
    ],
)
def test_credentials_do_not_leave_the_consent_boundary(
    monkeypatch, strict, choice, payload, secret
):
    monkeypatch.setattr(privacy.config, "STRICT_PRIVACY", strict)
    vault = privacy.RedactionVault()
    previews = []

    def consent(_summary, preview):
        previews.append(preview)
        return choice

    decision, outbound = privacy.evaluate_cloud_outbound(payload, "test", vault, consent_cb=consent)
    assert decision in {"redact", "allow"}
    assert secret not in vault.restore(outbound)
    assert all(secret not in preview for preview in previews)
    assert "1 SECRET" in vault.redaction_summary()


def test_audit_file_is_private_and_each_call_occupies_one_line(tmp_path, monkeypatch):
    log = tmp_path / "gear0.log"
    monkeypatch.setattr(gear0_audit, "_AUDIT_LOG", log)
    log.touch()
    log.chmod(0o644)
    gear0_audit.audit_log("first")
    gear0_audit.audit_log("second", "one\ntwo")
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert len(log.read_text().splitlines()) == 2
    assert gear0_status.status_audit_tail(1) == gear0_audit.audit_read(1)
    assert gear0_status.status_audit_tail(1).endswith("second — one two")
    assert gear0_status.status_audit_tail(0) == ""


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_neither_audit_reader_nor_writer_follows_links(tmp_path, monkeypatch, link):
    log = tmp_path / "gear0.log"
    target = tmp_path / "target"
    target.write_text("private fixture")
    getattr(os, "symlink" if link == "symlink" else "link")(target, log)
    monkeypatch.setattr(gear0_audit, "_AUDIT_LOG", log)
    gear0_audit.audit_log("entry")
    assert target.read_text() == "private fixture"
    assert "private fixture" not in gear0_audit.audit_read()
    assert "private fixture" not in gear0_status.status_audit_tail()


@pytest.mark.parametrize("choice", ["redact", "allow"])
@pytest.mark.legacy_in_process
def test_planner_cleans_goal_and_previous_tool_output(monkeypatch, tmp_path, choice):
    from celina_pkg import computer_use

    monkeypatch.setattr(privacy.config, "STRICT_PRIVACY", True)
    monkeypatch.setattr(privacy.config, "OPENROUTER_API_KEY", "synthetic")
    monkeypatch.setattr(computer_use.automation, "perceive_desktop", lambda **kw: ("screen", "fp"))
    monkeypatch.setattr(computer_use.time, "sleep", lambda _: None)
    prompts = []

    def planner(prompt, *, use_cloud, image_data_uri):
        assert use_cloud and image_data_uri is None
        prompts.append(prompt)
        if len(prompts) == 1:
            return {"action": "open_app", "args": {"app_name": "example"}}, None
        raise RuntimeError("unavailable: password=synthetic_error")

    monkeypatch.setattr(computer_use, "_query_planner", planner)
    with pytest.raises(RuntimeError, match="unavailable"):
        computer_use.autonomous_gui_task(
            "Find user@example.org password=synthetic_goal",
            lambda *_: "Authorization: Bearer synthetic_history",
            max_steps=2,
            approval_cb=lambda *_: True,
            consent_cb=lambda *_: choice,
            checkpoints_dir=tmp_path,
        )
    assert len(prompts) == 2
    assert all("synthetic_goal" not in p and "synthetic_history" not in p for p in prompts)
    assert ("user@example.org" in prompts[0]) == (choice == "allow")
    checkpoint = next(tmp_path.glob("*.json")).read_text()
    assert all(
        word not in checkpoint
        for word in ("synthetic_goal", "synthetic_history", "synthetic_error", "user@example.org")
    )
