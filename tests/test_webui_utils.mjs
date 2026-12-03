import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import {
  buildExcalidrawFrames,
  buildHostContext,
  buildSandboxAttribute,
  clampInlineHeight,
  isLookupApp,
  isSafeHttpUrl,
  partitionTurnApps,
  triggerDownload,
} from "../webui/mcp-apps-utils.js";

test("buildSandboxAttribute excludes allow-same-origin and escape-sandbox", () => {
  const full = buildSandboxAttribute({ allow_popups: true, allow_downloads: true });
  assert.ok(full.includes("allow-scripts"));
  assert.ok(full.includes("allow-downloads"));
  assert.ok(full.includes("allow-popups"));
  assert.ok(!full.includes("allow-same-origin"));
  assert.ok(!full.includes("allow-popups-to-escape-sandbox"));

  const restricted = buildSandboxAttribute({ allow_popups: false, allow_downloads: false });
  assert.ok(!restricted.includes("allow-popups"));
  assert.ok(!restricted.includes("allow-downloads"));
});

test("partitionTurnApps collapses lookups only when a visual is present", () => {
  const lookup = { id: "a1", server_name: "opendata", tool_name: "search_datasets" };
  const visual = { id: "a2", server_name: "excalidraw", tool_name: "create_view" };

  assert.equal(isLookupApp(lookup), true);
  assert.equal(isLookupApp(visual), false);

  const mixed = partitionTurnApps([lookup, visual]);
  assert.equal(mixed.collapseLookups, true);
  assert.equal(mixed.visual.length, 1);
  assert.equal(mixed.lookup.length, 1);

  const lookupOnly = partitionTurnApps([lookup]);
  assert.equal(lookupOnly.collapseLookups, false);
});

test("clampInlineHeight respects custom max ceiling", () => {
  assert.equal(clampInlineHeight(20), 44);
  assert.equal(clampInlineHeight(900, 780), 780);
  assert.equal(clampInlineHeight(900, 1200), 900);
  assert.equal(clampInlineHeight("bad"), null);
});

test("isSafeHttpUrl blocks javascript and data URIs", () => {
  assert.equal(isSafeHttpUrl("https://excalidraw.com"), true);
  assert.equal(isSafeHttpUrl("http://localhost:3000"), true);
  assert.equal(isSafeHttpUrl("javascript:alert(1)"), false);
  assert.equal(isSafeHttpUrl("data:text/html,hi"), false);
});

test("buildExcalidrawFrames groups elements cleanly and respects cameraUpdate pauses", () => {
  const elements = [
    { type: "cameraUpdate", width: 800, height: 600 },
    { type: "rectangle", id: "r1" },
    { type: "text", id: "t1" },
    { type: "arrow", id: "a1" },
  ];
  const frames = buildExcalidrawFrames(elements);
  assert.ok(Array.isArray(frames) && frames.length >= 2);
  assert.equal(frames[0].sliceEnd, 1);
  assert.equal(frames[frames.length - 1].sliceEnd, 4);
});

test("buildHostContext includes theme, dimensions, and CSS style variables", () => {
  const ctx = buildHostContext("inline", { width: 640, height: 480 }, { max_inline_height: 700 });
  assert.equal(ctx.displayMode, "inline");
  assert.equal(ctx.containerDimensions.width, 640);
  assert.equal(ctx.containerDimensions.maxHeight, 700);
  assert.ok(ctx.styles.variables["--color-background-primary"]);
});

test("bridge-rpc does not advertise unsupported updateModelContext capability", () => {
  const src = fs.readFileSync(new URL("../webui/bridge-rpc.js", import.meta.url), "utf8");
  assert.ok(!src.includes("updateModelContext"));
  assert.ok(!src.includes("ui/update-model-context"));
});

test("triggerDownload handles SEP-1865 contents array (text and base64 blob) and legacy payloads", () => {
  const downloaded = [];
  const origDoc = globalThis.document;
  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  globalThis.document = {
    createElement: () => ({
      click() { downloaded.push({ download: this.download, href: this.href }); },
      remove() {},
    }),
    body: { append() {} },
  };
  URL.createObjectURL = blob => `blob:test/${blob.type}/${blob.size}`;
  URL.revokeObjectURL = () => {};
  try {
    assert.equal(
      triggerDownload({
        contents: [
          { type: "resource", resource: { uri: "file:///diagram.svg", mimeType: "image/svg+xml", text: "<svg/>" } },
          { type: "resource", resource: { uri: "file:///chart.png", mimeType: "image/png", blob: Buffer.from("PNGDATA").toString("base64") } },
        ],
      }),
      true
    );
    assert.deepEqual(
      downloaded.map(d => d.download),
      ["diagram.svg", "chart.png"]
    );
    assert.equal(triggerDownload({ filename: "legacy.csv", mimeType: "text/csv", content: "a,b\n1,2" }), true);
    assert.equal(downloaded[2].download, "legacy.csv");
    assert.equal(triggerDownload({}), false);
  } finally {
    globalThis.document = origDoc;
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
  }
});
