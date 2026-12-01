"""Calendar line-folding tests, using UTF-8 and temporary files only."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import calendar_bridge


@pytest.mark.parametrize("line", [
    "SUMMARY:" + "a" * 67,
    "SUMMARY:" + "a" * 68,
    "DESCRIPTION:" + "é" * 90,
    "LOCATION:" + "అ" * 80,
    "SUMMARY:" + "x" * 64 + "🗓" * 40,
    "DESCRIPTION:" + ("aéఅ🗓" * 50),
])
def test_fold_lines_use_utf8_octet_limit_and_unfold_exactly(line):
    folded = calendar_bridge._fold_ics_line(line)
    physical_lines = folded.split("\r\n")
    assert all(len(part.encode("utf-8")) <= 75 for part in physical_lines)
    assert all(part.startswith(" ") for part in physical_lines[1:])
    assert calendar_bridge._unfold_ics_lines(folded) == [line]


@pytest.mark.parametrize("limit", [5, 7, 10])
def test_custom_octet_limits_count_continuation_space(limit):
    line = "xéఅ🗓" * 5
    folded = calendar_bridge._fold_ics_line(line, limit)
    physical_lines = folded.split("\r\n")
    assert all(len(part.encode("utf-8")) <= limit for part in physical_lines)
    assert all(part.startswith(" ") for part in physical_lines[1:])
    assert calendar_bridge._unfold_ics_lines(folded) == [line]


def test_calendar_write_folds_multilingual_event_without_changing_fields(tmp_path, fake_calendar_issuer):
    path = tmp_path / "calendar.ics"
    location = "హైదరాబాద్ 🗓 " * 30
    description = "café, café; సమావేశం 🗓 " * 20
    result = calendar_bridge.create_calendar_event(
        "Review 🗓", "2026-11-16 10:00", location=location,
        description=description, ics_path=path, approval_cb=lambda *_: True,
    )
    assert "Created calendar event" in result
    raw = path.read_bytes()
    for line in raw.split(b"\r\n"):
        assert len(line) <= 75
        line.decode("utf-8")
    events = calendar_bridge.parse_ics_events(raw.decode("utf-8"))
    assert len(events) == 1
    assert events[0].summary == "Review 🗓"
    assert events[0].location == location.strip()
    assert events[0].description == description.strip()


@pytest.mark.parametrize("line,limit", [("abc", 1), ("🗓", 3), ("abc🗓", 4)])
def test_impossible_limits_fail_without_splitting_utf8(line, limit):
    with pytest.raises(ValueError):
        calendar_bridge._fold_ics_line(line, limit)


def test_fold_mixed_utf8_boundaries_with_deterministic_samples():
    import random
    rng = random.Random(47)
    alphabet = "aZ09éఅ🗓,;\\"
    for _ in range(300):
        line = "SUMMARY:" + "".join(rng.choice(alphabet) for _ in range(rng.randrange(250)))
        limit = rng.randrange(5, 76)
        folded = calendar_bridge._fold_ics_line(line, limit)
        parts = folded.split("\r\n")
        assert all(len(part.encode("utf-8")) <= limit for part in parts)
        assert all(part.startswith(" ") for part in parts[1:])
        assert calendar_bridge._unfold_ics_lines(folded) == [line]
