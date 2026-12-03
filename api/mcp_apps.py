from __future__ import annotations

from typing import Any

from agent import AgentContext
from helpers.api import ApiHandler, Request, Response
from helpers.plugins import get_enabled_plugins
from usr.plugins.mcp_apps.helpers.bridge import (
    call_app_tool,
    classify_app_role,
    fetch_structured_tool_result,
    get_tool_ui_meta,
    read_ui_resource,
    should_hydrate_structured_result,
)
from usr.plugins.mcp_apps.helpers.config import PLUGIN_NAME, get_mcp_apps_config
from usr.plugins.mcp_apps.helpers.registry import (
    get_registered_app,
    update_registered_app,
)


async def _maybe_hydrate_tool_result(
    context: Any,
    agent: Any,
    app_id: str,
    record: dict[str, Any],
    tool_args: dict[str, Any] | None,
    tool_result: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Hydrate structuredContent once when an MCP App tool supports it."""
    if (
        record.get("structured_hydrated")
        or not isinstance(tool_result, dict)
        or tool_result.get("structuredContent") is not None
        or not isinstance(tool_args, dict)
    ):
        return tool_result

    try:
        full_name = f"{record['server_name']}.{record['tool_name']}"
        ui_meta = await get_tool_ui_meta(agent, full_name)
        if not should_hydrate_structured_result(record["server_name"], ui_meta):
            update_registered_app(context, app_id, structured_hydrated=True)
            return tool_result

        hydrated = await fetch_structured_tool_result(
            agent,
            record["server_name"],
            record["tool_name"],
            tool_args,
        )
        if isinstance(hydrated, dict) and hydrated.get("structuredContent") is not None:
            update_registered_app(context, app_id, tool_result=hydrated, structured_hydrated=True)
            return hydrated
        update_registered_app(context, app_id, structured_hydrated=True)
    except Exception:
        pass
    return tool_result


async def _handle_resource(
    context: Any,
    agent: Any,
    app_id: str,
    record: dict[str, Any],
    cfg: dict[str, Any],
) -> dict[str, Any] | Response:
    try:
        bundle = await read_ui_resource(agent, record["server_name"], record["resource_uri"])
    except PermissionError as exc:
        return Response(status=403, response=str(exc))
    except ValueError as exc:
        return Response(status=400, response=str(exc))
    except Exception as exc:
        return Response(status=502, response=f"Failed to load MCP App: {exc}")

    tool_args = record.get("tool_args") if isinstance(record.get("tool_args"), dict) else None
    tool_result = record.get("tool_result") if isinstance(record.get("tool_result"), dict) else None
    tool_result = await _maybe_hydrate_tool_result(
        context, agent, app_id, record, tool_args, tool_result
    )
    role = record.get("role") or classify_app_role(
        record["server_name"], record["tool_name"], record.get("resource_uri", "")
    )
    return {
        "ok": True,
        "app_id": app_id,
        "server_name": record["server_name"],
        "tool_name": record["tool_name"],
        "title": record["title"],
        "role": role,
        "tool_args": tool_args,
        "tool_result": tool_result,
        "ui_config": {
            "default_inline_height": cfg["default_inline_height"],
            "max_inline_height": cfg["max_inline_height"],
            "allow_popups": cfg["allow_popups"],
            "allow_downloads": cfg["allow_downloads"],
            "allow_app_messages": cfg["allow_app_messages"],
            "collapse_lookup_steps": cfg["collapse_lookup_steps"],
            "animate_excalidraw": cfg["animate_excalidraw"],
        },
        **bundle,
    }


async def _handle_call(agent: Any, record: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any] | Response:
    tool_name = str(payload.get("tool_name", "") or "").strip()
    arguments = payload.get("arguments")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return Response(status=400, response="Expected object arguments")

    try:
        result = await call_app_tool(agent, record["server_name"], tool_name, arguments)
    except PermissionError as exc:
        return Response(status=403, response=str(exc))
    except ValueError as exc:
        return Response(status=400, response=str(exc))
    except Exception as exc:
        return Response(status=502, response=f"MCP App tool call failed: {exc}")

    return {"ok": True, "result": result}


class McpAppsApi(ApiHandler):
    """Authenticated, CSRF-protected API for MCP Apps resource loading and tool calls."""

    async def process(self, input: dict, request: Request) -> dict | Response:
        if not isinstance(input, dict):
            return Response(status=400, response="Expected JSON object payload")

        action = str(input.get("action", "") or "").strip()
        context_id = str(input.get("context_id", "") or "").strip()
        if not context_id:
            return Response(status=400, response="Missing context_id")

        context = AgentContext.get(context_id)
        if context is None:
            return Response(status=404, response="Chat not found")

        agent = context.get_agent()
        if PLUGIN_NAME not in get_enabled_plugins(agent):
            return Response(status=403, response="MCP Apps plugin is disabled")

        cfg = get_mcp_apps_config(agent)
        if not cfg.get("enabled", True):
            return Response(status=403, response="MCP Apps rendering is disabled in settings")

        if action == "config":
            return {"ok": True, "ui_config": cfg}

        app_id = str(input.get("app_id", "") or "").strip()
        if not app_id:
            return Response(status=400, response="Missing app_id")

        record = get_registered_app(context, app_id)
        if record is None:
            return Response(status=404, response="MCP App view not found in this chat")

        if action == "resource":
            return await _handle_resource(context, agent, app_id, record, cfg)
        if action == "call":
            return await _handle_call(agent, record, input)
        return Response(status=400, response="Unknown action")
