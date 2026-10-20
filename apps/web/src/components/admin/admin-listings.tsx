"use client";

import { EnrichmentDataHealthPanel } from "@/components/admin/enrichment-data-health";
import { ProtectedMedia } from "@/components/protected-media";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ExternalLink, ImageIcon, MapPin, Pencil, RefreshCw, Save, Trash2, X } from "lucide-react";
import { AcquisitionDrafts } from "@/components/admin/acquisition/acquisition-drafts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { deleteCoreListing, listCoreListings, listListingAdminAudit, listListingSources, updateCoreListing, type CoreListing, type CoreListingUpdateInput, type ListingAdminAudit, type ListingSourceSummary } from "@/lib/acquisition-api";
import { correctProperty, enqueueApprovedEnrichment, getListingEnrichment, recomputeAmenities, resolveProperty, type ListingEnrichment } from "@/lib/enrichment-api";

type PublicationFilter = "all" | CoreListing["publicationStatus"];
type DatabaseView = "inventory" | "drafts" | "activity" | "data_health";

function statusClass(status: string | null | undefined) {
  if (status === "published" || status === "active") return "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  if (status === "draft") return "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300";
  return "border-muted-foreground/30 bg-muted text-muted-foreground";
}

function displayRent(listing: CoreListing) {
  return listing.askingRent == null ? "Rent unavailable" : `${listing.currency ?? "SGD"} ${Number(listing.askingRent).toLocaleString()}/month`;
}



export function AdminListings() {
  const [view, setView] = useState<DatabaseView>("inventory");
  const [listings, setListings] = useState<CoreListing[]>([]);
  const [activity, setActivity] = useState<ListingAdminAudit[]>([]);
  const [sources, setSources] = useState<ListingSourceSummary[]>([]);
  const [sourceId, setSourceId] = useState("all");
  const [publication, setPublication] = useState<PublicationFilter>("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<CoreListing | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try { const [inventory, history, listingSources] = await Promise.all([listCoreListings({ limit: 500 }), listListingAdminAudit(100), listListingSources()]); setListings(inventory); setActivity(history); setSources(listingSources); setError(null); }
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
      if (sourceId !== "all" && item.sourceId !== sourceId) return false;
      if (publication !== "all" && item.publicationStatus !== publication) return false;
      if (!needle) return true;
      return [item.title, item.address, item.propertyName, item.externalListingId, item.sourceName]
        .some((value) => value?.toLowerCase().includes(needle));
    });
  }, [listings, publication, query, sourceId]);

  return <section className="space-y-5" aria-label="Core listing database">
    <nav className="flex max-w-full gap-2 overflow-x-auto border-b pb-3" aria-label="Listing database sections">
      <Button variant={view === "inventory" ? "default" : "ghost"} onClick={() => setView("inventory")}>Inventory</Button>
      <Button variant={view === "drafts" ? "default" : "ghost"} onClick={() => setView("drafts")}>Draft publication</Button>
      <Button variant={view === "activity" ? "default" : "ghost"} onClick={() => setView("activity")}>Admin activity</Button>
      <Button variant={view === "data_health" ? "default" : "ghost"} onClick={() => setView("data_health")}>Data health</Button>
    </nav>
    {view === "data_health" && <EnrichmentDataHealthPanel />}
    {view === "drafts" && <AcquisitionDrafts onError={setError} />}
    {view === "activity" && <AdminActivity entries={activity} />}
    {view === "inventory" && <>
      <nav className="flex max-w-full gap-2 overflow-x-auto rounded-xl border bg-card p-2" aria-label="Listing sources">
        <Button className="shrink-0" variant={sourceId === "all" ? "default" : "ghost"} onClick={() => setSourceId("all")}>All sources <span className="ml-1 opacity-70">{listings.length}</span></Button>
        {sources.map((source) => <Button key={source.id} className="shrink-0" variant={sourceId === source.id ? "default" : "ghost"} onClick={() => setSourceId(source.id)}>{source.name} <span className="ml-1 opacity-70">{source.listingCount}</span></Button>)}
      </nav>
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
            {listing.media[0]?.id ? <ProtectedMedia retryable={false} admin id={listing.media[0].id} alt="" className="absolute inset-0 size-full object-cover" /> : <span className="absolute inset-0 grid place-items-center text-muted-foreground"><ImageIcon className="size-7" aria-hidden="true" /></span>}
          </button>
          <div className="min-w-0"><CardHeader className="space-y-3"><div className="flex flex-wrap gap-2"><span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${statusClass(listing.publicationStatus)}`}>{listing.publicationStatus}</span><span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${statusClass(listing.status)}`}>{listing.status ?? "unknown"}</span></div><CardTitle className="break-words text-base">{listing.title ?? listing.externalListingId ?? listing.id}</CardTitle></CardHeader><CardContent className="space-y-2 text-sm"><p className="font-medium">{displayRent(listing)}</p><p className="break-words text-muted-foreground">{listing.address ?? listing.propertyName ?? "Address unavailable"}</p><p className="truncate text-xs text-muted-foreground" title={listing.sourceName}>{listing.sourceName} · {listing.media.length} photo{listing.media.length === 1 ? "" : "s"}</p><Button variant="outline" size="sm" onClick={() => setSelected(listing)}>View database record</Button></CardContent></div>
        </div>
      </Card>)}</div>
    </>}
    {selected && <ListingRecordDialog listing={selected} onClose={() => setSelected(null)} onChanged={async () => { setSelected(null); await load(); }} />}
  </section>;
}

