"""Lifecycle hooks for the Agent Zero MCP Apps plugin."""

from __future__ import annotations


def install() -> None:
    """No extra Python packages are required; the plugin uses Agent Zero's built-in MCP client."""
    return None


def pre_update() -> None:
    """No pre-update migration needed."""
    return None


def uninstall() -> None:
    """No external resources to tear down on uninstall."""
    return None
