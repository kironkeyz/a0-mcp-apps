import { callJsonApi } from "/js/api.js";
import {
  API_ENDPOINT,
  MAX_IN_FLIGHT_CALLS,
  buildExcalidrawFrames,
  buildHostContext,
  clampInlineHeight,
  isSafeHttpUrl,
  postJsonRpc,
  triggerDownload,
} from "./mcp-apps-utils.js?v=1";

let fullscreenCount = 0;

function syncRootFullscreenLock(delta) {
  fullscreenCount = Math.max(0, fullscreenCount + delta);
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.classList.toggle("a0-mcp-fullscreen-open", fullscreenCount > 0);
  }
}

export function attachBridge(cardEl, iframe, app, contextId, options = {}) {
  const apiCall = options.callApi || callJsonApi;
  const sendChatMessage = options.sendMessage || globalThis.sendMessage;
  const confirmMessage = options.confirmMessage || (typeof window !== "undefined" ? window.confirm.bind(window) : null);
  const uiConfig = options.uiConfig || {};
  let displayMode = "inline";
  let isLockedFullscreen = false;
  let inFlight = 0;
  let initialized = false;
  let replayTimer = null;

  const bodyEl = cardEl.querySelector(".a0-mcp-app-body");

  const emitHostContext = () => {
    const rect = bodyEl?.getBoundingClientRect?.() || null;
    postJsonRpc(iframe, {
      jsonrpc: "2.0",
      method: "ui/notifications/host-context-changed",
      params: buildHostContext(displayMode, rect, uiConfig),
    });
  };

  const syncFullscreenUi = next => {
    const wasFullscreen = isLockedFullscreen;
    const nowFullscreen = next === "fullscreen";
    displayMode = nowFullscreen ? "fullscreen" : "inline";
    cardEl.classList.toggle("is-fullscreen", nowFullscreen);
    if (nowFullscreen && !wasFullscreen) {
      isLockedFullscreen = true;
      syncRootFullscreenLock(1);
    } else if (!nowFullscreen && wasFullscreen) {
      isLockedFullscreen = false;
      syncRootFullscreenLock(-1);
    }

    const btn = cardEl.querySelector(".a0-mcp-app-expand");
    if (btn) {
      btn.textContent = nowFullscreen ? "Close" : "Fullscreen";
      btn.setAttribute("aria-label", nowFullscreen ? "Exit fullscreen" : "Enter fullscreen");
      btn.setAttribute("aria-pressed", String(nowFullscreen));
    }

    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => emitHostContext());
    } else {
      emitHostContext();
    }
  };

  const setDisplayMode = mode => {
    const next = mode === "fullscreen" ? "fullscreen" : "inline";
    if (next === "fullscreen") {
      if (typeof cardEl.showModal === "function" && !cardEl.open) {
        try {
          cardEl.showModal();
        } catch {
          // Fallback to class-only fullscreen if dialog API unavailable
        }
      }
      syncFullscreenUi("fullscreen");
      return;
    }
    if (typeof cardEl.close === "function" && cardEl.open) {
      try {
        cardEl.close();
      } catch {
        // Ignore close error
      }
    }
    syncFullscreenUi("inline");
  };

  const replyResult = (id, result) => {
    if (id === undefined || id === null) return;
    postJsonRpc(iframe, { jsonrpc: "2.0", id, result });
  };

  const replyError = (id, code, message) => {
    if (id === undefined || id === null) return;
    postJsonRpc(iframe, { jsonrpc: "2.0", id, error: { code, message } });
  };

  const stopReplay = () => {
    if (replayTimer) {
      clearTimeout(replayTimer);
      replayTimer = null;
    }
  };

  const pushFinalToolData = args => {
    postJsonRpc(iframe, {
      jsonrpc: "2.0",
      method: "ui/notifications/tool-input",
      params: { arguments: args },
    });
    if (app.tool_result) {
      postJsonRpc(iframe, {
        jsonrpc: "2.0",
        method: "ui/notifications/tool-result",
        params: app.tool_result,
      });
    }
  };

  const pushToolData = ({ animate = false } = {}) => {
    stopReplay();
    const args = app.tool_args || {};
    const rawElements = typeof args.elements === "string" ? args.elements : null;

    if (animate && rawElements) {
      try {
        const parsed = JSON.parse(rawElements);
        const frames = buildExcalidrawFrames(parsed);
        if (frames) {
          let frameIdx = 0;
          const runStep = () => {
            if (!iframe.contentWindow) return;
            if (frameIdx < frames.length) {
              const { sliceEnd, delayMs } = frames[frameIdx];
              frameIdx += 1;
              // Excalidraw drops the trailing element during tool-input-partial (slice(0, -1)),
              // so append a harmless sentinel so every real element and cameraUpdate fires on beat.
              const payload = [...parsed.slice(0, sliceEnd), { type: "__a0_stream_tail" }];
              postJsonRpc(iframe, {
                jsonrpc: "2.0",
                method: "ui/notifications/tool-input-partial",
                params: { arguments: { ...args, elements: JSON.stringify(payload) } },
              });
              replayTimer = setTimeout(runStep, delayMs);
              return;
            }
            pushFinalToolData(args);
          };
          replayTimer = setTimeout(runStep, 120);
          return;
        }
      } catch {
        // Fall through to immediate send
      }
    }

    pushFinalToolData(args);
  };

  const allowAppMessages = Boolean(uiConfig.allow_app_messages);

  const handleUiMessage = async (id, params) => {
    if (!allowAppMessages) {
      replyResult(id, { isError: true });
      return;
    }
    const content = Array.isArray(params?.content) ? params.content : [];
    const text = content
      .filter(item => item && item.type === "text" && typeof item.text === "string")
      .map(item => item.text.trim())
      .filter(Boolean)
      .join("\n");
    if (!text || typeof sendChatMessage !== "function") {
      replyResult(id, { isError: true });
      return;
    }
    const preview = text.length > 240 ? `${text.slice(0, 237)}...` : text;
    if (typeof confirmMessage !== "function" || !confirmMessage(`Allow "${app.title || app.server_name}" to send this message to chat?\n\n${preview}`)) {
      replyResult(id, { isError: true });
      return;
    }
    try {
      await sendChatMessage({ message: text, context: contextId, attachments: [], preserveInput: true });
      replyResult(id, {});
    } catch {
      replyResult(id, { isError: true });
    }
  };

  const handleToolsCall = async (id, params) => {
    const toolName = typeof params?.name === "string" ? params.name.trim() : "";
    const args = params?.arguments && typeof params.arguments === "object" ? params.arguments : {};
    if (!toolName) {
      replyError(id, -32602, "Missing tool name");
      return;
    }
    if (inFlight >= MAX_IN_FLIGHT_CALLS) {
      replyError(id, -32000, "Too many concurrent tool calls");
      return;
    }
    inFlight += 1;
    try {
      const res = await apiCall(API_ENDPOINT, {
        action: "call",
        context_id: contextId,
        app_id: app.id,
        tool_name: toolName,
        arguments: args,
      });
      replyResult(id, res?.result || { content: [], isError: false });
    } catch (err) {
      replyError(id, -32000, err?.message || "MCP tool call failed");
    } finally {
      inFlight -= 1;
    }
  };

  const rpcHandlers = {
    "ui/initialize": (id, params) => {
      const protocolVersion =
        (params && typeof params.protocolVersion === "string" && params.protocolVersion) ||
        "2026-01-26";
      const rect = bodyEl?.getBoundingClientRect?.() || null;
      replyResult(id, {
        protocolVersion,
        hostInfo: { name: "Agent Zero", version: "3.0.0" },
        hostCapabilities: {
          ...(uiConfig.allow_popups !== false ? { openLinks: {} } : {}),
          serverTools: {},
          ...(allowAppMessages ? { message: {} } : {}),
          updateModelContext: {},
          ...(uiConfig.allow_downloads !== false ? { downloadFile: {} } : {}),
        },
        hostContext: buildHostContext(displayMode, rect, uiConfig),
      });
    },
    "ui/notifications/initialized": () => {
      if (!initialized) {
        initialized = true;
        pushToolData({ animate: Boolean(options.animateOnMount) });
      }
    },
    "ui/notifications/size-changed": (_id, params) => {
      if (displayMode !== "inline") return;
      const clamped = clampInlineHeight(params?.height, uiConfig.max_inline_height);
      if (clamped !== null) iframe.style.height = `${clamped}px`;
    },
    "ui/request-display-mode": (id, params) => {
      setDisplayMode(params?.mode === "fullscreen" ? "fullscreen" : "inline");
      replyResult(id, { mode: displayMode });
    },
    "ui/open-link": (id, params) => {
      if (uiConfig.allow_popups === false || !isSafeHttpUrl(params?.url)) {
        replyResult(id, { isError: true });
        return;
      }
      window.open(params.url, "_blank", "noopener,noreferrer");
      replyResult(id, {});
    },
    "ui/download-file": (id, params) => {
      if (uiConfig.allow_downloads === false) {
        replyResult(id, { isError: true });
        return;
      }
      replyResult(id, triggerDownload(params || {}) ? {} : { isError: true });
    },
    "ui/update-model-context": id => replyResult(id, {}),
    "notifications/message": () => {},
    "ui/message": handleUiMessage,
    "tools/call": handleToolsCall,
    ping: id => replyResult(id, {}),
  };

  const onMessage = async event => {
    if (!iframe.contentWindow || event.source !== iframe.contentWindow) return;
    const msg = event.data;
    if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0" || !msg.method) return;

    const handler = rpcHandlers[msg.method];
    if (handler) {
      await handler(msg.id, msg.params);
      return;
    }
    if (msg.id !== undefined && msg.id !== null) {
      replyError(msg.id, -32601, `Method not supported: ${msg.method}`);
    }
  };

  window.addEventListener("message", onMessage);

  const onDialogCancel = event => {
    event.preventDefault();
    setDisplayMode("inline");
  };
  cardEl.addEventListener("cancel", onDialogCancel);

  const onDialogClose = () => {
    if (displayMode === "fullscreen") {
      syncFullscreenUi("inline");
    }
  };
  cardEl.addEventListener("close", onDialogClose);

  const onBackdropClick = event => {
    if (displayMode === "fullscreen" && event.target === cardEl) {
      setDisplayMode("inline");
    }
  };
  cardEl.addEventListener("click", onBackdropClick);

  const onKeyDown = event => {
    if (event.key === "Escape" && displayMode === "fullscreen") {
      setDisplayMode("inline");
    }
  };
  window.addEventListener("keydown", onKeyDown);

  const onViewportResize = () => {
    if (displayMode === "fullscreen") emitHostContext();
  };
  window.addEventListener("resize", onViewportResize);

  const expandBtn = cardEl.querySelector(".a0-mcp-app-expand");
  if (expandBtn) {
    expandBtn.addEventListener("click", () => {
      setDisplayMode(displayMode === "fullscreen" ? "inline" : "fullscreen");
    });
  }

  const replayBtn = cardEl.querySelector(".a0-mcp-app-replay");
  if (replayBtn) {
    replayBtn.addEventListener("click", () => {
      pushToolData({ animate: true });
    });
  }

  return {
    setDisplayMode,
    replay: () => pushToolData({ animate: true }),
    dispose() {
      stopReplay();
      if (isLockedFullscreen) {
        isLockedFullscreen = false;
        syncRootFullscreenLock(-1);
      }
      window.removeEventListener("message", onMessage);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onViewportResize);
      cardEl.removeEventListener("cancel", onDialogCancel);
      cardEl.removeEventListener("close", onDialogClose);
      cardEl.removeEventListener("click", onBackdropClick);
    },
  };
}
