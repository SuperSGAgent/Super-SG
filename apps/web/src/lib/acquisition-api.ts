const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type ExecutorMode = "http" | "browser";
export function acquisitionExecutorLabel(mode: unknown): string {
  return mode === "http" ? "HTTP" : mode === "browser" ? "BROWSER" : "Executor not recorded";
}
export type JobStatus = "queued" | "running" | "paused" | "retryable" | "completed" | "failed" | "cancelled";
export type ReviewStatus = "pending_review" | "approved" | "rejected" | "import_failed";
export type ReviewResultStatus = ReviewStatus | "conflict" | "failed";
export type JobControlAction = "pause" | "resume" | "cancel";
export type JobMode = "incremental" | "inventory_reconciliation";

export interface AcquisitionSourceConfiguration { adapterVersion?: string; parserVersion?: string; startUrl?: string; executorMode?: ExecutorMode; itemLimit?: number | null; pageLimit?: number | null; requestIntervalMs?: number }
export type AcquisitionAdapterKey = "shichengzufang" | "rentinsingapore" | "hozuko";
export interface AcquisitionSource { id: string; name: string; adapterKey: AcquisitionAdapterKey; enabled: boolean; allowedDomain: "www.shichengzufang.com" | "rentinsingapore.com.sg" | "www.hozuko.com"; configuration: AcquisitionSourceConfiguration & { localOnly?: boolean; sitemapOnly?: boolean }; discoveryWatermark?: string | null; lastCompleteReconciliationAt?: string | null; scheduleEnabled?: boolean; incrementalIntervalMinutes?: number; reconciliationIntervalHours?: number; nextIncrementalAt?: string | null; nextReconciliationAt?: string | null; createdAt: string }
export interface SourceScheduleInput { enabled: boolean; incrementalIntervalMinutes: number; reconciliationIntervalHours: number }
export interface SourceSnapshot { adapterKey: AcquisitionAdapterKey; adapterVersion: string; parserVersion: string; allowedDomain: AcquisitionSource["allowedDomain"]; startUrl: string; executorMode: ExecutorMode }
export interface JobParameters { itemLimit: number | null; pageLimit: number | null; requestIntervalMs: number; mode: JobMode; publishedFrom?: string | null; publishedTo?: string | null; overlapHours: number; strictPublicationWindow: boolean; stabilityPasses: number }
export interface CreateJobInput { sourceId: string; snapshot: SourceSnapshot; parameters: JobParameters }
export interface AcquisitionJob { id: string; sourceId: string; requestedBy: string; status: JobStatus; sourceSnapshot: SourceSnapshot; parameters: JobParameters; checkpoint: Record<string, unknown>; leaseOwner?: string | null; leaseExpiresAt?: string | null; heartbeatAt?: string | null; attemptCount?: number; lastErrorCode?: string | null; lastErrorDetail?: string | null; createdAt: string; updatedAt?: string }
export interface AcquisitionMedia { id: string; sourceUrl: string; bucket: string; objectPath: string; mimeType: string; byteSize: number; sha256: string; position: number; status: string; previewUrl?: string | null }
export interface FieldDiff { field: string; before: unknown; after: unknown }
export interface DuplicateHint { listingId: string; kind: string }
export interface ReviewItem { id: string; sourceId: string; externalId: string; sourceUrl: string; latestRevisionId: string; reviewStatus: ReviewStatus; reviewReason?: string | null; reviewEligible: boolean; databaseStatus: "new" | "already_in_database" | "update_pending" | "duplicate_suppressed"; captureStatus: "approved_database" | "database_update_pending" | "awaiting_approval" | "previously_captured" | "first_seen_in_job" | "duplicate_suppressed"; databaseListingId?: string | null; databaseListingStatus?: "active" | "unavailable" | null; databasePublicationStatus?: "draft" | "published" | "archived" | null; consecutiveMissingRuns: number; firstSeenAt?: string; lastSeenAt?: string; sourcePublishedAt?: string | null; sourceUpdatedAt?: string | null; coreListingId?: string | null; matchListingId?: string | null; matchScore?: number | null; matchResolution?: "new" | "review" | "auto_update" | null; matchSignals?: Record<string, unknown> | null; observedAt: string; parserVersion: string; parsedPayload: Record<string, unknown>; materialDiff: FieldDiff[]; duplicateHints: DuplicateHint[]; media: AcquisitionMedia[]; rawBucket: string; rawPath: string; rawSha256: string; rawByteSize: number; rawContentType: string; aiPayload?: Record<string, unknown> | null; createdAt: string; updatedAt: string }
export interface ReviewDecisionResult { itemId: string; status: ReviewResultStatus; promotionListingId?: string | null; error?: string | null }
export interface ListingDraft { id: string; externalListingId?: string | null; sourceUrl?: string | null; status?: string | null; publicationStatus: "draft"; manualLockedFields: Record<string, boolean>; title?: string | null; description?: string | null; askingRent?: number | null; currency?: string | null; availableFrom?: string | null; availabilityText?: string | null; maxOccupants?: number | null; createdAt: string; updatedAt: string }
export interface PublishedListing { id: string; publicationStatus: "published"; publishedBy: string; publishedAt: string }
export interface BulkPublishResult { id: string; publicationStatus?: "published"; publishedBy?: string; publishedAt?: string; status?: "conflict" | "failed"; error?: string }
export interface CoreListingMedia { id: string; sourceUrl?: string | null; bucket: string; objectPath: string; mimeType: string; byteSize: number; position: number; previewUrl?: string | null }
export interface CoreListing {
  id: string;
  propertyId?: string | null;
  sourceId: string;
  externalListingId?: string | null;
  sourceUrl?: string | null;
  listingType: "whole_unit" | "room";
  status?: "active" | "unavailable" | null;
  publicationStatus: "draft" | "published" | "archived";
  publishedBy?: string | null;
  publishedAt?: string | null;
  sourceName: string;
  sourcePlatform?: string | null;
  propertyName?: string | null;
  address?: string | null;
  postalCode?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  propertyType?: "condominium" | "apartment" | "hdb_block" | "landed" | "other" | null;
  unitNumber?: string | null;
  floor?: string | null;
  title?: string | null;
  description?: string | null;
  askingRent?: number | null;
  currency?: string | null;
  availableFrom?: string | null;
  availabilityText?: string | null;
  maxOccupants?: number | null;
  bedrooms?: number | null;
  bathrooms?: number | null;
  areaSqft?: number | null;
  furnishing?: string | null;
  leaseTerm?: string | null;
  normalizationMetadata?: Record<string, unknown> | null;
  observedAt?: string | null;
  media: CoreListingMedia[];
  createdAt: string;
  updatedAt: string;
}
export interface ListingSourceSummary { id: string; name: string; platform?: string | null; sourceType: string; listingCount: number }
export interface ListingAdminAudit {
  id: string;
  listingId: string;
  action: "updated" | "deleted";
  actorSubject: string;
  reason: string;
  beforeSnapshot: Record<string, unknown>;
  afterSnapshot?: Record<string, unknown> | null;
  createdAt: string;
}

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item)]));
}
function apiDetail(value: unknown): string { if (typeof value === "string") return value; if (value && typeof value === "object" && "code" in value) return String((value as { code: unknown }).code); return ""; }
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/acquisition${path}`, { ...init, headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}`, ...init?.headers }, cache: "no-store" });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized for this acquisition operation.");
  if (!response.ok) { let detail = ""; try { detail = apiDetail((await response.json() as { detail?: unknown }).detail); } catch { /* response may not be JSON */ } throw new Error(detail === "ADAPTER.VERSION_MISMATCH" ? "解析器已升级，请从采集源新建任务；旧任务快照保留用于追溯。" : detail || `Acquisition API failed (${response.status}).`); }
  if (response.status === 204) return undefined as T;
  return camelize(await response.json()) as T;
}
function normalizeDiff(diff: unknown): FieldDiff[] {
  if (Array.isArray(diff)) return diff as FieldDiff[];
  if (!diff || typeof diff !== "object") return [];
  return Object.entries(diff as Record<string, { before?: unknown; after?: unknown }>).map(([field, change]) => ({ field, before: change?.before, after: change?.after }));
}
function normalizeReviewItem(item: ReviewItem): ReviewItem { return { ...item, materialDiff: normalizeDiff(item.materialDiff) }; }

