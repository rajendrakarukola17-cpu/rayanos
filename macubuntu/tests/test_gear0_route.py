"""Agent 2 / Gear 0: Arch-Router route() against 10 hand-labeled prompts."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear0  # noqa: E402

CANDIDATES = ["coder", "math", "chat", "writer", "research", "data"]

CASES = [
    ("debug my python error", "coding", "coder"),
    ("fix this traceback exception in my code", "coding", "coder"),
    ("calculate the integral of x squared", "math", "math"),
    ("what is the probability of rolling two sixes", "math", "math"),
    ("write an email to my manager about leave", "writing", "writer"),
    ("draft an essay about climate change", "writing", "writer"),
    ("search for the latest news on electric vehicles", "research", "research"),
    ("compare the top three laptops for research", "research", "research"),
    ("hello, how are you today", "chat", "chat"),
    ("load this csv and make a table of sales data", "data", "data"),
]


@pytest.mark.parametrize("prompt,shape,intent", CASES)
def test_route_hand_labeled(prompt, shape, intent):
    res = gear0.route(prompt, CANDIDATES)
    assert set(res) == {"intent", "task_shape", "confidence"}
    assert res["task_shape"] == shape
    assert res["intent"] == intent
    assert 0.0 <= res["confidence"] <= 1.0


def test_route_acceptance_example():
    res = gear0.route("debug my python error", ["coder", "math", "chat"])
    assert res["task_shape"] == "coding"
    assert res["confidence"] >= 0.7
