"""Cache and memory tools (extracted from tools/__init__.py).

Provides document caching, MCP server/tool listing/calling, and persistent
memory operations (facts, knowledge links, goals, search). All names are
re-exported from ``celina_pkg.tools.__init__`` for backward compatibility.
"""

from pathlib import Path
from typing import Any

from celina_pkg import approval, cache, documents, memory, mcp_client
from celina_pkg.tools.metadata import ApprovalCallback
from celina_pkg.tools.process import (
    _broker_owned_system_executor_available,
    _system_executor_denied,
)


def _cached_read_document(path: str, max_chars: int = 4000) -> str:
    fp = cache.file_fingerprint(path)
    key = f"{Path(path).expanduser().resolve()}:{fp}:{max_chars}"
    sc = cache.get_cache()
    if fp != "missing":
        hit = sc.get("document", key)
        if hit is not None:
            return hit[0]  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
    res = documents.read_document(path, max_chars=max_chars)
    if fp != "missing":
        sc.set("document", key, res)
    return res  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def cache_status() -> str:
    return cache.get_cache().format_stats()  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def clear_cache() -> str:
    cache.get_cache().clear()
    return "Smart cache cleared and compacted (0 KB)."


def mcp_list_servers() -> str:
    return mcp_client.get_mcp().list_servers()  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def mcp_list_tools(server_name: str) -> str:
    return mcp_client.get_mcp().list_tools(server_name)  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any


def mcp_call_tool(
    server_name: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    approval_cb: ApprovalCallback | None = None,
) -> str:
    return mcp_client.get_mcp().call_tool(  # type: ignore[no-any-return]  # imported fn returns str at runtime; mypy --follow-imports=skip sees Any
        server_name=server_name,
        tool_name=tool_name,
        arguments=arguments,
        approval_cb=approval_cb,
    )


def remember_fact(key: str, value: str) -> str:
    if not _broker_owned_system_executor_available():
        return _system_executor_denied()
    memory.get_db().set_fact(key, value)
    return f"Saved to long-term memory: {key.strip()} = {value.strip()}"


def link_knowledge(
    subject: str = "",
    predicate: str = "",
    obj: str = "",
    query_entity: str = "",
) -> str:
    """Adds a Semantic Knowledge Graph triple (Subject -> Predicate -> Object) or queries 2-hop links."""
    read_only_query = bool(
        query_entity.strip() and not (subject.strip() and predicate.strip() and obj.strip())
    )
    if not read_only_query and not _broker_owned_system_executor_available():
        return _system_executor_denied()
    db = memory.get_db()
    if read_only_query:
        links = db.query_knowledge_graph(query_entity.strip(), hops=2, limit=12, cloud_only=False)
        if not links:
            return f"No Knowledge Graph links found for '{query_entity.strip()}'."
        lines = [
            f"- [hop {r['hop']}] {r['subject']} --[{r['predicate']}]--> {r['object']}"
            for r in links
        ]
        return f"Knowledge Graph links for '{query_entity.strip()}':\n" + "\n".join(lines)

    if not (subject.strip() and predicate.strip() and obj.strip()):
        return "Error: Provide subject, predicate, and obj to add a link, or query_entity to inspect the graph."
    res = db.add_knowledge_triple(subject, predicate, obj)
    return f"Saved Knowledge Graph link: {res['subject']} --[{res['predicate']}]--> {res['object']}"


def manage_goal(
    action: str = "upsert",
    goal_id: str = "",
    title: str = "",
    status: str = "active",
    sub_tasks: list[str] | None = None,
    deadline: str = "",
) -> str:
    """Creates, updates, lists, or completes persistent multi-step goals across sessions."""
    act = (action or "upsert").strip().lower()
    if act != "list" and not _broker_owned_system_executor_available():
        return _system_executor_denied()
    db = memory.get_db()
    if act == "list":
        goals = db.list_goals(status=status or "active", limit=10, cloud_only=False)
        if not goals:
            return f"No goals found (status={status or 'active'})."
        lines = []
        for g in goals:
            due = f" | due {g['deadline']}" if g["deadline"] else ""
            subs = f"\n  sub-tasks: {', '.join(g['sub_tasks'])}" if g["sub_tasks"] else ""
            lines.append(f"- [{g['status'].upper()}] {g['goal_id']}: {g['title']}{due}{subs}")
        return "Persistent Goals:\n" + "\n".join(lines)

    if act == "complete":
        gid = goal_id.strip() or title.strip()
        if not gid:
            return "Error: Provide goal_id or title to mark completed."
        g = db.upsert_goal(goal_id=gid, title=title or gid, status="completed")
        return f"✅ Marked goal '{g['goal_id']}' ({g['title']}) as COMPLETED."

    if not (title.strip() or goal_id.strip()):
        return "Error: Provide a goal title or goal_id."
    g = db.upsert_goal(
        goal_id=goal_id or title,
        title=title or goal_id,
        status=status or "active",
        sub_tasks=sub_tasks,
        deadline=deadline,
    )
    return (
        f"🎯 Goal saved: [{g['status'].upper()}] {g['goal_id']} — {g['title']}"
        + (f" (due {g['deadline']})" if g["deadline"] else "")
        + (f" [{len(g['sub_tasks'])} sub-task(s)]" if g["sub_tasks"] else "")
    )


def search_memory(query: str) -> str:
    db = memory.get_db()
    recalled_facts, recalled_eps = db.recall_relevant(
        query, max_facts=6, max_episodes=4, cloud_only=False
    )
    kg_hits = db.recall_knowledge_triples(query, limit=6, cloud_only=False)
    history = db.search_history(query, limit=6)
    parts: list[str] = []
    if recalled_facts:
        parts.append(
            "Matching facts (FTS5 BM25):\n" + "\n".join(f"- {k}: {v}" for k, v in recalled_facts)
        )
    if kg_hits:
        parts.append("Matching Knowledge Graph links:\n" + "\n".join(f"- {k}" for k in kg_hits))
    if recalled_eps:
        parts.append("Matching past episodes:\n" + "\n".join(f"- {ep}" for ep in recalled_eps))
    if history:
        parts.append(
            "Matching recent history:\n"
            + "\n".join(f"[{h['time']}] {h['role']}: {h['content'][:160]}" for h in history),
        )
    return "\n\n".join(parts) if parts else f"No memory entries found matching '{query}'."
