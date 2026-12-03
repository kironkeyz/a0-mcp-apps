from __future__ import annotations

import threading
import time
from typing import Any

from usr.plugins.mcp_apps.helpers.protocol import (
    MAX_RESOURCE_BYTES,
    extract_ui_meta,
    inject_csp_meta,
    serialize_call_tool_result,
    validate_ui_uri,
)

META_CACHE_TTL_SECONDS = 300.0
RESOURCE_TIMEOUT_SECONDS = 30.0

_LOOKUP_SERVER_TOOLS: dict[str, frozenset[str]] = {
    "opendata": frozenset(
        {
            "search_datasets",
            "list_categories",
            "get_dataset_info",
            "find_related_datasets",
            "query_dataset",
            "query_sql",
            "request_dataset",
        }
    ),
}
_LOOKUP_URI_PREFIXES = (
    "ui://opendata/search",
    "ui://opendata/categories",
    "ui://opendata/dataset-info",
    "ui://opendata/related",
    "ui://opendata/query-results",
    "ui://opendata/request",
)
_NO_HYDRATE_SERVERS = frozenset({"excalidraw", "drawio"})

_META_LOCK = threading.RLock()
_META_CACHE: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}


def classify_app_role(server_name: str, tool_name: str, resource_uri: str = "") -> str:
    """Classify an MCP App tool as 'lookup' (compact helper step) or 'visual' (primary view)."""
    srv = str(server_name or "").strip().lower()
    tool = str(tool_name or "").strip().lower()
    uri = str(resource_uri or "").strip().lower()
    if tool in _LOOKUP_SERVER_TOOLS.get(srv, frozenset()):
        return "lookup"
    if any(uri == prefix or uri.startswith(prefix + "/") for prefix in _LOOKUP_URI_PREFIXES):
        return "lookup"
    return "visual"


def should_hydrate_structured_result(server_name: str, ui_meta: dict[str, Any] | None) -> bool:
    """Return True when a tool result benefits from fetching raw structuredContent via call_tool."""
    if not isinstance(ui_meta, dict):
        return False
    srv = str(server_name or ui_meta.get("server_name") or "").strip().lower()
    if srv in _NO_HYDRATE_SERVERS:
        return False
    return bool(ui_meta.get("has_output_schema") or ui_meta.get("read_only"))


def split_qualified_tool_name(full_name: str) -> tuple[str, str]:
    """Split 'server.tool' into (server_name, tool_name)."""
    if not isinstance(full_name, str) or "." not in full_name:
        return "", ""
    server_name, tool_name = full_name.split(".", 1)
    return server_name.strip(), tool_name.strip()


def find_server(mcp_config: Any, server_name: str) -> Any | None:
    """Find a configured MCP server by normalized name."""
    if not mcp_config or not server_name:
        return None
    for server in getattr(mcp_config, "servers", []) or []:
        if getattr(server, "name", "") == server_name and not getattr(server, "disabled", False):
            return server
    return None


def get_server_client(server: Any) -> Any | None:
    """Access the stock MCPClientBase attached to an MCPServerRemote or MCPServerLocal."""
    if server is None:
        return None
    return (
        getattr(server, "_MCPServerRemote__client", None)
        or getattr(server, "_MCPServerLocal__client", None)
    )


def _server_cache_key(server: Any) -> str:
    name = getattr(server, "name", "")
    url = getattr(server, "url", "")
    cmd = getattr(server, "command", "")
    return f"{name}|{url}|{cmd}"


