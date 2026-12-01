"""Calendar text encoding regression tests; only temporary calendar files."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import calendar_bridge


@pytest.mark.parametrize("newline", ["\r", "\n", "\r\n"])
@pytest.mark.parametrize("field", ["title", "location", "description"])
def test_event_text_cannot_add_calendar_lines(tmp_path, newline, field, fake_calendar_issuer):
    payload = newline.join([
        "Legitimate text", "END:VEVENT", "BEGIN:VEVENT",
        "DTSTART:20261117T120000", "SUMMARY:Injected", "END:VEVENT",
        "BEGIN:VEVENT", "DTSTART:20261116T100000", "SUMMARY:Tail",
    ])
    values = {"title": "Review", "location": "Room", "description": "Notes"}
    values[field] = payload
    path = tmp_path / "calendar.ics"
    result = calendar_bridge.create_calendar_event(
        values["title"], "2026-11-16 10:00", location=values["location"],
        description=values["description"], ics_path=path, approval_cb=lambda *_: True,
    )
    assert "Created calendar event" in result
    raw = path.read_bytes().decode("utf-8")
    lines = calendar_bridge._unfold_ics_lines(raw)
    assert lines.count("BEGIN:VEVENT") == 1
    assert lines.count("END:VEVENT") == 1
    assert "SUMMARY:Injected" not in lines
    assert len(calendar_bridge.parse_ics_events(raw)) == 1
    # No raw CR inside text: every CR must be part of the line-ending CRLF.
    assert "\r" not in raw.replace("\r\n", "")


@pytest.mark.parametrize("newline", ["\r", "\n", "\r\n"])
@pytest.mark.parametrize("field", ["title", "location", "description"])
def test_newlines_are_preserved_as_calendar_text(tmp_path, newline, field, fake_calendar_issuer):
    values = {"title": "Review", "location": "Room", "description": "Notes"}
    values[field] = "first" + newline + "second"
    path = tmp_path / "calendar.ics"
    result = calendar_bridge.create_calendar_event(
        values["title"], "2026-11-16 10:00", location=values["location"],
        description=values["description"], ics_path=path, approval_cb=lambda *_: True,
    )
    assert "Created calendar event" in result
    events = calendar_bridge.parse_ics_events(path.read_text(encoding="utf-8"))
    assert len(events) == 1
    assert getattr(events[0], "summary" if field == "title" else field) == "first\nsecond"
