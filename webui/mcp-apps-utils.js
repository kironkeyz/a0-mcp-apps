export const API_ENDPOINT = "/plugins/mcp_apps/mcp_apps";
export const MAX_IN_FLIGHT_CALLS = 4;
export const MIN_INLINE_HEIGHT = 44;
export const COMPACT_INITIAL_HEIGHT = 56;
export const DEFAULT_INLINE_HEIGHT = 460;
export const MAX_INLINE_HEIGHT = 780;

const LOOKUP_OPENDATA_TOOLS = new Set([
  "search_datasets",
  "list_categories",
  "get_dataset_info",
  "find_related_datasets",
  "query_dataset",
  "query_sql",
  "request_dataset",
]);

const LOOKUP_URI_PREFIXES = [
  "ui://opendata/search",
  "ui://opendata/categories",
  "ui://opendata/dataset-info",
  "ui://opendata/related",
  "ui://opendata/query-results",
  "ui://opendata/request",
];

export function isLookupApp(app) {
  if (!app || typeof app !== "object") return false;
  const role = String(app.role || "").toLowerCase();
  if (role === "lookup") return true;
  if (role === "visual") return false;
  const server = String(app.server_name || "").toLowerCase();
  const tool = String(app.tool_name || "").toLowerCase();
  if (server === "opendata" && LOOKUP_OPENDATA_TOOLS.has(tool)) return true;
  const uri = String(app.resource_uri || "").toLowerCase();
  return LOOKUP_URI_PREFIXES.some(prefix => uri === prefix || uri.startsWith(`${prefix}/`));
}

export function partitionTurnApps(apps, { collapseEnabled = true } = {}) {
  const visual = [];
  const lookup = [];
  for (const app of Array.isArray(apps) ? apps : []) {
    if (!app || !app.id) continue;
    if (isLookupApp(app)) lookup.push(app);
    else visual.push(app);
  }
  return {
    visual,
    lookup,
    collapseLookups: Boolean(collapseEnabled) && visual.length > 0 && lookup.length > 0,
  };
}

export function clampInlineHeight(rawHeight, maxInlineHeight = MAX_INLINE_HEIGHT) {
  const height = Number(rawHeight);
  if (!Number.isFinite(height) || height <= 0) return null;
  const ceiling = Number.isFinite(Number(maxInlineHeight))
    ? Math.max(MIN_INLINE_HEIGHT, Number(maxInlineHeight))
    : MAX_INLINE_HEIGHT;
  return Math.max(MIN_INLINE_HEIGHT, Math.min(ceiling, Math.ceil(height)));
}

export function buildSandboxAttribute(uiConfig = {}) {
  // Never grant allow-same-origin or allow-popups-to-escape-sandbox.
  const tokens = ["allow-scripts", "allow-modals"];
  if (uiConfig.allow_downloads !== false) tokens.push("allow-downloads");
  if (uiConfig.allow_popups !== false) tokens.push("allow-popups");
  return tokens.join(" ");
}

export function detectHostTheme() {
  if (typeof document === "undefined" || typeof getComputedStyle !== "function") {
    return "dark";
  }
  const root = document.documentElement;
  if (root.classList.contains("light-mode") || root.dataset.theme === "light") {
    return "light";
  }
  if (root.classList.contains("dark-mode") || root.dataset.theme === "dark") {
    return "dark";
  }
  try {
    const bg = getComputedStyle(document.body || root).backgroundColor || "";
    const match = bg.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
    if (match) {
      const lum = (0.299 * Number(match[1]) + 0.587 * Number(match[2]) + 0.114 * Number(match[3])) / 255;
      return lum > 0.55 ? "light" : "dark";
    }
  } catch {
    // Fallback to dark
  }
  return "dark";
}

function readCssVar(name, fallback) {
  if (typeof document === "undefined" || typeof getComputedStyle !== "function") {
    return fallback;
  }
  try {
    const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return val || fallback;
  } catch {
    return fallback;
  }
}

