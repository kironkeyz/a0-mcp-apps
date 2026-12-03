from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
from urllib.parse import urlparse

MAX_RESOURCE_BYTES = 10 * 1024 * 1024  # 10 MiB per SEP-1865
MAX_RESULT_BYTES = 1 * 1024 * 1024     # 1 MiB per SEP-1865
VALID_VISIBILITY = frozenset({"model", "app"})
DEFAULT_VISIBILITY = ("model", "app")

_ORIGIN_RE = re.compile(
    r"^(https?|wss?)://(\*\.)?[a-zA-Z0-9-]+(\.[a-zA-Z0-9-]+)*(:\d{1,5})?$"
)
_HEAD_OPEN_RE = re.compile(r"(<head\b[^>]*>)", re.IGNORECASE)


def validate_ui_uri(uri: Any) -> str:
    """Validate and return a normalized ui:// resource URI, or empty string if invalid."""
    if not isinstance(uri, str):
        return ""
    cleaned = uri.strip()
    if not cleaned.startswith("ui://"):
        return ""
    if len(cleaned) <= len("ui://") or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        return ""
    return cleaned


def extract_ui_meta(meta: Any) -> dict[str, Any]:
    """Extract normalized SEP-1865 UI metadata from an MCP Tool or Resource _meta dict."""
    if not isinstance(meta, dict):
        return {
            "resource_uri": "",
            "visibility": list(DEFAULT_VISIBILITY),
            "csp": {},
            "prefers_border": True,
        }

    ui_block = meta.get("ui") if isinstance(meta.get("ui"), dict) else {}
    raw_uri = ui_block.get("resourceUri") or meta.get("ui/resourceUri") or ""
    resource_uri = validate_ui_uri(raw_uri)

    raw_vis = ui_block.get("visibility")
    if isinstance(raw_vis, list):
        visibility = [str(v).strip() for v in raw_vis if str(v).strip() in VALID_VISIBILITY]
    else:
        visibility = list(DEFAULT_VISIBILITY)

    csp = ui_block.get("csp") if isinstance(ui_block.get("csp"), dict) else {}
    prefers_border = bool(ui_block.get("prefersBorder", True))

    return {
        "resource_uri": resource_uri,
        "visibility": visibility,
        "csp": csp,
        "prefers_border": prefers_border,
    }


def sanitize_csp_domains(raw_domains: Any, *, allow_ws: bool = False) -> list[str]:
    """Filter CSP domain entries to bare http(s)/ws(s) origins without paths or directives."""
    if not isinstance(raw_domains, list):
        return []
    allowed_schemes = {"http", "https", "ws", "wss"} if allow_ws else {"http", "https"}
    cleaned: list[str] = []
    seen: set[str] = set()
    for entry in raw_domains:
        if not isinstance(entry, str):
            continue
        candidate = entry.strip().rstrip("/")
        if not candidate or not _ORIGIN_RE.match(candidate):
            continue
        parsed = urlparse(candidate)
        if parsed.scheme not in allowed_schemes:
            continue
        if parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
            continue
        if candidate not in seen:
            seen.add(candidate)
            cleaned.append(candidate)
    return cleaned


def build_csp_header(csp_meta: Any) -> str:
    """Build a strict Content-Security-Policy string from _meta.ui.csp."""
    csp = csp_meta if isinstance(csp_meta, dict) else {}
    resource_domains = sanitize_csp_domains(csp.get("resourceDomains"), allow_ws=False)
    connect_domains = sanitize_csp_domains(csp.get("connectDomains"), allow_ws=True)
    frame_domains = sanitize_csp_domains(csp.get("frameDomains"), allow_ws=False)
    base_uri_domains = sanitize_csp_domains(csp.get("baseUriDomains"), allow_ws=False)

    res_suffix = (" " + " ".join(resource_domains)) if resource_domains else ""
    connect_val = " ".join(connect_domains) if connect_domains else "'none'"
    frame_val = " ".join(frame_domains) if frame_domains else "'none'"
    base_val = " ".join(base_uri_domains) if base_uri_domains else "'none'"

    directives = [
        "default-src 'none'",
        f"script-src 'unsafe-inline' 'unsafe-eval' data: blob:{res_suffix}",
        f"style-src 'unsafe-inline' data: blob:{res_suffix}",
        f"img-src data: blob:{res_suffix}",
        f"font-src data: blob:{res_suffix}",
        f"media-src data: blob:{res_suffix}",
        "worker-src blob:",
        f"connect-src {connect_val}",
        f"frame-src {frame_val}",
        f"base-uri {base_val}",
        "form-action 'none'",
        "object-src 'none'",
    ]
    return "; ".join(directives)


def inject_csp_meta(html_text: str, csp_meta: Any) -> str:
    """Inject a strict CSP <meta> tag into the HTML document head."""
    policy = build_csp_header(csp_meta)
    escaped = html_lib.escape(policy, quote=True)
    tag = f'<meta http-equiv="Content-Security-Policy" content="{escaped}">'
    if _HEAD_OPEN_RE.search(html_text):
        return _HEAD_OPEN_RE.sub(lambda m: f"{m.group(1)}\n{tag}", html_text, count=1)
    return f"{tag}\n{html_text}"


def _split_leading_json_content(message: str) -> list[dict[str, str]]:
    """Split a leading JSON object from concatenated MCP TextContent blocks (e.g. Draw.io)."""
    stripped = message.lstrip()
    if stripped.startswith("{"):
        try:
            parsed, end = json.JSONDecoder().raw_decode(stripped)
            if isinstance(parsed, dict):
                remainder = stripped[end:].strip()
                if remainder:
                    return [
                        {"type": "text", "text": stripped[:end]},
                        {"type": "text", "text": remainder},
                    ]
        except Exception:
            pass
    return [{"type": "text", "text": message}]


def serialize_tool_result_from_response(response: Any) -> dict[str, Any]:
    """Convert an Agent Zero tool Response into an SEP-1865 CallToolResult dict (capped at 1 MiB)."""
    message = str(getattr(response, "message", "") or "")
    is_error = bool(message.startswith("ERROR:"))
    text_bytes = message.encode("utf-8")
    if len(text_bytes) > MAX_RESULT_BYTES - 1024:
        truncated = text_bytes[: MAX_RESULT_BYTES - 1024].decode("utf-8", errors="ignore")
        message = truncated + "\n...[truncated]"
    content = [{"type": "text", "text": message}] if is_error else _split_leading_json_content(message)
    return {
        "content": content,
        "isError": is_error,
    }


def serialize_call_tool_result(result: Any) -> dict[str, Any]:
    """Serialize an mcp.types.CallToolResult into a JSON-safe dict capped at 1 MiB."""
    if hasattr(result, "model_dump"):
        dumped = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    elif isinstance(result, dict):
        dumped = dict(result)
    else:
        dumped = {"content": [{"type": "text", "text": str(result)}], "isError": False}

    raw = json.dumps(dumped, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_RESULT_BYTES:
        return {
            "content": [{"type": "text", "text": "MCP tool result exceeded 1 MiB display limit."}],
            "isError": True,
        }
    return dumped
