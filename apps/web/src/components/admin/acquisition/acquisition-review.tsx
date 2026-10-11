"use client";

import { AcquisitionContacts } from "@/components/admin/acquisition/acquisition-contacts";
import { ProtectedMedia } from "@/components/protected-media";
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { decideReviewItems, listReviewItems, type ReviewDecisionResult, type ReviewItem } from "@/lib/acquisition-api";

function value(value: unknown) { return value === null || value === undefined ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value); }

export function AcquisitionReview({ onError, refreshKey = 0, jobId = null, onClearJob }: { onError: (message: string | null) => void; refreshKey?: number; jobId?: string | null; onClearJob?: () => void }) {
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [detail, setDetail] = useState<ReviewItem | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<ReviewDecisionResult[]>([]);
  const [pending, setPending] = useState(false);
  const load = useCallback(async () => {
    try {
      const next = await listReviewItems(jobId ? { jobId } : { status: "pending_review", includeAvailabilityWarnings: true });
      setItems(next);
      setSelected((current) => new Set(next.filter((item) => item.reviewEligible && current.has(item.id)).map((item) => item.id)));
      setError(null);
    }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Review queue could not be loaded."; setError(message); onError(message); }
  }, [jobId, onError]);
  useEffect(() => {
    const initial = window.setTimeout(() => void load(), 0);
    const timer = window.setInterval(() => void load(), 3000);
    return () => { window.clearTimeout(initial); window.clearInterval(timer); };
  }, [load, refreshKey]);

  function toggle(id: string) { if (!items.some((item) => item.id === id && item.reviewEligible)) return; setSelected((current) => { const next = new Set(current); if (next.has(id)) next.delete(id); else next.add(id); return next; }); }
  const selectableIds = items.filter((item) => item.reviewEligible).map((item) => item.id);
  const selectedEligibleIds = selectableIds.filter((id) => selected.has(id));
  const approvedDatabaseCount = items.filter((item) => item.captureStatus === "approved_database").length;
  const databaseUpdateCount = items.filter((item) => item.captureStatus === "database_update_pending").length;
  const previouslyCapturedCount = items.filter((item) => item.captureStatus === "previously_captured").length;
  const firstSeenInJobCount = items.filter((item) => item.captureStatus === "first_seen_in_job").length;
  const allSelected = selectableIds.length > 0 && selectableIds.every((id) => selected.has(id));
  function toggleAll() { setSelected(allSelected ? new Set() : new Set(selectableIds)); }
  function inspect(id: string) { setDetail(items.find((item) => item.id === id) ?? null); }
  async function decide(decision: "approve" | "reject") {
    const selectedItems = items.filter((item) => item.reviewEligible && selected.has(item.id)); if (!selectedItems.length || (decision === "reject" && !reason.trim())) return;
    if (decision === "approve") {
      const updateCount = selectedItems.filter((item) => item.databaseStatus === "update_pending").length;
      const newCount = selectedItems.length - updateCount;
      if (!window.confirm(`Approve ${selectedItems.length} selected revision(s)? ${newCount} new listing(s) will become unpublished drafts and ${updateCount} existing listing(s) will receive a new versioned observation.`)) return;
    }
    setPending(true); setResults([]);
    try { const next = await decideReviewItems(selectedItems, decision, reason.trim() || undefined); setResults(next); setSelected(new Set()); setDetail(null); await load(); }
    catch (cause) { const message = cause instanceof Error ? cause.message : "Review command failed."; setError(message); onError(message); }
    finally { setPending(false); }
  }

  return <section aria-labelledby="review-heading" className="space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3"><div className="min-w-0 max-w-3xl"><h2 id="review-heading" className="text-xl font-semibold">{jobId ? "Job results" : "Pending review"}</h2><p className="break-words text-sm leading-6 text-muted-foreground">{jobId ? <>Showing the unique representative listings processed by job <span className="break-all font-mono">{jobId}</span>. Unchanged database records are read-only; material parser changes require explicit approval.</> : "New listings and material updates to existing listings can be selected. Unchanged database records and first-pass availability warnings remain read-only."}</p></div><div className="flex flex-wrap gap-2">{jobId && <Button variant="ghost" onClick={onClearJob}>Show pending only</Button>}<Button variant="outline" onClick={() => void load()}>Refresh now</Button></div></div>
    {jobId && <p role="status" className="rounded-lg border bg-muted/20 p-3 text-sm">Approved in database: <strong>{approvedDatabaseCount}</strong> · existing listings awaiting update approval: <strong>{databaseUpdateCount}</strong> · captured before this job and awaiting approval: <strong>{previouslyCapturedCount}</strong> · first seen in this job: <strong>{firstSeenInJobCount}</strong>.</p>}
    {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
    <div className="flex flex-wrap items-end gap-2 rounded-lg border p-3">
      <label className="flex min-w-64 flex-1 flex-col gap-1 text-sm">Rejection reason<input className="rounded-md border bg-background px-3 py-2" value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Required when rejecting" /></label>
      <label className="flex min-h-10 items-center gap-2 rounded-md border px-3 text-sm font-medium"><input type="checkbox" checked={allSelected} disabled={selectableIds.length === 0} onChange={toggleAll} />Select reviewable ({selectableIds.length})</label>
      <Button disabled={pending || selectedEligibleIds.length === 0} onClick={() => decide("approve")}>Approve selected ({selectedEligibleIds.length})</Button>
      <Button variant="destructive" disabled={pending || selectedEligibleIds.length === 0 || !reason.trim()} onClick={() => decide("reject")}>Reject selected</Button>
    </div>
    {results.length > 0 && <div role="status" className="rounded-lg border p-3 text-sm"><p className="font-medium">Review results</p><ul>{results.map((result) => <li key={result.itemId}>{result.itemId}: {result.error ?? result.status}{result.promotionListingId ? ` → listing ${result.promotionListingId}` : ""}</li>)}</ul></div>}
    {!error && items.length === 0 && <p>{jobId ? "This job did not process any listing records." : "No records are awaiting review."}</p>}
    <div className="grid min-w-0 gap-4 lg:grid-cols-2"><div className="min-w-0 space-y-3">{items.map((item) => <Card key={item.id} className="overflow-hidden"><ReviewPreview item={item} /><CardHeader><CardTitle className="text-base"><label className="flex min-w-0 items-start gap-3"><input className="mt-1" type="checkbox" disabled={!item.reviewEligible} checked={item.reviewEligible && selected.has(item.id)} onChange={() => toggle(item.id)} aria-label={`Select ${String(item.parsedPayload.title ?? item.externalId)}`} /><span className="min-w-0 break-words">{String(item.parsedPayload.title ?? `Source item ${item.externalId}`)}</span></label></CardTitle></CardHeader><CardContent className="space-y-3 text-sm"><p className="text-muted-foreground">Published {item.sourcePublishedAt ? new Date(item.sourcePublishedAt).toLocaleString() : "time unavailable"} · last seen {new Date(item.lastSeenAt ?? item.observedAt).toLocaleString()}</p><div className="flex flex-wrap gap-2"><span className="rounded-full border px-2 py-0.5 font-medium">{item.reviewStatus.replace("_", " ")}</span>{item.databaseStatus === "already_in_database" && <span className="rounded-full border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 font-medium text-sky-700 dark:text-sky-300">Approved in database · read only</span>}{item.databaseStatus === "update_pending" && <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-medium text-amber-700 dark:text-amber-300">Existing listing · update requires approval</span>}{item.databaseStatus === "new" && item.captureStatus === "awaiting_approval" && <span className="rounded-full border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 font-medium text-violet-700 dark:text-violet-300">Awaiting approval · not in core database</span>}{item.databaseStatus === "new" && item.captureStatus === "previously_captured" && <span className="rounded-full border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 font-medium text-violet-700 dark:text-violet-300">Captured before this job · awaiting approval</span>}{item.databaseStatus === "new" && item.captureStatus === "first_seen_in_job" && <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-medium text-emerald-700 dark:text-emerald-300">First seen in this job · awaiting approval</span>}{item.reviewReason === "suspected_unavailable" && <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-medium text-amber-700 dark:text-amber-300">Possibly unavailable · check 1/2</span>}{item.matchResolution && item.databaseStatus !== "already_in_database" && <span className={`rounded-full border px-2 py-0.5 font-medium ${item.matchResolution === "review" ? "border-amber-500/30 bg-amber-500/10" : ""}`}>{item.matchResolution.replace("_", " ")}{item.matchScore != null ? ` · ${(Number(item.matchScore) * 100).toFixed(1)}%` : ""}</span>}</div><p className="text-muted-foreground">{item.materialDiff.length} material changes · {item.media.length} staged images · {item.duplicateHints.length} exact duplicate hints</p>{item.databaseListingId && <p className="break-all text-xs text-muted-foreground">Database listing: {item.databaseListingId} · {item.databaseListingStatus ?? "unknown"} / {item.databasePublicationStatus ?? "unknown"}</p>}{item.reviewReason && !["already_in_database", "suspected_unavailable"].includes(item.reviewReason) && <p>Review reason: <span className="font-medium">{item.reviewReason.replaceAll("_", " ")}</span></p>}<Button variant="outline" onClick={() => inspect(item.id)}>Review evidence</Button></CardContent></Card>)}</div>
      {detail && <ReviewDetail key={`${detail.id}:${detail.latestRevisionId}`} item={detail} onClose={() => setDetail(null)} />}
    </div>
  </section>;
}

function ReviewPreview({ item }: { item: ReviewItem }) {
  const previews = [...item.media]
    .sort((left, right) => left.position - right.position)
    .filter((media) => media.id)
    .slice(0, 3);
  if (previews.length === 0) return null;
  return <div className={`grid aspect-[16/7] gap-px overflow-hidden bg-border ${previews.length > 1 ? "grid-cols-3" : "grid-cols-1"}`}>
    {previews.map((media, index) => <div key={media.id} className={`relative min-w-0 overflow-hidden bg-muted ${index === 0 && previews.length > 1 ? "col-span-2" : ""}`}>
      {/* Signed preview hosts are runtime-configured and cannot use a static next/image allowlist. */}
      <ProtectedMedia admin kind="staged" id={media.id} className="size-full object-cover" alt={`Listing preview ${media.position + 1}`} />
      {index === previews.length - 1 && item.media.length > previews.length && <span className="absolute bottom-2 right-2 rounded-full bg-black/70 px-2 py-1 text-xs font-medium text-white">+{item.media.length - previews.length}</span>}
    </div>)}
  </div>;
}

function ReviewDetail({ item, onClose }: { item: ReviewItem; onClose: () => void }) {
  const details = (item.parsedPayload.sourceDetails ?? {}) as Record<string, unknown>;
  const tags = Array.isArray(details.tags) ? details.tags.map(String) : [];
  const features = Array.isArray(details.featureCodes) ? details.featureCodes.map(String) : [];
  const requirements = Array.isArray(details.tenantRequirementCodes) ? details.tenantRequirementCodes.map(String) : [];
  return <aside aria-label="Review evidence" className="min-w-0 space-y-4 overflow-hidden rounded-lg border p-4 lg:sticky lg:top-4 lg:self-start">
    <div className="flex justify-between gap-2"><h3 className="text-lg font-semibold">Evidence</h3><Button variant="ghost" onClick={onClose}>Close</Button></div>
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm"><dt>Source</dt><dd><a className="underline" href={item.sourceUrl} target="_blank" rel="noreferrer">Open original</a></dd><dt>External ID</dt><dd>{item.externalId}</dd><dt>Revision</dt><dd className="break-all">{item.latestRevisionId}</dd><dt>Parser</dt><dd>{item.parserVersion}</dd><dt>Raw evidence</dt><dd className="break-all">{item.rawBucket}/{item.rawPath}</dd><dt>Evidence type / size</dt><dd>{item.rawContentType} · {item.rawByteSize.toLocaleString()} bytes</dd><dt>Evidence SHA-256</dt><dd className="break-all font-mono text-xs">{item.rawSha256}</dd></dl>
    <AcquisitionContacts key={`${item.id}:${item.latestRevisionId}`} itemId={item.id} revisionId={item.latestRevisionId} />
    <div><h4 className="font-medium">Extracted fields</h4><dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">{Object.entries(item.parsedPayload).map(([field, fieldValue]) => <div className="contents" key={field}><dt>{field}</dt><dd className="break-words">{value(fieldValue)}</dd></div>)}</dl></div>
    {(tags.length > 0 || features.length > 0 || requirements.length > 0) && <div className="space-y-2 rounded-lg border bg-muted/20 p-3"><h4 className="font-medium">Matching-ready source details</h4>{tags.length > 0 && <div className="flex flex-wrap gap-1.5">{tags.map((tag) => <span key={tag} className="rounded-full border bg-background px-2 py-0.5 text-xs">{tag}</span>)}</div>}<dl className="grid gap-x-3 gap-y-1 text-sm sm:grid-cols-[auto_1fr]"><dt>Features</dt><dd className="break-words text-muted-foreground">{features.join(", ") || "—"}</dd><dt>Tenant requirements</dt><dd className="break-words text-muted-foreground">{requirements.join(", ") || "—"}</dd></dl></div>}
    {item.aiPayload && <div><h4 className="font-medium">AI supplement</h4><p className="break-words text-sm">{value(item.aiPayload)}</p></div>}
    {item.matchResolution && <div className="rounded-lg border bg-muted/20 p-3"><h4 className="font-medium">Similarity decision</h4><p className="mt-1 text-sm">{item.matchResolution.replace("_", " ")}{item.matchScore != null ? ` · ${(Number(item.matchScore) * 100).toFixed(1)}%` : ""}{item.matchListingId ? ` → ${item.matchListingId}` : ""}</p>{item.matchSignals && <p className="mt-1 break-words text-xs text-muted-foreground">{value(item.matchSignals)}</p>}</div>}
    <div><h4 className="font-medium">Material changes</h4>{item.materialDiff.length === 0 ? <p className="text-sm text-muted-foreground">No material change recorded.</p> : <div className="mt-2 overflow-x-auto"><table className="w-full min-w-[32rem] text-left text-sm"><thead><tr><th>Field</th><th>Before</th><th>After</th></tr></thead><tbody>{item.materialDiff.map((diff) => <tr key={diff.field}><td>{diff.field}</td><td className="break-words">{value(diff.before)}</td><td className="break-words">{value(diff.after)}</td></tr>)}</tbody></table></div>}</div>
    <div><h4 className="font-medium">Duplicate hints</h4>{item.duplicateHints.length === 0 ? <p className="text-sm text-muted-foreground">None</p> : <ul className="text-sm">{item.duplicateHints.map((hint) => <li key={`${hint.listingId}-${hint.kind}`}>{hint.listingId}: {hint.kind}</li>)}</ul>}</div>
    <div><h4 className="font-medium">Staged media ({item.media.length})</h4><ol className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-3">{[...item.media].sort((a, b) => a.position - b.position).map((media) => <li className="min-w-0" key={media.id}>{media.id ? <div>
      {/* Signed preview hosts are runtime-configured and cannot use a static next/image allowlist. */}
      <ProtectedMedia admin kind="staged" id={media.id} className="aspect-square w-full rounded-md border bg-muted object-cover" alt={`Staged listing image ${media.position + 1}`} />
    </div> : <div className="flex aspect-square items-center justify-center rounded-md border bg-muted p-2 text-center text-xs text-muted-foreground">Preview unavailable</div>}<p className="mt-1 text-xs">{media.position + 1}. {media.mimeType}, {media.byteSize.toLocaleString()} bytes — {media.status}</p><span className="block truncate text-xs text-muted-foreground" title={`${media.bucket}/${media.objectPath} · ${media.sha256}`}>{media.bucket}/{media.objectPath}</span></li>)}</ol></div>
  </aside>;
}