async def get_server_tools_meta(server: Any, *, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Fetch and cache SEP-1865 tool UI metadata for an MCP server via list_tools()."""
    cache_key = _server_cache_key(server)
    now = time.monotonic()
    if not force_refresh:
        with _META_LOCK:
            cached = _META_CACHE.get(cache_key)
            if cached and (now - cached[0]) < META_CACHE_TTL_SECONDS:
                return dict(cached[1])

    client = get_server_client(server)
    if client is None:
        return {}

    async def _list_meta_op(session: Any) -> dict[str, dict[str, Any]]:
        result = await session.list_tools()
        mapping: dict[str, dict[str, Any]] = {}
        for tool in getattr(result, "tools", []) or []:
            meta = getattr(tool, "meta", None)
            ui = extract_ui_meta(meta)
            annotations = getattr(tool, "annotations", None)
            read_only = bool(getattr(annotations, "readOnlyHint", False))
            has_output_schema = bool(getattr(tool, "outputSchema", None))
            mapping[tool.name] = {
                "name": tool.name,
                "title": str(getattr(tool, "title", "") or "").strip(),
                "resource_uri": ui["resource_uri"],
                "visibility": ui["visibility"],
                "prefers_border": ui["prefers_border"],
                "read_only": read_only,
                "has_output_schema": has_output_schema,
            }
        return mapping

    timeout_seconds = float(
        client._operation_timeout_seconds(RESOURCE_TIMEOUT_SECONDS)
        if hasattr(client, "_operation_timeout_seconds")
        else RESOURCE_TIMEOUT_SECONDS + 10.0
    )
    mapping = await client._run_isolated_operation(
        "mcp_apps_list_meta",
        lambda: client._execute_with_session(_list_meta_op, read_timeout_seconds=RESOURCE_TIMEOUT_SECONDS),
        timeout_seconds=timeout_seconds,
    )
    with _META_LOCK:
        _META_CACHE[cache_key] = (time.monotonic(), dict(mapping))
    return mapping


async def get_tool_ui_meta(agent: Any, full_tool_name: str) -> dict[str, Any] | None:
    """Return UI metadata if the given MCP tool advertises a ui:// resource, else None."""
    server_name, tool_name = split_qualified_tool_name(full_tool_name)
    if not server_name or not tool_name:
        return None

    from helpers.mcp_handler import MCPConfig

    mcp_config = MCPConfig.get_for_agent(agent)
    server = find_server(mcp_config, server_name)
    if server is None:
        return None

    tools_meta = await get_server_tools_meta(server)
    info = tools_meta.get(tool_name)
    if not info or not info.get("resource_uri"):
        return None
    return {
        "server_name": server_name,
        "tool_name": tool_name,
        "title": info.get("title") or f"{server_name} · {tool_name}",
        "resource_uri": info["resource_uri"],
        "visibility": info.get("visibility") or ["model", "app"],
        "prefers_border": bool(info.get("prefers_border", True)),
        "read_only": bool(info.get("read_only", False)),
        "has_output_schema": bool(info.get("has_output_schema", False)),
        "role": classify_app_role(server_name, tool_name, info["resource_uri"]),
    }


async def fetch_structured_tool_result(
    agent: Any,
    server_name: str,
    tool_name: str,
    tool_args: dict[str, Any],
) -> dict[str, Any] | None:
    """Re-fetch full CallToolResult (including structuredContent) for read-only/render MCP App tools."""
    from helpers.mcp_handler import MCPConfig

    mcp_config = MCPConfig.get_for_agent(agent)
    server = find_server(mcp_config, server_name)
    if server is None:
        return None
    raw = await server.call_tool(tool_name, dict(tool_args or {}))
    return serialize_call_tool_result(raw)


async def read_ui_resource(agent: Any, server_name: str, resource_uri: str) -> dict[str, Any]:
    """Fetch and CSP-harden a ui:// HTML resource from its owning MCP server."""
    safe_uri = validate_ui_uri(resource_uri)
    if not safe_uri:
        raise ValueError("Invalid ui:// resource URI")

    from helpers.mcp_handler import MCPConfig

    mcp_config = MCPConfig.get_for_agent(agent)
    server = find_server(mcp_config, server_name)
    if server is None:
        raise ValueError(f"MCP server '{server_name}' is not available")

    tools_meta = await get_server_tools_meta(server)
    advertised_uris = {
        item.get("resource_uri")
        for item in tools_meta.values()
        if item.get("resource_uri")
    }
    if safe_uri not in advertised_uris:
        raise PermissionError(f"Resource '{safe_uri}' is not advertised by server '{server_name}'")

    client = get_server_client(server)
    if client is None:
        raise RuntimeError(f"MCP client for '{server_name}' is not initialized")

    try:
        from pydantic import AnyUrl

        uri_arg: Any = AnyUrl(safe_uri)
    except Exception:
        uri_arg = safe_uri

    async def _read_op(session: Any) -> Any:
        return await session.read_resource(uri_arg)

    timeout_seconds = float(
        client._operation_timeout_seconds(RESOURCE_TIMEOUT_SECONDS)
        if hasattr(client, "_operation_timeout_seconds")
        else RESOURCE_TIMEOUT_SECONDS + 10.0
    )
    res = await client._run_isolated_operation(
        "mcp_apps_read_resource",
        lambda: client._execute_with_session(_read_op, read_timeout_seconds=RESOURCE_TIMEOUT_SECONDS),
        timeout_seconds=timeout_seconds,
    )

    contents = getattr(res, "contents", None) or []
    if not contents:
        raise ValueError(f"MCP resource '{safe_uri}' returned no content")

    item = contents[0]
    mime_type = str(getattr(item, "mimeType", "") or "").strip()
    if mime_type and not mime_type.lower().startswith("text/html"):
        raise ValueError(f"Unsupported MCP App MIME type: {mime_type}")

    html_text = getattr(item, "text", None)
    if not isinstance(html_text, str) or not html_text.strip():
        raise ValueError(f"MCP resource '{safe_uri}' returned empty HTML")
    if len(html_text.encode("utf-8")) > MAX_RESOURCE_BYTES:
        raise ValueError("MCP App HTML exceeded the 10 MiB limit")

    res_meta = extract_ui_meta(getattr(item, "meta", None))
    hardened_html = inject_csp_meta(html_text, res_meta["csp"])
    return {
        "html": hardened_html,
        "mime_type": mime_type or "text/html;profile=mcp-app",
        "prefers_border": res_meta["prefers_border"],
    }


async def call_app_tool(
    agent: Any,
    server_name: str,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Forward an app-initiated tools/call strictly to the originating MCP server."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("Missing tool name")
    clean_tool = tool_name.strip()

    from helpers.mcp_handler import MCPConfig

    mcp_config = MCPConfig.get_for_agent(agent)
    server = find_server(mcp_config, server_name)
    if server is None:
        raise ValueError(f"MCP server '{server_name}' is not available")
    if clean_tool in (getattr(server, "disabled_tools", None) or []):
        raise PermissionError(f"Tool '{clean_tool}' is disabled on server '{server_name}'")

    tools_meta = await get_server_tools_meta(server)
    tool_info = tools_meta.get(clean_tool)
    if tool_info is None:
        tools_meta = await get_server_tools_meta(server, force_refresh=True)
        tool_info = tools_meta.get(clean_tool)
    if tool_info is None:
        raise ValueError(f"Tool '{clean_tool}' was not found on server '{server_name}'")
    if "app" not in (tool_info.get("visibility") or []):
        raise PermissionError(f"Tool '{clean_tool}' is not callable by MCP Apps")

    raw_result = await server.call_tool(clean_tool, dict(arguments or {}))
    return serialize_call_tool_result(raw_result)