export function buildHostContext(displayMode = "inline", containerRect = null, uiConfig = {}) {
  const width = Number(containerRect?.width);
  const height = Number(containerRect?.height);
  const maxHeight = Number(uiConfig?.max_inline_height) || MAX_INLINE_HEIGHT;
  const theme = detectHostTheme();
  const isLight = theme === "light";

  const containerDimensions =
    displayMode === "inline"
      ? {
          maxHeight,
          ...(Number.isFinite(width) && width > 0 ? { width: Math.round(width) } : {}),
        }
      : {
          ...(Number.isFinite(width) && width > 0 ? { width: Math.round(width) } : {}),
          ...(Number.isFinite(height) && height > 0 ? { height: Math.round(height) } : {}),
        };

  return {
    theme,
    platform: "web",
    displayMode,
    availableDisplayModes: ["inline", "fullscreen"],
    locale: (typeof navigator !== "undefined" && navigator.language) || "en-US",
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
    safeAreaInsets: { top: 0, right: 0, bottom: 0, left: 0 },
    containerDimensions,
    styles: {
      variables: {
        "--color-background-primary": readCssVar("--color-background", isLight ? "#ffffff" : "#141416"),
        "--color-background-secondary": readCssVar("--color-panel", isLight ? "#f4f4f5" : "#19191c"),
        "--color-background-tertiary": readCssVar("--color-input", isLight ? "#e4e4e7" : "#232328"),
        "--color-background-inverse": isLight ? "#111113" : "#e5e5e5",
        "--color-text-primary": readCssVar("--color-text", isLight ? "#18181b" : "#e5e5e5"),
        "--color-text-secondary": readCssVar("--color-text-muted", isLight ? "#52525b" : "#a1a1aa"),
        "--color-text-tertiary": isLight ? "#71717a" : "#71717a",
        "--color-text-inverse": isLight ? "#fafafa" : "#111113",
        "--color-border-primary": readCssVar("--color-border", isLight ? "rgba(0,0,0,0.12)" : "rgba(255,255,255,0.12)"),
        "--color-border-secondary": isLight ? "rgba(0,0,0,0.06)" : "rgba(255,255,255,0.06)",
        "--color-ring-primary": readCssVar("--color-primary", "#3b82f6"),
        "--font-sans": "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
      },
    },
  };
}

export function isSafeHttpUrl(raw) {
  try {
    const parsed = new URL(String(raw || ""));
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function buildExcalidrawFrames(parsedElements) {
  if (!Array.isArray(parsedElements) || parsedElements.length < 2) return null;
  const total = parsedElements.length;
  const baseStep = total <= 22 ? 1 : Math.max(1, Math.ceil(total / 20));
  const frames = [];
  let cursor = 0;

  while (cursor < total) {
    let next = Math.min(total, cursor + baseStep);
    let hasCamera = false;
    for (let i = cursor; i < next; i += 1) {
      if (parsedElements[i]?.type === "cameraUpdate") {
        next = i + 1;
        hasCamera = true;
        break;
      }
    }
    const isFirst = frames.length === 0;
    const baseDelay = Math.max(95, Math.min(160, Math.round(2800 / Math.max(10, total))));
    const delayMs = hasCamera ? (isFirst ? 220 : 360) : baseDelay;
    frames.push({ sliceEnd: next, delayMs });
    cursor = next;
  }

  return frames.length > 1 ? frames : null;
}

export function postJsonRpc(iframe, payload) {
  try {
    iframe?.contentWindow?.postMessage(payload, "*");
  } catch {
    // Ignore detached iframe
  }
}

function _extractDownloadItems(params) {
  if (Array.isArray(params?.contents) && params.contents.length > 0) {
    const items = [];
    for (const entry of params.contents) {
      const res = entry?.resource && typeof entry.resource === "object" ? entry.resource : entry;
      if (!res || typeof res !== "object") continue;
      const uri = String(res.uri || "");
      const uriLeaf = uri ? uri.split("/").pop()?.split("?")[0] || "" : "";
      const name = String(res.filename || res.name || uriLeaf || "download.txt");
      const mimeType = String(res.mimeType || "application/octet-stream");
      if (typeof res.blob === "string") {
        items.push({ name, mimeType, rawContent: res.blob, isBase64: true });
      } else if (typeof res.text === "string") {
        items.push({ name, mimeType, rawContent: res.text, isBase64: false });
      }
    }
    return items;
  }

  const rawContent = params?.content ?? params?.data;
  if (typeof rawContent !== "string") return [];
  return [
    {
      name: String(params?.filename || params?.name || "download.txt"),
      mimeType: String(params?.mimeType || "application/octet-stream"),
      rawContent,
      isBase64: params?.encoding === "base64",
    },
  ];
}

export function triggerDownload(params) {
  if (typeof document === "undefined" || typeof Blob === "undefined") return false;
  const items = _extractDownloadItems(params || {});
  if (!items.length) return false;

  let downloaded = 0;
  for (const item of items) {
    const safeName = item.name.replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").trim() || "download.txt";
    try {
      let blob;
      if (item.isBase64) {
        const binary = atob(item.rawContent);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
        blob = new Blob([bytes], { type: item.mimeType });
      } else {
        blob = new Blob([item.rawContent], { type: item.mimeType });
      }
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = safeName;
      link.rel = "noopener";
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      downloaded += 1;
    } catch {
      // Skip malformed item
    }
  }
  return downloaded > 0;
}
