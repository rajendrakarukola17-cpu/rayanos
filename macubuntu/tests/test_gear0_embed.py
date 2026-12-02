"""Agent 2 / Gear 0: Bekko embedding contract (384-dim, paraphrase cosine)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "features" / "celina"))

from celina_pkg import gear0  # noqa: E402


def _cos(a, b) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def test_embed_is_384_dim():
    vec = gear0.embed("hello world")
    assert len(vec) == 384


@pytest.mark.parametrize(
    "a,b",
    [
        ("the cat sits on the mat", "the cat is sitting on the mat"),
        ("how do I reset my password", "how can I reset my password"),
        ("book a flight to london tomorrow", "book flight to london tomorrow"),
    ],
)
def test_paraphrase_cosine_above_threshold(a, b):
    assert _cos(gear0.embed(a), gear0.embed(b)) > 0.85


def test_unrelated_cosine_below_paraphrase():
    sim_close = _cos(gear0.embed("the cat sits on the mat"), gear0.embed("the cat is sitting on the mat"))
    sim_far = _cos(gear0.embed("the cat sits on the mat"), gear0.embed("quantum chromodynamics lattice gauge theory"))
    assert sim_far < sim_close
