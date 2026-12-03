import { callJsonApi } from "/js/api.js";
import { store as chats } from "/components/sidebar/chats/chats-store.js";
import { attachBridge } from "./bridge-rpc.js?v=2";
import {
  API_ENDPOINT,
  COMPACT_INITIAL_HEIGHT,
  DEFAULT_INLINE_HEIGHT,
  buildHostContext,
  buildSandboxAttribute,
  isLookupApp,
  partitionTurnApps,
} from "./mcp-apps-utils.js?v=2";

export { attachBridge, buildHostContext, buildSandboxAttribute, isLookupApp, partitionTurnApps };

const CSS_HREF = "/plugins/mcp_apps/webui/mcp-apps.css?v=2";
const activeBridges = new Map();

function ensureStylesheet() {
  if (typeof document === "undefined") return;
  const existing = document.querySelector("link[data-a0-mcp-apps]");
  if (existing) {
    if (existing.getAttribute("href") !== CSS_HREF) {
      existing.setAttribute("href", CSS_HREF);
    }
    return;
  }
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = CSS_HREF;
  link.dataset.a0McpApps = "1";
  document.head.append(link);
}

function cleanupDetachedBridges() {
  for (const [id, entry] of activeBridges.entries()) {
    if (!entry.cardEl.isConnected) {
      entry.bridge?.dispose();
      activeBridges.delete(id);
    }
  }
}

function createAppCard(app, contextId, targetWrap, { compact = false } = {}) {
  const isCompact = compact || isLookupApp(app);
  const card = document.createElement("dialog");
  card.className = isCompact ? "a0-mcp-app-card is-compact" : "a0-mcp-app-card";
  card.dataset.mcpAppId = app.id;

  const header = document.createElement("header");
  header.className = "a0-mcp-app-header";

  const titleWrap = document.createElement("div");
  titleWrap.className = "a0-mcp-app-title-wrap";

  const dot = document.createElement("span");
  dot.className = "a0-mcp-app-dot";
  dot.setAttribute("aria-hidden", "true");

  const title = document.createElement("span");
  title.className = "a0-mcp-app-title";
  title.textContent = app.title || `${app.server_name} · ${app.tool_name}`;

  titleWrap.append(dot, title);

  const actions = document.createElement("div");
  actions.className = "a0-mcp-app-actions";

  const expandBtn = document.createElement("button");
  expandBtn.type = "button";
  expandBtn.className = "a0-mcp-app-expand";
  expandBtn.textContent = "Fullscreen";
  expandBtn.setAttribute("aria-label", "Enter fullscreen");
  expandBtn.setAttribute("aria-pressed", "false");

  actions.append(expandBtn);
  header.append(titleWrap, actions);

  const body = document.createElement("div");
  body.className = "a0-mcp-app-body";

  const status = document.createElement("div");
  status.className = isCompact ? "a0-mcp-app-status is-compact" : "a0-mcp-app-status";
  status.textContent = isCompact ? "Loading data step..." : "Loading interactive view...";
  body.append(status);

  card.append(header, body);
  targetWrap.append(card);

  const record = { cardEl: card, bridge: null };
  activeBridges.set(app.id, record);

  void callJsonApi(API_ENDPOINT, {
    action: "resource",
    context_id: contextId,
    app_id: app.id,
  })
    .then(bundle => {
      if (!card.isConnected) return;

      const uiConfig = bundle.ui_config || {};
      const inlineHeight = Number(uiConfig.default_inline_height) || DEFAULT_INLINE_HEIGHT;

      const iframe = document.createElement("iframe");
      iframe.className = "a0-mcp-app-frame";
      iframe.setAttribute("sandbox", buildSandboxAttribute(uiConfig));
      iframe.setAttribute("allow", "clipboard-write");
      iframe.setAttribute("referrerpolicy", "no-referrer");
      iframe.title = app.title || "Interactive MCP App";
      iframe.style.height = `${isCompact ? COMPACT_INITIAL_HEIGHT : inlineHeight}px`;

      const resolvedApp = {
        ...app,
        role: bundle.role || app.role || (isCompact ? "lookup" : "visual"),
        tool_args: bundle.tool_args ?? app.tool_args ?? {},
        tool_result: bundle.tool_result ?? app.tool_result ?? null,
      };

      const isExcalidraw =
        typeof resolvedApp.tool_args?.elements === "string" &&
        resolvedApp.server_name === "excalidraw";
      if (isExcalidraw && !card.querySelector(".a0-mcp-app-replay")) {
        const replayBtn = document.createElement("button");
        replayBtn.type = "button";
        replayBtn.className = "a0-mcp-app-btn a0-mcp-app-replay";
        replayBtn.textContent = "Replay";
        replayBtn.setAttribute("aria-label", "Replay drawing animation");
        actions.prepend(replayBtn);
      }

      const isFresh =
        Number(app.created_at || 0) > 0 &&
        Date.now() / 1000 - Number(app.created_at) < 45;
      record.bridge = attachBridge(card, iframe, resolvedApp, contextId, {
        animateOnMount: isExcalidraw && isFresh && uiConfig.animate_excalidraw !== false,
        uiConfig,
      });
      iframe.srcdoc = bundle.html || "";

      body.replaceChildren(iframe);
    })
    .catch(err => {
      if (!card.isConnected) return;
      status.className = "a0-mcp-app-error";
      status.textContent = err?.message || "Could not load this interactive view.";
    });

  return card;
}

