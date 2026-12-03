"""Strip iframe-only (`App-only:`) MCP tools and optionally compact heavy MCP App schemas.

Runs right after stock `_12_mcp_prompt.py` in `system_prompt` (no monkey patches):
- Always strips `App-only:` tools (visibility: ["app"]) from the model-facing MCP prompt
  so the agent never attempts to call iframe-only helper tools directly.
- When `lazy_mcp_prompts` is enabled in plugin settings, compacts well-known heavy MCP App
  servers (`opendata`, `excalidraw`, `drawio`, `posthog`) to a 1-line tool directory on
  unrelated turns while expanding full JSON schemas whenever the user turn matches or the
  server was already used in the active chat.
"""

from __future__ import annotations

import re
from typing import Any

from agent import LoopData
from helpers.extension import Extension
from usr.plugins.mcp_apps.helpers.config import get_mcp_apps_config
from usr.plugins.mcp_apps.helpers.registry import REGISTRY_KEY

MCP_HEADER_MARKER = '## "Remote (MCP Server) Agent Tools" available:'

_SERVER_SPLIT_RE = re.compile(r"(?m)(?=^### MCP server `[^`]+`)")
_SERVER_NAME_RE = re.compile(r"^### MCP server `([^`]+)`")
_TOOL_SPLIT_RE = re.compile(r"(?m)(?=^#### MCP tool `[^`]+`)")
_TOOL_NAME_RE = re.compile(r"^#### MCP tool `([^`]+)`")
_TOOL_DESC_RE = re.compile(r"(?m)^Allowed operation \(exhaustive\):\s*(.+)$")
_APP_ONLY_DESC_RE = re.compile(r"(?im)^Allowed operation \(exhaustive\):\s*App-only\b")

MANAGED_LAZY_SERVERS: frozenset[str] = frozenset(
    {"opendata", "excalidraw", "drawio", "posthog"}
)

SERVER_INTENT_PATTERNS: dict[str, re.Pattern[str]] = {
    "opendata": re.compile(
        r"\b(?:opendata|openchart|census|fred|bls|macro|inflation|cpi|gdp|unemployment|"
        r"housing\s+(?:starts|prices?|market|inventory|data|trends?)|median\s+(?:home|house|income|rent)|"
        r"mortgage\s+rates?\s+(?:history|trends?)|interest\s+rates?\s+(?:history|trends?)|"
        r"population\s+(?:growth|data|trends?)|demographics?|economic\s+(?:data|charts?|trends?|indicators?)|"
        r"public\s+data|federal\s+reserve|home\s+price\s+(?:index|trends?)|yield\s+curve)\b",
        re.IGNORECASE,
    ),
    "excalidraw": re.compile(
        r"\b(?:excalidraw|wireframes?|sketch(?:es|ing)?|whiteboards?|hand[\s-]?drawn|flow\s*charts?|"
        r"mind\s*maps?|concept\s+maps?|user\s+flows?|process\s+maps?|diagrams?|draw\s+(?:a|me|out)|"
        r"sketch\s+out|visual\s+(?:flow|map|diagram)|boxes\s+and\s+arrows|mockups?)\b",
        re.IGNORECASE,
    ),
    "drawio": re.compile(
        r"\b(?:draw\.?io|architecture|erds?|entity[\s-]+relationship|org\s+charts?|organization\s+charts?|"
        r"sequence\s+diagrams?|uml|network\s+diagrams?|system\s+(?:design|diagrams?|architecture)|"
        r"schematics?|swimlanes?|bpmn|flow\s*charts?|diagrams?|infrastructure\s+maps?|topology)\b",
        re.IGNORECASE,
    ),
    "posthog": re.compile(
        r"\b(?:posthog|funnels?|retention|analytics|page\s*views?|cohorts?|session\s+replays?|"
        r"conversion\s+rates?|feature\s+flags?|active\s+users|dau|mau|event\s+counts?|product\s+metrics)\b",
        re.IGNORECASE,
    ),
}


def _extract_user_text(loop_data: Any, agent: Any) -> str:
    msg = getattr(loop_data, "user_message", None) or getattr(agent, "last_user_message", None)
    if msg is None:
        return ""
    output_text = getattr(msg, "output_text", None)
    if callable(output_text):
        try:
            text = str(output_text() or "")
            if text:
                return text
        except Exception:
            pass
    content = getattr(msg, "content", msg)
    if isinstance(content, dict):
        return str(content.get("user_message") or content.get("text") or "")
    return str(content or "")


def _active_servers_from_context(agent: Any) -> set[str]:
    context = getattr(agent, "context", None)
    if context is None:
        return set()
    get_data = getattr(context, "get_data", None)
    raw = None
    if callable(get_data):
        try:
            raw = get_data(REGISTRY_KEY)
        except Exception:
            raw = None
    elif isinstance(getattr(context, "data", None), dict):
        raw = context.data.get(REGISTRY_KEY)
    if not isinstance(raw, dict):
        return set()
    servers: set[str] = set()
    for entry in raw.values():
        if isinstance(entry, dict):
            name = str(entry.get("server_name") or "").strip().lower()
            if name:
                servers.add(name)
    return servers


