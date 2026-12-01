"""Data-driven provider and model capability profiles."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ProviderProfile:
    model_id: str
    context_window: int = 32768
    supports_tools: bool = False
    supports_streaming: bool = True
    supports_reasoning: bool = False
    supports_vision: bool = False
    request_timeout: tuple[float, float] = (5.0, 60.0)
    reasoning_fields: tuple[str, ...] = ("reasoning_content", "reasoning")
    max_retries: int = 3


PROFILES: dict[str, ProviderProfile] = {
    "meta/llama-3.3-70b-instruct": ProviderProfile(
        model_id="meta/llama-3.3-70b-instruct",
        context_window=131072,
        supports_tools=True,
        supports_streaming=True,
        supports_reasoning=False,
        supports_vision=False,
        request_timeout=(5.0, 60.0),
        max_retries=3,
    ),
    "gemini-2.5-flash": ProviderProfile(
        model_id="gemini-2.5-flash",
        context_window=1048576,
        supports_tools=True,
        supports_streaming=True,
        supports_reasoning=True,
        supports_vision=True,
        request_timeout=(5.0, 60.0),
        max_retries=3,
    ),
}


def get_profile(model_id: str) -> Optional[ProviderProfile]:
    """Return the known profile for model_id, or None if capabilities are unknown."""
    return PROFILES.get(model_id)


def model_supports_task(model_id: str, task_category: str) -> Optional[bool]:
    """Return True/False if known, or None when the model's capabilities are unknown."""
    prof = get_profile(model_id)
    if prof is None:
        return None
    cat = task_category.lower()
    if cat == "tools":
        return prof.supports_tools
    if cat == "vision":
        return prof.supports_vision
    if cat == "long_context":
        return prof.context_window >= 100000
    if cat == "reasoning":
        return prof.supports_reasoning
    return True
