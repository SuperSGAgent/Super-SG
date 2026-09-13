"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { listListingDrafts, publishListingDraft, publishListingDrafts, type BulkPublishResult, type ListingDraft } from "@/lib/acquisition-api";

export function AcquisitionDrafts({ onError }: { onError: (message: string | null) => void }) {
  const [drafts, setDrafts] = useState<ListingDraft[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [pending, setPending] = useState<Set<string>>(new Set());
  const [results, setResults] = useState<BulkPublishResult[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { const next = await listListingDrafts(); setDrafts(next); setSelected((current) => new Set(next.filter((draft) => current.has(draft.id)).map((draft) => draft.id))); setError(null); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Drafts could not be loaded."; setError(message); onError(message); }
  }, [onError]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(timer); }, [load]);

  const allSelected = drafts.length > 0 && drafts.every((draft) => selected.has(draft.id));
  function toggle(id: string) { setSelected((current) => { const next = new Set(current); if (next.has(id)) next.delete(id); else next.add(id); return next; }); }
  function toggleAll() { setSelected(allSelected ? new Set() : new Set(drafts.map((draft) => draft.id))); }

  async function publish(draft: ListingDraft) {
    if (!window.confirm(`Publish ${draft.title ?? draft.externalListingId ?? draft.id} to the renter-facing experience?`)) return;
    setPending(new Set([draft.id])); setResults([]);
    try { await publishListingDraft(draft.id); setSelected((current) => { const next = new Set(current); next.delete(draft.id); return next; }); await load(); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Draft could not be published."; setError(message); onError(message); }
    finally { setPending(new Set()); }
  }

  async function publishSelected() {
    const listingIds = drafts.filter((draft) => selected.has(draft.id)).map((draft) => draft.id);
    if (!listingIds.length || !window.confirm(`Publish ${listingIds.length} selected listing(s) to the renter-facing experience?`)) return;
    setPending(new Set(listingIds)); setResults([]);
    try { const next = await publishListingDrafts(listingIds); setResults(next); setSelected(new Set()); await load(); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Selected drafts could not be published."; setError(message); onError(message); }
    finally { setPending(new Set()); }
  }

  return <section aria-labelledby="drafts-heading" className="space-y-4">
    <div><h2 id="drafts-heading" className="text-xl font-semibold">Imported drafts</h2><p className="text-sm text-muted-foreground">Approved acquisition records remain invisible to renters until explicitly published.</p></div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {!error && drafts.length === 0 && <p>No imported drafts are awaiting publication.</p>}
    {drafts.length > 0 && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-3"><label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={allSelected} onChange={toggleAll} />Select all drafts ({drafts.length})</label><Button disabled={pending.size > 0 || selected.size === 0} onClick={() => void publishSelected()}>Publish selected ({selected.size})</Button></div>}
    {results.length > 0 && <div role="status" className="rounded-lg border p-3 text-sm"><p className="font-medium">Publish results</p><ul>{results.map((result) => <li key={result.id}>{result.id}: {result.error ?? result.status ?? result.publicationStatus}</li>)}</ul></div>}
    <div className="grid gap-4 md:grid-cols-2">{drafts.map((draft) => <Card key={draft.id} className="overflow-hidden"><CardHeader><CardTitle className="text-base"><label className="flex min-w-0 items-start gap-3"><input className="mt-1" type="checkbox" checked={selected.has(draft.id)} onChange={() => toggle(draft.id)} aria-label={`Select ${draft.title ?? draft.externalListingId ?? draft.id}`} /><span className="min-w-0 break-words">{draft.title ?? draft.externalListingId ?? draft.id}</span></label></CardTitle></CardHeader><CardContent className="space-y-3 text-sm"><dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2"><dt>Rent</dt><dd>{draft.askingRent == null ? "NA" : `${draft.currency ?? "SGD"} ${draft.askingRent}`}</dd><dt>Availability</dt><dd>{draft.availabilityText ?? "NA"}</dd><dt>Max occupants</dt><dd>{draft.maxOccupants == null ? "NA" : `${draft.maxOccupants} pax`}</dd><dt>Source</dt><dd className="truncate" title={draft.sourceUrl ?? undefined}>{draft.sourceUrl ?? "NA"}</dd><dt>Updated</dt><dd>{new Date(draft.updatedAt).toLocaleString()}</dd></dl><Button disabled={pending.size > 0} onClick={() => void publish(draft)}>{pending.has(draft.id) ? "Publishing…" : "Publish"}</Button></CardContent></Card>)}</div>
  </section>;
}
