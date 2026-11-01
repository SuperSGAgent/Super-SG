"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Heart, MapPinOff } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-display";
import { listShortlist, removeFromShortlist, ShortlistApiError, type SavedListing } from "@/lib/shortlist-api";
import { useAuth } from "@/components/auth-provider";
import { bedroomCountLabel } from "@/lib/listing-fact-labels";

export function SavedListings() {
  const auth = useAuth();
  const [items, setItems] = useState<SavedListing[] | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [removing, setRemoving] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    setError(null);
    try { setItems(await listShortlist()); }
    catch (cause) { setError(cause instanceof Error ? cause : new Error("Saved listings could not be loaded.")); }
  }, []);

  // SCN-004 source contract: useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (!auth.loading && !auth.isGuest) void Promise.resolve().then(load); }, [auth.isGuest, auth.loading, load]);

  async function remove(listingId: string) {
    setError(null);
    setRemoving((current) => new Set(current).add(listingId));
    try {
      await removeFromShortlist(listingId);
      setItems((current) => current?.filter((item) => item.listingId !== listingId) ?? []);
    } catch (cause) {
      setError(cause instanceof Error ? cause : new Error("The listing could not be removed."));
    } finally {
      setRemoving((current) => { const next = new Set(current); next.delete(listingId); return next; });
    }
  }

  if (!auth.loading && auth.isGuest) return <EmptyState icon={Heart} title="Sign in to save listings" description="Guest access includes search and recommendations. Create an account to keep Saved listings and restore them on another device." />;
  if (items === null && !error) return <LoadingState label="Loading saved listings" />;
  if (items === null && error) {
    const unauthorized = error instanceof ShortlistApiError && error.isUnauthorized;
    return <ErrorState title={unauthorized ? "Sign in to view Saved" : "Saved listings could not load"} description={error.message} actionLabel="Try again" onAction={() => void load()} />;
  }
  if (items?.length === 0) return <EmptyState icon={Heart} title="Nothing saved" description="Listings you save from Results will appear here." />;

  return <>
    {error && <div role="alert" className="mb-4 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error.message}</div>}
    <div className="page-grid">
      {items?.map((item) => <Card key={item.listingId} className={item.listingStatus !== "active" ? "border-amber-300" : undefined}>
        <CardHeader>
          <div className="flex items-start justify-between gap-3">
            <div>
              <CardTitle className="text-base">{item.title ?? `Saved listing ${item.listingId}`}</CardTitle>
              <Badge className="mt-2" variant={item.listingStatus === "active" ? "success" : "outline"}>{item.listingStatus === "active" ? "Available" : item.listingStatus === "inactive" ? "Inactive" : "Missing"}</Badge>
            </div>
            <Button variant="outline" size="sm" disabled={removing.has(item.listingId)} onClick={() => void remove(item.listingId)}>{removing.has(item.listingId) ? "Removing…" : "Remove"}</Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {item.listingStatus === "missing" ? <p className="flex gap-2 text-amber-700"><MapPinOff aria-hidden="true" className="size-4 shrink-0" />This saved listing can no longer be found. It remains here so its status is explicit.</p> : <>
            <p>{item.monthlyRentSgd === null ? "Rent unavailable" : `S$${item.monthlyRentSgd.toLocaleString()}/mo`}{item.bedrooms === null ? "" : ` · ${bedroomCountLabel(item)}`}</p>
            {item.listingStatus === "inactive" && <p className="flex gap-2 text-amber-700"><AlertTriangle aria-hidden="true" className="size-4 shrink-0" />This listing is no longer active.</p>}
            {item.sourceName && <p className="text-xs text-muted-foreground">Source: {item.sourceName}</p>}
          </>}
        </CardContent>
      </Card>)}
    </div>
  </>;
}
