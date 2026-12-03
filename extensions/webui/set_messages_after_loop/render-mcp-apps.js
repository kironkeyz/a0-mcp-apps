import { mountMcpApps } from "/plugins/mcp_apps/webui/host.js?v=2";

export default function renderMcpApps(batch) {
  if (!batch || !Array.isArray(batch.results) || batch.results.length === 0) {
    return;
  }
  const visibleResults = batch.results.filter(
    entry => entry?.result?.element && !entry?.result?.virtualized
  );
  if (visibleResults.length === 0) return;
  mountMcpApps({ ...batch, results: visibleResults });
}