function renderCollapsedLookupSteps(lookupApps, contextId, wrap) {
  const stepIdsKey = lookupApps.map(a => a.id).join(",");
  let group = wrap.querySelector(":scope > .a0-mcp-steps-group");
  if (group && group.dataset.stepIds === stepIdsKey) return;
  if (group) group.remove();

  group = document.createElement("div");
  group.className = "a0-mcp-steps-group";
  group.dataset.stepIds = stepIdsKey;

  const count = lookupApps.length;
  const stepWord = count === 1 ? "data step" : "data steps";
  const summaryNames = lookupApps
    .map(a => a.title || a.tool_name || "Step")
    .filter(Boolean)
    .slice(0, 3)
    .join(" · ");

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "a0-mcp-steps-pill";
  toggle.setAttribute("aria-expanded", "false");

  const left = document.createElement("span");
  left.className = "a0-mcp-steps-pill-left";

  const dot = document.createElement("span");
  dot.className = "a0-mcp-steps-dot";
  dot.setAttribute("aria-hidden", "true");

  const label = document.createElement("span");
  label.className = "a0-mcp-steps-label";
  label.textContent = `${count} ${stepWord}`;

  const preview = document.createElement("span");
  preview.className = "a0-mcp-steps-preview";
  preview.textContent = summaryNames ? `· ${summaryNames}` : "";

  left.append(dot, label, preview);

  const action = document.createElement("span");
  action.className = "a0-mcp-steps-action";
  action.textContent = "Show";

  toggle.append(left, action);

  const drawer = document.createElement("div");
  drawer.className = "a0-mcp-steps-drawer";
  drawer.hidden = true;

  let mounted = false;
  toggle.addEventListener("click", () => {
    const expanded = toggle.getAttribute("aria-expanded") === "true";
    const next = !expanded;
    toggle.setAttribute("aria-expanded", String(next));
    action.textContent = next ? "Hide" : "Show";
    drawer.hidden = !next;
    group.classList.toggle("is-expanded", next);
    if (next && !mounted) {
      mounted = true;
      for (const app of lookupApps) {
        createAppCard(app, contextId, drawer, { compact: true });
      }
    }
  });

  group.append(toggle, drawer);
  wrap.append(group);
}

export function mountMcpApps(batch) {
  ensureStylesheet();
  cleanupDetachedBridges();

  const contextId = chats.selected;
  if (!contextId) return;

  for (const entry of batch?.results || []) {
    if (!entry?.result?.element || entry?.result?.virtualized) continue;
    const apps = entry.args?.kvps?.mcp_apps;
    if (!Array.isArray(apps) || apps.length === 0) continue;

    const container =
      entry.result.element.querySelector(".message-agent-response") ||
      entry.result.element;
    if (!container) continue;

    let wrap = container.querySelector(":scope > .a0-mcp-apps-wrap");
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.className = "a0-mcp-apps-wrap";
      container.append(wrap);
    }

    const { visual, lookup, collapseLookups } = partitionTurnApps(apps);
    const primaryApps = collapseLookups ? visual : [...visual, ...lookup];

    for (const app of primaryApps) {
      if (wrap.querySelector(`[data-mcp-app-id="${CSS.escape(app.id)}"]`)) continue;
      createAppCard(app, contextId, wrap, { compact: isLookupApp(app) });
    }

    if (collapseLookups) {
      for (const app of lookup) {
        const directCard = wrap.querySelector(`:scope > [data-mcp-app-id="${CSS.escape(app.id)}"]`);
        if (directCard) directCard.remove();
      }
      renderCollapsedLookupSteps(lookup, contextId, wrap);
    }
  }
}
