"""Agent 2 / Gear 0: GLiNER-style extraction finds people/dates/amounts."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear0  # noqa: E402

NOTES = [
    ("Meeting with John Smith on 2026-12-01 about the $1,250 invoice.", "John Smith", "2026-12-01", "$1,250"),
    ("Priya Patel paid 500 dollars on Jan 5, 2026 for hosting.", "Priya Patel", "Jan 5, 2026", "500 dollars"),
    ("Call Alice Johnson before 2026-11-30; budget is €2,000.", "Alice Johnson", "2026-11-30", "€2,000"),
    ("Bob Kumar sent the report on March 3, 2026 with a $75 fee.", "Bob Kumar", "March 3, 2026", "$75"),
    ("Sara Lee confirmed travel on 2026-10-15 costing £340.", "Sara Lee", "2026-10-15", "£340"),
]


def test_extracts_people_dates_amounts():
    for note, person, date, amount in NOTES:
        out = gear0.extract(note, ["person", "date", "amount"])
        entity_texts = [e["text"] for e in out["entities"]]
        assert person in entity_texts, (note, out)
        assert date in entity_texts, (note, out)
        pii_texts = [p["text"] for p in out["pii"]]
        assert any(amount.replace(",", "") in t.replace(",", "") for t in pii_texts), (note, out)


def test_pii_separated_from_entities():
    out = gear0.extract("Email John Smith at john@example.com about the $50 charge.", ["person"])
    assert any(p["kind"] == "email" for p in out["pii"])
    assert all("@" not in e["text"] for e in out["entities"])
