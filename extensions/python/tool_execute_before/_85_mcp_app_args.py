from __future__ import annotations

from typing import Any

from helpers.extension import Extension

TEMP_ARGS_KEY = "mcp_apps_tool_args"


class CaptureMcpAppArgs(Extension):
    """Capture MCP tool input arguments before execution so MCP Apps receive ui/notifications/tool-input."""

    ON_CRASH = "skip"

    async def execute(self, tool_name: str = "", tool_args: dict[str, Any] | None = None, **kwargs: Any):
        try:
            if not self.agent or "." not in str(tool_name or ""):
                return
            loop_data = getattr(self.agent, "loop_data", None)
            temporary = getattr(loop_data, "params_temporary", None)
            if not isinstance(temporary, dict):
                return
            bucket = temporary.setdefault(TEMP_ARGS_KEY, {})
            if isinstance(bucket, dict):
                bucket[str(tool_name)] = dict(tool_args or {})
        except Exception:
            return
