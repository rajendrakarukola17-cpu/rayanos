"""Agent 2 / Gear 0: rerank puts relevant docs above irrelevant ones."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear0  # noqa: E402

SETS = [
    (
        "how to change a bicycle tire",
        ["a guide to changing a bicycle tire step by step", "the history of the roman empire"],
    ),
    (
        "python list comprehension syntax",
        ["python list comprehension syntax examples and usage", "how to bake sourdough bread at home"],
    ),
    (
        "best treatment for a common cold",
        ["common cold treatment rest fluids and symptom relief", "quarterly earnings report for a tech company"],
    ),
    (
        "reset password for my account",
        ["steps to reset your account password securely", "the mating habits of penguins in antarctica"],
    ),
    (
        "cheap flights to Tokyo in spring",
        ["cheap flights to Tokyo during spring cherry blossom season", "a treatise on medieval european philosophy"],
    ),
]


def test_relevant_ranked_above_irrelevant():
    for query, (relevant, irrelevant) in SETS:
        ranked = gear0.rerank(query, [irrelevant, relevant])
        assert ranked[0][0] == relevant
        assert ranked[0][1] >= ranked[1][1]
