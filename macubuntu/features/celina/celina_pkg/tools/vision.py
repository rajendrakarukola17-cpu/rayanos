"""Vision, OCR, and computer-use tools (extracted from tools/__init__.py).

Provides submit_goal, MCP perception/actuation routing, computer_click/type,
mirage vision triage, vision_ocr, vision_analyze, ghostdesk_click. All names
are re-exported from ``celina_pkg.tools.__init__`` for backward compatibility.
"""

from typing import Any

from celina_pkg import (
    approval,
    config,
)
from celina_pkg.tools.metadata import ApprovalCallback
from celina_pkg.autonomy import mcp_loader


def submit_goal(
    goal: str,
    priority: int = 5,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Hand a multi-step goal to the Celina v5 Autonomy Engine (`tasks.db`). Returns root task ID.

    submit_goal is a Tier-2 tool (in _APPROVAL_TOOL_MAP). The approval_cb
    parameter is accepted for interface compatibility with execute_tool's
    approval-gated call path; the actual consent check is performed by
    execute_tool before dispatching here.
    """
    clean = (goal or "").strip()
    if not clean:
        return "Error: goal must not be empty."
    from ..planner.task_graph import TaskGraph
    from ..planner.tree_planner import TreePlanner

    graph = TaskGraph(config.BASE_DIR / "tasks.db")
    try:
        planner = TreePlanner(llm_client=None, graph=graph)
        available = sorted(config.TIER1_AUTO_TOOLS | config.TIER2_APPROVAL_TOOLS)
        root_id = planner.plan(clean, available_tools=available, priority=int(priority))
        return f"Submitted autonomous goal (root_task_id={root_id}): {clean}"
    finally:
        graph.close()


def _execute_mcp_perception_actuation(
    celina_tool_name: str,
    arguments: dict[str, Any],
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Routes the 5 Tier-2 `mcp_perception_actuation` tools through approval + MCPLoader."""
    route = mcp_loader.MCP_TOOL_ROUTING[celina_tool_name]
    server = route["server"]
    transport = route["transport"]
    token, deny_err = approval.request_bound_approval(
        celina_tool_name,
        arguments,
        approval_cb,
        title=f"Approve MCP {celina_tool_name} ({server})?",
        target=f"mcp://{server}/{route['remote_tool']} ({transport})",
        extra_warning="External MCP server call — Tier-2 approval required by policy.",
    )
    if deny_err:
        return deny_err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    ok, err = approval.verify_and_consume(token, celina_tool_name, arguments)
    if not ok:
        return err  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any

    receipt = mcp_loader.get_mcp_loader().execute_domain_tool(celina_tool_name, arguments)
    if not receipt.ok:
        return f"Error: MCP {server}.{route['remote_tool']} failed ({receipt.mcp_transport}): {receipt.error}"
    return receipt.output  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def computer_click(
    selector: str,
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    args: dict[str, Any] = {"selector": str(selector), "button": str(button or "left")}
    if x is not None:
        args["x"] = int(x)
    if y is not None:
        args["y"] = int(y)
    return _execute_mcp_perception_actuation("computer_click", args, approval_cb=approval_cb)


def computer_type(
    text: str,
    selector: str = "",
    submit: bool = False,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    args: dict[str, Any] = {
        "text": str(text),
        "selector": str(selector),
        "submit": bool(submit),
    }
    return _execute_mcp_perception_actuation("computer_type", args, approval_cb=approval_cb)


def _mirage_vision_triage(
    image_path: str,
    query: str,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Route an image through the Mirage vision pipeline (Gear-0a visual triage)."""
    args: dict[str, Any] = {"image_path": str(image_path), "query": str(query)}
    return _execute_mcp_perception_actuation("mirage_vision_triage", args, approval_cb=approval_cb)


def vision_ocr(
    image_path: str,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """OCR on an image via MCP perception tools."""
    args: dict[str, Any] = {"image_path": str(image_path), "task": "ocr"}
    return _execute_mcp_perception_actuation("vision_ocr", args, approval_cb=approval_cb)


def vision_analyze(
    image_path: str,
    query: str,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    """Analyze an image via MCP perception tools."""
    args: dict[str, Any] = {"image_path": str(image_path), "query": str(query), "task": "analyze"}
    return _execute_mcp_perception_actuation("vision_analyze", args, approval_cb=approval_cb)


def ghostdesk_click(
    selector: str,
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    approval_cb: ApprovalCallback | None = None,
) -> str:
    args: dict[str, Any] = {"selector": str(selector), "button": str(button or "left")}
    if x is not None:
        args["x"] = int(x)
    if y is not None:
        args["y"] = int(y)
    return _execute_mcp_perception_actuation("ghostdesk_click", args, approval_cb=approval_cb)
