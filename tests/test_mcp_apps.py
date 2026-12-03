from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

# Allow importing usr.plugins.mcp_apps.* standalone outside an Agent Zero container
usr_pkg = sys.modules.setdefault("usr", types.ModuleType("usr"))
plugins_pkg = sys.modules.setdefault("usr.plugins", types.ModuleType("usr.plugins"))
mcp_apps_pkg = types.ModuleType("usr.plugins.mcp_apps")
mcp_apps_pkg.__path__ = [str(PLUGIN_ROOT)]
sys.modules["usr.plugins.mcp_apps"] = mcp_apps_pkg
setattr(usr_pkg, "plugins", plugins_pkg)
setattr(plugins_pkg, "mcp_apps", mcp_apps_pkg)

from usr.plugins.mcp_apps.helpers.bridge import (
    classify_app_role,
    should_hydrate_structured_result,
    split_qualified_tool_name,
)
from usr.plugins.mcp_apps.helpers.config import get_mcp_apps_config
from usr.plugins.mcp_apps.helpers.protocol import (
    build_csp_header,
    extract_ui_meta,
    inject_csp_meta,
    serialize_call_tool_result,
    serialize_tool_result_from_response,
    validate_ui_uri,
)
from usr.plugins.mcp_apps.helpers.registry import (
    enqueue_pending_app,
    get_registered_app,
    pop_pending_apps,
    register_app,
    resolve_owner_context,
    update_registered_app,
)


class FakeContext:
    def __init__(self, cid: str = "ctx-main"):
        self.id = cid
        self._data: dict = {}

    def get_data(self, key: str):
        return self._data.get(key)

    def set_data(self, key: str, value):
        self._data[key] = value


def test_validate_ui_uri():
    assert validate_ui_uri("ui://excalidraw/view.html") == "ui://excalidraw/view.html"
    assert validate_ui_uri("  ui://drawio/app  ") == "ui://drawio/app"
    assert validate_ui_uri("https://evil.example/app.html") == ""
    assert validate_ui_uri("ui://") == ""
    assert validate_ui_uri("ui://bad uri with spaces") == ""
    assert validate_ui_uri(None) == ""


def test_extract_ui_meta_both_shapes():
    nested = extract_ui_meta(
        {
            "ui": {
                "resourceUri": "ui://excalidraw/canvas.html",
                "visibility": ["model", "app", "invalid"],
                "prefersBorder": False,
                "csp": {"resourceDomains": ["https://esm.sh"]},
            }
        }
    )
    assert nested["resource_uri"] == "ui://excalidraw/canvas.html"
    assert nested["visibility"] == ["model", "app"]
    assert nested["prefers_border"] is False
    assert nested["csp"] == {"resourceDomains": ["https://esm.sh"]}

    flat = extract_ui_meta({"ui/resourceUri": "ui://drawio/diagram"})
    assert flat["resource_uri"] == "ui://drawio/diagram"
    assert flat["visibility"] == ["model", "app"]
    assert flat["prefers_border"] is True


def test_build_and_inject_csp_meta_hardens_origins():
    policy = build_csp_header(
        {
            "resourceDomains": [
                "https://esm.sh/",
                "https://cdn.example.com/path-rejected",
                "javascript:alert(1)",
                "https://esm.sh; script-src *",
            ],
            "connectDomains": ["https://api.example.com", "wss://rt.example.com"],
        }
    )
    assert "default-src 'none'" in policy
    assert "worker-src blob:" in policy
    assert "https://esm.sh" in policy
    assert "path-rejected" not in policy
    assert "javascript:" not in policy
    assert "connect-src https://api.example.com wss://rt.example.com" in policy
    assert "object-src 'none'" in policy
    assert "form-action 'none'" in policy

    html = "<!doctype html><html><head><title>App</title></head><body>Hi</body></html>"
    hardened = inject_csp_meta(html, {"resourceDomains": ["https://esm.sh"]})
    assert '<meta http-equiv="Content-Security-Policy"' in hardened
    assert hardened.index("Content-Security-Policy") < hardened.index("<title>")


def test_serialize_tool_result_splits_leading_json_for_drawio():
    resp = SimpleNamespace(message='{"type":"mermaid","content":"graph TD; A-->B"}\nRendered diagram.')
    out = serialize_tool_result_from_response(resp)
    assert out["isError"] is False
    assert len(out["content"]) == 2
    assert out["content"][0]["text"] == '{"type":"mermaid","content":"graph TD; A-->B"}'
    assert out["content"][1]["text"] == "Rendered diagram."

    err_resp = SimpleNamespace(message="ERROR: tool failed")
    err_out = serialize_tool_result_from_response(err_resp)
    assert err_out["isError"] is True
    assert len(err_out["content"]) == 1


def test_serialize_call_tool_result_caps_oversized_payload():
    big = {"content": [{"type": "text", "text": "x" * (1024 * 1024 + 50)}], "isError": False}
    out = serialize_call_tool_result(big)
    assert out["isError"] is True
    assert "1 MiB" in out["content"][0]["text"]


def test_registry_and_parallel_worker_resolution():
    parent = FakeContext("parent-1")
    worker = FakeContext("worker-1")
    worker.set_data("_parallel_worker_kind", "tool")
    worker.set_data("_parallel_parent_context_id", "parent-1")

    resolver = lambda cid: parent if cid == "parent-1" else None
    assert resolve_owner_context(worker, context_resolver=resolver) is parent

    card = register_app(
        worker,
        server_name="excalidraw",
        tool_name="create_view",
        resource_uri="ui://excalidraw/view",
        title="System Sketch",
        tool_args={"elements": "[]"},
        tool_result={"content": [], "isError": False},
        context_resolver=resolver,
    )
    enqueue_pending_app(worker, card, turn_token="turn-1", context_resolver=resolver)

    loaded = get_registered_app(parent, card["id"])
    assert loaded is not None
    assert loaded["title"] == "System Sketch"

    updated = update_registered_app(parent, card["id"], structured_hydrated=True)
    assert updated is not None and updated["structured_hydrated"] is True

    popped = pop_pending_apps(parent, turn_token="turn-1")
    assert len(popped) == 1
    assert popped[0]["id"] == card["id"]
    assert pop_pending_apps(parent, turn_token="turn-1") == []


def test_role_classification_and_hydration_rules():
    assert split_qualified_tool_name("excalidraw.create_view") == ("excalidraw", "create_view")
    assert classify_app_role("opendata", "search_datasets", "ui://opendata/search") == "lookup"
    assert classify_app_role("excalidraw", "create_view", "ui://excalidraw/view") == "visual"
    assert should_hydrate_structured_result("excalidraw", {"read_only": True}) is False
    assert should_hydrate_structured_result("drawio", {"has_output_schema": True}) is False
    assert should_hydrate_structured_result("opendata", {"read_only": True}) is True


def test_default_config_bounds():
    cfg = get_mcp_apps_config(None)
    assert cfg["enabled"] is True
    assert cfg["allow_app_messages"] is False
    assert cfg["lazy_mcp_prompts"] is False
    assert 200 <= cfg["default_inline_height"] <= cfg["max_inline_height"] <= 1600
