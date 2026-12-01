"""Calendar argument-binding regression; temporary files, no real calendar/UI."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "features/celina"))
from celina_pkg import approval, calendar_bridge


@pytest.mark.parametrize("location,description", [
    ("Room 4B; HQ", "Project review, details and notes"),
    ("x" * 210, "y" * 550),
    ("   ", "   "),
    ("  Room 4B  ", "  line one\nline two  "),
])
def test_calendar_binds_all_final_fields_written_to_file(tmp_path, monkeypatch, location, description, fake_calendar_issuer):
    ics = tmp_path / "test-calendar.ics"
    captured = []
    original = approval.request_bound_approval
    def record(tool, args, callback, **kwargs):
        captured.append((tool, copy.deepcopy(args)))
        return original(tool, args, callback, **kwargs)
    monkeypatch.setattr(approval, "request_bound_approval", record)
    result = calendar_bridge.create_calendar_event(
        "  Review  ", "2026-11-16 10:00:37", duration_minutes=45,
        location=location, description=description, ics_path=ics,
        approval_cb=lambda *_: True,
    )
    assert "Created calendar event" in result
    assert len(captured) == 1 and captured[0][0] == "create_calendar_event"
    args = captured[0][1]
    assert args["title"] == "Review"
    assert args["start_time"] == "2026-11-16 10:00:37"
    assert args["duration_minutes"] == 45
    assert args["end_time"] == "2026-11-16 10:45:37"
    assert args["uid"].endswith("@celina.local")
    assert args["dtstamp"]
    assert args["path"] == str(ics)
    assert args["location"] == (location if location.strip() else "")
    assert args["description"] == (description[:500] if description.strip() else "")
    lines = calendar_bridge._unfold_ics_lines(ics.read_text(encoding="utf-8"))
    assert "DTSTART:20261116T100037" in lines
    assert "DTEND:20261116T104537" in lines
    assert "SUMMARY:" + calendar_bridge._escape_ics(args["title"]) in lines
    assert "UID:" + args["uid"] in lines
    assert "DTSTAMP:" + args["dtstamp"] in lines
    if location.strip():
        assert "LOCATION:" + calendar_bridge._escape_ics(args["location"]) in lines
    else:
        assert not any(line.startswith("LOCATION:") for line in lines)
    if description.strip():
        assert "DESCRIPTION:" + calendar_bridge._escape_ics(args["description"]) in lines
    else:
        assert not any(line.startswith("DESCRIPTION:") for line in lines)


def test_calendar_description_is_bound_to_token_hash(tmp_path, monkeypatch):
    captured = []
    original = approval.request_bound_approval
    def record(tool, args, callback, **kwargs):
        captured.append(copy.deepcopy(args))
        return original(tool, args, callback, **kwargs)
    monkeypatch.setattr(approval, "request_bound_approval", record)
    path = tmp_path / "calendar.ics"
    for description in ("first description", "second description"):
        denied = calendar_bridge.create_calendar_event(
            "Review", "2026-11-16 10:00", description=description,
            ics_path=path, approval_cb=lambda *_: False,
        )
        assert "Cancelled" in denied
    assert not path.exists()
    assert captured[0]["description"] == "first description"
    assert captured[1]["description"] == "second description"
    assert approval.compute_arguments_hash("create_calendar_event", captured[0]) != approval.compute_arguments_hash("create_calendar_event", captured[1])
    # Metadata is unique per request; hold it constant to prove the user field
    # itself affects the approval hash rather than relying on random UIDs.
    first, second = copy.deepcopy(captured)
    for args in (first, second):
        args["uid"] = "fixed@celina.local"
        args["dtstamp"] = "20261114T000000Z"
    assert approval.compute_arguments_hash("create_calendar_event", first) != approval.compute_arguments_hash("create_calendar_event", second)


def test_distinct_long_locations_have_distinct_approval_hashes(tmp_path, monkeypatch):
    captured = []
    original = approval.request_bound_approval
    def record(tool, args, callback, **kwargs):
        captured.append(copy.deepcopy(args))
        return original(tool, args, callback, **kwargs)
    monkeypatch.setattr(approval, "request_bound_approval", record)
    path = tmp_path / "calendar.ics"
    for location in ("x" * 160 + "A", "x" * 160 + "B"):
        denied = calendar_bridge.create_calendar_event(
            "Review", "2026-11-16 10:00", location=location,
            ics_path=path, approval_cb=lambda *_: False,
        )
        assert "Cancelled" in denied
    assert not path.exists()
    assert approval.compute_arguments_hash("create_calendar_event", captured[0]) != approval.compute_arguments_hash("create_calendar_event", captured[1])
    # Metadata is unique per request; hold it constant to prove the user field
    # itself affects the approval hash rather than relying on random UIDs.
    first, second = copy.deepcopy(captured)
    for args in (first, second):
        args["uid"] = "fixed@celina.local"
        args["dtstamp"] = "20261114T000000Z"
    assert approval.compute_arguments_hash("create_calendar_event", first) != approval.compute_arguments_hash("create_calendar_event", second)


def test_distinct_start_seconds_have_distinct_approval_hashes(tmp_path, monkeypatch):
    captured = []
    original = approval.request_bound_approval
    def record(tool, args, callback, **kwargs):
        captured.append(copy.deepcopy(args))
        return original(tool, args, callback, **kwargs)
    monkeypatch.setattr(approval, "request_bound_approval", record)
    path = tmp_path / "calendar.ics"
    for start in ("2026-11-16 10:00:01", "2026-11-16 10:00:59"):
        denied = calendar_bridge.create_calendar_event(
            "Review", start, ics_path=path, approval_cb=lambda *_: False,
        )
        assert "Cancelled" in denied
    assert not path.exists()
    assert approval.compute_arguments_hash("create_calendar_event", captured[0]) != approval.compute_arguments_hash("create_calendar_event", captured[1])
    # Metadata is unique per request; hold it constant to prove the user field
    # itself affects the approval hash rather than relying on random UIDs.
    first, second = copy.deepcopy(captured)
    for args in (first, second):
        args["uid"] = "fixed@celina.local"
        args["dtstamp"] = "20261114T000000Z"
    assert approval.compute_arguments_hash("create_calendar_event", first) != approval.compute_arguments_hash("create_calendar_event", second)
