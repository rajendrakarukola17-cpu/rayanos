"""RY-06 sink coverage: the Edge0 inference child process carries the request id.

`command_runner.build_child_env` stamps `CELINA_REQUEST_ID` into a child's
environment when one is bound (and returns ``None`` when nothing is bound, so
plain ``subprocess`` inheritance is preserved). ``run_command`` adopted it in
PR #157, but the long-lived processes -- the ones that outlive the request that
spawned them -- were left alone.

Edge0 is the sharp case. It builds a literal ``env={**os.environ, ...}``, which
means the child gets a *copy* of the environment rather than an inherited one,
so a ContextVar bound in the parent can never reach it. When the inference
server outlives the request, any log line or receipt it writes afterwards is
unattributable. This test pins that it now carries the id.

The assertion is on the environment actually handed to ``Popen``, not on a
helper in isolation -- a helper that works but is not wired in would pass the
weaker test and still leave the child unstamped.
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from celina_pkg import events


class _FakeProc:
    """Stands in for `Popen`; records the env it was given."""

    def __init__(self, args: list[str], **kwargs: Any) -> None:
        self.args = args
        self.env = kwargs.get("env")
        self.pid = 4242
        self.stdout = None
        self.stderr = None

    def poll(self) -> int:
        # Non-None would make start() treat the spawn as a failure.
        return None

    def terminate(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0


class TestEdge0ChildCarriesRequestId:
    def test_popen_env_includes_the_bound_request_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict[str, Any] = {}

        def fake_popen(args: list[str], **kwargs: Any) -> _FakeProc:
            captured["env"] = kwargs.get("env")
            return _FakeProc(args, **kwargs)

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        # start() sleeps 2s to let the server come up; not our concern here.
        monkeypatch.setattr("celina_pkg.edge0_inference.time.sleep", lambda _s: None)
        # start() returns early unless the binary is found; pretend it is.
        monkeypatch.setattr(
            "celina_pkg.edge0_inference.Edge0Inference.is_available",
            property(lambda _self: True),
        )

        from celina_pkg.edge0_inference import Edge0Inference, Edge0Config

        token = events.set_request_id("RID-edge0-0001")
        try:
            engine = Edge0Inference(config=Edge0Config())
            engine.start()
        finally:
            events.reset_request_id(token)

        env = captured.get("env")
        assert env is not None, "Popen must be given an explicit env (it copies os.environ)"
        assert env.get("CELINA_REQUEST_ID") == "RID-edge0-0001", (
            f"Edge0 child env is missing the request id: {env.get('CELINA_REQUEST_ID')!r}"
        )

    def test_existing_env_entries_and_path_survive(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The helper must not clobber PATH or Edge0's own variable."""
        captured: dict[str, Any] = {}

        def fake_popen(args: list[str], **kwargs: Any) -> _FakeProc:
            captured["env"] = kwargs.get("env")
            return _FakeProc(args, **kwargs)

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        monkeypatch.setattr("celina_pkg.edge0_inference.time.sleep", lambda _s: None)
        # start() returns early unless the binary is found; pretend it is.
        monkeypatch.setattr(
            "celina_pkg.edge0_inference.Edge0Inference.is_available",
            property(lambda _self: True),
        )
        monkeypatch.setenv("PATH", "/usr/bin:/bin")

        from celina_pkg.edge0_inference import Edge0Inference, Edge0Config

        token = events.set_request_id("RID-edge0-0002")
        try:
            engine = Edge0Inference(config=Edge0Config())
            engine.start()
        finally:
            events.reset_request_id(token)

        env = captured["env"]
        assert env.get("PATH") == "/usr/bin:/bin", "PATH must be preserved"
        assert "EDGE0_ACTIVE_RAM_GB" in env, "Edge0's own variable must survive"

    def test_no_request_id_bound_leaves_env_untouched(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With nothing bound, behaviour must be as before -- no stray key."""
        captured: dict[str, Any] = {}

        def fake_popen(args: list[str], **kwargs: Any) -> _FakeProc:
            captured["env"] = kwargs.get("env")
            return _FakeProc(args, **kwargs)

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        monkeypatch.setattr("celina_pkg.edge0_inference.time.sleep", lambda _s: None)
        # start() returns early unless the binary is found; pretend it is.
        monkeypatch.setattr(
            "celina_pkg.edge0_inference.Edge0Inference.is_available",
            property(lambda _self: True),
        )

        from celina_pkg.edge0_inference import Edge0Inference, Edge0Config

        engine = Edge0Inference(config=Edge0Config())
        engine.start()

        env = captured["env"]
        assert "CELINA_REQUEST_ID" not in env, "no id is bound, so none should be injected"
        assert "EDGE0_ACTIVE_RAM_GB" in env, "Edge0's own variable must still be set"