function AdminActivity({ entries }: { entries: ListingAdminAudit[] }) {
  if (entries.length === 0) return <p className="rounded-xl border border-dashed p-8 text-center text-sm text-muted-foreground">No administrator edits or deletions have been recorded.</p>;
  return <div className="space-y-3">{entries.map((entry) => <Card key={entry.id} className="overflow-hidden"><CardContent className="grid gap-2 p-4 text-sm sm:grid-cols-[9rem_minmax(0,1fr)]"><div><span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${entry.action === "deleted" ? "border-destructive/30 bg-destructive/5 text-destructive" : "bg-muted"}`}>{entry.action}</span><p className="mt-2 text-xs text-muted-foreground">{new Date(entry.createdAt).toLocaleString()}</p></div><div className="min-w-0"><p className="break-all font-mono text-xs">{entry.listingId}</p><p className="mt-2 break-words font-medium">{entry.reason}</p><p className="mt-1 break-words text-xs text-muted-foreground">Actor: {entry.actorSubject}</p></div></CardContent></Card>)}</div>;
}

function ListingRecordDialog({ listing, onClose, onChanged }: { listing: CoreListing; onClose: () => void; onChanged: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [deleteConfirmation, setDeleteConfirmation] = useState("");
  const [deleteReason, setDeleteReason] = useState("");
  const [form, setForm] = useState({
    propertyName: listing.propertyName ?? "", address: listing.address ?? "",
    postalCode: listing.postalCode ?? "", unitNumber: listing.unitNumber ?? "", floor: listing.floor ?? "",
    title: listing.title ?? "", description: listing.description ?? "",
    askingRent: listing.askingRent?.toString() ?? "", currency: listing.currency ?? "SGD",
    availabilityText: listing.availabilityText ?? "", maxOccupants: listing.maxOccupants?.toString() ?? "",
    propertyType: listing.propertyType ?? "", bedrooms: listing.bedrooms?.toString() ?? "",
    bathrooms: listing.bathrooms?.toString() ?? "", areaSqft: listing.areaSqft?.toString() ?? "",
    furnishing: listing.furnishing ?? "", leaseTerm: listing.leaseTerm ?? "",
    listingType: listing.listingType, status: listing.status ?? "active",
    publicationStatus: listing.publicationStatus, reason: "",
  });
  const sourceDetails = (listing.normalizationMetadata?.sourceDetails ?? {}) as Record<string, unknown>;
  const tags = Array.isArray(sourceDetails.tags) ? sourceDetails.tags.map(String) : [];
  const featureCodes = Array.isArray(sourceDetails.featureCodes) ? sourceDetails.featureCodes.map(String) : [];
  const tenantCodes = Array.isArray(sourceDetails.tenantRequirementCodes) ? sourceDetails.tenantRequirementCodes.map(String) : [];
  const save = async () => {
    setSaving(true); setDialogError(null);
    const numeric = (value: string) => value.trim() === "" ? null : Number(value);
    const input: CoreListingUpdateInput = { reason: form.reason.trim() };
    const changedText = (value: string, original: string | null | undefined) => value.trim() !== (original ?? "");
    if (changedText(form.propertyName, listing.propertyName)) input.propertyName = form.propertyName.trim() || null;
    if (changedText(form.address, listing.address)) input.address = form.address.trim() || null;
    if (changedText(form.postalCode, listing.postalCode)) input.postalCode = form.postalCode.trim() || null;
    if (changedText(form.unitNumber, listing.unitNumber)) input.unitNumber = form.unitNumber.trim() || null;
    if (changedText(form.floor, listing.floor)) input.floor = form.floor.trim() || null;
    if (changedText(form.title, listing.title)) input.title = form.title.trim() || null;
    if (changedText(form.description, listing.description)) input.description = form.description.trim() || null;
    if (form.askingRent !== (listing.askingRent?.toString() ?? "")) input.askingRent = numeric(form.askingRent);
    if (form.currency !== (listing.currency ?? "SGD")) input.currency = form.currency.trim().toUpperCase() || null;
    if (changedText(form.availabilityText, listing.availabilityText)) input.availabilityText = form.availabilityText.trim() || null;
    if (form.maxOccupants !== (listing.maxOccupants?.toString() ?? "")) input.maxOccupants = numeric(form.maxOccupants);
    if (form.propertyType !== (listing.propertyType ?? "")) input.propertyType = form.propertyType ? form.propertyType as CoreListing["propertyType"] : null;
    if (form.bedrooms !== (listing.bedrooms?.toString() ?? "")) input.bedrooms = numeric(form.bedrooms);
    if (form.bathrooms !== (listing.bathrooms?.toString() ?? "")) input.bathrooms = numeric(form.bathrooms);
    if (form.areaSqft !== (listing.areaSqft?.toString() ?? "")) input.areaSqft = numeric(form.areaSqft);
    if (changedText(form.furnishing, listing.furnishing)) input.furnishing = form.furnishing.trim() || null;
    if (changedText(form.leaseTerm, listing.leaseTerm)) input.leaseTerm = form.leaseTerm.trim() || null;
    if (form.listingType !== listing.listingType) input.listingType = form.listingType;
    if (form.status !== (listing.status ?? "active")) input.status = form.status as "active" | "unavailable";
    if (form.publicationStatus !== listing.publicationStatus) input.publicationStatus = form.publicationStatus;
    try { await updateCoreListing(listing.id, input); await onChanged(); }
    catch (cause) { setDialogError(cause instanceof Error ? cause.message : "Listing update failed."); }
    finally { setSaving(false); }
  };
  const remove = async () => {
    if (deleteConfirmation !== listing.id) return;
    setSaving(true); setDialogError(null);
    try { await deleteCoreListing(listing.id, deleteReason.trim()); await onChanged(); }
    catch (cause) { setDialogError(cause instanceof Error ? cause.message : "Listing deletion failed."); }
    finally { setSaving(false); }
  };
  return <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-0 sm:items-center sm:p-6" role="dialog" aria-modal="true" aria-label="Listing database record" onClick={onClose}>
    <div className="max-h-[92dvh] w-full max-w-4xl overflow-y-auto rounded-t-2xl bg-background shadow-2xl sm:rounded-2xl" onClick={(event) => event.stopPropagation()}>
      <div className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b bg-background/95 p-4 backdrop-blur sm:p-6"><div className="min-w-0"><p className="text-xs font-semibold uppercase tracking-wide text-primary">Core listing record</p><h2 className="mt-1 break-words text-xl font-semibold">{listing.title ?? listing.externalListingId ?? listing.id}</h2><p className="mt-1 break-all font-mono text-xs text-muted-foreground">{listing.id}</p></div><div className="flex shrink-0 gap-1"><Button variant="outline" size="sm" onClick={() => setEditing((value) => !value)}><Pencil className="size-4" />{editing ? "Cancel edit" : "Edit"}</Button><Button variant="ghost" size="icon" onClick={onClose} aria-label="Close listing record"><X className="size-5" /></Button></div></div>
      <div className="space-y-6 p-4 sm:p-6">
        {dialogError && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{dialogError}</p>}
        {listing.media.length > 0 && <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{listing.media.map((media, index) => <ProtectedMedia admin key={media.id} id={media.id} type={media.mimeType.startsWith("video/") ? "video" : "image"} alt={`Listing photo ${index + 1}`} className="aspect-[4/3] size-full rounded-xl border object-cover" />)}</div>}
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-[auto_1fr_auto_1fr]"><dt className="font-medium">Publication</dt><dd>{listing.publicationStatus}</dd><dt className="font-medium">Lifecycle</dt><dd>{listing.status ?? "NA"}</dd><dt className="font-medium">Rent</dt><dd>{displayRent(listing)}</dd><dt className="font-medium">Availability</dt><dd>{listing.availabilityText ?? "NA"}</dd><dt className="font-medium">Max occupants</dt><dd>{listing.maxOccupants == null ? "NA" : `${listing.maxOccupants} pax`}</dd><dt className="font-medium">Property type</dt><dd>{listing.propertyType?.replace("_", " ") ?? "NA"}</dd><dt className="font-medium">Rental mode</dt><dd>{listing.listingType.replace("_", " ")}</dd><dt className="font-medium">Bedrooms</dt><dd>{listing.bedrooms ?? "NA"}</dd><dt className="font-medium">Area</dt><dd>{listing.areaSqft ? `${listing.areaSqft} sqft` : "NA"}</dd><dt className="font-medium">Furnishing</dt><dd>{listing.furnishing?.replace("_", " ") ?? "NA"}</dd><dt className="font-medium">Source</dt><dd className="break-words sm:col-span-3">{listing.sourceName}{listing.sourcePlatform ? ` · ${listing.sourcePlatform}` : ""}</dd><dt className="font-medium">Address</dt><dd className="break-words sm:col-span-3">{listing.address ?? listing.propertyName ?? "NA"}</dd></dl>
        {listing.description && <div><h3 className="font-medium">Description</h3><p className="mt-2 whitespace-pre-wrap break-words text-sm leading-6 text-muted-foreground">{listing.description}</p></div>}
        {(tags.length > 0 || featureCodes.length > 0 || tenantCodes.length > 0) && <div className="space-y-3"><h3 className="font-medium">Source details</h3>{tags.length > 0 && <div className="flex flex-wrap gap-2">{tags.map((tag) => <span key={tag} className="rounded-full border bg-muted px-2.5 py-1 text-xs">{tag}</span>)}</div>}<dl className="grid gap-2 text-sm sm:grid-cols-[auto_1fr]"><dt className="font-medium">Features</dt><dd className="break-words text-muted-foreground">{featureCodes.join(", ") || "—"}</dd><dt className="font-medium">Tenant requirements</dt><dd className="break-words text-muted-foreground">{tenantCodes.join(", ") || "—"}</dd></dl></div>}
        {editing && <div className="space-y-4 rounded-xl border bg-muted/30 p-4"><div><h3 className="font-semibold">Edit canonical record</h3><p className="mt-1 text-xs text-muted-foreground">Saving appends a new observation and audit entry. Source evidence is unchanged.</p></div><div className="grid gap-3 sm:grid-cols-2">
          <EditField label="Title" value={form.title} onChange={(value) => setForm({ ...form, title: value })} wide />
          <EditField label="Property name" value={form.propertyName} onChange={(value) => setForm({ ...form, propertyName: value })} />
          <EditField label="Postal code" value={form.postalCode} onChange={(value) => setForm({ ...form, postalCode: value })} />
          <EditField label="Address" value={form.address} onChange={(value) => setForm({ ...form, address: value })} wide />
          <EditField label="Unit number" value={form.unitNumber} onChange={(value) => setForm({ ...form, unitNumber: value })} />
          <EditField label="Floor" value={form.floor} onChange={(value) => setForm({ ...form, floor: value })} />
          <EditField label="Rent" value={form.askingRent} onChange={(value) => setForm({ ...form, askingRent: value })} type="number" />
          <EditField label="Currency" value={form.currency} onChange={(value) => setForm({ ...form, currency: value })} />
          <EditField label="Availability" value={form.availabilityText} onChange={(value) => setForm({ ...form, availabilityText: value })} placeholder="Immediate, end of month, or NA" />
          <EditField label="Max occupants" value={form.maxOccupants} onChange={(value) => setForm({ ...form, maxOccupants: value })} type="number" />
          <label className="text-sm font-medium">Property type<select value={form.propertyType} onChange={(event) => setForm({ ...form, propertyType: event.target.value as typeof form.propertyType })} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal"><option value="">NA</option><option value="hdb_block">HDB</option><option value="condominium">Condo</option><option value="apartment">Apartment</option><option value="landed">Landed</option><option value="other">Other</option></select></label>
          <EditField label="Bedrooms" value={form.bedrooms} onChange={(value) => setForm({ ...form, bedrooms: value })} type="number" />
          <EditField label="Bathrooms" value={form.bathrooms} onChange={(value) => setForm({ ...form, bathrooms: value })} type="number" />
          <EditField label="Area (sqft)" value={form.areaSqft} onChange={(value) => setForm({ ...form, areaSqft: value })} type="number" />
          <EditField label="Furnishing" value={form.furnishing} onChange={(value) => setForm({ ...form, furnishing: value })} />
          <EditField label="Lease term" value={form.leaseTerm} onChange={(value) => setForm({ ...form, leaseTerm: value })} wide />
          <label className="text-sm font-medium">Listing type<select value={form.listingType} onChange={(event) => setForm({ ...form, listingType: event.target.value as CoreListing["listingType"] })} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal"><option value="room">Room</option><option value="whole_unit">Whole unit</option></select></label>
          <label className="text-sm font-medium">Availability<select value={form.status} onChange={(event) => setForm({ ...form, status: event.target.value as "active" | "unavailable" })} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal"><option value="active">Active</option><option value="unavailable">Unavailable</option></select></label>
          <label className="text-sm font-medium">Publication<select value={form.publicationStatus} onChange={(event) => setForm({ ...form, publicationStatus: event.target.value as CoreListing["publicationStatus"] })} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal"><option value="draft">Draft</option><option value="published">Published</option><option value="archived">Archived</option></select></label>
          <label className="text-sm font-medium sm:col-span-2">Description<textarea value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} rows={7} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal" /></label>
          <label className="text-sm font-medium sm:col-span-2">Reason for change<input value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} placeholder="Required for the audit log" className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal" /></label>
        </div><Button disabled={saving || form.reason.trim().length < 3} onClick={() => void save()}><Save className="size-4" />Save new version</Button></div>}
        <EnrichmentPanel listing={listing} />
        <div className="space-y-3 rounded-xl border border-destructive/30 p-4"><div><h3 className="font-semibold text-destructive">Permanent database deletion</h3><p className="mt-1 text-xs text-muted-foreground">Removes the canonical listing, observations, media metadata, and shortlist links. Raw acquisition evidence and stored objects remain for audit.</p></div><label className="block text-sm font-medium">Reason<input value={deleteReason} onChange={(event) => setDeleteReason(event.target.value)} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal" /></label><label className="block text-sm font-medium">Type the listing ID to confirm<input value={deleteConfirmation} onChange={(event) => setDeleteConfirmation(event.target.value)} placeholder={listing.id} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-mono text-xs font-normal" /></label><Button variant="destructive" disabled={saving || deleteReason.trim().length < 3 || deleteConfirmation !== listing.id} onClick={() => void remove()}><Trash2 className="size-4" />Delete permanently</Button></div>
        {listing.sourceUrl && <a href={listing.sourceUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 break-all text-sm font-medium text-primary hover:underline">Open original source<ExternalLink className="size-4 shrink-0" aria-hidden="true" /></a>}
      </div>
    </div>
  </div>;
}

function EnrichmentPanel({ listing }: { listing: CoreListing }) {
  const [data, setData] = useState<ListingEnrichment | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [radiusM, setRadiusM] = useState(1000);
  const [queuedMessage, setQueuedMessage] = useState<string | null>(null);
  const [manual, setManual] = useState({ address: listing.address ?? "", postalCode: listing.postalCode ?? "", latitude: listing.latitude?.toString() ?? "", longitude: listing.longitude?.toString() ?? "", reason: "" });
  const reload = useCallback(async () => {
    try { setData(await getListingEnrichment(listing.id)); setError(null); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Enrichment could not be loaded."); }
  }, [listing.id]);
  useEffect(() => { const timer = window.setTimeout(() => void reload(), 0); return () => window.clearTimeout(timer); }, [reload]);
  const perform = async (action: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await action(); await reload(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Enrichment action failed."); }
    finally { setBusy(false); }
  };
  const geo = data?.geoFact;
  const amenities = data?.amenities;
  return <div className="space-y-4 rounded-xl border p-4" aria-label="Address and amenity enrichment">
    <div><h3 className="flex items-center gap-2 font-semibold"><MapPin className="size-4" />Address & amenities</h3><p className="mt-1 text-xs text-muted-foreground">Coordinates require a unique official match or an audited manual correction. Distances below are straight-line; walking distance and operating hours are not verified.</p></div>
    {error && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
    <dl className="grid gap-2 text-sm sm:grid-cols-[auto_1fr]">
      <dt className="font-medium">Geo status</dt><dd>{geo ? `${geo.precision}${geo.ambiguous ? " · ambiguous" : ""}${geo.usable ? " · current precise evidence" : " · not usable / stale"} · revision ${geo.revision}` : "Not resolved"}</dd>
      <dt className="font-medium">Coordinates</dt><dd>{geo?.usable && geo.latitude != null ? `${geo.latitude.toFixed(6)}, ${geo.longitude?.toFixed(6)}` : "Unknown"}</dd>
      <dt className="font-medium">Amenity coverage</dt><dd>{amenities?.coverageStatus ?? "Not calculated"}{amenities?.stale ? " · stale" : ""}</dd>
      <dt className="font-medium">Search radius</dt><dd>{amenities ? `${amenities.radiusM} m straight-line` : "Not calculated"}</dd>
      <dt className="font-medium">Unknown categories</dt><dd>{amenities ? (amenities.unknownCategories.join(", ") || "None") : "Not evaluated"}</dd>
    </dl>
    {amenities && <div className="grid gap-2 sm:grid-cols-2">{Object.entries(amenities.counts).map(([category, count]) => <div key={category} className="rounded-lg bg-muted p-3 text-sm"><p className="font-medium">{category.replaceAll("_", " ")} · {count}</p><p className="mt-1 text-xs text-muted-foreground">{amenities.nearest[category] ? `Nearest: ${amenities.nearest[category]?.name} · ${amenities.nearest[category]?.distanceM} m straight-line` : "No covered place within radius"}</p></div>)}</div>}
    <label className="block text-sm font-medium">Amenity search radius<select value={radiusM} onChange={(event) => setRadiusM(Number(event.target.value))} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal"><option value={500}>500 m straight-line</option><option value={1000}>1,000 m straight-line</option><option value={2000}>2,000 m straight-line</option><option value={5000}>5,000 m straight-line</option></select></label>
    {queuedMessage && <p role="status" className="break-words text-sm">{queuedMessage}</p>}
    <Button variant="outline" disabled={busy} onClick={() => void perform(async () => { const job = await enqueueApprovedEnrichment(listing.id); setQueuedMessage(`Approved evidence ${job.kind} check queued (${job.status}). Refresh evidence after the worker completes; missing coordinates or coverage remain unknown.`); })}>Queue approved address & POI check</Button>
    <Button variant="outline" disabled={busy} onClick={() => void reload()}>Refresh enrichment evidence</Button>
    <div className="flex flex-wrap gap-2"><Button variant="outline" disabled={busy || !listing.propertyId} onClick={() => void perform(() => resolveProperty(listing.propertyId!))}>Resolve with OneMap</Button><Button variant="outline" disabled={busy || !geo?.usable} onClick={() => void perform(() => recomputeAmenities(listing.id, radiusM))}>Recompute amenities</Button></div>
    {geo?.ambiguous && <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-sm"><p className="font-medium">Multiple candidates or insufficient exact evidence — administrator confirmation required</p><ul className="mt-2 space-y-1 text-xs text-muted-foreground">{geo.candidates.map((candidate) => <li key={`${candidate.address}-${candidate.postalCode}`}>{candidate.address}{candidate.postalCode ? ` · ${candidate.postalCode}` : ""}</li>)}</ul></div>}
    <div className="grid gap-3 rounded-lg bg-muted/40 p-3 sm:grid-cols-2"><EditField label="Corrected address" value={manual.address} onChange={(value) => setManual({ ...manual, address: value })} wide /><EditField label="Postal code" value={manual.postalCode} onChange={(value) => setManual({ ...manual, postalCode: value })} /><EditField label="Latitude" value={manual.latitude} onChange={(value) => setManual({ ...manual, latitude: value })} type="number" /><EditField label="Longitude" value={manual.longitude} onChange={(value) => setManual({ ...manual, longitude: value })} type="number" /><EditField label="Correction reason" value={manual.reason} onChange={(value) => setManual({ ...manual, reason: value })} wide /><Button className="sm:col-span-2" disabled={busy || !listing.propertyId || manual.reason.trim().length < 8 || !manual.latitude.trim() || !manual.longitude.trim() || !Number.isFinite(Number(manual.latitude)) || !Number.isFinite(Number(manual.longitude))} onClick={() => void perform(() => correctProperty(listing.propertyId!, { standardizedAddress: manual.address, postalCode: manual.postalCode, latitude: Number(manual.latitude), longitude: Number(manual.longitude), reason: manual.reason }))}>Save geo correction</Button></div>
  </div>;
}

function EditField({ label, value, onChange, type = "text", wide = false, placeholder }: { label: string; value: string; onChange: (value: string) => void; type?: string; wide?: boolean; placeholder?: string }) {
  return <label className={`text-sm font-medium ${wide ? "sm:col-span-2" : ""}`}>{label}<input type={type} value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} className="mt-1 w-full rounded-lg border bg-background px-3 py-2 font-normal" /></label>;
}
