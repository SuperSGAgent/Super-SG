"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { getEnrichmentDataHealth, syncOfficialDataset, type EnrichmentDataHealth } from "@/lib/enrichment-api";

const date = (value?: string | null) => value ? new Date(value).toLocaleString() : "Not available";

export function EnrichmentDataHealthPanel() {
  const [data, setData] = useState<EnrichmentDataHealth | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    setData(await getEnrichmentDataHealth());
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
