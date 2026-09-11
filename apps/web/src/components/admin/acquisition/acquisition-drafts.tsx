"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { listListingDrafts, publishListingDraft, type ListingDraft } from "@/lib/acquisition-api";

export function AcquisitionDrafts({ onError }: { onError: (message: string | null) => void }) {
  const [drafts, setDrafts] = useState<ListingDraft[]>([]);
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setDrafts(await listListingDrafts()); setError(null); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Drafts could not be loaded."; setError(message); onError(message); }
  }, [onError]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(timer); }, [load]);

  async function publish(draft: ListingDraft) {
    if (!window.confirm(`Publish ${draft.title ?? draft.externalListingId ?? draft.id} to the renter-facing experience?`)) return;
    setPending(draft.id);
    try { await publishListingDraft(draft.id); await load(); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Draft could not be published."; setError(message); onError(message); }
    finally { setPending(null); }
  }

  return <section aria-labelledby="drafts-heading" className="space-y-4">
    <div><h2 id="drafts-heading" className="text-xl font-semibold">Imported drafts</h2><p className="text-sm text-muted-foreground">Approved acquisition records remain invisible to renters until explicitly published.</p></div>
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    {!error && drafts.length === 0 && <p>No imported drafts are awaiting publication.</p>}
    {drafts.map((draft) => <Card key={draft.id}><CardHeader><CardTitle className="text-base">{draft.title ?? draft.externalListingId ?? draft.id}</CardTitle></CardHeader><CardContent className="space-y-3 text-sm"><dl className="grid grid-cols-2 gap-2"><dt>Rent</dt><dd>{draft.askingRent == null ? "—" : `${draft.currency ?? "SGD"} ${draft.askingRent}`}</dd><dt>Available</dt><dd>{draft.availableFrom ?? "—"}</dd><dt>Source</dt><dd className="truncate">{draft.sourceUrl ?? "—"}</dd><dt>Updated</dt><dd>{new Date(draft.updatedAt).toLocaleString()}</dd></dl><Button disabled={pending !== null} onClick={() => void publish(draft)}>{pending === draft.id ? "Publishing…" : "Publish"}</Button></CardContent></Card>)}
  </section>;
}
