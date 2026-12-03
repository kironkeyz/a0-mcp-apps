from __future__ import annotations

from typing import Any

PLUGIN_NAME = "mcp_apps"

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "default_inline_height": 460,
    "max_inline_height": 780,
    "allow_popups": True,
    "allow_downloads": True,
    "allow_app_messages": False,
    "collapse_lookup_steps": True,
    "animate_excalidraw": True,
    "lazy_mcp_prompts": False,
}


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def get_mcp_apps_config(agent: Any = None) -> dict[str, Any]:
    """Read merged plugin configuration for the current Agent Zero agent/project."""
    raw: dict[str, Any] = {}
    try:
        from helpers.plugins import get_plugin_config

        loaded = get_plugin_config(PLUGIN_NAME, agent=agent)
        if isinstance(loaded, dict):
            raw = loaded
    except Exception:
        raw = {}

    merged = {**DEFAULT_CONFIG, **raw}
    default_h = _clamp_int(merged.get("default_inline_height"), 460, 200, 1200)
    max_h = _clamp_int(merged.get("max_inline_height"), 780, default_h, 1600)

    return {
        "enabled": bool(merged.get("enabled", True)),
        "default_inline_height": default_h,
        "max_inline_height": max_h,
        "allow_popups": bool(merged.get("allow_popups", True)),
        "allow_downloads": bool(merged.get("allow_downloads", True)),
        "allow_app_messages": bool(merged.get("allow_app_messages", False)),
        "collapse_lookup_steps": bool(merged.get("collapse_lookup_steps", True)),
        "animate_excalidraw": bool(merged.get("animate_excalidraw", True)),
        "lazy_mcp_prompts": bool(merged.get("lazy_mcp_prompts", False)),
    }
