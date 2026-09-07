const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export type AcquisitionPermission = "listing:acquire" | "listing:review";
export type ExecutorMode = "http" | "browser";
export type JobStatus = "queued" | "running" | "paused" | "retryable" | "completed" | "failed" | "cancelled";
export type ReviewStatus = "pending_review" | "approved" | "rejected" | "import_failed";

export interface AcquisitionSource {
  id: string;
  name: string;
  adapter: string;
  enabled: boolean;
  allowedDomain: string;
  startUrl: string;
  maxItems: number;
  maxPages: number;
  requestIntervalMs: number;
  executorMode: ExecutorMode;
  parserVersion: string;
}

export interface CreateJobInput {
  sourceId: string;
  startUrl: string;
  maxItems: number;
  maxPages: number;
  requestIntervalMs: number;
  executorMode: ExecutorMode;
}

export interface AcquisitionJob {
  id: string;
  sourceId: string;
  status: JobStatus;
  discoveredCount: number;
  processedCount: number;
  acceptedCount: number;
  failedCount: number;
  createdAt: string;
  updatedAt: string;
  lastError?: string | null;
}

export interface JobEvent {
  id: string;
  jobId: string;
  sequence: number;
  type: string;
  message: string;
  createdAt: string;
}

export interface AcquisitionMedia {
  id: string;
  sourceUrl: string;
  objectPath: string;
  mimeType: string;
  sizeBytes: number;
  sha256: string;
  position: number;
  status: string;
}

export interface FieldDiff { field: string; before: unknown; after: unknown }

export interface ReviewItem {
  id: string;
  sourceName: string;
  externalId: string;
  sourceUrl: string;
  status: ReviewStatus;
  title: string | null;
  observedAt: string;
  parserVersion: string;
  parsedFields: Record<string, unknown>;
  fieldDiff: FieldDiff[];
  duplicateHints: Array<{ listingId: string; reason: string }>;
  media: AcquisitionMedia[];
  rawEvidenceSha256: string;
  reason?: string | null;
  promotionListingId?: string | null;
}

export interface ReviewDecisionResult {
  itemId: string;
  status: ReviewStatus;
  promotionListingId?: string | null;
  error?: string | null;
}

type ListResponse<T> = T[] | { items: T[] };

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [
    key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item),
  ]));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/acquisition${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}`, ...init?.headers },
    cache: "no-store",
  });
  if (response.status === 401 || response.status === 403) throw new Error("You are not authorized for this acquisition operation.");
  if (!response.ok) {
    let detail = "";
    try { detail = String((await response.json() as { detail?: unknown }).detail ?? ""); } catch { /* response may not be JSON */ }
    throw new Error(detail || `Acquisition API failed (${response.status}).`);
  }
  if (response.status === 204) return undefined as T;
  return camelize(await response.json()) as T;
}

function items<T>(payload: ListResponse<T>): T[] { return Array.isArray(payload) ? payload : payload.items; }

export async function listAcquisitionSources(): Promise<AcquisitionSource[]> { return items(await request<ListResponse<AcquisitionSource>>("/sources")); }
export async function listAcquisitionJobs(): Promise<AcquisitionJob[]> { return items(await request<ListResponse<AcquisitionJob>>("/jobs")); }
export async function createAcquisitionJob(input: CreateJobInput): Promise<AcquisitionJob> {
  return request("/jobs", { method: "POST", body: JSON.stringify({ source_id: input.sourceId, start_url: input.startUrl, max_items: input.maxItems, max_pages: input.maxPages, request_interval_ms: input.requestIntervalMs, executor_mode: input.executorMode }) });
}
export async function controlAcquisitionJob(jobId: string, action: "pause" | "resume" | "retry" | "cancel"): Promise<AcquisitionJob> {
  return request(`/jobs/${encodeURIComponent(jobId)}/${action}`, { method: "POST" });
}
export async function listJobEvents(jobId: string): Promise<JobEvent[]> { return items(await request<ListResponse<JobEvent>>(`/jobs/${encodeURIComponent(jobId)}/events`)); }
export async function listReviewItems(status: ReviewStatus = "pending_review"): Promise<ReviewItem[]> { return items(await request<ListResponse<ReviewItem>>(`/items?review_status=${encodeURIComponent(status)}`)); }
export async function getReviewItem(itemId: string): Promise<ReviewItem> {
  const matches = await listReviewItems();
  const item = matches.find((candidate) => candidate.id === itemId);
  if (!item) throw new Error("Review item is no longer pending.");
  return item;
}
export async function decideReviewItem(itemId: string, decision: "approve" | "reject", reason?: string): Promise<ReviewDecisionResult> {
  return request(`/items/${encodeURIComponent(itemId)}/${decision}`, { method: "POST", body: JSON.stringify(decision === "reject" ? { reason: reason || "" } : {}) });
}
export async function decideReviewItems(itemIds: string[], decision: "approve" | "reject", reason?: string): Promise<ReviewDecisionResult[]> {
  if (itemIds.length === 0) return [];
  return Promise.all(itemIds.map(async (itemId) => {
    try { return await decideReviewItem(itemId, decision, reason); }
    catch (error) { return { itemId, status: "import_failed", error: error instanceof Error ? error.message : "Review failed." }; }
  }));
}
