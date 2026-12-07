"""Tool metadata decorator and registry (extracted from tools/__init__.py).

Provides the `@tool` declarative decorator and the `TOOL_METADATA` /
`OPT_IN_TOOLS` registries. All names are re-exported from
``celina_pkg.tools.__init__`` for backward compatibility.
"""

from collections.abc import Callable
from typing import Any, TypeAlias

# Callback types shared by the tools package and its domain modules.
# (Defined here, the dependency-free base module, so domain modules can
# import them without a cycle through tools/__init__.)
ApprovalCallback: TypeAlias = Callable[[str, str], bool]
StatusCallback: TypeAlias = Callable[[str], None]
TaskGlowCallback: TypeAlias = Callable[[bool], None]

TOOL_METADATA: dict[str, dict[str, Any]] = {}
OPT_IN_TOOLS: frozenset[str] = frozenset(
    {
        "get_weather",
        "get_news_headlines",
        "get_current_time_zone",
        "fetch_url_text",
        "fetch_webpage",
    }
)


def tool(
    *,
    name: str,
    tier: int = 1,
    domain: str = "os_hardware",
    opt_in: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declarative tool metadata decorator (tier, domain, opt_in)."""

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        meta = {"name": name, "tier": int(tier), "domain": domain, "opt_in": bool(opt_in)}
        TOOL_METADATA[name] = meta
        # Set custom tool metadata attributes on the callable (runtime decoration pattern)
        typed_fn: Any = fn
        typed_fn._celina_tool_meta = meta
        typed_fn.tool_name = name
        typed_fn.tier = int(tier)
        typed_fn.domain = domain
        typed_fn.opt_in = bool(opt_in)
        return fn

    return _decorator
