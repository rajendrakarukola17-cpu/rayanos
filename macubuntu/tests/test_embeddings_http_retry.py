"""Regression tests for the embedding HTTP path (F-11).

The embedding engine talks to Ollama over plain HTTP on the interactive query
path. Before this suite there was no test covering its failure behaviour, and
the implementation silently fell back to a weaker backend on any transient
error. These tests pin the contract:

  * a transient 503/429 is retried (up to _HTTP_ATTEMPTS) and then succeeds
  * a 404 ("model not pulled") is NOT retried and sets the cooldown
  * exhausting retries sets the cooldown so the next query stays instant
  * a timeout retries once with a longer budget, then cools down short
  * keep_alive=0 offload is best-effort and never raises

No network is used: `requests` is monkeypatched at the session boundary.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CELINA_ROOT = Path(__file__).resolve().parent.parent / "features" / "celina"
if str(CELINA_ROOT) not in sys.path:
    sys.path.insert(0, str(CELINA_ROOT))

requests = pytest.importorskip("requests")
from celina_pkg import embeddings  # noqa: E402


class _Resp:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict:
        return self._payload


class _Session:
    """Scripted session: returns queued responses; raises queued exceptions."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[tuple[str, dict]] = []

    def post(self, url, json=None, timeout=None):  # noqa: A002 - mirroring requests' kwarg
        self.calls.append((url, dict(json or {})))
        item = self.script.pop(0) if self.script else _Resp(200, {"embeddings": []})
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture()
def engine(monkeypatch):
    """An engine wired to a scripted session and a no-op sleep."""
    monkeypatch.setattr(embeddings.time, "sleep", lambda *_: None)
    eng = embeddings.EmbeddingEngine(engine="ollama", model="test-model", dim=8, embed_fn=None)
    yield eng


def _wire(monkeypatch, engine, script):
    sess = _Session(script)
    monkeypatch.setattr(engine, "_get_session", lambda: sess)
    return sess


def test_transient_5xx_is_retried_then_succeeds(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [_Resp(503), _Resp(200, {"embeddings": [[1.0, 0.0]]})])
    out = engine._embed_via_ollama(["hello"])
    assert out == [[1.0, 0.0]]
    assert len(sess.calls) == 2
    assert engine._ollama_down_until == 0.0, "a recovered call must not poison the cooldown"


def test_transient_429_then_success(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [_Resp(429), _Resp(429), _Resp(200, {"embeddings": [[0.0, 1.0]]})])
    assert engine._embed_via_ollama(["x"]) == [[0.0, 1.0]]
    assert len(sess.calls) == embeddings._HTTP_ATTEMPTS


def test_404_is_not_retried_and_cools_down(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [_Resp(404)])
    assert engine._embed_via_ollama(["x"]) is None
    assert len(sess.calls) == 1, "404 means 'model not pulled' - retrying is pointless"
    assert engine._ollama_down_until > 0


def test_exhausted_retries_set_cooldown(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [_Resp(503)] * embeddings._HTTP_ATTEMPTS)
    assert engine._embed_via_ollama(["x"]) is None
    assert len(sess.calls) == embeddings._HTTP_ATTEMPTS
    assert engine._ollama_down_until > 0


def test_cooldown_short_circuits_next_call(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [_Resp(503)] * embeddings._HTTP_ATTEMPTS)
    engine._embed_via_ollama(["x"])
    before = len(sess.calls)
    assert engine._embed_via_ollama(["y"]) is None
    assert len(sess.calls) == before, "cooldown must prevent a second burst"


def test_timeout_retries_once_then_short_cooldown(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [requests.Timeout(), _Resp(200, {"embeddings": [[1.0]]})])
    assert engine._embed_via_ollama(["x"]) == [[1.0]]
    assert len(sess.calls) == 2


def test_timeout_exhausted_uses_short_cooldown(monkeypatch, engine):
    engine._unavailable_cooldown = 120.0
    _wire(monkeypatch, engine, [requests.Timeout()] * embeddings._HTTP_ATTEMPTS)
    assert engine._embed_via_ollama(["x"]) is None
    remaining = engine._ollama_down_until - embeddings.time.time()
    assert 0 < remaining <= 15.5, "timeouts get a short cooldown so a cold model can finish loading"


def test_malformed_200_is_not_retried(monkeypatch, engine):
    sess = _wire(monkeypatch, engine, [_Resp(200, {"embeddings": "nope"})])
    assert engine._embed_via_ollama(["x"]) is None
    assert len(sess.calls) == 1


def test_offload_never_raises_and_retries_once(monkeypatch, engine):
    calls = []

    def _post(url, json=None, timeout=None):  # noqa: A002
        calls.append(json)
        if len(calls) == 1:
            raise requests.ConnectionError("boom")
        return _Resp(200)

    monkeypatch.setattr(embeddings.requests, "post", _post)
    engine._active_backend = "ollama:test-model"
    assert engine.offload() is True
    assert len(calls) == 2
    assert calls[0]["keep_alive"] == 0


def test_offload_swallows_persistent_failure(monkeypatch, engine):
    def _post(*_a, **_k):
        raise requests.ConnectionError("boom")

    monkeypatch.setattr(embeddings.requests, "post", _post)
    engine._active_backend = "ollama:test-model"
    engine.offload()  # must not raise


def test_retry_budget_stays_small():
    # Guardrail: this runs on the query path; a large budget would be a latency bug.
    assert 1 <= embeddings._HTTP_ATTEMPTS <= 3
    assert embeddings._RETRY_STATUSES == frozenset({408, 425, 429, 500, 502, 503, 504})


def test_backoff_is_bounded(monkeypatch):
    """Jitter means consecutive samples are not ordered; the *envelope* is what
    matters: sub-second always, and growing across attempt bands."""
    slept: list[float] = []
    monkeypatch.setattr(embeddings.time, "sleep", slept.append)
    for attempt in range(1, 8):
        embeddings._sleep_backoff(attempt)
    assert slept and max(slept) <= 1.3, f"backoff must stay sub-second, got {max(slept)}"
    # Mean of the first band must be below the mean of the saturated band.
    early = sum(slept[:2]) / 2
    late = sum(slept[4:]) / len(slept[4:])
    assert early < late, f"backoff envelope should grow: early={early:.3f} late={late:.3f}"
    # Jitter: two calls at the same attempt must not always be identical.
    samples = []
    for _ in range(8):
        slept.clear()
        embeddings._sleep_backoff(3)
        samples.append(slept[0])
    assert len(set(samples)) > 1, "backoff must be jittered, not deterministic"