def select_full_servers(user_text: str, active_servers: set[str] | None = None) -> set[str]:
    """Return managed MCP App server names whose full JSON schemas should stay expanded."""
    selected = {str(s).strip().lower() for s in (active_servers or set()) if s}
    text = str(user_text or "")
    if not text.strip():
        return selected
    lowered = text.lower()
    for server_name in MANAGED_LAZY_SERVERS:
        if server_name in lowered or server_name.replace("_", " ") in lowered:
            selected.add(server_name)
            continue
        pattern = SERVER_INTENT_PATTERNS.get(server_name)
        if pattern and pattern.search(text):
            selected.add(server_name)
    return selected


def strip_app_only_tools(server_block: str) -> str:
    """Remove iframe-only (`App-only:`) tool sections from a server prompt block."""
    parts = _TOOL_SPLIT_RE.split(server_block)
    if len(parts) <= 1:
        return server_block
    kept = [parts[0]]
    for tool_part in parts[1:]:
        if _APP_ONLY_DESC_RE.search(tool_part):
            continue
        kept.append(tool_part)
    return "".join(kept)


def compact_server_block(server_name: str, server_block: str) -> str:
    """Collapse a server's verbose JSON tool schemas into a concise 1-line tool directory."""
    cleaned = strip_app_only_tools(server_block)
    parts = _TOOL_SPLIT_RE.split(cleaned)
    summaries: list[str] = []
    for tool_part in parts[1:]:
        name_match = _TOOL_NAME_RE.match(tool_part)
        if not name_match:
            continue
        qname = name_match.group(1)
        desc_match = _TOOL_DESC_RE.search(tool_part)
        desc = ""
        if desc_match:
            desc = re.sub(r"\s+", " ", desc_match.group(1)).strip()
            if len(desc) > 90:
                desc = desc[:87].rstrip() + "..."
        summaries.append(f"`{qname}` ({desc})" if desc else f"`{qname}`")

    if not summaries:
        return f"### MCP server `{server_name}` (lazy summary — no model-callable tools)\n\n"
    return (
        f"### MCP server `{server_name}` (lazy summary — full schemas load automatically when relevant)\n"
        f"Tools: {', '.join(summaries)}.\n\n"
    )


def compact_mcp_tools_prompt(
    mcp_chunk: str,
    user_text: str,
    *,
    active_servers: set[str] | None = None,
    compact_unmatched: bool = False,
) -> str:
    """Strip App-only tools and optionally compact unmatched managed MCP App servers."""
    if not mcp_chunk or "### MCP server `" not in mcp_chunk:
        return mcp_chunk

    parts = _SERVER_SPLIT_RE.split(mcp_chunk)
    if len(parts) <= 1:
        return mcp_chunk

    full_servers = select_full_servers(user_text, active_servers=active_servers)
    out = [parts[0]]
    for block in parts[1:]:
        match = _SERVER_NAME_RE.match(block)
        if not match:
            out.append(block)
            continue
        server_name = match.group(1).strip()
        norm_name = server_name.lower()
        if not compact_unmatched or norm_name not in MANAGED_LAZY_SERVERS or norm_name in full_servers:
            out.append(strip_app_only_tools(block))
        else:
            out.append(compact_server_block(server_name, block))
    return "".join(out)


def _sync_responses_replacement(loop_data: Any, original: str, updated: str) -> None:
    if original == updated:
        return
    temporary = getattr(loop_data, "params_temporary", None)
    if not isinstance(temporary, dict):
        return
    replacements = temporary.get("responses_prompt_replacements")
    if isinstance(replacements, dict) and original in replacements:
        replacements[updated] = replacements.pop(original)


class McpAppsLazyTools(Extension):
    """Strip App-only tools and optionally compact heavy MCP App server schemas."""

    ON_CRASH = "skip"

    async def execute(
        self,
        system_prompt: list[str] = [],
        loop_data: LoopData = None,
        **kwargs: Any,
    ):
        try:
            if not self.agent or not system_prompt:
                return
            cfg = get_mcp_apps_config(self.agent)
            if not cfg.get("enabled", True):
                return
            user_text = _extract_user_text(loop_data, self.agent)
            active_servers = _active_servers_from_context(self.agent)
            compact_unmatched = bool(cfg.get("lazy_mcp_prompts", False))
            for idx, chunk in enumerate(system_prompt):
                if not isinstance(chunk, str):
                    continue
                if MCP_HEADER_MARKER not in chunk and "### MCP server `" not in chunk:
                    continue
                compacted = compact_mcp_tools_prompt(
                    chunk,
                    user_text,
                    active_servers=active_servers,
                    compact_unmatched=compact_unmatched,
                )
                if compacted != chunk:
                    system_prompt[idx] = compacted
                    _sync_responses_replacement(loop_data, chunk, compacted)
        except Exception:
            return
