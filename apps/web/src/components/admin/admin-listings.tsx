"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ExternalLink, ImageIcon, RefreshCw, X } from "lucide-react";
import { AcquisitionDrafts } from "@/components/admin/acquisition/acquisition-drafts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { listCoreListings, type CoreListing } from "@/lib/acquisition-api";

type PublicationFilter = "all" | CoreListing["publicationStatus"];
type DatabaseView = "inventory" | "drafts";

function statusClass(status: string | null | undefined) {
  if (status === "published" || status === "active") return "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  if (status === "draft") return "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300";
  return "border-muted-foreground/30 bg-muted text-muted-foreground";
}

function displayRent(listing: CoreListing) {
  return listing.askingRent == null ? "Rent unavailable" : `${listing.currency ?? "SGD"} ${Number(listing.askingRent).toLocaleString()}/month`;
}

function DatabaseImage({ src, alt, className }: { src: string; alt: string; className: string }) {
  // Signed object-storage URLs are dynamic and intentionally bypass Next image optimization.
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt={alt} className={className} />;
}

export function AdminListings() {
  const [view, setView] = useState<DatabaseView>("inventory");
  const [listings, setListings] = useState<CoreListing[]>([]);
  const [publication, setPublication] = useState<PublicationFilter>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<CoreListing | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try { setListings(await listCoreListings({ limit: 500 })); setError(null); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Listing database could not be loaded."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 0); return () => window.clearTimeout(timer); }, [load]);

  const counts = useMemo(() => ({
    all: listings.length,
    draft: listings.filter((item) => item.publicationStatus === "draft").length,
    published: listings.filter((item) => item.publicationStatus === "published").length,
    archived: listings.filter((item) => item.publicationStatus === "archived").length,
    unavailable: listings.filter((item) => item.status === "unavailable").length,
  }), [listings]);
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return listings.filter((item) => {
      if (publication !== "all" && item.publicationStatus !== publication) return false;
      if (!needle) return true;
      return [item.title, item.address, item.propertyName, item.externalListingId, item.sourceName]
        .some((value) => value?.toLowerCase().includes(needle));
    });
  }, [listings, publication, query]);

  return <section className="space-y-5" aria-label="Core listing database">
    <nav className="flex max-w-full gap-2 overflow-x-auto border-b pb-3" aria-label="Listing database sections">
      <Button variant={view === "inventory" ? "default" : "ghost"} onClick={() => setView("inventory")}>Inventory</Button>
      <Button variant={view === "drafts" ? "default" : "ghost"} onClick={() => setView("drafts")}>Draft publication</Button>
    </nav>
    {view === "drafts" && <AcquisitionDrafts onError={setError} />}
    {view === "inventory" && <>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        {(["all", "draft", "published", "archived", "unavailable"] as const).map((key) => <div key={key} className="min-w-0 rounded-xl border bg-card p-4"><dt className="truncate text-xs font-medium uppercase tracking-wide text-muted-foreground">{key}</dt><dd className="mt-1 text-2xl font-semibold">{counts[key]}</dd></div>)}
      </dl>
      <div className="flex flex-col gap-3 rounded-xl border bg-card p-4 sm:flex-row sm:items-end">
        <label className="min-w-0 flex-1 text-sm font-medium">Search inventory<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Title, address, source, or external ID" className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal" /></label>
        <label className="text-sm font-medium sm:w-48">Publication<select value={publication} onChange={(event) => setPublication(event.target.value as PublicationFilter)} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal"><option value="all">All statuses</option><option value="draft">Draft</option><option value="published">Published</option><option value="archived">Archived</option></select></label>
        <Button variant="outline" disabled={loading} onClick={() => void load()}><RefreshCw className={`size-4 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />Refresh</Button>
      </div>
      {error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
      {!error && loading && <p className="text-sm text-muted-foreground">Loading core listings…</p>}
      {!error && !loading && filtered.length === 0 && <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">No listings match the current filters.</p>}
      <div className="grid min-w-0 gap-4 lg:grid-cols-2">{filtered.map((listing) => <Card key={listing.id} className="min-w-0 overflow-hidden">
        <div className="grid min-w-0 sm:grid-cols-[160px_minmax(0,1fr)]">
          <button type="button" onClick={() => setSelected(listing)} className="relative min-h-36 overflow-hidden bg-muted text-left focus-visible:outline-2" aria-label={`Inspect ${listing.title ?? listing.externalListingId ?? listing.id}`}>
            {listing.media[0]?.previewUrl ? <DatabaseImage src={listing.media[0].previewUrl} alt="" className="absolute inset-0 size-full object-cover" /> : <span className="absolute inset-0 grid place-items-center text-muted-foreground"><ImageIcon className="size-7" aria-hidden="true" /></span>}
          </button>
          <div className="min-w-0"><CardHeader className="space-y-3"><div className="flex flex-wrap gap-2"><span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${statusClass(listing.publicationStatus)}`}>{listing.publicationStatus}</span><span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${statusClass(listing.status)}`}>{listing.status ?? "unknown"}</span></div><CardTitle className="break-words text-base">{listing.title ?? listing.externalListingId ?? listing.id}</CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p className="font-medium">{displayRent(listing)}</p><p className="break-words text-muted-foreground">{listing.address ?? listing.propertyName ?? "Address unavailable"}</p><p className="truncate text-xs text-muted-foreground" title={listing.sourceName}>{listing.sourceName} · {listing.media.length} photo{listing.media.length === 1 ? "" : "s"}</p><Button variant="outline" size="sm" onClick={() => setSelected(listing)}>View database record</Button></CardContent></div>
        </div>
      </Card>)}</div>
    </>}
    {selected && <ListingRecordDialog listing={selected} onClose={() => setSelected(null)} />}
  </section>;
}

function ListingRecordDialog({ listing, onClose }: { listing: CoreListing; onClose: () => void }) {
  return <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 sm:items-center sm:p-6" role="dialog" aria-modal="true" aria-label="Listing database record" onClick={onClose}>
    <div className="max-h-[92dvh] w-full max-w-4xl overflow-y-auto rounded-t-2xl bg-background shadow-2xl sm:rounded-2xl" onClick={(event) => event.stopPropagation()}>
      <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b bg-background/95 p-4 backdrop-blur sm:p-6"><div className="min-w-0"><p className="text-xs font-semibold uppercase tracking-wide text-primary">Core listing record</p><h2 className="mt-1 break-words text-xl font-semibold">{listing.title ?? listing.externalListingId ?? listing.id}</h2><p className="mt-1 break-all font-mono text-xs text-muted-foreground">{listing.id}</p></div><Button variant="ghost" size="icon" onClick={onClose} aria-label="Close listing record"><X className="size-5" /></Button></div>
      <div className="space-y-6 p-4 sm:p-6">
        {listing.media.length > 0 && <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{listing.media.map((media, index) => media.previewUrl && <a key={media.id} href={media.previewUrl} target="_blank" rel="noreferrer" className="overflow-hidden rounded-xl border bg-muted"><DatabaseImage src={media.previewUrl} alt={`Listing photo ${index + 1}`} className="aspect-[4/3] size-full object-cover" /></a>)}</div>}
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-[auto_1fr_auto_1fr]"><dt className="font-medium">Publication</dt><dd>{listing.publicationStatus}</dd><dt className="font-medium">Availability</dt><dd>{listing.status ?? "—"}</dd><dt className="font-medium">Rent</dt><dd>{displayRent(listing)}</dd><dt className="font-medium">Available from</dt><dd>{listing.availableFrom ?? "—"}</dd><dt className="font-medium">Type</dt><dd>{listing.listingType.replace("_", " ")}</dd><dt className="font-medium">Bedrooms</dt><dd>{listing.bedrooms ?? "—"}</dd><dt className="font-medium">Area</dt><dd>{listing.areaSqft ? `${listing.areaSqft} sqft` : "—"}</dd><dt className="font-medium">Furnishing</dt><dd>{listing.furnishing ?? "—"}</dd><dt className="font-medium">Source</dt><dd className="break-words sm:col-span-3">{listing.sourceName}{listing.sourcePlatform ? ` · ${listing.sourcePlatform}` : ""}</dd><dt className="font-medium">Address</dt><dd className="break-words sm:col-span-3">{listing.address ?? listing.propertyName ?? "—"}</dd></dl>
        {listing.description && <div><h3 className="font-medium">Description</h3><p className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-muted-foreground">{listing.description}</p></div>}
        {listing.sourceUrl && <a href={listing.sourceUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 break-all text-sm font-medium text-primary hover:underline">Open original source<ExternalLink className="size-4 shrink-0" aria-hidden="true" /></a>}
      </div>
    </div>
  </div>;
}