export function sourceJobDefaults(source: AcquisitionSource): CreateJobInput {
  const configuration = source.configuration ?? {};
  const now = new Date();
  const watermark = source.discoveryWatermark ? new Date(source.discoveryWatermark) : null;
  const publishedFrom = new Date((watermark ?? now).getTime() - 24 * 60 * 60 * 1000).toISOString();
  const publishedTo = now.toISOString();
  return { sourceId: source.id, snapshot: { adapterKey: source.adapterKey, adapterVersion: configuration.adapterVersion ?? "1.1.0", parserVersion: configuration.parserVersion ?? "shichengzufang-html-v6", allowedDomain: source.allowedDomain, startUrl: configuration.startUrl ?? `https://${source.allowedDomain}/`, executorMode: configuration.executorMode ?? "http" }, parameters: { itemLimit: configuration.itemLimit ?? null, pageLimit: configuration.pageLimit ?? null, requestIntervalMs: configuration.requestIntervalMs ?? 1000, mode: "incremental", publishedFrom, publishedTo, overlapHours: 24, strictPublicationWindow: source.adapterKey !== "hozuko", stabilityPasses: 2 } };
}
export async function listAcquisitionSources(): Promise<AcquisitionSource[]> { return request("/sources"); }
export async function updateAcquisitionSourceSchedule(sourceId: string, input: SourceScheduleInput): Promise<AcquisitionSource> { return request(`/sources/${encodeURIComponent(sourceId)}/schedule`, { method: "PUT", body: JSON.stringify({ enabled: input.enabled, incremental_interval_minutes: input.incrementalIntervalMinutes, reconciliation_interval_hours: input.reconciliationIntervalHours }) }); }
export async function createAcquisitionJob(input: CreateJobInput): Promise<AcquisitionJob> {
  return request("/jobs", { method: "POST", body: JSON.stringify({ source_id: input.sourceId, snapshot: { adapter_key: input.snapshot.adapterKey, adapter_version: input.snapshot.adapterVersion, parser_version: input.snapshot.parserVersion, allowed_domain: input.snapshot.allowedDomain, start_url: input.snapshot.startUrl, executor_mode: input.snapshot.executorMode }, parameters: { item_limit: input.parameters.itemLimit, page_limit: input.parameters.pageLimit, request_interval_ms: input.parameters.requestIntervalMs, mode: input.parameters.mode, published_from: input.parameters.mode === "incremental" ? input.parameters.publishedFrom : null, published_to: input.parameters.mode === "incremental" ? input.parameters.publishedTo : null, overlap_hours: input.parameters.overlapHours, strict_publication_window: input.parameters.strictPublicationWindow, stability_passes: input.parameters.stabilityPasses } }) });
}
export async function getAcquisitionJob(jobId: string): Promise<AcquisitionJob> { return request(`/jobs/${encodeURIComponent(jobId)}`); }
export async function listAcquisitionJobs(limit = 50): Promise<AcquisitionJob[]> { return request(`/jobs?limit=${limit}`); }
export async function controlAcquisitionJob(jobId: string, action: JobControlAction): Promise<void> { await request(`/jobs/${encodeURIComponent(jobId)}/control`, { method: "POST", body: JSON.stringify({ action }) }); }
export async function listReviewItems(options: { status?: ReviewStatus; jobId?: string; includeAvailabilityWarnings?: boolean } = { status: "pending_review" }): Promise<ReviewItem[]> {
  const query = new URLSearchParams();
  query.set("limit", "500");
  if (options.status) query.set("review_status", options.status);
  if (options.jobId) query.set("job_id", options.jobId);
  if (options.includeAvailabilityWarnings) query.set("include_availability_warnings", "true");
  return (await request<ReviewItem[]>(`/items?${query.toString()}`)).map(normalizeReviewItem);
}
export async function decideReviewItem(item: ReviewItem, decision: "approve" | "reject", reason?: string): Promise<ReviewDecisionResult> { return request(`/items/${encodeURIComponent(item.id)}/${decision}`, { method: "POST", body: JSON.stringify(decision === "reject" ? { revision_id: item.latestRevisionId, reason: reason ?? "" } : { revision_id: item.latestRevisionId }) }); }
export async function decideReviewItems(items: ReviewItem[], decision: "approve" | "reject", reason?: string): Promise<ReviewDecisionResult[]> {
  if (items.length === 0) return [];
  const results: ReviewDecisionResult[] = [];
  for (let offset = 0; offset < items.length; offset += 100) {
    const batch = items.slice(offset, offset + 100);
    const next = decision === "approve"
      ? await request<ReviewDecisionResult[]>("/items/bulk-approve", { method: "POST", body: JSON.stringify({ item_ids: batch.map((item) => item.id) }) })
      : await request<ReviewDecisionResult[]>("/items/bulk-reject", { method: "POST", body: JSON.stringify({ item_ids: batch.map((item) => item.id), items: batch.map((item) => ({ revision_id: item.latestRevisionId, reason: reason ?? "" })) }) });
    results.push(...next);
  }
  return results;
}
export async function listListingDrafts(): Promise<ListingDraft[]> { return request("/drafts"); }
export async function listListingSources(): Promise<ListingSourceSummary[]> { return request("/listing-sources"); }
export async function listCoreListings(options: { publicationStatus?: CoreListing["publicationStatus"]; listingStatus?: "active" | "unavailable"; sourceId?: string; limit?: number } = {}): Promise<CoreListing[]> {
  const query = new URLSearchParams();
  if (options.publicationStatus) query.set("publication_status", options.publicationStatus);
  if (options.listingStatus) query.set("listing_status", options.listingStatus);
  if (options.sourceId) query.set("source_id", options.sourceId);
  query.set("limit", String(options.limit ?? 200));
  return request(`/listings?${query.toString()}`);
}
export interface CoreListingUpdateInput {
  propertyName?: string | null;
  address?: string | null;
  postalCode?: string | null;
  unitNumber?: string | null;
  floor?: string | null;
  title?: string | null;
  description?: string | null;
  askingRent?: number | null;
  currency?: string | null;
  availableFrom?: string | null;
  availabilityText?: string | null;
  maxOccupants?: number | null;
  propertyType?: CoreListing["propertyType"];
  bedrooms?: number | null;
  bathrooms?: number | null;
  areaSqft?: number | null;
  furnishing?: string | null;
  leaseTerm?: string | null;
  listingType?: CoreListing["listingType"];
  status?: "active" | "unavailable";
  publicationStatus?: CoreListing["publicationStatus"];
  reason: string;
}
export async function updateCoreListing(listingId: string, input: CoreListingUpdateInput): Promise<void> {
  const body = Object.fromEntries(Object.entries(input).map(([key, value]) => [key.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`), value]));
  await request(`/listings/${encodeURIComponent(listingId)}`, { method: "PATCH", body: JSON.stringify(body) });
}
export async function deleteCoreListing(listingId: string, reason: string): Promise<void> {
  await request(`/listings/${encodeURIComponent(listingId)}`, { method: "DELETE", body: JSON.stringify({ confirmation: listingId, reason }) });
}
export async function listListingAdminAudit(limit = 100): Promise<ListingAdminAudit[]> { return request(`/listing-audit?limit=${limit}`); }
export async function publishListingDraft(listingId: string): Promise<PublishedListing> { return request(`/drafts/${encodeURIComponent(listingId)}/publish`, { method: "POST" }); }
export async function publishListingDrafts(listingIds: string[]): Promise<BulkPublishResult[]> { return request("/drafts/bulk-publish", { method: "POST", body: JSON.stringify({ listing_ids: listingIds }) }); }

export interface RevisionContacts {
  itemId: string;
  revisionId: string;
  parserVersion: string;
  contact: { name: string | null; phone: string | null; whatsapp: string | null; wechat: string | null };
}
export function getRevisionContacts(itemId: string, revisionId: string): Promise<RevisionContacts> {
  return request(`/items/${encodeURIComponent(itemId)}/contacts?revision_id=${encodeURIComponent(revisionId)}`);
}
