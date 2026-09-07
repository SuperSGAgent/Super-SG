"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { createAcquisitionJob, listAcquisitionSources, type AcquisitionSource } from "@/lib/acquisition-api";

export function AcquisitionSources({ onError, onJobCreated }: { onError: (message: string | null) => void; onJobCreated: () => void }) {
  const [sources, setSources] = useState<AcquisitionSource[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const load = () => {
    setLoading(true); setError(null);
    listAcquisitionSources().then(setSources).catch((cause: unknown) => { const message = cause instanceof Error ? cause.message : "Sources could not be loaded."; setError(message); onError(message); }).finally(() => setLoading(false));
  };
  useEffect(load, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function run(source: AcquisitionSource) {
    setPending(source.id); setError(null);
    try {
      await createAcquisitionJob({ sourceId: source.id, startUrl: source.startUrl, maxItems: source.maxItems, maxPages: source.maxPages, requestIntervalMs: source.requestIntervalMs, executorMode: source.executorMode });
      onJobCreated();
    } catch (cause) { const message = cause instanceof Error ? cause.message : "Job could not be created."; setError(message); onError(message); }
    finally { setPending(null); }
  }

  if (loading) return <p role="status">Loading approved sources…</p>;
  return <section aria-labelledby="sources-heading" className="space-y-4">
    <div><h2 id="sources-heading" className="text-xl font-semibold">Approved sources</h2><p className="text-sm text-muted-foreground">Each run uses the displayed bounded configuration snapshot.</p></div>
    {error && <div role="alert" className="text-sm text-destructive">{error} <Button variant="link" onClick={load}>Retry</Button></div>}
    {!error && sources.length === 0 && <p>No enabled acquisition sources are available.</p>}
    <div className="grid gap-4 md:grid-cols-2">{sources.map((source) => <Card key={source.id}>
      <CardHeader><CardTitle>{source.name}</CardTitle><CardDescription>{source.allowedDomain} · parser {source.parserVersion}</CardDescription></CardHeader>
      <CardContent className="space-y-3 text-sm">
        <dl className="grid grid-cols-2 gap-2"><dt>Item limit</dt><dd>{source.maxItems}</dd><dt>Page limit</dt><dd>{source.maxPages}</dd><dt>Interval</dt><dd>{source.requestIntervalMs} ms</dd><dt>Executor</dt><dd>{source.executorMode}</dd></dl>
        <p className="break-all text-xs text-muted-foreground">{source.startUrl}</p>
        <Button disabled={!source.enabled || pending !== null} onClick={() => run(source)}>{pending === source.id ? "Starting…" : "Start one-shot job"}</Button>
      </CardContent>
    </Card>)}</div>
  </section>;
}
