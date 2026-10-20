const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

export interface GeoFact {
  id: string;
  revision: number;
  queryText: string;
  standardizedAddress?: string | null;
  postalCode?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  precision: string;
  usable: boolean;
  expiresAt: string;
  provider: string;
  confidence?: number | null;
  ambiguous: boolean;
  candidates: Array<{ address: string; postalCode?: string | null; latitude: number; longitude: number }>;
  manualActor?: string | null;
  manualReason?: string | null;
}

export interface AmenitySummary {
  radiusM: number;
  counts: Record<string, number>;
  nearest: Record<string, { name: string; distanceM: number } | null>;
  coveredCategories: string[];
  unknownCategories: string[];
  coverageStatus: "complete" | "partial" | "unavailable" | "stale";
  straightLineMethod: string;
  walkingDistanceStatus: string;
  stale: boolean;
  failureCode?: string | null;
}

export interface ListingEnrichment {
  listingId: string;
  propertyId: string;
  geoFact?: GeoFact | null;
  amenities?: AmenitySummary | null;
}

function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize);
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()), camelize(item)]));
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_TOKEN) throw new Error("Administrator API token is not configured.");
  const response = await fetch(`${API_BASE_URL}/api/v1/admin/enrichment${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}`, ...init?.headers },
    cache: "no-store",
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
    throw new Error(payload?.detail?.code ?? `Enrichment API failed (${response.status}).`);
  }
  return camelize(await response.json()) as T;
}

export function getListingEnrichment(listingId: string): Promise<ListingEnrichment> {
  return request(`/listings/${encodeURIComponent(listingId)}`);
}

export function resolveProperty(propertyId: string): Promise<GeoFact> {
  return request(`/properties/${encodeURIComponent(propertyId)}/resolve`, { method: "POST" });
}

export function correctProperty(propertyId: string, input: { standardizedAddress: string; postalCode?: string; latitude: number; longitude: number; reason: string }): Promise<GeoFact> {
  return request(`/properties/${encodeURIComponent(propertyId)}/correct`, {
    method: "POST",
    body: JSON.stringify({ standardized_address: input.standardizedAddress, postal_code: input.postalCode || null, latitude: input.latitude, longitude: input.longitude, reason: input.reason }),
  });
}

export function recomputeAmenities(listingId: string, radiusM = 1000): Promise<ListingEnrichment> {
  return request(`/listings/${encodeURIComponent(listingId)}/recompute`, {
    method: "POST",
    body: JSON.stringify({ radius_m: radiusM }),
  });
}

export interface DatasetHealth {
  provider: string;
  datasetKey: string;
  category: string;
  datasetId: string;
  name: string;
  sourceUrl: string;
  licenceUrl: string;
  attribution: string;
  status: "fresh" | "stale" | "expired" | "unavailable" | "partial" | "failed";
  latestAttemptStatus?: string | null;
  failureCode?: string | null;
  checksum?: string | null;
  sourceUpdatedAt?: string | null;
  fetchedAt?: string | null;
  expiresAt?: string | null;
  recordCount?: number | null;
  usableCount?: number | null;
}

export interface EnrichmentDataHealth {
  datasets: DatasetHealth[];
  unconfiguredCategories: string[];
}

export function getEnrichmentDataHealth(): Promise<EnrichmentDataHealth> {
  return request("/data-health");
}

export function syncOfficialDataset(datasetKey: string): Promise<{ id: string; status: string }> {
  return request(`/official-datasets/${encodeURIComponent(datasetKey)}/sync`, { method: "POST" });
}

export interface PublicAutomationHealth {
  enabled: boolean; searchConfigured: boolean; policyVersion: string;
  queue: Record<string, number>; reservedSearchAttempts: number; actualSearchAttempts: number;
  searchSuccesses: number; searchFailures: number; cacheHits: number; deadLetters: number;
  meanLatencyMs: number | null; p95LatencyMs: number | null;
  budgetUsage: { dayCount?: number; monthCount?: number };
  limits: { daily: number; monthly: number; concurrency: number };
  circuitOpenUntil: string | null; costStatus: string;
}
export interface RouteOperationsHealth {
  providerConfigured: boolean; providerEnabled: boolean;
  queue: Record<string, number>; calls: Record<string, number>;
  cacheHits: number; staleBatchesRejected: number; deadLetters: number;
  meanProviderLatencyMs: number | null; p95ProviderLatencyMs: number | null;
  budgetUsage: { dayCount?: number; monthCount?: number };
  limits: { perTask: number; daily: number; monthly: number; concurrency: number };
  costStatus: string;
}
export function getPublicAutomationHealth(): Promise<PublicAutomationHealth> { return request("/automation-health"); }
export function getRouteOperationsHealth(): Promise<RouteOperationsHealth> { return request("/route-health"); }
export function enqueueApprovedEnrichment(listingId: string) {
  return request<{ jobId: string; kind: "geo" | "poi"; status: string }>(`/listings/${encodeURIComponent(listingId)}/enqueue`, { method: "POST", body: JSON.stringify({ client_request_id: crypto.randomUUID() }) });
}
