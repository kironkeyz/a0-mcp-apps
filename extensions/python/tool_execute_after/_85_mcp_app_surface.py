from __future__ import annotations

from typing import Any

from helpers.extension import Extension
from usr.plugins.mcp_apps.helpers.bridge import (
    fetch_structured_tool_result,
    get_tool_ui_meta,
    should_hydrate_structured_result,
)
from usr.plugins.mcp_apps.helpers.config import get_mcp_apps_config
from usr.plugins.mcp_apps.helpers.protocol import serialize_tool_result_from_response
from usr.plugins.mcp_apps.helpers.registry import (
    enqueue_pending_app,
    pop_pending_apps,
    register_app,
)

TEMP_ARGS_KEY = "mcp_apps_tool_args"
TEMP_PENDING_KEY = "mcp_apps_pending"


def _reply_row(agent: Any):
    temporary = getattr(getattr(agent, "loop_data", None), "params_temporary", None)
    row = temporary.get("log_item_response") if isinstance(temporary, dict) else None
    if row is None or getattr(row, "type", "") != "response":
        return None
    return row if any(item is row for item in agent.context.log.logs) else None


def _turn_token(agent: Any) -> str:
    last_msg = getattr(agent, "last_user_message", None)
    return str(id(last_msg)) if last_msg is not None else ""


def _merge_unique_cards(*card_lists: Any) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for items in card_lists:
        if not isinstance(items, list):
            continue
        for card in items:
            if not isinstance(card, dict):
                continue
            cid = str(card.get("id") or "")
            if cid and cid in seen_ids:
                continue
            if cid:
                seen_ids.add(cid)
            merged.append(card)
    return merged


async def _record_mcp_app(agent: Any, name: str, response: Any, temporary: dict[str, Any]) -> None:
    ui_meta = await get_tool_ui_meta(agent, name)
    if not ui_meta:
        return
    args_bucket = temporary.get(TEMP_ARGS_KEY)
    tool_args = args_bucket.pop(name, {}) if isinstance(args_bucket, dict) else {}
    tool_result = serialize_tool_result_from_response(response)
    hydrated_attempted = False
    if not tool_result.get("isError") and should_hydrate_structured_result(
        ui_meta["server_name"], ui_meta
    ):
        hydrated_attempted = True
        try:
            structured = await fetch_structured_tool_result(
                agent,
                ui_meta["server_name"],
                ui_meta["tool_name"],
                tool_args,
            )
            if isinstance(structured, dict) and structured.get("structuredContent") is not None:
                tool_result = structured
        except Exception:
            pass
    card = register_app(
        agent.context,
        server_name=ui_meta["server_name"],
        tool_name=ui_meta["tool_name"],
        resource_uri=ui_meta["resource_uri"],
        title=ui_meta["title"],
        tool_args=tool_args,
        tool_result=tool_result,
        role=ui_meta.get("role", "visual"),
        structured_hydrated=hydrated_attempted,
    )
    enqueue_pending_app(agent.context, card, turn_token=_turn_token(agent))


def _attach_pending_to_response(agent: Any, persistent: dict[str, Any]) -> None:
    queued = pop_pending_apps(agent.context, turn_token=_turn_token(agent))
    legacy_pending = persistent.pop(TEMP_PENDING_KEY, None)
    pending = _merge_unique_cards(queued, legacy_pending)
    if not pending:
        return
    row = _reply_row(agent)
    if row is None:
        return
    existing_kvps = dict(getattr(row, "kvps", None) or {})
    merged = _merge_unique_cards(existing_kvps.get("mcp_apps"), pending)
    existing_kvps["mcp_apps"] = merged
    row.update(kvps=existing_kvps)


class AttachMcpAppSurface(Extension):
    """Record MCP App outputs after MCP tool execution and attach them to the final chat response."""

    ON_CRASH = "skip"

    async def execute(self, tool_name: str = "", response: Any = None, **kwargs: Any):
        try:
            if not self.agent or response is None:
                return
            cfg = get_mcp_apps_config(self.agent)
            if not cfg.get("enabled", True):
                return

            name = str(tool_name or "").strip()
            loop_data = getattr(self.agent, "loop_data", None)
            temporary = getattr(loop_data, "params_temporary", None)
            persistent = getattr(loop_data, "params_persistent", None)
            if not isinstance(temporary, dict) or not isinstance(persistent, dict):
                return

            if "." in name:
                await _record_mcp_app(self.agent, name, response, temporary)
                return

            if name.lower() == "response" and getattr(self.agent, "number", 0) == 0:
                _attach_pending_to_response(self.agent, persistent)
        except Exception:
            return
