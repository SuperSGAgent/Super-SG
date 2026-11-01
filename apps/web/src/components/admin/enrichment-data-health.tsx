"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { getEnrichmentDataHealth, getPublicAutomationHealth, getRouteOperationsHealth, syncOfficialDataset, type EnrichmentDataHealth, type PublicAutomationHealth, type RouteOperationsHealth } from "@/lib/enrichment-api";

const date = (value?: string | null) => value ? new Date(value).toLocaleString() : "Not available";

export function EnrichmentDataHealthPanel() {
  const [data, setData] = useState<EnrichmentDataHealth | null>(null);
  const [automation, setAutomation] = useState<PublicAutomationHealth | null>(null);
  const [routes, setRoutes] = useState<RouteOperationsHealth | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    const [dataset, publicQueue, routeQueue] = await Promise.all([getEnrichmentDataHealth(), getPublicAutomationHealth(), getRouteOperationsHealth()]);
    setData(dataset); setAutomation(publicQueue); setRoutes(routeQueue);
  }, []);
  useEffect(() => {
    const timer = window.setTimeout(() => { void load().catch(() => setError("Data health could not be loaded.")); }, 0);
    return () => window.clearTimeout(timer);
  }, [load]);
  const sync = async (key: string) => {
    setBusy(key); setError(null);
    try { await syncOfficialDataset(key); }
    catch { setError("Official sync did not complete. Previous evidence is retained; inspect coverage below."); }
    finally {
      try { await load(); } catch { setError("Data health could not be refreshed."); }
      setBusy(null);
    }
  };
  return <section className="min-w-0 space-y-4" aria-label="Geo and POI data health">
    <div><h2 className="text-lg font-semibold">Geo & POI data health</h2><p className="mt-1 text-sm text-muted-foreground">Only complete, current official coverage supports nearby counts. Partial, expired or failed data is unknown or stale, never zero. Distances are straight-line, not walking or transit time.</p></div>
    {error && <p role="alert" className="break-words rounded-lg border border-destructive/30 p-3 text-sm text-destructive">{error}</p>}
    {!data && !error && <p>Loading data health…</p>}
    <Button variant="outline" disabled={busy !== null} onClick={() => { setError(null); void load().catch(() => setError("Operations health could not be refreshed.")); }}>Refresh evidence operations</Button>
    {automation && <article className="min-w-0 space-y-2 rounded-xl border p-4" aria-label="Approved evidence automation">
      <h3 className="font-semibold">Approved evidence automation · {automation.enabled ? "Enabled" : "Disabled"}</h3>
      <p className="text-sm">Address verification → registered POI summary. Missing coverage remains unknown; no route or collection job is executed here.</p>
      <dl className="grid min-w-0 gap-2 text-sm sm:grid-cols-[12rem_minmax(0,1fr)]">
        <dt>Search configured</dt><dd>{automation.searchConfigured ? "Yes" : "No"}</dd>
        <dt>Public queue</dt><dd className="break-words">{Object.entries(automation.queue).map(([status,count])=>`${status}: ${count}`).join(" · ")}</dd>
        <dt>Retained HTTP attempts</dt><dd>{automation.actualSearchAttempts} · success {automation.searchSuccesses} · failed {automation.searchFailures} · reserved/unknown {automation.reservedSearchAttempts - automation.actualSearchAttempts}</dd>
        <dt>Geo cache reuse / dead letters</dt><dd>{automation.cacheHits} / {automation.deadLetters}</dd>
        <dt>Provider mean / P95</dt><dd>{automation.meanLatencyMs == null ? "Unknown" : `${Math.round(automation.meanLatencyMs)}ms`} / {automation.p95LatencyMs == null ? "Unknown" : `${Math.round(automation.p95LatencyMs)}ms`}</dd>
        <dt>SG day / month reserved</dt><dd>{automation.budgetUsage.dayCount ?? 0}/{automation.limits.daily ?? "Unlimited"} · {automation.budgetUsage.monthCount ?? 0}/{automation.limits.monthly ?? "Unlimited"}</dd>
        <dt>Circuit open until</dt><dd>{date(automation.circuitOpenUntil)}</dd>
      </dl>
    </article>}
    {routes && <article className="min-w-0 space-y-2 rounded-xl border p-4" aria-label="Private route aggregate operations">
      <h3 className="font-semibold">Private route operations · aggregate only</h3>
      <p className="text-sm">No user, task, destination, listing or private route identifiers are disclosed.</p>
      <dl className="grid min-w-0 gap-2 text-sm sm:grid-cols-[12rem_minmax(0,1fr)]">
        <dt>Provider ready</dt><dd>{routes.providerConfigured && routes.providerEnabled ? "Yes" : "No"}</dd>
        <dt>Retained attempts</dt><dd className="break-words">{Object.entries(routes.calls).map(([status,count])=>`${status}: ${count}`).join(" · ") || "None"}</dd>
        <dt>Cache / stale rejects</dt><dd>{routes.cacheHits} / {routes.staleBatchesRejected}</dd>
        <dt>Provider mean / P95</dt><dd>{routes.meanProviderLatencyMs == null ? "Unknown" : `${Math.round(routes.meanProviderLatencyMs)}ms`} / {routes.p95ProviderLatencyMs == null ? "Unknown" : `${Math.round(routes.p95ProviderLatencyMs)}ms`}</dd>
        <dt>SG day / month reserved</dt><dd>{routes.budgetUsage.dayCount ?? 0}/{routes.limits.daily ?? "Unlimited"} · {routes.budgetUsage.monthCount ?? 0}/{routes.limits.monthly ?? "Unlimited"}</dd>
      </dl>
    </article>}
    {(automation || routes) && <p className="text-xs text-muted-foreground">Call counts and reservations are measured; monetary provider charges are not priced. Queue/call metrics cover retained evidence, budget counters use the Singapore calendar.</p>}
    {data?.datasets.map((dataset) => <article key={`${dataset.provider}-${dataset.datasetKey}`} className="min-w-0 space-y-3 rounded-xl border p-4">
      <div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-semibold">{dataset.name}</h3><span className="rounded-full border px-3 py-1 text-xs">{dataset.status}</span></div>
      <dl className="grid min-w-0 gap-2 text-sm sm:grid-cols-[10rem_minmax(0,1fr)]">
        <dt>Latest attempt</dt><dd>{dataset.latestAttemptStatus ?? "Not imported"}{dataset.failureCode ? ` · ${dataset.failureCode}` : ""}</dd>
        <dt>Source date</dt><dd>{date(dataset.sourceUpdatedAt)}</dd>
        <dt>Fetched</dt><dd>{date(dataset.fetchedAt)}</dd>
        <dt>Expires</dt><dd>{date(dataset.expiresAt)}</dd>
        <dt>Snapshot records</dt><dd>{dataset.recordCount ?? "Unknown"} · usable facilities {dataset.usableCount ?? "Unknown"}</dd>
        <dt>Content checksum</dt><dd className="min-w-0 break-all font-mono text-xs">{dataset.checksum ?? "Not imported"}</dd>
      </dl>
      <p className="text-xs text-muted-foreground">Construction records are retained as evidence but excluded from usable-facility counts. Opening hours and current operating availability remain unverified.</p>
      <p className="break-words text-xs text-muted-foreground">{dataset.attribution} <a className="underline" href={dataset.sourceUrl} target="_blank" rel="noreferrer">Official dataset</a> · <a className="underline" href={dataset.licenceUrl} target="_blank" rel="noreferrer">Open Data Licence</a></p>
      <Button variant="outline" disabled={busy !== null} onClick={() => void sync(dataset.datasetKey)}>{busy === dataset.datasetKey ? "Syncing official data…" : "Sync official dataset"}</Button>
    </article>)}
    {data && <p className="break-words rounded-lg bg-muted p-3 text-sm">Coverage not configured: {data.unconfiguredCategories.map((category) => category.replaceAll("_", " ")).join(", ") || "None"}. These categories remain unknown; no zero counts are inferred.</p>}
  </section>;
}
