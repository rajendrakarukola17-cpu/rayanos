"""Calendar text escape/unescape regression tests; no real calendar or UI."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import calendar_bridge


@pytest.mark.parametrize("text", [
    r"literal\ntext",
    r"literal\Ntext",
    r"literal\,text",
    r"literal\;text",
    r"one\\ntwo",
    "actual\nnewline",
    "literal\\n and actual\nnewline",
    r"C:\notes\new; room, 4",
    "prefix" + "éఅ🗓\\n,;" * 18 + "suffix",
])
@pytest.mark.parametrize("field", ["title", "location", "description"])
def test_calendar_preserves_literal_backslashes_on_round_trip(tmp_path, text, field, fake_calendar_issuer):
    values = {"title": "Review", "location": "Room", "description": "Notes"}
    values[field] = text
    # The event writer intentionally limits title and description lengths.
    assert len(text) <= (160 if field == "title" else 500)
    path = tmp_path / "calendar.ics"
    result = calendar_bridge.create_calendar_event(
        values["title"], "2026-11-16 10:00", location=values["location"],
        description=values["description"], ics_path=path, approval_cb=lambda *_: True,
    )
    assert "Created calendar event" in result
    events = calendar_bridge.parse_ics_events(path.read_text(encoding="utf-8"))
    assert len(events) == 1
    assert getattr(events[0], "summary" if field == "title" else field) == text


@pytest.mark.parametrize("encoded,decoded", [
    (r"one\ntwo", "one\ntwo"),
    (r"one\Ntwo", "one\ntwo"),
    (r"one\,two", "one,two"),
    (r"one\;two", "one;two"),
    (r"one\\two", r"one\two"),
    (r"one\\ntwo", r"one\ntwo"),
    (r"one\xtwo", r"one\xtwo"),
    ("one\\", "one\\"),
])
def test_unescape_processes_each_escape_once(encoded, decoded):
    assert calendar_bridge._unescape_ics(encoded) == decoded


def test_mixed_escape_sequences_round_trip_deterministic_samples():
    rng = random.Random(47)
    alphabet = "abcNn,;\\éఅ🗓\n"
    for _ in range(300):
        text = "start" + "".join(rng.choice(alphabet) for _ in range(rng.randrange(80))) + "end"
        assert calendar_bridge._unescape_ics(calendar_bridge._escape_ics(text)) == text
