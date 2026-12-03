from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

REGISTRY_KEY = "mcp_apps_registry"
PENDING_KEY = "mcp_apps_pending"
MAX_APPS_PER_CHAT = 64
PENDING_TTL_SECONDS = 300

PARALLEL_PARENT_CONTEXT_KEY = "_parallel_parent_context_id"
PARALLEL_WORKER_KIND_KEY = "_parallel_worker_kind"

_LOCK = threading.RLock()


def _default_get_context(context_id: str) -> Any | None:
    try:
        from agent import AgentContext

        return AgentContext.get(context_id)
    except Exception:
        return None


def resolve_owner_context(
    context: Any,
    *,
    context_resolver: Callable[[str], Any | None] | None = None,
) -> Any:
    """Resolve a temporary parallel direct-tool worker context back to its parent chat context."""
    if context is None or not hasattr(context, "get_data"):
        return context
    worker_kind = str(context.get_data(PARALLEL_WORKER_KIND_KEY) or "").strip().lower()
    if worker_kind != "tool":
        return context
    parent_id = str(context.get_data(PARALLEL_PARENT_CONTEXT_KEY) or "").strip()
    if not parent_id:
        return context
    resolver = context_resolver or _default_get_context
    parent = resolver(parent_id)
    return parent if parent is not None else context


def register_app(
    context: Any,
    *,
    server_name: str,
    tool_name: str,
    resource_uri: str,
    title: str,
    tool_args: dict[str, Any],
    tool_result: dict[str, Any],
    role: str = "visual",
    structured_hydrated: bool = False,
    context_resolver: Callable[[str], Any | None] | None = None,
) -> dict[str, Any]:
    """Record a chat-scoped MCP App entry on the owner context and return the card payload."""
    owner = resolve_owner_context(context, context_resolver=context_resolver)
    app_id = f"mcpapp-{uuid.uuid4().hex[:12]}"
    created_at = int(time.time())
    normalized_role = "lookup" if str(role or "").strip().lower() == "lookup" else "visual"
    card_stub: dict[str, Any] = {
        "id": app_id,
        "server_name": str(server_name),
        "tool_name": str(tool_name),
        "title": str(title or f"{server_name} · {tool_name}"),
        "resource_uri": str(resource_uri),
        "role": normalized_role,
        "created_at": created_at,
    }
    full_record: dict[str, Any] = {
        **card_stub,
        "tool_args": dict(tool_args or {}),
        "tool_result": dict(tool_result or {}),
        "structured_hydrated": bool(structured_hydrated),
    }

    with _LOCK:
        raw = owner.get_data(REGISTRY_KEY)
        registry = dict(raw) if isinstance(raw, dict) else {}
        registry[app_id] = full_record
        if len(registry) > MAX_APPS_PER_CHAT:
            ordered = sorted(
                registry.items(),
                key=lambda item: int((item[1] or {}).get("created_at", 0)),
            )
            for stale_id, _ in ordered[: len(registry) - MAX_APPS_PER_CHAT]:
                registry.pop(stale_id, None)
        owner.set_data(REGISTRY_KEY, registry)

    return card_stub


def enqueue_pending_app(
    context: Any,
    card_stub: dict[str, Any],
    *,
    turn_token: str = "",
    context_resolver: Callable[[str], Any | None] | None = None,
) -> None:
    """Queue a rendered MCP App card on the owner context for attachment to the turn response."""
    if not isinstance(card_stub, dict) or not card_stub.get("id"):
        return
    owner = resolve_owner_context(context, context_resolver=context_resolver)
    now = int(time.time())
    entry = {
        "card": dict(card_stub),
        "turn_token": str(turn_token or ""),
        "queued_at": now,
    }
    with _LOCK:
        raw = owner.get_data(PENDING_KEY)
        queue = list(raw) if isinstance(raw, list) else []
        cleaned: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for item in queue:
            if not isinstance(item, dict) or not isinstance(item.get("card"), dict):
                continue
            cid = str(item["card"].get("id") or "")
            if not cid or cid in seen_ids:
                continue
            item_token = str(item.get("turn_token") or "")
            if turn_token and item_token and item_token != turn_token:
                continue
            if now - int(item.get("queued_at", now)) > PENDING_TTL_SECONDS:
                continue
            seen_ids.add(cid)
            cleaned.append(item)
        if str(card_stub["id"]) not in seen_ids:
            cleaned.append(entry)
        owner.set_data(PENDING_KEY, cleaned[-MAX_APPS_PER_CHAT:])


def pop_pending_apps(
    context: Any,
    *,
    turn_token: str = "",
    max_age_seconds: int = PENDING_TTL_SECONDS,
    context_resolver: Callable[[str], Any | None] | None = None,
) -> list[dict[str, Any]]:
    """Pop and return all non-stale pending MCP App cards for the current turn."""
    owner = resolve_owner_context(context, context_resolver=context_resolver)
    now = int(time.time())
    with _LOCK:
        raw = owner.get_data(PENDING_KEY)
        owner.set_data(PENDING_KEY, [])
    if not isinstance(raw, list):
        return []
    cards: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("card"), dict):
            continue
        item_token = str(item.get("turn_token") or "")
        if turn_token and item_token and item_token != turn_token:
            continue
        if now - int(item.get("queued_at", now)) > max_age_seconds:
            continue
        card = dict(item["card"])
        cid = str(card.get("id") or "")
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            cards.append(card)
    return cards


def get_registered_app(context: Any, app_id: str) -> dict[str, Any] | None:
    """Return the persisted chat-scoped app record if it exists."""
    if not app_id or not isinstance(app_id, str):
        return None
    with _LOCK:
        raw = context.get_data(REGISTRY_KEY)
        if not isinstance(raw, dict):
            return None
        record = raw.get(app_id)
        return dict(record) if isinstance(record, dict) else None


def update_registered_app(context: Any, app_id: str, **updates: Any) -> dict[str, Any] | None:
    """Update fields on an existing chat-scoped MCP App record."""
    if not app_id or not isinstance(app_id, str):
        return None
    with _LOCK:
        raw = context.get_data(REGISTRY_KEY)
        if not isinstance(raw, dict) or app_id not in raw:
            return None
        existing = raw.get(app_id)
        if not isinstance(existing, dict):
            return None
        updated = {**existing, **updates}
        registry = dict(raw)
        registry[app_id] = updated
        context.set_data(REGISTRY_KEY, registry)
        return dict(updated)
