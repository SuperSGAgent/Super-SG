import { authorizedUserFetch } from "@/lib/auth-client";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await authorizedUserFetch(`/api/v1/commutes${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = payload?.detail?.code ?? `HTTP_${response.status}`;
    throw new Error(code === "ROUTE.TIME_SEMANTICS_UNSUPPORTED"
      ? "The current route provider supports departure-time searches only."
      : `Commute request failed (${code}).`);
  }
  return payload as T;
}

export type CommuteCandidate = {
  address: string;
  postal_code?: string | null;
  latitude: number;
  longitude: number;
};

export type CommuteDestination = {
  id: string;
  task_id: string;
  kind: "school" | "workplace" | "custom";
  raw_text: string;
  standardized_address: string | null;
  latitude: number | null;
  longitude: number | null;
  ambiguous: boolean;
  candidates: CommuteCandidate[];
  confirmed_by_user: boolean;
};

export type CommuteLeg = {
  sequence: number;
  mode: string;
  from_name: string | null;
  to_name: string | null;
  route_name: string | null;
  agency_name: string | null;
  duration_seconds: number;
  distance_meters: number;
};

export type CommuteRoute = {
  cache_id: string;
  listing_id: string;
  status: string;
  mode: string;
  time_semantics: string;
  total_minutes: number | null;
  walking_seconds: number | null;
  transfers: number | null;
  legs: CommuteLeg[];
  provider: string;
  provider_version: string;
  queried_at: string;
  expires_at: string;
};

export function resolveCommuteDestination(input: {
  taskId: string;
  preferenceRevision: number;
  kind: CommuteDestination["kind"];
  rawText: string;
}) {
  return request<CommuteDestination>("/destinations", {
    method: "POST",
    body: JSON.stringify({
      task_id: input.taskId,
      preference_revision: input.preferenceRevision,
      kind: input.kind,
      raw_text: input.rawText,
    }),
  });
}

export function confirmCommuteDestination(
  destinationId: string,
  candidateIndex: number,
  preferenceRevision: number,
) {
  return request<CommuteDestination>(`/destinations/${encodeURIComponent(destinationId)}/confirm`, {
    method: "POST",
    body: JSON.stringify({ candidate_index: candidateIndex, preference_revision: preferenceRevision }),
  });
}

export async function listCommuteDestinations(taskId: string) {
  const payload = await request<{ items: CommuteDestination[] }>(`/destinations?task_id=${encodeURIComponent(taskId)}`);
  return payload.items;
}

export function queueCommuteBatch(input: {
  taskId: string;
  preferenceRevision: number;
  destinationId: string;
  listingIds: string[];
  travelAt: string;
  maxWalkDistanceM: number;
  maxTransfers: number;
}) {
  return request<{ run_id: string; tool_run_id: string; status: string }>("/jobs", {
    method: "POST",
    body: JSON.stringify({
      task_id: input.taskId,
      preference_revision: input.preferenceRevision,
      destination_id: input.destinationId,
      listing_ids: input.listingIds,
      mode: "transit",
      time_semantics: "depart_at",
      travel_at: input.travelAt,
      timezone: "Asia/Singapore",
      max_walk_distance_m: input.maxWalkDistanceM,
      max_transfers: input.maxTransfers,
      max_provider_calls: input.listingIds.length,
    }),
  });
}

export async function listCommuteRoutes(taskId: string) {
  const payload = await request<{ items: CommuteRoute[] }>(`/routes?task_id=${encodeURIComponent(taskId)}`);
  return payload.items;
}

export interface AdvisorRouteBatch {
  id: string;
  status: "queued" | "running" | "completed" | "failed" | "stale";
  preference_revision: number;
  feedback_revision?: number;
  requested_candidates: number;
  completed_candidates: number;
  failed_candidates: number;
  failure_code: string | null;
  expires_at: string;
  query: { mode: "transit" | "walk"; travel_at: string; timezone: string; time_semantics: "depart_at"; max_walk_distance_m: number; max_transfers: number; estimate_basis?: "explicit" | "reference_weekday" };
  routes: CommuteRoute[];
  recommendation: import("@/lib/search-api").RecommendationExperience | null;
}

export function getAdvisorRouteStatus() {
  return request<{ available: boolean; reason_code: string | null }>("/advisor-status");
}

export function queueAdvisorRoutes(input: {
  taskId: string; preferenceRevision: number; feedbackRevision: number; destinationId: string;
  clientRequestId: string; mode: "transit" | "walk"; travelAt: string;
  maxWalkDistanceM: number; maxTransfers: number;
}) {
  return request<AdvisorRouteBatch>("/advisor-batches", { method: "POST", body: JSON.stringify({
    client_request_id: input.clientRequestId, task_id: input.taskId, preference_revision: input.preferenceRevision, feedback_revision: input.feedbackRevision,
    destination_id: input.destinationId, mode: input.mode, travel_at: input.travelAt,
    time_semantics: "depart_at", timezone: "Asia/Singapore", max_walk_distance_m: input.maxWalkDistanceM, max_transfers: input.maxTransfers,
  }) });
}

export function getAdvisorRouteBatch(batchId: string) {
  return request<AdvisorRouteBatch>(`/advisor-batches/${encodeURIComponent(batchId)}`);
}

export async function latestAdvisorRouteBatch(taskId: string) {
  return (await request<{ batch: AdvisorRouteBatch | null }>(`/advisor-batches?task_id=${encodeURIComponent(taskId)}`)).batch;
}

export type CommuteEstimate = {
  status: "needs_destination" | "needs_minutes" | "needs_primary_destination" | "needs_confirmation" | "unsupported" | "unavailable" | "queued";
  message: string;
  destination_options: string[];
  destination: { id: string; raw_text: string; standardized_address: string | null; ambiguous: boolean; candidates: CommuteCandidate[] } | null;
  batch: AdvisorRouteBatch | null;
};

export function estimateAdvisorCommute(input: { taskId: string; preferenceRevision: number; feedbackRevision: number; clientRequestId: string; destinationText?: string }) {
  return request<CommuteEstimate>("/advisor-estimates", { method: "POST", body: JSON.stringify({ task_id: input.taskId, preference_revision: input.preferenceRevision, feedback_revision: input.feedbackRevision, client_request_id: input.clientRequestId, destination_text: input.destinationText ?? null }) });
}
