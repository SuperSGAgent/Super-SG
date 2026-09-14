const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN;

function headers() {
  if (!API_TOKEN) throw new Error("API token is not configured.");
  return { "Content-Type": "application/json", Authorization: `Bearer ${API_TOKEN}` };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}/api/v1/commutes${path}`, {
    ...init,
    headers: { ...headers(), ...(init?.headers ?? {}) },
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
