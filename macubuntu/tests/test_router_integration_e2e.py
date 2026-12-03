"""Gate 4: End-to-end integration test from voice ASR -> emotion capture -> router -> TTS -> telemetry."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

_CELINA_DIR = Path(__file__).resolve().parents[1] / "features" / "celina"
if str(_CELINA_DIR) not in sys.path:
    sys.path.insert(0, str(_CELINA_DIR))

from celina_pkg import router, telemetry, voice  # noqa: E402


def test_e2e_voice_emotion_router_tts_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    voice.reset_user_emotion()

    wav = tmp_path / "utterance.wav"
    wav.write_bytes(b"RIFFfakewav")

    # Mock ASR model layer (SenseVoiceSmall returns <|SAD|>)
    monkeypatch.setattr(voice, "stop_speaking", lambda: None)
    monkeypatch.setattr(voice, "record_until_silence", lambda on_status=None: (str(wav), None))
    monkeypatch.setattr(
        voice,
        "transcribe_with_emotion",
        lambda _audio: {
            "text": "2+2",
            "language": "en",
            "emotion": "<|SAD|>",
            "events": [],
        },
    )

    # Record TTS call
    spoken: list[dict] = []

    def _fake_speak(text, enabled=None, lang=None, on_done=None, emotion_tag=None):
        spoken.append({"text": text, "emotion_tag": emotion_tag, "lang": lang})

    monkeypatch.setattr(voice, "speak_text", _fake_speak)

    # Run ASR
    transcript, err = voice.listen_and_transcribe()
    assert err is None
    assert transcript == "2+2"
    assert voice.last_user_emotion() == "<|SAD|>"

    # Run router.ask()
    cr = router.CelinaRouter()
    reply, src = cr.ask(transcript, mode="local", dry_run=True)
    assert reply == "4"
    assert src.startswith("L0")
    assert cr.route_result["user_emotion"] == "<|SAD|>"

    # Derive emotion tag and call TTS
    expected_tag = voice.infer_emotion_tag("<|SAD|>")
    resolved_tag = router._resolve_speak_emotion(cr)
    assert resolved_tag == expected_tag

    voice.speak_text(reply, enabled=True, lang="en", emotion_tag=resolved_tag)
    assert len(spoken) == 1
    assert spoken[0]["emotion_tag"] == expected_tag

    # Verify telemetry row in SQLite and weekly_rollup
    db_path = tmp_path / "celina" / "telemetry" / "request_log.db"
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT resolved_at FROM request_log").fetchall()
    finally:
        conn.close()
    assert len(rows) >= 1
    assert rows[-1][0] in {"L0", "L1", "L3", "L4"}

    rollup = telemetry.weekly_rollup()
    assert rollup["local_resolution_rate"] > 0.0
