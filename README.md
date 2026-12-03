# MCP Apps for Agent Zero

Turn Agent Zero v3 into a universal **MCP Apps** ([SEP-1865](https://github.com/modelcontextprotocol/ext-apps) `ui://` resources) host. Render rich, interactive web apps directly inside chat responses — inline and fullscreen — using sandboxed iframes, a strict Content Security Policy, and a full JSON-RPC 2.0 host bridge.

**Not locked to any single tool:** Any local or remote MCP server that implements the open SEP-1865 spec slots right in, including:

- **Whiteboards & Sketches:** Excalidraw (`https://excalidraw-mcp-app.vercel.app/mcp`) with smooth live-drawing replay
- **Architecture & Technical Diagrams:** Draw.io (`https://mcp.draw.io/mcp`) for flowcharts, ERDs, sequence diagrams, and UML
- **Charts, Analytics & Data Apps:** OpenData / OpenChart, PostHog, interactive tables, and SQL explorers (with collapsed intermediate lookup steps)
- **Custom Interactive Tools:** Build your own MCP server returning any `ui://` HTML bundle — calculators, maps, Kanban boards, forms, media viewers, or internal company dashboards — and Agent Zero renders it natively in chat.

## Screenshots

![Inline Excalidraw MCP App inside Agent Zero chat](docs/desktop-inline.png)

![Fullscreen interactive MCP App view](docs/desktop-fullscreen.png)

## Features

- **Native SEP-1865 Host Bridge:** Implements `ui/initialize`, `ui/notifications/initialized`, `ui/notifications/tool-input`, `ui/notifications/tool-input-partial`, `ui/notifications/tool-result`, `ui/notifications/size-changed`, `ui/notifications/host-context-changed`, `ui/request-display-mode`, `ui/open-link`, `ui/download-file`, `ui/update-model-context`, `ui/message` (opt-in with explicit confirmation), and scoped `tools/call`.
- **Sandboxed Isolation:** Every app renders inside an isolated `<iframe srcdoc>` without `allow-same-origin` or `allow-popups-to-escape-sandbox`, plus an injected strict Content Security Policy derived from the resource's `_meta.ui.csp` allowlists.
- **Native Agent Zero v3 Integration:** Zero patches to stock Agent Zero files. Adapts to both light and dark Agent Zero themes via stock CSS variables, respects virtualized chat messages, and exposes all toggles in **Settings → External Services → MCP Apps**.
- **Desktop & Mobile Fullscreen:** Uses native `<dialog>` modal fullscreen with Escape/backdrop dismissal and a 44px touch-friendly header bar on mobile viewports.
- **Clean Multi-Step UX:** Automatically collapses intermediate data-lookup steps behind a compact expandable pill when a primary visual is rendered, and strips iframe-only (`App-only`) helper tools from the model prompt.
- **Optional Lazy Schema Compaction:** Opt-in setting to collapse verbose schemas for heavy MCP App servers (`excalidraw`, `drawio`, `opendata`, `posthog`) on unrelated turns and expand them automatically when relevant.

## Installation

### From the Agent Zero Plugin Index (Recommended)

1. Open Agent Zero → **Settings → Plugins → Browse**.
2. Search for **MCP Apps** and click **Install**.
3. Configure any SEP-1865 MCP server in **Settings → External Services → MCP Servers** (for example, Excalidraw or Draw.io below).

### Manual / Git Install

In Agent Zero → **Settings → Plugins → Install from Git**, enter:

```
https://github.com/kironkeyz/a0-mcp-apps
```

## Example MCP Servers

Add either of these public MCP App servers in **Settings → External Services → MCP Servers**:

```json
{
  "mcpServers": {
    "excalidraw": {
      "type": "streaming-http",
      "url": "https://excalidraw-mcp-app.vercel.app/mcp"
    },
    "drawio": {
      "type": "streaming-http",
      "url": "https://mcp.draw.io/mcp"
    }
  }
}
```

Then ask Agent Zero something like *"Draw a simple 3-tier web architecture diagram in Excalidraw"* — the interactive canvas will appear directly below the response with **Replay** and **Fullscreen** controls.

## Settings

Configure per-project or globally under **Settings → External Services → MCP Apps**:

| Setting | Default | Description |
| --- | --- | --- |
| `enabled` | `true` | Toggle inline MCP Apps rendering on or off. |
| `default_inline_height` | `460` | Initial inline iframe height in pixels (`200`–`1200`). |
| `max_inline_height` | `780` | Maximum inline iframe height before scrolling (`200`–`1600`). |
| `allow_popups` | `true` | Allow apps to open verified `http(s)` links in a new tab. |
| `allow_downloads` | `true` | Allow apps to export files via `ui/download-file`. |
| `allow_app_messages` | `false` | Allow apps to request sending chat messages (always prompts for user confirmation). |
| `collapse_lookup_steps` | `true` | Collapse secondary lookup cards behind an expandable pill when a primary visual exists. |
| `animate_excalidraw` | `true` | Play a smooth live-drawing animation on newly generated Excalidraw sketches. |
| `lazy_mcp_prompts` | `false` | Compact verbose schemas for heavy MCP App servers on unrelated turns. |

## Security Model

- **Origin isolation:** Iframes use `srcdoc` with `sandbox="allow-scripts allow-modals [allow-downloads] [allow-popups]"` — never `allow-same-origin` and never `allow-popups-to-escape-sandbox`.
- **Strict CSP injection:** Every `ui://` HTML document gets a `<meta http-equiv="Content-Security-Policy">` header defaulting to `default-src 'none'`, `connect-src 'none'`, `frame-src 'none'`, `object-src 'none'`, `form-action 'none'`, allowing only validated origins from `_meta.ui.csp`.
- **Server-scoped tool calls:** App-initiated `tools/call` requests are authenticated + CSRF-protected through Agent Zero's plugin API, pinned strictly to the owning MCP server, and verified against tool visibility (`app` visibility required) and server `disabled_tools`.
- **Resource allowlist:** Only `ui://` URIs actually advertised by the owning MCP server's `list_tools()` metadata can be read, capped at 10 MiB (tool results capped at 1 MiB).
- **Explicit consent for chat injection:** `ui/message` is disabled by default; even when enabled, every request shows a confirmation dialog with the message preview before posting.

## License

MIT License — see [LICENSE](LICENSE).
